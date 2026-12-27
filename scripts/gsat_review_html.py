"""Offline teacher report. Render only editorial fields, never exam source objects."""
from html import escape
from math import isfinite


_HEAD = """<!doctype html>
<html lang="zh-Hant-TW"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>學測命題複核表</title>
<style>
*{box-sizing:border-box}
body{color:#1c3335;background:#faf9f5;margin:auto;padding:36px 5%;max-width:1100px;
font:16px/1.65 "Microsoft JhengHei","PingFang TC",sans-serif;font-variant-numeric:tabular-nums;overflow-wrap:anywhere}
h1,h2{font-family:"Noto Serif TC","PMingLiU",serif;line-height:1.25;letter-spacing:.04em;margin:12px 0}
h1{font-size:clamp(29px,5vw,46px)}
header,article{border-top:3px solid;padding-top:12px}
header b,h3{color:#09635f}
article{margin-top:42px;border-color:#09635f;scroll-margin-top:16px}
article header{display:flex;align-items:baseline;flex-wrap:wrap;gap:8px 18px;border:0;padding:0}
header b{letter-spacing:.08em}
h2{font-size:30px;margin:0 auto 0 0}
i{font:italic 24px Georgia,serif;color:#a64120}
strong{color:#a13b1b}
p,small{color:#4e6162;margin:8px 0;font-size:14px}
table{width:100%;border-collapse:collapse;margin:22px 0;background:#fff}
tr{border-bottom:1px solid #cbd6d1}
th,td{text-align:right;padding:10px}
thead{background:#144946;color:#fff;font-size:14px}
th:first-child{text-align:left}
a{color:#09635f;text-underline-offset:4px}
a:hover,a:focus{color:#a13b1b}
h3{font-size:17px;border-top:1px solid #bccbc7;margin:18px 0 8px;padding-top:10px}
ul{list-style:none;padding:0;margin:8px 0}
li{padding:6px 0}
li b{display:block;color:#a13b1b;font-size:14px}
ol{display:grid;grid-template-columns:repeat(auto-fit,minmax(68px,1fr));gap:5px;list-style:none;padding:0;margin:10px 0}
ol li{text-align:center;background:#e9f0eb;font-size:14px;line-height:1.5}
ol small{display:block;margin:0;font-size:12px}
span{display:block;border-bottom:4px solid #137a70;margin-top:5px}
@media(max-width:600px){body{padding:22px 4%;font-size:15px}th,td{padding:8px 3px}table,thead{font-size:13px}
table{table-layout:fixed}article header{gap:6px 12px}h2{font-size:25px}}
@page{margin:16mm}
@media print{body{padding:0;background:white;font-size:11pt}thead{color:#1c3335;background:white}
body:has(article+article) article{break-before:page;margin-top:0}article h3{margin:12px 0 4px}article p{line-height:1.5}header,h3{break-after:avoid}li,tr,ol{break-inside:avoid}
a{color:inherit;text-decoration:none}article a{display:none}article{margin-top:18px}}
</style><body><header id="top"><b>TAIWAN EXAM　／　教師用</b><h1>學測命題複核表</h1>
<p>點科目查看分節用時與待複核題號。時間以分鐘計，屬命題估計，未經試測。</p></header>
<table aria-label="各科概覽"><thead><tr><th>科目</th><th>限時</th><th>預估</th><th>餘時</th><th>佔格率<br>中位數</th><th>提醒</th></tr></thead><tbody>"""


def _text(value):
    return escape(str(value)) if value is not None else '—'


def _num(value, suffix=''):
    if type(value) not in (int, float) or not isfinite(value):
        return '—'
    return f'{value:g}{suffix}'


def _range(values, suffix=''):
    return '–'.join(_num(v, suffix) for v in values) if values else '—'


def _layout(layout, reference):
    body = '<h3>正文佔格率</h3>'
    cells = []
    for page, pct in zip(layout.get('pages') or [], layout.get('occupied_pct') or []):
        width = max(0, min(100, pct)) if _num(pct) != '—' else 0
        cells.append(f'<li><small>第 {_num(page)} 頁</small>{_num(pct, "%")}<span style="width:{width:g}%"></span></li>')
    body += '<ol>' + ''.join(cells) + '</ol>' if cells else '<p>尚無正文頁面資料。</p>'
    if reference:
        years = '、'.join(_num(y) for y in reference.get('years', []))
        body += (f'<p>參考模考　{years} 學年度，共 {_num(reference.get("papers"))} 卷、'
                 f'{_num(reference.get("pages"))} 頁。每卷正文 {_range(reference.get("body_pages_range"))} 頁。'
                 f'各年佔格率中位數範圍 {_range(reference.get("annual_median_range_pct"), "%")}，'
                 f'代表值 {_num(reference.get("typical_pct"), "%")}。</p>')
    return body


def render_reports(reports: list[dict]) -> str:
    rows, details = [], []
    for i, report in enumerate(reports, 1):
        subject = _text(report.get('subject'))
        timing = report.get('timing') or {}
        layout = report.get('layout') or {}
        findings = report.get('findings') or []
        reserve = timing.get('reserve_minutes')
        remaining = _num(reserve)
        if remaining != '—' and reserve < 0:
            remaining = f'<strong>超 {_num(-reserve)}</strong>'
        elif remaining != '—' and any(f.get('code') == 'little_reserve' for f in findings):
            remaining = f'<strong>{remaining}</strong>'
        rows.append(f'<tr><th scope="row"><a href="#s{i}">{subject}</a></th>'
                    f'<td>{_num(timing.get("duration_minutes"))}</td><td>{_num(timing.get("total_minutes"))}</td>'
                    f'<td>{remaining}</td><td>{_num(layout.get("median_pct"), "%")}</td><td>{len(findings)}</td></tr>')
        details.append(f'<article id="s{i}"><header><i>{i:02d}</i><h2>{subject}</h2>'
                       f'<small>{_text(report.get("paper_id"))}</small><a href="#top">回概覽</a></header>'
                       f'<h3>分節預估用時</h3>')
        sections = [f'{_text(s.get("label") or s.get("id"))}（{_num(s.get("items"))} 項）{_num(s.get("minutes"))} 分'
                    for s in timing.get('sections') or []]
        if timing.get('shared_minutes') is not None:
            sections.append(f'共讀時間 {_num(timing["shared_minutes"])} 分')
        details.append('　／　'.join(sections) or '尚無分節資料。')
        groups = report.get("groups") or {}
        if groups.get("count"):
            line = f'共辨識 {_num(groups["count"])} 組連續共用材料，其中 {_num(groups["mixed"])} 組含多種作答形式。'
            longest = groups.get("longest")
            if longest:
                line += (f'預估作答最久的一組為 {_text(longest["question_ids"][0])} 至 '
                         f'{_text(longest["question_ids"][-1])}，合計 {_num(longest["minutes"])} 分鐘，另計共讀。')
            details.append(f'<h3>題組與翻頁</h3><p>{line}</p>')
            spans = groups.get("cross_page", [])
            if spans:
                parts = [f'{_text(g["question_ids"][0])} 至 {_text(g["question_ids"][-1])}（正文第 '
                         + '、'.join(_num(n) for n in g["pages"]) + ' 頁）' for g in spans]
                details.append('<p>請核對跨頁的題組是否能方便回查材料。' + '、'.join(parts) + '</p>')
        if report.get('focus'):
            details.append(f'<p>{_text(report["focus"])}</p>')
        details.append(_layout(layout, report.get('reference')))
        details.append(f'<h3>待複核事項 · {len(findings)}</h3>'
                       f'<p>選項檢查 {_num(report.get("choice_checks"))} 項　詳解檢查 {_num(report.get("solution_checks"))} 項</p>')
        if findings:
            details.append('<ul>')
            for finding in findings:
                ids = '、'.join(_text(q) for q in finding.get('question_ids') or [])
                details.append(f'<li><b>{ids or "全卷"}</b>{_text(finding.get("message"))}</li>')
            details.append('</ul>')
        else:
            details.append('<p>目前無自動提醒，仍請人工核對題意與解法。</p>')
        details.append('</article>')
    return (_HEAD + ''.join(rows) + '</tbody></table>'
            '<p>佔格率是正文區域中含文字或圖形的格子比例，會受掃描差異影響，無法據此判定難度。破折號表示缺少資料。</p>'
            + ''.join(details) + '</body></html>')
