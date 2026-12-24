from pathlib import Path

from streamlit.testing.v1 import AppTest


def test_clerk_workflow(tmp_path, monkeypatch):
    monkeypatch.setenv("FISCALGUARD_DB", str(tmp_path / "audit.db"))
    app = AppTest.from_file(
        str(Path(__file__).resolve().parents[1] / "src/app.py"), default_timeout=15
    ).run()
    assert not app.exception

    def press(label):
        next(btn for btn in app.button if btn.label == label).click().run()
        assert not app.exception

    def navigate(label):
        app.radio[0].set_value(label).run()
        assert not app.exception

    press("Valid USD")
    press("Valid USD")
    assert "Duplicate" in app.toast[0].value
    assert len(app.session_state["audit_times"]) == 1
    press("Un-fiscalised")
    navigate("Exception Triage")
    assert any("INVALID_FDMS_FIELD" in x.value for x in app.markdown)
    next(x for x in app.text_input if x.label == "Device Id").set_value("12345")
    press("Approve & Re-Validate")
    assert "MANUALLY APPROVED" in app.toast[0].value
    navigate("Audit Studio")
    press("VAT Discrepancy")
    navigate("Exception Triage")
    assert any("MATH_MISMATCH" in x.value for x in app.markdown)
    press("Reject Supplier Invoice")
    assert "REJECTED" in app.toast[0].value
    navigate("Treasury Ledger")
    assert app.get("download_button") and app.get("plotly_chart")
    app.radio[1].set_value("ZiG").run()
    assert not app.exception and not app.get("plotly_chart")


def test_posting_excludes_samples_and_handles_blank_receipt(tmp_path, monkeypatch):
    from io import BytesIO
    from unittest.mock import patch

    from PIL import Image

    from src.ingest import Ledger

    path = tmp_path / "private.db"
    monkeypatch.setenv("FISCALGUARD_DB", str(path))
    monkeypatch.setenv("FISCALGUARD_WORKSPACE", "private")
    buf = BytesIO()
    Image.new("RGB", (200, 200), "white").save(buf, "PNG")
    with patch("src.extractor._ocr", return_value=("", 0)):
        Ledger(path, "private").audit("blank.png", buf.getvalue())
    app = AppTest.from_file(
        str(Path(__file__).resolve().parents[1] / "src/app.py"), default_timeout=15
    ).run()
    assert not app.exception
    app.radio[0].set_value("Exception Triage").run()
    assert not app.exception and app.slider
    app.radio[0].set_value("Audit Studio").run()
    app.button[1].click().run()
    app.radio[0].set_value("Treasury Ledger").run()
    assert not app.exception and app.get("plotly_chart")
    next(c for c in app.checkbox if c.label.startswith("Posting only")).check().run()
    assert not app.exception and not app.get("plotly_chart")
    assert app.dataframe[-1].value.empty


def test_sample_picker(tmp_path, monkeypatch):
    monkeypatch.setenv("FISCALGUARD_DB", str(tmp_path / "audit.db"))
    app = AppTest.from_file(
        str(Path(__file__).resolve().parents[1] / "src/app.py"), default_timeout=15
    ).run()
    assert not app.exception

    assert len(app.button) == 4
    assert any(
        "SYSTEM READY · AWAITING FISCAL PAYLOAD" in m.value for m in app.markdown
    )
    picker = app.selectbox(key="sample_picker")
    assert len(picker.options) == 12
    picker.select("Pharmacy · ZiG").run()
    assert not app.exception and app.selectbox(key="sample_picker").value is None
    assert any("Bulawayo Pharmacy" in m.value for m in app.markdown)
    app.run()
    assert not app.exception
    assert len(app.session_state["audit_times"]) == 1
    assert not app.toast


def test_retry_failed_upload_offline(tmp_path, monkeypatch):
    from io import BytesIO
    from unittest.mock import patch

    from google.genai.errors import APIError
    from PIL import Image

    from src.ingest import Ledger

    path = tmp_path / "retry.db"
    monkeypatch.setenv("FISCALGUARD_DB", str(path))
    monkeypatch.setenv("FISCALGUARD_WORKSPACE", "retry")
    monkeypatch.setenv("GEMINI_API_KEY", "mock")
    buf = BytesIO()
    Image.new("RGB", (100, 100), "white").save(buf, "PNG")
    app = AppTest.from_file(
        str(Path(__file__).resolve().parents[1] / "src/app.py"), default_timeout=15
    ).run()
    app.file_uploader[0].upload("invoice.png", buf.getvalue(), "image/png").run()
    app.selectbox[0].select("Gemini").run()
    with patch("google.genai.Client") as client:
        generate = client.return_value.__enter__.return_value.models.generate_content
        generate.side_effect = APIError(503, {"error": {"message": "Unavailable"}})
        app.button[0].click().run()
        assert app.error[0].value == "Gemini API Error: Unavailable"
        with patch("src.extractor._ocr", return_value=("Vendor: Test", 0.8)):
            retry = next(
                b for b in app.button if b.label == "Retry Using Offline Fallback"
            )
            retry.click().run()
        assert generate.call_count == 1
    assert not app.exception and not app.error
    ledger = Ledger(path, "retry")
    (row,) = ledger.rows()
    assert row["provider"] == "Offline"
    assert ledger.source(row["id"]) == buf.getvalue()
