import csv
import io
import uuid
from datetime import date
from unittest.mock import patch

from openpyxl import Workbook

PERIOD = "?period=2026-01"
IMPORT = "/api/tarms/import" + PERIOD
DASH = "/api/dashboard" + PERIOD
CSV = "/api/tarms/export" + PERIOD
CLAIMS = "/api/ledger/export" + PERIOD


def upload(client, inv, i=1):
    with patch("src.ingest.extract_invoice", return_value=inv):
        result = client.post(
            "/api/audit/upload", files={"file": ("scan.pdf", f"%PDF{i}".encode())}
        )
    assert result.status_code == 200, result.text
    return result.json()


def book(*rows):
    wb = Workbook()
    for row in rows:
        wb.active.append(row)
    buf = io.BytesIO()
    wb.save(buf)
    return {"file": ("schedule.xlsx", buf.getvalue())}


def schedule(*rows):
    return {
        "file": (
            "schedule.csv",
            ("supplier_tin,invoice_number,vat_amount\n" + "\n".join(rows)).encode(),
        )
    }


def test_workbook_period_and_both_exports(client, receipt):
    for n in range(1, 5):
        inv = receipt.model_copy(
            update={"invoice_number": f"A-{n}", "receipt_counter": 40 + n}
        )
        if n == 4:
            inv.buyer_tin = None
        upload(client, inv, n)
    before = client.get(DASH).json()
    assert before["risk"]["USD"] == 46.5 and before["needs_review"]["USD"] == 15.5
    assert len(client.get(CLAIMS).text.splitlines()) == 1
    result = client.post(
        IMPORT,
        files=book(
            [
                "Supplier TIN",
                "Invoice No.",
                "Receipt Counter",
                "VAT Amount",
                "Currency",
                "Invoice Date",
            ],
            [2000123456, "A-1", 41, 15.55, "USD", date(2026, 1, 1)],
            ["2000123456", None, 42, 15.56],
            ["2000123456", "A-4", None, 15.5],
            ["1000123456", "@SUM(A1)", None, 17],
        ),
    )
    assert result.status_code == 200, result.text
    report = result.json()
    assert report == client.get(DASH).json()
    assert report["ready_to_claim"] == {"USD": 15.5, "ZiG": 0}
    assert report["risk"]["USD"] == 31 and report["needs_review"]["USD"] == 15.5
    assert len(report["trend"]) == 31 and report["trend"][0]["USD"] == 15.5
    assert client.get("/api/dashboard?period=2026-02").json()["items"] == []
    rows = {
        r["invoice_number"]: r
        for r in csv.DictReader(io.StringIO(client.get(CSV).text))
    }
    assert set(rows) == {"A-1", "A-2", "A-3", "A-4", "'@SUM(A1)"}
    for key, tag, problem, action in [
        ("A-1", "CLAIM", "None", "Claim"),
        ("A-2", "AT_RISK", "Differs: 15.56", "Review"),
        ("A-3", "AT_RISK", "Not in TaRMS", "Message supplier"),
        ("A-4", "AT_RISK", "Receipt checks failed", "Request a new fiscal invoice"),
        ("'@SUM(A1)", "UNRECOGNISED", "No unique receipt", "Upload receipt"),
    ]:
        row = rows[key]
        assert (row["tag"], row["problem"], row["next_action"]) == (
            tag,
            problem,
            action,
        )
    assert [
        r["Invoice Number"]
        for r in csv.DictReader(io.StringIO(client.get(CLAIMS).text))
    ] == ["A-1"]
    assert (
        client.get(DASH, headers={"X-Workspace": str(uuid.uuid4())}).json()["items"]
        == []
    )


def test_schedule_before_receipt_duplicates_and_replacement(client, receipt):
    row = "2000123456,A-1,15.50"
    assert (
        client.post(IMPORT, files=schedule(row)).json()["items"][0]["tag"]
        == "UNRECOGNISED"
    )
    upload(client, receipt)
    assert client.get(DASH).json()["items"][0]["tag"] == "CLAIM"
    for bad in (
        schedule("2000123456,A-1,NaN"),
        schedule("1,A-1,15.5"),
        book(["Supplier TIN", "Invoice Number", "VAT"], [2000123456, "A-1", "=1+2"]),
        book(
            ["Supplier TIN", "Invoice Number", "VAT", "Date"],
            [2000123456, "A-1", 15.5, date(2025, 1, 1)],
        ),
        {"file": ("bad.xlsx", b"bad")},
    ):
        assert client.post(IMPORT, files=bad).status_code == 422
        assert client.get(DASH).json()["items"][0]["tag"] == "CLAIM"
    result = client.post(IMPORT, files=schedule(row, row)).json()
    assert (
        result["ready_to_claim"]["USD"] == 0
        and result["items"][0]["problem"] == "Ambiguous schedule match"
    )
    client.post(IMPORT, files=schedule(row))
    receipt.receipt_counter = 48
    upload(client, receipt, 2)
    assert not any(r["tag"] == "CLAIM" for r in client.get(DASH).json()["items"])


def test_credit_export(client, receipt):
    receipt.document_type = "CREDIT_NOTE"
    receipt.line_items[0].total = receipt.subtotal = -100
    receipt.vat_amount = -15.5
    receipt.total_amount = -115.5
    upload(client, receipt)
    for currency, vat, tag in [
        ("ZiG", -15.5, "AT_RISK"),
        ("USD", 15.5, "AT_RISK"),
        ("USD", -15.5, "CLAIM"),
    ]:
        result = client.post(
            IMPORT,
            files=book(
                ["Supplier TIN", "Receipt counter", "VAT", "Currency"],
                [2000123456, 41, vat, currency],
            ),
        )
        assert result.json()["items"][0]["tag"] == tag
    assert result.json()["ready_to_claim"]["USD"] == -15.5
    assert "-15.50" in client.get(CSV).text


def test_auth_and_consent(client, monkeypatch):
    for path in (DASH, CSV, CLAIMS, "/api/ledger", "/api/exceptions", "/api/preview/1"):
        assert (
            client.get(
                path, headers={"Authorization": "Bearer " + "-" * 36}
            ).status_code
            == 401
        )
    assert client.get(DASH, headers={"X-Workspace": "-" * 36}).status_code == 422
    assert (
        client.post(IMPORT, headers={"Authorization": ""}, files=schedule()).status_code
        == 401
    )
    with patch("src.ingest.extract_invoice") as model:
        assert (
            client.post(
                "/api/audit/upload?provider=Gemini", files={"file": ("a.pdf", b"%PDF")}
            ).status_code
            == 422
        )
        model.assert_not_called()
    monkeypatch.delenv("APP_ADMIN_SECRET")
    assert client.get(DASH).status_code == 503
