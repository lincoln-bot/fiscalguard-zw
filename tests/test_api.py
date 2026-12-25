import csv
import io
import json
import uuid

import pytest
from fastapi.testclient import TestClient

from src.api import app
from src.config import DATA, SAMPLES

TRUTH = json.loads((DATA / "ground_truth.json").read_text())


@pytest.fixture
def client(auth, tmp_path, monkeypatch):
    monkeypatch.setenv("FISCALGUARD_DB", str(tmp_path / "api.db"))
    with TestClient(
        app, headers={"Authorization": auth, "X-Workspace": str(uuid.uuid4())}
    ) as c:
        assert c.post("/api/buyer", json={"tin": "2000123456"}).is_success
        yield c


def test_healthcheck_without_workspace():
    with TestClient(app) as client:
        response = client.get("/", headers={"Origin": "https://fiscalguard.vercel.app"})
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "service": "FiscalGuard ZW API"}
    assert response.headers["access-control-allow-origin"] == "*"
    assert "access-control-allow-credentials" not in response.headers


def test_vercel_preview_preflight(client):
    response = client.options(
        "/api/audit/upload",
        headers={
            "Origin": "https://fiscalguard-preview.vercel.app",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "X-Workspace, X-Request-ID",
        },
    )
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "*"
    assert "POST" in response.headers["access-control-allow-methods"]
    assert "x-request-id" in response.headers["access-control-allow-headers"].lower()
    assert "access-control-allow-credentials" not in response.headers


def run(client, name):
    result = client.post("/api/audit/sample/" + name)
    assert result.status_code == 200, result.text
    return result.json()


@pytest.mark.parametrize("name", TRUTH)
def test_samples(client, name):
    row = run(client, name)
    assert row["state"] == TRUTH[name]["expected_status"]
    assert (
        row["extracted"]["invoice_number"] == TRUTH[name]["invoice"]["invoice_number"]
    )
    assert client.get(f"/api/preview/{row['id']}").content.startswith(b"\xff\xd8")


def test_review(client):
    r = run(client, "07-USD-vat-error.pdf")
    assert client.get("/api/dashboard").json()["risk"]["USD"] == 15.55
    assert len(client.get("/api/ledger/export").text.splitlines()) == 1
    assert client.get("/api/exceptions").json()[0]["id"] == r["id"]
    path = f"/api/exceptions/{r['id']}/resolve"
    inv = r["extracted"]
    review = {"edited_by": "Tariro", "reason": "Checked original", "edited": inv}
    assert (
        client.post(path, json={**review, "revision": 0}).json()["state"] == "FLAGGED"
    )
    inv.update(
        vat_amount=11.55,
        total_amount=88.55,
        qr_payload_raw="fake",
        supplier_name="=SUM(A1)",
    )
    result = client.post(path, json={**review, "revision": 1}).json()
    assert result["state"] == "MANUALLY_APPROVED"
    assert result["extracted"]["qr_payload_raw"] != "fake"
    assert client.post(path, json={"revision": 1, "edited": None}).status_code == 409
    assert client.get("/api/exceptions").json() == []
    report = client.get("/api/dashboard?days=7").json()
    assert len(report["trend"]) == 7
    assert report["protected"] == {"USD": 11.55, "ZiG": 0}
    assert report["trend"][-1]["USD"] == 11.55
    assert report["risk"]["USD"] == 0
    assert len(client.get("/api/ledger/export").text.splitlines()) == 1
    rows = list(
        csv.reader(io.StringIO(client.get("/api/ledger/export?samples=true").text))
    )
    assert rows[1][1] == "'=SUM(A1)"
    assert rows[1][-2:] == ["11.55", "88.55"]


def test_reject_and_isolate(client):
    r = run(client, "09-USD-missing-device.pdf")
    path = f"/api/exceptions/{r['id']}/resolve"
    other = {"X-Workspace": str(uuid.uuid4())}
    assert client.post(
        "/api/buyer", headers=other, json={"tin": "2000123456"}
    ).is_success
    assert client.get("/api/ledger", headers=other).json() == []
    assert client.get(f"/api/preview/{r['id']}", headers=other).status_code == 404
    body = {"revision": 0, "edited": None}
    assert client.post(path, json=body, headers=other).status_code == 404
    assert client.post(path, json=body).json()["state"] == "REJECTED"
    assert client.get("/api/dashboard").json()["total"] == 0


def test_upload(client):
    name = "02-ZiG-exempt.png"
    files = {"file": (name, (SAMPLES / name).read_bytes())}
    assert client.post("/api/preview", files=files).status_code == 200
    assert client.post("/api/audit/upload", files=files).json()["state"] == "APPROVED"
    assert run(client, name)["duplicate"]
    assert len(client.get("/api/ledger").json()) == 1
    assert client.post("/api/audit/sample/unknown").status_code == 404
    assert (
        client.post(
            "/api/audit/upload", files={"file": ("bad.png", b"bad")}
        ).status_code
        == 415
    )
    assert (
        client.post(
            "/api/audit/upload", files={"file": ("bad.pdf", b"%PDF")}
        ).status_code
        == 422
    )


@pytest.mark.parametrize("provider", ["Gemini", "OpenAI"])
def test_vision(client, monkeypatch, provider):
    from PIL import Image

    from src import extractor
    from src.schemas import ExtractedInvoice

    buf = io.BytesIO()
    Image.new("RGB", (200, 200), "white").save(buf, "JPEG")
    files = {"file": ("receipt.jpg", buf.getvalue())}
    key = provider.upper() + "_API_KEY"
    path = "/api/audit/upload?provider=" + provider
    monkeypatch.delenv(key, raising=False)
    assert client.post(path, files=files).status_code == 503
    monkeypatch.setenv(key, "test")

    def fake(image, selected):
        assert selected == provider
        return ExtractedInvoice.model_validate(TRUTH["01-USD-valid.pdf"]["invoice"])

    monkeypatch.setattr(extractor, "online", fake)
    assert client.post(path, files=files).json()["state"] == "APPROVED"
    assert "Harare Hardware" in client.get("/api/ledger/export").text


@pytest.mark.parametrize(
    "code, reason", [(429, "Rate Limit"), (401, "Invalid API Key")]
)
def test_vision_failure_never_cached(client, monkeypatch, code, reason):
    from unittest.mock import patch

    import httpx
    from openai import APIStatusError
    from PIL import Image

    monkeypatch.setenv("OPENAI_API_KEY", "mock")
    monkeypatch.setenv("OPENAI_MODEL", "primary")
    monkeypatch.setenv("OPENAI_BASE_URL", "https://openrouter.ai/api/v1")
    image = io.BytesIO()
    Image.new("RGB", (100, 100)).save(image, "JPEG")
    path = "/api/audit/upload?provider=OpenAI"
    files = {"file": ("phone.jpg", image.getvalue())}
    response = httpx.Response(
        code, request=httpx.Request("POST", "https://example.org")
    )
    busy = APIStatusError("sensitive data", response=response, body=None)
    with (
        patch("openai.OpenAI") as sdk,
        patch("src.extractor._ocr") as ocr,
    ):
        api = sdk.return_value.__enter__.return_value
        api.chat.completions.create.side_effect = busy
        result = client.post(path, files=files)
        assert result.status_code == code
        assert result.json() == {"detail": f"OpenRouter API Error: {code} {reason}"}
        assert api.chat.completions.create.call_count == 3
        ocr.assert_not_called()
    assert client.get("/api/ledger").json() == []


def test_json_errors(client, monkeypatch):
    from src import api

    assert isinstance(client.get("/api/dashboard?days=0").json()["detail"], str)

    def broken(*args):
        raise RuntimeError("private details")

    monkeypatch.setattr(api, "summary", broken)
    with TestClient(app, raise_server_exceptions=False, headers=client.headers) as safe:
        response = safe.get("/api/dashboard")
    assert response.status_code == 500
    assert "private details" not in response.json()["detail"]


def receipt_pdf(count):
    from reportlab.pdfgen.canvas import Canvas

    buffer = io.BytesIO()
    pdf = Canvas(buffer)
    for i in range(count):
        pdf.setPageSize((144, 216 + i * 72))
        pdf.drawString(12, 20, f"Receipt page {i + 1}")
        pdf.showPage()
    pdf.save()
    return buffer.getvalue()


@pytest.mark.parametrize("count", [1, 2])
def test_vision_pdf_pages(client, monkeypatch, count):
    import base64
    from unittest.mock import patch

    from PIL import Image

    from src.schemas import ExtractedInvoice

    monkeypatch.setenv("OPENAI_API_KEY", "mock")
    monkeypatch.setenv("OPENAI_MODEL", "primary")
    monkeypatch.delenv("OPENAI_BASE_URL", raising=False)
    files = {"file": ("receipt.pdf", receipt_pdf(count))}
    with patch("openai.OpenAI") as sdk:
        call = sdk.return_value.__enter__.return_value.responses.parse
        call.return_value.output_parsed = ExtractedInvoice.model_validate(
            TRUTH["01-USD-valid.pdf"]["invoice"]
        )
        response = client.post("/api/audit/upload?provider=OpenAI", files=files)
        assert response.status_code == 200, response.text
        images = call.call_args.kwargs["input"][0]["content"][1:]
    assert len(images) == count
    for i, part in enumerate(images):
        mime, encoded = part["image_url"].split(",")
        assert mime == "data:image/png;base64"
        with Image.open(io.BytesIO(base64.b64decode(encoded))) as page:
            assert page.mode == "RGB" and page.format == "PNG"
            assert page.size == (400, 600 + i * 200)
            assert page.info["dpi"] == pytest.approx((200, 200), abs=0.01)
            assert page.getextrema()[0][0] < 255


def test_force_refresh_keeps_id_and_previous_result_on_error(client, monkeypatch):
    from unittest.mock import patch

    from google.genai.errors import APIError

    monkeypatch.setenv("GEMINI_API_KEY", "mock")
    files = {"file": ("receipt.pdf", receipt_pdf(2))}
    first = client.post("/api/audit/upload", files=files).json()
    assert first["state"] == "FLAGGED"
    path = "/api/audit/upload?provider=Gemini"
    with patch("google.genai.Client") as sdk:
        call = sdk.return_value.__enter__.return_value.models.generate_content
        cached = client.post(path, files=files).json()
        assert cached["duplicate"] and cached["id"] == first["id"]
        call.assert_not_called()
        call.side_effect = APIError(503, {"error": {"message": "Unavailable"}})
        failed = client.post(path + "&force=true", files=files)
        assert failed.status_code == 503
        assert failed.json()["detail"] == "Gemini API Error: 503 Unavailable"
        assert call.call_count == 1
        assert client.post(path, files=files).json() == cached
        call.side_effect = None
        call.return_value.text = json.dumps(TRUTH["01-USD-valid.pdf"]["invoice"])
        row = client.post(path + "&force=true", files=files).json()
        assert len(call.call_args.kwargs["contents"]) == 3
        assert call.call_args.kwargs["contents"][1].inline_data.mime_type == "image/png"
    assert not row["duplicate"]
    assert row["id"] == first["id"] and row["revision"] == first["revision"] + 1
    assert row["provider"] == "Gemini" and row["state"] == "APPROVED"
    assert row["extracted"]["currency"] == "USD"
    assert len(client.get("/api/ledger").json()) == 1
    assert client.post(path, files=files).json()["revision"] == row["revision"]


def test_force_refresh_preserves_concurrent_review(client, monkeypatch):
    from src import ingest

    name = "09-USD-missing-device.pdf"
    original = run(client, name)
    extract = ingest.extract_invoice

    def concurrent_review(data, provider):
        result = client.post(
            f"/api/exceptions/{original['id']}/resolve",
            json={"revision": original["revision"], "edited": None},
        )
        assert result.status_code == 200
        return extract(data, provider)

    monkeypatch.setattr(ingest, "extract_invoice", concurrent_review)
    response = client.post("/api/audit/sample/" + name + "?force=true")
    assert response.status_code == 409
    assert client.get("/api/ledger").json()[0]["state"] == "REJECTED"


def test_blank_vision_responses_do_not_replace_audit(client, monkeypatch):
    from unittest.mock import patch

    from src.extractor import offline

    monkeypatch.setenv("OPENAI_API_KEY", "mock")
    monkeypatch.setenv("OPENAI_BASE_URL", "https://openrouter.ai/api/v1")
    monkeypatch.setenv("OPENAI_MODEL", "primary")
    files = {"file": ("receipt.pdf", receipt_pdf(1))}
    path = "/api/audit/upload?provider=OpenAI"
    with patch("openai.OpenAI") as sdk:
        call = sdk.return_value.__enter__.return_value.chat.completions.create
        message = call.return_value.choices[0].message
        message.content = json.dumps(TRUTH["01-USD-valid.pdf"]["invoice"])
        original = client.post(path, files=files).json()
        assert original["state"] == "APPROVED"
        message.content = offline("").model_dump_json()
        failed = client.post(path + "&force=true", files=files)
        assert failed.status_code == 502
        assert "empty or invalid" in failed.json()["detail"]
        assert call.call_count == 4
        cached = client.post(path, files=files).json()
        assert cached == {**original, "duplicate": True}


def test_router_errors_reach_scanner(client, monkeypatch):
    from unittest.mock import patch

    import httpx
    from openai import APIStatusError
    from PIL import Image

    monkeypatch.setenv("OPENAI_API_KEY", "mock-key")
    monkeypatch.setenv("OPENAI_MODEL", "primary")
    monkeypatch.setenv("OPENAI_BASE_URL", "https://openrouter.ai")
    image = io.BytesIO()
    Image.new("RGB", (100, 100)).save(image, "JPEG")
    with patch("openai.OpenAI") as sdk:
        call = sdk.return_value.__enter__.return_value.chat.completions.create
        call.side_effect = [
            APIStatusError(
                "SDK wrapper",
                response=httpx.Response(
                    code, request=httpx.Request("POST", "https://example.org")
                ),
                body={"error": {"message": message}},
            )
            for code, message in [
                (401, "Invalid mock-key"),
                (429, "Rate limited"),
                (404, "No endpoints found"),
            ]
        ]
        response = client.post(
            "/api/audit/upload?provider=OpenAI",
            files={"file": ("receipt.jpeg", image.getvalue())},
        )
    assert sdk.call_args.kwargs["base_url"] == "https://openrouter.ai/api/v1"
    assert response.status_code == 401
    detail = response.json()["detail"]
    assert "OpenRouter API Error: 401 Invalid [redacted]" in detail
    assert (
        "google/gemma-3-27b-it:free: OpenRouter API Error: 429 Rate limited" in detail
    )
    assert (
        "mistralai/mistral-small-3.1-24b-instruct:free: OpenRouter API Error: 404 No endpoints found"
        in detail
    )


def test_gemini_failure_reaches_scanner(client, monkeypatch):
    from unittest.mock import patch

    from google.genai.errors import APIError
    from PIL import Image

    monkeypatch.setenv("GEMINI_API_KEY", "mock")
    image = io.BytesIO()
    Image.new("RGB", (100, 100)).save(image, "JPEG")
    with patch("google.genai.Client") as sdk:
        call = sdk.return_value.__enter__.return_value.models.generate_content
        call.side_effect = APIError(
            403, {"error": {"message": "Project permission missing"}}
        )
        response = client.post(
            "/api/audit/upload?provider=Gemini",
            files={"file": ("receipt.jpeg", image.getvalue())},
        )
    assert response.status_code == 403
    assert (
        "Gemini API Error: 403 Project permission missing" in response.json()["detail"]
    )
    assert client.get("/api/ledger").json() == []


def test_work_queue_uses_period_report(client):
    row = run(client, "07-USD-vat-error.pdf")
    period = row["period"]
    queue = client.get("/api/work-queue?period=" + period).json()
    report = client.get("/api/dashboard?period=" + period).json()
    assert queue.pop("schedule_count") == 0
    assert queue.pop("audit_count") == 0
    assert queue == {key: report[key] for key in queue}
    assert queue["counts"]["Needs review"] == 1
    assert queue["needs_review"]["USD"] == 15.55
    assert client.get("/api/work-queue?period=2026-01").json()["rate"] == 0.155
    assert client.get("/api/work-queue?period=2026-14").status_code == 422


def test_audit_log_is_read_only_and_scoped_to_workspace_and_receipt_period(client):
    row = run(client, "09-USD-missing-device.pdf")
    url = "/api/audit-log?period=" + row["period"]
    path = f"/api/exceptions/{row['id']}/resolve"
    review = {"edited_by": "Rudo", "reason": "Checked original", "revision": 0}
    original = row["extracted"]["supplier_name"]
    edited = dict(row["extracted"], supplier_name="Corrected name")
    assert client.post(path, json={**review, "edited": edited}).status_code == 200
    assert client.post(path, json={**review, "revision": 1, "edited": None}).is_success
    response = client.get(url)
    assert response.headers["cache-control"] == "no-store"
    queue = client.get("/api/work-queue?period=" + row["period"])
    assert queue.json()["audit_count"] == 2
    assert "Rudo" not in queue.text
    rejection, change = response.json()
    assert rejection["new_value"] == "REJECTED"
    assert change["invoice_id"] == row["id"]
    assert change["edited_by"] == "Rudo"
    assert change["reason"] == "Checked original"
    assert change["field_name"] == "supplier_name"
    assert (change["old_value"], change["new_value"]) == (original, "Corrected name")
    assert (
        client.get(url, headers={"X-Workspace": str(uuid.uuid4())}).status_code == 409
    )
    assert client.get("/api/audit-log?period=2022-01").json() == []
    assert client.post(url).status_code == 405


def test_heic_phone_upload(client):
    from unittest.mock import patch

    from PIL import Image
    from pillow_heif import from_pillow

    image = io.BytesIO()
    from_pillow(Image.new("RGB", (128, 128), "white")).save(image)
    files = {"file": ("phone.heic", image.getvalue(), "image/heic")}
    with patch("src.extractor._ocr", return_value=("", 0)):
        response = client.post("/api/audit/upload", files=files)
    assert response.status_code == 200
    assert response.json()["state"] == "FLAGGED"
