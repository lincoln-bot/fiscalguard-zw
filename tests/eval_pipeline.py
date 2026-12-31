"""Benchmark the real file path without handing expected labels to the extractor."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import json
from tempfile import TemporaryDirectory

from src.config import DATA, SAMPLES
from src.ingest import Ledger
from src.schemas import ExtractedInvoice


def evaluate() -> dict[str, int]:
    truth = json.loads((DATA / "ground_truth.json").read_text())
    assert len(truth) == 12 and set(truth) == {
        p.name for p in SAMPLES.glob("*") if p.is_file()
    }
    scores = {"qr": 0, "fields": 0, "status": 0, "approved": 0, "flagged": 0}
    import os, secrets
    os.environ.setdefault("FISCALGUARD_DB_KEY", secrets.token_hex(32))
    with TemporaryDirectory() as d:
        ledger = Ledger(Path(d) / "eval.db")
        for name in truth:
            ledger.audit(name, (SAMPLES / name).read_bytes())
        for row in ledger.rows():
            expected = truth[row["filename"]]
            inv = ExtractedInvoice.model_validate_json(row["extracted"])
            scores["qr"] += bool(inv.qr_payload_raw)
            # Confidence is measured by OCR, not printed on the invoice.
            assert inv.raw_text and inv.field_confidence
            fields = inv.model_dump(
                exclude={"qr_payload_raw", "confidence_score", "field_confidence", "raw_text", "scan_warnings"}
            )
            if inv.qr_payload_raw:
                # Synthetic generator encoded the same value in both positions.
                assert fields.pop("receipt_global_no") == expected["invoice"]["receipt_counter"]
            matches = all(v == expected["invoice"].get(k) for k, v in fields.items())
            if "blurry" in row["filename"]:
                assert inv.invoice_number == expected["invoice"]["invoice_number"]
                assert not inv.line_items
            else:
                assert matches, row["filename"]
            scores["fields"] += matches
            match = row["state"] == expected["expected_status"]
            scores["status"] += match
            scores[row["state"].lower()] += match
            if not match:
                print(row["filename"], row["validation"])
    return scores


def test_benchmark() -> None:
    scores = evaluate()
    print(scores)
    assert scores == {"qr": 10, "fields": 11, "status": 12, "approved": 6, "flagged": 6}


if __name__ == "__main__":
    test_benchmark()
