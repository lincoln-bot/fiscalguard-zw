from pathlib import Path

STANDARD_VAT_RATE = 0.15
SUPPORTED_CURRENCIES = ["USD", "ZiG"]
MATH_TOLERANCE = 0.02
MIXED_VAT_TOLERANCE = 0.05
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
