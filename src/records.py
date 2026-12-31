"""One-off comparison of normalized bank and purchase exports with receipts."""

import csv
import io
import re
from collections import Counter, defaultdict
from datetime import date, datetime
from decimal import Decimal

from src.config import SUPPORTED_CURRENCIES
from src.schemas import normalize_currency, signed_amount
from src.tarms import InvalidSchedule, _rows, safe_text


def compare(source, data, filename, period, receipts):
    rows = iter(_rows(data, filename))
    header = [str(v).lower().strip().replace(" ", "_") for v in next(rows, [])]
    required = {"date", "invoice_number", "currency", "amount"}
    if len(header) != len(set(header)) or not required.issubset(header):
        raise InvalidSchedule("Use Date, Invoice Number, Currency and Amount columns.")
    entries = []
    by_invoice = defaultdict(list)
    for row in receipts:
        inv = row["extracted"]
        by_invoice[inv["invoice_number"].casefold()].append(inv)
    for i, row in enumerate(rows, 2):
        if i > 50000 or len(row) > 256:
            raise InvalidSchedule("File exceeds import limits.")
        if not any(row):
            continue
        fields = dict(zip(header, row))
        day = fields.get("date")
        if isinstance(day, datetime):
            day = day.date().isoformat()
        invoice = str(fields.get("invoice_number") or "").strip()
        currency = normalize_currency(fields.get("currency"))
        amount = str(fields.get("amount", "")).strip()
        try:
            if (
                not invoice
                or currency not in SUPPORTED_CURRENCIES
                or date.fromisoformat(str(day)).strftime("%Y-%m") != period
                or not re.fullmatch(r"[+-]?[0-9]{1,13}(?:\.[0-9]{1,2})?", amount)
            ):
                raise ValueError
        except ValueError:
            raise InvalidSchedule(
                f"Check the invoice reference, date, currency and amount on row {i}."
            ) from None
        entries.append((day, invoice, currency, Decimal(amount)))
    if not entries:
        raise InvalidSchedule("No records to compare.")
    counts = Counter(n.casefold() for _, n, _, _ in entries)
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(
        [
            "Date",
            "Invoice Number",
            "Currency",
            "Amount",
            "Receipt Currency",
            "Receipt Total",
            "Result",
        ]
    )
    for day, invoice, currency, amount in entries:
        key = invoice.casefold()
        candidates = by_invoice[key]
        receipt_currency = total = ""
        if not candidates:
            status = "No receipt"
        elif len(candidates) != 1 or counts[key] != 1:
            status = "Ambiguous reference"
        else:
            inv = candidates[0]
            value = signed_amount(inv, "total_amount")
            total = Decimal(str(value)) if value is not None else ""
            receipt_currency = inv["currency"]
            if value is None:
                status = "Missing receipt total"
            elif currency != receipt_currency:
                status = "Currency differs"
            elif total != (-amount if source == "bank" else amount):
                status = "Amount differs"
            else:
                status = "Matched"
        writer.writerow(
            [
                day,
                safe_text(invoice),
                currency,
                amount,
                safe_text(receipt_currency),
                total,
                status,
            ]
        )
    for key, unmatched in by_invoice.items():
        if key not in counts:
            for inv in unmatched:
                writer.writerow(
                    [
                        safe_text(inv["invoice_date"]),
                        safe_text(inv["invoice_number"]),
                        "",
                        "",
                        safe_text(inv["currency"]),
                        signed_amount(inv, "total_amount"),
                        "No record",
                    ]
                )
    return output.getvalue()
