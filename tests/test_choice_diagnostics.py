"""Editorial triage must preserve item content, mathematical notation and key scope."""
from copy import deepcopy
import json
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from choice_diagnostics import diagnose_choices


def item(number, texts, key='A', *, kind='single_choice', **fields):
    return dict(id=f'q{number}', type=kind, number=number, final_answer=key,
                options=[dict(label=l, text=t) for l, t in zip('ABCDEFGHIJ', texts)], **fields)


def exam(rows):
    questions = deepcopy(rows)
    answers = [dict(question_id=q['id'], final_answer=q.pop('final_answer')) for q in questions]
    return dict(questions=questions, answers=answers[::-1])


def codes(rows):
    return [f['code'] for f in diagnose_choices(rows)['findings']]


def test_nonblocking_saved_and_flat_forms_do_not_disclose_content_or_modify_input():
    rows = [item(1, ['匿名命題者的私有文字', {'rich': '<b>✔</b>答案'}, '第三項', '第四項'], ['（B）']),
            item(2, ['0.5', '50%', '1/2', '0.501'], 'AC', kind='multiple_choice')]
    paper = exam(rows)
    original = deepcopy(paper)
    result = diagnose_choices(paper)
    assert result == diagnose_choices(rows)
    assert paper == original
    assert result['status'] == 'advisory' and result['checked'] == 2
    assert codes(paper) == ['answer_mark', 'equivalent_values']
    assert result['findings'][1]['question_ids'] == ['q2']
    rendered = json.dumps(result, ensure_ascii=False)
    assert '私有文字' not in rendered and '0.501' not in rendered and '（B）' not in rendered


@pytest.mark.parametrize('options', [
    ['1/0', '−1/2', '1/2', '50.01%'],
    ['x²', 'x2', {'rich': 'x<sup>2</sup>'}, {'rich': 'x<sub>2</sub>'}],
    ['a part', 'apart', 'A part', 'A Part'],
    ['0.3333333333333333', '1/3', '0.33', '.333'],
])
def test_distinct_notation_is_not_rounded_or_flattened(options):
    assert not codes([item(1, options)])


def test_numeric_equivalence_exempts_format_questions_and_handles_zero():
    row = item(1, ['−0.000', '0％', '1/3', '5/12'])
    assert codes([row]) == ['equivalent_values']
    assert not codes([dict(row, prompt='下列哪個數字的有效位數符合要求？')])
    assert codes([item(2, ['a part', 'a　 part', 'apart', 'A Part'])]) == ['duplicate_option']


def test_incomplete_and_non_choice_inputs_are_skipped_not_misgraded():
    q = item(1, ['a', 'b', 'c', 'd'])
    invalid = [None, dict(q, type='guided_writing'), dict(q, final_answer='Q'),
               dict(q, options=[]), dict(q, options=[{}, {}]), dict(q, id=None)]
    result = diagnose_choices(invalid)
    assert result['checked'] == 0
    assert result['skipped'] == {'non_choice': 2, 'incomplete': 4}
    paper = exam([q])
    paper['answers'] *= 2
    assert diagnose_choices(paper)['skipped'] == {'incomplete': 1}


def test_legacy_and_explicit_banks_and_cloze_do_not_contribute_to_bias():
    bank = ['An unusual adventure.', 'Another surprising event.', 'A new route.', 'Go there.']
    rows = [item(n, bank, group_stimulus='Shared paragraph') for n in range(1, 11)]
    rows += [item(11, bank, section_id='cloze'),
             item(21, bank, suppress_question_display=True),
             item(31, [], suppress_question_display=True, group_stimulus='[[31]]')]
    result = diagnose_choices(rows)
    assert result['skipped'] == {'passage_or_bank': 13}
    assert result['checked'] == 0 and result['findings'] == []


def test_fixed_orders_are_not_treated_as_free_position_or_length_choices():
    rows = [item(n, ['1', '2', '3', '50000'], 'D') for n in range(10)]
    rows += [item(12+n, ['一月', '二月', '三月', '十二月'], 'D', option_order='ascending') for n in range(10)]
    rows += [item(24+n, ['0.1 m', '1 m', '10 m', '100 m'], 'D') for n in range(10)]
    assert not codes(rows)


@pytest.mark.parametrize('offset,signal', [(2, 'longest_key'), (-2, 'shortest_key')])
def test_length_cue_independent_of_balanced_positions_and_ties(offset, signal):
    rows = []
    for n in range(12):
        texts = ['來源甲', '來源乙', '來源丙', '來源丁']
        if n < 8:
            texts[n % 4] = '丙' * (3 + offset)
        rows.append(item(n, texts, 'ABCD'[n % 4]))
    assert not codes(rows[:7])
    assert codes(rows) == [signal]
    finding = diagnose_choices(rows)['findings'][0]
    assert (finding['count'], finding['total']) == (8, 12)
    assert finding['question_ids'] == [f'q{i}' for i in range(8)]
    rows[7]['options'][3]['text'] = '來源丁'
    assert not codes(rows)


def test_single_and_multiple_positions_not_pooled_or_assumed_from_answer_order():
    rows = [item(i, ['紅色', '綠色', '白色', '黑色'], '(B)') for i in range(8)]
    multi = [item(10+i, ['甲色', '乙色', '丙色', '丁色'], 'AB' if i % 2 else ['A', 'C'],
                  kind='multiple_choice') for i in range(8)]
    assert not codes(rows[:4] + multi[:4])
    assert codes(exam(rows + multi)) == ['position_concentration', 'fixed_inclusion']
    multi[0]['final_answer'] = 'CD'
    assert not codes(multi)


def test_reused_distractor_counts_distinct_groups_and_not_correct_uses():
    text = '從事件結束的先後順序直接推測政策的優劣'
    rows = [item(n, [text, f'原因{n}', '變化', '方向'], 'B', group_id='g1' if n < 4 else f'g{n}')
            for n in range(1, 6)]
    assert codes(rows) == ['reused_distractor']
    assert diagnose_choices(rows)['findings'][0]['question_ids'] == ['q1', 'q4', 'q5']
    rows[4]['final_answer'] = 'A'
    assert not codes(rows)


def test_absolute_language_must_distinguish_every_distractor():
    row = item(1, ['通常如此', '必然如此', '一律如此', '完全無關'])
    assert codes([row]) == ['absolute_distractors']
    assert not codes([dict(row, final_answer='C')])
    assert not codes([item(1, ['Usually', 'always', 'every time', 'overall'])])
