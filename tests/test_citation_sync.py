"""正文引用检查与 citation_sync 的服务层/数据库/页面视图测试（PDR 10.1、10.2）。"""

from __future__ import annotations

import json
import sqlite3

import pytest

from database import db
from services import paper_service, project_service, reference_service, sync_service
from ui import view_models


def _project(db_path) -> int:
    return project_service.create_project("引用检查测试", db_path=db_path)


def _docx(make_docx, *, body=("正文引用 [1]。",), entries=("[1] 张三. 论文 A. 2020.",), **kwargs):
    paragraphs = [("论文标题", None)]
    paragraphs.extend((line, None) for line in body)
    paragraphs.append(("参考文献", "Heading 1"))
    paragraphs.extend((entry, None) for entry in entries)
    return make_docx(paragraphs, **kwargs)


def _row(db_path, document_id) -> dict:
    def _read(conn):
        row = conn.execute(
            """SELECT citation_sync, citation_sync_checked_at,
                      citation_sync_detail_json, citation_parse_issues_json,
                      reference_list_sync_detail_json
               FROM documents WHERE id = ?""",
            (document_id,),
        ).fetchone()
        return {
            "citation_sync": row[0],
            "citation_checked_at": row[1],
            "citation_detail": json.loads(row[2]) if row[2] else None,
            "citation_issues": json.loads(row[3]) if row[3] else [],
            "reference_detail_json": row[4],
        }

    return db.read_transaction(_read, db_path=db_path)


def _recompute(db_path, document_id):
    return db.write_transaction(
        lambda conn: sync_service.recompute_citation_sync(conn, document_id),
        db_path=db_path,
    )


def test_all_citations_matched_is_synced_with_db_and_page(
    db_path, upload_dir, make_docx
):
    project_id = _project(db_path)
    data = _docx(
        make_docx,
        body=("第一段 [1]。", "第二段 [1,2]。"),
        entries=("[1] 张三. 论文 A. 2020.", "[2] 李四. 论文 B. 2021."),
    )
    result = paper_service.ingest_docx(project_id, "a.docx", data, db_path=db_path)
    assert result["citation_sync"] == "synced"

    row = _row(db_path, result["document_id"])
    assert row["citation_sync"] == "synced"
    detail = row["citation_detail"]
    assert detail["reason_code"] == "all_citations_matched"
    assert detail["occurrence_count"] == 3
    assert detail["distinct_reference_count"] == 2
    assert detail["matched_occurrence_count"] == 3
    assert detail["uncited_reference_count"] == 0
    assert detail["coverage"]["sufficient"] is True
    assert row["citation_checked_at"]

    page = paper_service.get_project_paper(project_id, db_path=db_path)
    display = view_models.citation_status_display(
        page["document"]["citation_sync"], page["citation_detail"]
    )
    assert display["tone"] == "green"
    counts = view_models.citation_counts(page["citation_detail"])
    assert counts["occurrence_count"] == 3
    assert counts["distinct_reference_count"] == 2


def test_out_of_range_citation_is_not_synced_with_positions(
    db_path, upload_dir, make_docx
):
    project_id = _project(db_path)
    data = _docx(make_docx, body=("见 [3]。",))
    result = paper_service.ingest_docx(project_id, "a.docx", data, db_path=db_path)
    assert result["citation_sync"] == "not_synced"

    detail = _row(db_path, result["document_id"])["citation_detail"]
    assert detail["reason_code"] == "dangling_citations"
    assert detail["dangling_occurrence_count"] == 1
    item = detail["dangling"][0]
    assert item["ref_number"] == 3
    assert item["resolve_status"] == "out_of_range"
    assert item["paragraph_index"] == 1
    assert item["char_start"] == 2
    assert item["raw_token"] == "[3]"

    rows = view_models.citation_dangling_rows(detail)
    assert rows[0]["未匹配原因"] == "编号超出系统有效范围"


def test_repeated_citation_is_normal_and_counted_separately(
    db_path, upload_dir, make_docx
):
    project_id = _project(db_path)
    data = _docx(make_docx, body=("[1] 再次 [1]，另见 [1]。",))
    result = paper_service.ingest_docx(project_id, "a.docx", data, db_path=db_path)
    assert result["citation_sync"] == "synced"

    detail = _row(db_path, result["document_id"])["citation_detail"]
    assert detail["occurrence_count"] == 3
    assert detail["distinct_reference_count"] == 1
    assert detail["dangling_occurrence_count"] == 0


def test_combined_citation_keeps_group_metadata(db_path, upload_dir, make_docx):
    project_id = _project(db_path)
    data = _docx(
        make_docx,
        body=("组合 [1,3-4]。",),
        entries=(
            "[1] 甲",
            "[2] 乙",
            "[3] 丙",
            "[4] 丁",
        ),
    )
    result = paper_service.ingest_docx(project_id, "a.docx", data, db_path=db_path)
    assert result["citation_sync"] == "synced"

    detail = _row(db_path, result["document_id"])["citation_detail"]
    assert detail["occurrence_count"] == 3
    assert detail["group_count"] == 1
    assert [item["item_index"] for item in detail["occurrences"]] == [0, 1, 2]
    assert all(item["raw_token"] == "[1,3-4]" for item in detail["occurrences"])


def test_uncited_reference_is_diagnostic_only(db_path, upload_dir, make_docx):
    project_id = _project(db_path)
    data = _docx(
        make_docx,
        body=("只引用 [1]。",),
        entries=("[1] 张三. 论文 A.", "[2] 李四. 论文 B."),
    )
    result = paper_service.ingest_docx(project_id, "a.docx", data, db_path=db_path)
    assert result["citation_sync"] == "synced"

    detail = _row(db_path, result["document_id"])["citation_detail"]
    assert detail["uncited_reference_count"] == 1
    assert detail["uncited_references"][0]["seq_no"] == 2
    rows = view_models.citation_uncited_rows(detail)
    assert rows[0]["系统编号"] == 2


def test_ambiguous_year_like_does_not_force_not_synced(db_path, upload_dir, make_docx):
    project_id = _project(db_path)
    data = _docx(make_docx, body=("发表于 [2024]，引用 [1]。",))
    result = paper_service.ingest_docx(project_id, "a.docx", data, db_path=db_path)
    assert result["citation_sync"] == "synced"

    detail = _row(db_path, result["document_id"])["citation_detail"]
    assert detail["ambiguous_year_like_count"] == 1
    assert detail["dangling_occurrence_count"] == 0


def test_hard_parse_error_is_not_synced(db_path, upload_dir, make_docx):
    project_id = _project(db_path)
    data = _docx(make_docx, body=("错误区间 [5-3]。",))
    result = paper_service.ingest_docx(project_id, "a.docx", data, db_path=db_path)
    assert result["citation_sync"] == "not_synced"

    detail = _row(db_path, result["document_id"])["citation_detail"]
    assert detail["reason_code"] == "parse_errors_present"
    assert detail["hard_issue_count"] == 1
    assert detail["issues"][0]["code"] == "invalid_range"


def test_textbox_in_body_makes_citation_coverage_unknown_but_not_reference_list(
    db_path, upload_dir, make_docx
):
    project_id = _project(db_path)
    data = make_docx(
        [("论文标题", None), ("正文 [1]。", None), ("参考文献", "Heading 1"), ("[1] 张三. 论文 A.", None)],
        textbox_at=1,
    )
    result = paper_service.ingest_docx(project_id, "a.docx", data, db_path=db_path)
    assert result["citation_sync"] == "unknown"
    assert result["reference_list_sync"] == "synced"

    detail = _row(db_path, result["document_id"])["citation_detail"]
    assert detail["reason_code"] == "citation_coverage_insufficient"
    assert detail["coverage"]["sufficient"] is False
    assert any("文本框" in reason for reason in detail["coverage"]["reasons"])


def test_explicitly_discontinuous_numbering_is_not_synced(db_path, upload_dir, make_docx):
    project_id = _project(db_path)
    data = _docx(
        make_docx,
        body=("[1] [2]",),
        entries=("[1] 甲", "[2] 乙"),
    )
    result = paper_service.ingest_docx(project_id, "a.docx", data, db_path=db_path)
    assert result["citation_sync"] == "synced"

    db.write_transaction(
        lambda conn: conn.execute(
            'UPDATE "references" SET seq_no = 5 WHERE document_id = ? AND seq_no = 2',
            (result["document_id"],),
        ),
        db_path=db_path,
    )
    detail = _recompute(db_path, result["document_id"])
    assert detail["status"] == "not_synced"
    assert detail["reason_code"] == "numbering_not_contiguous"
    assert detail["numbering"]["valid"] is False
    assert detail["numbering"]["issues"][0]["code"] == "numbering_not_contiguous"


def test_numbering_verdict_only_uses_unknown_for_unreliable_information():
    # 数据库唯一索引与触发器通常阻止这些状态；此处验证判定函数本身。
    assert sync_service._numbering_unreliable(
        [{"code": "numbering_not_contiguous"}]
    ) is False
    assert sync_service._numbering_unreliable([{"code": "numbering_null"}]) is True
    assert sync_service._numbering_unreliable([{"code": "numbering_duplicate"}]) is True


def test_uncited_is_not_conclusive_when_coverage_is_insufficient(
    db_path, upload_dir, make_docx
):
    project_id = _project(db_path)
    data = make_docx(
        [
            ("论文", None),
            ("正文 [1]。", None),
            ("参考文献", "Heading 1"),
            ("[1] 甲", None),
            ("[2] 乙", None),
        ],
        textbox_at=1,
    )
    result = paper_service.ingest_docx(project_id, "a.docx", data, db_path=db_path)
    assert result["citation_sync"] == "unknown"

    detail = _row(db_path, result["document_id"])["citation_detail"]
    assert detail["reason_code"] == "citation_coverage_insufficient"
    assert detail["uncited_reference_count"] == 1
    assert detail["uncited_status"] == "coverage_insufficient"
    assert detail["uncited_conclusive"] is False


def test_zero_citations_is_synced_with_explicit_uncertainty_note(
    db_path, upload_dir, make_docx
):
    project_id = _project(db_path)
    data = _docx(make_docx, body=("本文没有任何方括号引用。",))
    result = paper_service.ingest_docx(project_id, "a.docx", data, db_path=db_path)
    assert result["citation_sync"] == "synced"

    detail = _row(db_path, result["document_id"])["citation_detail"]
    assert detail["occurrence_count"] == 0
    assert detail["diagnostics"]["no_citations_found"] is True
    assert "不代表论文没有引用" in detail["diagnostics"]["no_citations_note"]
    assert detail["uncited_status"] == "no_recognizable_citations"
    assert detail["uncited_conclusive"] is False


def test_author_year_and_superscript_like_text_cannot_confirm_uncited(
    db_path, upload_dir, make_docx
):
    project_id = _project(db_path)
    data = _docx(
        make_docx,
        body=("作者—年份写法（张三，2020），以及上标样式 1。",),
        entries=("[1] 张三. 论文 A.", "[2] 李四. 论文 B."),
    )
    result = paper_service.ingest_docx(project_id, "a.docx", data, db_path=db_path)
    assert result["citation_sync"] == "synced"

    detail = _row(db_path, result["document_id"])["citation_detail"]
    assert detail["occurrence_count"] == 0
    assert detail["uncited_status"] == "unsupported_citation_formats"
    assert detail["uncited_conclusive"] is False
    assert detail["uncited_reference_count"] == 2
    assert {item["kind"] for item in detail["syntax"]["unsupported_signals"]} == {
        "author_year_like"
    }


def test_hard_parse_issue_makes_uncited_uncertain(db_path, upload_dir, make_docx):
    project_id = _project(db_path)
    data = _docx(make_docx, body=("错误区间 [5-3]。",))
    result = paper_service.ingest_docx(project_id, "a.docx", data, db_path=db_path)
    assert result["citation_sync"] == "not_synced"

    detail = _row(db_path, result["document_id"])["citation_detail"]
    assert detail["uncited_status"] == "citation_parse_uncertain"
    assert detail["uncited_conclusive"] is False


def test_soft_deleted_citation_target_is_not_synced(db_path, upload_dir, make_docx):
    project_id = _project(db_path)
    data = _docx(
        make_docx,
        body=("[1] [2]",),
        entries=("[1] 甲", "[2] 乙"),
    )
    result = paper_service.ingest_docx(project_id, "a.docx", data, db_path=db_path)
    db.write_transaction(
        lambda conn: conn.execute(
            """UPDATE "references" SET deleted_at = '2026-12-13T00:00:00.000Z'
               WHERE document_id = ? AND seq_no = 2""",
            (result["document_id"],),
        ),
        db_path=db_path,
    )
    detail = _recompute(db_path, result["document_id"])
    assert detail["status"] == "not_synced"
    statuses = {item["ref_number"]: item["resolve_status"] for item in detail["dangling"]}
    assert statuses[2] == "soft_deleted"


def test_append_refreshes_diagnostics_but_preserves_status(
    db_path, upload_dir, make_docx
):
    project_id = _project(db_path)
    result = paper_service.ingest_docx(
        project_id, "a.docx", _docx(make_docx), db_path=db_path
    )
    document_id = result["document_id"]
    before = _row(db_path, document_id)["citation_detail"]
    assert before["uncited_reference_count"] == 0

    appended = reference_service.append_reference(
        document_id, {"raw_text": "[2] 新增未引用文献"}, "student", db_path=db_path
    )
    assert appended["citation_sync"] == "synced"
    assert appended["citation_check"]["status"] == "synced"
    assert appended["citation_check"]["uncited_reference_count"] == 1

    row = _row(db_path, document_id)
    assert row["citation_sync"] == "synced"
    assert row["citation_detail"]["reason_code"] == "status_preserved_after_append"
    assert row["citation_detail"]["diagnostics"]["status_preserved"] is True


def test_renumber_invalidates_citation_detail_without_touching_reference_detail(
    db_path, upload_dir, make_docx
):
    project_id = _project(db_path)
    result = paper_service.ingest_docx(
        project_id,
        "a.docx",
        _docx(
            make_docx,
            entries=("[1] 张三. 论文 A.", "[2] 李四. 论文 B."),
        ),
        db_path=db_path,
    )
    document_id = result["document_id"]

    rows = paper_service.get_project_paper(project_id, db_path=db_path)["references"]
    reference_service.reorder_references(
        document_id, [rows[1]["id"], rows[0]["id"]], "student", db_path=db_path
    )

    after = _row(db_path, document_id)
    assert after["citation_sync"] == "not_synced"
    assert after["citation_detail"]["stale"] is True
    assert after["citation_detail"]["reason_code"] == "status_invalidated_by_renumber"
    # stale 必须保留原检查摘要与覆盖信息，供页面区分“过期”与“覆盖不足”。
    assert after["citation_detail"]["previous_counts"]["occurrence_count"] == 1
    assert after["citation_detail"]["previous_coverage"]["sufficient"] is True
    # 参考文献侧诊断保持独立且仍为重算后的结果。
    reference_detail_after = json.loads(after["reference_detail_json"])
    assert reference_detail_after["status"] == "synced"


def test_docx_reference_number_conflict_is_diagnostic_only(
    db_path, upload_dir, make_docx
):
    project_id = _project(db_path)
    data = _docx(
        make_docx,
        body=("[1] 引用",),
        entries=("[1] 甲", "[1] 乙"),
    )
    result = paper_service.ingest_docx(project_id, "a.docx", data, db_path=db_path)

    row = _row(db_path, result["document_id"])
    reference_detail = json.loads(row["reference_detail_json"])
    assert reference_detail["docx_number_conflicts"] == [1]
    # 编号冲突只作独立诊断，不改变两种同步状态。
    assert result["citation_sync"] == "synced"
    assert result["reference_list_sync"] == "synced"


def test_citation_recompute_does_not_overwrite_reference_detail(
    db_path, upload_dir, make_docx
):
    project_id = _project(db_path)
    result = paper_service.ingest_docx(
        project_id, "a.docx", _docx(make_docx), db_path=db_path
    )
    document_id = result["document_id"]
    before = _row(db_path, document_id)["reference_detail_json"]

    _recompute(db_path, document_id)

    after = _row(db_path, document_id)
    assert after["reference_detail_json"] == before
    assert after["citation_sync"] == "synced"


def test_uncited_assessment_is_per_reference_with_numeric_citations(
    db_path, upload_dir, make_docx
):
    project_id = _project(db_path)
    data = _docx(
        make_docx,
        body=("[1] 只引用第一篇。",),
        entries=("[1] 甲", "[2] 乙"),
    )
    result = paper_service.ingest_docx(project_id, "a.docx", data, db_path=db_path)
    detail = _row(db_path, result["document_id"])["citation_detail"]

    by_seq = {item["seq_no"]: item for item in detail["uncited_assessments"]}
    assert by_seq[1]["conclusion"] == "cited"
    assert by_seq[2]["conclusion"] == "confirmed_uncited"
    assert by_seq[2]["finding_eligible"] is True
    assert detail["uncited_status"] == "confirmed"
    assert detail["uncited_conclusive"] is True


def test_uncited_assessment_with_numeric_and_author_year_mixed(
    db_path, upload_dir, make_docx
):
    project_id = _project(db_path)
    data = _docx(
        make_docx,
        body=("[1] 数字引用，另见（张三，2020）。",),
        entries=("[1] 甲", "[2] 乙"),
    )
    result = paper_service.ingest_docx(project_id, "a.docx", data, db_path=db_path)
    detail = _row(db_path, result["document_id"])["citation_detail"]

    by_seq = {item["seq_no"]: item for item in detail["uncited_assessments"]}
    assert by_seq[1]["conclusion"] == "cited"
    assert by_seq[2]["conclusion"] == "candidate_unsupported_format"
    assert detail["uncited_status"] == "unsupported_citation_formats"
    assert detail["status"] == "synced"


def test_uncited_assessment_with_numeric_and_superscript_mixed(
    db_path, upload_dir, make_docx
):
    project_id = _project(db_path)
    data = _docx(
        make_docx,
        body=("[1] 数字引用，另有上标。",),
        entries=("[1] 甲", "[2] 乙"),
        superscript_after=1,
    )
    result = paper_service.ingest_docx(project_id, "a.docx", data, db_path=db_path)
    detail = _row(db_path, result["document_id"])["citation_detail"]

    # 上标数字已纳入支持范围：上标 1 与方括号 [1] 都映射到同一条文献，未被引用的 [2] 可确认。
    assert detail["occurrence_count"] == 2
    assert detail["superscript_occurrence_count"] == 1
    assert detail["syntax"]["unsupported_signals"] == []
    by_seq = {item["seq_no"]: item for item in detail["uncited_assessments"]}
    assert by_seq[1]["conclusion"] == "cited"
    assert by_seq[2]["conclusion"] == "confirmed_uncited"
    assert detail["uncited_status"] == "confirmed"


# ---------------------------------------------------------------- 上标数字引用


def test_superscript_maps_to_existing_reference(db_path, upload_dir, make_docx):
    project_id = _project(db_path)
    data = _docx(
        make_docx,
        body=("研究结果表明",),
        entries=("[1] 张三. 论文 A. 2020.",),
        run_plans={1: [("研究结果表明", "normal"), ("1", "super")]},
    )
    result = paper_service.ingest_docx(project_id, "a.docx", data, db_path=db_path)
    assert result["citation_sync"] == "synced"

    detail = _row(db_path, result["document_id"])["citation_detail"]
    assert detail["superscript_occurrence_count"] == 1
    occurrence = detail["occurrences"][0]
    assert occurrence["pattern_kind"] == "superscript"
    assert occurrence["resolve_status"] == "matched"
    assert occurrence["reference_id"] is not None
    assert detail["uncited_status"] == "no_uncited_references"


def test_superscript_out_of_range_keeps_dangling_semantics(
    db_path, upload_dir, make_docx
):
    project_id = _project(db_path)
    data = _docx(
        make_docx,
        body=("结论见文献",),
        entries=("[1] 张三. 论文 A. 2020.",),
        run_plans={1: [("结论见文献", "normal"), ("9", "super")]},
    )
    result = paper_service.ingest_docx(project_id, "a.docx", data, db_path=db_path)
    assert result["citation_sync"] == "not_synced"

    detail = _row(db_path, result["document_id"])["citation_detail"]
    assert detail["reason_code"] == "dangling_citations"
    assert detail["dangling"][0]["ref_number"] == 9
    assert detail["dangling"][0]["resolve_status"] == "out_of_range"
    assert detail["dangling"][0]["pattern_kind"] == "superscript"


def test_superscript_and_bracket_share_mapping_without_duplicate_count(
    db_path, upload_dir, make_docx
):
    project_id = _project(db_path)
    data = _docx(
        make_docx,
        body=("[1] 另见",),
        entries=("[1] 甲", "[2] 乙"),
        run_plans={1: [("[1] 另见", "normal"), ("2", "super")]},
    )
    result = paper_service.ingest_docx(project_id, "a.docx", data, db_path=db_path)
    detail = _row(db_path, result["document_id"])["citation_detail"]

    assert detail["occurrence_count"] == 2
    assert detail["group_count"] == 2
    assert {item["pattern_kind"] for item in detail["occurrences"]} == {
        "single",
        "superscript",
    }
    assert detail["matched_occurrence_count"] == 2
    assert detail["uncited_status"] == "no_uncited_references"


def test_superscript_counts_towards_cited_assessment(db_path, upload_dir, make_docx):
    project_id = _project(db_path)
    data = _docx(
        make_docx,
        body=("第一处 [1]，第二处",),
        entries=("[1] 甲", "[2] 乙"),
        run_plans={1: [("第一处 [1]，第二处", "normal"), ("2", "super")]},
    )
    result = paper_service.ingest_docx(project_id, "a.docx", data, db_path=db_path)
    detail = _row(db_path, result["document_id"])["citation_detail"]

    by_seq = {item["seq_no"]: item for item in detail["uncited_assessments"]}
    assert by_seq[2]["conclusion"] == "cited"
    assert detail["uncited_status"] == "no_uncited_references"
    assert detail["uncited_conclusive"] is True


def test_unreliable_superscript_stays_candidate(db_path, upload_dir, make_docx):
    project_id = _project(db_path)
    data = _docx(
        make_docx,
        body=("[1] 另见上标",),
        entries=("[1] 甲", "[2] 乙"),
        run_plans={1: [("[1] 另见上标", "normal"), ("2023", "super")]},
    )
    result = paper_service.ingest_docx(project_id, "a.docx", data, db_path=db_path)
    detail = _row(db_path, result["document_id"])["citation_detail"]

    assert detail["superscript_occurrence_count"] == 0
    assert detail["superscript_signal_count"] == 1
    assert [
        item["kind"] for item in detail["syntax"]["unsupported_signals"]
    ] == ["superscript_number"]
    by_seq = {item["seq_no"]: item for item in detail["uncited_assessments"]}
    assert by_seq[2]["conclusion"] == "candidate_unsupported_format"
    assert detail["uncited_status"] == "unsupported_citation_formats"
    # 不可靠上标不产生引用，方括号 [1] 仍正常映射，状态不受影响。
    assert detail["status"] == "synced"


def test_author_year_signal_prevents_complete_no_uncited_claim(
    db_path, upload_dir, make_docx
):
    project_id = _project(db_path)
    data = _docx(
        make_docx,
        body=("[1] 同一文献另见（张三，2020）。",),
        entries=("[1] 甲",),
    )
    result = paper_service.ingest_docx(project_id, "a.docx", data, db_path=db_path)
    detail = _row(db_path, result["document_id"])["citation_detail"]

    assert detail["uncited_assessments"][0]["conclusion"] == "cited"
    # 作者—年份信号属于未支持格式：即使逐条均已引用，也不能宣称完整结论。
    assert detail["uncited_status"] == "insufficient_information"
    assert detail["uncited_reason"] == "review_not_adequate"
    assert detail["review_adequate"] is False
    assert "unsupported_citation_formats" in detail["review_reasons"]
    assert detail["uncited_conclusive"] is False
    assert detail["uncited_summary"]["cited"] == 1


def test_all_cited_with_complete_conditions_is_adequate_no_uncited(
    db_path, upload_dir, make_docx
):
    project_id = _project(db_path)
    data = _docx(
        make_docx,
        body=("第一段 [1]。",),
        entries=("[1] 甲",),
    )
    result = paper_service.ingest_docx(project_id, "a.docx", data, db_path=db_path)
    detail = _row(db_path, result["document_id"])["citation_detail"]

    assert detail["uncited_status"] == "no_uncited_references"
    assert detail["review_adequate"] is True
    assert detail["review_reasons"] == []
    assert detail["uncited_summary"]["cited"] == 1
    assert detail["uncited_summary"]["confirmed"] == 0
    assert detail["uncited_summary"]["candidate"] == 0
    assert detail["uncited_summary"]["invalid"] == 0
    assert detail["document_assessment"]["status"] == "no_uncited_references"
    assert detail["uncited_conclusive"] is True


def test_partially_mapped_citations_make_uncited_candidates(
    db_path, upload_dir, make_docx
):
    project_id = _project(db_path)
    data = _docx(
        make_docx,
        body=("[1] 与 [5]。",),
        entries=("[1] 甲", "[2] 乙", "[3] 丙"),
    )
    result = paper_service.ingest_docx(project_id, "a.docx", data, db_path=db_path)
    detail = _row(db_path, result["document_id"])["citation_detail"]

    by_seq = {item["seq_no"]: item for item in detail["uncited_assessments"]}
    assert by_seq[1]["conclusion"] == "cited"
    assert by_seq[2]["conclusion"] == "candidate_mapping"
    assert by_seq[3]["conclusion"] == "candidate_mapping"
    assert detail["uncited_status"] == "mapping_uncertain"


def test_explained_reference_is_exempt_in_per_reference_assessment():
    from parsers import citation_parser

    active = [
        {"reference_id": 1, "seq_no": 1, "raw_text": "[1] 甲"},
        {"reference_id": 2, "seq_no": 2, "raw_text": "[2] 乙"},
    ]
    assessments = citation_parser.assess_uncited_references(
        active,
        {1},
        body_coverage=True,
        syntax_status="sufficient",
        numbering_ok=True,
        mapping_complete=True,
        unsupported_format_count=0,
        explained_reference_ids={2},
    )
    by_id = {item["reference_id"]: item for item in assessments}
    assert by_id[1]["conclusion"] == "cited"
    assert by_id[2]["conclusion"] == "explained_exempt"
    assert by_id[2]["finding_eligible"] is False


def test_uncited_status_only_explained_is_not_confirmed():
    assessments = [{"conclusion": "explained_exempt"}]
    assert sync_service._uncited_status(assessments, True) == "insufficient_information"
    assert sync_service._uncited_reason(
        assessments, "insufficient_information", True
    ) == "explanation_link_not_connected"


def test_uncited_status_confirmed_and_candidate_coexist():
    assessments = [
        {"conclusion": "confirmed_uncited"},
        {"conclusion": "candidate_mapping"},
    ]
    assert sync_service._uncited_status(assessments, False) == "confirmed"
    summary = sync_service._uncited_summary(assessments)
    assert summary["confirmed"] == 1
    assert summary["candidate"] == 1


def test_uncited_status_empty_and_all_invalid_are_insufficient():
    assert sync_service._uncited_status([], False) == "insufficient_information"
    assert sync_service._uncited_status(
        [{"conclusion": "invalid_reference"}], False
    ) == "insufficient_information"


def test_review_adequate_requires_complete_machine_conditions():
    confirmed = [{"conclusion": "confirmed_uncited"}]
    assert sync_service._review_reasons(
        confirmed,
        coverage_ok=True,
        syntax_status="sufficient",
        numbering_issues=[],
        dangling=[],
        unsupported_signals=[],
    ) == []

    reasons = sync_service._review_reasons(
        [{"conclusion": "confirmed_uncited"}, {"conclusion": "invalid_reference"}],
        coverage_ok=True,
        syntax_status="sufficient",
        numbering_issues=[],
        dangling=[],
        unsupported_signals=[],
    )
    assert "invalid_reference_present" in reasons
    assert sync_service._uncited_status(confirmed, False) == "confirmed"

    assert sync_service._review_reasons(
        [],
        coverage_ok=True,
        syntax_status="sufficient",
        numbering_issues=[],
        dangling=[],
        unsupported_signals=[],
    ) == ["empty_reference_list"]


def test_review_reasons_keep_cited_and_confirmed_facts():
    mixed = [{"conclusion": "cited"}, {"conclusion": "invalid_reference"}]
    reasons = sync_service._review_reasons(
        mixed,
        coverage_ok=True,
        syntax_status="sufficient",
        numbering_issues=[],
        dangling=[],
        unsupported_signals=[],
    )
    assert "invalid_reference_present" in reasons
    summary = sync_service._uncited_summary(mixed)
    assert summary["cited"] == 1
    assert summary["invalid"] == 1
    assert sync_service._uncited_status(mixed, False) == "insufficient_information"


def test_invalid_reference_is_assessed_not_silently_skipped():
    from parsers import citation_parser

    assessments = citation_parser.assess_uncited_references(
        [{"reference_id": 1, "seq_no": None, "raw_text": ""}],
        set(),
        body_coverage=True,
        syntax_status="sufficient",
        numbering_ok=True,
        mapping_complete=True,
        unsupported_format_count=0,
    )
    assert assessments[0]["conclusion"] == "invalid_reference"
    assert assessments[0]["finding_eligible"] is False


def test_empty_reference_list_is_insufficient_information(db_path, upload_dir, make_docx):
    project_id = _project(db_path)
    data = _docx(make_docx, body=("正文没有引用。",), entries=())
    result = paper_service.ingest_docx(project_id, "a.docx", data, db_path=db_path)
    detail = _row(db_path, result["document_id"])["citation_detail"]

    assert detail["uncited_summary"]["total"] == 0
    assert detail["uncited_status"] == "insufficient_information"
    assert detail["uncited_reason"] == "empty_reference_list"
    assert detail["uncited_conclusive"] is False
    assert detail["explanation_link"]["connected"] is False


# ---------------------------------------------------------------- 作者—年份制边界


def _finding_count(db_path, project_id: int) -> int:
    def _read(conn):
        return conn.execute(
            "SELECT COUNT(*) FROM findings WHERE project_id = ?", (project_id,)
        ).fetchone()[0]

    return db.read_transaction(_read, db_path=db_path)


def test_author_year_only_is_unsupported_diagnosis_with_position(
    db_path, upload_dir, make_docx
):
    project_id = _project(db_path)
    data = _docx(
        make_docx,
        body=("本文采用（张三，2020）的观点。",),
        entries=("[1] 甲", "[2] 乙"),
    )
    result = paper_service.ingest_docx(project_id, "a.docx", data, db_path=db_path)

    # 不支持格式不是错误，也不能被静默忽略：citation_sync 仍按“无数字引用”判 synced，
    # 但文档级 review_adequate 必须降低，且不得宣称 no_uncited_references。
    assert result["citation_sync"] == "synced"
    detail = _row(db_path, result["document_id"])["citation_detail"]
    assert detail["occurrence_count"] == 0
    assert detail["uncited_status"] == "unsupported_citation_formats"
    assert detail["uncited_status"] != "no_uncited_references"
    assert detail["review_adequate"] is False
    assert "unsupported_citation_formats" in detail["review_reasons"]
    assert detail["uncited_conclusive"] is False

    signals = detail["syntax"]["unsupported_signals"]
    assert [(item["kind"], item["paragraph_index"]) for item in signals] == [
        ("author_year_like", 1)
    ]
    assert signals[0]["label"] == "疑似作者—年份"
    assert detail["coverage"]["unsupported_notes"]
    assert all(
        item["conclusion"] == "candidate_unsupported_format"
        for item in detail["uncited_assessments"]
    )
    assert detail["uncited_summary"]["confirmed"] == 0
    assert _finding_count(db_path, project_id) == 0


def test_unsupported_format_keeps_uncited_as_candidates_not_confirmed(
    db_path, upload_dir, make_docx
):
    project_id = _project(db_path)
    data = _docx(
        make_docx,
        body=("数字引用 [1]，另见（李四，2019）。",),
        entries=("[1] 甲", "[2] 乙", "[3] 丙"),
    )
    result = paper_service.ingest_docx(project_id, "a.docx", data, db_path=db_path)

    detail = _row(db_path, result["document_id"])["citation_detail"]
    by_seq = {item["seq_no"]: item for item in detail["uncited_assessments"]}
    assert by_seq[1]["conclusion"] == "cited"
    assert by_seq[2]["conclusion"] == "candidate_unsupported_format"
    assert by_seq[3]["conclusion"] == "candidate_unsupported_format"
    assert detail["uncited_summary"]["cited"] == 1
    assert detail["uncited_summary"]["confirmed"] == 0
    assert detail["uncited_summary"]["candidate"] == 2
    assert detail["uncited_status"] == "unsupported_citation_formats"
    assert detail["uncited_status"] != "no_uncited_references"
    assert detail["review_adequate"] is False
    assert _finding_count(db_path, project_id) == 0


def test_incomplete_citation_token_is_preserved_and_blocks_confirmation(
    db_path, upload_dir, make_docx
):
    project_id = _project(db_path)
    data = _docx(
        make_docx,
        body=("引用不完整 [1-]。",),
        entries=("[1] 甲", "[2] 乙"),
    )
    result = paper_service.ingest_docx(project_id, "a.docx", data, db_path=db_path)
    assert result["citation_sync"] == "not_synced"

    detail = _row(db_path, result["document_id"])["citation_detail"]
    assert detail["reason_code"] == "parse_errors_present"
    issue = detail["issues"][0]
    assert issue["code"] == "incomplete_token"
    assert issue["raw_token"] == "[1-]"
    assert issue["paragraph_index"] == 1
    assert issue["char_start"] == 6
    assert issue["char_end"] == 10
    assert "message" in issue

    assert detail["review_adequate"] is False
    assert "syntax_insufficient" in detail["review_reasons"]
    assert detail["uncited_status"] == "citation_parse_uncertain"
    assert detail["uncited_status"] != "no_uncited_references"
    assert all(
        item["conclusion"] == "candidate_parse_uncertain"
        for item in detail["uncited_assessments"]
    )
    assert detail["uncited_summary"]["confirmed"] == 0
    assert _finding_count(db_path, project_id) == 0


def test_numbering_unreliable_makes_uncited_candidates_not_confirmed():
    from parsers import citation_parser

    active = [
        {"reference_id": 1, "seq_no": 1, "raw_text": "[1] 甲"},
        {"reference_id": 2, "seq_no": 2, "raw_text": "[2] 乙"},
    ]
    assessments = citation_parser.assess_uncited_references(
        active,
        set(),
        body_coverage=True,
        syntax_status="sufficient",
        numbering_ok=False,
        mapping_complete=True,
        unsupported_format_count=0,
    )
    assert {item["conclusion"] for item in assessments} == {"candidate_numbering"}
    assert all(item["finding_eligible"] is False for item in assessments)
    assert sync_service._uncited_status(assessments, False) == "numbering_unreliable"
    reasons = sync_service._review_reasons(
        assessments,
        coverage_ok=True,
        syntax_status="sufficient",
        numbering_issues=[{"code": "numbering_duplicate"}],
        dangling=[],
        unsupported_signals=[],
    )
    assert "numbering_unreliable" in reasons


def test_real_schema_prevents_duplicate_or_null_numbering(db_path, upload_dir, make_docx):
    """真实管线无法产生“编号重复/空编号”：由唯一索引与触发器阻断。

    因此“文献编号映射不可靠”只能在本函数层验证；不通过删约束或改 gate 制造场景。
    """

    project_id = _project(db_path)
    result = paper_service.ingest_docx(
        project_id,
        "a.docx",
        _docx(make_docx, entries=("[1] 甲", "[2] 乙")),
        db_path=db_path,
    )
    document_id = result["document_id"]

    with pytest.raises(sqlite3.IntegrityError):
        db.write_transaction(
            lambda conn: conn.execute(
                'UPDATE "references" SET seq_no = 1 WHERE document_id = ? AND seq_no = 2',
                (document_id,),
            ),
            db_path=db_path,
        )
    with pytest.raises(sqlite3.IntegrityError):
        db.write_transaction(
            lambda conn: conn.execute(
                'UPDATE "references" SET seq_no = NULL WHERE document_id = ? AND seq_no = 2',
                (document_id,),
            ),
            db_path=db_path,
        )

    detail = _recompute(db_path, document_id)
    assert detail["numbering"]["valid"] is True
    assert detail["numbering"]["issues"] == []
