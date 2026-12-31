import re
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from pydantic.json_schema import SkipJsonSchema

Money = Annotated[float, Field(ge=-1e12, le=1e12)]


class StrictModel(BaseModel):
    model_config = ConfigDict(
        strict=True, extra="forbid", allow_inf_nan=False, str_strip_whitespace=True
    )


PAYMENT = re.compile(
    r"^(?:cash(?: tendered)?|card|payment|tender(?:ed)?|change|ecocash|visa|mastercard)"
    r"(?:\s+(?:USD|ZWG|ZiG|US\$|due|paid|received|tendered))*$",
    re.IGNORECASE,
)
ADJUSTMENT = re.compile(
    r"^(?:(?:line|bill|invoice|item|whole bill) )?discount\b|^rounding\b", re.IGNORECASE
)


CHARGE = re.compile(
    r"^(?:service charge|levy|tip|deposit|rounding(?: adjustment)?|"
    r"(?:(?:line|bill|invoice|item|whole bill) )?discount)$",
    re.IGNORECASE,
)


class TaxRow(StrictModel):
    # Printed percentage, e.g. 15.5. A numeric zero alone cannot distinguish exemptions.
    rate: Money | None = None
    tax: Literal["standard", "zero_rated", "exempt"] | None = None
    net: Money | None = None
    vat: Money | None = None
    gross: Money | None = None


class Payment(StrictModel):
    description: str
    amount: Money | None
    currency: str | None = None
    change: bool = False


class LineItem(StrictModel):
    description: str = Field(min_length=1)
    quantity: float | None = Field(gt=0, le=1e9)
    unit_price: Money | None
    total: Money | None

    @property
    def amount_only(self):
        return (
            self.quantity is None
            and self.unit_price is None
            and bool(CHARGE.fullmatch(self.description))
        )

    # Read older ledger rows with "zero", but require reclassification for approval.
    tax: Literal[
        "standard", "zero_rated", "exempt", "zero", "unknown", "rounding", "outside_vat"
    ] = "standard"


def normalize_currency(value):
    if not isinstance(value, str):
        return value
    token = value.strip().upper()
    if token in {"$", "US$", "USD"}:
        return "USD"
    if token in {"ZIG", "ZWG"}:
        return "ZiG"
    return value.strip()


class ExtractedInvoice(StrictModel):
    document_type: Literal["TAX_INVOICE", "CREDIT_NOTE", "RECEIPT"] = "TAX_INVOICE"
    buyer_name: str | None = None
    buyer_address: str | None = None
    buyer_vat_number: str | None = None
    buyer_registered: bool | None = None
    full_tax_invoice: bool | None = None
    receipt_global_no: int | None = None
    tax_table: list[TaxRow] | None = None
    payments: list[Payment] | None = None
    buyer_tin: str | None = None
    supplier_name: str
    invoice_number: str
    invoice_date: str
    supplier_vat_number: str | None = None
    supplier_tin: str | None = None
    device_id: str | None = None
    fiscal_day: Annotated[int, Field(ge=-(10**15), le=10**15)] | None = None
    receipt_counter: Annotated[int, Field(ge=-(10**15), le=10**15)] | None = None
    verification_code: str | None = None
    line_items: list[LineItem]
    currency: str
    subtotal: Money | None
    vat_amount: Money | None
    total_amount: Money | None
    confidence_score: float = Field(default_factory=float, ge=0, le=1)
    raw_text: str | None = None
    field_confidence: SkipJsonSchema[dict[str, float] | None] = None
    scan_warnings: SkipJsonSchema[list[str] | None] = None
    qr_payload_raw: str | None = None

    @model_validator(mode="after")
    def check_signs(self):
        if self.document_type != "CREDIT_NOTE" and (
            any(
                v is not None and v < 0
                for v in (self.subtotal, self.vat_amount, self.total_amount)
            )
            or any(
                v is not None
                and v < 0
                and not ADJUSTMENT.match(line.description)
                and not PAYMENT.fullmatch(line.description)
                for line in self.line_items
                for v in (line.unit_price, line.total)
            )
        ):
            raise ValueError("Negative amounts require a credit note.")
        goods = []
        for line in self.line_items:
            if PAYMENT.fullmatch(line.description):
                if self.payments is None:
                    self.payments = []
                self.payments.append(
                    Payment(
                        description=line.description,
                        amount=line.total,
                        currency=next(
                            (
                                normalize_currency(word)
                                for word in line.description.split()
                                if normalize_currency(word) in ("USD", "ZiG")
                            ),
                            None,
                        ),
                        change=line.description.lower().startswith("change"),
                    )
                )
            else:
                goods.append(line)
        self.line_items = goods
        return self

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
    math_discrepancy: float | None = Field(ge=0)


def signed_amount(inv: dict, key: str):
    value = inv[key]
    if value is None:
        return None
    return -abs(value) if inv.get("document_type") == "CREDIT_NOTE" else value
