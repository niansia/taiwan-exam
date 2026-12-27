"""Local editorial aids for full GSAT runs and short practice sets.

Every output is advisory. History stores fingerprints, counts and identifiers,
never passages, keys, explanations, reviewer prose or a student identifier.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import unicodedata
from collections import Counter
from itertools import combinations
from pathlib import Path


PROFILE = "tw.editorial.profile.v1"
BANDS = ("簡單", "中", "中偏難", "難")
SAMPLE = 48


def _digest(value):
    data = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(data.encode("utf8")).hexdigest()


def _text(value):
    if isinstance(value, dict):
        return _text(value.get("rich") or value.get("text"))
    if isinstance(value, (tuple, list)):
        return " ".join(_text(v) for v in value).strip()
    return str(value).strip() if isinstance(value, (str, int, float)) else ""


def _norm(value):
    return re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", _text(value)).casefold())


def _tag(value):
    value = _norm(value)
    return _digest(value)[:24] if value else None


def _number(value):
    return value if type(value) in (int, float) and 0 < value <= 1e6 and math.isfinite(value) else None


def _band(value):
    if type(value) is int and 1 <= value <= 4:
        return value
    if value in BANDS:
        return BANDS.index(value) + 1
    return None


def _parts(exam):
    if not isinstance(exam, dict):
        raise ValueError("Expected an exam or practice object")
    meta = exam.get("metadata", exam)
    rows = exam.get("questions", exam.get("items"))
    if not isinstance(rows, list) or not rows or not isinstance(meta, dict):
        raise ValueError("Supply a non-empty items or questions list")
    ids = set()
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("id"), str) or not row["id"].strip():
            raise ValueError("Every item needs a nonempty string id")
        if row["id"] in ids:
            raise ValueError("Duplicate item id")
        ids.add(row["id"])
    return meta, rows


def _sketch(text):
    """Bottom-k hashed character shingles, with quantities collapsed for triage."""
    t = re.sub(r"\d+", "#", _norm(text))
    if len(t) < 18:
        return []
    return sorted({hashlib.sha256(t[i:i+8].encode()).hexdigest()[:20]
                   for i in range(len(t)-7)})[:SAMPLE]


def _similar(a, b):
    # Compare on the common sampling domain. A few shared boilerplate
    # characters are insufficient, especially on short instructional stems.
    if not a or not b:
        return False
    x, y = set(a), set(b)
    sample = set(sorted(x | y)[:SAMPLE])
    common = len(sample & x & y)
    return common >= 9 and common >= .60 * len(sample)


def _material(q, spec, sources):
    literacy = spec.get("literacy") or {}
    family = q.get("source_family") or spec.get("source_family") or literacy.get("source_family")
    if family:
        tag = _tag(family)
        return [tag] if tag else []
    # A current-affairs passage can cite its source only through current_context.
    # Follow actual item references, never assign a paper's entire reading list.
    grounding = spec.get("source_grounding")
    if not isinstance(grounding, dict):
        grounding = {}
    refs = []
    for ids in (spec.get("source_ids"), literacy.get("source_ids"),
                spec.get("primary_fact_source_ids"), grounding.get("source_ids")):
        refs.extend(ids if isinstance(ids, list) else [ids])
    context = spec.get("current_context")
    if isinstance(context, dict):
        refs.append(context.get("source_id"))
    for evidence in grounding.get("proposition_map") or []:
        if isinstance(evidence, dict):
            refs.append(evidence.get("source_id"))
    return sorted({tag for ref in refs if isinstance(ref, (str, int)) and (tag := _tag(sources.get(ref)))})


def _story_family(spec, record):
    # Some full papers put a curriculum code in domain_family, even when
    # several codes are attached to an item. Those are coverage, not stories.
    codes = set()
    for field in ("curriculum_codes", "scope_codes"):
        values = spec.get(field) or []
        codes.update(_norm(v) for v in (values if isinstance(values, list) else [values]))
        codes.add(_norm(values))
    domain = _norm(spec.get("domain"))
    for value in (record.get("domain_family"), spec.get("topic_family"), spec.get("domain")):
        tag = _norm(value)
        if not tag or tag in codes or re.fullmatch(r"[a-z]+1[012][ab]?\d+", tag):
            continue
        # A science record often repeats its discipline (e.g. 地科) here.
        if tag == domain and len(tag) < 6:
            continue
        if value == record.get("domain_family") or len(tag) >= 6:
            return value
    return None


def _row(q, meta, sources, event_sources):
    spec = q.get("item_spec") or {}
    design = spec.get("difficulty_design") or {}
    record = spec.get("originality_record") or {}
    subject = q.get("subject") or meta.get("subject", "")
    skill = q.get("skill") or spec.get("curriculum_codes") or spec.get("scope_codes") or q.get("topic")
    if isinstance(skill, list):
        skill = sorted(skill, key=_text)
    context = q.get("context") or q.get("story")
    current = spec.get("current_context")
    event_source = None
    if isinstance(current, dict) and current.get("freshness_class") == "current_event":
        event_source = event_sources.get(current.get("source_id"))
    passage = q.get("group_stimulus")
    story = context or passage or _story_family(spec, record)
    strategy = (q.get("strategy") or record.get("selected_mechanism_family")
                or record.get("selected_mechanism")
                or (spec.get("subject_innovation_audit") or {}).get("mechanism_family"))
    operations = (q.get("operations") or (record.get("curriculum_reduction") or {}).get("mapped_operations")
                  or [r.get("description") for r in design.get("linked_decisions", []) if isinstance(r, dict)])
    route = operations or design.get("short_route") or q.get("explanation")
    prompt = _text(q.get("prompt"))
    options = [_text(opt) for opt in q.get("options") or []]
    group = _tag(q.get("group_id") or (passage if len(_norm(passage)) >= 24 else None))
    kind = q.get("type") or ("choice" if options else "written")
    band = q.get("level") or q.get("band") or design.get("band") or (spec.get("difficulty") or {}).get("label")
    return {
        "id": q["id"], "subject": subject, "group": group, "skill": _tag(skill),
        "kind": _tag(kind), "families": _material(q, spec, sources), "level": _band(band),
        "minutes": _number(q.get("expected_minutes", design.get("expected_minutes"))),
        "points": _number(q.get("points", q.get("score"))),
        "story": _tag(story), "story_sketch": _sketch(story),
        "event_source": event_source,
        "mechanism": _tag(strategy), "route": _tag(route) if len(_norm(route)) >= 6 else None,
        "route_sketch": _sketch(route), "stem_sketch": _sketch(prompt),
        "same_text": _digest([prompt, _text(passage), sorted(options)])
        if prompt and (len(_norm(prompt)) >= 14 or options) else None,
    }


def profile(exam):
    """Return a local comparison record, not a reversible copy of an exam."""
    meta, rows = _parts(exam)
    sources = {}
    event_sources = {}
    for key in ("current_context_plan", "writing_source_pool", "inspiration_sources", "sources", "source_registry"):
        registry = meta.get(key) or []
        if isinstance(registry, dict):
            registry = registry.get("sources") or []
        for source in registry:
            if isinstance(source, dict) and source.get("source_id"):
                # Source IDs are local to an exam. Match the actual reference
                # across forms, without storing the link in the history.
                url = source.get("canonical_url") or source.get("url")
                if isinstance(url, str) and re.match(r"https?://[^/]+/[^/?#]", url):
                    event_sources[source["source_id"]] = _digest(url.strip())
                # 國寫 records use source_voice for the kind of material.
                # A subject domain alone does not identify its genre.
                family = source.get("source_family") or source.get("source_voice")
                if family:
                    sources[source["source_id"]] = family
    shared = (meta.get("paper_difficulty_plan") or {}).get("shared_reading_minutes",
                                                             meta.get("shared_reading_minutes", 0))
    return {"schema": PROFILE, "paper_id": meta.get("paper_id") or "draft",
            "subject": meta.get("subject", ""), "shared_minutes": 0 if type(shared) in (int, float)
            and shared == 0 else _number(shared), "items": [_row(q, meta, sources, event_sources) for q in rows]}


def _memory(value):
    if not isinstance(value, dict) or value.get("schema") != PROFILE:
        return profile(value)
    _, rows = _parts(value)
    for row in rows:
        if not {"level", "stem_sketch", "same_text", "mechanism", "route", "story", "group",
                "skill", "story_sketch", "route_sketch", "subject", "kind", "families",
                "points", "minutes"}.issubset(row):
            raise ValueError("Incomplete history row")
    if "paper_id" not in value or "shared_minutes" not in value:
        raise ValueError("Incomplete history record")
    return value


def _equal(a, b, key):
    return bool(a[key]) and a[key] == b[key]


def _overlap(a, b, same_paper):
    reasons = []
    shared = same_paper and _equal(a, b, "group")
    if _equal(a, b, "same_text"):
        reasons.append("same_item")
    elif not shared and _similar(a["stem_sketch"], b["stem_sketch"]):
        reasons.append("similar_stem")
    if not shared and (_equal(a, b, "story") or _similar(a["story_sketch"], b["story_sketch"])):
        reasons.append("similar_story")
    if not shared and a.get("event_source") and a.get("event_source") == b.get("event_source"):
        reasons.append("shared_event_source")
    if not a["subject"] or not b["subject"] or a["subject"] == b["subject"]:
        if (_equal(a, b, "mechanism") or _equal(a, b, "route")
                or _similar(a["route_sketch"], b["route_sketch"])):
            reasons.append("similar_strategy")
    return reasons


def _totals(p):
    rows = p["items"]
    minutes = [r["minutes"] for r in rows] + [p["shared_minutes"]]
    points = [r["points"] for r in rows]
    return {"paper_id": p["paper_id"], "subject": p.get("subject"), "count": len(rows),
            "minutes": round(math.fsum(minutes), 3) if None not in minutes else None,
            "points": round(math.fsum(points), 3) if None not in points else None,
            "levels": {name: sum(r["level"] == i for r in rows) for i, name in enumerate(BANDS, 1)},
            "skills": len({r["skill"] for r in rows if r["skill"]}),
            "source_families": len({f for r in rows for f in r["families"]}),
            "missing": {key: [r["id"] for r in rows if not r[key]]
                        for key in ("skill", "level", "minutes", "points", "families", "story")},
            "missing_strategy": [r["id"] for r in rows if not r["mechanism"] and not r["route"]]}


def audit(exam, history=()):
    """Check within and between forms. Lack of a hit does not prove novelty."""
    current = _memory(exam)
    previous = [_memory(p) for p in history]
    hits = []
    for index, ref in enumerate([current] + previous):
        within = index == 0
        group_hits = set()
        for i, item in enumerate(current["items"]):
            for other in ref["items"][:i] if within else ref["items"]:
                reasons = _overlap(item, other, within)
                if item["group"] and other["group"]:
                    for reason in ("similar_story", "shared_event_source"):
                        if reason in reasons:
                            pair = item["group"], other["group"], reason
                            if pair in group_hits:
                                reasons.remove(reason)
                            group_hits.add(pair)
                if reasons:
                    hits.append({"id": item["id"], "reference": ref["paper_id"], "reference_id": other["id"],
                                 "history_index": index, "within": within, "reasons": reasons})
    return {"status": "advisory", "summary": _totals(current), "history_count": len(previous),
            "matches": hits, "scope": "請複核材料、推理與提示。未命中不代表原創認證。"}


def _distribution(rows, key):
    if key != "families":
        return Counter(r[key] for r in rows if r[key] is not None)
    # One long passage with many items does not count as many sources.
    return Counter(family for (_, family) in {
        (r["group"] or r["id"], family) for r in rows for family in r["families"]})


def _distance(a, b):
    if not a or not b:
        return None
    na, nb = sum(a.values()), sum(b.values())
    return round(.5 * math.fsum(abs(a[k]/na - b[k]/nb) for k in a.keys() | b.keys()), 4)


def compare(left, right):
    """Compare two complete forms on declared features, never assert equating."""
    a, b = _memory(left), _memory(right)
    l, r = _totals(a), _totals(b)
    flags = []
    for key in ("subject", "count", "points"):
        if r[key] != l[key]:
            flags.append(key + "_mismatch")
    if l["minutes"] is None or r["minutes"] is None:
        flags.append("missing_minutes")
    elif abs(l["minutes"] - r["minutes"]) > .1 * max(l["minutes"], r["minutes"]):
        flags.append("time_gap")
    if l["points"] is None or r["points"] is None:
        flags.append("missing_points")
    distances = {}
    gaps = {}
    for key in ("skill", "kind", "level", "families", "subject"):
        x, y = _distribution(a["items"], key), _distribution(b["items"], key)
        if any(not item[key] for p in (a, b) for item in p["items"]):
            flags.append("incomplete_" + key)
        distance = _distance(x, y)
        distances[key] = distance
        if distance is not None and distance > .2 and key != "families":
            flags.append(key + "_drift")
        if key in ("skill", "level", "kind"):
            # Show actionable IDs, not teacher-only skill text.
            gaps[key] = {"left_only": [i["id"] for i in a["items"] if i[key] and i[key] not in y],
                         "right_only": [i["id"] for i in b["items"] if i[key] and i[key] not in x]}
    # Identical marginal counts can conceal opposite difficulty assignments.
    joint = [Counter((i["skill"], i["level"]) for i in p["items"] if i["skill"] and i["level"])
             for p in (a, b)]
    distances["skill_level"] = _distance(*joint)
    if (distances["skill_level"] or 0) > .2:
        flags.append("skill_level_drift")
    overlaps = [m for m in audit(right, [a])["matches"] if not m["within"]]
    if overlaps:
        flags.append("review_reuse")
    return {"status": "advisory", "left": l, "right": r, "distribution_gap": distances,
            "coverage": gaps, "flags": flags, "matches": overlaps,
            "scope": "配分與預估難度相似不等於實測等值。請核對未填欄位、能力落差及重複來源。"}


def shortlist(candidates, history=(), target_band=None):
    """Rank alternatives for the same slot. Keep all ties and all objections."""
    if len(candidates) < 2:
        raise ValueError("Supply at least two different candidate ids")
    if target_band is not None and _band(target_band) is None:
        raise ValueError("Unknown target difficulty")
    p = profile({"items": candidates})
    old = [_memory(previous) for previous in history]
    matches = audit(p, old)["matches"]
    rankings = []
    for item, base in zip(candidates, p["items"]):
        reasons = sorted({reason for m in matches if not m["within"] and m["id"] == item["id"]
                          for reason in m["reasons"]})
        missing = [name for name in ("strategy", "evidence", "alternative") if not _text(item.get(name))]
        if not base["level"]:
            missing.append("level")
        if not base["families"]:
            missing.append("source_family")
        if not _text(item.get("prompt")):
            missing.append("prompt")
        gap = abs(base["level"] - _band(target_band)) if target_band and base["level"] else None
        rankings.append({"id": item["id"], "level_gap": gap, "history_flags": reasons,
                         "missing": missing, "flags": reasons + ["missing_" + f for f in missing]})
    rankings.sort(key=lambda x: ("same_item" in x["history_flags"], len(x["history_flags"]),
                                  len(x["missing"]), x["level_gap"] or 0))
    return {"status": "advisory", "ranking": rankings, "matches": matches,
            "scope": "同一位置的構想依重複、設計說明缺漏及難度差距排序。須另行解題、查證與選擇。"}


def blind(exam):
    """Only explicit student-facing fields. Always attach the real question PDF for full runs."""
    meta, rows = _parts(exam)
    packet = {"paper_id": meta.get("paper_id", "draft"), "subject": meta.get("subject", ""),
              "items": [], "scope": "依選項順序從 1 編號。正式題本、圖表與共用材料須一併查閱。"}
    for row in rows:
        options = row.get("options") or []
        item = {"id": row["id"], "prompt": _text(row.get("prompt")),
                "passage": _text(row.get("group_stimulus")),
                "options": [_text(option) for option in options],
                "labels": [_text(opt.get("label")) if isinstance(opt, dict) else str(i)
                           for i, opt in enumerate(options, 1)]}
        for key in ("number", "subpart_label", "type", "max_characters", "required_selection_count"):
            if key in row and type(row[key]) in (str, int):
                item[key] = row[key]
        if row.get("visual_asset") or row.get("visual_spec") or row.get("response_format_table"):
            asset = row.get("visual_asset")
            # Include only a digest. Never send paths or potentially revealing alternative text.
            item["requires_booklet"] = True
            item["artwork_fingerprint"] = _digest(asset or row.get("visual_spec") or row["response_format_table"])
        packet["items"].append(item)
    packet["fingerprint"] = _digest(packet)
    return packet


def _key(value, labels):
    if not labels or value is None:
        return None
    keys = value if isinstance(value, list) else [value]
    result = []
    for v in keys:
        if type(v) is int and 1 <= v <= len(labels):
            index = v
        elif isinstance(v, str) and labels.count(v) == 1:
            index = labels.index(v) + 1
        else:
            return None
        if index in result:
            return None
        result.append(index)
    return tuple(sorted(result)) or None


def reconcile(exam, reviews):
    """Collect differences with the author and among reviewers. Never issue approval."""
    packet = blind(exam)
    _, rows = _parts(exam)
    answers = {}
    for answer in (exam.get("answers") or []):
        qid = answer["question_id"]
        if qid in answers:
            raise ValueError("Duplicate answer row")
        answers[qid] = answer.get("final_answer")
    by_id = {item["id"]: [] for item in rows}
    reviewers = set()
    for review in reviews:
        reviewer = _norm(review.get("reviewer"))
        if not reviewer or reviewer in reviewers:
            raise ValueError("Use distinct nonempty reviewer codes")
        if review.get("fingerprint") != packet["fingerprint"]:
            raise ValueError("Review does not match this blind packet")
        reviewers.add(reviewer)
        seen = set()
        for verdict in review["items"]:
            qid = verdict["id"]
            if qid in seen or qid not in by_id:
                raise ValueError("Unexpected or repeated review item")
            seen.add(qid)
            by_id[qid].append(verdict)
    reports = []
    for row, printed in zip(rows, packet["items"]):
        qid = row["id"]
        labels = printed["labels"]
        saved = row.get("key", row.get("answer", answers.get(qid)))
        expected = _key(saved, labels)
        observations = by_id[qid]
        flags = set()
        if len(observations) < 2 or len(observations) < len(reviewers):
            flags.add("reviews_pending")
        if printed.get("requires_booklet") and not all(v.get("checked_booklet") is True for v in observations):
            flags.add("booklet_pending")
        if any(_text(v.get("issue")) for v in observations):
            flags.add("counterexample_or_issue")
        reasons = [_norm(v.get("reasoning")) for v in observations]
        if any(not reason for reason in reasons):
            flags.add("missing_reasoning")
        if len(set(filter(None, reasons))) < sum(bool(s) for s in reasons):
            flags.add("same_reasoning")
        if not labels:
            flags.add("manual_rubric")
        else:
            if not expected:
                flags.add("author_key_unresolved")
            verdicts = [_key(v.get("key", v.get("answer")), labels) for v in observations]
            if None in verdicts:
                flags.add("review_key_unresolved")
            resolved = set(verdicts) - {None}
            if len(resolved) > 1:
                flags.add("reviewers_disagree")
            if expected and resolved - {expected}:
                flags.add("author_disagreement")
        reports.append({"id": qid, "reviews": len(observations), "flags": sorted(flags)})
    return {"status": "advisory", "paper_id": packet["paper_id"], "fingerprint": packet["fingerprint"],
            "reviewers": len(reviewers), "items": reports,
            "scope": "不驗證審閱人身分。不同理由可以支持相同答案。爭議須回到原題重解，不以多數決結案。"}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="mode", required=True)
    for name in ("profile", "audit", "compare", "shortlist", "blind", "reconcile"):
        p = commands.add_parser(name)
        p.add_argument("input", type=Path)
        p.add_argument("--out", type=Path, help="New JSON path; default stdout")
        if name in ("audit", "shortlist"):
            p.add_argument("--history", nargs="+", type=Path, action="extend", default=[])
        if name == "shortlist":
            p.add_argument("--target-band", type=int, choices=range(1, 5))
        if name == "compare":
            p.add_argument("right", type=Path)
        if name == "reconcile":
            p.add_argument("reviews", type=Path, nargs="+")
    args = parser.parse_args(argv)

    def read(path):
        return json.loads(path.read_text(encoding="utf-8-sig"))

    try:
        data = read(args.input)
        if args.mode == "profile":
            result = profile(data)
        elif args.mode == "audit":
            result = audit(data, map(read, args.history))
        elif args.mode == "compare":
            result = compare(data, read(args.right))
        elif args.mode == "shortlist":
            options = data if isinstance(data, list) else _parts(data)[1]
            result = shortlist(options, map(read, args.history), args.target_band)
        elif args.mode == "blind":
            result = blind(data)
        else:
            result = reconcile(data, map(read, args.reviews))
        rendered = json.dumps(result, ensure_ascii=False, allow_nan=False, indent=2)
        if args.out:
            with args.out.open("x", encoding="utf-8") as stream:
                stream.write(rendered + "\n")
        else:
            print(rendered)
    except (OSError, KeyError, TypeError, AttributeError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
