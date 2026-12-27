from copy import deepcopy
from html.parser import HTMLParser
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from gsat_review_html import render_reports


def report():
    return dict(subject='國綜', paper_id='C116', timing=dict(
        duration_minutes=90, total_minutes=92.5, reserve_minutes=-2.5, shared_minutes=0,
        sections=[dict(id='節一', minutes=92.5, items=40)]),
        layout=dict(pages=[2, 4], occupied_pct=[0, 73.5], median_pct=36.75),
        reference=dict(years=[112, 113], papers=4, pages=40,
                       annual_median_range_pct=[31, 42], typical_pct=36, body_pages_range=[9, 11]),
        findings=[dict(code='cue', question_ids=['q3', 'q8'], message='重算選項。')],
        choice_checks=30, solution_checks=40)


def test_report_preserves_page_numbers_zero_negative_time_and_notes():
    data = report()
    original = deepcopy(data)
    html = render_reports([data])
    assert data == original
    for snippet in ['第 2 頁', '第 4 頁', 'width:0%', '73.5%', '36.75%', '31%–42%', '9–11',
                    '共讀時間 0 分', '超 2.5', '節一（40 項）92.5 分', 'q3、q8', '重算選項。',
                    '未經試測', '掃描差異', '判定難度']:
        assert snippet in html
    assert '第 3 頁' not in html and '驗證通過' not in html


def test_seven_subjects_and_missing_data():
    reports = [dict(subject=s, layout=None, timing=dict(total_minutes=None), findings=[])
               for s in ('國綜', '國寫', '英文', '數學A', '數學B', '社會', '自然')]
    html = render_reports(reports)
    assert html.count('<article ') == 7
    for i in range(1, 8):
        assert html.count(f'id="s{i}"') == html.count(f'href="#s{i}"') == 1
    assert '尚無正文' in html and '人工核對' in html and 'None' not in html
    assert '@media print' in html and 'name="viewport"' in html


def test_report_does_not_expose_unrelated_data_or_allow_active_content():
    data = report()
    bad = '<img src=x onerror="X"> & <script>'
    data.update(subject=bad, paper_id=bad, prompt='DO_NOT_RENDER', final_answer='DO_NOT_RENDER')
    data['timing']['sections'][0].update(id=bad, minutes=bad)
    data['layout'].update(pages=[bad, 8], occupied_pct=[bad, float('inf')])
    data['findings'][0].update(code='DO_NOT_RENDER', question_ids=[bad], message=bad)
    html = render_reports([data])
    assert 'DO_NOT_RENDER' not in html and html.count('&lt;img') >= 5
    assert 'default-src \'none\'' in html and 'width:inf' not in html

    class Inspector(HTMLParser):
        def handle_starttag(self, tag, attrs):
            assert tag not in ('img', 'script', 'iframe', 'link', 'object')
            for key, value in attrs:
                assert not key.startswith('on')
                if key in ('href', 'src'):
                    assert value.startswith('#')

    Inspector().feed(html)
