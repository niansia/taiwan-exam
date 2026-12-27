"""Synthetic physical pages only. No reference exams are required."""
import json

import pymupdf
import pytest

from scripts.analyze_mock_bundle import build, text_form_metrics
from scripts.mock_pages import detect_mock_pages


COVER = "作答注意事項\n考試時間：九十分鐘\n1999"
FIRST = "第 １ 頁 共 ３ 頁 數學Ａ考科\n第壹部分、選擇題\n1. 選擇適合的數值，作答後請確認答案。"
LAST = "第２頁 共３頁 數學Ａ考科\n2. 比較兩組不同解析度的影像，選出正確敘述。"
FORMULA = "第3頁 共3頁 數學A考科\n參考公式及可能用到的數值\n3. 非題本 2019"
KEY = "第1頁 共2頁 數學A考科解析\n1. 詳解中的年份 2017 不能計入題本"


def synthetic(*pages):
    doc = pymupdf.open()
    for content in pages:
        page = doc.new_page()
        if content is None:
            page.draw_rect((10, 10, 300, 300), fill=(0, 0, 0))
        elif content:
            page.insert_text((20, 30), content, fontname="china-t", fontsize=10)
    return doc


def test_combined_booklet_physical_pages_without_solution_or_appendix(tmp_path):
    path = tmp_path / "combined.pdf"
    with synthetic(COVER, FIRST, LAST, FORMULA, "", KEY) as doc:
        doc.save(path)
    report = text_form_metrics(path, 20, combined=True)
    assert report["analysis_status"] == "ok"
    assert report["page_count"] == 6
    assert report["page_selection"]["body_pages"] == [2, 3]
    assert report["page_selection"]["appendix_pages"] == [4]
    assert report["page_selection"]["solution_start"] == 6
    assert report["mentioned_calendar_years"] == {}
    assert report["extracted_numbered_block_count"] == 2
    assert "影像" not in json.dumps(report, ensure_ascii=False)


def test_coverless_booklet_preserves_first_item_and_detects_undeclared_key():
    with synthetic(FIRST, LAST, FORMULA, KEY) as doc:
        result = detect_mock_pages(doc, combined=False)
    assert result["body_pages"] == [1, 2]
    assert result["solution_start"] == 4


def test_short_solution_heading_still_delimits_combined_volume():
    with synthetic(COVER, FIRST, LAST, FORMULA, "詳解", KEY) as doc:
        report = detect_mock_pages(doc, combined=True)
    assert report["solution_start"] == 5
    assert report["body_pages"] == [2, 3]


def test_question_mentioning_appendix_with_watermark_is_still_a_question_page():
    page = "第3頁共3頁自然考科\n60. 請依附錄中的元素週期表，寫出推理過程。\n版權所有 翻印必究"
    with synthetic(COVER, FIRST.replace("數學Ａ", "自然"), LAST.replace("數學Ａ", "自然"), page) as doc:
        report = detect_mock_pages(doc, combined=False)
    assert report["body_pages"] == [2, 3, 4]
    assert not report["appendix_pages"]


@pytest.mark.parametrize("pages,combined", [
    ([None, None, None], True),
    ([COVER, FIRST, None, FORMULA], False),
    ([COVER, FIRST, "", FORMULA], False),
    ([COVER, FIRST, FORMULA], False),
    ([FIRST, LAST, FORMULA], True),
    ([FIRST, FIRST, FORMULA], False),
    ([FIRST, LAST.replace("３", "４"), FORMULA], False),
    ([FIRST, LAST.replace("2.", "試題詳解"), FORMULA], False),
    ([FIRST, LAST, "第3頁共3頁 數學A考科"], False),
    ([FIRST, LAST, "第3頁共3頁 數學A考科版權所有翻印必究版權所有翻印必究"], False),
    ([FIRST, LAST, FORMULA, "額外的內頁，無法確認是不是必讀試題。"], False),
    ([KEY, LAST, FORMULA], False),
    ([None, FIRST, LAST, FORMULA, KEY], True),
    ([], False),
])
def test_abstain_on_unconfirmed_boundaries(pages, combined):
    with synthetic(*pages) as doc:
        report = detect_mock_pages(doc, combined=combined)
    assert report["status"] == "needs_review"
    assert report["body_pages"] == []
    assert report["reason"]


def test_bundle_includes_combined_files_but_never_counts_a_scan_as_zero(tmp_path):
    metadata = tmp_path / "exam_packs" / "學測" / "metadata"
    metadata.mkdir(parents=True)
    records = []
    for idx, pages in enumerate(([FIRST, LAST, FORMULA, KEY], [None, None])):
        with synthetic(*pages) as doc:
            doc.save(tmp_path / f"{idx}.pdf")
        records.append(json.dumps({
            "destination_relative_path": f"{idx}.pdf", "sha256": str(idx) * 64,
            "role": "question_and_solution", "bundle": "mock", "extension": ".pdf", "subject": "數學A",
        }))
    (metadata / "source-registry.jsonl").write_text("\n".join(records), encoding="utf-8")
    output = build(tmp_path, "mock", tmp_path / "summary.json")
    metrics = json.loads(output.read_text(encoding="utf-8"))["subjects"]["數學A"]["question_text_form"]
    assert [item["analysis_status"] for item in metrics] == ["ok", "needs_review"]
    assert "body_nonwhitespace_chars" not in metrics[1]
