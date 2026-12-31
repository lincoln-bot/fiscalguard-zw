import sys
from decimal import ROUND_HALF_UP, Decimal
from io import BytesIO
from unittest.mock import patch

import pytest
import qrcode
from PIL import Image
from pydantic import ValidationError

from src.config import PRE_2026_VAT_RATE, REQUIRED_FDMS_FIELDS, SAMPLES
from src.extractor import decode_qr, extract_invoice, offline, render_document
from src.ingest import Ledger, file_hash
from src.schemas import ExtractedInvoice
from src.validator import validate_invoice


@pytest.fixture(scope="module")
def scanned():
    return extract_invoice((SAMPLES / "01-USD-valid.pdf").read_bytes())


@pytest.fixture
def valid(scanned):
    return scanned.model_copy(deep=True, update={"qr_payload_raw": None})


@pytest.mark.parametrize("field", REQUIRED_FDMS_FIELDS)
def test_missing(valid, field):
    setattr(valid, field, None)
    result = validate_invoice(valid)
    assert (
        result.status == "FLAGGED"
        and field.replace("_", " ") in result.failure_reasons[0]
    )


@pytest.mark.parametrize(
    "field,value,reason",
    [
        ("supplier_tin", "123456789X", "supplier tin"),
        ("device_id", "ABC", "device id"),
        ("verification_code", "ABC!1234", "verification code"),
        ("receipt_counter", -1, "receipt counter"),
        ("fiscal_day", 0, "fiscal day"),
        ("currency", "ZAR", "currency"),
        ("confidence_score", 0.849, "confidence"),
        ("line_items", [], "line items"),
        ("invoice_number", "", "invoice number"),
        ("invoice_date", "2025-02-29", "date"),
        ("subtotal", 99, "Subtotal"),
        ("vat_amount", 0, "VAT"),
        ("total_amount", 90, "Grand total"),
    ],
)
def test_failure(valid, field, value, reason):
    setattr(valid, field, value)
    result = validate_invoice(valid)
    assert result.status == "FLAGGED" and reason in " ".join(result.failure_reasons)


@pytest.mark.parametrize("currency", ["USD", "ZiG"])
def test_thresholds(valid, currency):
    valid.currency = currency
    valid.confidence_score = 0.85
    valid.total_amount = 47.17
    assert validate_invoice(valid).status == "APPROVED"
    valid.total_amount = 47.18
    result = validate_invoice(valid)
    assert result.status == "FLAGGED" and result.math_discrepancy == 0.03


@pytest.mark.parametrize("tax", ["zero_rated", "exempt"])
def test_mixed_tax(valid, tax):
    valid.line_items[0].tax = tax
    assert validate_invoice(valid).status == "FLAGGED"
    valid.vat_amount = 0.75
    valid.total_amount = 41.75
    assert validate_invoice(valid).status == "APPROVED"
    valid.line_items[0].quantity = 2
    assert "Line 1" in validate_invoice(valid).failure_reasons[0]


@pytest.mark.parametrize(
    "changes",
    [
        {"total_amount": "3.14"},
        {"subtotal": -1},
        {"confidence_score": 1.01},
        {"vat_amount": float("nan")},
        {"extra": 1},
    ],
)
def test_strict_types(valid, changes):
    with pytest.raises(ValidationError):
        ExtractedInvoice.model_validate(valid.model_dump() | changes)


def test_duplicates_and_approval(tmp_path):
    db = Ledger(tmp_path / "db")
    data = (SAMPLES / "09-USD-missing-device.pdf").read_bytes()
    id, duplicate = db.audit("original", data)
    assert not duplicate and len(file_hash(data)) == 64
    with patch("src.ingest.extract_invoice") as mock:
        assert db.audit("renamed", data) == (id, True)
        mock.assert_not_called()
    (row,) = db.rows()
    assert db.source(id) == data and row["digest"] == file_hash(data)
    inv = ExtractedInvoice.model_validate_json(row["extracted"])
    assert db.review(id, 0, inv) == "FLAGGED"
    with pytest.raises(ValueError):
        db.review(id, 0, None)
    inv.device_id = "1234"
    assert db.review(id, 1, inv) == "FLAGGED"
    assert Ledger(tmp_path / "db", "other").rows() == []
    with db.connect() as conn:
        assert [
            r[0] for r in conn.execute("SELECT state FROM history ORDER BY event")
        ] == ["PENDING", "EXTRACTED", "FLAGGED", "FLAGGED", "FLAGGED"]


def test_rejection(tmp_path):
    db = Ledger(tmp_path / "db")
    id, _ = db.audit("test", (SAMPLES / "12-ZiG-blurry.png").read_bytes())
    assert db.review(id, 0, None) == "REJECTED"
    with pytest.raises(ValueError):
        db.review(id, 1, None)


def test_no_zbar(monkeypatch):
    monkeypatch.setitem(sys.modules, "pyzbar.pyzbar", None)
    with pytest.warns(RuntimeWarning, match="libzbar0"):
        assert decode_qr(Image.new("RGB", (40, 40))) is None


def test_unknown_qr_and_ocr(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    buf = BytesIO()
    render_document((SAMPLES / "01-USD-valid.pdf").read_bytes()).save(buf, "PNG")
    with patch(
        "src.extractor._ocr",
        return_value=(
            "TIN: 1234567890\nVAT: 1.50\nTotal: USD 11.50\nTape 2 5.00 10.00",
            0.8,
        ),
    ):
        inv = extract_invoice(buf.getvalue(), "OpenAI")
        assert (
            inv.qr_payload_raw and inv.vat_amount == 1.50 and inv.total_amount == 11.50
        )
        assert inv.line_items[0].total == 10 and inv.supplier_tin == "1234567890"
        assert validate_invoice(inv).status == "FLAGGED"
    assert validate_invoice(offline("")).status == "FLAGGED"


def test_mock_providers(valid, monkeypatch):
    buf = BytesIO()
    Image.new("RGB", (100, 100)).save(buf, "PNG")
    monkeypatch.setenv("GEMINI_API_KEY", "mock")
    monkeypatch.setenv("OPENAI_API_KEY", "mock")
    with patch("google.genai.Client") as client:
        call = client.return_value.__enter__.return_value.models.generate_content
        call.return_value.text = valid.model_dump_json()
        result = extract_invoice(buf.getvalue(), "Gemini")
        assert (
            result.invoice_number == valid.invoice_number
            and result.qr_payload_raw is None
        )
        call.assert_called_once()
    with patch("openai.OpenAI") as client:
        call = client.return_value.__enter__.return_value.responses.parse
        call.return_value.output_parsed = valid
        assert extract_invoice(buf.getvalue(), "OpenAI").currency == "USD"
        call.assert_called_once()


def test_invalid_input():
    with pytest.raises(ValueError):
        render_document(b"")
    with pytest.raises(OSError):
        render_document(b"unreadable")


def test_exif_rotation():
    photo = Image.new("RGB", (80, 40), "white")
    photo.paste("black", (0, 0, 40, 40))
    exif = Image.Exif()
    exif[274] = 6  # Rotate 90 degrees clockwise.
    buf = BytesIO()
    photo.save(buf, "JPEG", exif=exif)
    upright = render_document(buf.getvalue())
    assert upright.size == (40, 80)
    assert upright.getpixel((20, 10))[0] < 10
    assert upright.getpixel((20, 70))[0] > 245
    assert not upright.getexif()


@pytest.mark.parametrize("fmt", ["PNG", "HEIF"])
def test_flatten_transparency(fmt):
    buf = BytesIO()
    image = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    if fmt == "HEIF":
        from pillow_heif import from_pillow

        from_pillow(image).save(buf)
    else:
        image.save(buf, fmt)
    image = render_document(buf.getvalue())
    assert image.mode == "RGB"
    assert image.getpixel((0, 0)) == (255, 255, 255)


def test_gemini_model_and_nullable_schema(monkeypatch):
    import json

    from google.genai import types

    monkeypatch.setenv("GEMINI_API_KEY", "mock")
    photo = BytesIO()
    Image.new("RGB", (64, 64)).save(photo, "PNG")
    invoice = offline("Vendor: Test")
    content = {"parts": [{"text": invoice.model_dump_json()}]}
    response = types.HttpResponse(
        body=json.dumps({"candidates": [{"content": content}]})
    )
    # Mock below schema conversion so unsupported Pydantic keywords fail this test.
    with patch("google.genai._api_client.BaseApiClient.request") as request:
        request.return_value = response
        assert extract_invoice(photo.getvalue(), "Gemini") == invoice
    assert [call.args[1] for call in request.call_args_list] == [
        "models/gemini-3.8-flash:generateContent",
    ]
    schema = request.call_args.args[2]["generationConfig"]["responseSchema"]
    assert schema["properties"]["device_id"]["nullable"]
    assert schema["properties"]["fiscal_day"]["nullable"]


def test_quantity_still_requires_positive_value():
    from src.schemas import LineItem

    with pytest.raises(ValidationError, match="greater than 0"):
        LineItem(description="Tape", quantity=0, unit_price=1, total=0)


def test_gemini_invoice_request_and_response(monkeypatch):
    import json

    from google.genai import types

    from src.extractor import online

    monkeypatch.setenv("GEMINI_API_KEY", "mock")
    invoice = {
        "document_type": "TAX_INVOICE",
        "buyer_name": "Test Buyer",
        "buyer_tin": "2000123456",
        "supplier_name": "Harare Office Supplies",
        "invoice_number": "INV-1048",
        "invoice_date": "2026-03-12",
        "supplier_tin": "1234567890",
        "device_id": None,
        "fiscal_day": 92,
        "receipt_counter": 17,
        "verification_code": None,
        "line_items": [
            {
                "description": "A4 paper",
                "quantity": 2,
                "unit_price": 5,
                "total": 10,
                "tax": "standard",
            }
        ],
        "currency": "USD",
        "subtotal": 10,
        "vat_amount": 1.50,
        "total_amount": 11.50,
        "confidence_score": 0.97,
        "qr_payload_raw": None,
    }
    content = {"role": "model", "parts": [{"text": json.dumps(invoice)}]}
    candidate = {"content": content, "finishReason": "STOP"}
    with patch("google.genai._api_client.BaseApiClient.request") as request:
        request.return_value = types.HttpResponse(
            body=json.dumps({"candidates": [candidate]})
        )
        result = online(Image.new("RGB", (64, 64)), "Gemini")

    request.assert_called_once()
    config = request.call_args.args[2]["generationConfig"]
    assert config["responseMimeType"] == "application/json"
    schema = config["responseSchema"]
    assert "quantity" in schema["properties"]["line_items"]["items"]["properties"]
    serialized = json.dumps(schema)
    for key in ("additionalProperties", "additional_properties", "$ref", "$defs"):
        assert f'"{key}":' not in serialized
    assert isinstance(result, ExtractedInvoice)
    assert result.model_dump() == {
        **invoice,
        "supplier_vat_number": None,
        "buyer_address": None,
        "buyer_vat_number": None,
        "buyer_registered": None,
        "full_tax_invoice": None,
        "receipt_global_no": None,
        "tax_table": None,
        "payments": None,
        "field_confidence": None,
        "raw_text": None,
        "scan_warnings": None,
    }


@pytest.mark.parametrize("total", [41.70, 41.75, 41.80])
def test_mixed_vat_without_line_tax_labels(valid, total):
    valid.vat_amount = 0.75
    valid.total_amount = total
    result = validate_invoice(valid)
    assert result.status == "FLAGGED"
    assert result.math_check == "INVALID"
    assert result.math_discrepancy == 5.40

    valid.line_items[0].quantity = 2
    result = validate_invoice(valid)
    assert result.status == "FLAGGED"
    assert result.math_check == "INVALID"


@pytest.mark.parametrize("vat,total", [(0.75, 41.81), (7, 48)])
def test_mixed_vat_rejects_unbalanced_or_excess_tax(valid, vat, total):
    valid.vat_amount = vat
    valid.total_amount = total
    result = validate_invoice(valid)
    assert result.status == "FLAGGED"
    assert result.math_check == "INVALID"


@pytest.mark.parametrize(
    "tin,device,counter,code",
    [
        ("BP No", "Fiscal Device", "Receipt No", "Verification Code"),
        ("VAT Reg", "FDMS ID", "Counter", "Fiscal Signature"),
    ],
)
def test_zimra_labels(tin, device, counter, code):
    from src.extractor import PROMPT

    invoice = offline(
        f"{tin}: 0123456789\n{device}: 001234\nFiscal Day: 17\n"
        f"{counter}: 42\n{code}: 0123456789ABCDEF\nVAT: 0.75"
    )
    if tin == "VAT Reg":
        assert invoice.supplier_vat_number == "0123456789"
        assert invoice.supplier_tin is None
    else:
        assert invoice.supplier_tin == "0123456789"
    assert invoice.device_id == "001234"
    assert invoice.fiscal_day == 17
    assert invoice.receipt_counter == 42
    assert invoice.verification_code == "0123456789ABCDEF"
    assert invoice.vat_amount == 0.75
    for label, field in zip(
        (tin, device, "Fiscal Day", counter, code), REQUIRED_FDMS_FIELDS
    ):
        if label == "VAT Reg":
            field = "supplier_vat_number"
        assert any(
            label in line and line.endswith(field) for line in PROMPT.splitlines()
        )


@pytest.mark.parametrize("score", [None, 0.0, 0.45])
def test_vision_confidence(valid, score):
    from src.extractor import online

    valid.confidence_score = score or 0.0
    with patch("google.genai.Client") as client:
        call = client.return_value.__enter__.return_value.models.generate_content
        call.return_value.text = valid.model_dump_json(
            exclude={"confidence_score"} if score is None else set()
        )
        result = online(Image.new("RGB", (64, 64)), "Gemini")
    assert result.confidence_score == (score or 0.0)


@pytest.mark.parametrize(
    "missing", [{}, {"supplier_name": ""}, {"currency": ""}, {"total_amount": 0}]
)
def test_openai_preserves_zero_confidence(valid, missing):
    from src.extractor import online

    with patch("openai.OpenAI") as client:
        call = client.return_value.__enter__.return_value.responses.parse
        call.return_value.output_parsed = valid.model_copy(
            update={"confidence_score": 0.0, **missing}
        )
        result = online(Image.new("RGB", (64, 64)), "OpenAI")
    assert result.confidence_score == 0


@pytest.mark.parametrize(
    "symbol, expected",
    [
        ("$", "USD"),
        ("US$", "USD"),
        ("ZWG", "ZiG"),
        ("zig", "ZiG"),
    ],
)
def test_receipt_currency(valid, symbol, expected):
    valid.currency = symbol
    assert validate_invoice(valid).status == "APPROVED"
    assert ExtractedInvoice.model_validate(valid.model_dump()).currency == expected
    scanned = offline(f"Total: {symbol}11.50")
    assert scanned.currency == expected
    assert scanned.total_amount == 11.5


@pytest.mark.parametrize("tax", ["zero_rated", "exempt"])
def test_mixed_summary_requires_exact_sum(valid, tax):
    valid.line_items[0].tax = tax
    valid.vat_amount = 0.75
    valid.total_amount = 41.75
    result = validate_invoice(valid)
    assert result.status == "APPROVED"
    assert result.math_check == "MIXED_VAT_VALID"
    assert "mixed VAT" in result.audit_summary.plain_english_explanation
    valid.total_amount = 41.76
    assert validate_invoice(valid).math_check == "INVALID"


def test_audit_summary(valid):
    approved = validate_invoice(valid).audit_summary
    assert "passed" in approved.verdict_title
    assert "USD 6.15" in approved.plain_english_explanation
    assert "ledger" in approved.recommended_action
    valid.total_amount += 2
    mismatch = validate_invoice(valid).audit_summary
    assert "Math discrepancy" in mismatch.verdict_title
    assert "47.15" in mismatch.plain_english_explanation
    valid.verification_code = None
    missing = validate_invoice(valid).audit_summary
    assert "verification code" in missing.verdict_title
    assert missing.recommended_action == "Request a new fiscal invoice"


def test_large_phone_photo(valid, monkeypatch):
    import base64

    from src.extractor import online

    monkeypatch.setenv("OPENAI_API_KEY", "mock")
    monkeypatch.delenv("OPENAI_BASE_URL", raising=False)
    monkeypatch.setenv("OPENAI_MODEL", "primary")
    source = BytesIO()
    Image.new("RGB", (1500, 2000)).save(source, "PNG", compress_level=0)
    assert len(source.getvalue()) > 8 * 1024**2
    image = render_document(source.getvalue())
    with patch("openai.OpenAI") as client:
        call = client.return_value.__enter__.return_value.responses.parse
        call.return_value.output_parsed = valid
        online(image, "OpenAI")
        url = call.call_args.kwargs["input"][0]["content"][1]["image_url"]
    assert url.startswith("data:image/jpeg;base64,")
    with Image.open(BytesIO(base64.b64decode(url.split(",")[1]))) as sent:
        assert sent.format == "JPEG"
        assert sent.size == (1200, 1600)
    assert image.size == (1500, 2000)


@pytest.mark.parametrize(
    "configured, expected",
    [
        (None, ["qwen/qwen3.8-27b"]),
        ("  ", ["qwen/qwen3.8-27b"]),
        ("qwen/qwen3.8-27b", ["qwen/qwen3.8-27b"]),
        ("primary", ["primary", "qwen/qwen3.8-27b"]),
    ],
)
def test_groq_vision_models(monkeypatch, configured, expected):
    from src.errors import VisionError
    from src.extractor import online

    monkeypatch.setenv("OPENAI_API_KEY", "mock")
    monkeypatch.setenv("OPENAI_BASE_URL", "https://api.groq.com/openai/v1")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    if configured is None:
        monkeypatch.delenv("OPENAI_MODEL", raising=False)
    else:
        monkeypatch.setenv("OPENAI_MODEL", configured)
    with patch("openai.OpenAI") as client:
        api = client.return_value.__enter__.return_value
        call = api.chat.completions.create
        call.side_effect = RuntimeError("unavailable")
        with pytest.raises(VisionError):
            online(Image.new("RGB", (40, 40)), "OpenAI")
        assert [c.kwargs["model"] for c in call.call_args_list] == expected
        api.responses.parse.assert_not_called()


@pytest.mark.parametrize("status", [429, 503])
def test_router_fallback(valid, monkeypatch, status):
    import httpx
    from openai import APIStatusError

    from src.extractor import OPENROUTER_FREE_MODELS, online

    monkeypatch.setenv("OPENAI_API_KEY", "mock")
    monkeypatch.setenv("OPENAI_BASE_URL", "https://openrouter.ai/api/v1")
    monkeypatch.setenv("OPENAI_MODEL", "primary")
    response = httpx.Response(
        status, request=httpx.Request("POST", "https://example.org")
    )
    error = APIStatusError("busy", response=response, body=None)
    with patch("openai.OpenAI") as client:
        call = client.return_value.__enter__.return_value.chat.completions.create
        result = call.return_value
        result.choices[0].message.content = valid.model_dump_json()
        call.side_effect = [error, error, result]
        assert online(Image.new("RGB", (40, 40)), "OpenAI") == valid
        assert [c.kwargs["model"] for c in call.call_args_list] == [
            "primary",
            *OPENROUTER_FREE_MODELS,
        ]


def test_mixed_vat_when_tax_rounds_to_full_rate(valid):
    line = valid.line_items[1]
    line.quantity = 1
    line.unit_price = line.total = 0.01
    line.tax = "exempt"
    valid.line_items[0].quantity = 1
    valid.line_items[0].unit_price = valid.line_items[0].total = 36.04
    valid.subtotal = 36.05
    valid.vat_amount = 5.41
    valid.total_amount = 41.46
    assert validate_invoice(valid).math_check == "MIXED_VAT_VALID"


@pytest.mark.parametrize("gross", [False, True])
@pytest.mark.parametrize("offset", [-0.11, -0.10, 0, 0.10, 0.11])
def test_retail_line_tolerance(valid, gross, offset):
    line = valid.line_items[0]
    line.total = round((41.40 if gross else 36) + offset, 2)
    if not gross:
        valid.subtotal = round(line.total + 5, 2)
        valid.vat_amount = float(
            (Decimal(str(valid.subtotal)) * PRE_2026_VAT_RATE).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
        )
        valid.total_amount = round(valid.subtotal + valid.vat_amount, 2)
    result = validate_invoice(valid)
    assert result.math_discrepancy == pytest.approx(abs(offset))
    if abs(offset) <= 0.10:
        assert result.status == "APPROVED"
    else:
        assert result.status == "FLAGGED"
        assert result.failure_reasons[0].startswith("Line 1 mismatch")


@pytest.mark.parametrize("code", ["Zx123456", "G" * 16, "a7" * 16])
def test_printed_verification_code(valid, code):
    valid.qr_payload_raw = None
    valid.verification_code = code
    assert validate_invoice(valid).status == "APPROVED"


@pytest.mark.parametrize("code", [None, "A" * 7, "B" * 33, "bad!code"])
def test_truncated_qr_cannot_replace_verification_code(valid, code):
    valid.verification_code = code
    valid.qr_payload_raw = "   "
    assert validate_invoice(valid).status == "FLAGGED"
    valid.qr_payload_raw = "https://fdms.zimra.co.zw/receipt/12345678"
    assert validate_invoice(valid).status == "FLAGGED"


@pytest.mark.parametrize("field", ["device_id", "supplier_tin"])
def test_qr_still_requires_identifiers(valid, field):
    valid.qr_payload_raw = (
        "https://fdms.zimra.co.zw/0000030001011020250000000001AC29B00F1CDE0001"
    )
    valid.verification_code = None
    setattr(valid, field, None)
    result = validate_invoice(valid)
    assert result.status == "FLAGGED"
    assert field.replace("_", " ") in " ".join(result.failure_reasons)
    tip = "Check that the top header and bottom fiscal footer of the receipt are not cropped out."
    assert tip in " ".join(result.failure_reasons)
    assert result.audit_summary.recommended_action == "Request a new fiscal invoice"


def test_decoded_qr_verifies_receipt(valid, monkeypatch):
    payload = "https://fdms.zimra.co.zw/0000030001011020250000000001AC29B00F1CDE0001"
    buf = BytesIO()
    qrcode.make(payload).save(buf, "PNG")
    monkeypatch.setenv("OPENAI_API_KEY", "mock")
    valid.verification_code = None
    valid.qr_payload_raw = None
    with patch("src.extractor.online", return_value=valid):
        receipt = extract_invoice(buf.getvalue(), "OpenAI")
    assert receipt.qr_payload_raw == payload
    assert validate_invoice(receipt).status == "APPROVED"


@pytest.mark.parametrize("name", ["01-USD-valid.pdf", "02-ZiG-exempt.png"])
def test_offline_approval_independent_of_file_identity(name):
    inv = extract_invoice((SAMPLES / name).read_bytes() + b"\n")
    assert validate_invoice(inv).status == "APPROVED"
