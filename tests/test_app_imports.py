"""Exercise startup in fresh interpreters, isolated from pytest's module cache."""

import os
import subprocess
import sys
from pathlib import Path

import pytest


def check_startup(cached: bool) -> None:
    if cached:
        # Simulate a worker with no HEIC decoder and an older extractor that
        # predates InvalidDocument. Only the UI is being reloaded.
        sys.modules["pillow_heif"] = None
        import src.extractor

        del src.extractor.InvalidDocument

    import src.app
    from src import extractor, ingest
    from src.errors import InvalidDocument

    assert src.app.InvalidDocument is InvalidDocument
    assert src.app.render_document is extractor.render_document
    assert ingest.extract_invoice is extractor.extract_invoice
    assert ingest.is_sample is extractor.is_sample
    if not cached:
        assert extractor.InvalidDocument is InvalidDocument


@pytest.mark.parametrize("mode", ["clean", "cached"])
def test_app_imports(tmp_path, mode):
    root = Path(__file__).resolve().parents[1]
    result = subprocess.run(
        [sys.executable, str(Path(__file__).resolve()), mode],
        cwd=root,
        env={
            **os.environ,
            "PYTHONPATH": str(root),
            "FISCALGUARD_DB": str(tmp_path / "startup.db"),
        },
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr


if __name__ == "__main__":
    check_startup(cached=sys.argv[1] == "cached")
