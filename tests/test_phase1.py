"""Synthetic end-to-end arithmetic and review cases for Phase 1."""

import pytest

from src.extractor import offline
from src.schemas import ExtractedInvoice, LineItem
from src.validator import validate_invoice


def sale(body, subtotal="10.00", vat="1.55", total="11.55"):
    return offline(
        f"""Example
Buyer: Sample
Buyer TIN: {"2" * 10}
Supplier TIN: {"1" * 10}
Device ID: 1234
Fiscal Day: 2
Receipt Counter: 1
Verification Code: ABCDABCDABCDABCD
Invoice: TEST
Date: 2026-01-02
Currency: USD
{body}
Subtotal: {subtotal}
VAT: {vat}
Total: {total}""",
        confidence=1,
    )


@pytest.mark.parametrize("unit", ["4.33", "5.00"])
def test_inclusive_table_and_contradictions(unit):
    inv = sale(
        f"Bread 2 {unit} 10.00 standard\n15.5% 8.66 1.34 10.00", "8.66", "1.34", "10.00"
    )
    assert validate_invoice(inv).status == "APPROVED"
    inv.tax_table[0].vat = 1.33
    assert validate_invoice(inv).status == "FLAGGED"


def test_per_rate_mixed_table():
    inv = sale(
        """Bread 2 5.00 10.00 standard
Paper 1 3.00 3.00 exempt
Pencil 1 1.00 1.00 zero_rated
15.5% 8.66 1.34 10.00
Exempt 3.00 0.00 3.00
Zero-rated 1.00 0.00 1.00""",
        "12.66",
        "1.34",
        "14.00",
    )
    assert validate_invoice(inv).math_check == "MIXED_VAT_VALID"
    inv.tax_table[1].net, inv.tax_table[2].net = 1, 3
    assert validate_invoice(inv).status == "FLAGGED"


def test_printed_line_rounding_with_table():
    inv = sale(
        "A 1 0.04 0.04\nB 1 0.04 0.04\n15.5% 0.08 0.02 0.10", "0.08", "0.02", "0.10"
    )
    assert validate_invoice(inv).status == "APPROVED"
    inv.vat_amount, inv.total_amount = 0.01, 0.09
    assert validate_invoice(inv).status == "FLAGGED"


def test_adjustments_and_split_tender():
    inv = sale(
        """Bread 2 5.00 10.00
Line discount: -1.00 standard
Bill discount: -1.00 standard
Service charge: 2.00 standard
Tip: 1.00 outside_vat
Deposit: 2.00 outside_vat
Levy: 0.50 outside_vat
Rounding: -0.05
Cash USD: 10.00
Card ZWG: 200.00
Change USD: 1.00""",
        total="15.00",
    )
    assert validate_invoice(inv).status == "APPROVED"
    assert len(inv.line_items) == 8
    assert [p.currency for p in inv.payments] == ["USD", "ZWG", "USD"]
    assert inv.payments[-1].change
    assert inv.line_items[1].unit_price is None
    inv.total_amount = 15.01
    assert validate_invoice(inv).status == "FLAGGED"


def test_no_inferred_charge_tax():
    inv = sale("Bread 1 10.00 10.00\nLevy: 1.00", total="12.55")
    assert validate_invoice(inv).status == "FLAGGED"


def test_buyer_registration_scope():
    inv = sale("Bread 1 10.00 10.00")
    inv.full_tax_invoice = True
    reasons = validate_invoice(inv).failure_reasons
    assert len(reasons) == 2 and any("address" in r for r in reasons)
    inv.buyer_address, inv.supplier_vat_number = "Example Street", "TEST-S"
    inv.buyer_registered = False
    assert validate_invoice(inv).status == "APPROVED"
    inv.buyer_registered = True
    assert validate_invoice(inv).status == "FLAGGED"
    inv.buyer_vat_number = "TEST-B"
    assert validate_invoice(inv).status == "APPROVED"
    inv.document_type, inv.buyer_address, inv.buyer_vat_number = "RECEIPT", None, None
    assert validate_invoice(inv).status == "APPROVED"


def test_printed_global_and_daily_numbers_survive_storage():
    inv = sale("Bread 1 10.00 10.00\nReceipt Global No: 42")
    inv.qr_payload_raw = (
        "https://fdms.zimra.co.zw/0000001234020120260000000042" + "ABCD" * 4
    )
    assert validate_invoice(inv).status == "APPROVED"
    saved = ExtractedInvoice.model_validate_json(inv.model_dump_json())
    assert (saved.receipt_global_no, saved.receipt_counter) == (42, 1)
    saved.receipt_global_no = 41
    assert validate_invoice(saved).status == "FLAGGED"


def test_unknown_line_cannot_be_confirmed():
    inv = sale("Bread 1 10.00 10.00")
    inv.line_items.append(
        LineItem(description="Paper", quantity=1, unit_price=None, total=None)
    )
    assert validate_invoice(inv, confirmed=True).status == "FLAGGED"


def test_gross_subtotal_without_double_counting_vat():
    inv = sale("Bread 2 5.00 10.00", "10.00", "1.34", "10.00")
    assert validate_invoice(inv).status == "APPROVED"
    inv.vat_amount = 1.55
    assert validate_invoice(inv).status == "FLAGGED"


def test_missing_vat_stays_unknown_in_work_queue(tmp_path, monkeypatch):
    from backend.dashboard import invoice, summary
    from src.api import period_snapshot
    from src.ingest import Ledger

    ledger = Ledger(tmp_path / "phase1.db")
    inv = sale("Bread 2 5.00 10.00", vat="unreadable")
    monkeypatch.setattr("src.ingest.extract_invoice", lambda *_: inv)
    ledger.audit("example", b"test")
    receipts, items = period_snapshot(ledger, "2026-01")
    assert receipts[0]["state"] == "FLAGGED"
    assert items[0]["vat_amount"] is None
    assert items[0]["category"] == "Needs review"
    assert summary([invoice(r) for r in ledger.rows()], 7)["counts"]["Flagged"] == 1


def test_malformed_amount_is_not_repaired():
    inv = sale("Bread 2 5.00 10.00", vat="1,55")
    assert inv.vat_amount is None
    result = validate_invoice(inv)
    assert result.status == "FLAGGED" and result.math_discrepancy is None
