"""两种同步状态映射与独立性测试（PDR 10.3、10.4；TEST_PLAN 6.2 / SY1–SY5）。

每个用例同时断言数据库字段与页面视图模型，避免"状态只是页面文案"。
"""

from __future__ import annotations

import json

from database import db
from parsers import reference_list_matcher
from services import paper_service, reference_service, project_service, sync_service
from ui import view_models


def _project(db_path, title="同步状态测试") -> int:
    return project_service.create_project(title, db_path=db_path)


def _docx(make_docx, entries=("[1] 张三. 论文 A. 2020.", "[2] 李四. 论文 B. 2021.")):
    paragraphs = [("论文", None), ("参考文献", "Heading 1")]
    paragraphs.extend((entry, None) for entry in entries)
    return make_docx(paragraphs)


def _document_row(db_path, document_id):
    def _read(conn):
        row = conn.execute(
            """SELECT citation_sync, reference_list_sync,
                      reference_list_sync_detail_json
               FROM documents WHERE id = ?""",
            (document_id,),
        ).fetchone()
        return {
            "citation_sync": row[0],
            "reference_list_sync": row[1],
            "reference_list_sync_detail_json": row[2],
        }

    return db.read_transaction(_read, db_path=db_path)


def _active_rows(db_path, document_id):
    def _read(conn):
        return [
            {"id": row[0], "seq_no": row[1], "raw_text": row[2]}
            for row in conn.execute(
                """SELECT id, seq_no, raw_text FROM "references"
                   WHERE document_id = ? AND deleted_at IS NULL ORDER BY seq_no""",
                (document_id,),
            ).fetchall()
        ]

    return db.read_transaction(_read, db_path=db_path)


def _recompute(db_path, document_id):
    return db.write_transaction(
        lambda conn: sync_service.recompute_reference_list_sync(conn, document_id),
        db_path=db_path,
    )


def _append(db_path, document_id, text="[3] 王五. 论文 C. 2022."):
    return reference_service.append_reference(
        document_id, {"raw_text": text}, "student", db_path=db_path
    )


# ---------------------------------------------------------------- 状态映射


def test_all_matched_maps_to_synced_with_page_and_db(db_path, upload_dir, make_docx):
    project_id = _project(db_path)
    result = paper_service.ingest_docx(project_id, "a.docx", _docx(make_docx), db_path=db_path)

    row = _document_row(db_path, result["document_id"])
    assert row["reference_list_sync"] == "synced"
    detail = json.loads(row["reference_list_sync_detail_json"])
    assert detail["reason_code"] == "all_matched"
    assert detail["status_label"] == "一致（机械检查）"

    page = paper_service.get_project_paper(project_id, db_path=db_path)
    assert page["document"]["reference_list_sync"] == "synced"
    display = view_models.status_display(
        page["document"]["reference_list_sync"],
        reason_code=page["detail"]["reason_code"],
    )
    assert display["tone"] == "green"


def test_system_only_difference_maps_to_not_synced(db_path, upload_dir, make_docx):
    project_id = _project(db_path)
    result = paper_service.ingest_docx(project_id, "a.docx", _docx(make_docx), db_path=db_path)
    _append(db_path, result["document_id"])

    row = _document_row(db_path, result["document_id"])
    assert row["reference_list_sync"] == "not_synced"
    detail = json.loads(row["reference_list_sync_detail_json"])
    assert detail["reason_code"] == "differences_found"
    assert detail["category_counts"]["system_only"] == 1

    page = paper_service.get_project_paper(project_id, db_path=db_path)
    counts = view_models.category_counts(page["detail"])
    assert counts["system_only"] == 1
    rows = view_models.difference_rows(page["detail"])
    assert any("系统多出" in row["差异类型"] for row in rows)
    assert not any("文献内容错误" in str(row) for row in rows)


def test_unresolved_only_maps_to_not_synced_and_never_text_mismatch(
    db_path, upload_dir, make_docx
):
    project_id = _project(db_path)
    data = _docx(make_docx, entries=("[1] 张三. 论文 A. 2020.",))
    result = paper_service.ingest_docx(project_id, "a.docx", data, db_path=db_path)

    # 系统侧文本被改成完全不同：同位置但无独立身份依据 → unresolved。
    db.write_transaction(
        lambda conn: conn.execute(
            """UPDATE "references" SET raw_text = ?, confirmed_text = ?
               WHERE document_id = ?""",
            ("[1] 李四. 论文 Z. 2019.", "[1] 李四. 论文 Z. 2019.", result["document_id"]),
        ),
        db_path=db_path,
    )
    detail = _recompute(db_path, result["document_id"])

    assert detail["status"] == "not_synced"
    assert detail["reason_code"] == "unresolved_only"
    assert detail["category_counts"][reference_list_matcher.CATEGORY_UNRESOLVED] == 1
    assert detail["category_counts"][reference_list_matcher.CATEGORY_TEXT_MISMATCH] == 0

    row = _document_row(db_path, result["document_id"])
    assert json.loads(row["reference_list_sync_detail_json"])["reason_code"] == "unresolved_only"


def test_coverage_insufficient_is_unknown_and_never_downgraded_by_differences(
    db_path, upload_dir, make_docx
):
    project_id = _project(db_path)
    data = make_docx(
        [
            ("论文", None),
            ("参考文献", "Heading 1"),
            ("[1] 张三. 论文 A. 2020.", None),
        ],
        textbox_at=2,
    )
    result = paper_service.ingest_docx(project_id, "a.docx", data, db_path=db_path)
    assert result["reference_list_sync"] == "unknown"

    # 追加系统条目造成 system_only 差异，但覆盖不足优先级更高，仍为 unknown。
    _append(db_path, result["document_id"])
    row = _document_row(db_path, result["document_id"])
    assert row["reference_list_sync"] == "unknown"
    detail = json.loads(row["reference_list_sync_detail_json"])
    assert detail["reason_code"] == "coverage_insufficient"
    assert detail["coverage"]["sufficient"] is False


def test_section_not_found_is_unknown_with_distinct_reason(
    db_path, upload_dir, make_docx
):
    project_id = _project(db_path)
    data = make_docx(
        [("论文", None), ("引用文献", "Heading 1"), ("[1] 张三. 论文 A.", None)]
    )
    result = paper_service.ingest_docx(project_id, "a.docx", data, db_path=db_path)

    row = _document_row(db_path, result["document_id"])
    assert row["reference_list_sync"] == "unknown"
    detail = json.loads(row["reference_list_sync_detail_json"])
    assert detail["reason_code"] == "section_not_found"

    page = paper_service.get_project_paper(project_id, db_path=db_path)
    display = view_models.status_display(
        page["document"]["reference_list_sync"], reason_code=page["detail"]["reason_code"]
    )
    assert display["tone"] == "gray"
    assert display["reason"] != view_models.status_display(
        "unknown", reason_code="coverage_insufficient"
    )["reason"]


# ---------------------------------------------------------------- 独立性


def test_manual_reorder_changes_citation_only(db_path, upload_dir, make_docx):
    project_id = _project(db_path)
    result = paper_service.ingest_docx(project_id, "a.docx", _docx(make_docx), db_path=db_path)
    document_id = result["document_id"]
    assert _document_row(db_path, document_id)["reference_list_sync"] == "synced"

    rows = _active_rows(db_path, document_id)
    ordered = [rows[1]["id"], rows[0]["id"]]
    reference_service.reorder_references(document_id, ordered, "student", db_path=db_path)

    row = _document_row(db_path, document_id)
    assert row["citation_sync"] == "not_synced"
    # 集合未变：重算后仍可 synced（两种状态独立）。
    assert row["reference_list_sync"] == "synced"


def test_append_keeps_citation_and_updates_reference_list(db_path, upload_dir, make_docx):
    project_id = _project(db_path)
    result = paper_service.ingest_docx(project_id, "a.docx", _docx(make_docx), db_path=db_path)
    document_id = result["document_id"]
    assert _document_row(db_path, document_id)["citation_sync"] == "synced"

    append_result = _append(db_path, document_id)
    assert append_result["citation_sync"] == "synced"
    assert append_result["reference_list_sync"] == "not_synced"

    row = _document_row(db_path, document_id)
    assert row["citation_sync"] == "synced"
    assert row["reference_list_sync"] == "not_synced"


def test_operations_never_turn_unknown_reference_list_into_synced(
    db_path, upload_dir, make_docx
):
    project_id = _project(db_path)
    data = make_docx(
        [("论文", None), ("引用文献", "Heading 1"), ("[1] 张三. 论文 A.", None)]
    )
    result = paper_service.ingest_docx(project_id, "a.docx", data, db_path=db_path)
    document_id = result["document_id"]
    assert _document_row(db_path, document_id)["reference_list_sync"] == "unknown"

    _append(db_path, document_id)
    assert _document_row(db_path, document_id)["reference_list_sync"] == "unknown"

    rows = _active_rows(db_path, document_id)
    reference_service.delete_reference(
        document_id, rows[0]["id"], "student", db_path=db_path
    )
    row = _document_row(db_path, document_id)
    assert row["reference_list_sync"] == "unknown"
    assert json.loads(row["reference_list_sync_detail_json"])["reason_code"] == "section_not_found"


def test_direct_state_writes_do_not_touch_the_other_state(db_path, upload_dir, make_docx):
    project_id = _project(db_path)
    result = paper_service.ingest_docx(project_id, "a.docx", _docx(make_docx), db_path=db_path)
    document_id = result["document_id"]

    db.write_transaction(
        lambda conn: sync_service.mark_citation_not_synced(conn, document_id, "op-manual"),
        db_path=db_path,
    )
    row = _document_row(db_path, document_id)
    assert row["citation_sync"] == "not_synced"
    assert row["reference_list_sync"] == "synced"
    detail_before = json.loads(row["reference_list_sync_detail_json"])

    _recompute(db_path, document_id)
    row = _document_row(db_path, document_id)
    assert row["citation_sync"] == "not_synced"
    assert row["reference_list_sync"] == "synced"
    detail_after = json.loads(row["reference_list_sync_detail_json"])
    for key in ("status", "reason_code", "counts", "category_counts", "differences"):
        assert detail_after[key] == detail_before[key]


def test_view_models_keep_two_states_separate_and_distinct_wording():
    assert view_models.sync_warnings("unknown", "synced") == [
        "正文引用与当前参考文献列表可能不一致"
    ]
    assert view_models.sync_warnings("synced", "unknown") == [
        "参考文献章节与系统列表可能不一致"
    ]
    assert view_models.sync_warnings("not_synced", "not_synced") == [
        "正文引用与当前参考文献列表可能不一致",
        "参考文献章节与系统列表可能不一致",
    ]

    unresolved = view_models.status_display("not_synced", reason_code="unresolved_only")
    differences = view_models.status_display("not_synced", reason_code="differences_found")
    assert unresolved["reason"] != differences["reason"]
    assert "无法唯一确定" in unresolved["reason"]
    assert "文献内容错误" not in unresolved["reason"] + differences["reason"]
