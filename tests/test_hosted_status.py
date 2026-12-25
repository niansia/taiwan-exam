"""Read-only continuation from real workflow artifacts, without authoring or approving anything."""
import json
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import run_hosted_workflow as workflow
from hosted_status import status
from hosted_run_timing import transition
from test_hosted_review_reuse import run
from test_hosted_run_evidence import saved_run, fixed_evidence_pdfs
from test_paper_plan import make_plan


def _files(root):
    return {p: (p.stat().st_mtime_ns, workflow.digest(p)) for p in root.rglob('*') if p.is_file()}


def _preflight(root, subject, paper_id):
    workflow.save(root / 'preflight.json', {'status': 'ready-for-authoring', 'subject': subject,
                  'paper_id': paper_id, 'review_mode': 'single-context', 'require_independent_review': False,
                  'calibration': {}, 'template_asset_dir': 'templates'})


def test_no_writes_when_missing_or_blocked(tmp_path):
    root = tmp_path / 'absent'
    assert status(root)['step'] == 'preflight'
    assert not root.exists()
    workflow.save(tmp_path / 'preflight.json', {'status': 'pending', 'subject': '英文', 'paper_id': 'p',
                  'errors': ['missing templates'], 'next_action': 'Request the resource PDF.'})
    before = _files(tmp_path)
    result = status(tmp_path)
    assert result['status'] == 'attention' and result['next_action'] == 'Request the resource PDF.'
    assert _files(tmp_path) == before


@pytest.mark.parametrize('subject', ['國綜', '國寫', '英文', '數學A', '數學B', '自然', '社會'])
def test_plan_progress_uses_scored_ids_and_rechecks_actual_plan(tmp_path, subject):
    _preflight(tmp_path, subject, 'p')
    transition(tmp_path / 'generation-timing.json', 'p', 'reference_preflight')
    assert status(tmp_path)['step'] == 'checkpoint'
    workflow.checkpoint(tmp_path, 'authoring')
    assert status(tmp_path)['step'] == 'plan'
    plan = make_plan(subject)
    plan['metadata']['paper_id'] = 'p'
    workflow.save(tmp_path / 'paper-plan.json', plan)
    result = status(tmp_path)
    assert result['step'] == 'author'
    first, *remaining = plan['items']
    exam = {'metadata': plan['metadata'], 'questions': [first], 'answers': [{'question_id': first['id']}]}
    workflow.save(tmp_path / 'exam.json', exam)
    # A process can stop between the atomic exam write and checkpoint.
    assert status(tmp_path)['step'] == 'checkpoint'
    workflow.checkpoint(tmp_path)
    result = status(tmp_path)
    assert result['step'] == 'proof' and result['proof_recommended'] == [first['id']]
    assert result['progress'] == {'saved': 1, 'answers': 1, 'planned': len(plan['items']),
                                  'remaining': len(remaining), 'next_ids': [i['id'] for i in remaining[:4]]}
    workflow.save(tmp_path / 'plan-check.json', {'status': 'plan-consistent-only'})
    plan['items'].pop()
    workflow.save(tmp_path / 'paper-plan.json', plan)
    assert status(tmp_path)['step'] == 'plan'
    exam['answers'] = []
    workflow.save(tmp_path / 'exam.json', exam)
    assert 'one matching answer' in str(status(tmp_path)['errors'])


def test_proof_and_review_queue_follow_real_saved_observations(run):
    root, font, specs, _, _ = run
    initial = root / 'run-state.json'
    assert status(root)['proof_recommended'] == ['q1', 'q2', 'q3', 'q4']
    proof = root / 'proof-01'
    workflow.proof(initial, *specs, 'q1,q2,q3,q4', font, proof)
    before = _files(root)
    result = status(root)
    assert result['step'] == 'review-proof' and result['proof_dir'] == str(proof)
    assert len(result['next_crops']) <= 6
    assert _files(root) == before
    workflow.save(root / 'notes.json', {'question': {'items': {'q1': {
        'status': 'pass', 'observations': 'Synthetic proof fixture.'}}}})
    workflow.record_review(root / 'notes.json', proof=proof)
    assert status(root)['pending_crops'] == result['pending_crops'] - 1

    workflow.content_lock(initial)
    built = workflow.build(initial, *specs, font, root / 'build-v1', year=116)
    selected = Path(built['state'])
    workflow.save(root / 'notes.json', {'question': {'pages': {'1': {
        'status': 'pass', 'observations': 'Synthetic cover fixture.'}}}})
    workflow.record_review(root / 'notes.json', state=selected)
    workflow.clock(selected, 'pause')
    before = _files(root)
    result = status(root)
    assert result['step'] == 'review-pages' and result['state'] == str(selected)
    assert result['paused'] and 'resume' in result['next_action']
    assert result['pending_reviews']['question']['pages'] == len(built['review_queue']['question']['pages']) - 1
    assert result['next_batch'] != built['review_batches'][0]
    assert _files(root) == before

    # Never choose between two equally plausible builds by their filenames.
    duplicate = root / 'build-v9-review-run-state.json'
    duplicate.write_bytes(selected.read_bytes())
    assert '--state' in str(status(root)['errors'])
    assert status(root, selected)['step'] == 'review-pages'
    Path(result['next_batch']['images'][0]).write_bytes(b'changed')
    assert status(root, selected)['status'] == 'attention'


def _saved(root, state, save):
    _preflight(root, '英文', 'fixture')
    state['subject'] = '英文'
    save('run-state.json', state)
    workflow.content_lock(root / 'run-state.json')


def test_only_recognize_same_finalized_delivery_and_preserve_real_work(saved_run, tmp_path):
    state, save = saved_run
    _saved(tmp_path, state, save)
    assert status(tmp_path)['step'] == 'finalize'
    report = workflow.finalize(tmp_path / 'run-state.json', tmp_path / 'final-check.json')
    before = _files(tmp_path)
    found = status(tmp_path)
    assert found['status'] == 'final-report-found'
    assert found['reviews_approved_by_tool'] is False
    assert 'check_hosted_run.py' in found['next_action']
    assert _files(tmp_path) == before
    report['practice'] = {'status': 'pending'}
    save('final-check.json', report)
    assert status(tmp_path)['step'] == 'practice'
    Path(report['delivery']['solution']['path']).write_bytes(b'changed')
    assert status(tmp_path)['step'] == 'finalize'
    gate = workflow.read(tmp_path / 'answers.json')
    gate['observations'] += ' Revised observation.'
    save('answers.json', gate)
    assert status(tmp_path)['step'] == 'checkpoint'
    gate['status'] = 'pending'
    save('answers.json', gate)
    assert status(tmp_path)['step'] == 'review-content'
    gate['exam_sha256'] = '0' * 64
    save('answers.json', gate)
    assert status(tmp_path)['step'] == 'refresh-evidence'
    workflow.refresh_evidence(tmp_path / 'run-state.json')
    before = _files(tmp_path)
    assert status(tmp_path)['existing_drafts'] == ['answers']
    assert _files(tmp_path) == before


def test_current_page_plan_requires_current_specs_and_hints(saved_run, tmp_path):
    state, save = saved_run
    state['pdfs'] = {}
    _saved(tmp_path, state, save)
    assert status(tmp_path)['step'] == 'plan-pages'
    folder = tmp_path / 'plan-01'
    folder.mkdir()
    hints = save('hints.json', {})
    specs = {role: save(role + '-spec.json', {'hints': hints}) for role in ('question', 'solution')}
    save('plan-01/page-plan.json', {'kind': 'hosted-page-plan', 'paper_id': 'fixture',
                                     'exam': state['exam'], 'specs': specs})
    assert status(tmp_path)['step'] == 'build'
    save('hints.json', {'items': {}})
    assert status(tmp_path)['step'] == 'plan-pages'
    save('hints.json', {})
    save('solution-spec.json', {'changed': True})
    assert status(tmp_path)['step'] == 'plan-pages'


@pytest.mark.parametrize('change', ['other-state', 'wrong-paper', 'wrong-subject', 'clock', 'missing-exam',
                                     'external-gate', 'external-packet', 'broken-state', 'preflight',
                                     'font', 'independent-review'])
def test_untrusted_or_incomplete_artifacts_never_advance(tmp_path, change):
    root = tmp_path / 'run'
    root.mkdir()
    _preflight(root, '英文', 'p')
    transition(root / 'generation-timing.json', 'p', 'reference_preflight')
    workflow.save(root / 'exam.json', {'metadata': {'paper_id': 'p', 'subject': '英文'},
                  'questions': [{'id': 'q1'}], 'answers': [{'question_id': 'q1'}]})
    workflow.checkpoint(root, 'authoring')
    requested = root / 'run-state.json'
    state = workflow.read(requested)
    if change == 'other-state':
        requested = root.parent / 'other-state.json'
    elif change == 'wrong-paper':
        state['paper_id'] = 'other'
    elif change == 'wrong-subject':
        exam = workflow.read(root / 'exam.json')
        exam['metadata']['subject'] = '國綜'
        workflow.save(root / 'exam.json', exam)
    elif change == 'clock':
        workflow.save(root / 'generation-timing.json', {'paper_id': 'other'})
    elif change == 'missing-exam':
        (root / 'exam.json').unlink()
    elif change == 'external-gate':
        state['checks']['answers'] = {'path': '../outside.json'}
    elif change == 'external-packet':
        workflow.save(root / 'difficulty.json', {'blind_packet': {'path': '../outside.json'}})
    elif change in ('preflight', 'font', 'independent-review'):
        report = workflow.read(root / 'preflight.json')
        if change == 'preflight':
            report['record_sha256'] = '0' * 64
        elif change == 'font':
            report['kai_font'] = {'path': 'kai.ttf', 'sha256': '0' * 64}
            (root / 'kai.ttf').write_bytes(b'changed')
        else:
            report['require_independent_review'] = True
        workflow.save(root / 'preflight.json', report)
    if change == 'broken-state':
        requested.write_text('{', encoding='utf-8')
    else:
        workflow.save(requested, state)
    before = _files(root)
    result = status(root, requested)
    assert result['status'] == 'attention' and result['errors']
    assert _files(root) == before


def test_cli_reports_unreadable_input_as_json(tmp_path):
    (tmp_path / 'preflight.json').write_bytes(b'{')
    result = subprocess.run([sys.executable, str(ROOT / 'scripts/hosted_status.py'), '--run-dir', str(tmp_path)],
                            capture_output=True, timeout=30)
    assert result.returncode == 2 and not result.stderr
    assert 'preflight.json' in str(json.loads(result.stdout)['errors'])
