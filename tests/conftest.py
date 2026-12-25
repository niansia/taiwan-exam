"""Keep ordinary preflight tests independent of machine fonts and external image hosts."""
import pytest


@pytest.fixture(autouse=True)
def _no_font_download(monkeypatch):
    monkeypatch.setenv("TAIWAN_EXAM_SKIP_IMAGE_PROBE", "1")
    monkeypatch.setenv("TAIWAN_EXAM_NO_FONT_DOWNLOAD", "1")
    # Tests never pick up the machine's installed 新細明體／標楷體 either.
    monkeypatch.setenv("TAIWAN_EXAM_NO_LOCAL_FONT", "1")
