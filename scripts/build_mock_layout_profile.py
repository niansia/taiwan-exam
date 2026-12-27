"""Measure manually reviewed fourth-round GSAT mocks without republishing them."""
from __future__ import annotations

import argparse
import hashlib
import json
from collections import defaultdict
from pathlib import Path
from statistics import median

import pymupdf

from gsat_page_load import METRIC, measure_booklet


SUBJECTS = ("國綜", "國寫", "英文", "數學A", "數學B", "社會", "自然")


def summarize(rows):
    """Reduce within papers first, then years. Never let longer books dominate."""
    samples = defaultdict(lambda: defaultdict(list))
    for subject, year, stats in rows:
        samples[subject][year].append(stats)
    result = {}
    for subject in SUBJECTS:
        years = samples[subject]
        if len(years) < 3:
            raise ValueError(f"{subject} needs at least three distinct years")
        centers = [median(t["median_pct"] for t in group) for group in years.values()]
        sizes = [len(t["pages"]) for group in years.values() for t in group]
        result[subject] = {
            "years": sorted(years), "papers": len(sizes), "pages": sum(sizes),
            "body_pages_range": [min(sizes), max(sizes)],
            "annual_median_range_pct": [round(min(centers), 1), round(max(centers), 1)],
            "typical_pct": round(median(centers), 1),
        }
    return {"schema_version": 1, "metric": METRIC, "round": 4, "subjects": result}


def measure(manifest):
    if not isinstance(manifest, list) or not manifest:
        raise ValueError("Expected a nonempty list of reviewed files")
    seen, rows = set(), []
    for index, record in enumerate(manifest, 1):
        if not isinstance(record, dict):
            raise ValueError(f"Invalid record {index}")
        subject, year = record.get("subject"), record.get("year")
        if (subject not in SUBJECTS or type(year) is not int or not 111 <= year < 200
                or record.get("round") != 4 or record.get("reviewed") is not True
                or record.get("role") not in {"question", "question_and_solution"}):
            raise ValueError(f"Review subject, year, round and role in record {index}")
        pages = record.get("body_pages")
        if not isinstance(pages, list) or not pages or any(type(n) is not int or n < 2 for n in pages):
            raise ValueError(f"Review body pages after the cover in record {index}")
        path = Path(record["path"])
        if path.suffix.lower() != ".pdf":
            raise ValueError(f"PDF expected in record {index}")
        data = path.read_bytes()
        digest = hashlib.sha256(data).hexdigest()
        if digest != record.get("sha256") or digest in seen:
            raise ValueError(f"Changed or duplicate source in record {index}")
        seen.add(digest)
        with pymupdf.open(stream=data, filetype="pdf") as document:
            if record["role"] == "question_and_solution":
                start = record.get("solution_start")
                if type(start) is not int or not max(pages) < start <= len(document):
                    raise ValueError(f"Review the solution boundary in record {index}")
            stats = measure_booklet(document, pages)
            if min(stats["occupied_pct"]) < 1:
                raise ValueError(f"Possible blank or unreadable page in record {index}")
        rows.append((subject, year, stats))
    return summarize(rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path, help="Private JSON observations. Paths relative to the working directory.")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = measure(json.loads(args.manifest.read_text(encoding="utf-8-sig")))
    with args.output.open("x", encoding="utf-8") as fp:
        json.dump(result, fp, indent=2, ensure_ascii=False)
        fp.write("\n")


if __name__ == "__main__":
    main()
