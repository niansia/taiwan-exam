"""Editorial signals from saved choices. No scoring, rejection or automatic reordering.

Use the same key decoder as the release gate. Invalid or incomplete items are
left to that gate. Reports are for editors, never the student or blind reviewer.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from fractions import Fraction
import re
import unicodedata

if __package__:
    from .answer_key_patterns import choice_key, choice_labels, option_text
else:
    from answer_key_patterns import choice_key, choice_labels, option_text


_MARK = re.compile(
    r'^[✓✔✅]|[✓✔✅]\ufe0f?$|^(?:正解|正確答案|答案|answer)\s*[:：]|'
    r'[（(【\[]\s*(?:正解|正確答案|答案|correct(?: answer)?)\s*[）)】\]]$', re.I)
_ABSOLUTE = re.compile(
    r'一律|唯一|必然|必定|只能|所有|永遠|完全|絕不|毫無|'
    r'\b(?:always|never|only|all|none|impossible|every|entirely|solely)\b', re.I)
_NUMBER = re.compile(r'([+−-]?(?:[0-9]{1,24}(?:\.[0-9]{1,24}|/[0-9]{1,24})?|\.[0-9]{1,24}))([%％]?)')
_FORMAT_QUESTION = re.compile(r'有效[數位]|精確度|精度|最簡|約分|小數位|表示法|significant figures?', re.I)
_ORDINAL = re.compile(r'[甲乙丙丁戊己庚辛壬癸A-Za-z①-⑳]|[+−-]?[0-9]+(?:[./][0-9]+)?\s*[A-Za-z℃°\u4e00-\u9fff]{1,4}')
_TAGS = re.compile(r'</?(?:i|b|sub|sup|u)>')


def _number(text):
    """Only unambiguous bare rational values. Never round or evaluate a formula."""
    m = _NUMBER.fullmatch(text)
    if m:
        try:
            return Fraction(m[1].replace('−', '-')) / (100 if m[2] else 1)
        except ZeroDivisionError:
            pass
    return None


def _pairs(items, skipped):
    if isinstance(items, dict):
        by_id = defaultdict(list)
        for answer in items.get('answers') or []:
            if isinstance(answer, dict) and isinstance(answer.get('question_id'), str):
                by_id[answer['question_id']].append(answer.get('final_answer'))
        questions = items.get('questions') or []
    else:
        by_id = None
        questions = items
    for q in questions:
        if not isinstance(q, dict) or q.get('type') not in ('single_choice', 'multiple_choice'):
            skipped['non_choice'] += 1
            continue
        if q.get('suppress_question_display') or q.get('section_id') == 'cloze':
            skipped['passage_or_bank'] += 1
            continue
        qid = q.get('id')
        if not isinstance(qid, str) or not qid.strip():
            skipped['incomplete'] += 1
            continue
        keys = by_id.get(qid, []) if by_id is not None else [q.get('final_answer')]
        try:
            key, = keys
            labels = tuple(choice_labels(q))
            selected = set(choice_key(q, key))
        except ValueError:
            skipped['incomplete'] += 1
            continue
        texts = [option_text(opt) for opt in q['options']]
        if not all(isinstance(t, str) and _TAGS.sub('', t).strip() for t in texts):
            skipped['incomplete'] += 1
            continue
        # NFC preserves superscripts, subscripts, case and mathematical symbols.
        texts = tuple(' '.join(unicodedata.normalize('NFC', t).split()) for t in texts)
        yield q, labels, selected, texts


def diagnose_choices(items: dict | list[dict]) -> dict:
    """Accept exam.json or flat questions containing id/options/final_answer.

    Thresholds are conservative review prompts, not calibrated GSAT limits.
    No raw passages, option texts, answer keys or filenames are included.
    """
    findings = []
    skipped = Counter()
    rows = list(_pairs(items, skipped))
    populations = defaultdict(list)
    repeated = defaultdict(dict)

    def group(q):
        return q.get('group_id') or q.get('group_stimulus') or None

    def bank(q, texts):
        return str(group(q)), tuple(sorted(texts))

    banks = Counter(bank(q, texts) for q, _, _, texts in rows if group(q))

    def flag(code, ids, message, **metrics):
        findings.append(dict(code=code, question_ids=ids, message=message, **metrics))

    checked = 0
    for q, labels, selected, texts in rows:
        if group(q) and banks[bank(q, texts)] > 1:
            skipped['passage_or_bank'] += 1
            continue
        checked += 1
        qid = q['id']
        plain = [_TAGS.sub('', t).strip() for t in texts]
        if any(_MARK.search(t) for t in plain):
            flag('answer_mark', [qid], '檢查選項是否殘留勾號或正解註記，並核對題本校樣。')

        # Do not erase sub/sup tags or coerce case when comparing options.
        numbers = [_number(t) for t in texts]
        values = [n for n in numbers if n is not None]
        if len(set(texts)) < len(texts):
            flag('duplicate_option', [qid], '選項文字重複。請核對重複處是否漏植條件或符號。')
        elif len(set(values)) < len(values) and not _FORMAT_QUESTION.search(str(q.get('prompt', ''))):
            flag('equivalent_values', [qid], '不同寫法代表相同數值。若未考表示法或精度，請重算並確認可選答案。')

        # Ordered numbers and labels may be constrained by a figure or timeline.
        # Local checks above still apply, but no inference from position or length.
        if (len(labels) < 3 or len(labels) > 6 or q.get('fixed_order')
                or q.get('option_order') in ('fixed', 'ascending', 'descending')
                or all(n is not None or _ORDINAL.fullmatch(t) for n, t in zip(numbers, texts))):
            continue
        lengths = [len(re.sub(r'\s', '', t)) for t in plain]
        wrong = [t for label, t in zip(labels, plain) if label not in selected]
        if (len(wrong) >= 3 and all(_ABSOLUTE.search(t) for t in wrong)
                and not any(_ABSOLUTE.search(t) for label, t in zip(labels, plain) if label in selected)):
            flag('absolute_distractors', [qid], '所有干擾項都用絕對語氣，正答卻沒有。檢查能否只憑語氣猜題，逐項找出概念錯誤。')
        for label, raw, length in zip(labels, texts, lengths):
            if label not in selected and length >= 12:
                # A repeated distractor in one shared reading counts only once.
                repeated[raw].setdefault(str(group(q) or qid), qid)
        populations[q['type'], labels].append((qid, selected, lengths))

    for ids in repeated.values():
        if len(ids) >= 3:
            flag('reused_distractor', list(ids.values()), '不同題目反覆使用同一句干擾項。請改用各題特有的誤讀或錯誤推論。')

    for (kind, labels), cohort in populations.items():
        n = len(cohort)
        if n < 8:
            continue
        counts = Counter(label for _, selected, _ in cohort for label in selected)
        ids = [qid for qid, _, _ in cohort]
        if kind == 'multiple_choice':
            if any(counts[label] in (0, n) for label in labels):
                flag('fixed_inclusion', ids, '有多選位置從未或每次都入選。先確認排列限制，僅在順序可調時重排並重核詳解。', total=n)
            continue
        if 3 * max(counts.values()) >= 2 * n:
            flag('position_concentration', ids, '單選正答集中在同一位置。先核答案及排列限制，避免用機械輪替修正。',
                 count=max(counts.values()), total=n)
        for fn, code, name in ((max, 'longest_key', '最長'), (min, 'shortest_key', '最短')):
            matches = []
            for qid, selected, lengths in cohort:
                extreme = fn(lengths)
                if lengths.count(extreme) == 1 and labels[lengths.index(extreme)] in selected:
                    matches.append(qid)
            if 3 * len(matches) >= 2 * n:
                flag(code, matches, f'單選正答常是唯一{name}的選項。比較各項的條件、語法和具體程度，勿為等長而硬添字。',
                     count=len(matches), total=n)

    return {'status': 'advisory', 'checked': checked, 'skipped': dict(skipped), 'findings': findings,
            'note': '僅供命題者複核，不影響交付判定。未提示的題目仍需驗算正答及檢查干擾項。'}
