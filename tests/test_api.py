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
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("FISCALGUARD_DB", str(tmp_path / "api.db"))
    with TestClient(app, headers={"X-Workspace": str(uuid.uuid4())}) as c:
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
    assert (
        client.post(path, json={"revision": 0, "edited": inv}).json()["state"]
        == "FLAGGED"
    )
    inv.update(
        vat_amount=11.55,
        total_amount=88.55,
        qr_payload_raw="fake",
        supplier_name="=SUM(A1)",
    )
    result = client.post(path, json={"revision": 1, "edited": inv}).json()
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


def test_offline_fallback_and_duplicate(client, monkeypatch):
    from unittest.mock import patch

    import httpx
    from openai import APIStatusError
    from PIL import Image

    monkeypatch.setenv("OPENAI_API_KEY", "mock")
    monkeypatch.setenv("OPENAI_MODEL", "primary")
    monkeypatch.delenv("OPENAI_BASE_URL", raising=False)
    image = io.BytesIO()
    Image.new("RGB", (100, 100)).save(image, "JPEG")
    path = "/api/audit/upload?provider=OpenAI"
    files = {"file": ("phone.jpg", image.getvalue())}
    response = httpx.Response(429, request=httpx.Request("POST", "https://example.org"))
    busy = APIStatusError("busy", response=response, body=None)
    with (
        patch("openai.OpenAI") as sdk,
        patch("pytesseract.image_to_string", return_value="Total: ZWG 11.50"),
    ):
        api = sdk.return_value.__enter__.return_value
        api.responses.parse.side_effect = api.chat.completions.create.side_effect = busy
        row = client.post(path, files=files).json()
        assert api.responses.parse.call_count == 1
        assert api.chat.completions.create.call_count == 2
        assert row["state"] == "FLAGGED"
        assert row["provider"] == "Offline"
        assert "Offline" in row["status_note"]
        assert row["audit_summary"]["recommended_action"]
        duplicate = client.post(path, files=files).json()
        assert (
            duplicate["duplicate"]
            and duplicate["audit_summary"] == row["audit_summary"]
        )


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
