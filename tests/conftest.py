import secrets

import pytest


@pytest.fixture
def auth(monkeypatch):
    secret = secrets.token_urlsafe(32)
    monkeypatch.setenv("APP_ADMIN_SECRET", secret)
    return "Bearer " + secret
