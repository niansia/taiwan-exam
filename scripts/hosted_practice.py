"""Optional self-study companion for finalized booklets. Never a paper renderer or a grading authority."""
from __future__ import annotations

import base64
import hashlib
import json
from pathlib import Path
import re
from tempfile import NamedTemporaryFile

import pymupdf

from answer_key_patterns import choice_key, choice_labels

TEMPLATE = Path(__file__).resolve().parents[1] / 'templates' / 'practice.html'
SLOT = '<script type="application/json" id="paper">null</script>'


def checked_file(root, ref):
    path = (root / ref['path']).resolve()
    if not path.is_relative_to(root):
        raise ValueError('Practice input outside this run')
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != ref['sha256']:
        raise ValueError('Practice input has changed: ' + path.name)
    return data


def page_map(review, count):
    """Retain the first actual PDF page for each item, including groups and continuations."""
    pages = {}
    for part in review['parts']:
        number = part['page']
        if type(number) is not int or not 1 <= number <= count:
            raise ValueError('Invalid booklet page number')
        for key in [part['id'], *part.get('covers', [])]:
            pages[key] = min(number, pages.get(key, number))
    return pages


def practice_items(exam, maps):
    """Allowlist student-visible data. Never copy audit notes, source paths or hidden hints."""
    sections = {s['id']: s['title'] for s in exam.get('sections', [])}
    answers = {a['question_id']: a for a in exam['answers']}
    if not exam['questions'] or len(answers) != len(exam['answers']):
        raise ValueError('Expected one answer per practice item')
    # A printed response table can contain multiple scored rows. A hidden row
    # can be covered by an earlier group introduction on another page.
    tables = {(q['section_id'], str(q['number'])): q['id'] for q in exam['questions']
              if q.get('response_format_table') and q.get('number') is not None
              and not q.get('suppress_question_display')}
    items = []
    for question in exam['questions']:
        qid = question['id']
        answer = answers.pop(qid)
        number = question.get('number')
        label = question.get('answer_label') or question.get('number_display')
        if number is not None and exam['metadata']['subject'] != '國寫':
            label = str(number)
            if question.get('subpart_id'):
                part = str(question.get('answer_label') or '').strip()
                if not part and exam['metadata']['subject'] == '自然':
                    # Slot ids can describe the task instead of the printed subpart.
                    mark = re.match(r'^\s*[(（]\s*([a-zA-Z]|[0-9]+)\s*[)）]', question.get('prompt') or '')
                    if mark:
                        part = f"（{mark.group(1)}）"
                part = part or f"（{question['subpart_id']}）"
                # Printed labels include 32（2）, 38(a) and 44 勾選.
                label = part if re.match(rf'{re.escape(label)}(?=$|\s|[(（])', part) else label + part
        if not label:
            raise ValueError('Missing printed label for ' + qid)
        printed = qid
        if question.get('suppress_question_display'):
            printed = tables.get((question['section_id'], str(number)), qid)
        item = {'label': str(label), 'section': sections.get(question['section_id'], ''),
                'question': maps['question'][printed], 'solution': maps['solution'][qid],
                'options': [], 'key': None, 'multi': False}
        if question.get('type') in ('single_choice', 'multiple_choice'):
            item.update(options=choice_labels(question), multi=question['type'] == 'multiple_choice',
                        key=choice_key(question, answer['final_answer']))
        items.append(item)
    if answers:
        raise ValueError('Unexpected answers in practice data')
    return items


def embed(template, payload):
    # JSON is read as data. Even a literal HTML end tag in a title must stay in that data element.
    if template.count(SLOT) != 1:
        raise ValueError('Unexpected practice template')
    raw = json.dumps(payload, ensure_ascii=False, separators=(',', ':'), allow_nan=False)
    escaped = raw.replace('&', r'\u0026').replace('<', r'\u003c').replace('>', r'\u003e')
    return template.replace(SLOT, SLOT.replace('null', escaped))


def export_practice(root, state, delivery):
    """Called only after finalize has passed the evidence gate and delivered both PDFs."""
    root = Path(root).resolve()
    exam = json.loads(checked_file(root, state['exam']))
    maps, pages = {}, {}
    for role in ('question', 'solution'):
        bundle = state['pdfs'][role]
        if delivery[role]['checked_pdf'] != bundle['file']:
            raise ValueError('Booklet does not match the checked run')
        review = json.loads(checked_file(root, bundle['item_review']))
        if review['pdf_sha256'] != bundle['file']['sha256']:
            raise ValueError('Stale booklet page references')
        # Show the complete saved pages, including figures and math. Do not re-typeset exam content.
        with pymupdf.open(stream=checked_file(root, delivery[role]), filetype='pdf') as doc:
            maps[role] = page_map(review, len(doc))
            pages[role] = []
            for page in doc:
                pix = page.get_pixmap(matrix=pymupdf.Matrix(2, 2), alpha=False)
                pages[role].append(base64.b64encode(pix.tobytes('png')).decode('ascii'))
    metadata = exam['metadata']
    payload = {'title': f"{metadata.get('exam', '學測')} {metadata['subject']} · {state['paper_id']}",
               'id': state['exam']['sha256'], 'items': practice_items(exam, maps), 'pages': pages}
    from learning_studio import paper_axes, paper_bridge
    payload['axes'] = paper_axes(exam)
    content = embed(paper_bridge(TEMPLATE.read_text(encoding='utf-8')), payload).encode('utf-8')
    source = Path(delivery['question']['path'])
    target = source.with_name(source.stem.rsplit('_', 1)[0] + '_自習.html')
    if target.parent.resolve() != root / 'delivery' or target.is_symlink():
        raise ValueError('Invalid practice destination')
    if target.exists() and target.read_bytes() != content:
        raise ValueError('Preserve the previous practice file before replacing it: ' + target.name)
    if not target.exists():
        handle = NamedTemporaryFile(dir=target.parent, delete=False)
        temp = Path(handle.name)
        try:
            with handle:
                handle.write(content)
            temp.replace(target)
        finally:
            temp.unlink(missing_ok=True)
    return {'status': 'ready', 'path': str(target), 'bytes': len(content),
            'sha256': hashlib.sha256(content).hexdigest(), 'items': len(payload['items']),
            'contains_answers': True, 'purpose': 'private-self-study'}
