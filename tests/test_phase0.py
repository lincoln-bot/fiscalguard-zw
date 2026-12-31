"""Synthetic reproductions. Use --runxfail to see the original failures."""
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from pydantic import ValidationError

from src.api import app
from src.extractor import decode_qr, offline
from src.schemas import ExtractedInvoice, LineItem
from src.validator import parse_fdms_qr, validate_invoice


def gap(reason):
    return pytest.mark.xfail(strict=True, raises=AssertionError, reason=reason)


@pytest.fixture
def invoice():
    return ExtractedInvoice(
        invoice_number="TEST", invoice_date="2026-01-02", supplier_name="Example",
        supplier_tin="1" * 10, buyer_name="Sample", buyer_tin="2" * 10,
        device_id="1234", fiscal_day=2, receipt_counter=1,
        verification_code="ABCD" * 4, currency="USD", confidence_score=1,
        line_items=[LineItem(description="Bread", quantity=2, unit_price=5, total=10)],
        subtotal=10, vat_amount=1.55, total_amount=11.55,
    )


def test_exclusive_and_wrong_tax_control(invoice):
    assert validate_invoice(invoice).math_check == "VALID"
    invoice.vat_amount = 2
    invoice.total_amount = 12
    assert validate_invoice(invoice).math_check == "INVALID"


@gap("Gross unit price treated as net")
def test_inclusive(invoice):
    invoice.subtotal, invoice.vat_amount, invoice.total_amount = 8.66, 1.34, 10
    result = validate_invoice(invoice)
    assert result.math_check == "VALID", result.failure_reasons


@gap("Per-line cent rounding differs from aggregate")
def test_line_rounding(invoice):
    invoice.line_items = [
        LineItem(description=item, quantity=1, unit_price=.04, total=.04)
        for item in ("A", "B")
    ]
    invoice.subtotal, invoice.vat_amount, invoice.total_amount = .08, .02, .10
    assert validate_invoice(invoice).math_check == "VALID"


@gap("Printed tax breakdown disappears")
def test_tax_table():
    data = offline("VAT SUMMARY\nRate Net VAT Gross\n15.5% 8.66 1.34 10.00").model_dump()
    assert any("1.34" in str(value) for value in data.values())


@pytest.mark.parametrize("label", ["Line discount", "Bill discount", "Rounding"])
@gap("Negative adjustments rejected on ordinary sales")
def test_adjustment(invoice, label):
    data = invoice.model_dump()
    data["line_items"].append(dict(description=label, quantity=1, unit_price=-.01, total=-.01))
    try:
        ExtractedInvoice.model_validate(data)
    except ValidationError as exc:
        raise AssertionError(str(exc)) from exc


@pytest.mark.parametrize("label", ["Service charge", "Levy", "Tip", "Deposit"])
@gap("Labelled amounts dropped")
def test_charge(label):
    parsed = offline(f"Example\n{label}: 3.27")
    assert "3.27" in str(parsed.model_dump())


@pytest.mark.parametrize("label", ["Cash USD", "Card ZWG", "Change"])
@gap("Payment rows treated as goods")
def test_tender(label):
    assert not offline(f"Example\n{label} 1 10.00 10.00").line_items


@gap("Global number compared with daily counter")
def test_distinct_numbers(invoice):
    invoice.qr_payload_raw = "https://fdms.zimra.co.zw/0000001234020120260000000042" + "ABCD"*4
    result = validate_invoice(invoice)
    assert not any("counter" in error for error in result.failure_reasons)
    assert invoice.model_dump().get("receipt_global_no") == 42


@gap("Specification example not recognized")
def test_spec_example():
    url = "https://invoice.zimra.co.zw/0000000322040420230000001332C10B0476B3B14678"
    assert parse_fdms_qr(url) == (322, 1332)


@pytest.mark.parametrize("field,label,value", [
    ("supplier_vat_number", "Supplier VAT No", "TEST-S"),
    pytest.param("buyer_vat_number", "Buyer VAT No", "TEST-B", marks=gap("Buyer VAT")),
    pytest.param("buyer_address", "Buyer Address", "Example Street", marks=gap("Address")),
])
def test_details(field, label, value):
    assert offline(f"Example\n{label}: {value}").model_dump().get(field) == value


SLIP = """Example
INV #: DEMO-42
DATE: 02/11/2026 14:33
BREAD 2 @ 5.00 10.00 A
A = Standard
VAT 15.5% 1.34"""


@pytest.mark.parametrize("field,expected", [
    ("invoice_number", "DEMO-42"), ("invoice_date", "2026-11-02"),
    ("vat_amount", 1.34),
    ("line_items", [LineItem(description="BREAD", quantity=2, unit_price=5, total=10)]),
])
@gap("POS layout")
def test_slip(field, expected):
    assert getattr(offline(SLIP), field) == expected


@pytest.mark.parametrize("field", ["subtotal", "vat_amount", "total_amount"])
@gap("Unknown amounts become zero")
def test_unknown(field):
    assert getattr(offline("Example"), field) is None


@gap("Space grouping")
def test_grouping():
    assert offline("Example\nTotal: 1 234.56").total_amount == 1234.56


def test_existing_formats():
    parsed = offline("Example\nCurrency: ZWG\nTotal:\n1,234.56")
    assert (parsed.currency, parsed.total_amount) == ("ZiG", 1234.56)


@gap("Only document confidence")
def test_confidence():
    assert offline(SLIP).model_dump().get("field_confidence")


@gap("No QR retry after a miss")
def test_qr_retry(monkeypatch):
    attempts = []
    def miss(image, **kwargs):
        attempts.append(image.size)
        return []
    monkeypatch.setattr("pyzbar.pyzbar.decode", miss)
    decode_qr(Image.new("RGB", (800, 1200)))
    assert len(attempts) > 1


@gap("Workspace ID permits anonymous ledger reads")
def test_private_ledger(tmp_path, monkeypatch, auth):
    monkeypatch.setenv("FISCALGUARD_DB", str(tmp_path / "test.db"))
    with TestClient(app, headers={"X-Workspace": str(uuid4())}) as client:
        assert client.get("/api/ledger").status_code in (401, 403)


@gap("Two-line item")
def test_two_lines():
    lines = offline("Example\nBREAD\n2 @ 5.00 10.00").line_items
    assert lines and lines[0].description == "BREAD"


@gap("No raw transcription in extraction result")
def test_raw_review():
    assert "Cashier: SAMPLE" in str(offline("Example\nCashier: SAMPLE").model_dump())


@gap("Missing VAT can pass as printed zero")
def test_omitted_vat_review(invoice):
    text = f"""Example
Buyer: Sample
Buyer TIN: {invoice.buyer_tin}
Supplier TIN: {invoice.supplier_tin}
Device ID: 1234
Fiscal Day: 2
Receipt Counter: 1
Verification Code: {invoice.verification_code}
Invoice: TEST
Date: 2026-01-02
Currency: USD
Example 2 5.00 10.00 exempt
Subtotal: 10.00
Total: 10.00"""
    printed = offline(text + "\nVAT: 0.00", confidence=1)
    assert validate_invoice(printed).status == "APPROVED"
    missing = offline(text, confidence=1)
    result = validate_invoice(missing)
    assert result.status == "FLAGGED", result
