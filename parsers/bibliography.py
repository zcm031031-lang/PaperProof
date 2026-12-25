"""参考文献书目字段的保守抽取（PDR 5.2）。

边界：
- 只做**候选字段**抽取，不判断文献是否存在，也不做外部核验；
- 结构不清晰时宁可返回 ``None``，不得用整段文本冒充标题；
- 抽取结果仅写入 ``references`` 既有字段，原始文本始终保留在 ``raw_text``。
"""

from __future__ import annotations

import re

from parsers.normalization import extract_doi, normalize_reference

_YEAR = re.compile(r"(?<!\d)((?:19|20)\d{2})(?!\d)")
_URL = re.compile(r"https?://\S+")
#: 常见的中英文条目分隔：句点 + 空白，或中文句号。
_SEGMENT = re.compile(r"(?:\.\s+|．\s*|。\s*)")
_VENUE_HINTS = ("学报", "期刊", "杂志", "出版社", "出版", "大学", "journal", "press", "review")
_TITLE_MAX = 300
_AUTHOR_MAX = 120


def extract_bibliographic_fields(text: str | None) -> dict:
    """从一条参考文献原文抽取 title / authors / venue / year / doi。

    所有返回值都可能为 ``None``（表示系统未能识别），调用方必须把结果标注为
    “自动推断（未核验）”，不得当作准确元数据。
    """

    normalized = normalize_reference(text)
    body = normalized["body"] or ""
    doi = extract_doi(text) or normalized["doi"]

    year = None
    for match in _YEAR.finditer(body):
        year = int(match.group(1))
    if year is not None:
        body = _YEAR.sub(" ", body)

    cleaned = _URL.sub(" ", body)
    if doi:
        cleaned = re.sub(re.escape(doi), " ", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\bdoi\s*:?\s*", " ", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s{2,}", " ", cleaned).strip(" ,;，；")

    segments = [part.strip(" ,;，；") for part in _SEGMENT.split(cleaned)]
    segments = [part for part in segments if part]

    title = None
    authors = None
    venue = None

    if len(segments) >= 2:
        first = segments[0]
        if _looks_like_authors(first):
            authors = first[:_AUTHOR_MAX]
            title = segments[1][:_TITLE_MAX] or None
            venue = _pick_venue(segments[2:])
        else:
            title = segments[0][:_TITLE_MAX] or None
            venue = _pick_venue(segments[1:])
    elif segments:
        only = segments[0]
        if _looks_like_venue_only(only):
            venue = only[:_TITLE_MAX]
        else:
            title = only[:_TITLE_MAX] or None

    return {
        "title": title,
        "authors": authors,
        "venue": venue,
        "year": year,
        "doi": doi,
    }


def _looks_like_authors(value: str) -> bool:
    """作者段的保守判定：短、无年份、无期刊词、逗号/and 分隔的人名样式。"""

    if not value or len(value) > _AUTHOR_MAX:
        return False
    if _YEAR.search(value) or any(hint in value.lower() for hint in _VENUE_HINTS):
        return False
    if any(char.isdigit() for char in value):
        return False
    return len(value.split()) <= 12


def _looks_like_venue_only(value: str) -> bool:
    lowered = value.lower()
    return any(hint in lowered for hint in _VENUE_HINTS) and len(value) <= _TITLE_MAX


def _pick_venue(segments: list[str]) -> str | None:
    for segment in segments:
        lowered = segment.lower()
        if any(hint in lowered for hint in _VENUE_HINTS):
            return segment[:200]
    return segments[0][:200] if segments else None
