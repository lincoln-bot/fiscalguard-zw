import json
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from src.config import SAMPLES, STANDARD_VAT_RATE, SUPPORTED_CURRENCIES
from src.schemas import ExtractedInvoice, signed_amount
from src.validator import audit_summary

APPROVED = {"APPROVED", "MANUALLY_APPROVED"}
HARARE = timezone(timedelta(hours=2))
SAMPLE_FILES = {
    p.name: p for p in sorted(SAMPLES.iterdir()) if p.suffix in {".pdf", ".png"}
}


def invoice(row):
    data = dict(row)
    data.pop("digest", None)
    for key in ("extracted", "validation"):
        data[key] = json.loads(data[key])
    validation = data["validation"]
    # Older ledger entries predate structured summaries. Keep their original decisions.
    if "audit_summary" not in validation:
        validation["audit_summary"] = audit_summary(
            ExtractedInvoice.model_validate(data["extracted"]),
            validation["failure_reasons"],
            validation.get("math_check") == "MIXED_VAT_VALID",
        ).model_dump()
    data["audit_summary"] = validation["audit_summary"]
    data["status_note"] = validation.get("status_note")
    return data


def summary(rows, days):
    today = datetime.now(HARARE).date()
    trend = {
        str(today - timedelta(days=i)): dict.fromkeys(SUPPORTED_CURRENCIES, Decimal(0))
        for i in reversed(range(days))
    }
    counts = dict.fromkeys(["Passed checks", "Flagged", "Pending", "Rejected"], 0)
    protected = dict.fromkeys(SUPPORTED_CURRENCIES, Decimal(0))
    risk = protected.copy()
    for row in rows:
        state = row["state"]
        label = "Passed checks" if state in APPROVED else state.title()
        counts[label] += 1
        inv = row["extracted"]
        currency = inv["currency"]
        if currency not in protected or inv["vat_amount"] is None:
            continue
        day = (
            datetime.fromisoformat(row["created_at"] + "+00:00")
            .astimezone(HARARE)
            .date()
        )
        amount = Decimal(str(signed_amount(inv, "vat_amount")))
        if state in APPROVED:
            protected[currency] += amount
            if str(day) in trend:
                trend[str(day)][currency] += amount
        elif state == "FLAGGED":
            risk[currency] += amount

    total = len(rows) - counts["Rejected"]
    return {
        "total": total,
        "counts": counts,
        "protected": protected,
        "risk": risk,
        "percentages": {
            k: round(v * 100 / total, 1) if total else 0
            for k, v in counts.items()
            if k != "Rejected"
        },
        "trend": [dict(date=k, **v) for k, v in trend.items()],
        "recent": rows[:5],
        "samples": list(SAMPLE_FILES),
        "rate": STANDARD_VAT_RATE,
    }
