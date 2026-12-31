from unittest.mock import patch
from src.ingest import Ledger
from src.workflow import guidance
from src.api import follow_up, FollowUp, lookup
from src.extractor import offline


def test_corrections_and_contacts(tmp_path):
    store = Ledger(tmp_path / "queue.db", "example")
    first = offline(
        f"""Vendor: Shop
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
Paper 2 5.00 10.00
Subtotal: 10
VAT: 1.55
Total: 11.55""",
        confidence=1,
    )
    second = first.model_copy(update={"invoice_number": "NEXT", "receipt_counter": 2})
    with patch("src.ingest.extract_invoice", side_effect=[first, second]):
        a, _ = store.audit("first", b"A")
        b, _ = store.audit("second", b"B")
    assert (
        store.review(a, 0, first.model_copy(update={"supplier_name": "Example"}))
        == "MANUALLY_APPROVED"
    )
    row = lookup(store, b)
    assert guidance(store, row)["suggestions"] == {"supplier_name": "Example"}
    assert row["extracted"]["supplier_name"] == "Shop"
    for status in ("Sent", "Received", "Resolved"):
        follow_up(store, b, FollowUp(status=status))
        assert guidance(store, row)["supplier_status"] == status
    with store.connect() as db:
        assert (
            db.execute(
                "select count(*) from audit_log where invoice_id=?", (b,)
            ).fetchone()[0]
            == 3
        )
