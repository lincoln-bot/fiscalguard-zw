from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

HARARE = timezone(timedelta(hours=2))
EARLIEST_INVOICE = date(2024, 4, 1)
RATE_CHANGE = date(2026, 1, 1)
OLD_RATE = Decimal("0.15")
STANDARD_VAT_RATE = Decimal("0.155")
TARMS_TOLERANCE = Decimal("0.05")
SUPPORTED_CURRENCIES = ("USD", "ZiG")
CONFIDENCE_THRESHOLD = 0.85
REQUIRED_FDMS_FIELDS = (
    "supplier_tin",
    "device_id",
    "fiscal_day",
    "receipt_counter",
    "verification_code",
)
DATA = Path(__file__).resolve().parents[1] / "data"
SAMPLES = DATA / "sample_invoices"


def get_expected_vat_rate(
    invoice_date: str | date, is_credit_note=False, original_rate=None
) -> Decimal:
    """Finance Act (No. 7) of 2025. Rates are fractions, not percentages."""
    day = (
        date.fromisoformat(invoice_date)
        if isinstance(invoice_date, str)
        else invoice_date
    )
    if isinstance(invoice_date, str) and day.isoformat() != invoice_date:
        raise ValueError("Expected YYYY-MM-DD.")
    if not EARLIEST_INVOICE <= day <= datetime.now(HARARE).date() + timedelta(days=1):
        raise ValueError("Invoice date outside supported range.")
    rate = OLD_RATE if day < RATE_CHANGE else STANDARD_VAT_RATE
    if original_rate is not None:
        original = Decimal(str(original_rate))
        if not is_credit_note or original not in (OLD_RATE, rate):
            raise ValueError("Invalid original VAT rate for this document.")
        return original
    return rate
