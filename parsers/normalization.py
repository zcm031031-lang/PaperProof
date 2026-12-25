"""参考文献条目的确定性归一化（PDR 10.5 第二步）。

边界与实现说明（详见 ``docs/decisions/ADR-013-phase2-p0-docx-and-reference-list-sync.md``）：

1. PDR 10.5 第 1 步写作"Unicode NFC 归一化"，样例为"全角括号 → 半角"。
   事实上 NFC 不做全角到半角映射（那是 NFKC 的行为）。本模块**保留 NFC**，
   并在第 5 步"标点处理"中显式做全角/半角标点映射，以达到 PDR 声明的效果，
   避免用 NFKC 改动 ①→1 这类有意义的字符。
2. 字段级比较只用于展示差异，**不用于身份配对**；配对只使用 ``normalized`` 全文。
3. 不删除作者分隔符、年份括号等语义标点。
"""

from __future__ import annotations

import re
import unicodedata

#: 全角/中文标点 → 半角标点。仅映射标点与全角空格，不改动字母、数字。
PUNCTUATION_MAP: dict[str, str] = {
    "\uff0c": ",",   # ，
    "\u3002": ".",   # 。
    "\uff1b": ";",   # ；
    "\uff1a": ":",   # ：
    "\uff08": "(",   # （
    "\uff09": ")",   # ）
    "\uff3b": "[",   # ［
    "\uff3d": "]",   # ］
    "\uff5b": "{",   # ｛
    "\uff5d": "}",   # ｝
    "\u3001": ",",   # 、
    "\u201c": '"',   # “
    "\u201d": '"',   # ”
    "\u2018": "'",   # ‘
    "\u2019": "'",   # ’
    "\u300a": "<",   # 《
    "\u300b": ">",   # 》
    "\u3008": "<",   # 〈
    "\u3009": ">",   # 〉
    "\uff0e": ".",   # ．
    "\uff01": "!",   # ！
    "\uff1f": "?",   # ？
    "\uff5e": "~",   # ～
    "\uff0d": "-",   # －
    "\u2014": "-",   # —
    "\u2013": "-",   # –
    "\u3000": " ",   # 全角空格
}

_NUMBER_PREFIX_PATTERNS = (
    re.compile(r"^[\[［]\s*(\d{1,4})\s*[\]］]\s*"),
    re.compile(r"^[\(（]\s*(\d{1,4})\s*[\)）]\s*"),
    re.compile(r"^(\d{1,4})\s*[.．]\s*"),
)

_DOI_PATTERN = re.compile(r"10\.\d{4,9}/[^\s\"'<>]+", re.IGNORECASE)
_DOI_URL_PREFIX = re.compile(
    r"(?i)\b(?:https?://(?:dx\.)?doi\.org/|doi\s*[:：]\s*)"
)

#: 句末终止标点：映射后统一按半角处理。
_TERMINAL_PUNCT = re.compile(r"[.;!?]+$")

_WHITESPACE = re.compile(r"\s+")


def strip_number_prefix(text: str) -> tuple[int | None, str]:
    """剥离行首 ``[n]`` / ``(n)`` / ``n.`` 编号前缀。

    返回 ``(编号, 去前缀文本)``；无前缀时编号为 ``None``。
    全角括号与全角句点在前缀识别阶段即被接受（PDR 10.5 第 4 步样例）。
    """

    for pattern in _NUMBER_PREFIX_PATTERNS:
        match = pattern.match(text)
        if match:
            return int(match.group(1)), text[match.end():]
    return None, text


def normalize_text(text: str | None) -> str:
    """按 PDR 10.5 步骤 1–6 归一化整条文献文本（不剥离编号）。

    编号剥离由 :func:`normalize_reference` 单独完成，因为编号需要单独记录。
    """

    if text is None:
        return ""

    # 1. Unicode NFC（保留；全角标点在步骤 5 显式映射）
    value = unicodedata.normalize("NFC", text)
    # 3. 换行替换为单空格（先于空白折叠，与 PDR 步骤 2/3 合并实现）
    value = value.replace("\r\n", "\n").replace("\r", "\n").replace("\n", " ")
    # 2. 去首尾空白，连续空白折叠为单空格
    value = _WHITESPACE.sub(" ", value).strip()

    # 5. 标点统一（含全角括号 → 半角）
    value = "".join(PUNCTUATION_MAP.get(char, char) for char in value)
    value = _WHITESPACE.sub(" ", value).strip()

    # 6. DOI 规范化：去 URL / doi: 前缀、小写、去尾部标点
    value = _DOI_URL_PREFIX.sub("", value)
    value = _normalize_doi_occurrences(value)

    # 5（续）. 去除句末终止标点；保留作者分隔符与年份括号
    value = _TERMINAL_PUNCT.sub("", value).strip()
    return value


def _normalize_doi_occurrences(value: str) -> str:
    def _replace(match: re.Match[str]) -> str:
        doi = match.group(0).rstrip(".,;:")
        return doi.lower()

    return _DOI_PATTERN.sub(_replace, value)


def extract_doi(text: str | None) -> str | None:
    """从文本中提取规范化 DOI（小写、去前缀、去尾部标点）。"""

    if not text:
        return None
    value = unicodedata.normalize("NFC", text)
    value = value.replace("\r\n", "\n").replace("\n", " ")
    value = _DOI_URL_PREFIX.sub("", value)
    match = _DOI_PATTERN.search(value)
    if match is None:
        return None
    doi = match.group(0).rstrip(".,;:").lower()
    return doi or None


def normalize_reference(text: str | None) -> dict:
    """归一化一条参考文献，返回编号、正文、整条归一化文本与 DOI。

    返回字段：
    - ``raw_text``：原始文本（未改动）
    - ``number``：行首编号（无则 ``None``）
    - ``body``：剥离编号后的归一化正文
    - ``normalized``：参与整条精确比较的归一化全文（编号已剥离）
    - ``doi``：规范化 DOI
    """

    raw = text or ""
    prepared = unicodedata.normalize("NFC", raw)
    prepared = prepared.replace("\r\n", "\n").replace("\r", "\n").replace("\n", " ")
    prepared = _WHITESPACE.sub(" ", prepared).strip()

    number, remainder = strip_number_prefix(prepared)
    body = normalize_text(remainder)
    return {
        "raw_text": raw,
        "number": number,
        "body": body,
        "normalized": body,
        "doi": extract_doi(body),
    }
