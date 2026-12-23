from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, PrivateAttr, field_validator

Money = Annotated[float, Field(ge=0, le=1e12)]


class StrictModel(BaseModel):
    model_config = ConfigDict(
        strict=True, extra="forbid", allow_inf_nan=False, str_strip_whitespace=True
    )


class LineItem(StrictModel):
    description: str = Field(min_length=1)
    quantity: float = Field(gt=0, le=1e9)
    unit_price: Money
    total: Money
    tax: Literal["standard", "zero", "exempt"] = "standard"


def normalize_currency(value):
    if not isinstance(value, str):
        return value
    token = value.strip().upper()
    if token in {"$", "US$", "USD$", "U.S.D", "USD"}:
        return "USD"
    if token in {"ZIG", "ZWG", "Z$", "ZIG$"}:
        return "ZiG"
    return value.strip()


class ExtractedInvoice(StrictModel):
    supplier_name: str
    invoice_number: str
    invoice_date: str
    supplier_tin: str | None = None
    device_id: str | None = None
    fiscal_day: Annotated[int, Field(ge=-(10**15), le=10**15)] | None = None
    receipt_counter: Annotated[int, Field(ge=-(10**15), le=10**15)] | None = None
    verification_code: str | None = None
    line_items: list[LineItem]
    currency: str
    subtotal: Money
    vat_amount: Money
    total_amount: Money
    confidence_score: float = Field(default_factory=float, ge=0, le=1)
    qr_payload_raw: str | None = None

    _offline_fallback: bool = PrivateAttr(default=False)

    @field_validator("currency", mode="before")
    @classmethod
    def canonical_currency(cls, value):
        return normalize_currency(value)


class AuditSummary(StrictModel):
    verdict_title: str
    plain_english_explanation: str
    recommended_action: str


class ValidationResult(StrictModel):
    audit_summary: AuditSummary
    status_note: str | None = None
    status: Literal["APPROVED", "FLAGGED"]
    failure_reasons: list[str]
    math_check: Literal["VALID", "MIXED_VAT_VALID", "INVALID"] | None = None
    math_discrepancy: float = Field(ge=0)
