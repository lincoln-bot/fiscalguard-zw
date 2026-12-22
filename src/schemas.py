from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

Money = Annotated[float, Field(ge=0, le=1e12)]


class StrictModel(BaseModel):
    model_config = ConfigDict(
        strict=True, extra="forbid", allow_inf_nan=False, str_strip_whitespace=True
    )


class LineItem(StrictModel):
    description: str = Field(min_length=1)
    # Gemini cannot serialize exclusiveMinimum. Pydantic still enforces gt=0.
    quantity: float = Field(
        gt=0, le=1e9, json_schema_extra=lambda schema: schema.pop("exclusiveMinimum", None)
    )
    unit_price: Money
    total: Money
    tax: Literal["standard", "zero", "exempt"] = "standard"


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
    confidence_score: float = Field(ge=0, le=1)
    qr_payload_raw: str | None = None


class ValidationResult(StrictModel):
    status: Literal["APPROVED", "FLAGGED"]
    failure_reasons: list[str]
    math_discrepancy: float = Field(ge=0)
