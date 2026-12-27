"""Self-study is opt-in, uses the checked pages verbatim and never grants a pass."""
import base64
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys

import pymupdf
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import hosted_practice as practice
import run_hosted_workflow as workflow
from test_hosted_run_evidence import fixed_evidence_pdfs, saved_run


def payload(text):
    return json.loads(re.search(r'<script type="application/json" id="paper">(.*?)</script>', text, re.S)[1])


def test_opt_in_companion_is_bound_to_both_final_pdfs(saved_run, tmp_path):
    state, _ = saved_run
    target = tmp_path / 'final.json'
    result = workflow.finalize(tmp_path / 'run-state.json', target, practice=True)
    assert result['status'] == 'evidence-complete'
    assert set(result['delivery']) == {'question', 'solution'}
    report = result['practice']
    assert report['status'] == 'ready' and report['contains_answers'] is True
    path = Path(report['path'])
    assert path.name == '學測_英文_fixture_自習.html'
    assert hashlib.sha256(path.read_bytes()).hexdigest() == report['sha256']
    data = payload(path.read_text(encoding='utf-8'))
    assert data['id'] == state['exam']['sha256']
    assert len(data['items']) == report['items'] == 4
    assert all(item['key'] is None for item in data['items'])
    for role, pages in data['pages'].items():
        with pymupdf.open(result['delivery'][role]['path']) as pdf:
            assert len(pdf) == len(pages)
            assert data['items'][0][role] == (2 if role == 'question' else 1)
            for page, image in zip(pdf, pages):
                assert pymupdf.Pixmap(base64.b64decode(image)).samples == page.get_pixmap(matrix=pymupdf.Matrix(2, 2)).samples
    assert practice.export_practice(tmp_path, state, result['delivery']) == report
    path.write_bytes(b'preserve earlier work')
    with pytest.raises(ValueError, match='Preserve'):
        practice.export_practice(tmp_path, state, result['delivery'])
    assert path.read_bytes() == b'preserve earlier work'
    Path(result['delivery']['solution']['path']).write_bytes(b'changed')
    with pytest.raises(ValueError, match='changed'):
        practice.export_practice(tmp_path, state, result['delivery'])


def test_no_practice_without_fresh_reviews(saved_run, tmp_path):
    state, _ = saved_run
    path = tmp_path / state['checks']['answers']['path']
    review = workflow.read(path)
    review.update(status='pending', observations='')
    workflow.save(path, review)
    result = workflow.finalize(tmp_path / 'run-state.json', tmp_path / 'report.json', practice=True)
    assert result['status'] == 'pending'
    assert 'practice' not in result and not list(tmp_path.rglob('*.html'))


def test_page_map_covers_shared_material_and_continuations():
    parts = [{'id': 'a', 'page': 3}, {'id': 'a', 'page': 2, 'covers': ['b', 'c']},
             {'id': 'c', 'page': 4}]
    assert practice.page_map({'parts': parts}, 4) == {'a': 2, 'b': 2, 'c': 2}
    with pytest.raises(ValueError, match='page'):
        practice.page_map({'parts': parts}, 3)


def test_only_printed_labels_and_answer_keys_are_exposed():
    exam = {'metadata': {'subject': '數學A'}, 'sections': [{'id': 's', 'title': '混合題'}],
            'questions': [{'id': 'a', 'number': 14, 'section_id': 's', 'answer_label': '(1)', 'subpart_id': '1',
                           'type': 'multiple_choice', 'options': [{'label': f'({i})'} for i in range(1, 6)],
                           'item_spec': {'notes': 'do not share'}},
                          {'id': 'b', 'number': 14, 'section_id': 's', 'answer_label': '(2)', 'subpart_id': '2',
                           'type': 'constructed_response'}],
            'answers': [{'question_id': 'b', 'final_answer': 'manual'}, {'question_id': 'a', 'final_answer': '(2)(4)'}]}
    maps = {'question': {'a': 3, 'b': 3}, 'solution': {'a': 5, 'b': 6}}
    items = practice.practice_items(exam, maps)
    assert items[0] == dict(label='14(1)', section='混合題', question=3, solution=5, options=list('12345'),
                            key=['2', '4'], multi=True)
    assert items[1]['label'] == '14(2)' and items[1]['key'] is None
    assert 'do not share' not in str(items)
    exam['answers'][1]['final_answer'] = '(6)'
    with pytest.raises(ValueError):
        practice.practice_items(exam, maps)


@pytest.mark.parametrize('subject,number,part,answer_label,expected', [
    ('國綜', 32, '2', '32（2）', '32（2）'),
    ('國綜', 32, '2', '(2)', '32(2)'),
    ('國綜', 32, '2', '（2）', '32（2）'),
    ('社會', 44, '1-check', '44（1）', '44（1）'),
    ('社會', 44, '1-check', '44 勾選', '44 勾選'),
    ('社會', 52, '2-reason', '52 說明', '52 說明'),
    ('自然', 38, 'a', '38(a)', '38(a)'),
    ('自然', 38, 'b', ' (b) ', '38(b)'),
    ('國綜', 32, '2', None, '32（2）'),
])
def test_practice_subpart_number_appears_once(subject, number, part, answer_label, expected):
    qid = f'q{number}-{part}'
    question = {'id': qid, 'section_id': 's', 'number': number, 'subpart_id': part, 'answer_label': answer_label}
    exam = {'metadata': {'subject': subject}, 'questions': [question], 'answers': [{'question_id': qid}]}
    maps = {role: {qid: 2} for role in ('question', 'solution')}
    assert practice.practice_items(exam, maps)[0]['label'] == expected


@pytest.mark.parametrize('prompt,answer_label,expected', [
    ('(a) 根據圖形', None, '41（a）'),
    (' （b） 根據數據', '', '41（b）'),
    ('(c) 說明原因', '41(3)', '41(3)'),
    ('(10) 記錄數值', None, '41（10）'),
])
def test_natural_subpart_uses_printed_marker(prompt, answer_label, expected):
    q = dict(id='q41-x', section_id='s', number=41, prompt=prompt, answer_label=answer_label,
             subpart_id='1-check-1')
    exam = {'metadata': {'subject': '自然'}, 'questions': [q], 'answers': [{'question_id': q['id']}]}
    maps = {role: {q['id']: 2} for role in ('question', 'solution')}
    assert practice.practice_items(exam, maps)[0]['label'] == expected


def test_hidden_response_uses_its_own_section_table_but_keeps_its_solution_page():
    questions = [
        dict(id='box', section_id='s', number='44', response_format_table={'rows': [1, 2]}),
        dict(id='why', section_id='s', number=44, suppress_question_display=True),
        dict(id='other', section_id='t', number='44', response_format_table={'rows': [1]}),
        dict(id='printed', section_id='s', number=44),
    ]
    exam = {'metadata': {'subject': '社會'}, 'questions': questions,
            'answers': [{'question_id': q['id']} for q in questions]}
    maps = {'question': dict(box=14, why=13, other=21, printed=15),
            'solution': dict(box=9, why=10, other=12, printed=11)}
    items = practice.practice_items(exam, maps)
    assert [(i['question'], i['solution']) for i in items] == [(14, 9), (14, 10), (21, 12), (15, 11)]


def test_handwritten_and_unnumbered_labels():
    q = {'id': 'q', 'section_id': 's', 'number': 1, 'answer_label': '一、問題（二）'}
    exam = {'metadata': {'subject': '國寫'}, 'questions': [q], 'answers': [{'question_id': 'q'}]}
    maps = {role: {'q': 2} for role in ['question', 'solution']}
    assert practice.practice_items(exam, maps)[0]['label'] == '一、問題（二）'
    exam['metadata']['subject'] = '英文'
    q.update(number=None, answer_label=None, number_display='英文作文')
    assert practice.practice_items(exam, maps)[0]['label'] == '英文作文'


def test_embedded_text_cannot_terminate_the_data_element():
    template = practice.TEMPLATE.read_text(encoding='utf-8')
    assert payload(template) is None
    hostile = {'title': '</ScRIpt><script>alert("bad")</script>&'}
    text = practice.embed(template, hostile)
    assert text.lower().count('</script>') == template.count('</script>')
    assert payload(text) == hostile
    assert 'innerHTML' not in text and 'fetch(' not in text


def test_answer_sheet_logic_in_node():
    node = shutil.which('node')
    if not node:
        pytest.skip('Node is needed for answer sheet logic')
    source = practice.TEMPLATE.read_text(encoding='utf-8')
    logic = re.search(r'<script id="logic">(.*?)</script>', source, re.S)[1]
    tests = r"""
const assert = require("node:assert/strict");
const items = blankItems({size:4, labels:"ABCD"});
assert.deepEqual(parseKey("ａ　b AC -",items), [["A"],["B"],["A","C"],null]);
assert.deepEqual(parseKey("AbCD", items), [["A"],["B"],["C"],["D"]]);
assert.equal(parseKey("",items),null);
for (const input of ["A B C","A A C AE","A B C AA"]) assert.throws(() => parseKey(input,items));
assert.deepEqual(choose(["A"],"B",false),["B"]);
assert.deepEqual(choose(["A"],"A",false),[]);
assert.deepEqual(choose(["A"],"B",true),["A","B"]);
assert.deepEqual(choose(["B","A"],"B",true),["A"]);
assert.equal(evaluateItem(["A","B"],["B","A"]),"right");
assert.equal(evaluateItem(["A"],["A","B"]),"wrong");
assert.equal(evaluateItem([],["A"]),"blank");
assert.equal(evaluateItem("text",null),"manual");
const sections = [{section:"語文",key:["A"]},{section:"語文",key:["C","D"]},{section:"手寫",key:null}];
assert.deepEqual([...sectionTotals(sections,[0,1,2],{1:["D","C"]})], [["語文",{right:1,total:2}]]);
assert.deepEqual([...sectionTotals(sections,[1],{1:["D","C"]})], [["語文",{right:1,total:1}]]);
assert.equal(formatTime(3605000),"01:00:05");
"""
    subprocess.run([node, '-'], input=logic + tests, text=True, encoding='utf-8', check=True)
