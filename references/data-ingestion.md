# Data ingestion

Read this reference when the user adds past papers, mock exams, answer keys, scoring notes, or formatting examples.

## Preserve originals and their distribution boundary

Put source files under the matching subject's `歷屆試題/` or `模擬考/`.
The ordinary Git tree ignores their large binaries, while the checked
`exam_packs/學測/source-pack-manifest.json` and GitHub source-data release make
the reviewed corpus reproducible. Run
`python scripts/bootstrap_exam_sources.py --subject <科目> --verify-only` before
a local full-paper run; remove `--verify-only` to fetch and safely install missing
packs. The installer validates archive and per-file SHA-256 values and refuses
unexpected archive paths.

An ignore rule or package exclusion is never a retention instruction. Do not
delete source papers, raw intake bundles, source registries or calibration evidence
as part of output cleanup. Before any recursive cleanup, resolve the exact targets
and prove they exclude those inputs. If a source is intentionally retired, require
an explicit source-specific request and keep a recoverable replacement or manifest.

For a downloaded multi-subject mock bundle, first run `scripts/ingest_gsat_bundle.py SOURCE --probe-pdfs` as a dry run. Use `--copy` to ingest while preserving the supplied folder; use the destructive `--execute` move mode only when the user explicitly requests moving the originals. The registry merge is hash-idempotent. If a folder is organized by subject rather than by bundle, the ingester may resolve the year/series against an already indexed bundle; otherwise pass `--bundle`, `--publisher`, and `--scope` explicitly.

For CEEC GSAT papers, `scripts/download_ceec_gsat.py --min-roc-year 100` catalogs the official page and downloads only PDF questions, answer keys, and non-choice scoring principles. It writes `metadata/official-source-registry.jsonl`; preserve `source_kind: official_past_exam` and never merge old-regime mathematics with current Math A/B calibration.

Do not move, rename, OCR, or publish newly supplied user files unless requested.
Repository-maintained source packs follow their published manifest and notices;
an index by itself is not evidence that an arbitrary new file belongs in that
release.

## Create one metadata record per item

Use `templates/question-metadata.csv` or write JSON Lines that conform to `schemas/question.schema.json`. A useful record captures:

- identity: exam, year, subject, curriculum, source kind, question id, question number, and section;
- content: unit, subunit, concepts, skills, and curriculum codes when known;
- form: question type, score, stimulus type, group id, diagram requirement, and expected time;
- difficulty vector: overall plus concept, calculation, reasoning, reading, novelty, and distractor dimensions on a 1-5 scale;
- evidence: answer rate, option response rates, discrimination, or reviewer confidence when available;
- rights and provenance: source file fingerprint, source URL, and whether source text can be published.

Do not infer empirical answer rate or discrimination from prose. Leave unknown fields null or absent.

### Incremental review of distributed blueprints

When the private records behind a distributed blueprint are unavailable, preserve
that blueprint. Record newly inspected official items in
`metadata/calibration-additions.json`, including question/rubric hashes, reviewed
pages, semantic observations, reasoning operations and estimated difficulty
vectors. This analysis ledger must not be shown to the item-writing pass.
Each added section/type family needs observations from at least three official
years. This supplements form coverage; it does not establish empirical item
statistics, every curriculum unit, or independent human review.

Run `python scripts/writer_calibration.py` in the analysis phase to build
`blueprints/writer-calibration-additions.json`. The shared loader validates the
base and ledger fingerprints, reproducible aggregation and (for local full
papers) original PDF hashes. It returns aggregate clusters only. Rebuilding the
base invalidates the extension until it is reviewed and rebuilt. Full-paper
planning, readiness and final release use this same composite fingerprint.
The hosted knowledge projection includes only the checked aggregate extension.

Keep `requires_diagram` as `null` until the source question page has been checked. False means the item was reviewed and does not require a visual; it must not be used as a default for unreviewed material.

## Labeling quality

Use the curriculum version that governed the specific year. Do not merge pre-108 and 108-curriculum records without the `curriculum` field. For composite subjects, use `section` and `domain` (for example 社會/歷史 or 自然/物理) rather than inventing new exam subjects.

Difficulty is multidimensional. A question can be calculation-light but reasoning-heavy. Base labels on evidence when possible and store `difficulty_basis` as `empirical`, `expert_review`, or `estimated`.

After import, run `validate`, inspect all reported errors, then run `build-blueprints`. The builder aggregates only valid records and records a fingerprint so generated work is traceable to the exact metadata state.

Run `scripts/analyze_mock_bundle.py --bundle "BUNDLE NAME"` after paper profiles, visual signals, and question candidates exist. Its report contains aggregate text-load, source-cue, visual, structure, unit, and difficulty coverage only. Do not expose that bundle-specific report to the item-writing pass, and do not reinterpret mentioned calendar years as publication dates.
## Paper structure before item metadata

Every complete source paper needs a Paper Profile conforming to `schemas/paper-profile.schema.json`. Record the whole-paper question count, scored-item count, duration, total score, and each major section's title, order, question range, type mix, count, score rule, and subtotal. These values form a joint structure and must reconcile before the paper can calibrate full simulations.

Run `python scripts/build_paper_profiles.py` after ingesting a GSAT bundle. Text-layer parsing produces candidates; scan-only files remain `pending_ocr`. Review against the actual paper and change `structure_status` to `verified` only after every count and subtotal is checked. Do not fill missing values from memory or from another publisher's paper.

When solution files contain explicit unit/objective and difficulty labels, `python scripts/build_question_candidates.py` writes reviewable `questions.auto.jsonl`. Use `--promote` only after inspecting samples and reconciling the linked Paper Profiles. The extractor never invents a difficulty for subjects whose solution format omits it.

## Fourth-round visual reference

Keep a reviewed local JSON list outside the distributable tree. Each record
contains a PDF path, its SHA-256, the academic year in ROC notation, round,
subject, role, the explicit one-based PDF page numbers for question content,
and a review flag. A combined file also needs the first solution page.
For instance, the shape of a record with fictitious values is

```json
{"path":"private.pdf","sha256":"replace-with-actual-digest","year":115,"round":4,
 "subject":"數學A","role":"question_and_solution","body_pages":[2,3,4],
 "solution_start":6,"reviewed":true}
```

Inspect page images and boundaries first. Omit covers, blank backs, formula
sheets and solutions, including any gaps within a book. Retain light pages
that carry questions. Hold unreviewed scans and two-up spreads for review.
Use `mock_pages.py` for text-layer candidates. Never equate no extractable
text with no questions. Do not mix partial rounds or common math with A or B.

```console
python scripts/build_mock_layout_profile.py private-observations.json --output candidate.json
```

Review the candidate before replacing `core/gsat-mock-layout.json`. The
builder rejects duplicates and changed bytes. Each subject needs at least
three years. Only per-subject aggregate data go to the writer. The current
comparison uses four fourth-round sets, one per year from 112 to 115.
It neither replaces the official blueprint nor estimates item difficulty.

The central 84% by 84% area is sampled at 360 by 500 grayscale pixels.
Count a cell on an 18 by 25 grid if four or more of its 400 samples are
darker than 175. Compute medians within a booklet, then within a year,
then across years. The range is the minimum and maximum annual median.
Watermarks, scan contrast, white space and diagrams affect this measure.
