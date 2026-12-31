"""Offline evaluation. Print aggregate metrics only, never values or filenames."""

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from src.extractor import extract_invoice
from src.scanning import pack_photos
from src.schemas import ExtractedInvoice
from src.validator import validate_invoice


def flatten(fields, prefix=""):
    for key, value in fields.items():
        name = prefix + key
        if isinstance(value, list):
            yield name + ".count", len(value)
            for i, row in enumerate(value):
                yield from flatten(row, f"{name}.{i}.")
        else:
            yield name, value


def bucket():
    return dict(
        count=0,
        false_approvals=0,
        false_flags=0,
        errors=0,
        decisions_correct=0,
        fields={},
    )


def evaluate(folder):
    folder = folder.resolve()
    manifest = json.loads((folder / "ground_truth.json").read_text())
    result = {"overall": bucket(), "layouts": {}}
    seen = set()
    for case in manifest:
        files = case["files"]
        expected = case["status"]
        truth = case["fields"]
        layout = case["layout"]
        if (
            not files
            or not layout
            or expected not in ("APPROVED", "FLAGGED")
            or not truth
            or not set(truth) <= ExtractedInvoice.model_fields.keys()
        ):
            raise ValueError("Invalid reference case")
        inputs = []
        for filename in files:
            path = (folder / filename).resolve()
            if not path.is_relative_to(folder) or path in seen or not path.is_file():
                raise ValueError("Missing, duplicate or unsafe input")
            seen.add(path)
            inputs.append(path.read_bytes())
        data = inputs[0] if len(inputs) == 1 else pack_photos(inputs)
        try:
            inv = extract_invoice(data, "Offline")
            status = validate_invoice(inv, buyer_tin=case.get("buyer_tin")).status
            actual = dict(
                flatten({k: v for k, v in inv.model_dump().items() if k in truth})
            )
        except Exception:
            status = "ERROR"
            actual = {}
        for group in (
            result["overall"],
            result["layouts"].setdefault(layout, bucket()),
        ):
            group["count"] += 1
            group["errors"] += status == "ERROR"
            group["false_approvals"] += status == "APPROVED" and expected == "FLAGGED"
            group["false_flags"] += status == "FLAGGED" and expected == "APPROVED"
            group["decisions_correct"] += status == expected
            for key, value in flatten(truth):
                metric = group["fields"].setdefault(key, dict(correct=0, total=0))
                metric["total"] += 1
                metric["correct"] += key in actual and actual[key] == value
    for group in [result["overall"], *result["layouts"].values()]:
        for metric in group["fields"].values():
            metric["accuracy"] = metric["correct"] / metric["total"]
        group["decision_accuracy"] = (
            group["decisions_correct"] / group["count"] if group["count"] else None
        )
    overall = result["overall"]
    result["gate"] = (
        "UNMEASURED"
        if not overall["count"]
        else "FAIL"
        if overall["false_approvals"] or overall["errors"]
        else "PASS"
    )
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "folder", nargs="?", type=Path, default=ROOT / "data/private-receipts"
    )
    folder = parser.parse_args().folder
    folder.mkdir(exist_ok=True, parents=True, mode=0o700)
    labels = folder / "ground_truth.json"
    if not labels.exists():
        labels.write_text("[]\n")
    try:
        result = evaluate(folder)
    except Exception:
        print(
            "Invalid reference manifest or unreadable input. Check the local dataset.",
            file=sys.stderr,
        )
        return 2
    print(json.dumps(result, indent=2))
    return 0 if result["gate"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
