"""Only synthetic prompts and in-memory graphics. No source books required."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import sys

import pymupdf
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import build_mock_layout_profile as builder
import gsat_page_load as load
import gsat_review as review


def _exam():
    return {"metadata": {"subject": "社會", "paper_id": "T1", "duration_minutes": 30,
                         "paper_difficulty_plan": {"shared_reading_minutes": 4}},
            "questions": [{"id": f"t{n}", "section_id": "part", "expected_minutes": 8,
                           "group_id": "g", "group_stimulus": "PRIVATE_MATERIAL",
                           "prompt": f"read this {n}"} for n in range(3)],
            "answers": []}


def test_time_counts_shared_reading_once_and_is_private():
    exam = _exam()
    before = json.dumps(exam)
    data = review.review(exam)
    assert data["status"] == "advisory"
    assert data["timing"]["total_minutes"] == 28
    assert data["timing"]["reserve_minutes"] == 2
    assert data["timing"]["sections"] == [{"id": "part", "minutes": 24, "items": 3}]
    assert "little_reserve" not in str(data)
    assert "PRIVATE_MATERIAL" not in str(data) and "read this" not in str(data)
    assert json.dumps(exam) == before
    exam["metadata"]["duration_minutes"] = 27
    assert "over_budget" in str(review.review(exam))
    exam["metadata"]["duration_minutes"] = 28
    assert "little_reserve" in str(review.review(exam))


@pytest.mark.parametrize("bad", [None, -2, False, True, 0, "many", float("nan"), float("inf")])
def test_missing_estimates_are_not_zero(bad):
    exam = _exam()
    exam["questions"][0]["expected_minutes"] = bad
    info = review.review(exam)
    assert info["timing"]["total_minutes"] is None and info["timing"]["reserve_minutes"] is None
    assert "time_incomplete" in str(info)


def test_group_drift_is_evidence_not_whitespace():
    exam = _exam()
    exam["questions"][0]["group_stimulus"] += " \n"
    assert not review._groups(exam["questions"])
    exam["questions"][1].pop("group_id")
    exam["questions"][2]["group_stimulus"] = "OTHER"
    findings = review._groups(exam["questions"])
    assert {x["code"] for x in findings} == {"different_stimuli", "split_group"}
    assert all(x["question_ids"] == ["t0", "t2"] for x in findings)
    assert "OTHER" not in str(findings)


def test_reference_profile_has_only_aggregate_evidence():
    reference = review._profile()
    assert set(reference) == set(review.GUIDANCE) == set(builder.SUBJECTS)
    assert review.design_brief("數學（共同範圍模考）") is None
    for s, r in reference.items():
        assert r["years"] == [112, 113, 114, 115] and r["papers"] == 4
        assert set(r) == {"years", "papers", "pages", "body_pages_range", "annual_median_range_pct", "typical_pct"}
        assert r["annual_median_range_pct"][0] <= r["typical_pct"] <= r["annual_median_range_pct"][1]
        assert review.design_brief(s)["focus"]
    assert sum(r["pages"] for r in reference.values()) == 326


def test_same_year_many_files_cannot_dominate_reference():
    rows = [(s, y, {"median_pct": value, "pages": list(range(1, n+1))})
            for s in builder.SUBJECTS for y, value, n in
            [(111, 60, 2), (112, 70, 3), (113, 90, 10), (113, 90, 10), (113, 90, 10)]]
    assert builder.summarize(rows)["subjects"]["社會"]["typical_pct"] == 70
    with pytest.raises(ValueError):
        builder.summarize([r for r in rows if r[1] != 111])


def _document():
    doc = pymupdf.open()
    for density in (0, .25, .99, 0):
        page = doc.new_page()
        if density:
            page.draw_rect((0, 0, page.rect.width * density, page.rect.height), fill=(0, 0, 0))
    return doc


def test_samples_only_specified_pages_and_rejects_spreads():
    with _document() as doc:
        v = load.measure_booklet(doc, [2, 3])
        assert 18 < v["occupied_pct"][0] < 25
        assert v["occupied_pct"][1] == 100
        for invalid in ([], [0], [True], [1, 1], [3, 2], [5]):
            with pytest.raises(ValueError):
                load.measure_booklet(doc, invalid)
        doc.new_page(width=840, height=595)
        with pytest.raises(ValueError, match="portrait"):
            load.page_load(doc[-1])


def test_low_occupancy_is_not_a_bottom_gap(monkeypatch):
    monkeypatch.setattr(review, "measure_booklet", lambda *args: {"median_pct": 43, "occupied_pct": [26, 43, 48, 10]})
    plan = {"body_bbox": [0, 0, 90, 100], "pages": [
        {"page": i, "bottom_safety_pt": v, "question_ids": [str(i)]}
        for i, v in enumerate([2, 18, 0, 70], 1)]}
    assert review.page_review("社會", range(4), plan)["findings"][0]["question_ids"] == ["2"]
    plan["pages"][1]["bottom_safety_pt"] = 0
    assert not review.page_review("社會", range(4), plan)["findings"]


def test_private_manifest_fails_closed(tmp_path):
    path = tmp_path / "private.pdf"
    with _document() as doc:
        doc.save(path)
    record = {"path": str(path), "sha256": hashlib.sha256(path.read_bytes()).hexdigest(), "subject": "國綜",
              "round": 4, "year": 115, "role": "question_and_solution", "body_pages": [2, 3],
              "solution_start": 4, "reviewed": True}
    for overrides in ({"year": 110}, {"subject": "數學"}, {"round": 2}, {"role": "solution"},
                      {"body_pages": [1, 2]}, {"body_pages": [2, 4]}, {"solution_start": None}, {"reviewed": False},
                      {"sha256": "0"*64}, {"role": "question", "body_pages": [4]}):
        with pytest.raises(ValueError, match="record 1"):
            builder.measure([dict(record, **overrides)])
    with pytest.raises(ValueError, match="duplicate"):
        builder.measure([record, record])


def test_layout_must_match_body_and_run(tmp_path):
    exam = _exam()
    path = tmp_path / "plan" / "question-body.pdf"
    path.parent.mkdir()
    path.write_bytes(b"v1")
    plan = {"pages": [{"page": 1, "question_ids": ["t0"]}]}
    sidecar = path.with_name("question-layout.json")
    exam_path = tmp_path / "exam.json"
    exam_path.write_bytes(b"initial")
    path.with_name("page-plan.json").write_text(json.dumps({"exam": {"sha256": hashlib.sha256(b"initial").hexdigest()}}))
    sidecar.write_text(json.dumps({"pdf_sha256": hashlib.sha256(b"v1").hexdigest(), "page_plan": plan}))
    assert review.checked_plan(path, tmp_path / "exam.json", exam, 1) == plan
    with pytest.raises(ValueError, match="same run"):
        review.checked_plan(path, tmp_path / "other" / "exam.json", exam, 1)
    with pytest.raises(ValueError, match="question IDs"):
        review.checked_plan(path, tmp_path / "exam.json", exam, 2)
    path.write_bytes(b"v2")
    with pytest.raises(ValueError, match="Body changed"):
        review.checked_plan(path, tmp_path / "exam.json", exam, 1)

    path.write_bytes(b"v1")
    exam_path.write_bytes(b"edited")
    with pytest.raises(ValueError, match="Exam changed"):
        review.checked_plan(path, exam_path, exam, 1)


def test_group_map_follows_preprinted_ids_without_disclosing_passages():
    exam = _exam()
    qs = exam["questions"]
    qs[0]["type"] = "single_choice"
    qs[2]["type"] = "constructed_response"
    plan = {"pages": [{"page": 2, "question_ids": ["t0"]}, {"page": 3, "question_ids": ["t2"]}]}
    data = review.group_map(qs, plan)
    assert data["mixed"] == data["count"] == 1
    assert data["longest"]["minutes"] == 24
    assert data["cross_page"][0]["pages"] == [2, 3]
    assert "PRIVATE" not in str(data)
    for q in qs:
        q.pop("group_id")
        q["group_stimulus"] = "shared evidence for a timed group"
    assert review.group_map(qs, plan)["count"] == 1
    qs[1].pop("group_stimulus")
    assert not review.group_map(qs, plan)["count"]
