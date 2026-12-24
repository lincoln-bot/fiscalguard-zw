import base64
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from src.ui import views

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("asset", ["hero_bg.jpg", "hero_bg.png", None])
def test_theme_startup(tmp_path, monkeypatch, asset):
    """Exercise the actual entry point, including fallback and a warm rerun."""
    monkeypatch.setenv("FISCALGUARD_DB", str(tmp_path / "audit.db"))
    monkeypatch.chdir(tmp_path)

    # Simulate a worker retaining the former zero-argument views.theme.
    monkeypatch.setattr(views, "theme", lambda: None, raising=False)
    original_stat = Path.stat

    def asset_stat(path, **kwargs):
        if path.parent == ROOT / "assets" and path.name != asset:
            raise FileNotFoundError(path)
        return original_stat(path, **kwargs)

    monkeypatch.setattr(Path, "stat", asset_stat)
    app = AppTest.from_file(str(ROOT / "src/app.py"), default_timeout=15)
    for _ in range(2):
        app.run()
        assert not app.exception
        assert app.radio[0].value == "Audit Studio"
        css = next(m.value for m in app.markdown if "prefers-reduced-motion" in m.value)
        if asset is None:
            assert "data:image/" not in css
        else:
            mime = "jpeg" if asset.endswith(".jpg") else "png"
            encoded = css.split(f"data:image/{mime};base64,", 1)[1].split(")", 1)[0]
            assert (
                base64.b64decode(encoded, validate=True)
                == (ROOT / "assets" / asset).read_bytes()
            )
