"""Evaluate actual receipt files and adversarial variants independently of extraction."""

import json

from src.config import DATA, SAMPLES
from src.extractor import extract_invoice
from src.schemas import ExtractedInvoice
from src.tarms import reconcile
from src.validator import validate_invoice


def variants(invoice):
    for name, changes in [
        ("missing buyer", {"buyer_name": ""}),
        ("invalid buyer TIN", {"buyer_tin": "9999"}),
        ("legacy currency", {"currency": "Z$"}),
        ("retired currency", {"currency": "ZWL"}),
        ("wrong rate", {"invoice_date": "2026-01-01"}),
        ("balanced zero", {"vat_amount": 0, "total_amount": invoice.subtotal}),
        (
            "balanced low",
            {"vat_amount": 0.01, "total_amount": round(invoice.subtotal + 0.01, 2)},
        ),
        ("bad total", {"total_amount": invoice.total_amount + 1}),
        ("bad device", {"device_id": "1"}),
        ("no confidence", {"confidence_score": 0}),
        ("restaurant", {"qr_payload_raw": "https://example.org/menu"}),
        ("no code", {"verification_code": None}),
        ("bad credit", {"document_type": "CREDIT_NOTE"}),
    ]:
        yield name, invoice.model_copy(update=changes)


def test_bulk_eval():
    truth = json.loads((DATA / "ground_truth.json").read_text())
    cases = []
    for name, record in truth.items():
        good = record["expected_status"] == "APPROVED"
        cases.append((name, extract_invoice((SAMPLES / name).read_bytes()), good))
        if good:
            original = ExtractedInvoice.model_validate(record["invoice"])
            cases.extend(
                (name + " " + fault, inv, False) for fault, inv in variants(original)
            )
    false_approvals = []
    false_rejections = []
    for name, inv, good in cases:
        result = validate_invoice(inv)
        receipt = {
            "id": 1,
            "state": result.status,
            "extracted": inv.model_dump(),
            "validation": result.model_dump(),
            "audit_summary": result.audit_summary.model_dump(),
        }
        # Even a schedule echoing every erroneous amount must not override a local failure.
        schedule = [
            {
                "supplier_tin": inv.supplier_tin,
                "invoice_number": inv.invoice_number,
                "receipt_counter": "",
                "vat_amount": str(inv.vat_amount),
                "currency": "",
                "invoice_date": "",
            }
        ]
        claim = reconcile([receipt], schedule)[0]["tag"] == "CLAIM"
        if not good and (result.status == "APPROVED" or claim):
            false_approvals.append(name)
        if good and not claim:
            false_rejections.append(name)
    print(
        f"receipts={len(cases)} invalid={sum(not good for _, _, good in cases)} "
        f"false_approvals={len(false_approvals)} false_rejections={len(false_rejections)}"
    )
    assert not false_approvals, false_approvals
    assert not false_rejections, false_rejections
