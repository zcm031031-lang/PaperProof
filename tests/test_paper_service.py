"""DOCX 上传与解析服务测试：同时断言数据库行、审计与页面展示数据。"""

from __future__ import annotations

import json

import pytest

from database import db
from parsers import docx_parser
from repositories import document_repo
from services import paper_service, project_service
from ui import view_models


def _seed_project(db_path) -> int:
    return project_service.create_project("阶段二测试论文", db_path=db_path)


def _docx(make_docx, entries=("[1] 张三. 论文 A. 2020.", "[2] 李四. 论文 B. 2021.")):
    paragraphs = [("阶段二测试论文", None), ("参考文献", "Heading 1")]
    paragraphs.extend((entry, None) for entry in entries)
    return make_docx(paragraphs)


def test_ingest_success_persists_document_references_and_audit(
    db_path, upload_dir, make_docx, conn
):
    project_id = _seed_project(db_path)
    result = paper_service.ingest_docx(
        project_id, "论文.docx", _docx(make_docx), db_path=db_path
    )

    assert result["parse_status"] == "success"
    assert result["reference_count"] == 2
    assert result["citation_sync"] == "synced"
    assert result["citation_detail"]["reason_code"] != "metadata_unavailable"
    assert result["reference_list_sync"] == "synced"

    document = conn.execute(
        """SELECT content_text, outline_json, para_map_json, scan_coverage_json,
                  citation_sync, reference_list_sync, is_current
           FROM documents WHERE id = ?""",
        (result["document_id"],),
    ).fetchone()
    assert "参考文献" in document[0]
    assert json.loads(document[1])[0]["title"] == "参考文献"
    para_map = json.loads(document[2])
    assert any(item["text"] == "参考文献" for item in para_map)
    coverage = json.loads(document[3])
    assert coverage["declared"] is True
    assert coverage["reference_section_detected"] is True
    assert document[4] == "synced"
    assert document[5] == "synced"
    assert document[6] == 1

    references = conn.execute(
        """SELECT seq_no, raw_text, origin FROM "references"
           WHERE document_id = ? ORDER BY seq_no""",
        (result["document_id"],),
    ).fetchall()
    assert [row[0] for row in references] == [1, 2]
    assert references[0][2] == "auto"

    audit = conn.execute(
        """SELECT old_seq, new_seq, reason FROM reference_number_changes
           WHERE document_id = ? ORDER BY new_seq""",
        (result["document_id"],),
    ).fetchall()
    assert audit == [(None, 1, "initial"), (None, 2, "initial")]

    # 页面展示数据：解析状态与同步状态必须同时可见。
    page = paper_service.get_project_paper(project_id, db_path=db_path)
    status = view_models.parse_status_display(
        page["document"]["parse_status"], page["document"]["parse_message"]
    )
    assert status["tone"] == "green"
    assert view_models.coverage_warnings(page["coverage"]) == []
    assert page["document"]["reference_list_sync"] == "synced"


def test_ingest_failure_is_explicit_and_not_silent(db_path, upload_dir, conn):
    project_id = _seed_project(db_path)
    result = paper_service.ingest_docx(
        project_id, "坏文件.docx", b"not a docx", db_path=db_path
    )

    assert result["parse_status"] == "failed"
    assert "解析失败" in result["parse_message"]
    assert result["reference_count"] == 0
    assert result["reference_list_sync"] == "unknown"

    row = conn.execute(
        """SELECT parse_status, parse_message, content_text, reference_list_sync
           FROM documents WHERE id = ?""",
        (result["document_id"],),
    ).fetchone()
    assert row[0] == "failed"
    assert "解析失败" in row[1]
    assert row[2] is None
    assert row[3] == "unknown"

    display = view_models.parse_status_display(row[0], row[1])
    assert display["tone"] == "red"
    assert "解析失败" in display["title"]


def test_coverage_insufficient_is_partial_and_reference_sync_unknown(
    db_path, upload_dir, make_docx, conn
):
    project_id = _seed_project(db_path)
    data = make_docx(
        [
            ("阶段二测试论文", None),
            ("参考文献", "Heading 1"),
            ("[1] 张三. 论文 A. 2020.", None),
        ],
        textbox_at=2,
    )
    result = paper_service.ingest_docx(project_id, "文本框.docx", data, db_path=db_path)

    assert result["parse_status"] == "partial"
    assert "覆盖不足" in result["parse_message"]
    assert result["reference_list_sync"] == "unknown"
    assert result["reference_list_sync_reason"] == "coverage_insufficient"

    row = conn.execute(
        "SELECT parse_status, reference_list_sync, scan_coverage_json FROM documents WHERE id = ?",
        (result["document_id"],),
    ).fetchone()
    assert row[0] == "partial"
    assert row[1] == "unknown"
    coverage = json.loads(row[2])
    assert coverage["section_coverage_sufficient"] is False
    assert coverage["section_affecting_unsupported"]

    page = paper_service.get_project_paper(project_id, db_path=db_path)
    warnings = view_models.coverage_warnings(page["coverage"])
    assert any("影响参考文献章节判定" in item for item in warnings)


def test_reference_section_not_found_is_partial_and_unknown(
    db_path, upload_dir, make_docx, conn
):
    project_id = _seed_project(db_path)
    data = make_docx(
        [
            ("阶段二测试论文", None),
            ("引用文献", "Heading 1"),
            ("[1] 张三. 论文 A. 2020.", None),
        ]
    )
    result = paper_service.ingest_docx(project_id, "未识别.docx", data, db_path=db_path)

    assert result["parse_status"] == "partial"
    assert "未识别到参考文献章节" in result["parse_message"]
    assert result["reference_list_sync"] == "unknown"
    assert result["reference_list_sync_reason"] == "section_not_found"
    assert conn.execute(
        'SELECT COUNT(*) FROM "references" WHERE document_id = ?',
        (result["document_id"],),
    ).fetchone()[0] == 0


def test_reupload_creates_new_version_and_does_not_inherit_status(
    db_path, upload_dir, make_docx, conn
):
    project_id = _seed_project(db_path)
    data = _docx(make_docx)
    first = paper_service.ingest_docx(project_id, "v1.docx", data, db_path=db_path)

    # 让旧版本变为 not_synced，验证新版本不会继承。
    from services import reference_service

    rows = conn.execute(
        'SELECT id FROM "references" WHERE document_id = ? ORDER BY seq_no',
        (first["document_id"],),
    ).fetchall()
    reference_service.delete_reference(
        first["document_id"], rows[0][0], "student", db_path=db_path
    )
    assert conn.execute(
        "SELECT reference_list_sync FROM documents WHERE id = ?",
        (first["document_id"],),
    ).fetchone()[0] == "not_synced"

    second = paper_service.ingest_docx(project_id, "v2.docx", data, db_path=db_path)

    assert second["document_id"] != first["document_id"]
    assert second["citation_sync"] == "synced"
    assert second["reference_list_sync"] == "synced"
    # 保护性断言：旧版本状态必须保持不变，新版本必须完成真实检查而非默认值。
    old_citation, old_detail = conn.execute(
        "SELECT citation_sync, citation_sync_detail_json FROM documents WHERE id = ?",
        (first["document_id"],),
    ).fetchone()
    assert old_citation == "not_synced"
    assert json.loads(old_detail)["stale"] is True
    new_detail = json.loads(
        conn.execute(
            "SELECT citation_sync_detail_json FROM documents WHERE id = ?",
            (second["document_id"],),
        ).fetchone()[0]
    )
    assert new_detail["reason_code"] != "metadata_unavailable"
    assert new_detail["coverage"]["sufficient"] is True
    assert conn.execute(
        "SELECT citation_sync_checked_at FROM documents WHERE id = ?",
        (second["document_id"],),
    ).fetchone()[0]
    old_current, new_current = conn.execute(
        "SELECT id, is_current FROM documents WHERE id IN (?, ?) ORDER BY id",
        (first["document_id"], second["document_id"]),
    ).fetchall()
    assert old_current == (first["document_id"], 0)
    assert new_current == (second["document_id"], 1)

def test_stale_version_aborts_and_removes_upload(
    db_path, upload_dir, make_docx, monkeypatch, conn
):
    project_id = _seed_project(db_path)
    monkeypatch.setattr(paper_service, "get_current_document_id", lambda *args, **kwargs: 999)

    with pytest.raises(paper_service.StaleDocumentVersionError):
        paper_service.ingest_docx(
            project_id, "stale.docx", _docx(make_docx), db_path=db_path
        )

    assert conn.execute("SELECT COUNT(*) FROM documents").fetchone()[0] == 0
    if upload_dir.exists():
        assert not any(upload_dir.rglob("*.docx"))


def test_version_change_during_parse_aborts_without_partial_write(
    db_path, upload_dir, make_docx, monkeypatch, conn
):
    """解析开始后版本被并发更新：旧解析结果不得写入，也不得留下半提交行。"""

    project_id = _seed_project(db_path)
    original_parse = docx_parser.parse_docx_bytes
    state = {"interleaved": False}

    inner_data = _docx(
        make_docx, entries=("[1] 内层. 论文 X. 2020.",)
    )

    def racing_parse(data):
        if not state["interleaved"]:
            state["interleaved"] = True
            # 模拟解析期间另一个请求上传了新版本并提交成功。
            paper_service.ingest_docx(
                project_id, "inner.docx", inner_data, db_path=db_path
            )
        return original_parse(data)

    monkeypatch.setattr(docx_parser, "parse_docx_bytes", racing_parse)

    with pytest.raises(paper_service.StaleDocumentVersionError):
        paper_service.ingest_docx(
            project_id, "outer.docx", _docx(make_docx), db_path=db_path
        )

    documents = conn.execute(
        "SELECT original_filename, is_current FROM documents ORDER BY id"
    ).fetchall()
    assert documents == [("inner.docx", 1)]
    assert conn.execute('SELECT COUNT(*) FROM "references"').fetchone()[0] == 1
    assert (
        conn.execute("SELECT COUNT(*) FROM reference_number_changes").fetchone()[0] == 1
    )
    # 外层上传文件必须清理，仅保留内层版本的文件副本。
    assert len(list(upload_dir.rglob("*.docx"))) == 1

    page = paper_service.get_project_paper(project_id, db_path=db_path)
    assert page["document"]["original_filename"] == "inner.docx"
    assert page["document"]["reference_list_sync"] == "synced"


def test_unsupported_extension_is_rejected(db_path, upload_dir):
    project_id = _seed_project(db_path)
    with pytest.raises(paper_service.UnsupportedFileError):
        paper_service.ingest_docx(project_id, "论文.pdf", b"%PDF", db_path=db_path)


def test_empty_document_fails_explicitly(db_path, upload_dir):
    project_id = _seed_project(db_path)
    with pytest.raises(paper_service.UnsupportedFileError):
        paper_service.ingest_docx(project_id, "空.docx", b"", db_path=db_path)


def test_parser_parses_table_inside_reference_section(make_docx):
    data = make_docx(
        [
            ("论文", None),
            ("参考文献", "Heading 1"),
            ("[1] 张三. 论文 A.", None),
        ],
        table_after=2,
    )
    parsed = docx_parser.parse_docx_bytes(data)
    assert parsed["ok"] is True
    # 简单表格可完整读取，不得仅因章节内存在表格就判覆盖不足。
    assert parsed["scan_coverage"]["section_coverage_sufficient"] is True
    assert parsed["scan_coverage"]["unsupported"]["tables_fully_parsed"] == 1
    assert any(item.get("source") == "table" for item in parsed["para_map"])


def test_supplement_upload_does_not_demote_current_main(
    db_path, upload_dir, make_docx
):
    project_id = _seed_project(db_path)
    data = make_docx(
        [
            ("论文", None),
            ("参考文献", "Heading 1"),
            ("[1] 张三. 论文 A.", None),
        ]
    )
    first = paper_service.ingest_docx(project_id, "a.docx", data, db_path=db_path)
    second = paper_service.ingest_docx(project_id, "b.docx", data, db_path=db_path)
    supplement = paper_service.ingest_docx(
        project_id, "supplement.docx", data, role="supplement", db_path=db_path
    )

    rows = db.read_transaction(
        lambda conn: {
            row[0]: (row[1], row[2])
            for row in conn.execute(
                "SELECT id, role, is_current FROM documents WHERE project_id = ?",
                (project_id,),
            ).fetchall()
        },
        db_path=db_path,
    )
    assert rows[first["document_id"]] == ("main", 0)
    assert rows[second["document_id"]] == ("main", 1)
    assert rows[supplement["document_id"]] == ("supplement", 0)

    current_main = db.read_transaction(
        lambda conn: conn.execute(
            """SELECT id FROM documents
               WHERE project_id = ? AND role = 'main' AND is_current = 1""",
            (project_id,),
        ).fetchone()[0],
        db_path=db_path,
    )
    assert current_main == second["document_id"]


def test_supplement_lifecycle_never_changes_main_state(
    db_path, upload_dir, make_docx
):
    project_id = _seed_project(db_path)
    main_a = make_docx(
        [("主文档 A", None), ("正文 [1]。", None), ("参考文献", "Heading 1"), ("[1] 甲", None)]
    )
    main_b = make_docx(
        [("主文档 B", None), ("正文 [1]。", None), ("参考文献", "Heading 1"), ("[1] 乙", None)]
    )
    supplement_1 = make_docx(
        [("补充材料 1", None), ("参考文献", "Heading 1"), ("[1] 补充一", None)]
    )
    supplement_2 = make_docx(
        [("补充材料 2", None), ("参考文献", "Heading 1"), ("[1] 补充二", None)]
    )

    first = paper_service.ingest_docx(project_id, "main-a.docx", main_a, db_path=db_path)
    main_id = first["document_id"]
    before = db.read_transaction(
        lambda conn: {
            "main_id": document_repo.fetch_current_document(conn, project_id)["id"],
            "main_refs": conn.execute(
                'SELECT COUNT(*) FROM "references" WHERE document_id = ?',
                (main_id,),
            ).fetchone()[0],
            "citation_sync": conn.execute(
                "SELECT citation_sync FROM documents WHERE id = ?", (main_id,)
            ).fetchone()[0],
            "reference_list_sync": conn.execute(
                "SELECT reference_list_sync FROM documents WHERE id = ?", (main_id,)
            ).fetchone()[0],
            "version_count": conn.execute(
                "SELECT COUNT(*) FROM documents WHERE project_id = ?", (project_id,)
            ).fetchone()[0],
        },
        db_path=db_path,
    )

    supplement_1_row = paper_service.ingest_docx(
        project_id, "supp-1.docx", supplement_1, role="supplement", db_path=db_path
    )
    supplement_dup = paper_service.ingest_docx(
        project_id, "supp-1.docx", supplement_1, role="supplement", db_path=db_path
    )
    supplement_2_row = paper_service.ingest_docx(
        project_id, "supp-2.docx", supplement_2, role="supplement", db_path=db_path
    )
    parse_failed = paper_service.ingest_docx(
        project_id, "broken.docx", b"not a docx", role="supplement", db_path=db_path
    )
    with pytest.raises(paper_service.UnsupportedFileError):
        paper_service.ingest_docx(
            project_id, "bad.txt", b"plain", role="supplement", db_path=db_path
        )

    after = db.read_transaction(
        lambda conn: {
            "main_id": document_repo.fetch_current_document(conn, project_id)["id"],
            "main_refs": conn.execute(
                'SELECT COUNT(*) FROM "references" WHERE document_id = ?',
                (main_id,),
            ).fetchone()[0],
            "citation_sync": conn.execute(
                "SELECT citation_sync FROM documents WHERE id = ?", (main_id,)
            ).fetchone()[0],
            "reference_list_sync": conn.execute(
                "SELECT reference_list_sync FROM documents WHERE id = ?", (main_id,)
            ).fetchone()[0],
            "supp_refs": conn.execute(
                'SELECT document_id, COUNT(*) FROM "references" WHERE document_id IN (?, ?, ?) GROUP BY document_id',
                (
                    supplement_1_row["document_id"],
                    supplement_dup["document_id"],
                    supplement_2_row["document_id"],
                ),
            ).fetchall(),
            "roles": conn.execute(
                "SELECT id, role, is_current FROM documents WHERE project_id = ? ORDER BY id",
                (project_id,),
            ).fetchall(),
        },
        db_path=db_path,
    )

    assert after["main_id"] == before["main_id"] == main_id
    assert after["main_refs"] == before["main_refs"] == 1
    assert after["citation_sync"] == before["citation_sync"]
    assert after["reference_list_sync"] == before["reference_list_sync"]
    assert parse_failed["parse_status"] == "failed"
    assert all(ref_count == 1 for _, ref_count in after["supp_refs"])
    assert len(after["supp_refs"]) == 3

    roles = {row[0]: (row[1], row[2]) for row in after["roles"]}
    assert roles[main_id] == ("main", 1)
    assert roles[supplement_1_row["document_id"]] == ("supplement", 0)
    assert roles[supplement_dup["document_id"]] == ("supplement", 0)
    assert roles[supplement_2_row["document_id"]] == ("supplement", 0)
    assert roles[parse_failed["document_id"]] == ("supplement", 0)

    # 主文档替换：新旧切换与 supplement 保持在同一事务内，最终只有一个当前 main。
    replacement = paper_service.ingest_docx(
        project_id, "main-b.docx", main_b, db_path=db_path
    )
    final_roles = db.read_transaction(
        lambda conn: {
            row[0]: (row[1], row[2])
            for row in conn.execute(
                "SELECT id, role, is_current FROM documents WHERE project_id = ?",
                (project_id,),
            ).fetchall()
        },
        db_path=db_path,
    )
    assert final_roles[main_id] == ("main", 0)
    assert final_roles[replacement["document_id"]] == ("main", 1)
    assert sum(
        1 for role, is_current in final_roles.values()
        if role == "main" and is_current == 1
    ) == 1
    assert final_roles[supplement_1_row["document_id"]] == ("supplement", 0)
