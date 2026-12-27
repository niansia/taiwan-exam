"""自然 and 社會 share the check for unnumbered printed illustrations."""
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from validate_natural_layout_contract import figure_label_errors


def errors(prompt, **fields):
    return figure_label_errors({'questions': [dict(number=1, prompt=prompt, **fields)]})


def test_compound_nouns_are_not_visual_references():
    assert not errors('由表皮移到葉肉', group_stimulus='由表層往下觀察。',
                      options=[{'text': '由表面積估計散熱量'}, {'text': '由表現型判斷'}])
    assert not errors('到校內看圖書館的展覽，也翻看圖鑑。')


@pytest.mark.parametrize('text, pointer', [
    ('由表可知，哪一組的變化最大？', '由表'),
    ('由表皮移到葉肉，再由表中數據判讀。', '由表'),
    ('請看圖，指出箭頭方向。', '看圖'),
    ('結果如表所示。', '如表'),
    ('見照片中的標記。', '見照片'),
])
def test_real_pointers_still_need_labels(text, pointer):
    assert any(f'「{pointer}」 names no figure' in e for e in errors(text))


def test_only_a_label_of_the_same_kind_covers_a_short_reference():
    assert not errors('看圖判斷方向。由表比較數值。', group_stimulus='結果如圖 1 及表２。')
    result = errors('看圖判斷方向，再由表比較數值。', group_stimulus='結果如圖1。')
    assert len(result) == 1 and '「由表」 names no figure' in result[0]


def test_option_number_cannot_complete_a_missing_table_label():
    result = errors('記錄結果如表', options=[{'text': '2公尺'}])
    assert any('「如表」 names no figure' in e for e in result)
