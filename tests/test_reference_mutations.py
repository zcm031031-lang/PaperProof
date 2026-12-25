"""中间插入 / 软删除 / 恢复 / 手动排序的全量重排测试（PDR 9.3、TEST_PLAN 6-6～6-8）。"""

from __future__ import annotations

import sqlite3

import pytest

from services import paper_service, project_service, reference_service


def _setup(db_path, upload_dir, make_docx, entries):
    project_id = project_service.create_project("编号管理测试", db_path=db_path)
    paragraphs = [("编号管理测试", None), ("参考文献", "Heading 1")]
    paragraphs.extend((entry, None) for entry in entries)
    result = paper_service.ingest_docx(
        project_id, "论文.docx", make_docx(paragraphs), db_path=db_path
    )
    return result


def _ids_by_text(conn, document_id):
    return {
        row[1]: row[0]
        for row in conn.execute(
            'SELECT id, raw_text FROM "references" WHERE document_id = ? ORDER BY seq_no',
            (document_id,),
        )
    }


def _active_map(conn, document_id):
    return {
        row[1]: row[0]
        for row in conn.execute(
            """SELECT seq_no, id FROM "references"
               WHERE document_id = ? AND deleted_at IS NULL ORDER BY seq_no""",
            (document_id,),
        )
    }


def _sync_state(conn, document_id):
    return conn.execute(
        """SELECT citation_sync, citation_sync_operation_id, reference_list_sync
           FROM documents WHERE id = ?""",
        (document_id,),
    ).fetchone()


def test_middle_insert_triggers_full_renumber(db_path, upload_dir, make_docx, conn):
    ingest = _setup(
        db_path,
        upload_dir,
        make_docx,
        ["[1] 张三. 论文 A.", "[2] 李四. 论文 B.", "[3] 王五. 论文 C."],
    )
    document_id = ingest["document_id"]
    ids = _ids_by_text(conn, document_id)

    result = reference_service.insert_reference(
        document_id, 2, {"raw_text": "[2] 赵六. 论文 D."}, "student", db_path=db_path
    )

    assert result["seq_no"] == 2
    assert result["reference_count"] == 4
    order = [
        row[0]
        for row in conn.execute(
            """SELECT raw_text FROM "references"
               WHERE document_id = ? AND deleted_at IS NULL ORDER BY seq_no""",
            (document_id,),
        )
    ]
    assert order == [
        "[1] 张三. 论文 A.",
        "[2] 赵六. 论文 D.",
        "[2] 李四. 论文 B.",
        "[3] 王五. 论文 C.",
    ]

    audit = conn.execute(
        """SELECT reference_id, old_seq, new_seq, reason FROM reference_number_changes
           WHERE operation_id = ? ORDER BY new_seq""",
        (result["operation_id"],),
    ).fetchall()
    assert audit == [
        (result["reference_id"], None, 2, "insert"),
        (ids["[2] 李四. 论文 B."], 2, 3, "insert"),
        (ids["[3] 王五. 论文 C."], 3, 4, "insert"),
    ]

    citation_sync, operation_id, list_sync = _sync_state(conn, document_id)
    assert citation_sync == "not_synced"
    assert operation_id == result["operation_id"]
    assert list_sync == "not_synced"
    assert conn.execute(
        "SELECT COUNT(*) FROM renumber_guard WHERE document_id = ?", (document_id,)
    ).fetchone()[0] == 0


def test_soft_delete_triggers_renumber_and_keeps_deleted_seq(
    db_path, upload_dir, make_docx, conn
):
    ingest = _setup(
        db_path,
        upload_dir,
        make_docx,
        ["[1] 张三. 论文 A.", "[2] 李四. 论文 B.", "[3] 王五. 论文 C."],
    )
    document_id = ingest["document_id"]
    ids = _ids_by_text(conn, document_id)

    result = reference_service.delete_reference(
        document_id, ids["[2] 李四. 论文 B."], "student", db_path=db_path
    )

    assert result["reference_count"] == 2
    assert _active_map(conn, document_id) == {
        ids["[1] 张三. 论文 A."]: 1,
        ids["[3] 王五. 论文 C."]: 2,
    }
    deleted = conn.execute(
        'SELECT seq_no, deleted_at FROM "references" WHERE id = ?',
        (ids["[2] 李四. 论文 B."],),
    ).fetchone()
    assert deleted[0] == 2 and deleted[1] is not None

    audit = conn.execute(
        """SELECT reference_id, old_seq, new_seq, reason FROM reference_number_changes
           WHERE operation_id = ?""",
        (result["operation_id"],),
    ).fetchall()
    assert audit == [(ids["[3] 王五. 论文 C."], 3, 2, "delete")]
    assert _sync_state(conn, document_id)[0] == "not_synced"
    assert _sync_state(conn, document_id)[2] == "not_synced"


def test_restore_returns_to_original_position_and_recomputes(
    db_path, upload_dir, make_docx, conn
):
    ingest = _setup(
        db_path,
        upload_dir,
        make_docx,
        ["[1] 张三. 论文 A.", "[2] 李四. 论文 B.", "[3] 王五. 论文 C."],
    )
    document_id = ingest["document_id"]
    ids = _ids_by_text(conn, document_id)
    reference_service.delete_reference(
        document_id, ids["[2] 李四. 论文 B."], "student", db_path=db_path
    )

    result = reference_service.restore_reference(
        document_id, ids["[2] 李四. 论文 B."], "student", db_path=db_path
    )

    assert result["seq_no"] == 2
    assert _active_map(conn, document_id) == {
        ids["[1] 张三. 论文 A."]: 1,
        ids["[2] 李四. 论文 B."]: 2,
        ids["[3] 王五. 论文 C."]: 3,
    }
    audit = conn.execute(
        """SELECT reference_id, old_seq, new_seq, reason FROM reference_number_changes
           WHERE operation_id = ? ORDER BY new_seq""",
        (result["operation_id"],),
    ).fetchall()
    assert audit == [
        (ids["[2] 李四. 论文 B."], None, 2, "restore"),
        (ids["[3] 王五. 论文 C."], 2, 3, "restore"),
    ]
    citation_sync, _, list_sync = _sync_state(conn, document_id)
    assert citation_sync == "not_synced"
    assert list_sync == "synced"


def test_manual_reorder_keeps_reference_list_synced(db_path, upload_dir, make_docx, conn):
    ingest = _setup(
        db_path, upload_dir, make_docx, ["[1] 张三. 论文 A.", "[2] 李四. 论文 B."]
    )
    document_id = ingest["document_id"]
    ids = _ids_by_text(conn, document_id)

    result = reference_service.reorder_references(
        document_id,
        [ids["[2] 李四. 论文 B."], ids["[1] 张三. 论文 A."]],
        "teacher",
        db_path=db_path,
    )

    assert _active_map(conn, document_id) == {
        ids["[2] 李四. 论文 B."]: 1,
        ids["[1] 张三. 论文 A."]: 2,
    }
    assert result["changed_count"] == 2
    audit = conn.execute(
        """SELECT reference_id, old_seq, new_seq, reason FROM reference_number_changes
           WHERE operation_id = ? ORDER BY new_seq""",
        (result["operation_id"],),
    ).fetchall()
    assert audit == [
        (ids["[2] 李四. 论文 B."], 2, 1, "manual_reorder"),
        (ids["[1] 张三. 论文 A."], 1, 2, "manual_reorder"),
    ]
    citation_sync, operation_id, list_sync = _sync_state(conn, document_id)
    assert citation_sync == "not_synced"
    assert operation_id == result["operation_id"]
    assert list_sync == "synced"  # 集合未变，章节匹配仍可一致


def test_renumber_failure_rolls_back_numbers_audit_and_sync(
    db_path, upload_dir, make_docx, conn
):
    ingest = _setup(
        db_path, upload_dir, make_docx, ["[1] 张三. 论文 A.", "[2] 李四. 论文 B."]
    )
    document_id = ingest["document_id"]
    before_map = _active_map(conn, document_id)
    before_sync = _sync_state(conn, document_id)
    before_audit = conn.execute(
        "SELECT COUNT(*) FROM reference_number_changes WHERE document_id = ?",
        (document_id,),
    ).fetchone()[0]
    conn.execute(
        """CREATE TRIGGER test_abort_audit BEFORE INSERT ON reference_number_changes
           BEGIN SELECT RAISE(ABORT, 'injected failure'); END"""
    )

    with pytest.raises(sqlite3.IntegrityError, match="injected failure"):
        reference_service.insert_reference(
            document_id, 1, {"raw_text": "[1] 王五. 论文 C."}, "student", db_path=db_path
        )
    conn.execute("DROP TRIGGER test_abort_audit")

    assert _active_map(conn, document_id) == before_map
    assert _sync_state(conn, document_id) == before_sync
    assert conn.execute(
        "SELECT COUNT(*) FROM reference_number_changes WHERE document_id = ?",
        (document_id,),
    ).fetchone()[0] == before_audit
    assert conn.execute(
        "SELECT COUNT(*) FROM renumber_guard WHERE document_id = ?", (document_id,)
    ).fetchone()[0] == 0
    assert conn.execute(
        'SELECT COUNT(*) FROM "references" WHERE document_id = ?', (document_id,)
    ).fetchone()[0] == 2


def test_delete_aborts_on_stale_mapping(db_path, upload_dir, make_docx, conn):
    ingest = _setup(
        db_path, upload_dir, make_docx, ["[1] 张三. 论文 A.", "[2] 李四. 论文 B."]
    )
    document_id = ingest["document_id"]
    ids = _ids_by_text(conn, document_id)
    stale_map = {ids["[1] 张三. 论文 A."]: 99}

    with pytest.raises(reference_service.StaleReferenceStateError):
        reference_service.delete_reference(
            document_id,
            ids["[2] 李四. 论文 B."],
            "student",
            db_path=db_path,
            expected_seq_map=stale_map,
        )

    assert conn.execute(
        'SELECT deleted_at FROM "references" WHERE id = ?',
        (ids["[2] 李四. 论文 B."],),
    ).fetchone()[0] is None


def test_delete_rejects_when_guard_residue_exists(
    db_path, upload_dir, make_docx, conn
):
    ingest = _setup(db_path, upload_dir, make_docx, ["[1] 张三. 论文 A."])
    document_id = ingest["document_id"]
    ids = _ids_by_text(conn, document_id)
    conn.execute(
        "INSERT INTO renumber_guard(document_id, operation_id, token) VALUES (?, 'stale', ?)",
        (document_id, "g" * 32),
    )

    with pytest.raises(reference_service.RenumberGuardConflict):
        reference_service.delete_reference(
            document_id, ids["[1] 张三. 论文 A."], "student", db_path=db_path
        )

    assert conn.execute(
        'SELECT deleted_at FROM "references" WHERE id = ?',
        (ids["[1] 张三. 论文 A."],),
    ).fetchone()[0] is None


@pytest.mark.parametrize("position", [0, 3])
def test_middle_insert_validates_position(
    db_path, upload_dir, make_docx, position
):
    ingest = _setup(
        db_path, upload_dir, make_docx, ["[1] 张三. 论文 A.", "[2] 李四. 论文 B."]
    )
    with pytest.raises(ValueError):
        reference_service.insert_reference(
            ingest["document_id"],
            position,
            {"raw_text": "王五. 论文 C."},
            "student",
            db_path=db_path,
        )
