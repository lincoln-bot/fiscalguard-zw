import re
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from src.config import (
    CONFIDENCE_THRESHOLD,
    MATH_TOLERANCE,
    MIXED_VAT_TOLERANCE,
    REQUIRED_FDMS_FIELDS,
    STANDARD_VAT_RATE,
    SUPPORTED_CURRENCIES,
)
from src.schemas import ExtractedInvoice, ValidationResult

# Local screening profile. Preserve leading zeros on printed identifiers.
FORMATS = {
    "supplier_tin": (r"[0-9]{10}", "10 digits"),
    "device_id": (r"[0-9]{1,10}", "1–10 digits"),
    "fiscal_day": (r"[1-9][0-9]{0,8}", "positive integer"),
    "receipt_counter": (r"[1-9][0-9]{0,8}", "positive integer"),
    "verification_code": (r"[A-Fa-f0-9]{16}", "16 hexadecimal characters"),
}


def dec(value: float) -> Decimal:
    return Decimal(str(value))


def validate_invoice(inv: ExtractedInvoice) -> ValidationResult:
    errors = []
    if inv.currency not in SUPPORTED_CURRENCIES:
        errors.append("Unsupported currency. Use USD or ZiG.")
    if not inv.invoice_number or not inv.supplier_name:
        errors.append("Missing invoice number or supplier name.")
    try:
        date.fromisoformat(inv.invoice_date)
    except ValueError:
        errors.append("Missing or invalid invoice date.")
    for field in REQUIRED_FDMS_FIELDS:
        value = str(getattr(inv, field) or "")
        pattern, hint = FORMATS[field]
        if field == "verification_code":
            value = value.replace(" ", "").replace("-", "")
        if not re.fullmatch(pattern, value) or not value.strip("0"):
            errors.append(f"Missing or invalid {field.replace('_', ' ')} ({hint}).")
    if inv.confidence_score < CONFIDENCE_THRESHOLD:
        errors.append(
            f"Extraction confidence {inv.confidence_score:.1%} below {CONFIDENCE_THRESHOLD:.0%}. Review the source."
        )
    if not inv.line_items:
        errors.append("Missing line items.")
    prior_errors = len(errors)
    differences = [Decimal(0)]

    def check(
        label: str, actual: float, expected: Decimal, tolerance: float = MATH_TOLERANCE
    ) -> None:
        expected = expected.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        diff = abs(dec(actual) - expected)
        differences.append(diff)
        if diff > dec(tolerance):
            errors.append(f"{label} mismatch. Expected {expected}, found {actual:.2f}.")

    net = taxable = Decimal(0)
    for i, item in enumerate(inv.line_items, 1):
        check(f"Line {i}", item.total, dec(item.quantity) * dec(item.unit_price))
        net += dec(item.total)
        if item.tax == "standard":
            taxable += dec(item.total)
    check("Subtotal", inv.subtotal, net)
    subtotal, vat = dec(inv.subtotal), dec(inv.vat_amount)
    total = subtotal + vat
    rate = dec(STANDARD_VAT_RATE)
    # Tax categories may be absent even when only part of the sale is taxable.
    mixed = vat < subtotal * rate and abs(dec(inv.total_amount) - total) <= dec(
        MIXED_VAT_TOLERANCE
    )
    if not mixed:
        check("VAT", inv.vat_amount, taxable * rate)
    check(
        "Grand total",
        inv.total_amount,
        total,
        MIXED_VAT_TOLERANCE if mixed else MATH_TOLERANCE,
    )
    math_check = "MIXED_VAT_VALID" if mixed else "VALID"
    if len(errors) > prior_errors or not inv.line_items:
        math_check = "INVALID"
    return ValidationResult(
        status="FLAGGED" if errors else "APPROVED",
        failure_reasons=errors,
        math_check=math_check,
        math_discrepancy=float(max(differences)),
    )
