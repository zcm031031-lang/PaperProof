"""参考文献章节识别与条目提取（PDR 5.1、10.5 第一步）。

识别规则（确定性）：
- 支持标题：``参考文献``、``参考书目``、``References``、``Bibliography``（英文大小写不敏感，
  允许尾部中文/英文冒号与首尾空白）。
- 标题可以是 Word 标题样式段落，也可以是正文中独立成段的精确标题。
- 章节范围：从标题下一段开始；遇到同级或更高级标题即结束。标题无样式级别时，
  遇到任意标题样式段落或常见尾章标题（致谢/附录/后记等）结束。

条目提取规则（确定性）：
- 行首命中 ``[n]`` / ``(n)`` / ``n.`` 的段落开始新条目；
- 无编号段落若上一条目带编号，则视为悬挂缩进续行并入上一条目；
- 其余无编号段落各自成为独立条目。
"""

from __future__ import annotations

import unicodedata

from parsers.normalization import normalize_reference

#: PDR 5.1 明确列出的常见参考文献章节标题。
SUPPORTED_TITLES: tuple[str, ...] = ("参考文献", "参考书目", "references", "bibliography")

#: 标题无样式时用于结束参考文献区域的常见尾章标题。
_TERMINAL_TITLES: tuple[str, ...] = (
    "致谢",
    "后记",
    "附录",
    "作者简介",
    "攻读学位期间",
    "acknowledgements",
    "acknowledgments",
    "appendix",
    "appendices",
)

_TITLE_NORMALIZE_STRIP = " \t\r\n:：.。;；"


def normalize_heading_title(text: str) -> str:
    value = unicodedata.normalize("NFC", text or "")
    value = " ".join(value.split())
    return value.strip(_TITLE_NORMALIZE_STRIP).lower()


def matches_supported_title(text: str) -> bool:
    return normalize_heading_title(text) in SUPPORTED_TITLES


def detect_reference_section(para_map: list[dict]) -> dict | None:
    """在段落映射中定位参考文献章节；无法识别返回 ``None``。"""

    for index, paragraph in enumerate(para_map):
        text = paragraph.get("text", "")
        if not matches_supported_title(text):
            continue
        # 正文里偶然出现"参考文献"四字（如"本文参考文献如下"）不能被当作标题：
        # 只有标题样式段落或短独立段落才接受。
        if not paragraph.get("is_heading") and len(" ".join(text.split())) > 30:
            continue

        heading_level = paragraph.get("heading_level")
        end_index = _find_section_end(para_map, index, heading_level)
        return {
            "detected": True,
            "title": text.strip(),
            "normalized_title": normalize_heading_title(text),
            "heading_paragraph_index": index,
            "heading_level": heading_level,
            "paragraph_range": [index + 1, end_index],
        }
    return None


def _find_section_end(
    para_map: list[dict], heading_index: int, heading_level: int | None
) -> int:
    for index in range(heading_index + 1, len(para_map)):
        paragraph = para_map[index]
        text = paragraph.get("text", "").strip()
        normalized = normalize_heading_title(text)
        if normalized in _TERMINAL_TITLES:
            return index
        if not paragraph.get("is_heading"):
            continue
        level = paragraph.get("heading_level")
        if heading_level is None:
            return index
        if level is not None and level <= heading_level:
            return index
    return len(para_map)


def extract_entries(para_map: list[dict], paragraph_range: list[int]) -> list[dict]:
    """从参考文献区域抽取候选条目（保留原文，另行归一化）。"""

    start, end = paragraph_range
    entries: list[dict] = []
    current: dict | None = None

    for paragraph in para_map[start:end]:
        text = paragraph.get("text", "")
        if not text.strip():
            continue
        normalized = normalize_reference(text)
        has_number = normalized["number"] is not None

        if has_number or current is None or current["number"] is None:
            current = {
                "position": len(entries) + 1,
                "number": normalized["number"],
                "raw_text": text,
                "body": normalized["body"],
                "normalized": normalized["normalized"],
                "doi": normalized["doi"],
                "paragraph_indices": [paragraph.get("index")],
            }
            if normalized["normalized"]:
                entries.append(current)
            else:
                current = None
            continue

        current["raw_text"] = f"{current['raw_text']}\n{text}"
        current["paragraph_indices"].append(paragraph.get("index"))
        merged = normalize_reference(current["raw_text"])
        current["body"] = merged["body"]
        current["normalized"] = merged["normalized"]
        current["doi"] = merged["doi"]

    for position, entry in enumerate(entries, start=1):
        entry["position"] = position
    return entries
