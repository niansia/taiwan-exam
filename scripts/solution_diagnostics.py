"""Editorial prompts about *saved* worked solutions, never an answer validator.

Compare printed evidence only. The report deliberately contains no key, option
text, passage or worked step, and cannot certify that the reasoning is correct.
"""
from __future__ import annotations

from collections import Counter, defaultdict
import re

from answer_key_patterns import choice_key, choice_labels, choice_options, option_text


# Restrict the claim to a final, affirmative selection. "若選(A)", "不可選(B)"
# and option-by-option verdicts can legitimately discuss a distractor.
_CLAIM = re.compile(
    r'(?:^|[。；;！!，,\n])\s*(?:因此|所以|故|由此可知)?\s*'
    r'(?P<verb>應選|選擇|選|答案(?:為|是|選)?)\s*[:：]?\s*'
    r'(?P<key>[A-Za-z0-9()（）,，、\s]+)$')
_SCORE = re.compile(
    r'(?:^|[。；;，,：:\n])\s*(?:本小題|本題)?(?:配分|滿分)\s*[為是:：]?\s*'
    r'(\d+(?:\.\d+)?)\s*分(?!鐘)')
_CHOICE = ('single_choice', 'multiple_choice')


def _text(value):
    if isinstance(value, dict):
        value = value.get('rich')
    if not isinstance(value, str):
        return ''
    # Keep sub/sup, mathematical signs, case and word boundaries significant.
    plain = re.sub(r'</?(?:i|b|u)>', '', value)
    return ' '.join(plain.split()).rstrip('。.!！').strip()


def _steps(answer):
    reasoning = answer.get('reasoning') or []
    blocks = answer.get('explanation_blocks') or []
    if not isinstance(reasoning, list) or not isinstance(blocks, list):
        return []
    content = [_text(step) for step in reasoning]
    for block in blocks:
        if not isinstance(block, dict):
            return []
        content.append(_text(block.get('content')))
    # A partially readable explanation is not evidence for an echo or reuse.
    return content if all(content) else []


def _selection(question, text):
    """Decode just the final printed label set, not a required count from the stem."""
    # A bare numeric result such as "答案為12" may be a value, not options 1 and 2.
    match = _CLAIM.search(text)
    if not match or (match['key'][0].isdigit() and '選' not in match['verb']):
        return None
    probe = dict(question, type='multiple_choice', required_selection_count=None)
    try:
        labels = choice_key(probe, match['key'])
    except ValueError:
        return None
    return frozenset(labels), text[:match.start('key')]


def _choice_echo(question, selected, step):
    claim = _selection(question, step)
    if claim and claim[0] == selected and _CLAIM.fullmatch(step):
        return True
    try:
        if frozenset(choice_key(question, step)) == selected:
            return True
    except ValueError:
        pass
    if len(selected) != 1:
        return False
    label, = selected
    option = choice_options(question)[choice_labels(question).index(label)]
    chosen = _text(option_text(option))
    # A copied option with or without its printed label is still just the key.
    return step == chosen or re.sub(
        rf'^[（(]\s*{re.escape(label)}\s*[）)]\s*[:：]?\s*', '', step) == chosen


def diagnose_solutions(exam: dict) -> dict:
    """Return non-blocking observations for uniquely paired, readable records."""
    questions = exam.get('questions') or []
    by_id = defaultdict(list)
    for a in exam.get('answers') or []:
        if isinstance(a, dict) and isinstance(a.get('question_id'), str):
            by_id[a['question_id']].append(a)
    counts = Counter(q['id'] for q in questions if isinstance(q, dict) and isinstance(q.get('id'), str))
    templates = defaultdict(list)
    checked = 0
    skipped = Counter()
    findings = []

    def note(code, ids, message):
        findings.append({'code': code, 'question_ids': ids, 'message': message})

    for q in questions:
        qid = q.get('id') if isinstance(q, dict) else None
        if not isinstance(qid, str) or not qid or counts[qid] != 1:
            skipped['invalid_or_duplicate_id'] += 1
            continue
        if len(by_id[qid]) != 1:
            skipped['missing_or_duplicate_answer'] += 1
            continue
        answer, = by_id[qid]
        key = answer.get('final_answer')
        steps = _steps(answer)
        if key is None or (isinstance(key, str) and not key.strip()):
            skipped['missing_key'] += 1
            continue
        if not steps:
            skipped['unreadable_steps'] += 1
            continue
        text = '\n'.join(steps)
        # A solution diagram can be the reasoning. Do not infer missing steps
        # or template reuse from its caption or asset token alone.
        visual = answer.get('visual_asset') or '{{asset:' in text
        if q.get('type') in _CHOICE:
            try:
                selected = frozenset(choice_key(q, key))
            except ValueError:
                skipped['invalid_choice_key_or_options'] += 1
                continue  # Structural errors are reported by the existing gate.
            claim = _selection(q, text)
            if claim and claim[0] != selected:
                note('solution_key_conflict', [qid],
                     '詳解最後明列的選項與答案欄不同。請重解並對照印出的選項順序，多選題逐項核對。')
            elif not visual and all(_choice_echo(q, selected, step) for step in steps):
                note('solution_echo', [qid],
                     '詳解只重列答案或所選選項。請指出支持判斷的證據或推導，並說明容易誤選之處。')
            elif claim and not visual:
                # Compare whole explanations rather than repeated sentences or
                # grading notes. Shared passages count as one context.
                group = q.get('group_id') or q.get('group_stimulus')
                unit = ('group', str(group)) if group else ('item', qid)
                templates[claim[1]].append((qid, unit, selected))
        else:
            if not visual and not answer.get('sample_essay') and all(step == _text(key) for step in steps):
                note('solution_echo', [qid], '詳解只重列參考答案。請補上從材料或條件推得答案的步驟。')
            score = q.get('score')
            if (type(score) in (int, float) and score > 0 and
                    any(float(m[1]) != score for m in _SCORE.finditer(text))):
                note('solution_score_conflict', [qid],
                     '詳解明列的滿分或配分與本題分值不一致。請核對小題、整題的計分單位與評分說明。')
        checked += 1

    for records in templates.values():
        if len({unit for _, unit, _ in records}) > 1 and len({key for _, _, key in records}) > 1:
            note('solution_label_swap', [qid for qid, _, _ in records],
                 '不同題組或獨立題的整段詳解只換了末尾選項。請逐題核對材料證據與解題步驟。')
    return {'status': 'advisory', 'checked': checked, 'skipped': dict(skipped),
            'findings': findings}
