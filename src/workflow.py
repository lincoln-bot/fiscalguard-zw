"""Suggestions are evidence for the reviewer, never automatic edits."""

import json
import re


def layout(text):
    return tuple(re.findall(r"(?im)^([a-z ]{2,32}):", (text or "").lower()))


def guidance(store, row):
    inv = row["extracted"]
    tin = inv.get("supplier_tin")
    labels = layout(inv.get("raw_text"))
    suggestions = {}
    with store.connect() as db:
        status = db.execute(
            "SELECT new_value FROM audit_log WHERE invoice_id=? AND field_name='supplier_status' ORDER BY rowid DESC LIMIT 1",
            (row["id"],),
        ).fetchone()
        if tin:
            history = db.execute(
                """SELECT i.extracted,a.field_name,a.new_value FROM invoices i
                JOIN audit_log a ON a.invoice_id=i.id
                WHERE i.workspace=? AND i.id<>? AND i.state='MANUALLY_APPROVED'
                AND json_extract(i.extracted,'$.supplier_tin')=?
                AND a.field_name IN ('supplier_name','supplier_vat_number','buyer_address','buyer_name')
                ORDER BY a.rowid DESC LIMIT 100""",
                (store.workspace, row["id"], tin),
            )
            for source, key, value in history:
                previous = json.loads(source)
                if (
                    value
                    and value == previous.get(key)
                    and value != inv.get(key)
                    and labels == layout(previous.get("raw_text"))
                ):
                    suggestions.setdefault(key, value)
    return {
        "supplier_status": status[0] if status else "Draft",
        "suggestions": suggestions,
    }
