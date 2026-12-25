"""页面展示的纯视图模型（不依赖 Streamlit，可在测试中直接断言）。

满足 PDR 6.3 / 10.6：
- 两种同步状态并列展示，不得合并；
- 任一非 ``synced`` 必须给出常驻警告文案；
- 四类差异逐条包含两侧原文片段与编号、差异类型、配对依据、建议处理。
"""

from __future__ import annotations

SNIPPET_LIMIT = 160

#: 引用类型展示文案（pattern_kind → 中文）。
_CITATION_TYPE_LABELS = {
    "superscript": "上标数字",
}

_STATUS_TONE = {
    "unknown": "gray",
    "not_synced": "red",
    "synced": "green",
}

_STATUS_TITLE = {
    "unknown": "未知（未完成可靠检查）",
    "not_synced": "不一致",
    "synced": "一致（机械检查）",
}

_REASON_TEXT = {
    "parse_failed": "DOCX 解析失败，无法检查参考文献章节",
    "metadata_unavailable": "缺少解析段落映射或覆盖声明，无法检查",
    "section_not_found": "未识别到参考文献章节",
    "coverage_insufficient": "参考文献章节解析覆盖不足",
    "all_matched": "章节条目与系统列表全部唯一配对且无差异",
    "differences_found": "存在明确差异",
    "unresolved_only": "仅存在无法唯一确定的记录，不得判为一致",
    "citation_coverage_insufficient": "正文引用扫描覆盖不足，可能漏提引用",
    "numbering_not_contiguous": "系统参考文献编号明确不连续，正文引用映射不成立",
    "numbering_unreliable": "系统参考文献编号信息不完整或重复，无法可靠建立映射",
    "all_citations_matched": "正文引用编号均可确定性映射到系统有效文献",
    "dangling_citations": "存在无法映射的正文引用",
    "parse_errors_present": "存在无法解析的引用标记",
    "status_preserved_after_append": "末尾追加后按 PDR 保持原状态，仅刷新诊断",
    "status_invalidated_by_renumber": "参考文献编号已调整，旧检查结果失效",
}

_RESOLVE_LABELS = {
    "matched": "已匹配",
    "out_of_range": "编号超出系统有效范围",
    "internal_gap": "系统编号缺号",
    "soft_deleted": "对应文献已被删除",
    "empty_text": "对应文献文本为空",
    "ambiguous_mapping": "同编号对应多个系统条目，无法唯一匹配",
    "illegal_number": "非法编号",
}

_ORIGIN_LABELS = {"auto": "自动提取", "manual": "手动添加"}

#: 核验记录的单源结果标签（与页面核验状态用词一致）。
_SOURCE_TYPE_LABELS = {
    "live_api": "实时接口",
    "local_cache": "本地缓存（非本次实时查询）",
    "demo_data": "预置演示数据",
}

_RECORD_MATCH_LABELS = {
    "matched": "匹配成功",
    "inconsistent": "与外部记录冲突",
    "not_found": "未找到记录",
    "needs_review": "仅候选记录",
}

_MATCH_STATUS_LABELS = {
    "unverified": "待核验",
    "matched": "已核对外部元数据",
    "inconsistent": "与外部元数据不一致",
    "not_found": "外部未检索到",
    "needs_review": "需人工复核",
}

_DOCUMENT_ROLE_LABELS = {"main": "主文档", "supplement": "补充材料"}


def reference_rows(references: list[dict]) -> list[dict]:
    """参考文献列表行：显式标注提取方式与核验状态，不把自动提取当成已核准。"""

    rows = []
    for row in references:
        text = row.get("confirmed_text") or row.get("raw_text") or ""
        rows.append(
            {
                "系统编号": row.get("seq_no"),
                "参考文献原文": text,
                "提取方式": _ORIGIN_LABELS.get(row.get("origin"), row.get("origin")),
                "解析/核验状态": _MATCH_STATUS_LABELS.get(
                    row.get("match_status"), row.get("match_status")
                ),
                "DOI": row.get("doi") or "—",
            }
        )
    return rows


def document_version_rows(documents: list[dict]) -> list[dict]:
    """文档版本记录行（同一项目每次上传都是一个新版本）。"""

    rows = []
    for row in documents:
        rows.append(
            {
                "版本 ID": row.get("id"),
                "文件名": row.get("original_filename"),
                "角色": _DOCUMENT_ROLE_LABELS.get(row.get("role"), row.get("role")),
                "解析状态": parse_status_display(
                    row.get("parse_status") or "", row.get("parse_message")
                )["title"],
                "正文引用一致性": row.get("citation_sync"),
                "参考文献章节一致性": row.get("reference_list_sync"),
                "当前版本": "是" if row.get("is_current") else "否",
                "上传时间（UTC）": row.get("created_at"),
            }
        )
    return rows


def citation_occurrence_rows(detail: dict | None) -> list[dict]:
    """正文引用出现清单：位置、原始片段、编号与映射结果。"""

    if not detail:
        return []
    rows = []
    for item in detail.get("occurrences", []):
        status = item.get("resolve_status")
        rows.append(
            {
                "段落位置": item.get("paragraph_index"),
                "所在章节": item.get("section_title") or "—",
                "引用类型": _CITATION_TYPE_LABELS.get(
                    item.get("pattern_kind"), "方括号"
                ),
                "原始片段": item.get("raw_token"),
                "引用编号": item.get("ref_number"),
                "映射结果": _RESOLVE_LABELS.get(status, status),
            }
        )
    return rows


def superscript_signal_rows(detail: dict | None) -> list[dict]:
    """上标片段未能转为引用的原因（保守策略的显式披露）。"""

    rows = []
    for item in (detail or {}).get("superscript_signals", []) or []:
        rows.append(
            {
                "段落位置": item.get("paragraph_index"),
                "上标片段": item.get("raw_token"),
                "字符区间": f"{item.get('char_start')}–{item.get('char_end')}",
                "未计入原因": item.get("message") or item.get("code"),
            }
        )
    return rows


def coverage_scope_rows(coverage: dict | None) -> list[dict]:
    """解析覆盖范围（诊断依据的一部分）。数值统一转为文本，避免同一列混合类型。"""

    if not coverage:
        return []

    def text(value: object) -> str:
        return "—" if value is None else str(value)

    unsupported = coverage.get("unsupported", {}) or {}
    return [
        {"项目": "段落总数", "值": text(coverage.get("paragraph_count"))},
        {"项目": "纳入正文扫描的段落", "值": text(coverage.get("scanned_paragraphs"))},
        {"项目": "表格块数", "值": text(unsupported.get("tables"))},
        {
            "项目": "完整解析的表格",
            "值": text(unsupported.get("tables_fully_parsed")),
        },
        {
            "项目": "文本框段落",
            "值": text(unsupported.get("text_boxes")),
        },
        {"项目": "公式对象", "值": text(unsupported.get("math_objects"))},
        {
            "项目": "脚注/尾注引用段落",
            "值": text(unsupported.get("footnote_references")),
        },
        {
            "项目": "页眉页脚",
            "值": text(unsupported.get("headers_footers")),
        },
        {
            "项目": "正文是否因长度上限被截断",
            "值": "是" if coverage.get("content_truncated") else "否",
        },
    ]


def numbering_issue_rows(detail: dict | None) -> list[dict]:
    """系统编号问题（诊断依据）。"""

    numbering = (detail or {}).get("numbering") or {}
    labels = {
        "numbering_null": "系统参考文献编号缺失",
        "numbering_duplicate": "系统参考文献编号重复",
        "numbering_gap": "系统参考文献编号不连续",
    }
    return [
        {
            "问题": labels.get(issue.get("code"), issue.get("code")),
            "说明": issue.get("message") or "—",
        }
        for issue in numbering.get("issues", [])
    ]


def status_display(status: str, *, reason_code: str | None = None) -> dict:
    return {
        "status": status,
        "tone": _STATUS_TONE.get(status, "gray"),
        "title": _STATUS_TITLE.get(status, status),
        "reason": _REASON_TEXT.get(reason_code or "", reason_code or ""),
    }


def citation_status_display(status: str, detail: dict | None) -> dict:
    reason = None
    if detail:
        reason = detail.get("reason_label") or _REASON_TEXT.get(
            detail.get("reason_code") or "", detail.get("reason_code")
        )
    return {
        "status": status,
        "tone": _STATUS_TONE.get(status, "gray"),
        "title": _STATUS_TITLE.get(status, status),
        "reason": reason or "",
    }


def citation_counts(detail: dict | None) -> dict:
    if not detail:
        return {
            "occurrence_count": 0,
            "group_count": 0,
            "distinct_reference_count": 0,
            "matched_occurrence_count": 0,
            "distinct_matched_count": 0,
            "dangling_occurrence_count": 0,
            "dangling_distinct_count": 0,
            "uncited_reference_count": 0,
            "issue_count": 0,
        }
    keys = (
        "occurrence_count",
        "group_count",
        "distinct_reference_count",
        "matched_occurrence_count",
        "distinct_matched_count",
        "dangling_occurrence_count",
        "dangling_distinct_count",
        "uncited_reference_count",
        "issue_count",
    )
    return {key: int(detail.get(key, 0)) for key in keys}


def citation_dangling_rows(detail: dict | None) -> list[dict]:
    if not detail:
        return []
    return [
        {
            "段落位置": item.get("paragraph_index"),
            "字符区间": f"{item.get('char_start')}–{item.get('char_end')}",
            "原始片段": item.get("raw_token"),
            "引用编号": item.get("ref_number"),
            "组合类型": item.get("pattern_kind"),
            "未匹配原因": _RESOLVE_LABELS.get(
                item.get("resolve_status"), item.get("resolve_status")
            ),
        }
        for item in detail.get("dangling", [])
    ]


def citation_issue_rows(detail: dict | None) -> list[dict]:
    if not detail:
        return []
    return [
        {
            "段落位置": item.get("paragraph_index"),
            "字符区间": f"{item.get('char_start')}–{item.get('char_end')}",
            "原始片段": item.get("raw_token"),
            "问题": item.get("message") or item.get("code"),
        }
        for item in detail.get("issues", [])
    ]


def _uncited_rows(detail: dict | None, predicate) -> list[dict]:
    if not detail:
        return []
    rows = []
    for item in detail.get("uncited_assessments") or []:
        if not predicate(item):
            continue
        eligible = bool(item.get("finding_eligible"))
        rows.append(
            {
                "系统编号": item.get("seq_no"),
                "原文片段": _snippet(item.get("text")),
                "判定": item.get("conclusion_label") or item.get("conclusion"),
                "是否具备 finding 依据": (
                    "是（仅资格，未生成 Finding）" if eligible else "否（不生成）"
                ),
            }
        )
    return rows


def citation_confirmed_rows(detail: dict | None) -> list[dict]:
    return _uncited_rows(detail, lambda item: item.get("conclusion") == "confirmed_uncited")


def citation_candidate_rows(detail: dict | None) -> list[dict]:
    return _uncited_rows(
        detail, lambda item: str(item.get("conclusion", "")).startswith("candidate_")
    )


def citation_invalid_rows(detail: dict | None) -> list[dict]:
    return _uncited_rows(detail, lambda item: item.get("conclusion") == "invalid_reference")


def citation_uncited_counts(detail: dict | None) -> dict:
    summary = (detail or {}).get("uncited_summary")
    if summary:
        return summary
    return {"total": 0, "confirmed": 0, "candidate": 0, "cited": 0, "invalid": 0, "explained": 0}


def citation_uncited_rows(detail: dict | None) -> list[dict]:
    """未被正文引用的系统文献：逐条给出判定，仅 confirmed 具备 finding 依据。"""

    if not detail:
        return []
    assessments = detail.get("uncited_assessments") or []
    rows = [item for item in assessments if item.get("conclusion") != "cited"]
    if rows:
        return [
            {
                "系统编号": item.get("seq_no"),
                "原文片段": _snippet(item.get("text")),
                "判定": item.get("conclusion_label") or item.get("conclusion"),
                "是否具备 finding 依据": (
                    "是（仅资格，未生成 Finding）"
                    if item.get("finding_eligible")
                    else "否（不生成）"
                ),
            }
            for item in rows
        ]
    return [
        {
            "系统编号": item.get("seq_no"),
            "原文片段": _snippet(item.get("text")),
            "判定": "旧诊断（未分档）",
            "是否具备 finding 依据": "否（旧数据）",
        }
        for item in detail.get("uncited_references", [])
    ]


def citation_coverage_warnings(detail: dict | None) -> list[str]:
    if not detail:
        return ["缺少正文引用检查结果（旧文档或解析失败），不得视为已检查"]
    coverage = detail.get("coverage") or {}
    warnings = [f"影响正文引用检查：{reason}" for reason in coverage.get("reasons", [])]
    for note in coverage.get("unsupported_notes", []):
        warnings.append(f"能力边界：{note}")
    return warnings


def sync_warnings(citation_sync: str, reference_list_sync: str) -> list[str]:
    """任一状态非 ``synced`` 时的常驻警告文案（两种状态分别提示）。"""

    warnings: list[str] = []
    if citation_sync != "synced":
        warnings.append("正文引用与当前参考文献列表可能不一致")
    if reference_list_sync != "synced":
        warnings.append("参考文献章节与系统列表可能不一致")
    return warnings


def difference_rows(detail: dict | None) -> list[dict]:
    """把差异清单转成页面表格行；不丢失任何依据字段。"""

    if not detail:
        return []
    rows: list[dict] = []
    for item in detail.get("differences", []):
        rows.append(
            {
                "差异类型": item.get("category_label") or item.get("category"),
                "DOCX 编号": _docx_number(item),
                "DOCX 原文片段": _snippet(item.get("docx_text")),
                "系统编号": item.get("system_seq_no")
                if item.get("system_seq_no") is not None
                else "—",
                "系统原文片段": _snippet(item.get("system_text")),
                "配对依据": item.get("basis_label") or item.get("basis"),
                "建议处理": item.get("suggestion"),
            }
        )
    return rows


def grouped_differences(detail: dict | None) -> dict[str, list[dict]]:
    """按四类分组，供页面分区展示。"""

    groups = {
        "docx_only": [],
        "system_only": [],
        "text_mismatch": [],
        "unresolved": [],
    }
    if not detail:
        return groups
    for item in detail.get("differences", []):
        groups.setdefault(item.get("category"), []).append(item)
    return groups


def category_counts(detail: dict | None) -> dict[str, int]:
    if not detail:
        return {"docx_only": 0, "system_only": 0, "text_mismatch": 0, "unresolved": 0}
    counts = detail.get("category_counts") or {}
    return {
        "docx_only": int(counts.get("docx_only", 0)),
        "system_only": int(counts.get("system_only", 0)),
        "text_mismatch": int(counts.get("text_mismatch", 0)),
        "unresolved": int(counts.get("unresolved", 0)),
    }


#: 覆盖声明必须存在且为布尔的三个键（与报告 G1 口径一致）。
_COVERAGE_BOOL_KEYS = (
    "section_coverage_sufficient",
    "content_truncated",
    "reference_section_detected",
)


def coverage_warnings(coverage: dict | None) -> list[str]:
    """覆盖声明告警：严格口径，页面不得比报告宽松。

    ``declared`` 只是存在性标记：缺省或非严格布尔 true 都必须告警，
    不得再用 ``default=True`` 把缺失当成已声明。
    """

    if not coverage:
        return ["未找到解析覆盖声明（旧文档或解析失败），不得视为全量扫描完成"]
    warnings: list[str] = []
    if coverage.get("declared") is not True:
        warnings.append("该文档未提供有效解析覆盖声明（declared 缺失或不为 true）")
    for key in _COVERAGE_BOOL_KEYS:
        if key not in coverage:
            warnings.append(f"覆盖声明缺少必需键：{key}")
        elif not isinstance(coverage.get(key), bool):
            warnings.append(f"覆盖声明的 {key} 不是布尔值，无法据此判断覆盖范围")
    paragraph_count = coverage.get("paragraph_count")
    scanned = coverage.get("scanned_paragraphs")
    if not isinstance(paragraph_count, int) or isinstance(paragraph_count, bool) or paragraph_count < 1:
        warnings.append("覆盖声明的 paragraph_count 缺失或非法（应为 ≥1 的整数）")
    if not isinstance(scanned, int) or isinstance(scanned, bool):
        warnings.append("覆盖声明的 scanned_paragraphs 缺失或非法（应为 0..paragraph_count 的整数）")
    elif isinstance(paragraph_count, int) and not isinstance(paragraph_count, bool):
        if not 0 <= scanned <= paragraph_count:
            warnings.append("覆盖声明的 scanned_paragraphs 超出 0..paragraph_count 范围")
    if not isinstance(coverage.get("issues"), list):
        warnings.append("覆盖声明的 issues 不是列表，无法确认解析问题清单")
    if coverage.get("section_coverage_sufficient") is False:
        warnings.append(
            "章节覆盖不足（section_coverage_sufficient=false），"
            "报告必须列出缺口且不得表述为完整覆盖"
        )
    for item in coverage.get("global_uncovered", []) or []:
        warnings.append(f"未覆盖区域：{item}")
    for item in coverage.get("section_affecting_unsupported", []) or []:
        warnings.append(f"影响参考文献章节判定：{item}")
    return warnings


def parse_status_display(parse_status: str, parse_message: str | None) -> dict:
    tone = {"success": "green", "partial": "orange", "failed": "red", "pending": "gray"}
    title = {
        "success": "解析成功",
        "partial": "解析部分完成（存在未覆盖或未识别区域）",
        "failed": "解析失败",
        "pending": "等待解析",
    }
    return {
        "status": parse_status,
        "tone": tone.get(parse_status, "gray"),
        "title": title.get(parse_status, parse_status),
        "message": parse_message or "",
    }


def _docx_number(item: dict) -> str:
    number = item.get("docx_number")
    position = item.get("docx_position")
    if number is not None and position is not None:
        return f"[{number}]（位置 {position}）"
    if number is not None:
        return f"[{number}]"
    if position is not None:
        return f"位置 {position}"
    return "—"


def _snippet(text: str | None) -> str:
    if not text:
        return "—"
    value = " ".join(text.split())
    if len(value) <= SNIPPET_LIMIT:
        return value
    return value[:SNIPPET_LIMIT] + "…"


# ---------------------------------------------------------------- 文献编辑与核验


_CONFIRM_LABELS = {
    "confirmed": "已确认",
    "stale": "确认已过期（内容已修改）",
    "none": "未确认",
}


def reference_edit_rows(references: list[dict], states: dict[int, dict]) -> list[dict]:
    """文献编辑页列表：原始证据与确认文本分列，状态明确区分。"""

    rows = []
    for row in references:
        confirmation = row.get("confirmation") or {}
        if confirmation.get("confirmed"):
            confirm_label = _CONFIRM_LABELS["confirmed"]
        elif confirmation.get("stale"):
            confirm_label = _CONFIRM_LABELS["stale"]
        else:
            confirm_label = _CONFIRM_LABELS["none"]
        state = states.get(row["id"]) or {}
        rows.append(
            {
                "编号": row.get("seq_no"),
                "原始提取文本": _snippet(row.get("raw_text")),
                "确认文本": _snippet(row.get("confirmed_text")),
                "标题": row.get("title") or "—",
                "作者": row.get("authors") or "—",
                "年份": row.get("year") or "—",
                "期刊/出版": row.get("venue") or "—",
                "DOI": row.get("doi") or "—",
                "字段来源": row.get("field_origin") or "自动提取",
                "确认状态": confirm_label,
                "核验状态": state.get("status_label") or "待核验",
            }
        )
    return rows


def verification_candidate_rows(candidates: list[dict] | None) -> list[dict]:
    rows = []
    for index, item in enumerate(candidates or [], start=1):
        rows.append(
            {
                "序号": index,
                "来源": item.get("source") or "—",
                "标题": _snippet(item.get("title")),
                "作者": "、".join(item.get("authors") or []) or "—",
                "年份": item.get("year") or "—",
                "期刊/出版": item.get("venue") or "—",
                "DOI": item.get("doi") or "—",
                "链接": item.get("url") or "—",
            }
        )
    return rows


def verification_conflict_rows(conflicts: list[dict] | None) -> list[dict]:
    rows = []
    for item in conflicts or []:
        rows.append(
            {
                "冲突字段": item.get("field"),
                "本地内容": item.get("local") or "—",
                "外部记录": item.get("external") or "—",
            }
        )
    return rows


def verification_history_rows(records: list[dict] | None) -> list[dict]:
    rows = []
    for record in records or []:
        rows.append(
            {
                "查询时间（UTC）": record.get("query_time"),
                "来源": record.get("source_name"),
                "方式": _SOURCE_TYPE_LABELS.get(
                    record.get("source_type"), record.get("source_type")
                ),
                "结果": "成功" if record.get("query_status") == "success" else "失败",
                "单源结果": _RECORD_MATCH_LABELS.get(
                    record.get("match_status"), record.get("match_status") or "—"
                ),
                "候选数": record.get("candidate_count"),
                "与当前内容对应": "是" if record.get("is_current") else "否（历史结果）",
                "错误": record.get("error_message") or "—",
            }
        )
    return rows


# ---------------------------------------------------------------- 报告状态语义

_REPORT_STATUS_LABELS = {"final": "终版（final）", "draft": "草稿（draft）"}

REPORT_FINAL_MEANING = (
    "终版（final）只表示 G1–G7 七条门禁全部通过；"
    "不等于全部文献已确认匹配，不等于没有遗留事项，"
    "更不等于学校或任何机构的审核结论。"
)

REPORT_DRAFT_MEANING = (
    "草稿（draft）表示至少一条门禁未通过，不得当作终版使用；"
    "草稿同样不代表学校或任何机构的审核结论。"
)

ZERO_FINDINGS_NOTICE = "本次未产生提示，不等于已复核，也不等于文献正确。"
ZERO_REFERENCES_NOTICE = "有效参考文献 0 条，未执行任何核验。"


def verification_summary_text(summary: dict | None) -> str:
    """文献核验维度摘要文本（与报告同一口径）。"""

    summary = summary or {}
    if summary.get("zero_references") or summary.get("reference_count") == 0:
        return ZERO_REFERENCES_NOTICE
    return (
        f"matched {summary.get('matched_count', 0)} 条；"
        f"not_found {summary.get('not_found_count', 0)} 条；"
        f"inconsistent {summary.get('inconsistent_count', 0)} 条；"
        f"needs_review {summary.get('needs_review_count', 0)} 条；"
        f"unverified {summary.get('unverified_count', 0)} 条；"
        f"其他 {summary.get('other_count', 0)} 条；"
        f"缓存/非实时来源回退 {summary.get('cache_fallback_count', 0)} 条"
    )


def workflow_summary_text(workflow: dict | None) -> str:
    """审查流程维度摘要文本（与报告同一口径）。"""

    workflow = workflow or {}
    if workflow.get("zero_findings"):
        return f"Finding 0 条；{ZERO_FINDINGS_NOTICE}"
    return (
        f"Finding 共 {workflow.get('total_findings', 0)} 条："
        f"未关闭 {workflow.get('unresolved_findings', 0)} 条"
        f"（待学生说明 {workflow.get('open_count', 0)}、"
        f"已提交待教师复核 {workflow.get('student_submitted_count', 0)}、"
        f"教师要求补充说明 {workflow.get('awaiting_supplement_count', 0)}），"
        f"已关闭 {workflow.get('closed_findings', 0)} 条"
    )


def report_status_dimension_rows(
    report_status: str, verification_summary: dict | None, workflow_summary: dict | None
) -> list[dict]:
    """报告页三维度并列展示：报告生成状态 / 文献核验状态 / 审查流程状态。"""

    meaning = (
        REPORT_FINAL_MEANING if report_status == "final" else REPORT_DRAFT_MEANING
    )
    return [
        {
            "维度": "1. 报告生成状态",
            "当前状态与含义": (
                f"{_REPORT_STATUS_LABELS.get(report_status, report_status)} — {meaning}"
            ),
        },
        {
            "维度": "2. 文献核验状态",
            "当前状态与含义": verification_summary_text(verification_summary),
        },
        {
            "维度": "3. 审查流程状态",
            "当前状态与含义": workflow_summary_text(workflow_summary),
        },
    ]


def verification_legacy_rows(summary: dict | None) -> list[dict]:
    """文献核验遗留（非 matched / 未核验 / 缓存回退）明细行。"""

    rows = []
    for item in (summary or {}).get("legacy_items") or []:
        rows.append(
            {
                "编号": item.get("seq_no"),
                "文献": item.get("title") or "—",
                "机器匹配结果": (
                    f"{item.get('match_status') or '—'}"
                    f"（{item.get('match_status_label') or '—'}）"
                ),
                "展示状态": (
                    f"{item.get('display_status') or '—'}"
                    f"（{item.get('display_status_label') or '—'}）"
                ),
                "原因": item.get("reason") or "—",
                "来源/方式/时间": (
                    f"{item.get('source_name') or '—'}｜"
                    f"{item.get('source_type_label') or '—'}｜"
                    f"{item.get('query_time') or '—'}"
                ),
            }
        )
    return rows
