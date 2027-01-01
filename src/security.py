"""Personal, randomly generated account tokens. Store only the digest server-side."""

import hashlib
import hmac
import json
import logging
import os
import re
import time
from collections import deque
from pathlib import Path
from threading import Lock
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, Field, TypeAdapter

ROOT = Path(__file__).resolve().parents[1]
WORKSPACE = (
    r"^([a-f0-9]{36}|[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12})$"
)


class Account(BaseModel):
    name: str = Field(pattern=r"^[a-zA-Z0-9._-]{1,64}$")
    workspace: str = Field(pattern=WORKSPACE)
    digest: str = Field(pattern="^[a-f0-9]{64}$")
    role: Literal["admin", "reviewer", "viewer"]


def secret_value(name):
    """Handle literal quotes and trailing newlines from hosted secret forms."""
    value = os.getenv(name)
    if value is None:
        return None
    value = value.strip().removeprefix(name + "=").strip()
    if value.startswith('"') and value.endswith('"'):
        try:
            return json.loads(value).strip()
        except json.JSONDecodeError:
            # Some hosts wrap raw JSON in literal, unescaped quotes.
            pass
    if len(value) >= 2 and value[0] in ("'", '"') and value[-1] == value[0]:
        value = value[1:-1].strip()
    return value


def registry():
    raw = secret_value("FISCALGUARD_ACCOUNTS")
    if raw is None:
        raw = Path(
            os.getenv("FISCALGUARD_ACCOUNT_FILE", ROOT / ".accounts.json")
        ).read_text()
    people = TypeAdapter(list[Account]).validate_json(raw)
    if (
        not people
        or len({p.digest for p in people}) != len(people)
        or len({(p.workspace, p.name.casefold()) for p in people}) != len(people)
    ):
        raise ValueError("Invalid account registry")
    return people


def db_key():
    key = secret_value("FISCALGUARD_DB_KEY") or ""
    if not re.fullmatch("[0-9a-fA-F]{64}", key) or len(set(key)) < 8:
        raise ValueError("Set a random 32-byte FISCALGUARD_DB_KEY in hexadecimal.")
    return key


def authorize(request):
    path = request.url.path
    method = request.method
    auth = request.headers.get("authorization", "")
    if not auth.lower().startswith("bearer "):
        raise HTTPException(
            401,
            "Sign in to access your workspace.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    problems = {}
    try:
        accounts = registry()
    except (OSError, ValueError):
        problems["account registry"] = (
            "invalid FISCALGUARD_ACCOUNTS"
            if os.getenv("FISCALGUARD_ACCOUNTS") is not None
            else "missing, unreadable or invalid account file (FISCALGUARD_ACCOUNT_FILE)"
        )
    try:
        db_key()
    except ValueError:
        problems["database key"] = "missing or invalid FISCALGUARD_DB_KEY"
    if problems:
        # Validation exceptions can contain secret input. Log only fixed labels.
        logging.getLogger(__name__).error(
            "Sign-in unavailable: %s", ", ".join(problems.values())
        )
        raise HTTPException(
            503,
            "Sign-in is unavailable. Ask the administrator to check "
            + " and ".join("the " + setting for setting in problems)
            + " on the API server.",
        )
    digest = hashlib.sha256(auth[7:].encode()).hexdigest()
    person = next((p for p in accounts if hmac.compare_digest(p.digest, digest)), None)
    if not person:
        raise HTTPException(
            401,
            "Invalid or revoked access key.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    if path != "/api/auth/login":
        scope = request.headers.get("x-workspace", "")
        if not re.fullmatch(WORKSPACE, scope):
            raise HTTPException(422, "Invalid workspace.")
        if person.workspace != scope:
            raise HTTPException(403, "Access denied for this workspace.")
        if person.role == "viewer" and (
            method != "GET" or path.endswith(("/export", "/claims"))
        ):
            raise HTTPException(403, "This action requires a reviewer.")
        if person.role != "admin" and (path == "/api/buyer" or method == "DELETE"):
            raise HTTPException(403, "This action requires an administrator.")
    return person


class RateLimit:
    def __init__(self):
        self.lock = Lock()
        self.events = {}

    def allowed(self, identity, limit):
        now = time.monotonic()
        with self.lock:
            if len(self.events) > 5000:
                self.events = {
                    k: v for k, v in self.events.items() if v and v[-1] > now - 60
                }
                if len(self.events) > 5000 and identity not in self.events:
                    return False
            queue = self.events.setdefault(identity, deque())
            while queue and queue[0] <= now - 60:
                queue.popleft()
            if len(queue) >= limit:
                return False
            queue.append(now)
            return True
