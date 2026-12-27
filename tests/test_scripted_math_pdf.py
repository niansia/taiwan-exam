"""Check visible math positions on a measured host PDF, including explicit tokens."""
import sys
from pathlib import Path

import pytest

pymupdf = pytest.importorskip("pymupdf")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from hosted_math_typeset import Typesetter, math_tokens


@pytest.mark.parametrize("fraction", ["n/3", "{{frac:n|3}}"])
def test_fraction_script_retains_baseline_and_scope(fraction):
    # Adjacent, identically sized placeholders can be deduplicated by MuPDF.
    with pymupdf.open() as doc:
        page = doc.new_page(width=320, height=85)
        typesetter = Typesetter(size=14)
        archive = pymupdf.Archive()
        source = (f'2<sup>{fraction}</sup> + 2<sub>{fraction}</sub> + '
                  f'{fraction} + 2<sup><span>{fraction}</span></sup>')
        markup = typesetter.tokens(math_tokens(source), archive)
        spare, _ = page.insert_htmlbox(
            page.rect, markup, css="body{font-size:14pt;line-height:3.2}",
            archive=archive, scale_low=1)
        assert spare >= 0
        page = typesetter.paint(page, markup)
        chars = [c for b in page.get_text("rawdict")["blocks"] for line in b.get("lines", [])
                 for s in line["spans"] for c in s["chars"]]
        def at(letter):
            return [y for x, y in sorted(c["origin"] for c in chars if c["c"] == letter)]
        baseline = at("2")[0]
        above, below, normal, nested = at("3")
        assert above == pytest.approx(nested, abs=.2)
        assert above < baseline - 3
        assert below > normal > baseline + 3
        assert at("n")[0] < at("n")[2] < at("n")[1]
        assert len(page.get_drawings()) == 4


def test_plain_denominator_power_stays_below_bar_and_grouped_power_stays_outside():
    with pymupdf.open() as doc:
        page = doc.new_page(width=300, height=96)
        typesetter = Typesetter(size=14)
        archive = pymupdf.Archive()
        source = '1/r<sup>6</sup> + (1/r)<sup>6</sup> + {{frac:1|r}}<sup>6</sup>'
        markup = typesetter.tokens(math_tokens(source), archive)
        page.insert_htmlbox(page.rect, markup, css="body{font-size:14pt;line-height:4}",
                            archive=archive, scale_low=1)
        page = typesetter.paint(page, markup)
        positions = sorted(c["origin"] for b in page.get_text("rawdict")["blocks"]
                           for line in b.get("lines", []) for s in line["spans"]
                           for c in s["chars"] if c["c"] == "6")
        bars = [d["rect"] for d in page.get_drawings()]
        bars.sort(key=lambda bar: bar.x0)
        assert len(positions) == len(bars) == 3
        (x, y), second, last = positions
        assert bars[0].x0 < x < bars[0].x1 and y > bars[0].y0
        assert second[0] > bars[1].x1 and second[1] < bars[1].y0
        assert last[0] > bars[2].x1 and last[1] < bars[2].y0
