#!/usr/bin/env python3
"""Resolve printed choices and reject answer keys that are visibly mechanical.

A hosted English paper keyed its vocabulary 1-4-3-2-1-4-3-2-1-4, its cloze
D-A-C-B-A-D-C-B-A-D, its completion bank A through J in order, its discourse
A-B-C-D and every reading group 3-2-1-4. Official keys carry no such order: a
candidate who notices the pattern answers without reading. These checks run on
the final printed label order, on every surface, for every subject.
"""
from __future__ import annotations

from collections import Counter
import re

MIN_POPULATION_MULTIPLE = 2   # a population needs 2 x label-count answers before counts are judged
MONOTONE_RUN = 5              # A,B,C,D,E or 5,4,3,2,1 in a row (a shared option bank)
CYCLE_REPEATS = 3
NO_REPEAT_SUSPECT = 16        # P(no adjacent repeat in 16 random 4-option answers) is about 1.3%


def _label(value):
    """Compare the labels as printed, irrespective of the optional surrounding brackets."""
    if type(value) not in (int, str):
        raise ValueError('each option label must be a string or integer')
    label = str(value).strip()
    if label.startswith(('(', '（')) and label.endswith((')', '）')):
        label = label[1:-1].strip()
    if not label or re.search(r'[()（）,，、;；\s]', label):
        raise ValueError(f'empty or malformed option label {value!r}')
    return label


def choice_options(question):
    """Read explicit options or a legacy English bank printed only in the passage."""
    options = question.get('options')
    number = question.get('number')
    if (options or question.get('type') != 'single_choice' or not question.get('suppress_question_display')
            or type(number) is not int or not 11 <= number <= 34):
        return options or []
    stimulus = question.get('group_stimulus')
    if not isinstance(stimulus, str) or f'[[{number}]]' not in stimulus:
        return []
    # 綜合測驗 prints one numbered row per gap. 文意選填 and 篇章結構 print
    # a single bank after the entire passage. Never infer labels from the key.
    if number <= 20:
        match = re.search(rf'(?m)^[ \t]*{number}\.[ \t]*(\(A\).*)$', stimulus)
    else:
        match = re.search(r'(?ms)^[ \t]*(\(A\).*)$', stimulus)
    if not match:
        return []
    parts = re.split(r'\(([A-Z])\)', match.group(1))
    labels = ''.join(parts[1::2])
    allowed = ('ABCD',) if number <= 20 else ('ABCDEFGHIJ',) if number <= 30 else ('ABCD', 'ABCDE')
    if labels not in allowed:
        return []
    return [{'label': label, 'text': text.strip()} for label, text in zip(labels, parts[2::2])]


def choice_labels(question):
    """Return the distinct, unbracketed labels in printed order."""
    options = choice_options(question)
    if not isinstance(options, list) or len(options) < 2 or any(not isinstance(o, dict) for o in options):
        raise ValueError('a choice item requires at least two printed options')
    labels = [_label(o.get('label')) for o in options]
    if len(set(labels)) != len(labels):
        raise ValueError(f'duplicate printed option label in {labels}')
    return labels


def option_text(option):
    text = option.get('text') if isinstance(option, dict) else None
    return text['rich'] if isinstance(text, dict) and set(text) == {'rich'} else text


def option_text_errors(labels, options):
    """Compare repeated spaces without conflating "a part" and "apart" or erasing exponents."""
    seen = {}
    for label, option in zip(labels, options):
        text = option_text(option)
        text = ' '.join(text.split()) if isinstance(text, str) else ''
        if not re.sub(r'</?(?:i|b|sub|sup|u)>', '', text).strip():
            yield f'option ({label}) has no printed text'
        elif text in seen:
            yield f'duplicate options ({seen[text]}) and ({label}) have identical text'
        else:
            seen[text] = label


def choice_key(question, value):
    """Decode the entire answer without dropping unknown labels or counting one label twice.

    Lists and integers represent individual labels. A string can also contain
    separated labels, adjacent brackets, or a compact key such as AC.
    """
    kind = question.get('type')
    if kind not in ('single_choice', 'multiple_choice'):
        raise ValueError('choice keys apply only to single_choice and multiple_choice')
    labels = choice_labels(question)
    if isinstance(value, str):
        key = value.strip()
        if kind == 'multiple_choice' and all(len(label) == 1 for label in labels) and key.isalnum():
            parts = list(key)
        else:
            key = re.sub(r'[(（]\s*([^\s()（）]+)\s*[)）]', r'(\1)', key)
            parts = re.split(r'\s*[,，、;；]\s*|\s+|(?<=\))(?=\()', key)
    else:
        parts = value if isinstance(value, list) else [value]
    selected = [_label(part) for part in parts]
    if not selected or any(label not in labels for label in selected):
        raise ValueError(f'{kind.replace("_", "-")} key {value!r} is not a printed option label or list of labels '
                         f'({", ".join(labels)})')
    if len(set(selected)) != len(selected):
        raise ValueError(f'key {value!r} repeats an option label')
    if kind == 'single_choice' and len(selected) != 1:
        raise ValueError('a single-choice key must contain exactly one label')
    count = question.get('required_selection_count')
    if count is not None and (type(count) is not int or len(selected) != count):
        raise ValueError(f'required_selection_count {count!r} cue disagrees with verified key {value!r}')
    return selected


def _single_choice_populations(exam):
    answers = {a.get('question_id'): a for a in exam.get('answers') or [] if isinstance(a, dict)}
    populations = {}
    for question in exam.get('questions') or []:
        if not isinstance(question, dict) or question.get('type') != 'single_choice':
            continue
        try:
            labels = tuple(choice_labels(question))
            answer, = choice_key(question, (answers.get(question.get('id')) or {}).get('final_answer'))
        except ValueError:  # Reported per item by the answer validator.
            continue
        populations.setdefault(labels, []).append((question.get('number'), answer, question))
    return populations


def _monotone_run(sequence, labels, length):
    """First window of `length` answers that steps +1 or -1 through the labels."""
    order = {label: i for i, label in enumerate(labels)}
    for start in range(0, len(sequence) - length + 1):
        window = [order[a] for a in sequence[start:start + length]]
        steps = {b - a for a, b in zip(window, window[1:])}
        if steps == {1} or steps == {-1}:
            return start
    return None


def _group_key(question):
    stimulus = question.get('group_stimulus')
    if isinstance(stimulus, str) and stimulus.strip():
        return ('stimulus', stimulus.strip()[:200])
    return None


def sequence_errors(sequence, labels, stage='final'):
    """Balance, runs and cycles of one label population, in printed order.

    The paper plan (check_paper_plan.py) runs the same test on the planned key: a hosted
    社會 plan with a four-item cycle over 29-43 passed its plan check, which looked only
    for periods 2 and 3, and was caught after all 65 items were written.
    """
    errors = []
    if len(sequence) >= MIN_POPULATION_MULTIPLE * len(labels):
        counts = Counter(sequence)
        values = [counts[label] for label in labels]
        if min(values) == 0 or max(values) - min(values) > 1:
            errors.append(f'{stage} single-choice answer positions are not near-even for {labels}: {dict(counts)}')
        run = 1
        for previous, current in zip(sequence, sequence[1:]):
            run = run + 1 if current == previous else 1
            if run >= 4:
                errors.append(f'{stage} single-choice answer key contains four identical positions in succession')
                break
        for period in range(2, 5):
            # Two full repeats plus a partial third already give the pattern
            # away: the paper's vocabulary key 1-4-3-2-1-4-3-2-1-4 has ten items.
            needed = 2 * period + 2  # p=2 needs three repeats; p=4 needs two and a half
            longest, stretch = 0, period
            for i in range(period, len(sequence)):
                stretch = stretch + 1 if sequence[i] == sequence[i - period] else period
                longest = max(longest, stretch)
            if longest >= needed:
                errors.append(f'{stage} single-choice answer key contains a mechanical period-{period} cycle over {longest} items')
                break
        if len(sequence) >= NO_REPEAT_SUSPECT and all(a != b for a, b in zip(sequence, sequence[1:])):
            errors.append(f'{len(sequence)} consecutive single-choice answers never repeat a position: a rotated '
                          'key, not a random one (official keys repeat neighbours regularly)')
    return errors


def answer_pattern_errors(exam, *, require_full=True):
    metadata = exam.get('metadata') or {}
    if require_full and metadata.get('generation_mode') != 'full-paper':
        return []
    errors = []
    for labels, rows in _single_choice_populations(exam).items():
        sequence = [answer for _, answer, _ in rows]
        errors.extend(sequence_errors(sequence, labels))
        if len(sequence) >= MONOTONE_RUN:
            start = _monotone_run(sequence, labels, MONOTONE_RUN)
            if start is not None:
                first = rows[start][0]
                errors.append(f'answer key runs through the labels in order from Q{first} '
                              f'({", ".join(sequence[start:start + MONOTONE_RUN])}): a candidate can answer by the pattern')
        # A bank shared by many gaps (文意選填 A-J, 篇章結構 A-E): its answers must not
        # be the bank in order, and every option is used at most as often as the form allows.
        if len(labels) >= 5 and len(sequence) >= len(labels) - 1:
            order = {label: i for i, label in enumerate(labels)}
            indices = [order[a] for a in sequence]
            if indices == sorted(indices) or indices == sorted(indices, reverse=True):
                errors.append(f'the {len(labels)}-option bank is keyed in label order ({", ".join(sequence)}); shuffle the bank')
        # Groups sharing one stimulus must not repeat one another's answer sequence.
        groups = {}
        for number, answer, question in rows:
            key = _group_key(question)
            if key:
                groups.setdefault(key, []).append(answer)
        seen = {}
        for key, group_sequence in groups.items():
            if len(group_sequence) >= 3:
                signature = tuple(group_sequence)
                if signature in seen:
                    errors.append(f'two item groups share the same answer sequence {"-".join(signature)}; reorder options in one of them')
                    break
                seen[signature] = key
    return errors
