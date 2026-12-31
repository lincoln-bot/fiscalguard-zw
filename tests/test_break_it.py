"""Adversarial local screening tests. No real supplier data or provider calls."""

import json
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from decimal import Decimal
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from pydantic import ValidationError
from pypdf import PdfWriter
from reportlab.pdfgen.canvas import Canvas

from src.api import app
from src.config import HARARE, REQUIRED_FDMS_FIELDS, vat_rate
from src.errors import InvalidDocument
from src.extractor import extract_invoice, offline, online, render_document
from src.ingest import Ledger
from src.schemas import ExtractedInvoice, LineItem
from src.validator import validate_invoice


def invoice(**changes):
    data = {
        "document_type": "TAX_INVOICE",
        "supplier_name": "Redacted Supplier",
        "supplier_tin": "2000123456",
        "buyer_name": "Synthetic Buyer",
        "buyer_tin": "0123456789",
        "invoice_number": "TEST-42",
        "invoice_date": "2026-01-01",
        "device_id": "001234",
        "receipt_counter": 42,
        "fiscal_day": 11,
        "verification_code": "1234ABCD5678EF90",
        "line_items": [
            {"description": "Paper", "quantity": 2, "unit_price": 50, "total": 100}
        ],
        "currency": "USD",
        "subtotal": 100,
        "vat_amount": 15.50,
        "total_amount": 115.50,
        "confidence_score": 0.99,
    }
    return ExtractedInvoice.model_validate(data | changes)


QR = "https://fdms.zimra.co.zw/00000012340101202600000000421234ABCD5678EF90"


def test_permissive_pdf_stack_and_license():
    root = Path(__file__).resolve().parents[1]
    for path in (root / "requirements.txt", root / "backend/requirements.txt"):
        deps = path.read_text().lower()
        assert "pypdf" in deps and "pdfplumber" in deps
        assert not any(lib in deps for lib in ("pymupdf", "fitz", "pdf2image"))
    license_text = (root / "LICENSE").read_text()
    assert license_text.startswith("MIT License")
    assert "Permission is hereby granted, free of charge" in license_text


@pytest.mark.parametrize("mode", ["encrypted", "empty", "oversized"])
def test_reject_unsafe_pdf_before_rendering(mode):
    pdf = PdfWriter()
    if mode != "empty":
        pdf.add_blank_page(width=5000, height=5000)
    if mode == "encrypted":
        pdf.encrypt("synthetic")
    buf = BytesIO()
    pdf.write(buf)
    with (
        patch("pdfplumber.page.Page.to_image") as render,
        pytest.raises(InvalidDocument),
    ):
        render_document(buf.getvalue())
    render.assert_not_called()


@pytest.mark.parametrize(
    "issued,rate",
    [("2024-04-01", "0.15"), ("2025-12-31", "0.15"), ("2026-01-01", "0.155")],
)
def test_rate_by_issue_date(issued, rate):
    assert vat_rate(date.fromisoformat(issued)) == Decimal(rate)
    correct = 15 if rate == "0.15" else 15.5
    for vat in [15, 15.5]:
        inv = invoice(invoice_date=issued, vat_amount=vat, total_amount=100 + vat)
        assert (validate_invoice(inv).status == "APPROVED") == (vat == correct)


def test_date_window():
    today = datetime.now(HARARE).date()
    tomorrow = today + timedelta(days=1)
    vat = 15.5 if tomorrow.year >= 2026 else 15
    inv = invoice(invoice_date=str(tomorrow), vat_amount=vat, total_amount=100 + vat)
    assert validate_invoice(inv).status == "APPROVED"
    for bad in ("2024-03-31", "2025-02-29", str(today + timedelta(days=2))):
        result = validate_invoice(invoice(invoice_date=bad))
        assert result.status == "FLAGGED"
        assert any("date" in reason for reason in result.failure_reasons)


@pytest.mark.parametrize("vat", [0, 0.01, 7.75, 15, 15.49])
def test_underpaid_balanced_vat(vat):
    result = validate_invoice(invoice(vat_amount=vat, total_amount=100 + vat))
    assert result.math_check == "INVALID"
    assert result.status == "FLAGGED"
    assert "VAT mismatch" in result.failure_reasons[0]


@pytest.mark.parametrize("tax", ["zero_rated", "exempt"])
def test_explicit_line_classification_and_sums(tax):
    inv = invoice(vat_amount=0, total_amount=100)
    inv.line_items[0].tax = tax
    assert validate_invoice(inv).status == "APPROVED"
    inv.line_items.append(
        LineItem(description="Delivery", quantity=1, unit_price=10, total=10)
    )
    inv.subtotal = inv.total_amount = 110
    assert validate_invoice(inv).status == "FLAGGED"
    inv.vat_amount, inv.total_amount = 1.55, 111.55
    assert validate_invoice(inv).math_check == "MIXED_VAT_VALID"
    inv.line_items[0].total = 100.01
    assert validate_invoice(inv).status == "FLAGGED"


@pytest.mark.parametrize("signed_lines", [True, False])
def test_credit_note(signed_lines):
    amounts = {"subtotal": -100, "vat_amount": -15.50, "total_amount": -115.50}
    with pytest.raises(ValidationError):
        invoice(**amounts)
    inv = invoice(
        **amounts, document_type="CREDIT_NOTE", buyer_tin=None, buyer_name=None
    )
    if signed_lines:
        inv.line_items[0].total = -100
    assert validate_invoice(inv).status == "APPROVED"
    inv.vat_amount, inv.total_amount = 0, -100
    assert validate_invoice(inv).status == "FLAGGED"


@pytest.mark.parametrize(
    "token,canonical",
    [
        ("$", "USD"),
        ("US$", "USD"),
        ("USD", "USD"),
        ("ZiG", "ZiG"),
        ("ZWG", "ZiG"),
    ],
)
def test_currency_in_text_and_schema(token, canonical):
    assert offline(f"Total:\n{token}115.50").currency == canonical
    assert invoice(currency=token).currency == canonical


@pytest.mark.parametrize("token", ["Z$", "ZWL", "zwl", "ZAR", "USD$", "ZiG$", "U.S.D"])
def test_reject_currency(token):
    assert validate_invoice(invoice(currency=token)).status == "FLAGGED"
    if token.upper() in {"Z$", "ZWL"}:
        parsed = offline(f"Currency: USD\nTotal: {token}115.50")
        assert parsed.currency.upper() == token.upper()
        assert parsed.total_amount == 115.50


@pytest.mark.parametrize(
    "changes",
    [
        {"buyer_name": " "},
        {"buyer_name": None},
        {"buyer_tin": None},
        {"buyer_tin": "123456789"},
        {"buyer_tin": "0000000000"},
        {"buyer_tin": "0123456789X"},
        {"buyer_tin": "１２３４５６７８９０"},
    ],
)
def test_tax_invoice_buyer(changes):
    assert validate_invoice(invoice(**changes)).status == "FLAGGED"
    assert (
        validate_invoice(invoice(**changes, document_type="RECEIPT")).status
        == "APPROVED"
    )


@pytest.mark.parametrize(
    "payload",
    [
        "https://restaurant.example/menu",
        "FG1:" + invoice().model_dump_json(),
        QR.replace("https:", "http:"),
        QR.replace(".zw/", ".zw.evil.example/"),
        QR.replace(".zw/", ".zw@evil.example/"),
        QR.replace("01012026", "31022026"),
        QR[:-1],
        QR + "?device_id=1234",
        QR + "#extra",
        QR.replace("EF90", "XYZW"),
        "https://fdms.zimra.co.zw/receipt/12345678",
    ],
)
def test_spoofed_qr_cannot_verify(payload):
    result = validate_invoice(invoice(verification_code=None, qr_payload_raw=payload))
    assert result.status == "FLAGGED"
    assert "verification code" in " ".join(result.failure_reasons)


@pytest.mark.parametrize(
    "field,value", [("device_id", "1235"), ("receipt_global_no", 43)]
)
def test_qr_requires_printed_match_even_with_printed_code(field, value):
    inv = invoice(qr_payload_raw=QR, verification_code=None)
    assert validate_invoice(inv).status == "APPROVED"
    inv.verification_code = "1234ABCD5678EF90"
    setattr(inv, field, value)
    result = validate_invoice(inv)
    assert result.status == "FLAGGED"
    assert field.replace("_", " ") in " ".join(result.failure_reasons)


@pytest.mark.parametrize("field", REQUIRED_FDMS_FIELDS)
def test_missing_fiscal_action(field):
    inv = invoice(**{field: None}, confidence_score=0)
    assert (
        validate_invoice(inv).audit_summary.recommended_action
        == "Request a new fiscal invoice"
    )


def test_multiline_text_and_pdf_no_qr():
    lines = [
        "Supplier Name:",
        "Redacted Supplier",
        "TIN:",
        "2000123456",
        "Buyer Name:",
        "Synthetic Buyer",
        "Buyer TIN:",
        "0123456789",
        "Invoice No:",
        "TEST-42",
        "Date:",
        "2026-01-01",
        "Currency:",
        "US$",
        "Fiscal Device:",
        "001234",
        "Fiscal Day:",
        "11",
        "Counter:",
        "42",
        "Verification Code:",
        "1234ABCD5678EF90",
        "Paper 2 50.00 100.00",
        "Subtotal:",
        "100.00",
        "VAT:",
        "15.50",
        "Grand Total:",
        "115.50",
    ]
    buf = BytesIO()
    pdf = Canvas(buf)
    for index, line in enumerate(lines):
        pdf.drawString(40, 780 - index * 20, line)
    pdf.save()
    with (
        patch("src.extractor.decode_qr", return_value=None),
        patch("src.extractor._ocr", return_value=("", 0.6)) as ocr,
    ):
        parsed = extract_invoice(buf.getvalue())
        ocr.assert_called_once()
    metadata = {"raw_text", "field_confidence"}
    assert (
        parsed.model_dump(exclude=metadata)
        == offline("\r\n".join(lines)).model_dump(exclude=metadata)
        == invoice(confidence_score=0.6).model_dump(exclude=metadata)
    )
    assert parsed.raw_text.splitlines() == lines
    assert not offline("Buyer Name:\nBuyer TIN: 0123456789").buyer_name


def test_printed_credit_note_and_exemption():
    inv = offline(
        "CREDIT NOTE\nBooks 1 100.00 100.00 exempt\nSubtotal:\n-100.00\nVAT: 0\nTotal: US$-100.00"
    )
    assert inv.document_type == "CREDIT_NOTE"
    assert inv.subtotal == inv.total_amount == -100
    assert inv.line_items[0].tax == "exempt"


def test_groq_to_gemini_preserves_zero(monkeypatch):
    monkeypatch.setenv("OPENAI_BASE_URL", "https://api.groq.com/openai/v1")
    monkeypatch.delenv("OPENAI_MODEL", raising=False)
    monkeypatch.setenv("OPENAI_API_KEY", "mock")
    monkeypatch.setenv("GEMINI_API_KEY", "mock")
    with patch("openai.OpenAI") as primary, patch("google.genai.Client") as fallback:
        groq = primary.return_value.__enter__.return_value.chat.completions.create
        gemini = fallback.return_value.__enter__.return_value.models.generate_content
        groq.side_effect = RuntimeError("offline")
        gemini.return_value.text = invoice(confidence_score=0).model_dump_json()
        inv = online(Image.new("RGB", (20, 20)), "OpenAI")
    assert groq.call_args.kwargs["model"] == "qwen/qwen3.8-27b"
    gemini.assert_called_once()
    assert gemini.call_args.kwargs["model"] == "gemini-3.8-flash"
    assert inv.confidence_score == 0
    assert validate_invoice(inv).status == "FLAGGED"


def test_half_cent_vat_rounds_up():
    inv = invoice(
        invoice_date="2025-12-31",
        subtotal=40.90,
        vat_amount=6.14,
        total_amount=47.04,
        line_items=[
            {"description": "Paper", "quantity": 1, "unit_price": 40.90, "total": 40.90}
        ],
    )
    assert validate_invoice(inv).status == "APPROVED"
    inv.vat_amount, inv.total_amount = 6.13, 47.03
    assert validate_invoice(inv).status == "FLAGGED"


def test_atomic_fiscal_dedup_and_sha(tmp_path):
    path = tmp_path / "ledger.db"
    ledger = Ledger(path)
    with patch("src.ingest.extract_invoice", return_value=invoice()) as extract:
        with ThreadPoolExecutor(max_workers=3) as pool:
            results = list(
                pool.map(lambda n: ledger.audit(f"{n}.png", bytes([n])), range(3))
            )
        assert sorted(results) == [(1, False), (1, True), (1, True)]
        data = ledger.source(1)
        extract.reset_mock()
        assert ledger.audit("rename", data) == (1, True)
        extract.assert_not_called()
        assert Ledger(path, "other").audit("other", data)[1] is False
        extract.return_value = invoice(device_id="1234")
        assert Ledger(path).audit("different", b"another") == (1, True)
        for i, changes in enumerate(
            [
                {"supplier_tin": "2000123457"},
                {"device_id": "1235"},
                {"receipt_counter": 43},
                {"device_id": None},
                {"device_id": None},
            ]
        ):
            extract.return_value = invoice(**changes)
            assert ledger.audit("unique", f"slip-{i}".encode())[1] is False
    assert len(ledger.rows()) == 6


def test_review_collision_and_force_rescan(tmp_path):
    ledger = Ledger(tmp_path / "ledger.db")
    with patch(
        "src.ingest.extract_invoice",
        side_effect=[invoice(), invoice(device_id=None), invoice()],
    ):
        first, _ = ledger.audit("one", b"1")
        other, _ = ledger.audit("two", b"2")
        with pytest.raises(ValueError, match="Duplicate"):
            ledger.review(other, 0, invoice())
        assert ledger.audit("two", b"2", force=True) == (first, True)
        assert ledger.rows()[0]["revision"] == 0
        assert ledger.rows()[0]["state"] == "FLAGGED"


@pytest.mark.parametrize(
    "field,value",
    [
        ("device_id", "1"),
        ("device_id", "000001"),
        ("device_id", "A1234"),
        ("supplier_tin", "123"),
        ("buyer_tin", "01234X6789"),
        ("verification_code", "tiny"),
        ("receipt_counter", 0),
        ("fiscal_day", -1),
    ],
)
def test_invalid_edits_are_atomic(tmp_path, field, value):
    ledger = Ledger(tmp_path / "ledger.db")
    with patch("src.ingest.extract_invoice", return_value=invoice(confidence_score=0)):
        key, _ = ledger.audit("slip", b"photo")
    assert ledger.rows()[0]["state"] == "FLAGGED"
    with pytest.raises(ValueError, match=field):
        ledger.review(key, 0, invoice(**{field: value}))
    assert ledger.rows()[0]["revision"] == 0
    with ledger.connect() as db:
        assert not db.execute("SELECT * FROM audit_log").fetchall()


def test_review_logs_each_field_and_preserves_qr(tmp_path, monkeypatch, auth):
    path = tmp_path / "ledger.db"
    monkeypatch.setenv("FISCALGUARD_DB", str(path))
    workspace = "a" * 36
    ledger = Ledger(path, workspace)
    ledger.configure_buyer("0123456789")
    original = invoice(buyer_name=None, buyer_tin="123", qr_payload_raw=QR)
    with patch("src.ingest.extract_invoice", return_value=original):
        key, _ = ledger.audit("invoice", b"scan")
    edited = invoice().model_dump()
    edited["line_items"][0]["description"] = "Paper roll"
    edited["qr_payload_raw"] = "https://example.org/menu"
    body = {
        "revision": 0,
        "edited": edited,
        "edited_by": "reviewer-7",
        "reason": "Verified original",
    }
    with TestClient(
        app, headers={"Authorization": auth, "X-Workspace": workspace}
    ) as client:
        url = f"/api/exceptions/{key}/resolve"
        response = client.post(url, json=body)
        assert response.json()["state"] == "MANUALLY_APPROVED"
        assert response.json()["extracted"]["qr_payload_raw"] == QR
        assert client.post(url, json=body).status_code == 409
    with ledger.connect() as db:
        records = db.execute("SELECT * FROM audit_log").fetchall()
    assert len(records) == 3
    for row in records:
        assert row["invoice_id"] == key and row["timestamp"]
        assert (row["edited_by"], row["reason"]) == ("reviewer-7", "Verified original")
    values = {r["field_name"]: (r["old_value"], r["new_value"]) for r in records}
    assert values["buyer_name"] == (None, "Synthetic Buyer")
    assert values["buyer_tin"] == ("123", "0123456789")
    old, new = values["line_items"]
    assert json.loads(old) == original.model_dump()["line_items"]
    assert json.loads(new) == edited["line_items"]


def evaluate_batch():
    """Use high-confidence, balanced synthetic controls and one faulty rule per variant."""
    approved = 0
    invalid = 0
    false_approvals = []
    for issued, vat in [("2024-04-01", 15), ("2025-12-31", 15), ("2026-01-01", 15.5)]:
        for currency in ("$", "US$", "USD", "ZWG", "ZiG"):
            control = invoice(
                invoice_date=issued,
                currency=currency,
                vat_amount=vat,
                total_amount=100 + vat,
            )
            approved += validate_invoice(control).status == "APPROVED"
            cases = [
                {"vat_amount": 0, "total_amount": 100},
                {"vat_amount": 1, "total_amount": 101},
                {"vat_amount": vat - 0.01, "total_amount": 100 + vat - 0.01},
                {"invoice_date": "2024-03-31"},
                {"buyer_tin": None},
                {"buyer_name": ""},
                {"currency": "ZWL"},
                {"currency": "Z$"},
                {"device_id": "1"},
                {
                    "verification_code": None,
                    "qr_payload_raw": "https://example.com/menu",
                },
                {"qr_payload_raw": QR, "device_id": "001235"},
                {"qr_payload_raw": QR, "receipt_global_no": 41},
                {"confidence_score": 0},
                {"total_amount": 200},
                {"line_items": []},
            ]
            for changes in cases:
                invalid += 1
                candidate = ExtractedInvoice.model_validate(
                    control.model_dump() | changes
                )
                if validate_invoice(candidate).status == "APPROVED":
                    false_approvals.append((issued, currency, changes))
    return approved, invalid, false_approvals


def test_bulk_no_false_approvals():
    approved, invalid, false_approvals = evaluate_batch()
    assert (approved, invalid) == (15, 225)
    assert len(false_approvals) == 0, false_approvals


def test_zero_vat_requires_explicit_qualifying_lines_even_for_small_sales():
    inv = invoice(
        subtotal=0.01,
        vat_amount=0,
        total_amount=0.01,
        line_items=[
            {"description": "Sample", "quantity": 1, "unit_price": 0.01, "total": 0.01}
        ],
    )
    assert validate_invoice(inv).status == "FLAGGED"
    inv.line_items[0].tax = "zero"
    assert validate_invoice(inv).status == "FLAGGED"
    inv.line_items[0].tax = "zero_rated"
    assert validate_invoice(inv).status == "APPROVED"


def test_logged_rejection_and_partial_review(tmp_path):
    ledger = Ledger(tmp_path / "ledger.db")
    original = invoice(buyer_name=None, device_id=None)
    with patch("src.ingest.extract_invoice", return_value=original):
        key, _ = ledger.audit("invoice", b"scan")
    assert ledger.review(key, 0, invoice(device_id=None)) == "FLAGGED"
    assert (
        ledger.review(key, 1, None, edited_by="clerk", reason="No device") == "REJECTED"
    )
    with ledger.connect() as db:
        rows = db.execute(
            "SELECT field_name, edited_by, reason, new_value FROM audit_log ORDER BY rowid"
        )
        assert list(map(tuple, rows)) == [
            ("buyer_name", "unspecified", "Manual review", "Synthetic Buyer"),
            ("state", "clerk", "No device", "REJECTED"),
        ]


@pytest.mark.parametrize("payload", [QR.replace("01012026", "02012026"), QR[:-1] + "1"])
def test_qr_contradictions(payload):
    assert validate_invoice(invoice(qr_payload_raw=payload)).status == "FLAGGED"


def test_distinct_vat_registration():
    inv = offline("VAT Reg: 987654321\nTIN: 2000123456")
    assert inv.supplier_vat_number == "987654321" and inv.supplier_tin == "2000123456"
