"""Receipt text conventions shared by embedded PDF and OCR input."""

import re
from datetime import datetime
from decimal import Decimal

from src.config import vat_rate
from src.schemas import ADJUSTMENT, CHARGE, LineItem

NOISE = re.compile(
    r"^(?:cashier|till|operator|advert(?:isement)?|promo(?:tion)?|loyalty|points|rewards?|"
    r"you saved|save|thank you|footer|visit|earn|coupon|tel|phone|www\.|https?://)\b",
    re.IGNORECASE,
)
PRICE = r"-?(?:\d{1,3}(?:[ ,]\d{3})+|\d+)\.\d{2}"
ROW = re.compile(
    rf"(?:(?P<name>.+?) +)?(?P<qty>\d+(?:\.\d+)?) +(?:[@x×*] *)?"
    rf"(?P<unit>{PRICE}) +(?P<total>{PRICE})"
    r"(?: *(?P<tax>standard|zero[_ -]rated|exempt|[ABC]))?",
    re.IGNORECASE,
)
LEGEND = re.compile(
    r"(?:tax |vat )?([ABC])\s*(?:=|:|-| )\s*(?:VAT\s*)?"
    r"(standard(?: rated)?|zero[_ -]rated|exempt|\d+(?:\.\d+)?%)(?:\s+\d+(?:\.\d+)?%)?",
    re.IGNORECASE,
)


def number(value):
    return float(value.replace(",", "").replace(" ", ""))


def day_first(value):
    value = re.sub(
        r"[ T]\d{1,2}:\d{2}(?::\d{2})?(?: [AP]M)?$", "", value, flags=re.IGNORECASE
    )
    value = re.sub(r"[./ ]", "-", value)
    for fmt in ("%Y-%m-%d", "%d-%m-%Y", "%d-%b-%Y", "%d-%B-%Y"):
        try:
            return datetime.strptime(value, fmt).date().isoformat()
        except ValueError:
            continue
    return ""


def items_from(lines, issued):
    codes = {}
    for line in lines:
        legend = LEGEND.fullmatch(line)
        if not legend:
            continue
        key, label = legend[1].upper(), legend[2].lower()
        if label.endswith("%"):
            # A bare zero percentage doesn't distinguish zero-rated from exempt.
            expected = (
                vat_rate(datetime.fromisoformat(issued).date()) * 100
                if issued
                else None
            )
            kind = "standard" if Decimal(label[:-1]) == expected else "unknown"
        else:
            kind = (
                label.split()[0]
                if label.startswith("standard")
                else re.sub("[ -]", "_", label)
            )
        codes[key] = kind if codes.get(key, kind) == kind else "unknown"
    previous = ""
    for line in lines:
        if NOISE.match(line) or LEGEND.fullmatch(line):
            previous = ""
            continue
        match = ROW.fullmatch(line)
        if not match:
            previous = (
                line
                if re.search(r"[a-z]", line, re.IGNORECASE)
                and not re.search(
                    r"(?i):|^(?:invoice|date|total|sub.?total|vat|tax|description|qty|cash|change|card|currency|buyer|supplier|tin|receipt|fiscal)\b",
                    line,
                )
                else ""
            )
            continue
        desc = match["name"] or previous
        previous = ""
        if not desc or not float(match["qty"]) or NOISE.match(desc):
            continue
        label = re.search(r"(?i) *\((standard|zero_rated|exempt)\)$", desc)
        tag = match["tax"] or ""
        if label:
            desc, tag = desc[: label.start()], label[1]
        if len(tag) == 1:
            tax = codes.get(tag.upper(), "unknown")
        elif tag:
            tax = re.sub("[ -]", "_", tag.lower())
        else:
            tax = (
                "unknown"
                if CHARGE.fullmatch(desc) or ADJUSTMENT.match(desc)
                else "standard"
            )
        yield LineItem(
            description=desc,
            quantity=float(match["qty"]),
            unit_price=number(match["unit"]),
            total=number(match["total"]),
            tax=tax,
        )


def join_parts(texts):
    """Remove only exact multi-line overlap at consecutive photo boundaries."""
    merged = []
    for text in texts:
        lines = text.splitlines()
        overlap = next(
            (
                n
                for n in range(min(len(merged), len(lines), 60), 1, -1)
                if merged[-n:] == lines[:n]
            ),
            0,
        )
        merged.extend(lines[overlap:])
    return "\n".join(merged)


def confidence_fields(inv, evidence=None):
    """Heuristic evidence scores, not probabilities or replacements for validation."""
    scores = {}
    for field in type(inv).model_fields:
        if field in {
            "confidence_score",
            "field_confidence",
            "raw_text",
            "scan_warnings",
        }:
            continue
        value = getattr(inv, field)
        if value is None or value == "" or value == []:
            scores[field] = 0
            continue
        score = inv.confidence_score
        if field == "document_type" and not re.search(
            r"(?im)^(?:fiscal )?(tax invoice|credit note|receipt)\b", inv.raw_text or ""
        ):
            score = min(score, 0.5)
        if field == "supplier_name" and not re.search(
            r"(?im)^(supplier name|vendor|merchant)\b", inv.raw_text or ""
        ):
            score = min(score, 0.75)
        if field == "line_items":
            for index, line in enumerate(value):
                base = (evidence or {}).get(
                    line.description.lower(), inv.confidence_score
                )
                for key in type(line).model_fields:
                    part = getattr(line, key)
                    scores[f"line_items.{index}.{key}"] = (
                        0 if part is None or part == "unknown" else base
                    )
                score = min(score, base) if line.tax != "unknown" else 0
        elif evidence:
            score = evidence.get(field, score)
        scores[field] = round(score, 3)
    return scores
