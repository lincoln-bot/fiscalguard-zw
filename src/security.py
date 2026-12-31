"""Personal, randomly generated account tokens. Store only the digest server-side."""

import hashlib
import hmac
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


def registry():
    raw = os.getenv("FISCALGUARD_ACCOUNTS")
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
    key = os.getenv("FISCALGUARD_DB_KEY", "")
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
    try:
        accounts = registry()
        db_key()
    except (OSError, ValueError):
        raise HTTPException(
            503, "Account or storage configuration unavailable."
        ) from None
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
