#!/usr/bin/env python3
"""Rasterize a saved PDF and report mechanical layout risks; never self-approve it.

Text extraction cannot prove a missing symbol was intended, nor can this tool
judge difficulty, novelty, diagrams, or mathematical truth. Every page still
requires visual review against the authored content and the subject profile.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re

import pymupdf
from hosted_density import booklet_limits
from validate_math_context import source_note_samples, production_caption_samples


RAW_MATH = re.compile(r"[A-Za-z0-9)]\s*[\^_]\s*[A-Za-z0-9{(]|\[\[")
HARD_FAILURES = {"non-A4-or-rotated", "replacement-or-null-glyph", "text-outside-page",
                 "answer-rail-content-collision", "printed-math-source-note", "answer-rail-format",
                 "printed-math-production-caption", "narrow-wrap-column", "writing-font-role"}
# A wrapped line that leaves this share of the body width unused, with nothing
# printed to its right, was set in a column the page never asked for.
NARROW_WRAP_UNUSED_SHARE = 0.25
LIST_MARKER = re.compile(r"^(?:\([A-Ea-e1-9]\)|[A-Ea-e1-9][.、．)]|\d{1,2}[.．、(（]|[甲乙丙丁戊己庚辛壬癸][、.．]|[①②③④⑤⑥⑦⑧⑨⑩]|[（(][甲乙丙丁戊己庚辛壬癸一二三四五六七八九十0-9]+[）)]|[□■☐☑✓•‧・※◎○●▲△-]|[ivx]+[.)])")
LINE_END_PUNCTUATION = "。．！？：；，、」』）)】〕〉》…—.!?:;,"


KAI_FACE = re.compile(r"kai", re.I)
CJK_IDEOGRAPH = re.compile(r"[㐀-鿿]")
WRITING_PART = re.compile(r"^\s*[一二]、\s*$")
WRITING_LABEL = re.compile(r"^\s*[甲乙丙丁戊]\s*$")
WRITING_ASK = re.compile(r"^\s*請.{0,14}問題[：:]")
WRITING_QUESTION = re.compile(r"^\s*(?:問題)?[（(][一二三四][）)]")  # 問題（一） and its label print in 明體
# The 第二大題 task paragraph (「請以『…』為題，…（占25分）」) is 明體 too; without this every
# correctly set task line after 「二、」 read as a 標楷體 line in the wrong face.
# Narrative prose can itself discuss a work's title (「以故鄉為題」)
# or mention 文章篇幅. Switch only on an instruction, not those nouns.
WRITING_TASK = re.compile(r"^\s*請(?:以|就|依|根據|結合|參考|從|寫|閱讀)|請以.{1,48}為題|[（(]占\s*\d|文長\s*(?:限|不得|不超過|\d)")


def writing_font_role_samples(doc, body_box=None) -> list[dict]:
    """國寫 question-booklet lines printed in the wrong face, read from the final PDF.

    ROC 111–115 set the 說明 box and every reading material in 標楷體 and the part
    labels, ask lines and 問題 in 明體. A hosted paper once passed page review
    with its materials in the serif body face because a passage block ignored the
    kai face; the embedded font names, not the page image, decide this check.
    Body-size (≥ 11.5 pt) ideographs only: text drawn inside a figure is exempt.
    """
    samples, role = [], None
    for number, page in enumerate(doc, 1):
        if number == 1:
            continue  # the fixed cover
        body = pymupdf.Rect(body_box or [64, 87, page.rect.width - 64, 775])
        # Only the running header and footer are excluded, by height. Requiring each line to
        # sit wholly inside a fixed 64 pt box dropped the 說明 line (its box runs to 536.8 pt)
        # and 「一、」 (63.9 pt): the role they set was never read, so every correct 標楷體
        # line under them was reported as wrong in every hosted 國寫 paper.
        lines = [line for block in page.get_text("dict")["blocks"] for line in block.get("lines", [])
                 if line["bbox"][1] >= body.y0 - 8 and line["bbox"][3] <= body.y1 + 8]
        # The bordered 說明 box, found by its drawn frame rather than by its first words, so a
        # box whose text does not open with 「說明：」 is still read as 標楷體.
        frames = []
        drawings = page.get_drawings() if hasattr(page, "get_drawings") else []
        for d in drawings:
            rect = pymupdf.Rect(d["rect"])
            if rect.width > 0.6 * body.width and 12 < rect.height < 220 and d.get("color") is not None:
                frames.append(rect)  # a stroked rectangle
        # The renderer draws the box as separate thin filled rules: pair the full-width ones.
        rules = sorted({round(pymupdf.Rect(d["rect"]).y0, 1): pymupdf.Rect(d["rect"]) for d in drawings
                        if pymupdf.Rect(d["rect"]).width > 0.6 * body.width and pymupdf.Rect(d["rect"]).height < 1.6
                        and d.get("fill") not in (None, (1, 1, 1), (1.0, 1.0, 1.0))}.values(), key=lambda r: r.y0)
        frames += [pymupdf.Rect(top.x0, top.y0, bottom.x1, bottom.y1)
                   for top, bottom in zip(rules[0::2], rules[1::2]) if 12 < bottom.y0 - top.y0 < 220]
        for line in sorted(lines, key=lambda l: (round(l["bbox"][1]), l["bbox"][0])):
            # Letter-spaced headings extract with spaces (「一 、」); compare compacted text.
            text = "".join("".join(s["text"] for s in line["spans"]).split())
            if not text or WRITING_LABEL.match(text):
                continue
            centre = pymupdf.Rect(line["bbox"])
            in_frame = any(frame.contains(pymupdf.Point((centre.x0 + centre.x1) / 2, (centre.y0 + centre.y1) / 2))
                           for frame in frames)
            if text.startswith(("說明", "説明")) or in_frame:  # a kai subset may map 說 to its 説 variant
                role = "kai"
            elif WRITING_PART.match(text):
                role = "kai"
                continue
            elif (text.startswith("非選擇題") or WRITING_ASK.match(text) or WRITING_QUESTION.match(text)
                  or WRITING_TASK.search(text)):
                role = "ming"
            if role is None:
                continue
            wrong = [s["font"] for s in line["spans"] if s["size"] >= 11.5 and CJK_IDEOGRAPH.search(s["text"])
                     and bool(KAI_FACE.search(s["font"])) != (role == "kai")]
            if wrong:
                samples.append({"page": number, "expected": "標楷體" if role == "kai" else "明體",
                                "fonts": sorted(set(wrong)), "text": text[:24]})
    return samples


def narrow_wrap_samples(page, body):
    """Lines that wrap far short of the body's right edge with nothing beside them.

    A hosted 國綜 booklet printed every option in a column as wide as its stem
    (options wrapping at 40% of the page); reviewers saw it only after delivery.
    Two-abreast options, tables, figures beside text, poem lines and 甲乙丙丁 lists
    are excluded: they have a neighbour, a drawing, punctuation or a marker.
    """
    lines = []
    for block in page.get_text("dict")["blocks"]:
        for line in block.get("lines", []):
            text = "".join(span["text"] for span in line["spans"]).strip()
            if text:
                lines.append((pymupdf.Rect(line["bbox"]), text))
    lines.sort(key=lambda item: (round(item[0].y0), item[0].x0))
    obstacles = [pymupdf.Rect(info["bbox"]) for info in page.get_image_info()]
    # Fixed templates paint white page-size rectangles; only stroked or
    # non-white drawings inside the body (tables, rules, figures) count.
    obstacles += [d["rect"] for d in page.get_drawings()
                  if d["rect"].width < 0.9 * body.width and (d.get("color") is not None or d.get("fill") is not None)]
    samples = []
    for index, (rect, text) in enumerate(lines):
        if not body.contains(rect) or len(text) < 6 or text[-1] in LINE_END_PUNCTUATION:
            continue
        unused = body.x1 - rect.x1
        if unused < NARROW_WRAP_UNUSED_SHARE * body.width:
            continue
        continuation = next((other for other, later in lines[index + 1:index + 4]
                             if other.y0 > rect.y0 + 2 and other.y0 - rect.y0 < 1.4 * rect.height + 2
                             and abs(other.x0 - rect.x0) < 1.5 and not LIST_MARKER.match(later)), None)
        if continuation is None:
            continue
        # Anything else on the same row (a second column, a separately drawn
        # label, a figure or table) means the line was never meant to be full width.
        row = pymupdf.Rect(body.x0, rect.y0 + 1, body.x1, rect.y1 - 1)
        if any(other is not rect and other.intersects(row) for other, _ in lines) or any(o.intersects(row) for o in obstacles):
            continue
        # A wrapped line's continuation stays inside the same narrow column; a
        # heading followed by a longer description does not.
        if continuation.x1 > rect.x1 + 6:
            continue
        samples.append(text[:40])
    return samples


def rail_format_samples(page):
    """Catch native numbered circle IDs printed outside circles or without rules.

    Only check recognizable circles near plain or parenthesized position labels. Unknown
    outlines/special response formats still need actual item visual review.
    """
    labels = [w for w in page.get_text('words') if re.fullmatch(r'(?:\(\d{1,2}[-–]\d{1,2}\)|\d{1,2}[-–]\d{1,2})', w[4])]
    drawings = page.get_drawings()
    circles = [d['rect'] for d in drawings if 12 <= d['rect'].width <= 35
               and abs(d['rect'].width - d['rect'].height) < 1
               and sum(item[0] == 'c' for item in d['items']) >= 4]
    lines = [(min(a.x,b.x), max(a.x,b.x), a.y) for d in drawings for item in d['items']
             if item[0] == 'l' for a,b in [item[1:3]] if abs(a.y-b.y)<.2 and abs(a.x-b.x)>12]
    findings = []
    for word in labels:
        label = pymupdf.Rect(word[:4])
        near = [r for r in circles if abs((r.y0+r.y1-label.y0-label.y1)/2)<35
                and abs((r.x0+r.x1-label.x0-label.x1)/2)<80]
        if not near:
            continue
        inside = [r for r in near if (r + (-1,-1,1,1)).contains(label)]
        if not inside:
            findings.append({'label':word[4], 'issue':'position-id-outside-circle'})
            continue
        circle = min(inside, key=lambda r:r.width)
        if not any(left<=circle.x0+1 and right>=circle.x1-1 and 0<=y-circle.y1<=8 for left,right,y in lines):
            findings.append({'label':word[4], 'issue':'position-row-missing-answer-rule'})
    return findings


def rail_collision_samples(page) -> list[dict]:
    """Detect answer-position labels crossing native text or outlined math.

    Deliberately local to numbered rails: global glyph intersection would flag
    legitimate kerning, radicals and fractions. This is not a general proof of
    collision-free layout. Outline-only labels still require component review.
    """
    labels = [w for w in page.get_text('words')
              if re.fullmatch(r'(?:\(\d{1,2}[-–]\d{1,2}\)|\d{1,2}[-–]\d{1,2})', w[4])]
    chars = [c for b in page.get_text('rawdict')['blocks'] for l in b.get('lines', [])
             for s in l['spans'] for c in s['chars'] if not c['c'].isspace()]
    outlines = [d for d in page.get_drawings()
                if d.get('fill') is not None and min(d['fill']) < .5
                and 0 < d['rect'].width < 35 and 0 < d['rect'].height < 35]
    findings = []
    for word in labels:
        label = pymupdf.Rect(word[:4])
        candidates = []
        for c in chars:
            r = pymupdf.Rect(c['bbox'])
            # Label characters and the rail's circle are expected components.
            if label.contains(r) or c['c'] in {'○', '◯'}:
                continue
            candidates.append((r, 'text', c['c']))
        candidates.extend((d['rect'], 'outlined-math', '') for d in outlines)
        for rect, kind, text in candidates:
            overlap = rect & label
            if overlap.width > .7 and overlap.height > .7:
                findings.append({'label': word[4], 'label_bbox': list(label),
                                 'kind': kind, 'text': text, 'content_bbox': list(rect),
                                 'intersection': list(overlap)})
    return findings


def bottom_void(page, body_box=None):
    body = pymupdf.Rect(body_box or [64, 87, page.rect.width - 64, 775])
    pix = page.get_pixmap(clip=body, colorspace=pymupdf.csGRAY, alpha=False)
    samples = pix.samples
    last = next((r for r in range(pix.height - 1, -1, -1)
                 if min(samples[r * pix.stride:r * pix.stride + pix.width]) < 240), -1)
    return round((pix.height - last - 1) / pix.height, 3)


def table_collision_samples(page) -> list[dict]:
    """Find glyphs crossing vertical rules in multi-row grids, not just page edges.

    A review heuristic, not proof that all tables fit: borderless tables and
    overflow beyond a short rule still need source/visual containment checks.
    """
    lines = []
    for drawing in page.get_drawings():
        if drawing.get("color") is None or min(drawing["color"]) > .9:
            continue
        for item in drawing["items"]:
            if item[0] == "l":
                lines.append((item[1], item[2]))
            elif item[0] == "re":
                r = item[1]
                lines.extend([(r.tl, r.tr), (r.tr, r.br), (r.br, r.bl), (r.bl, r.tl)])
    horizontal = [(min(a.x, b.x), max(a.x, b.x), a.y) for a, b in lines
                  if abs(a.y - b.y) < .05 and abs(a.x - b.x) > 80]
    vertical = [(a.x, min(a.y, b.y), max(a.y, b.y)) for a, b in lines
                if abs(a.x - b.x) < .05 and abs(a.y - b.y) > 25]
    grids = [(x, top, bottom) for x, top, bottom in vertical
             if len({round(y, 1) for left, right, y in horizontal
                     if left - .1 <= x <= right + .1 and top - .1 <= y <= bottom + .1}) >= 3]
    chars = [c for b in page.get_text("rawdict")["blocks"] for l in b.get("lines", [])
             for s in l["spans"] for c in s["chars"] if not c["c"].isspace()]
    findings = []
    for x, top, bottom in grids:
        for char in chars:
            left, y0, right, y1 = char["bbox"]
            if left + .3 < x < right - .3 and top < y0 and y1 < bottom:
                findings.append({"character": char["c"], "bbox": list(char["bbox"]), "rule_x": x})
    return findings[:20]


def audit(pdf: Path, raster_dir: Path, *, body_box=None, math: bool = False, subject=None,
          solutions: bool = False) -> dict:
    data = pdf.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    target = raster_dir / digest[:16]
    target.mkdir(parents=True, exist_ok=True)
    pages = []
    with pymupdf.open(stream=data, filetype="pdf") as doc:
        font_roles = writing_font_role_samples(doc, body_box) if subject == "國寫" and not solutions else []
        limits = booklet_limits([(n, p.get_text()) for n, p in enumerate(doc, 1)],
                                subject or ('數學A' if math else None), solutions=solutions)
        for number, page in enumerate(doc, 1):
            issues = []
            rect = page.rect
            if page.rotation or abs(rect.width - 595.28) > 1 or abs(rect.height - 841.89) > 1:
                issues.append("non-A4-or-rotated")
            body = pymupdf.Rect(body_box or [64, 87, rect.width - 64, 775])
            spans = [s for b in page.get_text("dict")["blocks"] for l in b.get("lines", []) for s in l["spans"]]
            all_text = page.get_text()
            if "\ufffd" in all_text or "\x00" in all_text:
                issues.append("replacement-or-null-glyph")
            leaked = sorted(set(RAW_MATH.findall(all_text))) if math else []
            if math and source_note_samples(all_text):
                issues.append('printed-math-source-note')
            if math and production_caption_samples(all_text):
                issues.append('printed-math-production-caption')
            if leaked:
                issues.append("raw-math-markup-review")
            table_collisions = table_collision_samples(page)
            rail_collisions = rail_collision_samples(page)
            if rail_collisions:
                issues.append('answer-rail-content-collision')
            rail_formats = rail_format_samples(page) if math else []
            if rail_formats:
                issues.append('answer-rail-format')
            if table_collisions:
                issues.append("table-grid-text-collision-review")
            role_faces = [r for r in font_roles if r["page"] == number]
            if role_faces:
                issues.append("writing-font-role")
            narrow_wraps = narrow_wrap_samples(page, body)
            if len(narrow_wraps) >= 2:
                issues.append("narrow-wrap-column")
            for span in spans:
                if not rect.contains(pymupdf.Rect(span["bbox"])):
                    issues.append("text-outside-page")
                    break
            # Measure visible pixels, not PDF object bounds: fixed templates
            # include white page-size rectangles that are NOT printed content.
            # The same applies to white image margins and clipped Form XObjects.
            void = bottom_void(page, body)
            role_name, void_limit = limits[number]
            if void_limit is not None and void > void_limit:
                issues.append("large-bottom-void-review")
            risk_reasons=list(issues)
            if page.get_image_info():risk_reasons.append('embedded-image-or-answer-rail')
            if any(body.contains(d['rect']) and d['rect'].width>5 and d['rect'].height>5
                   and (d.get('color') is not None or d.get('fill') not in (None,(1,1,1)))
                   for d in page.get_drawings()):
                risk_reasons.append('body-vector-artwork-or-table')
            if any(s['size']<9 and body.intersects(pymupdf.Rect(s['bbox'])) for s in spans):
                risk_reasons.append('small-body-type-or-script')
            if math and re.search(r'[∑∫√⁰¹²³⁴⁵⁶⁷⁸⁹₀₁₂₃₄₅₆₇₈₉]',all_text):
                risk_reasons.append('math-script-or-complex-symbol')
            needs_full_resolution=bool(risk_reasons)
            raster_scale=2.5 if needs_full_resolution else 1.5
            raster = target / f"page-{number:03}.png"
            page.get_pixmap(matrix=pymupdf.Matrix(raster_scale, raster_scale), alpha=False).save(raster)
            # The body-only raster ignores the running header/footer, so a page-count
            # change (共 22 頁 → 共 21 頁) does not invalidate every page review.
            body_pixels = page.get_pixmap(matrix=pymupdf.Matrix(2, 2), clip=body, alpha=False)
            pages.append({"page": number, "raster_path": str(raster),
                          "raster_sha256": hashlib.sha256(raster.read_bytes()).hexdigest(),
                          "body_raster_sha256": hashlib.sha256(body_pixels.samples).hexdigest(),
                          "issues": sorted(set(issues)), "raw_math_samples": leaked,
                          "table_collision_samples": table_collisions,
                          "narrow_wrap_samples": narrow_wraps,
                          "writing_font_role_samples": role_faces,
                          "rail_collision_samples": rail_collisions,
                          "rail_format_samples": rail_formats,
                          "bottom_void_ratio": void, "bottom_void_limit": void_limit, "page_role": role_name,
                          "needs_full_resolution_review":needs_full_resolution,
                          "full_resolution_reasons":sorted(set(risk_reasons)),
                          "raster_scale":raster_scale,
                          "fonts": sorted({s["font"] for s in spans}),
                          "sizes_pt": sorted({round(s["size"], 2) for s in spans}),
                          "visual_review": "not-performed-by-this-tool"})
    return {"inspector_version": 3, "status": "mechanical-review-only", "pdf_sha256": digest, "pdf_path": str(pdf),
            "page_count": len(pages), "pages": pages,
            "blocking_pages": [p["page"] for p in pages if HARD_FAILURES.intersection(p["issues"])],
            "review_flag_pages": [p["page"] for p in pages if p["issues"]],
            "full_resolution_review_pages":[p['page'] for p in pages if p['needs_full_resolution_review']],
            "review_policy":"Inspect every final page and required item crop. Risk flags prioritize magnification; false never means reviewed or safe.",
            "cannot_certify": ["missing intended math symbols", "complete table cell containment",
                               "formula and diagram semantics", "template provenance",
                               "editorial difficulty and originality", "formal acceptance"]}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pdf", type=Path)
    parser.add_argument("--rasters", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--math", action="store_true")
    parser.add_argument("--body-box", type=float, nargs=4)
    args = parser.parse_args()
    report = audit(args.pdf, args.rasters, body_box=args.body_box, math=args.math)
    args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=True, indent=2))
    raise SystemExit(2 if report["blocking_pages"] else 0)
