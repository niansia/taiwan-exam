"""Regressions from composing a 56-number paper with separately scored subparts."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from run_hosted_workflow import read, save
from test_append_items import append, batch, run  # noqa: F401 (pytest fixture)
from test_natural_reasoning_and_blocks import _paper, _paper_innovation_review
from validate_chinese_natural_scope import natural_theme_progress, paper_innovation_errors, validate


def _subpart(name, domain="地球科學", codes=None):
    return {
        "id": f"q54-{name}", "number": 54, "subpart_id": name, "score": 1,
        "type": "constructed_response",
        "item_spec": {"domain": domain, "curriculum_codes": codes or ["pa-Ⅴc-2", "EAa-Vc-1", "EBb-Vc-2"]},
    }


def test_early_theme_attention_counts_subparts_once_and_skips_performance_codes():
    questions = [_subpart(i) for i in "abcd"]
    questions.extend([_subpart("e", "化學", ["CAa-Vc-1"]), _subpart("f", codes=["pa-Ⅴc-2"])])
    assert not natural_theme_progress(questions)
    questions.append(_subpart("g", "地科"))
    row, = natural_theme_progress(questions)
    assert row == {
        "domain": "地科", "theme": "A", "count": 5, "limit": 6, "remaining": 1,
        "item_ids": ["q54-a", "q54-b", "q54-c", "q54-d", "q54-g"],
    }
    questions.extend([_subpart("h"), _subpart("i")])
    partial = validate({"metadata": {"paper_subject": "自然"}, "questions": questions})
    assert partial["natural_theme_attention"] == natural_theme_progress(questions)
    assert partial["natural_theme_attention"][0]["remaining"] == 0
    assert any("地科 主題 A carries 7 items" in warning for warning in partial["warnings"])
    assert not any("地科 主題 A" in error for error in partial["errors"])


def test_append_reports_the_whole_draft_and_clears_attention_on_replacement(run):
    preflight = run / "preflight.json"
    save(preflight, {**read(preflight), "subject": "自然"})

    def add(numbers, code="CAa-Vc-1", replace=False):
        data = batch(numbers)
        for q in data["questions"]:
            q["item_spec"] = {"domain": "化學", "curriculum_codes": [code]}
        save(run / "batch.json", data)
        return append(run, replace=replace)

    assert not add([1, 2, 3])["natural_theme_attention"]
    report = add([4, 5])
    row, = report["natural_theme_attention"]
    assert row["item_ids"] == ["q1", "q2", "q3", "q4", "q5"]
    assert "first learning-content code" in report["natural_theme_note"]
    assert not any("主題 A" in e for errors in report.get("subject_gate_pending", {}).values() for e in errors)
    assert add([4, 5])["natural_theme_attention"] == [row]
    repaired = add([2], code="CBb-Vc-1", replace=True)
    assert not repaired["natural_theme_attention"]
    assert "natural_theme_note" not in repaired


def test_theme_cap_still_rejects_seventh_scored_item_and_identifies_both_sections():
    exam = _paper()
    physics = [q for q in exam["questions"] if q["item_spec"]["domain"] == "物理"]
    for index, q in enumerate(physics):
        theme = "A" if index < 6 else "BC"[index % 2]
        q["item_spec"]["curriculum_codes"] = [f"P{theme}a-Vc-1", "pa-Ⅴc-2"]
    report = validate(exam)
    assert report["status"] == "pass", report["errors"]
    assert any(r["domain"] == "物理" and r["count"] == 6 and r["remaining"] == 0
               for r in report["natural_theme_attention"])
    physics[-1]["item_spec"]["curriculum_codes"] = ["pa-Ⅴc-2", "PAa-Vc-1"]
    report = validate(exam)
    assert report["status"] == "fail"
    assert any("物理 主題 A carries 7 items" in e and "q1," in e and physics[-1]["id"] in e
               and "first learning-content code" in e for e in report["errors"])


@pytest.mark.parametrize("subject", ["國綜", "自然"])
def test_review_diagnostics_distinguish_three_evidence_strings_from_the_decision(subject):
    fields = ("mechanism_saturation_review", "representation_saturation_review", "section_or_domain_diversity_review")
    missing, = paper_innovation_errors({}, subject)
    assert all(field in missing for field in fields)
    assert "pass:" in missing and "8 characters" in missing and "pass-subject-novelty" in missing
    review = _paper_innovation_review(subject)
    metadata = {"subject_innovation_review": review}
    review.update(dict(zip(fields, ["pass-subject-novelty", "pass: 已覆核表格用法", {"status": "pass"}])))
    errors = paper_innovation_errors(metadata, subject)
    assert len(errors) == 3
    assert all(any(field in e and "'pass:'" in e and "8 characters" in e for e in errors) for field in fields)
    review.update(dict(zip(fields, ["pass: 已比對相似推理鏈條", "pass: 兩幅圖各測不同觀察", "pass: 各章節均有推論任務"])))
    assert not paper_innovation_errors(metadata, subject)
    review["reviewer_decision"] = "pass: 各章節均有推論任務"
    error, = paper_innovation_errors(metadata, subject)
    assert "reviewer_decision" in error and "pass-subject-novelty" in error
