"""两种同步状态的计算与投影（PDR 10、7.4 第 10 条）。

边界（必须保留）：
1. ``citation_sync`` 与 ``reference_list_sync`` **严格独立**，任何一方都不得由另一方推导。
2. 本模块是唯一写入这两个字段的模块；页面层与其他服务不得直接写其值。
3. 不得因用户点击/确认而置 ``synced``；``unknown`` 与解析失败永远不得判成 ``synced``。
4. 章节无法识别或解析覆盖不足时，``reference_list_sync`` 必须为 ``unknown``。
5. 存在"无法唯一确定"时不得判 ``synced``；本实现按 PDR 10.5 第六步的可靠性规则判 ``not_synced``
   （见 ADR-013）。
"""

from __future__ import annotations

import json
import sqlite3
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from database import db
from parsers import citation_parser, reference_list_matcher, reference_parser
from repositories import document_repo, reference_repo

SYNC_STATES = ("unknown", "not_synced", "synced")

STATUS_LABELS = {
    "unknown": "未知（未完成可靠检查）",
    "not_synced": "不一致",
    "synced": "一致（机械检查）",
}

REASON_LABELS = {
    "parse_failed": "DOCX 解析失败，无法检查参考文献章节",
    "metadata_unavailable": "缺少解析段落映射或覆盖声明，无法检查",
    "section_not_found": "未识别到参考文献章节",
    "coverage_insufficient": "参考文献章节解析覆盖不足",
    "all_matched": "章节条目与系统列表全部唯一配对且无差异",
    "differences_found": "存在明确差异",
    "unresolved_only": "仅存在无法唯一确定的记录，不得判为一致",
}

CITATION_REASON_LABELS = {
    "parse_failed": "DOCX 解析失败，无法检查正文引用",
    "metadata_unavailable": "缺少解析段落映射或覆盖声明，无法检查正文引用",
    "citation_coverage_insufficient": "正文引用扫描覆盖不足，可能漏提引用",
    "numbering_not_contiguous": "系统参考文献编号明确不连续，正文引用映射不成立",
    "numbering_unreliable": "系统参考文献编号信息不完整或重复，无法可靠建立映射",
    "all_citations_matched": "正文引用编号均可确定性映射到系统有效文献",
    "dangling_citations": "存在无法映射的正文引用",
    "parse_errors_present": "存在无法解析的引用标记",
    "status_preserved_after_append": "末尾追加后按 PDR 保持原状态，仅刷新诊断",
    "status_invalidated_by_renumber": "参考文献编号已调整，旧检查结果失效",
}


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def mark_citation_not_synced(
    conn: sqlite3.Connection, document_id: int, operation_id: str
) -> str:
    """全量重排后把 ``citation_sync`` 置为 ``not_synced``，返回原值。

    只允许用于 PDR 9.3 的中间插入/删除/恢复/手动排序；末尾追加禁止调用。
    """

    row = conn.execute(
        "SELECT citation_sync, citation_sync_detail_json FROM documents WHERE id = ?",
        (document_id,),
    ).fetchone()
    if row is None:
        raise LookupError(f"文档不存在：{document_id}")
    previous = row[0]
    previous_detail = _load_json(row[1])
    if not isinstance(previous_detail, dict):
        previous_detail = {}
    now = _utc_now()
    stale_detail = {
        "stale": True,
        "computed_at": now,
        "status": "not_synced",
        "status_label": STATUS_LABELS["not_synced"],
        "reason_code": "status_invalidated_by_renumber",
        "reason_label": CITATION_REASON_LABELS["status_invalidated_by_renumber"],
        "previous_status": previous,
        "previous_reason_code": previous_detail.get("reason_code"),
        "previous_counts": {
            key: previous_detail.get(key)
            for key in (
                "occurrence_count",
                "distinct_reference_count",
                "matched_occurrence_count",
                "dangling_occurrence_count",
                "uncited_reference_count",
            )
        },
        "previous_coverage": previous_detail.get("coverage"),
        "operation_id": operation_id,
        "note": "参考文献编号已变化，旧的正文引用检查结果不再作为当前有效结论；需重新检查后才能更新状态。",
    }
    conn.execute(
        """UPDATE documents
           SET citation_sync = 'not_synced',
               citation_sync_operation_id = ?,
               citation_sync_checked_at = ?,
               citation_sync_detail_json = ?
           WHERE id = ?""",
        (
            operation_id,
            now,
            json.dumps(stale_detail, ensure_ascii=False, sort_keys=True),
            document_id,
        ),
    )
    return previous


def recompute_citation_sync(
    conn: sqlite3.Connection,
    document_id: int,
    *,
    checked_at: str | None = None,
    preserve_status: bool = False,
) -> dict:
    """在调用方事务内重算并写入 ``citation_sync`` 与正文引用诊断。

    ``preserve_status=True`` 仅用于 PDR 10.2 的末尾追加：刷新诊断但保持原状态。
    """

    document = document_repo.fetch_document(conn, document_id)
    if document is None:
        raise LookupError(f"文档不存在：{document_id}")

    checked_at = checked_at or _utc_now()
    detail = _compute_citation_detail(conn, document, checked_at)

    status = document["citation_sync"] if preserve_status else detail["status"]
    if preserve_status:
        detail["diagnostics"]["computed_status"] = detail["status"]
        detail["diagnostics"]["computed_reason_code"] = detail["reason_code"]
        detail["status"] = status
        detail["status_label"] = STATUS_LABELS.get(status, status)
        detail["reason_code"] = "status_preserved_after_append"
        detail["reason_label"] = CITATION_REASON_LABELS["status_preserved_after_append"]
        detail["preserved_status"] = status
        detail["diagnostics"]["status_preserved"] = True

    conn.execute(
        """UPDATE documents
           SET citation_sync = ?,
               citation_sync_checked_at = ?,
               citation_sync_detail_json = ?,
               citation_parse_issues_json = ?
           WHERE id = ?""",
        (
            status,
            checked_at,
            json.dumps(detail, ensure_ascii=False, sort_keys=True),
            json.dumps(detail["issues"], ensure_ascii=False),
            document_id,
        ),
    )
    return detail


def _compute_citation_detail(
    conn: sqlite3.Connection, document: dict, checked_at: str
) -> dict:
    base = _citation_detail_base(document, checked_at)

    if document["parse_status"] == "failed":
        base.update(status="unknown", reason_code="parse_failed")
        return _finish_citation_detail(base)

    para_map = _load_json(document.get("para_map_json"))
    coverage = _load_json(document.get("scan_coverage_json"))
    if not isinstance(para_map, list) or not isinstance(coverage, dict):
        base.update(status="unknown", reason_code="metadata_unavailable")
        return _finish_citation_detail(base)

    section = reference_parser.detect_reference_section(para_map)
    section_range = section["paragraph_range"] if section else None
    parsed = citation_parser.parse_citations(
        para_map, reference_section_range=section_range
    )
    coverage_ok, coverage_reasons = _citation_coverage_ok(
        coverage, para_map, section_range
    )

    active_rows = reference_repo.system_entries(conn, document["id"])
    deleted_rows = [
        {"reference_id": row["id"], "seq_no": row["seq_no"], "text": row["raw_text"]}
        for row in reference_repo.fetch_all(conn, document["id"])
        if row["deleted_at"] is not None
    ]
    numbering_issues = citation_parser.check_numbering(active_rows)
    resolved = citation_parser.resolve_citations(
        parsed["occurrences"], active_rows, deleted_rows
    )

    hard_issue_codes = {
        "invalid_range",
        "range_too_large",
        "incomplete_token",
        "illegal_number",
        "invalid_token",
    }
    hard_issues = [
        issue for issue in parsed["issues"] if issue["code"] in hard_issue_codes
    ]
    unsupported_signals = _unsupported_signals(
        para_map, section_range, parsed.get("superscript_signals") or []
    )
    if hard_issues:
        syntax_status = "parse_uncertain"
    elif parsed["occurrence_count"] == 0:
        syntax_status = "no_recognizable"
    else:
        syntax_status = "sufficient"
    matched_numbers = {
        int(item["ref_number"])
        for item in resolved["occurrences"]
        if item["resolve_status"] == "matched"
    }
    # 说明链路未接入：explained_reference_ids 恒为空，不得据此推断“已排除说明”。
    assessments = citation_parser.assess_uncited_references(
        active_rows,
        matched_numbers,
        body_coverage=coverage_ok,
        syntax_status=syntax_status,
        numbering_ok=not numbering_issues,
        mapping_complete=not resolved["dangling"],
        unsupported_format_count=len(unsupported_signals),
    )
    uncited_summary = _uncited_summary(assessments)
    review_reasons = _review_reasons(
        assessments,
        coverage_ok=coverage_ok,
        syntax_status=syntax_status,
        numbering_issues=numbering_issues,
        dangling=resolved["dangling"],
        unsupported_signals=unsupported_signals,
    )
    review_adequate = not review_reasons
    uncited_status = _uncited_status(assessments, review_adequate)
    uncited_reason = _uncited_reason(assessments, uncited_status, review_adequate)
    document_assessment = {
        "status": uncited_status,
        "review_adequate": review_adequate,
        "counts": uncited_summary,
        "reasons": review_reasons,
        "reason_code": uncited_reason,
    }

    base.update(
        coverage={
            "sufficient": coverage_ok,
            "reasons": coverage_reasons,
            "scanned_paragraphs": parsed["scanned_paragraphs"],
            "excluded_paragraphs": parsed["excluded_paragraphs"],
            "unsupported_notes": parsed["unsupported_notes"],
            "content_truncated": bool(coverage.get("content_truncated")),
            "global_uncovered": coverage.get("global_uncovered", []),
        },
        syntax={
            "status": syntax_status,
            "supported_formats": ["方括号数字引用", "上标数字引用"],
            "unsupported_signals": unsupported_signals,
        },
        numbering={
            "valid": not numbering_issues,
            "issues": numbering_issues,
            "active_count": len(active_rows),
        },
        occurrences=resolved["occurrences"],
        dangling=resolved["dangling"],
        uncited_references=resolved["uncited_references"],
        uncited_assessments=assessments,
        issues=parsed["issues"],
        occurrence_count=resolved["occurrence_count"],
        group_count=parsed["groups"],
        distinct_reference_count=resolved["distinct_reference_count"],
        matched_occurrence_count=resolved["matched_occurrence_count"],
        distinct_matched_count=len(matched_numbers),
        dangling_occurrence_count=resolved["dangling_occurrence_count"],
        dangling_distinct_count=len(
            {int(item["ref_number"]) for item in resolved["dangling"]}
        ),
        uncited_reference_count=resolved["uncited_reference_count"],
        uncited_status=uncited_status,
        uncited_summary=uncited_summary,
        uncited_reason=uncited_reason,
        review_adequate=review_adequate,
        review_reasons=review_reasons,
        document_assessment=document_assessment,
        explanation_link={
            "connected": False,
            "note": "说明存储与查询链路未接入；空集合不代表已排除说明。",
        },
        uncited_conclusive=(
            uncited_status == "confirmed"
            or (uncited_status == "no_uncited_references" and review_adequate)
        ),
        issue_count=parsed["issue_count"],
        ambiguous_year_like_count=parsed["ambiguous_year_like_count"],
        hard_issue_count=len(hard_issues),
        superscript_occurrence_count=parsed.get("superscript_occurrence_count", 0),
        superscript_signal_count=parsed.get("superscript_signal_count", 0),
        superscript_signals=parsed.get("superscript_signals", []),
    )

    if not coverage_ok:
        base.update(status="unknown", reason_code="citation_coverage_insufficient")
    elif numbering_issues:
        # 明确不连续且信息可可靠读取 → not_synced；信息不足/重复导致映射不可靠 → unknown。
        if _numbering_unreliable(numbering_issues):
            base.update(status="unknown", reason_code="numbering_unreliable")
        else:
            base.update(status="not_synced", reason_code="numbering_not_contiguous")
    elif hard_issues:
        base.update(status="not_synced", reason_code="parse_errors_present")
    elif resolved["dangling"]:
        base.update(status="not_synced", reason_code="dangling_citations")
    else:
        base.update(status="synced", reason_code="all_citations_matched")

    if not resolved["occurrences"] and not hard_issues and coverage_ok:
        base["diagnostics"]["no_citations_found"] = True
        base["diagnostics"]["no_citations_note"] = (
            "未检测到可识别的方括号或上标数字引用；不代表论文没有引用，需人工确认引用格式。"
        )

    return _finish_citation_detail(base)


def _review_reasons(
    assessments: list[dict],
    *,
    coverage_ok: bool,
    syntax_status: str,
    numbering_issues: list,
    dangling: list,
    unsupported_signals: list,
) -> list[str]:
    """文档级评估充分性原因；空列表表示 review_adequate=True。"""

    if not assessments:
        return ["empty_reference_list"]
    reasons: list[str] = []
    if any(item["conclusion"] == "invalid_reference" for item in assessments):
        reasons.append("invalid_reference_present")
    if not coverage_ok:
        reasons.append("coverage_insufficient")
    if syntax_status != "sufficient":
        reasons.append("syntax_insufficient")
    if numbering_issues:
        reasons.append("numbering_unreliable")
    if dangling:
        reasons.append("mapping_incomplete")
    if unsupported_signals:
        reasons.append("unsupported_citation_formats")
    return reasons


def _uncited_status(assessments: list[dict], review_adequate: bool) -> str:
    """汇总机器事实：confirmed 至少一条即成立；no_uncited 仅在评估充分时成立。"""

    if not assessments:
        return "insufficient_information"
    conclusions = {
        item["conclusion"]
        for item in assessments
        if item["conclusion"] != "cited"
    }
    if not conclusions:
        return "no_uncited_references" if review_adequate else "insufficient_information"
    if "confirmed_uncited" in conclusions:
        return "confirmed"
    if conclusions == {"invalid_reference"}:
        return "insufficient_information"
    if "candidate_body_coverage" in conclusions:
        return "coverage_insufficient"
    if "candidate_numbering" in conclusions:
        return "numbering_unreliable"
    if "candidate_mapping" in conclusions:
        return "mapping_uncertain"
    if "candidate_unsupported_format" in conclusions:
        return "unsupported_citation_formats"
    if "candidate_no_recognizable_citation" in conclusions:
        return "no_recognizable_citations"
    if "candidate_parse_uncertain" in conclusions:
        return "citation_parse_uncertain"
    return "insufficient_information"


def _uncited_summary(assessments: list[dict]) -> dict:
    """按参考文献条数计数；candidate 与 confirmed 并列，不合并。"""

    summary = {
        "total": len(assessments),
        "confirmed": 0,
        "candidate": 0,
        "cited": 0,
        "invalid": 0,
        "explained": 0,
    }
    for item in assessments:
        conclusion = item["conclusion"]
        if conclusion == "confirmed_uncited":
            summary["confirmed"] += 1
        elif conclusion == "cited":
            summary["cited"] += 1
        elif conclusion == "invalid_reference":
            summary["invalid"] += 1
        elif conclusion == "explained_exempt":
            summary["explained"] += 1
        else:
            summary["candidate"] += 1
    return summary


def _uncited_reason(
    assessments: list[dict], status: str, review_adequate: bool
) -> str | None:
    if status != "insufficient_information":
        return None
    if not assessments:
        return "empty_reference_list"
    conclusions = {
        item["conclusion"]
        for item in assessments
        if item["conclusion"] != "cited"
    }
    if conclusions == {"invalid_reference"}:
        return "all_invalid_references"
    if not conclusions and not review_adequate:
        return "review_not_adequate"
    if conclusions and conclusions <= {"explained_exempt"}:
        return "explanation_link_not_connected"
    if "invalid_reference" in conclusions:
        return "invalid_reference_present"
    return "insufficient_information"


def _unsupported_signals(
    para_map: list[dict],
    section_range: list[int] | None,
    superscript_signals: list[dict] | None = None,
) -> list[dict]:
    """检测“可能含引用但无法可靠识别”的格式信号；不据此改动 citation_sync。

    上标数字已纳入支持范围：只有解析阶段判定为不可靠的上标片段才作为信号，
    不再按 ``has_superscript_number`` 一律视为未支持格式。
    """

    start, end = section_range if section_range else (None, None)
    signals: list[dict] = []

    def _in_section(index: int | None) -> bool:
        return (
            start is not None
            and index is not None
            and start <= index < end
        )

    for paragraph in para_map:
        if _in_section(paragraph.get("index")):
            continue
        if paragraph.get("has_author_year_like"):
            signals.append(
                {
                    "kind": "author_year_like",
                    "label": citation_parser.UNSUPPORTED_SIGNAL_LABELS[
                        "author_year_like"
                    ],
                    "paragraph_index": paragraph.get("index"),
                }
            )

    for signal in superscript_signals or []:
        index = signal.get("paragraph_index")
        if _in_section(index):
            continue
        signals.append(
            {
                "kind": "superscript_number",
                "label": citation_parser.UNSUPPORTED_SIGNAL_LABELS[
                    "superscript_number"
                ],
                "paragraph_index": index,
                "code": signal.get("code"),
                "message": signal.get("message"),
                "raw_token": signal.get("raw_token"),
                "char_start": signal.get("char_start"),
                "char_end": signal.get("char_end"),
            }
        )
    return signals


def _numbering_unreliable(issues: list[dict]) -> bool:
    """只有信息不足或重复编号才视为“无法可靠建立映射”；明确不连续不是 unknown。"""

    unreliable_codes = {"numbering_null", "numbering_duplicate"}
    return any(issue.get("code") in unreliable_codes for issue in issues)


def _citation_detail_base(document: dict, checked_at: str) -> dict:
    return {
        "computed_at": checked_at,
        "status": "unknown",
        "status_label": STATUS_LABELS["unknown"],
        "reason_code": "metadata_unavailable",
        "reason_label": CITATION_REASON_LABELS["metadata_unavailable"],
        "document_id": document["id"],
        "parse_status": document["parse_status"],
        "occurrence_count": 0,
        "group_count": 0,
        "distinct_reference_count": 0,
        "matched_occurrence_count": 0,
        "distinct_matched_count": 0,
        "dangling_occurrence_count": 0,
        "dangling_distinct_count": 0,
        "uncited_reference_count": 0,
        "uncited_status": "insufficient_information",
        "uncited_summary": {
            "total": 0,
            "confirmed": 0,
            "candidate": 0,
            "cited": 0,
            "invalid": 0,
            "explained": 0,
        },
        "uncited_reason": "metadata_unavailable",
        "review_adequate": False,
        "review_reasons": ["metadata_unavailable"],
        "document_assessment": {
            "status": "insufficient_information",
            "review_adequate": False,
            "counts": {
                "total": 0,
                "confirmed": 0,
                "candidate": 0,
                "cited": 0,
                "invalid": 0,
                "explained": 0,
            },
            "reasons": ["metadata_unavailable"],
            "reason_code": "metadata_unavailable",
        },
        "explanation_link": {
            "connected": False,
            "note": "说明存储与查询链路未接入；空集合不代表已排除说明。",
        },
        "uncited_conclusive": False,
        "issue_count": 0,
        "ambiguous_year_like_count": 0,
        "hard_issue_count": 0,
        "superscript_occurrence_count": 0,
        "superscript_signal_count": 0,
        "superscript_signals": [],
        "occurrences": [],
        "dangling": [],
        "uncited_references": [],
        "uncited_assessments": [],
        "syntax": {
            "status": "unknown",
            "supported_formats": ["方括号数字引用", "上标数字引用"],
            "unsupported_signals": [],
        },
        "issues": [],
        "coverage": {
            "sufficient": False,
            "reasons": [],
            "scanned_paragraphs": 0,
            "excluded_paragraphs": {},
            "unsupported_notes": list(citation_parser.UNSUPPORTED_NOTES),
            "content_truncated": False,
            "global_uncovered": [],
        },
        "numbering": {"valid": False, "issues": [], "active_count": 0},
        "diagnostics": {
            "status_preserved": False,
            "no_citations_found": False,
            "no_citations_note": None,
        },
    }


def _finish_citation_detail(detail: dict) -> dict:
    detail["status_label"] = STATUS_LABELS[detail["status"]]
    detail["reason_label"] = CITATION_REASON_LABELS.get(
        detail["reason_code"], detail["reason_code"]
    )
    return detail


def _citation_coverage_ok(
    coverage: dict,
    para_map: list[dict],
    section_range: list[int] | None,
) -> tuple[bool, list[str]]:
    """正文引用扫描覆盖判定：只关注可能包含正文引用的区域。"""

    reasons: list[str] = []
    if coverage.get("content_truncated"):
        reasons.append("正文超过上限被截断，可能漏提引用")

    start, end = section_range if section_range else (None, None)
    for paragraph in para_map:
        index = paragraph.get("index")
        if start is not None and start <= index < end:
            continue
        if not paragraph.get("included_in_content"):
            reasons.append(f"段落 {index} 未纳入正文扫描")
        if paragraph.get("has_textbox"):
            reasons.append(f"段落 {index} 含文本框，文本可能含引用但未提取")
        if paragraph.get("has_footnote"):
            reasons.append(f"段落 {index} 含脚注/尾注引用，未扫描")

    for table in coverage.get("table_blocks", []):
        if not table.get("has_content", table.get("entry_count", 0) > 0):
            continue
        first = table.get("first_index")
        if start is not None and start <= first < end:
            continue
        if not table.get("fully_parsed"):
            reasons.append(f"表格（位置 {first}）未完整解析，可能含引用")

    # 去重，保持顺序稳定。
    unique: list[str] = []
    for reason in reasons:
        if reason not in unique:
            unique.append(reason)
    return not unique, unique


def recompute_reference_list_sync(
    conn: sqlite3.Connection,
    document_id: int,
    *,
    checked_at: str | None = None,
) -> dict:
    """在调用方事务内重算并写入 ``reference_list_sync`` 与差异清单。"""

    document = document_repo.fetch_document(conn, document_id)
    if document is None:
        raise LookupError(f"文档不存在：{document_id}")

    checked_at = checked_at or _utc_now()
    detail = _compute_detail(conn, document, checked_at)

    conn.execute(
        """UPDATE documents
           SET reference_list_sync = ?,
               reference_list_sync_checked_at = ?,
               reference_list_sync_detail_json = ?
           WHERE id = ?""",
        (
            detail["status"],
            checked_at,
            json.dumps(detail, ensure_ascii=False, sort_keys=True),
            document_id,
        ),
    )
    return detail


def _compute_detail(
    conn: sqlite3.Connection, document: dict, checked_at: str
) -> dict:
    empty_differences: list[dict] = []
    category_counts = {
        reference_list_matcher.CATEGORY_DOCX_ONLY: 0,
        reference_list_matcher.CATEGORY_SYSTEM_ONLY: 0,
        reference_list_matcher.CATEGORY_TEXT_MISMATCH: 0,
        reference_list_matcher.CATEGORY_UNRESOLVED: 0,
    }

    if document["parse_status"] == "failed":
        return _detail(
            status="unknown",
            reason_code="parse_failed",
            checked_at=checked_at,
            document=document,
            section=None,
            coverage=None,
            entries=[],
            match=None,
            differences=empty_differences,
            category_counts=category_counts,
        )

    para_map = _load_json(document.get("para_map_json"))
    coverage = _load_json(document.get("scan_coverage_json"))
    if not isinstance(para_map, list) or not isinstance(coverage, dict):
        return _detail(
            status="unknown",
            reason_code="metadata_unavailable",
            checked_at=checked_at,
            document=document,
            section=None,
            coverage=coverage if isinstance(coverage, dict) else None,
            entries=[],
            match=None,
            differences=empty_differences,
            category_counts=category_counts,
        )

    section = reference_parser.detect_reference_section(para_map)
    if section is None:
        return _detail(
            status="unknown",
            reason_code="section_not_found",
            checked_at=checked_at,
            document=document,
            section=None,
            coverage=coverage,
            entries=[],
            match=None,
            differences=empty_differences,
            category_counts=category_counts,
        )

    entries = reference_parser.extract_entries(para_map, section["paragraph_range"])
    section = dict(section)
    section["entry_count"] = len(entries)

    coverage_sufficient = bool(coverage.get("section_coverage_sufficient")) and bool(entries)
    if coverage.get("content_truncated"):
        coverage_sufficient = False

    system_entries = reference_repo.system_entries(conn, document["id"])
    match = reference_list_matcher.match_reference_lists(entries, system_entries)

    if not coverage_sufficient:
        status = "unknown"
        reason_code = "coverage_insufficient"
    elif match["all_matched"] and match["docx_count"] == match["system_count"]:
        status = "synced"
        reason_code = "all_matched"
    elif match["has_unresolved"] and not any(
        count
        for category, count in match["category_counts"].items()
        if category != reference_list_matcher.CATEGORY_UNRESOLVED
    ):
        status = "not_synced"
        reason_code = "unresolved_only"
    else:
        status = "not_synced"
        reason_code = "differences_found"

    return _detail(
        status=status,
        reason_code=reason_code,
        checked_at=checked_at,
        document=document,
        section=section,
        coverage=coverage,
        entries=entries,
        match=match,
        differences=match["differences"],
        category_counts=match["category_counts"],
    )


def _detail(
    *,
    status: str,
    reason_code: str,
    checked_at: str,
    document: dict,
    section: dict | None,
    coverage: dict | None,
    entries: list[dict],
    match: dict | None,
    differences: list[dict],
    category_counts: dict[str, int],
) -> dict:
    return {
        "computed_at": checked_at,
        "status": status,
        "status_label": STATUS_LABELS[status],
        "reason_code": reason_code,
        "reason_label": REASON_LABELS.get(reason_code, reason_code),
        "document_id": document["id"],
        "parse_status": document["parse_status"],
        "docx_section_checked": section is not None,
        "section": (
            {
                "detected": True,
                "title": section.get("title"),
                "heading_paragraph_index": section.get("heading_paragraph_index"),
                "paragraph_range": section.get("paragraph_range"),
                "entry_count": section.get("entry_count"),
            }
            if section
            else {"detected": False}
        ),
        "coverage": {
            "sufficient": bool(coverage and coverage.get("section_coverage_sufficient"))
            and bool(entries),
            "content_truncated": bool(coverage and coverage.get("content_truncated")),
            "section_affecting_unsupported": (coverage or {}).get(
                "section_affecting_unsupported", []
            ),
            "global_uncovered": (coverage or {}).get("global_uncovered", []),
        },
        "counts": {
            "docx_entries": match["docx_count"] if match else len(entries),
            "system_active": match["system_count"] if match else 0,
            "matched": match["matched_count"] if match else 0,
        },
        "category_counts": category_counts,
        "docx_number_conflicts": _docx_number_conflicts(entries),
        "identity_basis_enabled": (
            bool(match["identity_basis_enabled"])
            if match
            else reference_list_matcher.IDENTITY_BASIS_DEFAULT_ENABLED
        ),
        "differences": differences,
        "note": "本检查只表示规定范围内的机械一致性，不表示引用内容真实或学术规范已满足",
    }


def _docx_number_conflicts(entries: list[dict]) -> list[int]:
    """DOCX 参考文献列表内不同条目复用同一编号 → 编号冲突（独立诊断）。"""

    numbers = [
        int(entry["number"])
        for entry in entries
        if entry.get("number") is not None
    ]
    counts = Counter(numbers)
    return sorted(number for number, count in counts.items() if count > 1)


def _load_json(value: str | None):
    if value is None:
        return None
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return None


def compute_citation_detail(
    conn: sqlite3.Connection, document: dict, *, checked_at: str | None = None
) -> dict:
    """只读包装：把 ``_compute_citation_detail`` 的计算结果交给 Detection 复用。

    不写库、不改状态；仅供 ``services.detection_service`` 使用，保证 Finding 生成
    与页面展示的机械检查结果来自**同一套口径**，避免两处规则漂移。
    """

    return _compute_citation_detail(conn, document, checked_at or _utc_now())


def run_document_checks(project_id: int, *, db_path: Path | str | None = None) -> dict:
    """页面“执行检查”入口：单一写事务内重算两种独立状态并返回最新诊断。

    只做机械一致性检查：不判断引用是否支持观点、不判断文献是否存在或真实。
    """

    def _run(conn: sqlite3.Connection) -> dict:
        document = document_repo.fetch_current_document(conn, project_id)
        if document is None:
            raise LookupError("该项目尚未上传 DOCX，无法执行检查")
        checked_at = _utc_now()
        citation_detail = recompute_citation_sync(
            conn, document["id"], checked_at=checked_at
        )
        reference_detail = recompute_reference_list_sync(
            conn, document["id"], checked_at=checked_at
        )
        row = conn.execute(
            "SELECT citation_sync, reference_list_sync FROM documents WHERE id = ?",
            (document["id"],),
        ).fetchone()
        return {
            "document_id": document["id"],
            "checked_at": checked_at,
            "citation_sync": row[0],
            "reference_list_sync": row[1],
            "citation_detail": citation_detail,
            "reference_detail": reference_detail,
        }

    return db.write_transaction(_run, db_path=db_path)


def get_sync_snapshot(project_id: int, *, db_path: Path | str | None = None) -> dict:
    """页面只读快照：当前文档、有效参考文献、两种同步状态与差异清单。"""

    def _read(conn: sqlite3.Connection) -> dict:
        document = document_repo.fetch_current_document(conn, project_id)
        if document is None:
            return {"document": None, "references": [], "detail": None}
        references = reference_repo.fetch_active(conn, document["id"])
        detail = _load_json(document.get("reference_list_sync_detail_json"))
        return {
            "document": document,
            "references": references,
            "detail": detail,
        }

    return db.read_transaction(_read, db_path=db_path)
