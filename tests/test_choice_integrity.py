"""Choice labels and saved answer keys must agree on every path to the final PDFs."""
from copy import deepcopy
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import append_items
from answer_key_patterns import answer_pattern_errors, choice_key, choice_labels
from hosted_run_timing import transition
from hosted_subject_gates import answer_explanation_errors, subject_gate_errors
from run_hosted_workflow import read, save
from validate_exam_release import independent_answer_errors


def question(kind='multiple_choice', labels='ABCDE'):
    return {'id': 'q7', 'section_id': 's', 'number': 7, 'type': kind, 'prompt': '試選出正確的選項。',
            'options': [{'label': l, 'text': str(i)} for i, l in enumerate(labels, 1)]}


def paper(q, key, subject='數學A'):
    return {'metadata': {'subject': subject}, 'questions': [q],
            'answers': [{'question_id': q['id'], 'final_answer': key, 'reasoning': ['依條件逐一代入。']}]}


@pytest.mark.parametrize('key', ['AC', 'A、C', '(A)（C）', '（ A ）, (C)', 'A C', ['A', '（C）']])
def test_choices_are_checked_as_whole_labels_in_all_supported_key_formats(key):
    q = question(labels=['A', '(B)', '（C）', 'D', 'E'])
    q['required_selection_count'] = 2
    original = deepcopy(q)
    assert choice_labels(q) == list('ABCDE')
    assert choice_key(q, key) == ['A', 'C']
    assert q == original


@pytest.mark.parametrize('key', [None, False, [], '', 'A,,B', 'ABZ', 'AB?', 'A A', ['A', '(A)'],
                                 ['A', ''], ['AB'], ['A', None], {'answer': 'AB'}, '(A', 'A、'])
def test_no_silent_dropping_or_double_counting_of_answer_labels(key):
    with pytest.raises(ValueError):
        choice_key(question(), key)


def test_selection_counts_and_unnumbered_constructed_answers():
    q = question('single_choice', '12345')
    assert choice_key(q, 3) == ['3']
    with pytest.raises(ValueError, match='exactly one'):
        choice_key(q, [1, 3])
    q.update(type='multiple_choice', required_selection_count=2)
    for key in [1, '125']:
        with pytest.raises(ValueError, match='required_selection_count'):
            choice_key(q, key)
    assert choice_key(q, '(1)(5)') == ['1', '5']
    assert choice_key(q, ['5', 1]) == ['5', '1']
    q.update(type='constructed_response', number=None)
    assert not answer_explanation_errors(paper(q, {'甲': '答案一', '乙': '答案二'}, '國寫'))


def test_duplicate_labels_blank_or_duplicate_text_and_multiple_answer_records():
    q = question()
    exam = paper(q, 'AB', '國綜')
    q['options'][1]['label'] = '（A）'
    assert any('duplicate printed option label' in e for e in answer_explanation_errors(exam))
    q['options'][1]['label'] = 'B'
    q['options'][0]['text'] = {'rich': 'a  part'}
    q['options'][1]['text'] = ' apart '
    assert answer_explanation_errors(exam) == []
    q['options'][1]['text'] = ' a part '
    q['options'][2]['text'] = '<i>　</i>'
    exam['answers'].append(dict(exam['answers'][0], final_answer='AC'))
    errors = answer_explanation_errors(exam)
    assert any('(A) and (B) have identical text' in e for e in errors)
    assert any('(C) has no printed text' in e for e in errors)
    assert any('exactly one answer record' in e for e in errors)


def test_brackets_and_lists_do_not_hide_mechanical_keys_or_create_false_explanation_errors():
    q = question('single_choice', ['(A)', 'B', 'C', 'D'])
    exam = paper(q, ['A'], '英文')
    exam['answers'][0]['reasoning'] = ['選項（A）符合條件。']
    assert not answer_explanation_errors(exam)
    exam = {'metadata': {'generation_mode': 'full-paper'}, 'questions': [], 'answers': []}
    for i, label in enumerate('ABCDABCDABCD'):
        exam['questions'].append(dict(q, id=str(i), number=i + 1))
        exam['answers'].append({'question_id': str(i), 'final_answer': [f'（{label}）'] if i % 2 else label})
    assert any('period-4 cycle' in e for e in answer_pattern_errors(exam))


@pytest.mark.parametrize('number,labels', [(11, 'ABCD'), (21, 'ABCDEFGHIJ'), (31, 'ABCD'), (34, 'ABCDE')])
def test_legacy_english_passage_only_options_are_checked_against_the_printed_bank(number, labels):
    q = question('single_choice')
    q.pop('options')
    row = ' '.join(f'({label}) word{label}' for label in labels)
    if number == 11:
        row = f'11. {row}\n\n12. (A) a (B) b (C) c (D) d'
    q.update(number=number, suppress_question_display=True, group_stimulus=f'Fill [[{number}]].\n\n{row}')
    exam = paper(q, labels[-1], '英文')
    exam['answers'][0]['reasoning'] = [f'word{labels[-1]} fits the gap.']
    assert choice_labels(q) == list(labels)
    assert not answer_explanation_errors(exam)
    exam['answers'][0]['final_answer'] = 'Z'
    assert any('not a printed option' in e for e in answer_explanation_errors(exam))
    q['suppress_question_display'] = False
    with pytest.raises(ValueError, match='printed options'):
        choice_key(q, 'A')


def test_local_release_checks_choice_keys_independently_of_review_evidence():
    exam = paper(question('single_choice'), ['(A)'])
    # No invented review. Missing review errors remain separate from key validation.
    errors = independent_answer_errors(exam)
    assert any('review' in e for e in errors)
    assert not any('printed option' in e for e in errors)
    exam['questions'][0]['type'] = 'multiple_choice'
    exam['answers'][0]['final_answer'] = 'AZ'
    assert any('not a printed option' in e for e in independent_answer_errors(exam))


def test_batch_and_final_gate_report_the_same_defect_and_replacement_clears_it(tmp_path):
    save(tmp_path / 'preflight.json', {'status': 'ready-for-authoring', 'subject': '數學A', 'paper_id': 'test',
                                      'review_mode': 'single-context', 'require_independent_review': False,
                                      'calibration': {}, 'template_asset_dir': 'templates'})
    transition(tmp_path / 'generation-timing.json', 'test', 'reference_preflight')
    plan = tmp_path / 'paper-plan.json'
    save(plan, {'metadata': {'exam': '學測', 'title': 'Synthetic', 'calibration_level': 'exploratory-uncalibrated'},
                'instructions': [], 'sections': [{'id': 's', 'title': '多選題'}],
                'items': [{'id': 'q7', 'planned_correct_labels': ['1', '4']}]})
    batch = tmp_path / 'batch.json'
    data = paper(question(labels='12345'), '(1)(6)')
    data.pop('metadata')
    save(batch, data)
    report = append_items.append(tmp_path, batch, plan=plan)
    errors = subject_gate_errors(read(tmp_path / 'exam.json'))
    assert report['status'] == 'items-saved-fix-before-next-batch'
    assert any('(1)(6)' in e and e in errors for e in report['subject_gate_pending']['q7'])
    assert 'answer_position_drift' not in report  # Fix the invalid key first.
    data['answers'][0]['final_answer'] = '（4）、(1)'
    save(batch, data)
    report = append_items.append(tmp_path, batch, replace=True)
    assert 'answer_position_drift' not in report
    assert not any(e.startswith('answers:') for e in subject_gate_errors(read(tmp_path / 'exam.json')))
