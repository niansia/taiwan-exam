#!/usr/bin/env python3
"""Find the next unfinished action in a hosted run without writing or approving anything."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

from check_hosted_run import ITEM_GATES, PAPER_GATES
from check_paper_plan import validate as validate_plan
from fetch_hosted_template_assets import DEFAULT_MAP, production_records
from hosted_evidence_refresh import HISTORY, evidence_gaps
from hosted_item_triage import crop_required_ids
from prepare_hosted_review import canonical_sha, crop_keys, item_hashes
from run_hosted_workflow import content_identity, current_generated_spec, digest, inside, read, record


ROLES = ('question', 'solution')


def _file(root, name):
    """All saved artifact references are relative to the run, even after relocation."""
    if not name or Path(name).is_absolute():
        raise ValueError(f'Expected a run-relative artifact path: {name!r}')
    return inside(root, root / name)


def _object(path):
    try:
        data = read(path)
    except ValueError as exc:
        raise ValueError(f'Invalid JSON in {path.name}: {exc}') from exc
    if not isinstance(data, dict):
        raise ValueError(f'Expected a JSON object in {path.name}')
    return data


def _same_paper(data, preflight, label):
    for key in ('paper_id', 'subject'):
        if not preflight[key] or data.get(key) != preflight[key]:
            raise ValueError(f'{label}: {key} differs from preflight.json')


def _resources(root, preflight):
    """Verify local preflight resources without discovering fonts, downloading or rendering."""
    for key in ('calibration', 'body_font', 'kai_font'):
        saved = preflight.get(key) or {}
        if not saved.get('path'):
            continue
        # A supplied font can live outside this run. Never open it from a report.
        path = Path(saved['path'])
        if path.is_absolute() and saved.get('source') == 'supplied' and not path.is_relative_to(root):
            continue
        if digest(inside(root, root / path)) != saved['sha256']:
            raise ValueError('Preflight artifact changed: ' + saved['path'])
    if preflight.get('cache_inputs'):
        directory = _file(root, preflight['template_asset_dir'])
        subjects = {s['subject']: s for s in _object(DEFAULT_MAP)['subjects']}
        for row in production_records(subjects[preflight['subject']]):
            path = inside(root, directory / (row['component'] + '.pdf'))
            if digest(path) != row['sha256']:
                raise ValueError('Preflight template changed: ' + path.name)


def _state(root, requested, preflight, exam_record, timing_record):
    # A build creates a new sibling of run-state.json. Its review files change
    # after that build. Neither filename sorting nor file timestamps prove lineage.
    if requested is not None:
        paths = [inside(root, requested)]
    else:
        paths = [_file(root, p.name) for p in sorted(root.glob('*-review-run-state.json'))]
        initial = _file(root, 'run-state.json')
        if initial.exists():
            paths.append(initial)
    candidates = {}
    for path in paths:
        if path.parent != root:
            raise ValueError('The selected state must be directly inside the run')
        data = _object(path)
        _same_paper(data, preflight, path.name)
        if data.get('schema_version') != 1:
            raise ValueError(f'Unsupported run state: {path.name}')
        for key in ('review_mode', 'calibration', 'template_asset_dir'):
            if key in data and data[key] != preflight.get(key):
                raise ValueError(f'{path.name}: {key} differs from preflight.json')
        if preflight.get('require_independent_review') and not data.get('require_independent_review'):
            raise ValueError(f'{path.name} lost the independent review requirement')
        if data.get('exam') and data['exam']['path'] != 'exam.json':
            raise ValueError(f'{path.name}: expected exam.json')
        candidates[path] = data
    if not candidates:
        return None, {}
    reviews = {p: s for p, s in candidates.items() if s.get('pdfs')}
    if (reviews and any(s.get('exam') == exam_record for s in candidates.values())
            and not any(s.get('exam') == exam_record for s in reviews.values())):
        raise ValueError('Only the initial checkpoint tracks this revision. Verify the latest review --state '
                         'before reconciling the saved work.')
    pool = reviews or candidates
    for key, binding in (('exam', exam_record), ('timing', timing_record)):
        matches = {p: s for p, s in pool.items() if s.get(key) == binding}
        pool = matches or pool
    if len(pool) > 1:
        raise ValueError('Multiple possible review states. Select the latest returned --state: '
                         + ', '.join(p.name for p in list(pool)[:6]))
    return next(iter(pool.items()))


def _progress(root, preflight, exam, out):
    ids = [q['id'] for q in exam['questions']]
    answers = [a['question_id'] for a in exam['answers']]
    out['progress'] = progress = {'saved': len(ids), 'answers': len(answers)}
    if (not all(isinstance(i, str) and i.strip() for i in ids)
            or len(set(ids)) != len(ids) or len(answers) != len(ids) or set(answers) != set(ids)):
        raise ValueError('exam.json needs unique question IDs and exactly one matching answer per ID')
    path = _file(root, 'paper-plan.json')
    if not path.exists():
        progress['planned'] = None
        return
    plan = _object(path)
    _same_paper(plan['metadata'], preflight, path.name)
    # plan-check.json does not bind its input hash. Recompute from the current plan.
    problems = validate_plan(plan)['errors']
    if problems:
        out['plan_errors'] = problems[:3]
        return
    planned = {row['id']: row for row in plan['items']}
    saved = set(ids)
    missing = [i for i in planned if i not in saved]
    progress.update(planned=len(planned), remaining=len(missing), next_ids=missing[:4])
    unexpected = [q['id'] for q in exam['questions'] if q['id'] not in planned or any(
        q.get(key) != planned[q['id']].get(key) for key in ('number', 'section_id', 'type', 'score'))]
    if unexpected:
        out['plan_errors'] = ['Reconcile saved IDs or slot assignments: ' + ', '.join(unexpected[:6])]


def _evidence(root, state, exam):
    # evidence_gaps reads reports on disk, including unregistered work. Check
    # every path it follows before use and flag work that still needs checkpoint.
    _file(root, HISTORY)
    unregistered = {}
    for gate in ITEM_GATES + PAPER_GATES:
        saved = state.get('checks', {}).get(gate, {})
        path = _file(root, saved.get('path') or gate + '.json')
        if not path.is_file():
            continue
        if gate == 'difficulty':
            packet = _object(path).get('blind_packet') or {}
            if packet.get('path'):
                _file(root, packet['path'])
        if record(root, path) != saved:
            unregistered[gate] = 'unregistered'
    gaps = evidence_gaps(root, state, exam)
    for gate in gaps['attention']:
        unregistered[gate] = gaps['gates'][gate]['status']
    return unregistered


def _proofs(root, state, exam, out):
    """Find outstanding early crops using the same per-item bindings as proof."""
    required = set(crop_required_ids(exam))
    history = _file(root, HISTORY)
    if history.is_file():
        first = next((batch for batch in _object(history)['exams'].values() if batch), {})
        if len(first) <= 6:
            required.update(first)
    hashes = [item_hashes(exam, role) for role in ROLES]
    wanted = {qid: canonical_sha([h[qid] for h in hashes]) for qid in hashes[0]}
    manifests = [_file(root, p.relative_to(root)) for p in root.glob('*/proof-manifest.json')]
    # The newest proof of a given item supersedes older pending crops.
    for path in sorted(manifests, key=lambda p: p.stat().st_mtime_ns, reverse=True):
        manifest = _object(path)
        if manifest.get('paper_id') != state['paper_id']:
            continue
        matches = {i for i, sha in manifest['item_sha256'].items() if i in wanted and wanted[i] == sha}
        if not matches:
            continue
        pending = []
        covered = matches.copy()
        for role in ROLES:
            report = _object(inside(root, path.parent / (role + '-items.json')))
            if report['paper_id'] != state['paper_id'] or report['role'] != role:
                raise ValueError(f'Wrong proof: {path.parent.name}/{role}')
            parts = report['parts']
            covered.intersection_update(i for part in parts for i in [part['id'], *part.get('covers', [])])
            for part, key in zip(parts, crop_keys(parts)):
                if not matches.intersection([part['id'], *part.get('covers', [])]):
                    continue
                image = _file(root, part['raster_path'])
                if digest(image) != part['raster_sha256']:
                    raise ValueError('Proof image changed: ' + part['raster_path'])
                if part['status'] != 'pass' or not part.get('observations'):
                    pending.append({'role': role, 'items': key, 'image': str(image)})
        if pending:
            out.update(proof_dir=str(path.parent), pending_crops=len(pending), next_crops=pending[:6])
            return
        for i in covered:
            del wanted[i]
    out['proof_recommended'] = [i for i in wanted if i in required][:4]


def _page_plan(root, state):
    for path in root.glob('*/page-plan.json'):
        plan = _object(inside(root, path))
        if (plan.get('kind') != 'hosted-page-plan' or plan.get('paper_id') != state['paper_id']
                or plan.get('exam') != state['exam']):
            continue
        for role in ROLES:
            saved = plan['specs'][role]
            spec = _file(root, saved['path'])
            if not spec.is_file() or record(root, spec) != saved:
                break
            body = _object(spec)
            current_generated_spec(body, state)
            hints = body.get('hints')
            if hints and record(root, _file(root, hints['path'])) != hints:
                break
        else:
            return str(path)
    return None


def _final_report(root, state, timing, out):
    """Recognize a saved result, never make a delivery decision or rerender PDFs."""
    path = _file(root, 'final-check.json')
    if not path.is_file() or timing.get('active') or timing.get('paused'):
        return False
    result = _object(path)
    if result.get('paper_id') != state['paper_id'] or result.get('status') != 'evidence-complete':
        out['last_final_errors'] = result.get('errors', [])[:3]
        return False
    if result.get('errors') != [] or state['timing'] != record(root, _file(root, 'generation-timing.json')):
        return False
    for role in ROLES:
        bundle = state['pdfs'][role]
        for key in ('item_review', 'visual_review'):
            if bundle[key] != record(root, _file(root, bundle[key]['path'])):
                return False
        copy = result['delivery'][role]
        target = inside(root, root / copy['path'])
        if (target.parent != root / 'delivery' or copy['checked_pdf'] != bundle['file']
                or not target.is_file() or digest(target) != copy['sha256']):
            return False
    if 'practice' in result:
        companion = result['practice']
        out['practice'] = 'pending'
        if companion.get('status') == 'ready':
            target = inside(root, root / companion['path'])
            if target.parent == root / 'delivery' and target.is_file() and digest(target) == companion['sha256']:
                out['practice'] = 'unchanged'
            else:
                out['practice'] = 'missing-or-changed'
    out['final_report'] = str(path)
    return True


def _inspect(root, requested, out):
    def step(name, action, status='resume'):
        if out.get('paused') and out.get('state'):
            action = 'Resume with clock --operation resume on this state first. ' + action
        return {**out, 'status': status, 'step': name, 'next_action': action}

    path = _file(root, 'preflight.json')
    if not path.is_file():
        return step('preflight', 'Recover preflight.json or run prepare_hosted_run.py with the same paper ID and subject.')
    preflight = _object(path)
    out.update(paper_id=preflight['paper_id'], subject=preflight['subject'], review_mode=preflight.get('review_mode'),
               require_independent_review=preflight.get('require_independent_review', False))
    if 'record_sha256' in preflight:
        bound = {k: v for k, v in preflight.items() if k != 'record_sha256'}
        if hashlib.sha256(json.dumps(bound, ensure_ascii=False, sort_keys=True).encode()).hexdigest() != preflight['record_sha256']:
            raise ValueError('preflight.json changed. Verify resources with prepare_hosted_run.py')
    if preflight.get('status') != 'ready-for-authoring' or preflight.get('errors'):
        out['errors'] = preflight.get('errors', [])[:3]
        return step('preflight', preflight.get('next_action') or 'Resolve preflight errors before drafting.', 'attention')
    _resources(root, preflight)

    clock = _file(root, 'generation-timing.json')
    timing = _object(clock)
    if timing['paper_id'] != preflight['paper_id']:
        raise ValueError('generation-timing.json belongs to another paper')
    out.update(paused=bool(timing.get('paused')), phase=(timing.get('active') or timing.get('paused') or {}).get('phase'))
    path = _file(root, 'exam.json')
    saved = record(root, path) if path.exists() else None
    selected, state = _state(root, requested, preflight, saved, record(root, clock))
    if selected:
        out['state'] = str(selected)
    exam = _object(path) if saved else {'questions': [], 'answers': []}
    if saved:
        _same_paper(exam['metadata'], preflight, path.name)
    elif state.get('exam') or state.get('pdfs'):
        raise ValueError('Recover the missing exam.json for this checkpoint before continuing')
    _progress(root, preflight, exam, out)
    if not selected or saved != state.get('exam'):
        if saved:
            return step('checkpoint', 'Verify the uncheckpointed exam.json. Replay only the identical interrupted batch '
                        'or checkpoint the confirmed changes on the latest state. Preserve all reviews.')
        return step('checkpoint', 'Inspect the preflight proof images once, then checkpoint --phase authoring.')
    if out.get('plan_errors'):
        return step('plan', 'Reconcile paper-plan.json with the saved work and run check_paper_plan.py. Keep valid items.')
    progress = out['progress']
    if not saved:
        if progress['planned'] is None:
            return step('plan', 'Create paper-plan.json with check_paper_plan.py --skeleton, complete it and check it.')
        return step('author', 'Save the first original batch with append_items.py --plan and review its proof.')

    identity = content_identity(root, state)
    lock = _file(root, 'content-lock.json')
    out['content_lock'] = ('absent' if not lock.exists() else
                           'matches' if _object(lock)['identity'] == identity else 'changed')
    attention = out['evidence_attention'] = _evidence(root, state, exam)
    pdfs = state.get('pdfs', {})
    if pdfs and set(pdfs) != set(ROLES):
        raise ValueError('Incomplete review state. Recover both booklet records')
    current = bool(pdfs) and all(b.get('exam_sha256') == saved['sha256'] for b in pdfs.values())
    out['booklets'] = 'stale' if pdfs else 'absent'
    if current:
        from prepare_hosted_review import pending_reviews
        pending = pending_reviews(selected)
        out.update(booklets='current', pending_reviews=pending['counts'])
        blocked = {}
        for role, bundle in pdfs.items():
            scan = _object(_file(root, bundle['inspection']['path']))
            pages = [p['page'] for p in scan['pages'] if 'large-bottom-void-review' in p['issues']
                     or p['page'] in scan.get('blocking_pages', [])]
            if pages:
                blocked[role] = pages
        if blocked:
            out['repair_before_review'] = blocked
            return step('repair-pages', 'Keep existing observations and repair the indicated inspection defects before '
                        'further review. Plan and rebuild from this state into a new directory.')
        if pending['review_batches']:
            out['next_batch'] = pending['review_batches'][0]
            return step('review-pages', 'Inspect unresolved pages and crops at readable scale. Record real findings '
                        'with record-review --state before repairing this build.')
    elif out['content_lock'] != 'matches':
        _proofs(root, state, exam, out)
        if out.get('pending_crops'):
            return step('review-proof', 'Inspect pending crops and record actual findings with record-review --proof.')
        if out.get('proof_recommended'):
            return step('proof', 'Project specs from exam.json and proof the listed items in a new output directory.')
    if progress.get('remaining'):
        return step('author', 'Resolve saved batch checks, then author the next missing IDs with append_items.py.')
    if progress['planned'] is None and not current and out['content_lock'] == 'absent':
        return step('plan', 'Recover paper-plan.json or check the original slot plan against saved IDs before continuing.')
    if 'stale' in attention.values():
        drafts = [g for g, v in attention.items() if v == 'stale' and _file(root, g + '.draft.json').is_file()]
        if drafts:
            out['existing_drafts'] = drafts
            return step('review-content', 'Preserve existing drafts. Verify their exam hashes and complete only pending '
                        'reviews before saving the actual gate reports. Do not overwrite work with refresh-evidence.')
        return step('refresh-evidence', 'Use refresh-evidence to retain unchanged rows. Review changed items and paper gates.')
    if attention:
        if set(attention.values()) == {'unregistered'}:
            return step('checkpoint', 'Register the saved reports with checkpoint --state. Keep the original reviews.')
        return step('review-content', 'Finish the indicated checks and real answer-free review. Checkpoint the reports.')
    if out['content_lock'] != 'matches':
        return step('lock-content', 'Resolve contract problems and lock-content after review. Include --reason for a correction.')
    if not current:
        plan = _page_plan(root, state)
        if not plan:
            return step('plan-pages', 'Generate current specs, then use plan to measure both booklets before building.')
        out['page_plan'] = plan
        return step('build', 'Resolve pagination issues, then build from these specs and the latest state into a new directory.')
    if _final_report(root, state, timing, out):
        if out.get('practice') in ('pending', 'missing-or-changed'):
            return step('practice', 'If the optional practice file is needed, resolve its error and finalize --practice '
                        'again on this state. Verify the PDF pair separately before handoff.')
        return step('verify-final', 'Run check_hosted_run.py on this state before handoff. Use the original delivery copies '
                    'only if verification succeeds.', 'final-report-found')
    return step('finalize', 'Resolve any remaining errors, then finalize on this state. Only finalize prepares delivery copies.')


def status(run_dir, state=None):
    """Return compact continuation guidance. No report, state or timer is updated."""
    out = {'reviews_approved_by_tool': False}
    try:
        return _inspect(Path(run_dir).resolve(), state, out)
    except (OSError, ValueError, KeyError, TypeError, AttributeError, IndexError, RuntimeError) as exc:
        return {**out, 'status': 'attention', 'step': 'recover', 'errors': [str(exc)],
                'next_action': 'Resolve the named artifact or select the correct --state. Preserve saved work and reviews.'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run-dir', required=True, type=Path)
    parser.add_argument('--state', type=Path, help='Latest returned review state if more than one is possible')
    result = status(**vars(parser.parse_args()))
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 2 if result['status'] == 'attention' else 0


if __name__ == '__main__':
    raise SystemExit(main())
