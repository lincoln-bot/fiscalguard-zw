import calendar
import json
from datetime import date, timedelta
from decimal import Decimal

from src.config import SAMPLES, SUPPORTED_CURRENCIES
from src.tarms import receipt_period, reconcile

SAMPLE_FILES = {
    p.name: p for p in sorted(SAMPLES.iterdir()) if p.suffix in {".pdf", ".png"}
}


def invoice(row):
    data = dict(row)
    data.pop("digest", None)
    for key in ("extracted", "validation"):
        data[key] = json.loads(data[key])
    data["audit_summary"] = data["validation"]["audit_summary"]
    data["status_note"] = data["validation"].get("status_note")
    return data


def snapshot(store, period):
    # Read both sides from a single SQLite snapshot, including concurrent re-imports.
    with store.connect() as db:
        db.execute("BEGIN")
        rows = [
            invoice(row)
            for row in store.rows(db)
            if row["provider"] != "Demo" and row["state"] != "REJECTED"
        ]
        schedule = db.execute(
            "SELECT entries FROM schedules WHERE workspace=? AND period=?",
            (store.workspace, period),
        ).fetchone()
    rows = [r for r in rows if receipt_period(r) == period]
    items = reconcile(rows, json.loads(schedule[0]) if schedule else [])
    for row, item in zip(rows, items):
        row["reconciliation"] = item
    return rows, items


def summary(rows, items, period):
    first = date.fromisoformat(period + "-01")
    zero = dict.fromkeys(SUPPORTED_CURRENCIES, Decimal(0))
    trend = {
        str(first + timedelta(days=i)): zero.copy()
        for i in range(calendar.monthrange(first.year, first.month)[1])
    }
    buckets = {
        "Ready to claim": "ready_to_claim",
        "At risk": "risk",
        "Needs review": "needs_review",
    }
    counts = dict.fromkeys(buckets, 0)
    amounts = {key: zero.copy() for key in buckets.values()}
    for item in items:
        if item["tag"] == "UNRECOGNISED":
            continue
        category = item["category"]
        counts[category] += 1
        currency = item["currency"]
        if currency in zero:
            amount = Decimal(item["vat_amount"])
            amounts[buckets[category]][currency] += amount
            if item["tag"] == "CLAIM":
                trend[item["invoice_date"]][currency] += amount
    total = len(rows)
    return dict(
        period=period,
        total=total,
        counts=counts,
        **amounts,
        percentages={
            k: round(v * 100 / total, 1) if total else 0 for k, v in counts.items()
        },
        trend=[dict(date=k, **v) for k, v in trend.items()],
        recent=rows[:5],
        samples=list(SAMPLE_FILES),
        items=items,
    )
