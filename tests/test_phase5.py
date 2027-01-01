import secrets
import sqlite3
from unittest.mock import patch
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from src.api import app
from src.extractor import offline
from src.ingest import Ledger
from src.manage import erase, snapshot
from src.tarms import schedule_for


def sample(store):
    with patch(
        "src.ingest.extract_invoice",
        return_value=offline("Private sample\nInvoice: EX-1"),
    ):
        return store.audit("sample", b"original test bytes")[0]


def test_encrypted_recovery_and_retention(tmp_path, monkeypatch):
    source, archive, copy = [
        tmp_path / f for f in ("live.db", "backup.enc", "recovered.db")
    ]
    db = Ledger(source, "one")
    sample(db)
    sample(Ledger(source, "two"))
    schedule_for(db, "2020-01", replace_with=[{"entry": "test"}], workbook=b"test")
    with db.connect() as conn:
        conn.execute("update invoices set created_at='2020-01-01'")
    snapshot(source, archive)
    snapshot(archive, copy)
    for p in (source, archive, copy):
        assert b"Private sample" not in p.read_bytes()
        assert not p.read_bytes().startswith(b"SQLite")
    assert Ledger(copy, "one").source(1) == b"original test bytes"
    assert erase(db, days=1) == {"receipts": 1, "schedules": 1, "applied": False}
    assert db.rows()
    erase(db, days=1, apply=True)
    assert not db.rows() and not schedule_for(db, "2020-01")
    assert len(Ledger(source, "two").rows()) == 1
    with db.connect() as conn:
        assert not conn.execute("SELECT * FROM history WHERE invoice_id=1").fetchall()
    monkeypatch.setenv("FISCALGUARD_DB_KEY", secrets.token_hex(32))
    from sqlcipher3.dbapi2 import DatabaseError

    with pytest.raises(DatabaseError):
        Ledger(copy, "one")


def test_plaintext_migration(tmp_path):
    plain = tmp_path / "old.db"
    with sqlite3.connect(plain) as conn:
        conn.execute("CREATE TABLE invoices AS SELECT 2 AS id")
    target = tmp_path / "new.db"
    snapshot(plain, target, plaintext=True)
    assert plain.read_bytes().startswith(
        b"SQLite"
    ) and not target.read_bytes().startswith(b"SQLite")
    with pytest.raises(ValueError):
        snapshot(plain, target, plaintext=True)


def test_roles_and_deletion(tmp_path, auth, monkeypatch):
    path = tmp_path / "roles.db"
    monkeypatch.setenv("FISCALGUARD_DB", str(path))
    admin = auth()
    workspace = admin["X-Workspace"]
    reader = auth(workspace, "viewer", "Read")
    reviewer = auth(workspace, "reviewer", "Review")
    store = Ledger(path, workspace)
    store.configure_buyer("2" * 10)
    receipt = sample(store)
    url = f"/api/ledger/{receipt}"
    with TestClient(app) as client:
        assert client.post("/api/auth/login", headers=reader).json()["role"] == "viewer"
        assert client.get(url, headers=reader).status_code == 200
        assert (
            client.get(url, headers={**reader, "X-Workspace": str(uuid4())}).status_code
            == 403
        )
        assert (
            client.post(
                url + "/follow-up", headers=reader, json={"status": "Sent"}
            ).status_code
            == 403
        )
        assert (
            client.post(
                url + "/follow-up", headers=reviewer, json={"status": "Sent"}
            ).status_code
            == 200
        )
        assert client.get("/api/ledger/export", headers=reader).status_code == 403
        assert client.post("/api/buyer", headers=reviewer).status_code == 403
        delete = url + "?confirm=delete&revision=0"
        assert client.delete(delete, headers=reviewer).status_code == 403
        assert client.delete(url, headers=admin).status_code == 422
        assert client.delete(delete, headers=admin).json()["receipts"] == 1
        assert client.get(url, headers=admin).status_code == 404
    assert not store.rows()


def test_request_limits(auth):
    with TestClient(app) as client:
        assert (
            client.post(
                "/api/audit/upload",
                headers={**auth(), "content-length": str(14 * 1024**2)},
            ).status_code
            == 413
        )
        for _ in range(20):
            assert client.post("/api/auth/login").status_code == 401
        assert client.post("/api/auth/login").status_code == 429


def test_scheduled_snapshots(tmp_path):
    from src.backups import run_once

    folder = tmp_path / "backups"
    source = tmp_path / "ledger.db"
    assert not run_once(source, folder)
    sample(Ledger(source))
    assert run_once(source, folder, 7)
    (backup,) = folder.glob("*.enc")
    assert Ledger(backup).source(1) == b"original test bytes"


def test_registry_provision_and_revocation(tmp_path, monkeypatch, capsys):
    from src.manage import provision, write_accounts
    from src.security import registry

    monkeypatch.delenv("FISCALGUARD_ACCOUNTS")
    path = tmp_path / "registry"
    monkeypatch.setenv("FISCALGUARD_ACCOUNT_FILE", str(path))
    monkeypatch.setenv("FISCALGUARD_DB", str(tmp_path / "account.db"))
    scope = str(uuid4())
    provision("Owner", "admin", scope, True)
    provision("Clerk", "reviewer", scope)
    key = capsys.readouterr().out.splitlines()[-1].split()[-1]
    assert key not in path.read_text()
    with TestClient(app, headers={"Authorization": "Bearer " + key}) as client:
        assert client.post("/api/auth/login").json()["workspace"] == scope
        write_accounts(path, registry()[:1])
        assert client.post("/api/auth/login").status_code == 401


def test_hosted_secret_formatting(tmp_path, monkeypatch, auth):
    import os

    monkeypatch.setenv("FISCALGUARD_DB", str(tmp_path / "login.db"))
    headers = auth()
    for name in ("FISCALGUARD_ACCOUNTS", "FISCALGUARD_DB_KEY"):
        monkeypatch.setenv(name, f"  '{os.environ[name]}'\n")
    with TestClient(app) as client:
        response = client.post("/api/auth/login", headers=headers)
        assert response.status_code == 200
        assert response.json()["workspace"] == headers["X-Workspace"]


def test_setup_failure_logs_only_setting_names(monkeypatch, caplog, tmp_path, auth):
    headers = auth()
    monkeypatch.setenv("FISCALGUARD_ACCOUNTS", "private-invalid-registry")
    monkeypatch.setenv("FISCALGUARD_DB_KEY", "private-invalid-key")
    with TestClient(app) as client:
        response = client.post("/api/auth/login", headers=headers)
        assert response.status_code == 503
        for name in ("FISCALGUARD_ACCOUNTS", "FISCALGUARD_DB_KEY"):
            assert name in caplog.text and name not in response.text
        assert "private-invalid" not in caplog.text + response.text
        monkeypatch.delenv("FISCALGUARD_ACCOUNTS")
        monkeypatch.setenv("FISCALGUARD_ACCOUNT_FILE", str(tmp_path / "missing"))
        assert client.post("/api/auth/login", headers=headers).status_code == 503
        assert "FISCALGUARD_ACCOUNT_FILE" in caplog.text


def test_login_with_encoded_hosted_secrets(tmp_path, monkeypatch, auth):
    import json
    import os

    monkeypatch.setenv("FISCALGUARD_DB", str(tmp_path / "login.db"))
    headers = auth()
    for name in ("FISCALGUARD_ACCOUNTS", "FISCALGUARD_DB_KEY"):
        monkeypatch.setenv(name, name + "=" + json.dumps(os.environ[name]))
    with TestClient(app) as client:
        assert client.post("/api/auth/login", headers=headers).status_code == 200
        monkeypatch.delenv("FISCALGUARD_DB_KEY")
        response = client.post("/api/auth/login", headers=headers)
        assert response.status_code == 503
        assert "database key" in response.json()["detail"]
