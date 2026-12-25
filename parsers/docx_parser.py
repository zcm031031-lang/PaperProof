"""DOCX 解析（PDR 5.1、8.4）。

职责：
- 提取段落、章节标题、全文、段落/字符区间映射（``content_text`` / ``outline_json`` / ``para_map_json``）。
- 生成解析覆盖声明（``scan_coverage_json``）：声明已扫描区域与未覆盖区域。
- 识别参考文献章节并抽取候选条目（委托 ``parsers.reference_parser``）。

边界（必须与界面提示一致）：
- 本模块只做本地解析，**不访问数据库、不发起网络请求**。
- python-docx 不能可靠提取文本框、OMML 公式、脚注/尾注、复杂表格、跨栏文本等；
  这些区域一律写入覆盖声明，不得静默宣称"全文扫描完成"。
"""

from __future__ import annotations

import io
import re

from docx import Document
from docx.oxml.ns import qn

from parsers import reference_parser

#: ``content_text`` 上限 2 MB（**UTF-8 字节**）；超限截断并标记（PDR 8.4）。
CONTENT_LIMIT_BYTES = 2 * 1024 * 1024

_HEADING_STYLE = re.compile(r"^(?:Heading|标题)\s*(\d+)", re.IGNORECASE)
_ABSTRACT_PREFIX = re.compile(r"^(?:摘\s*要|abstract)\s*[：:]?\s*", re.IGNORECASE)
_AUTHOR_YEAR_LIKE = re.compile(r"[（(][^（）()]{1,30}?(?:19|20)\d{2}[a-z]?[）)]")

#: PDR 5.1 冻结的 python-docx 技术边界（写入覆盖声明与界面提示）。
PYTHON_DOCX_BOUNDARIES: tuple[str, ...] = (
    "复杂文本框可能无法可靠提取，该区域内容可能缺失",
    "OMML 公式对象可能不在普通文本流中，公式段落可能识别为空",
    "跨栏文本与特殊排版可能丢失顺序，段落顺序可能错乱",
    "图表标题识别依赖文档结构，可能漏识或误识",
    "表格内容与普通段落提取方式不同，单元格顺序不可靠",
    "代码块可能被误识别为普通文本，可能产生误判候选",
    "脚注、尾注与特殊引用格式不保证支持，引用可能漏提",
)


def parse_docx_bytes(data: bytes) -> dict:
    """解析 DOCX 字节流，返回结构化结果与覆盖声明。

    返回字典始终包含 ``ok``。``ok=False`` 时 ``error`` 为可读失败原因，
    调用方必须把失败原因写入 ``documents.parse_message`` 并在页面显式提示。
    """

    if not data:
        return {"ok": False, "error": "DOCX 文件为空，无法解析"}

    try:
        document = Document(io.BytesIO(data))
    except Exception as exc:  # noqa: BLE001 - 用户文件不可信，必须转为可读失败
        return {
            "ok": False,
            "error": f"DOCX 解析失败：{type(exc).__name__}: {exc}",
        }

    try:
        parsed = _parse_document(document)
    except Exception as exc:  # noqa: BLE001 - 结构异常同样显式失败
        return {
            "ok": False,
            "error": f"DOCX 结构读取失败：{type(exc).__name__}: {exc}",
        }

    parsed["ok"] = True
    return parsed


def _parse_document(document) -> dict:
    blocks = _body_blocks(document)
    headers_footers = _headers_footers_non_empty(document)
    footnote_part, endnote_part = _note_parts(document)

    para_map: list[dict] = []
    outline: list[dict] = []
    content_parts: list[str] = []
    table_blocks: list[dict] = []
    offset = 0
    content_bytes = 0
    truncated = False
    section_title: str | None = None

    def _add_text_block(
        *,
        text: str,
        style_name: str | None,
        heading_level: int | None,
        is_heading: bool,
        has_textbox: bool,
        has_math: bool,
        has_footnote: bool,
        has_superscript_number: bool,
        has_author_year_like: bool,
        source: str,
        superscript_tokens: list[dict] | None = None,
    ) -> None:
        nonlocal offset, content_bytes, truncated, section_title

        if is_heading:
            section_title = text or section_title
            outline.append(
                {
                    "index": len(para_map),
                    "title": text,
                    "level": heading_level,
                    "char_start": offset,
                    "char_end": offset + len(text),
                }
            )

        included = False
        char_start: int | None = None
        char_end: int | None = None
        if not truncated:
            # CONTENT_LIMIT_BYTES 是 UTF-8 字节上限，不能用字符数 len(text) 估算。
            separator_bytes = 1 if content_parts else 0
            projected_bytes = content_bytes + separator_bytes + _utf8_len(text)
            if projected_bytes > CONTENT_LIMIT_BYTES:
                truncated = True
            else:
                char_start = offset + 1 if content_parts else 0
                char_end = char_start + len(text)
                content_parts.append(text)
                offset = char_end
                content_bytes = projected_bytes
                included = True

        para_map.append(
            {
                "index": len(para_map),
                "text": text,
                "char_start": char_start,
                "char_end": char_end,
                "style": style_name,
                "is_heading": is_heading,
                "heading_level": heading_level,
                "section_title": section_title,
                "has_textbox": has_textbox,
                "has_math": has_math,
                "has_footnote": has_footnote,
                "has_superscript_number": has_superscript_number,
                "has_author_year_like": has_author_year_like,
                "superscript_tokens": superscript_tokens or [],
                "included_in_content": included,
                "source": source,
            }
        )

    for block in blocks:
        if block["kind"] == "paragraph":
            paragraph = block["paragraph"]
            text = paragraph.text.strip()
            style_name = _style_name(paragraph)
            heading_level = _heading_level(paragraph, style_name)
            _add_text_block(
                text=text,
                style_name=style_name,
                heading_level=heading_level,
                is_heading=heading_level is not None,
                has_textbox=bool(paragraph._p.findall(".//" + qn("w:txbxContent"))),
                has_math=bool(
                    paragraph._p.findall(".//" + qn("m:oMath"))
                    or paragraph._p.findall(".//" + qn("m:oMathPara"))
                ),
                has_footnote=bool(
                    paragraph._p.findall(".//" + qn("w:footnoteReference"))
                    or paragraph._p.findall(".//" + qn("w:endnoteReference"))
                ),
                has_superscript_number=_has_superscript_number(paragraph),
                has_author_year_like=bool(_AUTHOR_YEAR_LIKE.search(text)),
                source="paragraph",
                superscript_tokens=_superscript_tokens(paragraph, text),
            )
            continue

        table = block["table"]
        rows, fully_parsed, unsupported, has_content = _table_rows(table)
        first_index = len(para_map)
        for row in rows:
            _add_text_block(
                text=row["text"],
                style_name=None,
                heading_level=None,
                is_heading=False,
                has_textbox=row["has_textbox"],
                has_math=row["has_math"],
                has_footnote=row["has_footnote"],
                has_superscript_number=False,
                has_author_year_like=bool(_AUTHOR_YEAR_LIKE.search(row["text"])),
                source="table",
            )
        table_blocks.append(
            {
                "first_index": first_index,
                "entry_count": len(para_map) - first_index,
                "fully_parsed": fully_parsed,
                "has_content": has_content,
                "unsupported": unsupported,
            }
        )

    content_text = "\n".join(content_parts)
    # 只有整段纳入的段落才会被追加，且已按 UTF-8 字节数受控；此处不再按字符截断。
    if truncated and len(content_text.encode("utf-8")) > CONTENT_LIMIT_BYTES:
        # 防御：理论上不可达；若发生，按字节边界安全裁剪并保留截断标记。
        content_text = content_text.encode("utf-8")[:CONTENT_LIMIT_BYTES].decode(
            "utf-8", errors="ignore"
        )

    reference_section = reference_parser.detect_reference_section(para_map)
    entries: list[dict] = []
    if reference_section is not None:
        entries = reference_parser.extract_entries(
            para_map, reference_section["paragraph_range"]
        )
        reference_section["entry_count"] = len(entries)

    coverage = _build_coverage(
        para_map=para_map,
        table_blocks=table_blocks,
        headers_footers=headers_footers,
        footnote_part=footnote_part,
        endnote_part=endnote_part,
        truncated=truncated,
        reference_section=reference_section,
        entry_count=len(entries),
    )

    title = _extract_title(para_map)
    abstract = _extract_abstract(para_map)

    return {
        "content_text": content_text,
        "outline": outline,
        "para_map": para_map,
        "scan_coverage": coverage,
        "title_extracted": title,
        "abstract_extracted": abstract,
        "reference_section": reference_section,
        "entries": entries,
        "issues": coverage["issues"],
    }


def _utf8_len(text: str) -> int:
    return len(text.encode("utf-8"))


def _has_superscript_number(paragraph) -> bool:
    """检测上标数字（保留的覆盖信息；引用识别以 ``_superscript_tokens`` 为准）。"""

    try:
        for run in paragraph.runs:
            superscript = run.font.superscript
            if superscript and re.search(r"\d", run.text or ""):
                return True
    except Exception:  # noqa: BLE001 - 字体属性异常不应中断解析
        return False
    return False


def _superscript_tokens(paragraph, text: str) -> list[dict]:
    """提取段落中真正的上标 run 片段，并给出相对 ``para_map["text"]`` 的字符区间。

    - 只依据 ``run.font.superscript``，**不按数字位置推断**；
    - 相邻上标 run（中间没有任何文字）合并为一段，支持一个编号被拆到多个 run；
    - 偏移以 ``text``（即 ``paragraph.text.strip()``）为坐标系，与后续引用解析一致；
    - 无法把 run 文本与段落文本对齐、或区间落在首尾空白内时，不生成位置（宁缺勿错）。
    """

    try:
        runs = list(paragraph.runs)
        raw = "".join((run.text or "") for run in runs)
        superscript_flags = [bool(run.font.superscript) for run in runs]
    except Exception:  # noqa: BLE001 - 字体属性异常时放弃该段上标提取
        return []

    if raw.strip() != text:
        # run 文本无法重组成段落文本（如含制表符/域代码差异），位置不可靠。
        return []

    leading = len(raw) - len(raw.lstrip())
    limit = leading + len(text)

    spans: list[dict] = []
    position = 0
    for run, is_superscript in zip(runs, superscript_flags):
        run_text = run.text or ""
        run_start = position
        position += len(run_text)
        if not is_superscript or not run_text:
            continue
        run_end = position
        if run_end <= leading or run_start >= limit:
            continue
        start = max(run_start, leading) - leading
        end = min(run_end, limit) - leading
        if spans and spans[-1]["end"] == start:
            spans[-1]["end"] = end
            spans[-1]["text"] += text[start:end]
            spans[-1]["run_count"] += 1
        else:
            spans.append(
                {
                    "start": start,
                    "end": end,
                    "text": text[start:end],
                    "run_count": 1,
                }
            )

    return [span for span in spans if span["text"].strip()]


def _style_name(paragraph) -> str | None:
    try:
        return paragraph.style.name if paragraph.style is not None else None
    except Exception:  # noqa: BLE001 - 异常样式定义不应中断整篇解析
        return None


def _heading_level(paragraph, style_name: str | None) -> int | None:
    try:
        outline = paragraph.paragraph_format.outline_level
    except Exception:  # noqa: BLE001
        outline = None

    if outline is not None:
        try:
            return int(outline) + 1
        except (TypeError, ValueError):
            pass

    if style_name:
        match = _HEADING_STYLE.match(style_name)
        if match:
            return int(match.group(1))
        if style_name.strip().lower() in {"title", "标题"}:
            return 1
    return None


def _body_blocks(document) -> list[dict]:
    """按正文顺序返回段落与表格块；表格内容单独扫描。

    ``document.paragraphs`` 与 ``document.tables`` 都只包含 body 直接子节点，
    顺序与 body 遍历一致，因此用两个迭代器即可保持原始顺序。
    """

    blocks: list[dict] = []
    paragraphs = iter(document.paragraphs)
    tables = iter(document.tables)
    for child in document.element.body.iterchildren():
        if child.tag == qn("w:p"):
            blocks.append({"kind": "paragraph", "paragraph": next(paragraphs)})
        elif child.tag == qn("w:tbl"):
            blocks.append({"kind": "table", "table": next(tables)})
    return blocks


def _table_rows(table) -> tuple[list[dict], bool, list[str], bool]:
    """读取表格行文本，并判定是否**完整解析**与是否**确有内容**。

    - 完整解析：所有单元格文本均可读取，且不含嵌套表格、文本框、OMML 公式、脚注引用。
    - 不完整解析：存在上述结构，内容可能缺失，必须写入覆盖声明。
    - 有内容：任一单元格有文本，或存在未支持结构（即使读不出文本）；
      只有真正空表格才返回 ``has_content=False``。
    """

    rows: list[dict] = []
    unsupported: list[str] = []
    fully_parsed = True
    has_content = False

    for row in table.rows:
        cell_texts: list[str] = []
        row_has_textbox = row_has_math = row_has_footnote = False
        previous_element = None
        for cell in row.cells:
            element = cell._tc
            # 横向合并单元格会返回同一个底层元素；只有同一元素才视为重复，
            # 两个内容相同的独立单元格必须各自保留。
            if element is previous_element:
                continue
            previous_element = element
            cell_find = element.findall
            if cell_find(".//" + qn("w:txbxContent")):
                row_has_textbox = True
                _note_unsupported(unsupported, "单元格内含文本框")
                has_content = True
            if cell_find(".//" + qn("m:oMath")) or cell_find(".//" + qn("m:oMathPara")):
                row_has_math = True
                _note_unsupported(unsupported, "单元格内含 OMML 公式")
                has_content = True
            if cell_find(".//" + qn("w:footnoteReference")) or cell_find(
                ".//" + qn("w:endnoteReference")
            ):
                row_has_footnote = True
                _note_unsupported(unsupported, "单元格内含脚注/尾注引用")
                has_content = True
            try:
                if len(cell.tables) > 0:
                    _note_unsupported(unsupported, "单元格内含嵌套表格")
                    has_content = True
            except Exception:  # noqa: BLE001 - 结构异常按未完整解析处理
                _note_unsupported(unsupported, "单元格结构无法读取")
                has_content = True
            text = " ".join((cell.text or "").split())
            if text:
                has_content = True
                cell_texts.append(text)

        if cell_texts:
            rows.append(
                {
                    "text": " ".join(cell_texts),
                    "has_textbox": row_has_textbox,
                    "has_math": row_has_math,
                    "has_footnote": row_has_footnote,
                }
            )

    if unsupported:
        fully_parsed = False
    return rows, fully_parsed, unsupported, has_content


def _note_unsupported(bucket: list[str], message: str) -> None:
    if message not in bucket:
        bucket.append(message)


def _headers_footers_non_empty(document) -> int:
    count = 0
    try:
        for section in document.sections:
            containers = (
                section.header,
                section.footer,
                section.first_page_header,
                section.first_page_footer,
                section.even_page_header,
                section.even_page_footer,
            )
            for container in containers:
                if container is None or container.is_linked_to_previous:
                    continue
                if any(p.text.strip() for p in container.paragraphs):
                    count += 1
    except Exception:  # noqa: BLE001 - 页眉页脚缺失不影响正文解析
        return count
    return count


def _note_parts(document) -> tuple[bool, bool]:
    footnote = endnote = False
    try:
        for rel in document.part.rels.values():
            reltype = rel.reltype or ""
            if reltype.endswith("/footnotes"):
                footnote = True
            elif reltype.endswith("/endnotes"):
                endnote = True
    except Exception:  # noqa: BLE001
        return footnote, endnote
    return footnote, endnote


def _build_coverage(
    *,
    para_map: list[dict],
    table_blocks: list[dict],
    headers_footers: int,
    footnote_part: bool,
    endnote_part: bool,
    truncated: bool,
    reference_section: dict | None,
    entry_count: int,
) -> dict:
    unsupported = {
        "text_boxes": sum(1 for p in para_map if p["has_textbox"]),
        "math_objects": sum(1 for p in para_map if p["has_math"]),
        "footnote_references": sum(1 for p in para_map if p["has_footnote"]),
        "tables": len(table_blocks),
        "tables_fully_parsed": sum(1 for item in table_blocks if item["fully_parsed"]),
        "tables_partially_parsed": sum(1 for item in table_blocks if not item["fully_parsed"]),
        "headers_footers": headers_footers,
        "footnotes_part": 1 if footnote_part else 0,
        "endnotes_part": 1 if endnote_part else 0,
    }

    issues: list[dict] = []
    if truncated:
        issues.append(
            {
                "code": "content_truncated",
                "message": f"正文超过 {CONTENT_LIMIT_BYTES} 字节上限，已截断并标记；截断后的内容不参与章节判定",
            }
        )

    # 全篇未覆盖区域只做声明，不参与章节判定（章节外的页眉页脚、封面表格、
    # 章节外文本框/公式/表格不得把 reference_list_sync 变成 unknown）。
    global_uncovered: list[str] = []
    if unsupported["text_boxes"]:
        global_uncovered.append(f"文本框 {unsupported['text_boxes']} 处")
    if unsupported["math_objects"]:
        global_uncovered.append(f"OMML 公式 {unsupported['math_objects']} 处")
    if unsupported["tables_partially_parsed"]:
        global_uncovered.append(
            f"表格 {unsupported['tables_partially_parsed']} 个未完整解析（嵌套表格/文本框/公式/脚注）"
        )
    if unsupported["headers_footers"]:
        global_uncovered.append(f"页眉/页脚 {unsupported['headers_footers']} 处（未扫描）")
    if footnote_part:
        global_uncovered.append("脚注区域（未扫描）")
    if endnote_part:
        global_uncovered.append("尾注区域（未扫描）")

    section_affecting: list[str] = []
    coverage_sufficient = False
    if reference_section is None:
        issues.append(
            {
                "code": "reference_section_not_found",
                "message": "未识别到参考文献章节标题（支持：参考文献 / 参考书目 / References / Bibliography）",
            }
        )
    else:
        start, end = reference_section["paragraph_range"]
        for paragraph in para_map:
            index = paragraph["index"]
            if index < start or index >= end:
                continue
            label = "表格行" if paragraph.get("source") == "table" else "段落"
            if paragraph["has_textbox"]:
                section_affecting.append(f"{label} {index} 含文本框")
            if paragraph["has_math"]:
                section_affecting.append(f"{label} {index} 含 OMML 公式")
            if paragraph["has_footnote"]:
                section_affecting.append(f"{label} {index} 含脚注/尾注引用")

        for table in table_blocks:
            if not table.get("has_content", table["entry_count"] > 0):
                continue
            if not (start <= table["first_index"] < end):
                continue
            if not table["fully_parsed"]:
                detail = "、".join(table["unsupported"]) or "结构无法完整读取"
                section_affecting.append(
                    f"参考文献区域内表格未完整解析（位置 {table['first_index']}：{detail}）"
                )

        if truncated:
            section_affecting.append("正文被截断，可能未覆盖参考文献区域")
        if entry_count == 0:
            section_affecting.append("已识别章节标题但未抽取到任何条目")

        coverage_sufficient = not section_affecting
        if section_affecting:
            issues.append(
                {
                    "code": "reference_section_coverage_insufficient",
                    "message": "参考文献章节解析覆盖不足：" + "；".join(section_affecting),
                }
            )

    return {
        "declared": True,
        "paragraph_count": len(para_map),
        "scanned_paragraphs": sum(1 for p in para_map if p["included_in_content"]),
        "content_limit_bytes": CONTENT_LIMIT_BYTES,
        "content_truncated": truncated,
        "unsupported": unsupported,
        "table_blocks": table_blocks,
        "global_uncovered": global_uncovered,
        "section_affecting_unsupported": section_affecting,
        "section_coverage_sufficient": coverage_sufficient,
        "reference_section_detected": reference_section is not None,
        "reference_section_range": reference_section["paragraph_range"] if reference_section else None,
        "python_docx_boundaries": list(PYTHON_DOCX_BOUNDARIES),
        "issues": issues,
        "note": "python-docx 无法保证覆盖全部排版结构；未覆盖区域已在上方声明，不得视为全文扫描完成",
    }


def _extract_title(para_map: list[dict]) -> str | None:
    for paragraph in para_map:
        text = paragraph["text"].strip()
        if not text or paragraph["is_heading"]:
            continue
        if _ABSTRACT_PREFIX.match(text):
            continue
        return text[:300]
    for paragraph in para_map:
        if paragraph["text"].strip():
            return paragraph["text"].strip()[:300]
    return None


def _extract_abstract(para_map: list[dict]) -> str | None:
    for index, paragraph in enumerate(para_map):
        text = paragraph["text"].strip()
        match = _ABSTRACT_PREFIX.match(text)
        if not match:
            continue
        remainder = text[match.end():].strip()
        if remainder:
            return remainder[:2000]
        for following in para_map[index + 1:]:
            if following["is_heading"]:
                break
            candidate = following["text"].strip()
            if candidate:
                return candidate[:2000]
        return None
    return None
