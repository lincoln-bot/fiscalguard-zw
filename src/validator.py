import re
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal

from src.config import (
    CONFIDENCE_THRESHOLD,
    HARARE,
    MATH_TOLERANCE,
    REQUIRED_FDMS_FIELDS,
    SUPPORTED_CURRENCIES,
    ZIG_START,
    vat_rate,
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
    "buyer_tin": (r"[0-9]{10}", "10 digits"),
    "device_id": (r"[0-9]{4,10}", "4–10 digits"),
    "fiscal_day": (r"[1-9][0-9]{0,8}", "positive integer"),
    "receipt_counter": (r"[1-9][0-9]{0,9}", "positive integer"),
    "verification_code": (
        r"[A-Za-z0-9]{8,32}",
        "8–32 alphanumeric characters or a readable QR code",
    ),
}

CROP_TIP = "Check that the top header and bottom fiscal footer of the receipt are not cropped out."
LINE_TOLERANCE = 0.10


def valid_field(field: str, value: object) -> bool:
    text = str(value or "")
    if field == "verification_code":
        text = text.replace(" ", "").replace("-", "")
    if not re.fullmatch(FORMATS[field][0], text) or not text.strip("0"):
        return False
    return field != "device_id" or int(text) > 1


# FDMS verification links contain a padded device, DDMMYYYY, padded receipt
# number and 16 hexadecimal verification characters. Never follow the URL.
FDMS_QR = re.compile(
    r"https://fdms\.zimra\.co\.zw/([0-9]{10})([0-9]{8})([0-9]{10})([a-f0-9]{16})",
    re.IGNORECASE | re.ASCII,
)


def parse_fdms_qr(payload: str) -> tuple[int, int] | None:
    match = FDMS_QR.fullmatch(payload)
    if not match or not match[4].strip("0"):
        return None
    try:
        datetime.strptime(match[2], "%d%m%Y")
    except ValueError:
        return None
    device, counter = int(match[1]), int(match[3])
    return (device, counter) if device > 1 and counter else None


def fiscal_errors(inv: ExtractedInvoice) -> list[str]:
    errors = []
    qr = (inv.qr_payload_raw or "").strip()
    ids = parse_fdms_qr(qr)
    if qr and not ids:
        errors.append("Invalid ZIMRA FDMS QR payload.")
    if ids:
        if not valid_field("device_id", inv.device_id) or ids[0] != int(inv.device_id):
            errors.append("QR device id does not match the printed receipt.")
        if ids[1] != inv.receipt_counter:
            errors.append("QR receipt counter does not match the printed receipt.")
        match = FDMS_QR.fullmatch(qr)
        if datetime.strptime(match[2], "%d%m%Y").date().isoformat() != inv.invoice_date:
            errors.append("QR date does not match the printed receipt.")
        code = re.sub(r"[ -]", "", inv.verification_code or "")
        if code and code.upper() != match[4].upper():
            errors.append("QR verification code does not match the printed receipt.")
    matching_qr = ids is not None and not errors
    for field in REQUIRED_FDMS_FIELDS:
        if field == "verification_code" and matching_qr and not inv.verification_code:
            continue
        if not valid_field(field, getattr(inv, field)):
            hint = FORMATS[field][1]
            message = f"Missing or invalid {field.replace('_', ' ')} ({hint})."
            if field in {"supplier_tin", "device_id"}:
                message += f" {CROP_TIP}"
            errors.append(message)
    return errors


def dec(value: float | Decimal) -> Decimal:
    return Decimal(str(value))


def cents(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def audit_summary(
    inv: ExtractedInvoice, errors: list[str], mixed: bool = False
) -> AuditSummary:
    def summary(title, explanation, action):
        if (
            errors
            and any(not getattr(inv, key) for key in REQUIRED_FDMS_FIELDS)
            and fiscal_errors(inv)
        ):
            action = "Request a new fiscal invoice"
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
            "Upload a clearer photo or verify all fields and line items in the work queue.",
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
            "Verify the ten digits in the work queue or request a corrected receipt.",
        )
    if errors[0].startswith("Extraction confidence"):
        return summary(
            "Check the scan against the original",
            "Some details were hard to read. Confirm the payment and VAT amounts before posting.",
            "Review every field in the work queue or upload a clearer photo.",
        )
    return summary(
        "Review before posting",
        errors[0].partition(". ")[0].rstrip(".")
        + ". Hold payment and any VAT claim until verified.",
        "Compare the flagged fields with the receipt in the work queue and correct any transcription errors.",
    )


def validate_invoice(
    inv: ExtractedInvoice, *, buyer_tin=None, confirmed=False, unsupported_device=False
) -> ValidationResult:
    errors = []
    if normalize_currency(inv.currency) not in SUPPORTED_CURRENCIES:
        errors.append("Unsupported currency. Use USD or ZiG.")
    if not inv.invoice_number or not inv.supplier_name:
        errors.append("Missing invoice number or supplier name.")
    try:
        issued = date.fromisoformat(inv.invoice_date)
    except ValueError:
        issued = None
        errors.append("Missing or invalid invoice date.")
    else:
        tomorrow = datetime.now(HARARE).date() + timedelta(days=1)
        if not ZIG_START <= issued <= tomorrow:
            errors.append("Invoice date outside the allowed range.")

    if inv.document_type == "TAX_INVOICE" or buyer_tin:
        if not (inv.buyer_name or "").strip():
            errors.append("Missing buyer name.")
        if not valid_field("buyer_tin", inv.buyer_tin):
            errors.append("Missing or invalid buyer tin (10 digits).")

        elif buyer_tin and inv.buyer_tin != buyer_tin:
            errors.append("Buyer TIN does not match this workspace.")
    if unsupported_device:
        errors.append(
            "Missing device ID on the original scan. Request a replacement or rescan with a matching QR."
        )
    errors.extend(fiscal_errors(inv))
    if not confirmed and inv.confidence_score < CONFIDENCE_THRESHOLD:
        errors.append(
            f"Extraction confidence {inv.confidence_score:.1%} below {CONFIDENCE_THRESHOLD:.0%}. Review the source."
        )
    if not inv.line_items:
        errors.append("Missing line items.")
    prior_errors = len(errors)
    differences = [Decimal(0)]

    def check(
        label: str,
        actual: float | Decimal,
        expected: Decimal,
        tolerance: float = MATH_TOLERANCE,
    ) -> None:
        expected = cents(expected)
        diff = abs(dec(actual) - expected)
        differences.append(diff)
        if diff > dec(tolerance):
            errors.append(f"{label} mismatch. Expected {expected}, found {actual:.2f}.")

    # An unreadable date must never produce an approval.
    rate = vat_rate(issued) if issued else Decimal(0)
    credit = inv.document_type == "CREDIT_NOTE"
    sign = -1 if credit and inv.subtotal < 0 else 1
    subtotal, vat = dec(inv.subtotal), dec(inv.vat_amount)
    net = taxable = printed = printed_taxable = Decimal(0)
    reduced = any(item.tax in ("zero_rated", "exempt") for item in inv.line_items)
    for i, item in enumerate(inv.line_items, 1):
        if item.tax not in ("standard", "zero_rated", "exempt"):
            errors.append(f"Line {i} needs an explicit tax classification.")
        # Credit notes may print positive unit prices and negative document totals.
        actual = dec(item.total)
        base = dec(item.quantity) * dec(item.unit_price)
        if credit:
            actual, base = abs(actual), abs(base)
        gross = cents(base * (1 + rate))
        base = cents(base)
        inclusive = item.tax == "standard" and abs(actual - gross) < abs(actual - base)
        check(
            f"Line {i}",
            actual,
            gross if inclusive else base,
            0 if reduced else LINE_TOLERANCE,
        )
        line_net = base if inclusive else actual
        printed += actual
        net += line_net
        if item.tax == "standard":
            printed_taxable += actual
            taxable += line_net
    # Some POS subtotals sum the printed lines, others exclude embedded VAT.
    if abs(subtotal - sign * printed) < abs(subtotal - sign * net):
        net, taxable = printed, printed_taxable
    check("Subtotal", inv.subtotal, sign * net, 0 if reduced else MATH_TOLERANCE)
    check("VAT", inv.vat_amount, sign * taxable * rate, 0)
    if not vat and inv.line_items and not reduced and not cents(taxable * rate):
        errors.append("Zero VAT requires explicit zero_rated or exempt lines.")
    mixed = reduced and 0 < taxable < net
    check(
        "Grand total",
        inv.total_amount,
        subtotal + vat,
        0 if reduced else MATH_TOLERANCE,
    )
    math_check = "MIXED_VAT_VALID" if mixed else "VALID"
    if len(errors) > prior_errors or not inv.line_items or not issued:
        math_check = "INVALID"
    return ValidationResult(
        audit_summary=audit_summary(inv, errors, mixed),
        status="FLAGGED" if errors else "APPROVED",
        failure_reasons=errors,
        math_check=math_check,
        math_discrepancy=float(max(differences)),
    )
