"""Local receipt checks. Claim decisions additionally require reconciliation."""

import logging
import re
from decimal import ROUND_HALF_UP, Decimal

from src.config import (
    CONFIDENCE_THRESHOLD,
    REQUIRED_FDMS_FIELDS,
    SUPPORTED_CURRENCIES,
    get_expected_vat_rate,
)
from src.schemas import (
    AuditSummary,
    ExtractedInvoice,
    ValidationResult,
    normalize_currency,
)

logger = logging.getLogger(__name__)
NEW_INVOICE = "Request a new fiscal invoice"
FORMATS = {
    "supplier_tin": r"[0-9]{10}",
    "buyer_tin": r"[0-9]{10}",
    "device_id": r"[0-9]{3,10}",
    "fiscal_day": r"[1-9][0-9]{0,8}",
    "receipt_counter": r"[1-9][0-9]{0,9}",
    "receipt_global_no": r"[1-9][0-9]{0,9}",
    "verification_code": r"[A-F0-9]{16}",
}
# FDMS gateway specification, section 11. Never follow a URL supplied by a receipt.
QR = re.compile(
    r"https://(?:invoice|fdms)\.zimra\.co\.zw/"
    r"(?P<device>[0-9]{10})(?P<day>[0-9]{8})(?P<number>[0-9]{10})(?P<code>[0-9A-Fa-f]{16})"
)


def cents(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def fiscal_errors(inv: ExtractedInvoice) -> list[str]:
    errors = []
    code = (inv.verification_code or "").replace(" ", "").replace("-", "").upper()
    for field in (*REQUIRED_FDMS_FIELDS, "buyer_tin", "receipt_global_no"):
        if field == "receipt_global_no" and inv.receipt_global_no is None:
            continue
        value = code if field == "verification_code" else str(getattr(inv, field) or "")
        if (
            not re.fullmatch(FORMATS[field], value)
            or not value.strip("0")
            or (field == "device_id" and int(value) == 1)
        ):
            errors.append(f"Missing or invalid {field.replace('_', ' ')}.")
    if (inv.buyer_name or "").strip().casefold() in {
        "",
        "-",
        "n/a",
        "unknown",
        "none",
        "null",
    }:
        errors.append("Missing buyer name.")
    if inv.qr_payload_raw:
        match = QR.fullmatch(inv.qr_payload_raw)
        if not match:
            errors.append("Invalid ZIMRA FDMS QR payload.")
        else:
            if match["device"] != (inv.device_id or "").zfill(10):
                errors.append("QR device ID does not match receipt.")
            if int(match["number"]) != (inv.receipt_global_no or inv.receipt_counter):
                errors.append("QR receipt number does not match receipt.")
            if match["code"].upper() != code:
                errors.append("QR verification code does not match receipt.")
            day = match["day"]
            if inv.invoice_date != f"{day[4:]}-{day[2:4]}-{day[:2]}":
                errors.append("QR date does not match receipt.")
    return errors


def audit_summary(
    inv: ExtractedInvoice, errors: list[str], mixed=False
) -> AuditSummary:
    if not errors:
        title = "Receipt passed local fiscal checks"
        basis = "The mixed VAT totals balance" if mixed else "The amounts balance"
        explanation = f"{basis}. Recorded VAT is {normalize_currency(inv.currency)} {inv.vat_amount:,.2f}."
        action = "Reconcile the ledger with the TaRMS schedule before claiming."
    elif issues := fiscal_errors(inv):
        title = "Missing or inconsistent fiscal details"
        explanation = " ".join(issues)
        action = NEW_INVOICE
    else:
        title = (
            "Math discrepancy detected"
            if any(" mismatch." in e for e in errors)
            else "Review before posting"
        )
        explanation = errors[0]
        action = "Compare the flagged fields with the original receipt before posting."
    return AuditSummary(
        verdict_title=title,
        plain_english_explanation=explanation,
        recommended_action=action,
    )


def validate_invoice(inv: ExtractedInvoice) -> ValidationResult:
    errors = fiscal_errors(inv)
    if normalize_currency(inv.currency) not in SUPPORTED_CURRENCIES:
        errors.append("Unsupported currency. Use USD or ZiG.")
    if not inv.invoice_number.strip() or not inv.supplier_name.strip():
        errors.append("Missing invoice number or supplier name.")
    credit = inv.document_type == "CREDIT_NOTE"
    try:
        rate = get_expected_vat_rate(inv.invoice_date, credit, inv.original_rate)
    except ValueError:
        errors.append("Missing or invalid invoice date or original VAT rate.")
        rate = None
    if inv.confidence_score < CONFIDENCE_THRESHOLD:
        errors.append(
            f"Extraction confidence {inv.confidence_score:.1%} below {CONFIDENCE_THRESHOLD:.0%}. Review the source."
        )

    before_math = len(errors)
    differences = [Decimal(0)]

    def check(label, actual, expected):
        expected = cents(expected)
        diff = abs(Decimal(str(actual)) - expected)
        differences.append(diff)
        if diff:
            errors.append(f"{label} mismatch. Expected {expected}, found {actual:.2f}.")

    if not inv.line_items:
        errors.append("Missing line items.")
    sign = -1 if credit else 1
    subtotal, vat, total = (
        Decimal(str(v)) for v in (inv.subtotal, inv.vat_amount, inv.total_amount)
    )
    if subtotal * sign <= 0 or total * sign <= 0 or vat * sign < 0:
        errors.append("Amount signs do not match document type.")
    net = taxable = Decimal(0)
    for i, item in enumerate(inv.line_items, 1):
        actual = Decimal(str(item.total))
        unit = Decimal(str(item.unit_price))
        if actual * sign < 0 or (not credit and unit < 0):
            errors.append(f"Line {i} sign does not match document type.")
        base = cents(Decimal(str(item.quantity)) * abs(unit)) * sign
        standard = item.tax == "standard"
        gross = cents(base * (1 + rate)) if rate and standard else base
        check(
            f"Line {i}",
            actual,
            gross if abs(actual - gross) < abs(actual - base) else base,
        )
        net += base
        if standard:
            taxable += base
        elif item.tax not in ("zero_rated", "exempt"):
            errors.append(f"Line {i} has unknown tax treatment.")
    check("Subtotal", subtotal, net)
    if rate is not None:
        check("VAT", vat, taxable * rate)
    if not vat and taxable:
        errors.append("Zero VAT on standard items.")
    check("Grand total", total, subtotal + vat)
    mixed = taxable != net
    math_check = "MIXED_VAT_VALID" if mixed else "VALID"
    if len(errors) > before_math or rate is None:
        math_check = "INVALID"
    if errors:
        logger.warning(
            "receipt_validation_failed",
            extra={"error_count": len(errors), "math_check": math_check},
        )
    return ValidationResult(
        audit_summary=audit_summary(inv, errors, mixed),
        status="FLAGGED" if errors else "APPROVED",
        failure_reasons=errors,
        math_check=math_check,
        math_discrepancy=float(max(differences)),
    )
