"""Conservative, text-layer-only GSAT booklet boundaries for aggregate analysis.

All returned page numbers are physical PDF pages, starting at 1. Never infer
the end of a booklet from the number of PDF pages or a publisher's convention.
No source text, path, or document metadata belongs in the result.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any

import pymupdf


_NUMBER = re.compile(r"第([0-9]{1,3})頁共([0-9]{1,3})頁")
_QUESTION = re.compile(r"第[壹一1]部分|選擇題|單選題|選擇\(填\)題|第一題|第1題")
_SOLUTION = re.compile(
    r"詳解|解答|解析(?!度)|參考答案|標準答案|答案表|答案一覽|答案速查|評分原則|評分標準"
    r"|答案(?=[:0-9A-E]|$)"
)
_APPENDIX = re.compile(r"^(?:參考公式|常用公式|數學公式表|附錄|參考數值表|元素週期表)")
_FOOTER = re.compile(
    r"請記得在答題卷簽名欄位以正楷簽全名|本頁空白|空白頁|版權所有[.、,]?翻印必究"
)
_SUBJECT = re.compile(r"數學[AB]?考科|(?:自然|社會|英文)考科|國語文(?:綜合|寫作)能力測驗")
_EDITION = re.compile(r"^\d{3}-\d學測")


def _compact(page: pymupdf.Page) -> str:
    return re.sub(r"[\s\u200b\ufeff]+", "", unicodedata.normalize("NFKC", page.get_text()))


def _payload(text: str) -> str:
    # Some print runs number even blank backing sheets as e.g. 15 of 14.
    return _EDITION.sub("", _FOOTER.sub("", _SUBJECT.sub("", _NUMBER.sub("", text))))


def detect_mock_pages(doc: pymupdf.Document, *, combined: bool) -> dict[str, Any]:
    """Return a complete, contiguous body or abstain with a review reason.

    Require the printed question sequence and the opening section. A separate
    answer marker is necessary for combined files, even with printed totals.
    An image-only or inconsistent page invalidates the whole measurement.
    """
    result: dict[str, Any] = {
        "status": "needs_review", "body_pages": [], "page_count": len(doc),
        "declared_pages": None, "appendix_pages": [], "solution_start": None,
    }

    def review(reason: str, page: int | None = None) -> dict[str, Any]:
        return {**result, "reason": reason, "review_page": page}

    if doc.needs_pass:
        return review("文件受密碼保護")
    if not len(doc):
        return review("空文件")
    # Check only the first two pages for an opening. Do not search past an
    # unreadable booklet and accidentally start at page 1 of a solution key.
    for start in range(min(2, len(doc))):
        first = _compact(doc[start])
        if not first:
            return review("封面或題本起頁無可辨識文字層", start + 1)
        number = _NUMBER.search(first[:72])
        if number:
            break
        if _SOLUTION.search(first[:80]) or not re.search("作答注意事項|作答方式|考試時間|試題本|封面", first):
            return review("無法辨識封面或題本起頁", start + 1)
    else:
        return review("找不到題本印刷頁碼")

    total = int(number[2])
    result["declared_pages"] = total
    if int(number[1]) != 1 or total < 1 or total + start > len(doc):
        return review("印刷起頁或總頁數不符", start + 1)
    if not _QUESTION.search(first[:160]):
        return review("無法確認首個作答部分", start + 1)

    body = []
    for offset in range(total):
        physical = start + offset + 1
        text = first if not offset else _compact(doc[physical - 1])
        numbers = _NUMBER.findall(text[:72])
        if len(numbers) != 1 or tuple(map(int, numbers[0])) != (offset + 1, total):
            return review("內頁文字層缺漏或印刷頁碼不連續", physical)
        if _SOLUTION.search(text[:80]):
            return review("題本頁碼範圍內出現詳解或解答標題", physical)
        payload = _payload(text)
        if _APPENDIX.match(payload):
            result["appendix_pages"].append(physical)
            continue
        if result["appendix_pages"]:
            return review("附錄後又出現內頁", physical)
        if len(payload) < 12 or payload.count("\ufffd") * 10 > len(payload):
            return review("內頁空白或文字層不足", physical)
        if offset == total - 1 and "數學" in first[:72] and re.search(
            "一元二次方程式|首項為|公式解|參考數值", text[:100]
        ):
            return review("末頁疑為公式表，標題無法辨識", physical)
        body.append(physical)
    if not body:
        return review("未找到題本正文")

    for index in range(start + total, len(doc)):
        text = _compact(doc[index])
        if _SOLUTION.search(text[:96]):
            result["solution_start"] = index + 1
            break
        payload = _payload(text)
        if _APPENDIX.match(payload):
            result["appendix_pages"].append(index + 1)
            continue
        if not payload:
            continue
        return review("題本後有無法分類的頁面", index + 1)
    if combined and result["solution_start"] is None:
        return review("合併卷缺少可辨識的解答分界")

    return {
        **result, "status": "ok", "body_pages": body,
        "reason": "題本起頁、連續印刷頁碼及解答分界已辨識" if result["solution_start"]
        else "題本起頁與連續印刷頁碼已辨識",
    }
