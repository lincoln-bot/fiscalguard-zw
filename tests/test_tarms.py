import csv
import io
import json
import sqlite3
import uuid
from datetime import date
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook, load_workbook

from src.api import app
from src.config import DATA
from src.schemas import ExtractedInvoice

IMPORT = "/api/tarms/import?period=2025-10"
EXPORT = "/api/tarms/export?period=2025-10"
DASH = "/api/dashboard?period=2025-10"
TRUTH = json.loads((DATA / "ground_truth.json").read_text())
HEADER = "supplier_tin,invoice_number,vat_amount\n"


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.delenv("APP_ADMIN_SECRET", raising=False)
    monkeypatch.setenv("FISCALGUARD_DB", str(tmp_path / "test.db"))
    with TestClient(app, headers={"X-Workspace": str(uuid.uuid4())}) as client:
        yield client


def scan(client, n, **changes):
    name = next(name for name in TRUTH if name.startswith(f"{n:02}-"))
    inv = ExtractedInvoice.model_validate({**TRUTH[name]["invoice"], **changes})
    with patch("src.ingest.extract_invoice", return_value=inv):
        response = client.post(
            "/api/audit/upload", files={"file": (name, f"%PDF{n}".encode())}
        )
    assert response.status_code == 200, response.text
    return response.json()


def workbook(*rows):
    book = Workbook()
    for row in rows:
        book.active.append(row)
    buf = io.BytesIO()
    book.save(buf)
    return {"file": ("input.xlsx", buf.getvalue())}


def csv_file(text):
    return {"file": ("schedule.csv", text.encode("utf-8-sig"))}


def test_excel_reconciliation_and_period_totals(client, tmp_path):
    scan(client, 1)
    scan(client, 2, invoice_date="2025-10-31")
    scan(client, 3)
    scan(client, 4)
    scan(client, 7)
    scan(client, 8, invoice_date="2025-09-30")
    scan(client, 6, invoice_date="2025-11-01")
    with sqlite3.connect(tmp_path / "test.db") as db:
        db.execute("UPDATE invoices SET created_at='2025-12-10 10:00:00'")
    result = client.post(
        IMPORT,
        files=workbook(
            [
                "Supplier TIN",
                "Invoice No.",
                "Receipt Counter",
                "Input Tax",
                "Currency",
                "Invoice Date",
            ],
            [2000000001, "ZW-2101", None, 6.20, "USD", date(2025, 10, 1)],
            ["2000000002", None, 2, 14.95, "ZWG", date(2025, 10, 31)],
            ["2000000003", "ZW-2103", 3, 31.41],
            ["2000000007", "ZW-2107", None, 15.55],
            ["2000000999", "ZW-2104", None, 204, "ZiG"],
        ),
    )
    assert result.status_code == 200, result.text
    report = result.json()
    assert client.get(DASH + "&days=1").json() == report
    assert report["total"] == 5
    assert report["ready_to_claim"] == {"USD": 6.15, "ZiG": 15}
    assert report["at_risk"] == report["risk"] == {"USD": 31.35, "ZiG": 204}
    assert report["needs_review"] == {"USD": 15.55, "ZiG": 0}
    assert len(report["trend"]) == 31
    assert report["trend"][0]["USD"] == 6.15
    assert report["trend"][-1]["ZiG"] == 15
    assert {
        item["supplier_tin"]: (item["category"], item["problem"], item["next_action"])
        for item in report["items"]
    } == {
        "2000000001": ("Ready to claim", "None", "Claim"),
        "2000000002": ("Ready to claim", "None", "Claim"),
        "2000000003": ("At risk", "Differs: 31.41", "Review"),
        "2000000004": ("At risk", "Not in TaRMS", "Message supplier"),
        "2000000007": ("Needs review", "VAT mismatch", "Review"),
        "2000000999": (
            "Unrecognised in TaRMS",
            "No uploaded receipt",
            "Upload receipt",
        ),
    }
    assert (
        client.get("/api/dashboard?period=2025-09").json()["needs_review"]["ZiG"]
        == 172.5
    )
    assert client.get("/api/dashboard?period=2025-11").json()["risk"]["ZiG"] == 127.5
    assert (
        client.get(DASH, headers={"X-Workspace": str(uuid.uuid4())}).json()["items"]
        == []
    )


def test_csv_import_and_safe_downloads(client):
    scan(client, 1, supplier_name="=SUM(A1)", invoice_number="@test")
    data = (
        HEADER
        + '2000000001,@test,6.15\n0123456789,=1+1,"1,234.50"\n2000000005, +calc,-12.50'
    )
    result = client.post(IMPORT, files=csv_file(data))
    assert result.status_code == 200, result.text
    response = client.get(EXPORT + "&format=csv")
    assert 'filename="tarms-2025-10.csv"' in response.headers["content-disposition"]
    rows = list(csv.DictReader(io.StringIO(response.text)))
    assert rows[0]["supplier_name"] == "'=SUM(A1)"
    assert rows[0]["category"] == "Ready to claim"
    assert [r["invoice_number"] for r in rows] == ["'@test", "'=1+1", "'+calc"]
    assert [r["tarms_vat"] for r in rows] == ["6.15", "1234.50", "-12.50"]
    response = client.get(EXPORT + "&format=xlsx")
    assert 'filename="tarms-2025-10.xlsx"' in response.headers["content-disposition"]
    sheet = load_workbook(io.BytesIO(response.content)).active
    assert not any(c.data_type == "f" for row in sheet for c in row)
    headers, *values = sheet.values
    rows = [dict(zip(headers, row)) for row in values]
    assert rows[0]["supplier_name"] == "=SUM(A1)"
    assert rows[0]["vat_amount"] == 6.15
    assert rows[1]["supplier_tin"] == "0123456789"
    assert rows[1]["invoice_number"] == "=1+1"
    assert rows[1]["tarms_vat"] == 1234.5
    assert rows[2]["tarms_vat"] == -12.5


def test_recalculate_after_scan_review_rejection_and_reimport(client):
    response = client.post(
        IMPORT, files=csv_file("TIN,Receipt Counter,VAT\n2000000001,1,6.15")
    )
    assert response.json()["items"][0]["category"] == "Unrecognised in TaRMS"
    row = scan(client, 1, buyer_name=None)
    assert client.get(DASH).json()["needs_review"]["USD"] == 6.15
    edit = {
        "revision": 0,
        "edited": {**row["extracted"], "buyer_name": "Buyer"},
        "edited_by": "Reviewer",
        "reason": "Checked buyer name against receipt",
    }
    assert (
        client.post(f"/api/exceptions/{row['id']}/resolve", json=edit).status_code
        == 200
    )
    assert "Ready to claim" in client.get(EXPORT).text
    other = scan(client, 7)
    client.post(
        f"/api/exceptions/{other['id']}/resolve", json={"revision": 0, "edited": None}
    )
    result = client.post(IMPORT, files=csv_file(HEADER + "2000000001,ZW-2101,6.09"))
    assert len(result.json()["items"]) == 1
    assert result.json()["items"][0]["problem"] == "Differs: 6.09"
    assert "Differs: 6.09" in client.get(EXPORT).text


def test_ambiguous_match_never_claimed(client):
    scan(client, 1)
    result = client.post(
        IMPORT, files=csv_file(HEADER + "2000000001,ZW-2101,6.15\n" * 2)
    )
    assert result.json()["ready_to_claim"]["USD"] == 0
    assert result.json()["items"][0]["next_action"] == "Review"
    assert len(result.json()["items"]) == 3
    assert result.json()["risk"]["USD"] == 6.15


def test_invalid_upload_preserves_prior_schedule(client):
    good = client.post(IMPORT, files=csv_file(HEADER + "2000000001,ZW-2101,6.15"))
    assert good.status_code == 200
    for bad in (
        csv_file(""),
        csv_file("TIN,VAT\n2000000001,6"),
        csv_file(HEADER + "2000000001,ZW-2101,NaN"),
        csv_file(HEADER + "2000000001,ZW-2101,6.15\n2000000002,,1"),
        workbook(["TIN", "Invoice Number", "VAT"], [2000000001, "A", "=1+1"]),
        workbook(
            ["TIN", "Invoice Number", "VAT", "Date"],
            [2000000001, "A", 6, date(2025, 11, 1)],
        ),
        {"file": ("broken.xlsx", b"private data")},
    ):
        assert client.post(IMPORT, files=bad).status_code == 422
        assert client.get(DASH).json() == good.json()
    assert client.get("/api/dashboard?period=2025-13").status_code == 422
    assert client.get(EXPORT + "&format=pdf").status_code == 422


def test_optional_auth_and_workspace_validation(client, monkeypatch):
    assert client.get(DASH, headers={"X-Workspace": "-" * 36}).status_code == 422
    secret = str(uuid.uuid4())
    monkeypatch.setenv("APP_ADMIN_SECRET", secret)
    assert client.get("/").status_code == 200
    for path in (DASH, EXPORT, "/api/ledger", "/api/exceptions"):
        assert client.get(path).status_code == 401
        assert (
            client.get(
                path, headers={"Authorization": "Bearer " + "-" * 36}
            ).status_code
            == 401
        )
        assert (
            client.get(path, headers={"Authorization": f"Bearer {secret}"}).status_code
            == 200
        )
    assert client.post(IMPORT, files=csv_file(HEADER)).status_code == 401
    monkeypatch.setenv("APP_ADMIN_SECRET", "-" * 36)
    assert (
        client.get(DASH, headers={"Authorization": "Bearer " + "-" * 36}).status_code
        == 503
    )


def test_period_replacement_isolated_and_currency_checked(client):
    scan(client, 1)
    mismatch = client.post(
        IMPORT,
        files=csv_file("TIN,Receipt Counter,VAT,Currency\n2000000001,1,6.15,ZiG"),
    )
    assert mismatch.json()["items"][0]["problem"] == "Currency differs"
    files = csv_file(HEADER + "2000000001,ZW-2101,6.15")
    other = {"X-Workspace": str(uuid.uuid4())}
    assert client.post(IMPORT, headers=other, files=files).status_code == 200
    assert (
        client.post("/api/tarms/import?period=2025-11", files=files).status_code == 200
    )
    assert client.get(DASH).json() == mismatch.json()
    assert "Unrecognised in TaRMS" in client.get(EXPORT, headers=other).text


def test_error_log_omits_private_fields(client, caplog):
    with (
        patch("src.api.period_snapshot", side_effect=RuntimeError("sensitive value")),
        TestClient(app, headers=client.headers, raise_server_exceptions=False) as safe,
    ):
        response = safe.get(DASH)
    assert response.status_code == 500
    assert "RuntimeError" in caplog.text
    assert "sensitive value" not in caplog.text + response.text
    assert client.headers["X-Workspace"] not in caplog.text


def test_flagged_receipt_details_and_review_safeguards(client):
    row = scan(client, 1, buyer_tin=None, confidence_score=0.52)
    assert row["period"] == "2025-10"
    report = client.get(DASH).json()
    assert not report["schedule_imported"]
    (item,) = report["items"]
    assert item["problem"] == "Missing buyer TIN"
    assert item["next_action"] == "Request new invoice"
    assert "Missing buyer TIN" in client.get(EXPORT).text

    detail = f"/api/ledger/{row['id']}"
    assert (
        client.get(detail, headers={"X-Workspace": str(uuid.uuid4())}).status_code
        == 404
    )
    url = f"/api/exceptions/{row['id']}/resolve"
    edited = {**row["extracted"], "buyer_tin": "2000123456", "confidence_score": 1}
    body = {"revision": 0, "edited": edited}
    for metadata in [
        {},
        {"edited_by": "Tariro"},
        {"reason": "Checked original"},
        {"edited_by": "  ", "reason": "Checked original"},
        {"edited_by": "Tariro", "reason": "  "},
    ]:
        assert client.post(url, json={**body, **metadata}).status_code == 422
    assert client.get(detail).json()["revision"] == 0
    body.update(edited_by="Tariro", reason="Checked original")
    result = client.post(url, json=body).json()
    assert result["extracted"]["confidence_score"] == 0.52
    assert result["state"] == "FLAGGED"
    assert client.get(DASH).json()["items"][0]["problem"] == "Low extraction confidence"
