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
from src.schemas import (
    AuditSummary,
    ExtractedInvoice,
    ValidationResult,
    normalize_currency,
)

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


def audit_summary(
    inv: ExtractedInvoice, errors: list[str], mixed: bool = False
) -> AuditSummary:
    def summary(title, explanation, action):
        return AuditSummary(
            verdict_title=title,
            plain_english_explanation=explanation,
            recommended_action=action,
        )

    if not errors:
        basis = "The mixed VAT totals balance" if mixed else "The amounts balance"
        return summary(
            "Receipt passed local fiscal checks",
            f"{basis} and the required fiscal details are present. "
            f"Recorded VAT is {normalize_currency(inv.currency)} {inv.vat_amount:,.2f}.",
            "Post to the ledger and confirm eligibility with ZIMRA before claiming input VAT.",
        )
    if not inv.line_items or not inv.confidence_score:
        return summary(
            "Receipt needs manual review",
            "The scan did not reliably capture the receipt. Payment and VAT amounts are unconfirmed.",
            "Upload a clearer photo or verify all fields and line items in Exception Triage.",
        )
    if any("verification code" in e for e in errors):
        return summary(
            "Missing or invalid ZIMRA verification code",
            "The fiscal code is missing or unreadable. Claiming input VAT could put the deduction at risk.",
            "Check the code against the original or request a reprinted FDMS receipt before paying.",
        )
    mismatch = next((e for e in errors if " mismatch." in e), None)
    if mismatch:
        return summary(
            "Math discrepancy detected",
            mismatch.replace(" mismatch. Expected", " mismatch, expected")
            + " Payment or VAT could be incorrect.",
            "Compare the line prices, VAT and total with the original before paying or posting.",
        )
    if any("supplier tin" in e for e in errors):
        return summary(
            "Check the supplier TIN",
            "The supplier tax number is missing or invalid. The VAT claim may be rejected.",
            "Verify the ten digits in Exception Triage or request a corrected receipt.",
        )
    if errors[0].startswith("Extraction confidence"):
        return summary(
            "Check the scan against the original",
            "Some details were hard to read. Confirm the payment and VAT amounts before posting.",
            "Review every field in Exception Triage or upload a clearer photo.",
        )
    return summary(
        "Review before posting",
        errors[0].partition(". ")[0].rstrip(".")
        + ". Hold payment and any VAT claim until verified.",
        "Compare the flagged fields with the receipt in Exception Triage and correct any transcription errors.",
    )


def validate_invoice(inv: ExtractedInvoice) -> ValidationResult:
    errors = []
    if normalize_currency(inv.currency) not in SUPPORTED_CURRENCIES:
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
    # For tiny exempt lines the rounded VAT can equal the full standard rate.
    labelled_mix = 0 < taxable < net
    balanced = abs(dec(inv.total_amount) - total) <= dec(MIXED_VAT_TOLERANCE)
    reduced_vat = balanced and vat < subtotal * rate
    mixed = reduced_vat or (balanced and labelled_mix)
    if not reduced_vat:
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
        audit_summary=audit_summary(inv, errors, mixed),
        status_note=(
            "Online vision was unavailable. Offline extraction was used. Verify the results against the original."
            if inv._offline_fallback
            else None
        ),
        status="FLAGGED" if errors else "APPROVED",
        failure_reasons=errors,
        math_check=math_check,
        math_discrepancy=float(max(differences)),
    )
