from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

HARARE = timezone(timedelta(hours=2))
ZIG_START = date(2024, 4, 1)
VAT_CHANGE = date(2026, 1, 1)
PRE_2026_VAT_RATE = Decimal("0.15")
CURRENT_VAT_RATE = Decimal("0.155")


def vat_rate(invoice_date: date) -> Decimal:
    return CURRENT_VAT_RATE if invoice_date >= VAT_CHANGE else PRE_2026_VAT_RATE


# Compatibility for the dashboard's numeric rate.
STANDARD_VAT_RATE = float(vat_rate(datetime.now(HARARE).date()))
SUPPORTED_CURRENCIES = ["USD", "ZiG"]
MATH_TOLERANCE = 0.02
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
