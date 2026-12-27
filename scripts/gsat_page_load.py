"""Comparable, text-free page observations. No OCR, source text or images leave this module."""
from __future__ import annotations

from statistics import median

METRIC = "occupied-cells-18x25-v1"


def page_load(page):
    """Percent of occupied cells inside the central 84% x 84% of a portrait page.

    Warp only the sampling grid, never the PDF. A cell needs at least four
    dark pixels out of 400, so isolated scan noise rarely counts as content.
    """
    import pymupdf
    rect = page.rect
    if rect.width <= 0 or not 1.15 <= rect.height / rect.width <= 1.65:
        raise ValueError("Expected one portrait page, not a spread or a rotated scan")
    clip = pymupdf.Rect(rect.width * .08, rect.height * .08, rect.width * .92, rect.height * .92)
    matrix = pymupdf.Matrix(360 / clip.width, 500 / clip.height)
    pix = page.get_pixmap(matrix=matrix, clip=clip, colorspace=pymupdf.csGRAY, alpha=False, annots=False)
    if not (360 <= pix.width <= 362 and 500 <= pix.height <= 502):
        raise ValueError("Unexpected dimensions for the page sampling grid")
    pixels = pix.samples.translate(bytes(int(n < 175) for n in range(256)))
    hits = 0
    for top in range(0, 500, 20):
        for left in range(0, 360, 20):
            count = 0
            for i in range(top * pix.stride + left, (top + 20) * pix.stride + left, pix.stride):
                count += pixels.count(b"\x01", i, i + 20)
                if count >= 4:
                    hits += 1
                    break
    return round(100 * hits / 450, 1)


def measure_booklet(document, body_pages):
    """Use explicit 1-based body pages only. Never guess where solutions start."""
    numbers = list(body_pages)
    if not numbers or any(type(n) is not int or not 1 <= n <= len(document) for n in numbers):
        raise ValueError("Missing or invalid question page numbers")
    if numbers != sorted(set(numbers)):
        raise ValueError("Expected increasing, unique question page numbers")
    values = [page_load(document[n - 1]) for n in numbers]
    return {"metric": METRIC, "pages": numbers, "occupied_pct": values,
            "median_pct": round(median(values), 1)}
