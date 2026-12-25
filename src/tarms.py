"""Period-scoped TaRMS input tax schedule import, reconciliation and export."""

import csv
import io
import json
import re
from collections import Counter, defaultdict
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation
from zipfile import ZipFile

from openpyxl import Workbook, load_workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE

from backend.dashboard import APPROVED
from src.config import HARARE, SUPPORTED_CURRENCIES
from src.schemas import normalize_currency, signed_amount
from src.validator import valid_field

TARMS_TOLERANCE = Decimal("0.05")

HEADERS = {
    "supplier_tin": ("suppliertin", "tin", "sellertin", "suppliertinno"),
    "supplier_name": ("suppliername", "supplier", "sellername"),
    "invoice_number": (
        "invoicenumber",
        "invoiceno",
        "invoice",
        "taxinvoicenumber",
        "documentnumber",
        "fiscalinvoicenumber",
    ),
    "receipt_counter": ("receiptcounter", "receiptno", "receiptnumber"),
    "vat_amount": (
        "vatamount",
        "vat",
        "inputtax",
        "inputvat",
        "inputvatamount",
        "taxamount",
        "inputtaxamount",
    ),
    "currency": ("currency", "currencycode"),
    "invoice_date": ("invoicedate", "date", "receiptdate"),
}
CLAIM_FIELDS = {"inputtaxclaimed": "claimed", "claimable": "claimable"}
ALIASES = CLAIM_FIELDS | {
    alias: name for name, aliases in HEADERS.items() for alias in aliases
}


class InvalidSchedule(ValueError):
    """A validation error safe to show without echoing invoice data."""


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
                raise InvalidSchedule("Workbook too large.")
        workbook = load_workbook(
            io.BytesIO(data), read_only=True, data_only=False, keep_links=False
        )
        try:
            if len(workbook.worksheets) != 1:
                raise InvalidSchedule("Upload one input tax worksheet.")
            sheet = workbook.worksheets[0]
            sheet.reset_dimensions()
            for row in sheet.rows:
                if any(c.data_type in {"f", "e"} for c in row):
                    raise InvalidSchedule(
                        "Export values without formulas or Excel errors."
                    )
                yield [c.value for c in row]
        finally:
            workbook.close()
    else:
        raise InvalidSchedule("Choose an XLSX or CSV schedule.")


def parse_schedule(data: bytes, filename: str, period: str) -> list[dict]:
    entries = []
    columns = {}
    for number, row in enumerate(_rows(data, filename), 1):
        if number > 50000 or len(row) > 256:
            raise InvalidSchedule("Schedule exceeds import limits.")
        if not any(v is not None and str(v).strip() for v in row):
            continue
        if not columns:
            for i, value in enumerate(row):
                name = ALIASES.get(re.sub("[^a-z0-9]", "", str(value).lower()))
                if name:
                    if name in columns:
                        raise InvalidSchedule("Duplicate schedule header.")
                    columns[name] = i
            if not {"supplier_tin", "vat_amount"} <= columns.keys() or not (
                {"invoice_number", "receipt_counter"} & columns.keys()
            ):
                raise InvalidSchedule(
                    "Include supplier TIN, invoice number or receipt counter, and VAT amount."
                )
            continue

        def field(name, row=row, number=number):
            pos = columns.get(name, len(row))
            if pos >= len(row) or row[pos] is None:
                return ""
            value = row[pos]
            if isinstance(value, datetime):
                return value.date().isoformat()
            if isinstance(value, float) and value.is_integer():
                return str(int(value))
            text = str(value).strip()
            if len(text) > 32767 or ILLEGAL_CHARACTERS_RE.search(text):
                raise InvalidSchedule(f"Invalid text on row {number}.")
            return text

        tin, invoice, counter = (
            field("supplier_tin"),
            field("invoice_number"),
            field("receipt_counter"),
        )
        currency = normalize_currency(field("currency"))
        day = field("invoice_date")
        amount = field("vat_amount")
        try:
            if not re.fullmatch(
                r"[+-]?(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)(?:\.[0-9]+)?", amount
            ):
                raise ValueError
            vat = Decimal(amount.replace(",", ""))
            if (
                not valid_field("supplier_tin", tin)
                or not (invoice or counter)
                or (counter and not valid_field("receipt_counter", counter))
                or (currency and currency not in SUPPORTED_CURRENCIES)
                or (day and date.fromisoformat(day).strftime("%Y-%m") != period)
                or abs(vat) > 10**12
                or vat != vat.quantize(Decimal(".01"))
            ):
                raise ValueError
        except (InvalidOperation, ValueError):
            raise InvalidSchedule(
                f"Invalid data or wrong VAT period on row {number}."
            ) from None
        extra = {}
        if "claimed" in columns and "claimable" in columns:
            decision = field("claimable").casefold()
            if decision not in ("", "yes", "no"):
                raise InvalidSchedule(f"Expected Yes or No on row {number}.")
            claimed = field("claimed")
            if claimed:
                try:
                    value = Decimal(claimed)
                    if (
                        not value.is_finite()
                        or abs(value) > abs(vat)
                        or value != value.quantize(Decimal(".01"))
                    ):
                        raise ValueError
                except (ValueError, InvalidOperation):
                    raise InvalidSchedule(
                        f"Invalid claimed amount on row {number}."
                    ) from None
            extra = {
                "claimed": claimed,
                "claimable": decision,
                "source_row": number,
                "claim_col": columns["claimed"] + 1,
                "decision_col": columns["claimable"] + 1,
            }
        entries.append(
            {
                **extra,
                "supplier_tin": tin,
                "supplier_name": field("supplier_name"),
                "invoice_number": invoice,
                "receipt_counter": counter,
                "vat_amount": f"{vat:.2f}",
                "currency": currency,
                "invoice_date": day,
            }
        )
    if not entries:
        raise InvalidSchedule("No schedule records.")
    return entries


def schedule_for(store, period, *, replace_with=None, workbook=None, template=False):
    """Replace parsed entries and their source workbook atomically."""
    with store.connect() as db:
        db.execute(
            """CREATE TABLE IF NOT EXISTS tarms_schedules(
               workspace TEXT NOT NULL, period TEXT NOT NULL, entries TEXT NOT NULL,
               PRIMARY KEY(workspace, period))"""
        )
        db.execute("""CREATE TABLE IF NOT EXISTS tarms_templates(
            workspace TEXT, period TEXT, source BLOB, PRIMARY KEY(workspace,period))""")
        if template:
            row = db.execute(
                """SELECT entries,source FROM tarms_schedules JOIN tarms_templates USING(workspace,period)
               WHERE workspace=? AND period=?""",
                (store.workspace, period),
            ).fetchone()
            if not row or not row["source"]:
                raise InvalidSchedule(
                    "Import a TaRMS Excel download with Input Tax Claimed and Claimable columns first."
                )
            return json.loads(row["entries"]), row["source"]
        if replace_with is not None:
            db.execute(
                "INSERT OR REPLACE INTO tarms_templates VALUES(?,?,?)",
                (store.workspace, period, workbook),
            )
            db.execute(
                """INSERT INTO tarms_schedules(workspace, period, entries) VALUES(?,?,?)
                   ON CONFLICT(workspace, period) DO UPDATE SET entries=excluded.entries""",
                (store.workspace, period, json.dumps(replace_with)),
            )
            return replace_with
        row = db.execute(
            "SELECT entries FROM tarms_schedules WHERE workspace=? AND period=?",
            (store.workspace, period),
        ).fetchone()
        return json.loads(row["entries"]) if row else []


def _key(item):
    return (
        item.get("supplier_tin"),
        item["invoice_number"].casefold(),
        str(item.get("receipt_counter") or ""),
    )


def _receipt_keys(inv):
    # If both IDs appear on a schedule row, require both to agree.
    tin, number, counter = _key(inv)
    if number:
        yield tin, number, ""
    if counter:
        yield tin, "", counter
    if number and counter:
        yield tin, number, counter


def _decision(row, entry, ambiguous):
    inv = row["extracted"]
    if row["state"] not in APPROVED:
        reasons = row["validation"]["failure_reasons"]
        for key, label in (
            ("buyer_tin", "buyer TIN"),
            ("supplier_tin", "supplier TIN"),
            ("device_id", "device ID"),
            ("fiscal_day", "fiscal day"),
            ("receipt_counter", "receipt counter"),
            ("verification_code", "verification code"),
        ):
            prefix = "Missing or invalid " + label.lower()
            if not inv.get(key) and any(
                reason.startswith(prefix) for reason in reasons
            ):
                return "Needs review", "Missing " + label, "Request new invoice"
        problem = (
            reasons[0].partition(". ")[0].rstrip(".")
            if reasons
            else "Receipt checks failed"
        )
        if problem.startswith("Extraction confidence"):
            problem = "Low extraction confidence"
        return "Needs review", problem, "Review"
    if ambiguous:
        return "At risk", "Ambiguous schedule match", "Review"
    if entry is None:
        return "At risk", "Not in TaRMS", "Message supplier"
    if entry.get("claimable") == "no":
        return "At risk", "Marked non-claimable", "Review"
    if entry["currency"] and inv["currency"] != entry["currency"]:
        return "At risk", "Currency differs", "Review"
    if entry.get("invoice_date") and inv["invoice_date"] != entry["invoice_date"]:
        return "At risk", "Invoice date differs", "Review"
    amount = Decimal(entry["vat_amount"])
    if inv.get("document_type") == "CREDIT_NOTE":
        amount = -abs(amount)
    if abs(Decimal(str(signed_amount(inv, "vat_amount"))) - amount) > TARMS_TOLERANCE:
        return "At risk", f"Differs: {entry['vat_amount']}", "Review"
    return "Ready to claim", "None", "Claim"


def reconcile(receipts, schedule):
    """Pair each schedule entry with at most one receipt, even for reused counters."""
    by_key = defaultdict(list)
    for entry in schedule:
        by_key[_key(entry)].append(entry)
    owners = Counter(key for row in receipts for key in _receipt_keys(row["extracted"]))
    paired = set()
    items = []
    for row in receipts:
        inv = row["extracted"]
        keys = [key for key in _receipt_keys(inv) if key in by_key]
        ambiguous = bool(keys) and (
            len(keys) > 1 or owners[keys[0]] > 1 or len(by_key[keys[0]]) > 1
        )
        entry = None
        if keys and not ambiguous:
            paired.add(keys[0])
            entry = by_key[keys[0]][0]
        category, problem, action = _decision(row, entry, ambiguous)
        claim_amount = None
        if category == "Ready to claim" and "claimed" in entry:
            vat = Decimal(str(signed_amount(inv, "vat_amount")))
            limit = min(abs(vat), abs(Decimal(entry["vat_amount"])))
            if entry["claimed"]:
                limit = min(limit, abs(Decimal(entry["claimed"])))
            claim_amount = str(-limit if vat < 0 else limit)
        items.append(
            {
                "supplier_vat_number": inv.get("supplier_vat_number"),
                "claim_amount": claim_amount,
                **{field: inv.get(field) for field in HEADERS},
                "source_row": entry.get("source_row") if entry else None,
                "invoice_id": row["id"],
                "vat_amount": signed_amount(inv, "vat_amount"),
                "tarms_vat": entry["vat_amount"] if entry else None,
                "tarms_currency": entry["currency"] if entry else None,
                "category": category,
                "problem": problem,
                "next_action": action,
            }
        )
    for entry in schedule:
        key = _key(entry)
        if key not in paired:
            items.append(
                dict(
                    entry,
                    invoice_id=None,
                    vat_amount=None,
                    tarms_vat=entry["vat_amount"],
                    category="Unrecognised in TaRMS",
                    problem="Ambiguous schedule match"
                    if owners[key]
                    else "No uploaded receipt",
                    next_action="Review" if owners[key] else "Upload receipt",
                )
            )
    return items


def safe_text(value):
    text = str(value) if value is not None else ""
    return "'" + text if text.lstrip().startswith(("=", "+", "-", "@")) else text


FIELDS = (
    "invoice_date",
    "supplier_name",
    "supplier_tin",
    "supplier_vat_number",
    "invoice_number",
    "receipt_counter",
    "currency",
    "vat_amount",
    "tarms_vat",
    "category",
    "problem",
    "next_action",
)
AMOUNTS = {"vat_amount", "tarms_vat"}


def export_csv(items):
    buf = io.StringIO(newline="")
    writer = csv.writer(buf)
    writer.writerow(FIELDS)
    for item in items:
        writer.writerow(
            f"{Decimal(str(item[k])):.2f}"
            if k in AMOUNTS and item[k] is not None
            else safe_text(item.get(k))
            for k in FIELDS
        )
    return buf.getvalue()


def export_xlsx(items):
    book = Workbook(write_only=True)
    sheet = book.create_sheet("Input Tax")
    sheet.freeze_panes = "A2"
    sheet.append(FIELDS)
    for item in items:
        cells = []
        for key in FIELDS:
            value = item.get(key)
            cell = WriteOnlyCell(sheet)
            if value is not None:
                if key in AMOUNTS:
                    cell.value = Decimal(str(value))
                    cell.number_format = "0.00"
                else:
                    cell.value = ILLEGAL_CHARACTERS_RE.sub("", str(value))
                    # Keep identifiers starting with '=' literal in Excel.
                    cell.data_type = "s"
            cells.append(cell)
        sheet.append(cells)
    buf = io.BytesIO()
    book.save(buf)
    return buf.getvalue()


def claim_draft(source, schedule, items):
    """Keep source columns and worksheet formatting. Omit deferred lines."""
    ready = {
        item["source_row"]: item
        for item in items
        if item["category"] == "Ready to claim"
    }
    if not ready:
        raise InvalidSchedule("No matching claimable receipts for this period.")
    book = load_workbook(io.BytesIO(source), keep_links=False)
    sheet = book.worksheets[0]
    if (
        sheet.tables
        or sheet.merged_cells
        or sheet.max_column > 256
        or sheet.max_row > 50000
    ):
        raise InvalidSchedule(
            "Use a plain single-sheet TaRMS download without tables or merged cells."
        )
    target = schedule[0]["source_row"]
    for entry in schedule:
        number = entry["source_row"]
        if number not in ready:
            continue
        item = ready[number]
        if number != target:
            from copy import copy

            for cell in sheet[number]:
                dest = sheet.cell(target, cell.column)
                dest.value = cell.value
                dest.data_type = cell.data_type
                dest._style = copy(cell._style)
                dest.comment = copy(cell.comment)
                dest.hyperlink = copy(cell.hyperlink)
        sheet.cell(target, entry["claim_col"]).value = Decimal(item["claim_amount"])
        sheet.cell(target, entry["decision_col"]).value = "Yes"
        target += 1
    if target <= sheet.max_row:
        sheet.delete_rows(target, sheet.max_row - target + 1)
    buf = io.BytesIO()
    book.save(buf)
    return buf.getvalue()
