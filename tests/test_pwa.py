from pathlib import Path

import pytest
from PIL import Image

PUBLIC = Path(__file__).resolve().parents[1] / "frontend" / "public"


@pytest.mark.parametrize(
    ("filename", "size"),
    [("icon-192.png", 192), ("icon-512.png", 512), ("apple-touch-icon.png", 180)],
)
def test_install_icon(filename, size):
    with Image.open(PUBLIC / filename) as icon:
        assert icon.format == "PNG"
        assert icon.size == (size, size)
        if filename.startswith("icon-"):
            assert icon.mode == "RGBA"
        assert icon.convert("RGBA").getchannel("A").getextrema() == (255, 255)
        icon.load()
