import hashlib
import json
import os
import secrets
import uuid

import pytest


@pytest.fixture(autouse=True)
def secure_storage(monkeypatch):
    monkeypatch.setenv("FISCALGUARD_DB_KEY", secrets.token_hex(32))
    monkeypatch.setenv("FISCALGUARD_ACCOUNTS", "[]")
    from src.api import limits

    limits.events.clear()


def account(workspace=None, role="admin", name="Tester"):
    workspace = workspace or str(uuid.uuid4())
    key = secrets.token_urlsafe(32)
    people = json.loads(os.environ["FISCALGUARD_ACCOUNTS"])
    people.append(
        {
            "name": name,
            "workspace": workspace,
            "role": role,
            "digest": hashlib.sha256(key.encode()).hexdigest(),
        }
    )
    os.environ["FISCALGUARD_ACCOUNTS"] = json.dumps(people)
    return {"Authorization": "Bearer " + key, "X-Workspace": workspace}


@pytest.fixture
def auth():
    return account
