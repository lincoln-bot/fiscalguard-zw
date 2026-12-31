"""Operator commands. Run from the repository root with python -m src.manage."""

import argparse
import hashlib
import json
import os
import secrets
import uuid
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

from dotenv import load_dotenv
from sqlcipher3 import dbapi2 as sql

from src.security import ROOT, Account, db_key, registry

load_dotenv(ROOT / ".env")


def provision(name, role, workspace, initial=False):
    path = Path(os.getenv("FISCALGUARD_ACCOUNT_FILE", ROOT / ".accounts.json"))
    if os.getenv("FISCALGUARD_ACCOUNTS") is not None:
        raise ValueError(
            "Manage the configured account registry in your secret manager."
        )
    people = [] if initial else registry()
    secret = secrets.token_urlsafe(32)
    account = Account(
        name=name,
        role=role,
        workspace=workspace,
        digest=hashlib.sha256(secret.encode()).hexdigest(),
    )
    if any(
        p.workspace == workspace and p.name.casefold() == name.casefold()
        for p in people
    ):
        raise ValueError("This account already exists.")
    if initial and path.exists():
        raise ValueError("Account file already exists.")
    write_accounts(path, [*people, account])
    print("Workspace", workspace)
    print("Personal key (displayed once)", secret)


def write_accounts(path, people):
    temp = path.with_name(path.name + "." + secrets.token_hex(6))
    with temp.open("x") as out:
        os.chmod(temp, 0o600)
        json.dump([p.model_dump() for p in people], out)
    temp.replace(path)


def snapshot(source, target, plaintext=False):
    """Create a consistent encrypted copy without overwriting a prior snapshot."""
    if not source.is_file() or source.stat().st_size == 0 or target.exists():
        raise ValueError("Provide an existing database and a new destination.")
    key = db_key()
    target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    temp = target.with_name(target.name + "." + secrets.token_hex(6) + ".enc")
    with closing(sql.connect(str(source), timeout=15)) as db:
        if not plaintext:
            db.execute(f"""PRAGMA key="x'{key}'" """)
        count = db.execute("SELECT COUNT(*) FROM invoices").fetchone()[0]
        db.execute(f"""ATTACH DATABASE ? AS archive KEY "x'{key}'" """, (str(temp),))
        db.execute("SELECT sqlcipher_export('archive')").fetchall()
        db.execute("DETACH DATABASE archive")
    with closing(sql.connect(str(temp))) as check:
        check.execute(f"""PRAGMA key="x'{key}'" """)
        if (
            check.execute("PRAGMA integrity_check").fetchone()[0] != "ok"
            or check.execute("SELECT COUNT(*) FROM invoices").fetchone()[0] != count
        ):
            raise RuntimeError(
                "Snapshot verification failed. Retry when writes are idle."
            )
    os.chmod(temp, 0o600)
    os.link(temp, target)
    temp.unlink()


def erase(store, *, receipt=None, days=None, revision=None, apply=False):
    if (receipt is None) == (days is None) or days is not None and days < 1:
        raise ValueError("Choose a receipt or a positive retention period.")
    with store.connect() as db:
        db.execute("BEGIN IMMEDIATE")
        where = "workspace=? AND " + (
            "id=?" if receipt is not None else "created_at < datetime('now',?)"
        )
        args = (store.workspace, receipt if receipt is not None else f"-{days} days")
        if receipt is not None and revision is not None:
            where += " AND revision=?"
            args = (*args, revision)
        ids = "SELECT id FROM invoices WHERE " + where
        count = db.execute(
            "SELECT COUNT(*) FROM invoices WHERE " + where, args
        ).fetchone()[0]
        if apply:
            for table in ("history", "audit_log"):
                db.execute(f"DELETE FROM {table} WHERE invoice_id IN ({ids})", args)
            db.execute("DELETE FROM invoices WHERE " + where, args)
        schedules = 0
        if (
            days
            and db.execute(
                "SELECT 1 FROM sqlite_master WHERE name='tarms_schedules'"
            ).fetchone()
        ):
            condition = (
                "workspace=? AND date(period||'-01','+1 month') <= date('now',?)"
            )
            schedules = db.execute(
                "SELECT COUNT(*) FROM tarms_schedules WHERE " + condition, args
            ).fetchone()[0]
            if apply:
                for table in ("tarms_schedules", "tarms_templates"):
                    db.execute(f"DELETE FROM {table} WHERE " + condition, args)
    return {"receipts": count, "schedules": schedules, "applied": apply}


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("init").add_argument("name")
    for command in ("add", "revoke"):
        account = sub.add_parser(command)
        account.add_argument("workspace")
        account.add_argument("name")
        if command == "add":
            account.add_argument("role", choices=["admin", "reviewer", "viewer"])
    for cmd in ("restore", "encrypt"):
        copy = sub.add_parser(cmd)
        copy.add_argument("source", type=Path)
        copy.add_argument("destination", type=Path)
    sub.add_parser("backup").add_argument("folder", type=Path)
    expire = sub.add_parser("expire")
    expire.add_argument("workspace")
    expire.add_argument("days", type=int)
    expire.add_argument("--apply", action="store_true")
    a = parser.parse_args()
    database = Path(os.getenv("FISCALGUARD_DB", "fiscalguard.db"))
    if a.action == "init":
        if (
            database.exists()
            or (ROOT / ".accounts.json").exists()
            or os.getenv("FISCALGUARD_DB_KEY")
            or os.getenv("FISCALGUARD_ACCOUNTS")
        ):
            parser.error("Fresh installs only. Preserve existing keys and files.")
        if not a.name.isascii() or not a.name.isalnum() or len(a.name) > 64:
            parser.error("Use an alphanumeric name of up to 64 characters.")
        with (ROOT / ".env").open("x") as config:
            config.write("FISCALGUARD_DB_KEY=" + secrets.token_hex(32) + "\n")
        provision(a.name, "admin", str(uuid.uuid4()), True)
    elif a.action == "add":
        provision(a.name, a.role, a.workspace)
    elif a.action == "revoke":
        if os.getenv("FISCALGUARD_ACCOUNTS") is not None:
            parser.error("Revoke in the configured account registry.")
        people = registry()
        kept = [p for p in people if (p.workspace, p.name) != (a.workspace, a.name)]
        if len(kept) == len(people) or not any(
            p.workspace == a.workspace and p.role == "admin" for p in kept
        ):
            parser.error("Check the name and retain at least one administrator.")
        write_accounts(
            Path(os.getenv("FISCALGUARD_ACCOUNT_FILE", ROOT / ".accounts.json")), kept
        )
    elif a.action in ("restore", "encrypt"):
        snapshot(a.source, a.destination, a.action == "encrypt")
    elif a.action == "backup":
        snapshot(
            database,
            a.folder / datetime.now(UTC).strftime("fiscal-%Y%m%d-%H%M%S-%f.enc"),
        )
    else:
        from src.ingest import Ledger

        if not database.is_file():
            parser.error("Database not found.")
        print(erase(Ledger(database, a.workspace), days=a.days, apply=a.apply))


if __name__ == "__main__":
    main()
