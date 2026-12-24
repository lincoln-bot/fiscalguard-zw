import io
import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from decimal import Decimal
from unittest.mock import patch

import pytest
from reportlab.pdfgen.canvas import Canvas

from src.config import HARARE, get_expected_vat_rate
from src.extractor import extract_invoice, offline
from src.ingest import Ledger
from src.validator import validate_invoice

QR = "https://invoice.zimra.co.zw/0000001234010120260000000041ABCD1234ABCD1234"


@pytest.mark.parametrize(
    "day,vat", [("2024-04-01", 15), ("2025-12-31", 15), ("2026-01-01", 15.5)]
)
def test_cutover(receipt, day, vat):
    receipt.invoice_date = day
    receipt.vat_amount = vat
    receipt.total_amount = 100 + vat
    assert get_expected_vat_rate(day) == Decimal(str(vat)) / 100
    assert validate_invoice(receipt).status == "APPROVED"
    receipt.vat_amount = 30.5 - vat
    receipt.total_amount = 100 + receipt.vat_amount
    assert validate_invoice(receipt).status == "FLAGGED"


@pytest.mark.parametrize(
    "day", ["2019-01-01", "2024-03-31", "2031-01-01", "2026-02-29", "20260101"]
)
def test_bad_date(receipt, day):
    with pytest.raises(ValueError):
        get_expected_vat_rate(day)
    receipt.invoice_date = day
    assert validate_invoice(receipt).status == "FLAGGED"


def test_tomorrow():
    today = datetime.now(HARARE).date()
    get_expected_vat_rate(today + timedelta(days=1))
    with pytest.raises(ValueError):
        get_expected_vat_rate(today + timedelta(days=2))


@pytest.mark.parametrize("vat", [0, 0.01, 15, 15.49, 15.51])
def test_balanced_wrong_vat(receipt, vat):
    receipt.vat_amount = vat
    receipt.total_amount = round(100 + vat, 2)
    assert validate_invoice(receipt).math_check == "INVALID"


@pytest.mark.parametrize("tax", ["zero_rated", "exempt"])
def test_explicit_no_tax(receipt, tax):
    receipt.line_items[0].tax = tax
    receipt.vat_amount = 0
    receipt.total_amount = 100
    assert validate_invoice(receipt).status == "APPROVED"
    receipt.vat_amount = 0.01
    receipt.total_amount = 100.01
    assert validate_invoice(receipt).status == "FLAGGED"


def test_credit_note(receipt):
    receipt.document_type = "CREDIT_NOTE"
    receipt.subtotal = receipt.line_items[0].total = -100
    receipt.vat_amount = -15
    receipt.total_amount = -115
    assert validate_invoice(receipt).status == "FLAGGED"
    receipt.original_rate = 0.15
    assert validate_invoice(receipt).status == "APPROVED"
    receipt.line_items[0].unit_price = -50
    assert validate_invoice(receipt).status == "APPROVED"
    for changes in (
        {"original_rate": 0},
        {"document_type": "INVOICE", "original_rate": None},
        {"total_amount": 115},
        {"vat_amount": 15},
        {"total_amount": -114},
    ):
        assert validate_invoice(receipt.model_copy(update=changes)).status == "FLAGGED"
    receipt.line_items[0].tax = "exempt"
    receipt.vat_amount = 0
    receipt.total_amount = -100
    assert validate_invoice(receipt).status == "APPROVED"


@pytest.mark.parametrize(
    "field,value",
    [
        ("currency", "Z$"),
        ("currency", "ZWL"),
        ("buyer_name", " "),
        ("buyer_tin", None),
        ("buyer_tin", "012345678"),
        ("buyer_tin", "0000000000"),
        ("buyer_tin", "ABCDEFGHIJ"),
        ("device_id", "1"),
        ("device_id", "0000000001"),
        ("qr_payload_raw", "https://food.example/menu"),
        ("qr_payload_raw", QR + "?menu"),
        ("qr_payload_raw", QR.replace(".zw/", ".zw.evil.org/")),
        ("qr_payload_raw", QR.replace("1234", "2134", 1)),
        ("qr_payload_raw", QR.replace("0041", "0042")),
        ("qr_payload_raw", QR.replace("01012026", "02012026")),
        ("qr_payload_raw", QR[:-1] + "5"),
    ],
)
def test_invalid_identity(receipt, field, value):
    setattr(receipt, field, value)
    assert validate_invoice(receipt).status == "FLAGGED"


def test_qr_global_number(receipt):
    receipt.qr_payload_raw = QR
    assert validate_invoice(receipt).status == "APPROVED"
    receipt.receipt_global_no = 43
    assert validate_invoice(receipt).status == "FLAGGED"
    receipt.qr_payload_raw = QR.replace("0041", "0043")
    assert validate_invoice(receipt).status == "APPROVED"
    receipt.verification_code = None
    assert (
        validate_invoice(receipt).audit_summary.recommended_action
        == "Request a new fiscal invoice"
    )


def test_multiline_without_qr():
    buf = io.BytesIO()
    pdf = Canvas(buf)
    lines = """Supplier Name:
Example Vendor
TIN:
2000123456
Buyer Name:
Example Buyer
Buyer TIN:
2000654321
Invoice Number:
A-1
Date:
2026-01-01
Device ID:
00001234
Fiscal Day:
8
Receipt No:
41
Verification Code:
ABCD-1234-ABCD-1234
Currency:
USD
Paper 2 50.00 100.00
Subtotal:
100.00
VAT:
15.50
Grand Total:
115.50"""
    for i, line in enumerate(lines.splitlines()):
        pdf.drawString(20, 800 - i * 20, line)
    pdf.save()
    with patch("pytesseract.image_to_string") as ocr:
        inv = extract_invoice(buf.getvalue())
        ocr.assert_not_called()
    assert inv.supplier_tin == "2000123456" and inv.buyer_tin == "2000654321"
    assert inv.qr_payload_raw is None and validate_invoice(inv).status == "APPROVED"
    assert validate_invoice(offline(lines.replace("USD", "Z$"))).status == "FLAGGED"
    assert not offline("Buyer Name:\nBuyer TIN: 1234567890").buyer_name


def test_fiscal_race_and_review(tmp_path, receipt, monkeypatch):
    ledger = Ledger(tmp_path / "ledger.db")
    monkeypatch.setattr("src.ingest.extract_invoice", lambda *a: receipt)
    with ThreadPoolExecutor(2) as pool:
        results = list(
            pool.map(lambda b: ledger.audit("photo.jpg", b), [b"one", b"two"])
        )
    assert sorted(results) == [(1, False), (1, True)]
    receipt.device_id = "1234"
    assert ledger.audit("three", b"three", force=True) == (1, True)
    receipt.device_id = None
    id, _ = ledger.audit("four", b"four")

    def review(rev, reason="Read original"):
        return ledger.review(id, rev, receipt, edited_by="Reviewer", reason=reason)

    receipt.device_id = "1234"
    with pytest.raises(ValueError, match="Duplicate"):
        review(0)
    receipt.device_id = "1"
    with pytest.raises(ValueError):
        review(0, " ")
    assert review(0) == "FLAGGED"
    receipt.device_id = "1235"
    receipt.line_items[0].description = "A4"
    assert review(1) == "MANUALLY_APPROVED"
    with ledger.connect() as db:
        records = db.execute("SELECT * FROM audit_log ORDER BY id").fetchall()
        assert [r["field_name"] for r in records] == [
            "device_id",
            "device_id",
            "line_items[0].description",
            "state",
        ]
        assert all(
            r["invoice_id"] == id
            and r["edited_by"] == "Reviewer"
            and r["reason"] == "Read original"
            and r["timestamp"]
            for r in records
        )
        assert (
            json.loads(records[1]["old_value"]) == "1"
            and json.loads(records[1]["new_value"]) == "1235"
        )
        for sql in (
            "UPDATE audit_log SET reason='fake'",
            "DELETE FROM audit_log",
            "INSERT OR REPLACE INTO audit_log SELECT * FROM audit_log",
        ):
            with pytest.raises(sqlite3.IntegrityError):
                db.execute(sql)


def test_upgrade_legacy_ledger(tmp_path, receipt):
    path = tmp_path / "previous.db"
    legacy = receipt.model_dump(
        exclude={
            "buyer_name",
            "buyer_tin",
            "receipt_global_no",
            "document_type",
            "original_rate",
        }
    )
    legacy["line_items"][0]["tax"] = "zero"
    with sqlite3.connect(path) as db:
        db.execute("""CREATE TABLE invoices(
              id INTEGER PRIMARY KEY, workspace TEXT NOT NULL, digest TEXT NOT NULL,
              filename TEXT NOT NULL, source BLOB NOT NULL, provider TEXT NOT NULL,
              state TEXT NOT NULL, extracted TEXT, validation TEXT, revision INTEGER DEFAULT 0,
              created_at TEXT DEFAULT CURRENT_TIMESTAMP, updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
              UNIQUE(workspace,digest))""")
        db.execute(
            """INSERT INTO invoices(workspace,digest,filename,source,provider,state,extracted,validation)
                    VALUES('local','old','scan.pdf',X'00','Offline','APPROVED',?,'{}')""",
            (json.dumps(legacy),),
        )
    ledger = Ledger(path)
    (row,) = ledger.rows()
    assert row["state"] == "FLAGGED" and row["revision"] == 1
    assert "buyer tin" in row["validation"]
    assert json.loads(row["extracted"])["line_items"][0]["tax"] == "zero_rated"
    with patch("src.ingest.extract_invoice", return_value=receipt):
        assert Ledger(path).audit("new.pdf", b"duplicate") == (row["id"], True)
