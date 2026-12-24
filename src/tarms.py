"""Period-scoped TaRMS input tax schedule import, reconciliation and export."""

import csv
import io
import json
import re
from collections import defaultdict
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation
from zipfile import ZipFile

from openpyxl import load_workbook

from src.config import HARARE, SUPPORTED_CURRENCIES, TARMS_TOLERANCE
from src.schemas import normalize_currency
from src.validator import NEW_INVOICE

HEADERS = {
    "supplier_tin": ("suppliertin", "tin", "sellertin", "suppliertinno"),
    "invoice_number": (
        "invoicenumber",
        "invoiceno",
        "documentnumber",
        "fiscalinvoicenumber",
    ),
    "receipt_counter": ("receiptcounter", "receiptno", "receiptnumber"),
    "vat_amount": (
        "vatamount",
        "vat",
        "inputtax",
        "inputvat",
        "taxamount",
        "inputtaxamount",
    ),
    "currency": ("currency", "currencycode"),
    "invoice_date": ("invoicedate", "date", "receiptdate"),
}
ALIASES = {alias: name for name, aliases in HEADERS.items() for alias in aliases}


def current_period():
    return datetime.now(HARARE).strftime("%Y-%m")


def receipt_period(row):
    try:
        return date.fromisoformat(row["extracted"]["invoice_date"]).strftime("%Y-%m")
    except ValueError:
        # Keep undated exceptions visible in their intake period.
        created = datetime.fromisoformat(row["created_at"]).replace(tzinfo=UTC)
        return created.astimezone(HARARE).strftime("%Y-%m")


def _rows(data, filename):
    if filename.lower().endswith(".csv"):
        yield from csv.reader(
            io.StringIO(data.decode("utf-8-sig"), newline=""), strict=True
        )
    elif filename.lower().endswith(".xlsx"):
        with ZipFile(io.BytesIO(data)) as archive:
            if sum(f.file_size for f in archive.infolist()) > 64 * 1024**2:
                raise ValueError("Workbook too large.")
        workbook = load_workbook(
            io.BytesIO(data), read_only=True, data_only=False, keep_links=False
        )
        try:
            if len(workbook.worksheets) != 1:
                raise ValueError("Upload one input tax worksheet.")
            sheet = workbook.worksheets[0]
            sheet.reset_dimensions()
            for row in sheet.rows:
                if any(c.data_type in {"f", "e"} for c in row):
                    raise ValueError("Export values without formulas or Excel errors.")
                yield [c.value for c in row]
        finally:
            workbook.close()
    else:
        raise ValueError("Choose an XLSX or CSV schedule.")


def parse_schedule(data: bytes, filename: str, period: str) -> list[dict]:
    entries = []
    columns = {}
    for number, row in enumerate(_rows(data, filename), 1):
        if number > 50000 or len(row) > 256:
            raise ValueError("Schedule exceeds import limits.")
        if not any(v is not None and str(v).strip() for v in row):
            continue
        if not columns:
            for i, value in enumerate(row):
                name = ALIASES.get(re.sub("[^a-z0-9]", "", str(value).lower()))
                if name:
                    if name in columns:
                        raise ValueError("Duplicate schedule header.")
                    columns[name] = i
            if not {"supplier_tin", "vat_amount"} <= columns.keys() or not (
                {"invoice_number", "receipt_counter"} & columns.keys()
            ):
                raise ValueError(
                    "Include supplier TIN, invoice number or receipt counter, and VAT amount."
                )
            continue

        def field(name, row=row):
            pos = columns.get(name, len(row))
            if pos >= len(row) or row[pos] is None:
                return ""
            value = row[pos]
            if isinstance(value, datetime):
                return value.date().isoformat()
            return str(value).strip()

        tin, invoice, counter = (
            field("supplier_tin"),
            field("invoice_number"),
            field("receipt_counter"),
        )
        currency = normalize_currency(field("currency"))
        day = field("invoice_date")
        try:
            vat = Decimal(field("vat_amount"))
            if (
                not re.fullmatch("[0-9]{10}", tin)
                or not tin.strip("0")
                or not (invoice or counter)
                or (counter and not re.fullmatch("[1-9][0-9]{0,9}", counter))
                or (currency and currency not in SUPPORTED_CURRENCIES)
                or (day and date.fromisoformat(day).strftime("%Y-%m") != period)
                or not vat.is_finite()
                or abs(vat) > 10**12
                or vat != vat.quantize(Decimal(".01"))
            ):
                raise ValueError
        except (InvalidOperation, ValueError):
            raise ValueError(
                f"Invalid data or wrong VAT period on row {number}."
            ) from None
        entries.append(
            {
                "supplier_tin": tin,
                "invoice_number": invoice,
                "receipt_counter": counter,
                "vat_amount": f"{vat:.2f}",
                "currency": currency,
                "invoice_date": day,
            }
        )
    if not entries:
        raise ValueError("No schedule records.")
    return entries


def save_schedule(store, period, entries):
    with store.connect() as db:
        db.execute(
            """INSERT INTO schedules VALUES(?,?,?) ON CONFLICT(workspace,period)
                    DO UPDATE SET entries=excluded.entries""",
            (store.workspace, period, json.dumps(entries)),
        )


def _identity(item):
    if item["invoice_number"]:
        yield (item["supplier_tin"], "invoice", item["invoice_number"])
    if item["receipt_counter"]:
        yield (item["supplier_tin"], "counter", str(item["receipt_counter"]))


def reconcile(receipts, schedule):
    """Permit only unambiguous one-to-one matches. Check both IDs when supplied."""
    index = defaultdict(set)
    for i, entry in enumerate(schedule):
        for key in _identity(entry):
            index[key].add(i)
    candidates = []
    owners = defaultdict(list)
    for r, row in enumerate(receipts):
        ids = list(_identity(row["extracted"]))
        matches = set()
        for key in ids:
            for i in index.get(key, ()):
                if all(k in ids for k in _identity(schedule[i])):
                    matches.add(i)
        candidates.append(matches)
        for i in matches:
            owners[i].append(r)

    items = []
    for row, matches in zip(receipts, candidates):
        inv = row["extracted"]
        entry = schedule[next(iter(matches))] if len(matches) == 1 else None
        tag = "AT_RISK"
        category = "At risk"
        action = "Review"
        if (
            row["state"] not in ("APPROVED", "MANUALLY_APPROVED")
            or row["validation"]["status"] != "APPROVED"
        ):
            category = "Needs review"
            problem = "Receipt checks failed"
            if row["audit_summary"]["recommended_action"] == NEW_INVOICE:
                action = NEW_INVOICE
        elif not matches:
            problem, action = "Not in TaRMS", "Message supplier"
        elif entry is None or len(owners[next(iter(matches))]) > 1:
            problem = "Ambiguous schedule match"
        elif entry["currency"] and inv["currency"] != entry["currency"]:
            problem = "Currency differs"
        elif entry["invoice_date"] and inv["invoice_date"] != entry["invoice_date"]:
            problem = "Invoice date differs"
        else:
            vat, expected = (
                Decimal(str(inv["vat_amount"])),
                Decimal(entry["vat_amount"]),
            )
            if (
                abs(vat - expected) > TARMS_TOLERANCE
                or (vat > 0) != (expected > 0)
                or (vat < 0) != (expected < 0)
            ):
                problem = f"Differs: {entry['vat_amount']}"
            else:
                tag, category, problem, action = (
                    "CLAIM",
                    "Ready to claim",
                    "None",
                    "Claim",
                )
        items.append(
            {
                "invoice_id": row["id"],
                "supplier_tin": inv["supplier_tin"],
                "invoice_number": inv["invoice_number"],
                "receipt_counter": inv["receipt_counter"],
                "invoice_date": inv["invoice_date"],
                "currency": inv["currency"],
                "vat_amount": f"{inv['vat_amount']:.2f}",
                "tarms_vat": entry["vat_amount"] if entry else "",
                "tag": tag,
                "category": category,
                "problem": problem,
                "next_action": action,
            }
        )
    for i, entry in enumerate(schedule):
        if i not in owners or len(owners[i]) != 1 or len(candidates[owners[i][0]]) != 1:
            items.append(
                dict(
                    entry,
                    invoice_id=None,
                    tarms_vat=entry["vat_amount"],
                    vat_amount="",
                    tag="UNRECOGNISED",
                    category="Unrecognised in TaRMS",
                    problem="No unique receipt",
                    next_action="Review" if i in owners else "Upload receipt",
                )
            )
    return items


def safe_text(value):
    text = str(value) if value is not None else ""
    return "'" + text if text.lstrip().startswith(("=", "+", "-", "@")) else text


def export_csv(items):
    buf = io.StringIO(newline="")
    fields = [
        "supplier_tin",
        "invoice_number",
        "receipt_counter",
        "invoice_date",
        "currency",
        "vat_amount",
        "tarms_vat",
        "tag",
        "category",
        "problem",
        "next_action",
    ]
    writer = csv.writer(buf)
    writer.writerow(fields)
    for item in items:
        writer.writerow(
            [
                item[k] if k in ("vat_amount", "tarms_vat") else safe_text(item[k])
                for k in fields
            ]
        )
    return buf.getvalue()
