from pathlib import Path

from streamlit.testing.v1 import AppTest


def test_clerk_workflow(tmp_path, monkeypatch):
    monkeypatch.setenv("FISCALGUARD_DB", str(tmp_path / "audit.db"))
    app = AppTest.from_file(
        str(Path(__file__).resolve().parents[1] / "src/app.py"), default_timeout=15
    ).run()
    assert not app.exception
    app.button[1].click().run()
    assert not app.exception and app.get("download_button") and app.get("plotly_chart")
    app.button[1].click().run()
    assert "Duplicate" in app.info[0].value
    app.button[3].click().run()
    assert app.warning and not app.exception
    next(x for x in app.text_input if x.label == "Device Id").set_value("12345")
    app.button[4].click().run()
    assert not app.exception and "MANUALLY APPROVED" in app.info[0].value
    app.button[2].click().run()
    app.button[5].click().run()
    assert not app.exception and "REJECTED" in app.info[0].value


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
    with patch("pytesseract.image_to_string", return_value=""):
        Ledger(path, "private").audit("blank.png", buf.getvalue())
    app = AppTest.from_file(
        str(Path(__file__).resolve().parents[1] / "src/app.py"), default_timeout=15
    ).run()
    assert not app.exception and app.warning
    app.button[1].click().run()
    assert not app.exception and app.get("plotly_chart")
    next(c for c in app.checkbox if c.label.startswith("Posting only")).check().run()
    assert not app.exception and not app.get("plotly_chart")
    assert app.dataframe[-1].value.empty
