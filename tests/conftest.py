import secrets
import uuid

import pytest
from fastapi.testclient import TestClient

from src.api import app


@pytest.fixture
def client(tmp_path, monkeypatch):
    secret = secrets.token_urlsafe(32)
    monkeypatch.setenv("APP_ADMIN_SECRET", secret)
    monkeypatch.setenv("FISCALGUARD_DB", str(tmp_path / "api.db"))
    with TestClient(
        app,
        headers={"X-Workspace": str(uuid.uuid4()), "Authorization": "Bearer " + secret},
    ) as c:
        yield c


@pytest.fixture
def receipt():
    from src.extractor import offline

    return offline("""Supplier Name: Redacted Retail
Supplier TIN: 2000123456
Buyer Name: Example Buyer
Buyer TIN: 2000654321
Invoice Date: 2026-01-01
Invoice No: A-1
Device ID: 00001234
Fiscal Day: 8
Receipt Counter: 41
Verification Code: ABCD-1234-ABCD-1234
Currency: USD
Paper 2 50.00 100.00
Subtotal: 100
VAT: 15.50
Total: 115.50""")
