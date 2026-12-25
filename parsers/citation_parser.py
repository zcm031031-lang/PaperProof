"""正文引用标记提取与编号匹配（PDR 5.3、10.1、10.2）。

边界：
1. 只识别 ASCII 方括号数字引用：``[1]``、``[1,2]``、``[1, 2, 3]``、``[1-3]``、
   ``[1,3-5]`` 及中文逗号分隔。作者—年份、上标、脚注/尾注一律不在本模块能力内，
   由调用方在覆盖声明与页面中如实披露。
2. 每个“出现”单独记录位置；组合引用拆成多条引用关系，但共享原始组合文本与位置。
3. 解析异常必须带段落序号、字符区间与原始片段，不得静默丢弃。
4. 匹配只允许“引用编号 → 有效参考文献 seq_no”的确定性规则，禁止相似度兜底。
5. 本模块为纯函数：不读数据库、不写文件、不访问 Streamlit。
"""

from __future__ import annotations

import re

import config

#: 与 PDR 5.3 一致：区间跨度按包含的编号数量计。
MAX_RANGE_SPAN = config.CITATION_MAX_RANGE_SPAN

#: 年份型方括号的工程保护范围（非学术标准，待确认）。
YEAR_LIKE_MIN = 1900
YEAR_LIKE_MAX = 2100

_GROUP = re.compile(r"\[([^\[\]\n]*)\]")
_NUMBER = re.compile(r"^\d+$")
_RANGE = re.compile(r"^(\d+)\s*-\s*(\d+)$")
_TOC_DOT_LEADER = re.compile(r"\.{3,}\s*\d+\s*$")
_PAGE_ONLY = re.compile(r"^\s*(?:第?\s*\d+\s*页|[-\s]*\d+[-\s]*)\s*$")

REASON_LABELS = {
    "ambiguous_year_like": "疑似年份，未按编号引用处理",
    "invalid_range": "区间起点大于终点",
    "incomplete_token": "引用不完整",
    "range_too_large": "区间跨度超过上限",
    "illegal_number": "非法编号",
    "invalid_token": "无法识别的引用片段",
}

UNSUPPORTED_NOTES = (
    "仅识别 ASCII 方括号数字引用与上标数字引用；作者—年份制、脚注/尾注引用不在支持范围",
    "非方括号、非上标或非数字内容不会被当作引用；如论文使用其他格式，请人工确认",
)

UNSUPPORTED_SIGNAL_LABELS = {
    "superscript_number": "上标数字（无法可靠识别，未计入引用）",
    "author_year_like": "疑似作者—年份",
}

#: 上标片段无法转成引用时的原因文案（保守策略：只留信号，不生成 occurrence）。
SUPERSCRIPT_SIGNAL_LABELS = {
    "invalid_position": "上标位置无法准确确定，未生成引用",
    "superscript_no_digits": "上标内容不含数字，未作为引用",
    "superscript_after_digit": "上标紧跟数字（如 10²），可能是指数或单位，未作为引用",
}

UNCITED_CONCLUSION_LABELS = {
    "cited": "已被正文引用",
    "confirmed_uncited": "确定未被正文引用",
    "explained_exempt": "学生已说明用途，不生成",
    "candidate_body_coverage": "正文覆盖不足，候选",
    "candidate_numbering": "编号不可靠，候选",
    "candidate_mapping": "存在无法映射引用，候选",
    "candidate_unsupported_format": "存在未支持引用格式，候选",
    "candidate_no_recognizable_citation": "无可识别数字引用，候选",
    "candidate_parse_uncertain": "引用解析不确定，候选",
    "invalid_reference": "参考文献条目无效，无法评估",
}


def parse_citations(
    para_map: list[dict],
    *,
    reference_section_range: list[int] | None = None,
    max_range_span: int | None = None,
) -> dict:
    """从段落映射提取正文引用出现与解析异常。

    ``reference_section_range`` 为 ``[start, end)``，该范围内的段落不参与正文引用扫描。
    """

    span_limit = MAX_RANGE_SPAN if max_range_span is None else int(max_range_span)
    section_start, section_end = (
        reference_section_range if reference_section_range else (None, None)
    )

    occurrences: list[dict] = []
    issues: list[dict] = []
    superscript_signals: list[dict] = []
    excluded: dict[str, int] = {}
    scanned = 0
    seen: set[tuple] = set()

    for paragraph in para_map:
        index = paragraph.get("index")
        text = paragraph.get("text") or ""
        if section_start is not None and section_start <= index < section_end:
            excluded["reference_section"] = excluded.get("reference_section", 0) + 1
            continue
        if not text.strip():
            continue
        if _TOC_DOT_LEADER.search(text) or _PAGE_ONLY.match(text):
            excluded["toc_or_page_number"] = excluded.get("toc_or_page_number", 0) + 1
            continue

        scanned += 1
        consumed: list[tuple[int, int]] = []
        for match in _GROUP.finditer(text):
            consumed.append((match.start(), match.end()))
            group = _parse_group(
                text=match.group(1),
                raw_token=match.group(0),
                char_start=match.start(),
                char_end=match.end(),
                paragraph=paragraph,
                span_limit=span_limit,
            )
            if group is None:
                continue
            for item in group["items"]:
                key = (index, match.start(), match.end(), item["ref_number"])
                if key in seen:
                    continue
                seen.add(key)
                occurrences.append(
                    {
                        "paragraph_index": index,
                        "char_start": match.start(),
                        "char_end": match.end(),
                        "raw_token": match.group(0),
                        "item_index": item["item_index"],
                        "item_count": len(group["items"]),
                        "ref_number": item["ref_number"],
                        "pattern_kind": group["pattern_kind"],
                        "section_title": paragraph.get("section_title"),
                        "source": paragraph.get("source", "paragraph"),
                    }
                )
            issues.extend(group["issues"])

        # 上标数字引用：位置由 DOCX 解析阶段给出，这里只做识别与统一 occurrence 转换。
        superscript_occurrences, signals = _superscript_occurrences(
            paragraph=paragraph,
            consumed=consumed,
            span_limit=span_limit,
            seen=seen,
        )
        occurrences.extend(superscript_occurrences)
        superscript_signals.extend(signals)

        # 未闭合但仍含数字的方括号必须显式披露，不能静默丢弃。
        for start in [m.start() for m in re.finditer(r"\[", text)]:
            if any(begin <= start < finish for begin, finish in consumed):
                continue
            tail = text[start : start + 24]
            if re.search(r"\d", tail.split("]", 1)[0]):
                issues.append(
                    _issue(
                        {
                            "paragraph_index": index,
                            "char_start": start,
                            "char_end": min(start + len(tail), len(text)),
                            "raw_token": tail,
                        },
                        "incomplete_token",
                    )
                )

    numbers = [item["ref_number"] for item in occurrences]
    superscript_occurrences = [
        item for item in occurrences if item["pattern_kind"] == "superscript"
    ]
    return {
        "occurrences": occurrences,
        "issues": issues,
        "groups": _group_count(occurrences),
        "group_count": _group_count(occurrences),
        "occurrence_count": len(occurrences),
        "distinct_reference_count": len(set(numbers)),
        "issue_count": len(issues),
        "ambiguous_year_like_count": sum(
            1 for issue in issues if issue["code"] == "ambiguous_year_like"
        ),
        "scanned_paragraphs": scanned,
        "excluded_paragraphs": excluded,
        "unsupported_notes": list(UNSUPPORTED_NOTES),
        "superscript_occurrence_count": len(superscript_occurrences),
        "superscript_signals": superscript_signals,
        "superscript_signal_count": len(superscript_signals),
    }


def _superscript_occurrences(
    *,
    paragraph: dict,
    consumed: list[tuple[int, int]],
    span_limit: int,
    seen: set[tuple],
) -> tuple[list[dict], list[dict]]:
    """把 DOCX 解析阶段给出的上标片段转换为统一 occurrence。

    保守策略：
    - 只接受纯数字、逗号列表与数字区间；其他内容只留信号；
    - 上标紧跟数字（如 ``10²``）视为指数/单位，不生成引用；
    - 落在已识别方括号区间内的上标不重复计数；
    - 位置越界或缺失时不生成任何位置信息。
    """

    text = paragraph.get("text") or ""
    index = paragraph.get("index")
    occurrences: list[dict] = []
    signals: list[dict] = []

    def _signal(token: dict, code: str, message: str | None = None) -> None:
        signals.append(
            {
                "paragraph_index": index,
                "char_start": token.get("start"),
                "char_end": token.get("end"),
                "raw_token": token.get("text"),
                "code": code,
                "message": message or SUPERSCRIPT_SIGNAL_LABELS.get(code, code),
            }
        )

    for token in paragraph.get("superscript_tokens") or []:
        start = token.get("start")
        end = token.get("end")
        raw = token.get("text") or ""
        if not isinstance(start, int) or not isinstance(end, int):
            _signal(token, "invalid_position")
            continue
        if start < 0 or end > len(text) or start >= end:
            _signal(token, "invalid_position")
            continue
        if any(begin <= start < finish for begin, finish in consumed):
            # 已作为方括号引用的一部分（如 [1] 中的数字是上标），不重复计数。
            continue

        group = _parse_group(
            text=raw,
            raw_token=raw,
            char_start=start,
            char_end=end,
            paragraph=paragraph,
            span_limit=span_limit,
        )
        if group is None:
            _signal(token, "superscript_no_digits")
            continue
        for issue in group["issues"]:
            _signal(token, issue["code"], issue["message"])
        if not group["items"]:
            continue
        if start > 0 and text[start - 1].isdigit():
            _signal(token, "superscript_after_digit")
            continue

        for item in group["items"]:
            key = (index, start, end, item["ref_number"])
            if key in seen:
                continue
            seen.add(key)
            occurrences.append(
                {
                    "paragraph_index": index,
                    "char_start": start,
                    "char_end": end,
                    "raw_token": raw,
                    "item_index": item["item_index"],
                    "item_count": len(group["items"]),
                    "ref_number": item["ref_number"],
                    "pattern_kind": "superscript",
                    "citation_type": "superscript",
                    "item_kind": group["pattern_kind"],
                    "basis": "superscript_run",
                    "run_count": int(token.get("run_count") or 1),
                    "section_title": paragraph.get("section_title"),
                    "source": paragraph.get("source", "paragraph"),
                }
            )
    return occurrences, signals


def _parse_group(
    *,
    text: str,
    raw_token: str,
    char_start: int,
    char_end: int,
    paragraph: dict,
    span_limit: int,
) -> dict | None:
    """解析单个方括号组合；无法作为引用候选时返回 ``None``。"""

    inner = text.strip()
    if not inner or not re.search(r"\d", inner):
        return None

    base_issue = {
        "paragraph_index": paragraph.get("index"),
        "char_start": char_start,
        "char_end": char_end,
        "raw_token": raw_token,
    }
    parts = [part.strip() for part in re.split(r"[,，]", inner)]
    is_single = len(parts) == 1

    # 单个四位年份不按编号引用处理（PDR 5.3）。
    if is_single and _NUMBER.match(parts[0]):
        number = int(parts[0])
        if YEAR_LIKE_MIN <= number <= YEAR_LIKE_MAX:
            return {
                "items": [],
                "pattern_kind": "single",
                "issues": [_issue(base_issue, "ambiguous_year_like")],
            }

    items: list[dict] = []
    issues: list[dict] = []
    kinds: set[str] = set()
    fatal = False

    for part in parts:
        if part == "":
            issues.append(_issue(base_issue, "incomplete_token"))
            fatal = True
            continue

        range_match = _RANGE.match(part)
        if range_match:
            start, end = int(range_match.group(1)), int(range_match.group(2))
            if start <= 0 or end <= 0:
                issues.append(_issue(base_issue, "illegal_number"))
                fatal = True
                continue
            if start > end:
                issues.append(_issue(base_issue, "invalid_range"))
                fatal = True
                continue
            if end - start + 1 > span_limit:
                issues.append(_issue(base_issue, "range_too_large"))
                fatal = True
                continue
            kinds.add("range")
            for number in range(start, end + 1):
                items.append({"ref_number": number})
            continue

        if _NUMBER.match(part):
            number = int(part)
            if number <= 0:
                issues.append(_issue(base_issue, "illegal_number"))
                fatal = True
                continue
            kinds.add("number")
            items.append({"ref_number": number})
            continue

        # 以连字符开头/结尾 → 不完整；其余含数字但无法解析 → 无法识别片段。
        if part.startswith("-") or part.endswith("-"):
            issues.append(_issue(base_issue, "incomplete_token"))
        else:
            issues.append(_issue(base_issue, "invalid_token"))
        fatal = True

    if fatal:
        return {"items": [], "pattern_kind": "mixed", "issues": issues}

    for item_index, item in enumerate(items):
        item["item_index"] = item_index
    if len(parts) == 1 and "range" not in kinds:
        pattern_kind = "single"
    elif kinds == {"range"}:
        pattern_kind = "range"
    elif kinds == {"number"}:
        pattern_kind = "list"
    else:
        pattern_kind = "mixed"
    return {"items": items, "pattern_kind": pattern_kind, "issues": issues}


def _issue(base: dict, code: str) -> dict:
    return {
        **base,
        "code": code,
        "message": REASON_LABELS.get(code, code),
    }


def _group_count(occurrences: list[dict]) -> int:
    return len(
        {
            (item["paragraph_index"], item["char_start"], item["char_end"])
            for item in occurrences
        }
    )


def check_numbering(active_rows: list[dict]) -> list[dict]:
    """检查系统有效编号是否为 1..m 的连续唯一序列。返回异常列表（空表示可匹配）。"""

    seqs = [row.get("seq_no") for row in active_rows]
    if any(seq is None for seq in seqs):
        return [{"code": "numbering_null", "message": "有效参考文献存在空编号"}]

    numbers = sorted(int(seq) for seq in seqs)
    if len(numbers) != len(set(numbers)):
        return [{"code": "numbering_duplicate", "message": "有效参考文献编号重复"}]
    if numbers and numbers != list(range(1, len(numbers) + 1)):
        return [
            {
                "code": "numbering_not_contiguous",
                "message": f"有效参考文献编号不是从 1 开始的连续序列：{numbers}",
            }
        ]
    return []


def resolve_citations(
    occurrences: list[dict],
    active_rows: list[dict],
    deleted_rows: list[dict] | None = None,
) -> dict:
    """把引用编号确定性映射到系统有效参考文献。

    ``active_rows``：``{reference_id, seq_no, text}``；
    ``deleted_rows``：``{reference_id, seq_no, text}``（软删除，用于区分
    ``soft_deleted`` 与 ``internal_gap``）。
    """

    active_by_seq: dict[int, list[dict]] = {}
    empty_seqs: set[int] = set()
    for row in active_rows:
        seq = row.get("seq_no")
        if seq is None:
            continue
        active_by_seq.setdefault(int(seq), []).append(row)
        if not _row_text(row):
            empty_seqs.add(int(seq))

    deleted_seqs = {
        int(row["seq_no"])
        for row in (deleted_rows or [])
        if row.get("seq_no") is not None
    }
    max_seq = max(active_by_seq) if active_by_seq else 0

    resolved: list[dict] = []
    dangling: list[dict] = []
    for occurrence in occurrences:
        number = int(occurrence["ref_number"])
        if number <= 0:
            result = _resolved(occurrence, None, "illegal_number")
        else:
            matches = active_by_seq.get(number, [])
            if len(matches) > 1:
                result = _resolved(occurrence, None, "ambiguous_mapping")
            elif len(matches) == 1:
                row = matches[0]
                if number in empty_seqs:
                    result = _resolved(occurrence, row["reference_id"], "empty_text")
                else:
                    result = _resolved(occurrence, row["reference_id"], "matched")
            elif number in deleted_seqs:
                result = _resolved(occurrence, None, "soft_deleted")
            elif 1 <= number <= max_seq:
                result = _resolved(occurrence, None, "internal_gap")
            else:
                result = _resolved(occurrence, None, "out_of_range")
        resolved.append(result)
        if result["resolve_status"] != "matched":
            dangling.append(result)

    matched_numbers = {
        int(item["ref_number"])
        for item in resolved
        if item["resolve_status"] == "matched"
    }
    uncited = [
        {
            "reference_id": row["reference_id"],
            "seq_no": row["seq_no"],
            "text": _row_text(row),
        }
        for seq, rows in sorted(active_by_seq.items())
        for row in rows
        if seq not in matched_numbers and _row_text(row)
    ]

    return {
        "occurrences": resolved,
        "dangling": dangling,
        "uncited_references": uncited,
        "occurrence_count": len(resolved),
        "distinct_reference_count": len({int(item["ref_number"]) for item in resolved}),
        "matched_numbers": sorted(matched_numbers),
        "matched_occurrence_count": sum(
            1 for item in resolved if item["resolve_status"] == "matched"
        ),
        "dangling_occurrence_count": len(dangling),
        "uncited_reference_count": len(uncited),
    }


def assess_uncited_references(
    active_rows: list[dict],
    matched_numbers: set[int],
    *,
    body_coverage: bool,
    syntax_status: str,
    numbering_ok: bool,
    mapping_complete: bool,
    unsupported_format_count: int,
    explained_reference_ids: set[int] | None = None,
) -> list[dict]:
    """以**每条文献**为单位判定 uncited；只有 ``confirmed_uncited`` 具备 finding 依据。"""

    explained = explained_reference_ids or set()
    assessments: list[dict] = []
    for row in active_rows:
        seq = row.get("seq_no")
        text = _row_text(row)
        reference_id = row.get("reference_id")
        seq_value = int(seq) if seq is not None else None

        if seq_value is None or not text:
            conclusion = "invalid_reference"
        elif seq_value in matched_numbers:
            conclusion = "cited"
        elif reference_id in explained:
            conclusion = "explained_exempt"
        elif not body_coverage:
            conclusion = "candidate_body_coverage"
        elif not numbering_ok:
            conclusion = "candidate_numbering"
        elif not mapping_complete:
            conclusion = "candidate_mapping"
        elif unsupported_format_count > 0:
            conclusion = "candidate_unsupported_format"
        elif syntax_status == "no_recognizable":
            conclusion = "candidate_no_recognizable_citation"
        elif syntax_status == "parse_uncertain":
            conclusion = "candidate_parse_uncertain"
        else:
            conclusion = "confirmed_uncited"

        assessments.append(
            {
                "reference_id": reference_id,
                "seq_no": seq_value,
                "text": text,
                "conclusion": conclusion,
                "conclusion_label": UNCITED_CONCLUSION_LABELS[conclusion],
                "finding_eligible": conclusion == "confirmed_uncited",
                "dimensions": {
                    "body_coverage": "sufficient" if body_coverage else "insufficient",
                    "syntax_coverage": syntax_status,
                    "numbering": "reliable" if numbering_ok else "unreliable",
                    "mapping": "complete" if mapping_complete else "incomplete",
                    "unsupported_format_count": unsupported_format_count,
                    "explained": reference_id in explained,
                },
            }
        )
    return assessments


def _resolved(occurrence: dict, reference_id: int | None, status: str) -> dict:
    return {
        **occurrence,
        "reference_id": reference_id,
        "resolve_status": status,
    }


def _row_text(row: dict) -> str:
    return (row.get("text") or row.get("raw_text") or "").strip()
