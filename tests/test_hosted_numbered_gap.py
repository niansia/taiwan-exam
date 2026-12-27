import sys
from pathlib import Path

import pytest

pymupdf = pytest.importorskip("pymupdf")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from hosted_body_templates import gap_markup


@pytest.mark.parametrize("number", [7, 19, 31, 48])
def test_numbered_gap_survives_line_wrap(number):
    """An English gap must keep both underlined spaces on the number's line."""
    fragment = gap_markup("{{gap:" + str(number) + "}}")
    for width in (130, 140, 145, 150, 170):
        with pymupdf.open() as doc:
            page = doc.new_page()
            room, scale = page.insert_htmlbox(
                pymupdf.Rect(30, 30, 30 + width, 145),
                "The long trip ends here. " + fragment + " In addition.",
                css="*{font-family:Times;font-size:11pt} u{text-decoration:underline}",
            )
            assert room >= 0 and scale == 1
            assert "\u3000" + str(number) + "\u3000" in page.get_text()
            lines = [r["rect"] for r in page.get_drawings()]
            assert lines and max(r.y1 for r in lines) - min(r.y0 for r in lines) < 0.2
            span = max(r.x1 for r in lines) - min(r.x0 for r in lines)
            assert span == pytest.approx(22 + 5.5 * len(str(number)), abs=0.3)


def test_invalid_passage_gap_still_rejected():
    with pytest.raises(ValueError, match="gap number"):
        gap_markup("{{gap:123}}")
