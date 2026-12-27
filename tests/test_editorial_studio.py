"""Synthetic editorial cases, no source papers or reviewer data needed."""
from copy import deepcopy
import json
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import editorial_studio as ed


def test_current_context_and_grounding_are_material_sources():
    paper = {"metadata": {
        "current_context_plan": {"sources": [
            {"source_id": "wx", "source_family": "Weather bulletin"},
            {"source_id": "photo", "source_family": "Archive"},
        ]},
        "source_registry": {"sources": [{"source_id": "boat", "source_family": "Timetable"}]},
    }, "questions": [
        {"id": "a", "item_spec": {"current_context": {"source_id": "wx"}}},
        {"id": "b", "item_spec": {"current_context": {"source_id": "photo"},
                                  "source_grounding": {"proposition_map": [
                                      {"source_id": "photo"}, {"source_id": "boat"}]}}},
        {"id": "c", "item_spec": {"current_context": {"source_id": "unknown"}}},
        {"id": "d", "item_spec": {"source_family": "custom",
                                  "current_context": {"source_id": "wx"}}},
        {"id": "e", "item_spec": {"source_ids": "boat"}},
    ]}
    saved = deepcopy(paper)
    profile = ed.profile(paper)
    assert paper == saved
    assert [row["families"] for row in profile["items"]] == [
        [ed._tag("Weather bulletin")], sorted([ed._tag("Archive"), ed._tag("Timetable")]),
        [], [ed._tag("custom")], [ed._tag("Timetable")]]
    assert "Weather bulletin" not in json.dumps(profile)


def test_source_registry_takes_precedence_over_context_defaults():
    paper = {"metadata": {
        "current_context_plan": {"sources": [{"source_id": "A", "source_family": "agency"}]},
        "source_registry": {"sources": [{"source_id": "A", "source_family": "local photo"}]}},
        "questions": [{"id": "a", "item_spec": {"current_context": {"source_id": "A"}}}]}
    assert ed.profile(paper)["items"][0]["families"] == [ed._tag("local photo")]


def test_discipline_is_not_a_story_but_a_shared_event_is_reported():
    def paper(name, local_id):
        return {"metadata": {"paper_id": name, "subject": "自然",
                 "source_registry": {"sources": [{"source_id": local_id,
                     "canonical_url": "https://example.org/mission/42"}]}},
                "questions": [
                    {"id": "a", "item_spec": {"domain": "地科",
                         "originality_record": {"domain_family": "地科"}}},
                    {"id": "b", "item_spec": {"domain": "地科",
                         "originality_record": {"domain_family": "地科"},
                         "current_context": {"freshness_class": "current_event",
                                             "source_id": local_id}}}]}

    a = paper("first", "moon")
    b = paper("second", "earthset")
    result = ed.audit(b, [a])
    assert [(m["id"], m["reference_id"], m["reasons"]) for m in result["matches"]] == [
        ("b", "b", ["shared_event_source"])]
    memory = ed.profile(a)
    assert "example.org" not in json.dumps(memory)
    for row in memory["items"]:
        row.pop("event_source", None)
    assert not ed.audit(b, [memory])["matches"]
    b["metadata"]["source_registry"]["sources"][0]["canonical_url"] += "0"
    assert not ed.audit(b, [a])["matches"]
    for exam in (a, b):
        exam["questions"][0]["item_spec"]["originality_record"]["domain_family"] = "海蝕平台"
    assert ed.audit(b, [a])["matches"][0]["reasons"] == ["similar_story"]


def _set():
    return {"schema": "tw.practice.v1", "paper_id": "alpha", "subject": "數學B", "items": [
        {"id": "x", "prompt": "PRIVATE PROMPT OF SOME LENGTH", "context": "PRIVATE STORY",
         "skill": "ratio", "strategy": "PRIVATE RULE", "level": 1, "expected_minutes": 2,
         "source_family": "map", "points": 3, "options": ["one", "two", "three"], "key": [1, 3],
         "explanation": "PRIVATE REASON"},
        {"id": "y", "prompt": "A second item.", "skill": "geometry", "level": 3,
         "expected_minutes": 4, "points": 2, "key": [], "source_family": "timetable",
         "options": [], "explanation": "Second example"}]}


def test_history_matches_under_reskin_without_exporting_text():
    old = _set()
    before = deepcopy(old)
    new = _set()
    new["items"] = new["items"][:1]
    new["items"][0].update(prompt="Replace all words", context="new", explanation="new")
    result = ed.audit(new, [old])
    assert result == ed.audit(new, [json.loads(json.dumps(ed.profile(old)))])
    assert result["matches"][0]["reasons"] == ["similar_strategy"]
    new["items"][0].update(strategy="another route", context="private story")
    assert ed.audit(new, [old])["matches"][0]["reasons"] == ["similar_story"]
    assert "PRIVATE" not in json.dumps([result, ed.profile(old)])
    assert old == before


def test_legacy_spec_and_combined_paper_time():
    full = {"metadata": {"subject": "英文", "paper_id": "FR",
                         "paper_difficulty_plan": {"shared_reading_minutes": 3},
                         "source_registry": {"sources": [{"source_id": "S", "source_family": "museum"}]}},
            "questions": [{"id": "q1", "item_spec": {"literacy": {"source_ids": ["S"]},
                          "originality_record": {"selected_mechanism": "PRIVATE RULE"},
                          "curriculum_codes": ["A1"], "difficulty_design": {
                              "band": "簡單", "expected_minutes": 5}}, "score": 7, "prompt": "text"}]}
    summary = ed.audit(full)["summary"]
    assert summary["levels"]["簡單"] == summary["source_families"] == summary["skills"] == 1
    assert summary["points"] == 7 and summary["minutes"] == 8
    full["metadata"]["paper_difficulty_plan"]["shared_reading_minutes"] = -2
    assert ed.audit(full)["summary"]["minutes"] is None


def test_same_passage_not_many_independent_stories():
    a = _set()
    for q in a["items"]:
        q.update(group_id="one", group_stimulus="another completely shared long example")
        q.pop("context", None)
    assert not ed.audit(a)["matches"]
    matches = ed.compare(a, a)["matches"]
    assert sum("similar_story" in m["reasons"] for m in matches) == 1


def test_matching_curriculum_is_not_a_shared_story():
    questions = [
        {"id": "a", "item_spec": {"originality_record": {"domain_family": "D-10-2"},
                                  "curriculum_codes": ["D-10-2", "N-10-1"]}},
        {"id": "b", "item_spec": {"originality_record": {"domain_family": "D-10-2"}}},
        {"id": "c", "item_spec": {"domain": "地理-空間分析", "scope_codes": ["地理-空間分析"]}},
    ]
    exam = {"metadata": {"subject": "數學B"}, "questions": questions}
    assert all(row["story"] is None for row in ed.profile(exam)["items"])
    assert ed.audit(exam)["matches"] == []
    for q in questions[:2]:
        q["item_spec"]["topic_family"] = "劇團巡演場次加權"
    assert ed.audit(exam)["matches"][0]["reasons"] == ["similar_story"]
    questions[1]["context"] = "自行車站調度"
    assert not ed.audit(exam)["matches"]


def test_shingles_catch_renumbered_stems_not_unrelated_skills():
    a = _set()
    b = deepcopy(a)
    a["items"][0]["prompt"] = "Compare the 21 apples and the 34 pears in basket 2 again"
    b["items"][0]["prompt"] = "Compare the 305 apples and the 33 pears in basket 178 again"
    hit = ed.compare(a, b)["matches"][0]
    assert "similar_stem" in hit["reasons"] and "same_item" not in hit["reasons"]
    b["items"][0]["prompt"] = "Compare the 21 apples and the 34 pears in basket -2 again"
    assert "same_item" not in ed.compare(a, b)["matches"][0]["reasons"]


def test_parallel_exposes_swapped_demands_even_when_means_match():
    a, b = _set(), _set()
    b["items"][0]["level"], b["items"][1]["level"] = 3, 1
    b["items"][0]["expected_minutes"] = 5
    report = ed.compare(a, b)
    assert report["distribution_gap"]["level"] == 0
    assert report["distribution_gap"]["skill_level"] == 1
    assert {"skill_level_drift", "time_gap", "review_reuse"} <= set(report["flags"])
    del b["items"][0]["skill"]
    del b["items"][0]["points"]
    assert {"missing_points", "incomplete_skill"} <= set(ed.compare(a, b)["flags"])


def test_candidate_comparison_and_duplicate_ids():
    a = _set()
    x = dict(a["items"][0], evidence="counter", alternative="different base")
    y = dict(x, id="z", prompt="Alternative", strategy="other", context="different",
             explanation="different", level=3)
    ranked = ed.shortlist([x, y], [ed.profile(a)], target_band=3)
    assert ranked["ranking"][0]["id"] == "z"
    assert ranked["ranking"][1]["level_gap"] == 2
    assert "same_item" in ranked["ranking"][1]["history_flags"]
    with pytest.raises(ValueError):
        ed.shortlist([x, x])
    with pytest.raises(ValueError):
        ed.shortlist([x, y], target_band=True)


def test_blind_and_counterexample_no_majority_vote():
    a = _set()
    a["items"][0]["visual_asset"] = {"path": "do-not-share", "alt": "SECRET"}
    packet = ed.blind(a)
    assert all(x not in json.dumps(packet) for x in ("PRIVATE REASON", "SECRET", "do-not-share", '"key"'))
    first = {"reviewer": "alpha", "fingerprint": packet["fingerprint"],
             "items": [{"id": "x", "key": [3, 1], "reasoning": "reasoning one"}]}
    second = {"reviewer": "beta", "fingerprint": packet["fingerprint"],
              "items": [{"id": "x", "key": [1, 3], "reasoning": "independent method"}]}
    third = {"reviewer": "gamma", "fingerprint": packet["fingerprint"],
             "items": [{"id": "x", "key": [1], "issue": "A possible exception", "reasoning": "logic"}]}
    r = ed.reconcile(a, [first, second])
    assert r["items"][0]["flags"] == ["booklet_pending"]
    assert r["status"] == "advisory"
    r = ed.reconcile(a, [first, second, third])
    assert set(r["items"][0]["flags"]) == {"counterexample_or_issue", "reviewers_disagree",
                                         "author_disagreement", "booklet_pending"}
    assert set(r["items"][1]["flags"]) == {"manual_rubric", "reviews_pending"}
    with pytest.raises(ValueError):
        ed.reconcile(a, [first, first])
    a["items"][0]["prompt"] += " extra"
    with pytest.raises(ValueError):
        ed.reconcile(a, [second])


def test_cli_preserves_existing_results_and_local_history(tmp_path, capsys):
    a = tmp_path / "a.json"
    a.write_text(json.dumps(_set()), encoding="utf-8")
    out = tmp_path / "summary.json"
    ed.main(["profile", str(a), "--out", str(out)])
    previous = out.read_bytes()
    ed.main(["audit", str(a), "--history", str(out), "--history", str(a)])
    assert json.loads(capsys.readouterr().out)["history_count"] == 2
    with pytest.raises(SystemExit):
        ed.main(["blind", str(a), "--out", str(out)])
    assert out.read_bytes() == previous


def test_writing_voice_and_context_use_inline_evidence_only():
    paper={"metadata":{"paper_id":"source","subject":"國寫","writing_source_pool":{"sources":[
        {"source_id":"essay","source_voice":"authored_essay","source_domain":"生活"}]}},
        "questions":[{"id":"q2","prompt":"first","item_spec":{"source_ids":["essay"],
                     "originality_record":{"domain_family":"衣物與房間裡的私人界線"}}}]}
    profile=ed.profile(paper)
    row=profile["items"][0]
    assert row["families"] and row["story"]
    assert "衣物" not in json.dumps(profile,ensure_ascii=False)
    del paper["metadata"]["writing_source_pool"]["sources"][0]["source_voice"]
    assert not ed.profile(paper)["items"][0]["families"]
