"""Only verifiable, non-blocking observations should reach the editor."""
from copy import deepcopy
import json
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from solution_diagnostics import diagnose_solutions


def choice(qid='q1', key='A', reasoning='選(A)。', *, labels='ABCD', kind='single_choice'):
    options = [{'label': label, 'text': '選項內容' + label} for label in labels]
    return ({'id': qid, 'type': kind, 'options': options, 'score': 3},
            {'question_id': qid, 'final_answer': key, 'reasoning': [reasoning]})


def response(reasoning, score=4):
    return ({'id': 'part-1', 'type': 'constructed_response', 'score': score},
            {'question_id': 'part-1', 'final_answer': '參考作答', 'reasoning': [reasoning]})


def report(*items):
    # IDs, not positional order, should pair up the two lists.
    exam = {'questions': [q for q, _ in items], 'answers': [a for _, a in reversed(items)]}
    original = deepcopy(exam)
    result = diagnose_solutions(exam)
    assert exam == original
    assert result['status'] == 'advisory'
    assert result['checked'] + sum(result['skipped'].values()) == len(items)
    return result


def findings(*items):
    return [(f['code'], f['question_ids']) for f in report(*items)['findings']]


@pytest.mark.parametrize('text', [
    '（A）', '答案為（A）。', '選項內容A', '（A）選項內容A。',
    {'rich': '<b>(A)</b> 選項內容A。'},
])
def test_repeating_label_or_option_without_reasoning(text):
    assert findings(choice(reasoning=text)) == [('solution_echo', ['q1'])]


def test_other_printed_steps_and_visual_reasoning_are_preserved():
    q, a = choice()
    a['explanation_blocks'] = [{'title': '依據', 'content': '圖中橫軸由左至右遞減。'}]
    assert not findings((q, a))
    a['reasoning'] = []
    a['explanation_blocks'][0]['content'] = '（A）'
    assert findings((q, a)) == [('solution_echo', ['q1'])]
    a['visual_asset'] = {'path': 'derivation.png'}
    assert not findings((q, a))
    q['options'][0]['text'] = {'rich': '2<sup>3</sup>'}
    assert not findings((q, dict(a, visual_asset=None, reasoning=['23'], explanation_blocks=[])))


def test_exact_multiselect_claim_respects_order_fullwidth_and_count():
    q, a = choice(key=['A', 'C'], kind='multiple_choice', reasoning='代入可驗，故選（C）(A)。')
    q['required_selection_count'] = 2
    assert not findings((q, a))
    for text in ['代入可驗，故選(A)(B)。', '因此選(A)。', '答案：ABD。']:
        assert findings((q, dict(a, reasoning=[text]))) == [('solution_key_conflict', ['q1'])]
    q, a = choice(key='13', labels='12345', kind='multiple_choice', reasoning='選(1)、(4)。')
    assert findings((q, a)) == [('solution_key_conflict', ['q1'])]
    assert not findings((q, dict(a, reasoning=['原式為十二，答案為12。'])))


@pytest.mark.parametrize('text', [
    '體積需乘高度，不可選(B)。', '若選(C)，就會漏算。', '答案為(B)是常見誤判。',
    '（B）錯，代入題設即不成立。', '作者寫道「選(B)」。', '故選(A)，不選(B)。',
])
def test_distractor_and_quoted_answer_are_not_affirmative_claims(text):
    assert not findings(choice(reasoning=text))


def test_entire_reason_only_changes_label_across_unrelated_items():
    first = choice('q1', 'A', '不應外洩的解釋，故選(A)。')
    second = choice('q2', 'D', '不應外洩的解釋，故選(D)。')
    other = choice('q3', 'B', '不應外洩的解釋，末句說明條件已改變，故選(B)。')
    assert findings(first, second, other) == [('solution_label_swap', ['q1', 'q2'])]
    rendered = json.dumps(report(first, second, other), ensure_ascii=False)
    assert all(x not in rendered for x in ['不應外洩', '選項內容', '(A)', '(D)'])
    for q, _ in [first, second]:
        q['group_id'] = 'same-passage'
    assert not findings(first, second)


def test_repeated_conclusions_do_not_hide_different_group_evidence():
    first = choice('q1', 'A', '甲組的分母比去年小，故選(A)。')
    second = choice('q2', 'B', '乙組的分母比去年大，故選(B)。')
    first[0]['group_id'] = 'first'
    second[0]['group_id'] = 'second'
    assert not findings(first, second)


def test_rubric_uses_explicit_full_points_not_sum_of_alternatives():
    assert findings(response('本小題滿分為 5 分。')) == [('solution_score_conflict', ['part-1'])]
    assert not findings(response('本題配分4分。兩點得4分，僅一點得2分，皆無得0分。'))
    assert not findings(response('每題滿分4分。每個錯誤扣0.5分，接受意義相同的譯文。'))
    assert not findings(response('可列為高段，若能提出具體例證更佳。', score=21))
    assert findings(response('參考作答。')) == [('solution_echo', ['part-1'])]
    q, a = response('參考作答。')
    a['sample_essay'] = 'A sample essay.'
    assert not findings((q, a))


def test_unusable_pairs_count_as_skipped_and_cannot_generate_advice():
    q, a = choice()
    for questions, answers, reason in [
        ([q], [], 'missing_or_duplicate_answer'),
        ([q], [a, a], 'missing_or_duplicate_answer'),
        ([q, q], [a], 'invalid_or_duplicate_id'),
        ([{}], [a], 'invalid_or_duplicate_id'),
        ([q], [dict(a, final_answer='AA')], 'invalid_choice_key_or_options'),
        ([q], [dict(a, final_answer=None)], 'missing_key'),
        ([q], [dict(a, reasoning=[])], 'unreadable_steps'),
        ([q], [dict(a, explanation_blocks=[{'unsupported': True}])], 'unreadable_steps'),
    ]:
        assert diagnose_solutions({'questions': questions, 'answers': answers}) == {
            'status': 'advisory', 'checked': 0, 'skipped': {reason: len(questions)}, 'findings': []}
