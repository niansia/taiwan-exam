"""Teacher-only GSAT review. Reports are advisory, never approvals, answer keys or pilot data."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import unicodedata
from collections import defaultdict
from functools import lru_cache
from pathlib import Path

from choice_diagnostics import diagnose_choices
from gsat_page_load import METRIC, measure_booklet
from solution_diagnostics import diagnose_solutions

PROFILE = Path(__file__).resolve().parents[1] / "core" / "gsat-mock-layout.json"
GUIDANCE = {
    "國綜": "同組題分別指向不同證據。長文轉到限字短答時，讓字數、比較對象和作答欄一起出現。",
    "國寫": "分開估讀材料、整理觀點和落筆的時間。逐題核對材料能否支持不同立場，以及評分說明是否容許不同寫法。",
    "英文": "把共用文章的閱讀時間算一次。先用遮掉選項的文章重讀前後銜接，再檢查圖表、摘答限制及作文提示是否同頁可查。",
    "數學A": "保留多步推演的演算空間。圖上每個條件都應能由文字核實，後一小題的給分不宜只看前一小題的數值。",
    "數學B": "分辨讀圖、建模與計算所需時間。檢查比例尺、單位、條件與可行範圍，另找第二種符合題意的解釋。",
    "社會": "先確認圖例、時間與資料來源足以排除干擾選項，再檢查跨領域小題是否真的要用到不同證據。",
    "自然": "逐題核對圖軸、單位和對照條件。混合題保留觀察、推論與限制的分步給分，避免用前題答案當唯一已知量。",
}


@lru_cache(maxsize=1)
def _profile():
    data = json.loads(PROFILE.read_text(encoding="utf-8-sig"))
    if data.get("schema_version") != 1 or data.get("metric") != METRIC or data.get("round") != 4:
        raise ValueError("Unexpected GSAT mock profile")
    return data["subjects"]


def design_brief(subject):
    if subject not in GUIDANCE:
        return None
    return {"subject": subject, "focus": GUIDANCE[subject], "reference": _profile()[subject],
            "scope": "第四次模考的正文觀測只供排版複核。題型、配分和版面限制仍以正式規格為準。"}


def _minutes(n):
    return n if type(n) in (float, int) and 0 <= n <= 1440 and math.isfinite(n) else None


def _finding(code, message, ids=()):
    return {"code": code, "question_ids": list(ids), "message": message}


def _timing(metadata, questions, findings):
    budget = _minutes(metadata.get("duration_minutes")) or None
    plan = metadata.get("paper_difficulty_plan")
    shared = _minutes(plan.get("shared_reading_minutes", 0) if isinstance(plan, dict) else 0)
    sections = defaultdict(list)
    missing = []
    for q in questions:
        t = _minutes(q.get("expected_minutes"))
        if not t:
            missing.append(q["id"])
        sections[str(q.get("section_id") or "未分節")].append(t)
    total = reserve = None
    if not questions or missing or shared is None or budget is None:
        findings.append(_finding("time_incomplete", "計時資料不完整。補齊限時、逐題預估和共讀時間後再估整卷。", missing))
    else:
        total = round(math.fsum(t for group in sections.values() for t in group) + shared, 2)
        reserve = round(budget - total, 2)
        if reserve < 0:
            findings.append(_finding("over_budget", f"預估超時 {-reserve:g} 分鐘。先檢查共讀是否重算，再縮短重複作業。"))
        elif reserve < min(3, .03 * budget):
            findings.append(_finding("little_reserve", f"估計只剩 {reserve:g} 分鐘。用完整題本試寫，確認讀圖、謄寫與檢查時間。"))
    return {"duration_minutes": budget, "total_minutes": total, "shared_minutes": shared,
            "reserve_minutes": reserve, "sections": [
                {"id": name, "items": len(times), "minutes": round(sum(times), 2) if all(times) else None}
                for name, times in sections.items()]}


def _norm(text):
    if isinstance(text, dict):
        text = text.get("rich")
    return " ".join(unicodedata.normalize("NFC", text).split()) if isinstance(text, str) else ""


def _groups(questions):
    """Check shared text identity. Do not infer a group from adjacent short instructions."""
    groups, prompts = defaultdict(list), defaultdict(list)
    findings = []
    for i, q in enumerate(questions):
        group = q.get("group_id")
        if isinstance(group, str) and group.strip():
            groups[group].append((i, q))
        prompt = _norm(q.get("prompt"))
        if (len(prompt) >= 24 and not q.get("suppress_question_display")
                and not q.get("visual_asset") and not q.get("subpart_id")):
            prompts[(prompt, _norm(q.get("group_stimulus")))].append(q["id"])
    for rows in groups.values():
        if len(rows) < 2:
            continue
        ids = [q["id"] for _, q in rows]
        if rows[-1][0] - rows[0][0] + 1 != len(rows):
            findings.append(_finding("split_group", "同一題組被其他題目隔開，請檢查題序及共用材料位置。", ids))
        texts = {_norm(q.get("group_stimulus")) for _, q in rows}
        if len(texts - {""}) > 1:
            findings.append(_finding("different_stimuli", "同一題組記錄了不同共用材料。確認有意分段，並核對實際印出的版本。", ids))
    for ids in prompts.values():
        if len(ids) > 1:
            findings.append(_finding("repeated_stem", "相同材料下有重複的長題幹。確認各題需要不同的推理或證據。", ids))
    return findings


def group_map(questions, plan=None):
    """Summarize adjacent shared tasks. Never count blank fields as shared material."""
    pages = defaultdict(set)
    for row in (plan or {}).get("pages", []):
        for qid in row["question_ids"]:
            pages[qid].add(row["page"])
    runs = []
    previous = None
    for q in questions:
        gid = q.get("group_id")
        text = _norm(q.get("group_stimulus"))
        if isinstance(gid, str) and gid.strip():
            key = ("id", gid.strip())
        elif len(text) >= 24:
            key = ("text", text)
        else:
            previous = None
            continue
        if key != previous:
            runs.append([])
        runs[-1].append(q)
        previous = key

    groups = []
    for run in runs:
        if len(run) < 2:
            continue
        ids = [q["id"] for q in run]
        minutes = [_minutes(q.get("expected_minutes")) for q in run]
        locations = sorted({n for qid in ids for n in pages.get(qid, ())})
        groups.append({"question_ids": ids, "pages": locations,
                       "minutes": round(math.fsum(minutes), 2) if all(minutes) else None,
                       "mixed": len({q.get("type") for q in run if q.get("type")}) > 1})
    return {"count": len(groups), "mixed": sum(g["mixed"] for g in groups),
            "longest": max((g for g in groups if g["minutes"]), key=lambda g: g["minutes"], default=None),
            "cross_page": [g for g in groups if len(g["pages"]) >= 2]}


def item_findings(exam):
    choices = diagnose_choices(exam)
    solutions = diagnose_solutions(exam)
    return (choices, solutions, choices["findings"] + solutions["findings"] + _groups(exam["questions"]))


def page_review(subject, doc, plan=None):
    """Measure only the rendered body. A low occupancy does not imply a usable bottom gap."""
    result = measure_booklet(doc, range(1, len(doc) + 1))
    reference = _profile()[subject]
    low, high = reference["annual_median_range_pct"]
    findings = []
    values = result["occupied_pct"]
    crowded = result["median_pct"] > high
    sparse = result["median_pct"] < low
    rows = {row["page"]: row for row in (plan or {}).get("pages", [])}
    # In the last page the unused tail is intentional. A sparse geometry
    # diagram or a long stack of calculations can still fill an entire page.
    eligible = list(range(len(values)))
    if sparse:
        eligible = eligible[:-1]
        if rows:
            box = plan["body_bbox"]
            height = box[3] - box[1]
            eligible = [i for i in eligible if rows[i+1]["bottom_safety_pt"] >= .15 * height]
    if eligible and (crowded or sparse):
        idx = (max if crowded else min)(eligible, key=values.__getitem__)
        if (crowded and values[idx] > high) or (sparse and values[idx] < low):
            focus = "回看小字、圖例間距與換行" if crowded else "確認下方留白用途，先核對跨頁材料、圖例與作答區"
            findings.append(_finding("layout_comparison",
                f"正文佔格率中位數 {result['median_pct']:g}%，參考卷為 {low:g}–{high:g}%。請先看正文第 {idx+1} 頁，{focus}。不必追求相同密度。",
                rows.get(idx+1, {}).get("question_ids", [])))
    result["findings"] = findings
    return result


def checked_plan(path, exam_path, exam, pages):
    """Use renderer geometry only for the PDF that actually produced it."""
    sidecar = path.with_name("question-layout.json")
    if path.name != "question-body.pdf" or not sidecar.is_file():
        raise ValueError("Supply a question-body.pdf next to its original question-layout.json")
    if path.parent.parent.resolve() != exam_path.parent.resolve():
        raise ValueError("The body and exam must be from the same run")
    saved = path.with_name("page-plan.json")
    if not saved.is_file():
        raise ValueError("Missing page-plan.json from this rendering")
    fingerprint = json.loads(saved.read_text(encoding="utf-8-sig"))["exam"]
    if fingerprint.get("sha256") != hashlib.sha256(exam_path.read_bytes()).hexdigest():
        raise ValueError("Exam changed since rendering. Run plan again before pairing the PDF.")
    data = json.loads(sidecar.read_text(encoding="utf-8-sig"))
    if data.get("pdf_sha256") != hashlib.sha256(path.read_bytes()).hexdigest():
        raise ValueError("Body changed since layout. Rebuild the corresponding plan.")
    plan = data["page_plan"]
    ids = {q["id"] for q in exam["questions"]}
    if ([r["page"] for r in plan["pages"]] != list(range(1, pages+1))
            or any(qid not in ids for row in plan["pages"] for qid in row["question_ids"])):
        raise ValueError("Layout pages or question IDs do not match the exam")
    return plan


def review(exam, body=None, plan=None):
    meta = exam.get("metadata", {})
    subject = meta.get("subject")
    brief = design_brief(subject)
    questions = exam.get("questions")
    if (not brief or meta.get("exam", "學測") != "學測" or not isinstance(questions, list)
            or not all(isinstance(q, dict) and isinstance(q.get("id"), str) and q["id"] for q in questions)
            or not isinstance(exam.get("answers"), list)):
        raise ValueError("Expected a GSAT exam with subject, question IDs and answers")
    choices, solutions, findings = item_findings(exam)
    timing = _timing(meta, questions, findings)
    sections = {s.get("id"): s.get("title") for s in exam.get("sections", []) if isinstance(s, dict)}
    for s in timing["sections"]:
        title = sections.get(s["id"])
        if isinstance(title, str) and title.strip():
            s["label"] = title
    layout = None
    if body is not None:
        layout = page_review(subject, body, plan)
        findings.extend(layout.pop("findings"))
    return {**brief, "status": "advisory", "paper_id": str(meta.get("paper_id", "")),
            "timing": timing, "groups": group_map(questions, plan), "layout": layout, "findings": findings,
            "choice_checks": choices["checked"], "solution_checks": solutions["checked"],
            "skipped": {"choices": choices["skipped"], "solutions": solutions["skipped"]}}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--exam", type=Path, action="append", required=True, help="Saved exam.json, repeat for a set")
    p.add_argument("--body", type=Path, action="append", help="Matching question-body.pdf in --exam order, without covers or formula pages")
    p.add_argument("--html", type=Path, help="New teacher-only HTML report")
    p.add_argument("--json", type=Path, help="New machine-readable report")
    args = p.parse_args()
    if args.body and len(args.body) != len(args.exam):
        p.error("Supply one question-body.pdf per exam or leave all bodies out")
    if args.html and args.json and args.html.resolve() == args.json.resolve():
        p.error("Choose separate HTML and JSON files")
    if any(path and path.exists() for path in (args.html, args.json)):
        p.error("Choose new report paths, existing files are preserved")
    reports = []
    for i, path in enumerate(args.exam):
        exam = json.loads(path.read_text(encoding="utf-8-sig"))
        if args.body:
            import pymupdf
            with pymupdf.open(args.body[i]) as doc:
                reports.append(review(exam, doc, checked_plan(args.body[i], path, exam, len(doc))))
        else:
            reports.append(review(exam))
    if args.html:
        from gsat_review_html import render_reports
        html = render_reports(reports)
        with args.html.open("x", encoding="utf-8") as fp:
            fp.write(html)
    if args.json:
        with args.json.open("x", encoding="utf-8") as fp:
            json.dump(reports, fp, ensure_ascii=False, indent=2)
    if not args.json and not args.html:
        print(json.dumps(reports, ensure_ascii=False, indent=2))
    else:
        print(json.dumps({"status": "advisory", "papers": len(reports),
                          "findings": sum(len(r["findings"]) for r in reports)}))


if __name__ == "__main__":
    main()
