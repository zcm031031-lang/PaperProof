"""G6：renumber_guard 与全量重排事务（PDR 9.3）回归测试。"""

from __future__ import annotations

import sqlite3
import uuid

import pytest

from database import db
from services import reference_service

TOKEN = "t" * 32


def _make_project(conn) -> int:
    return conn.execute("INSERT INTO projects(title, is_demo) VALUES ('重排项目', 1)").lastrowid


def _make_document(conn, project_id: int, *, citation_sync="unknown", list_sync="unknown") -> int:
    return conn.execute(
        """INSERT INTO documents(project_id, original_filename, stored_key, mime_type,
                                 file_ext, file_size, sha256, parse_status, content_text,
                                 citation_sync, reference_list_sync)
           VALUES (?, 'a.docx', ?, 'm', 'docx', 10, ?, 'success', '正文', ?, ?)""",
        (project_id, uuid.uuid4().hex, uuid.uuid4().hex, citation_sync, list_sync),
    ).lastrowid


def _add_reference(conn, project_id: int, document_id: int, seq_no, *, deleted=False) -> int:
    return conn.execute(
        """INSERT INTO "references"(project_id, document_id, seq_no, raw_text, origin, deleted_at)
           VALUES (?, ?, ?, '[n] 文献', 'auto', ?)""",
        (project_id, document_id, seq_no, "2026-12-13T00:00:00.000Z" if deleted else None),
    ).lastrowid


def _bootstrap(conn, seqs, *, citation_sync="unknown", list_sync="unknown"):
    project_id = _make_project(conn)
    document_id = _make_document(
        conn, project_id, citation_sync=citation_sync, list_sync=list_sync
    )
    ids = [_add_reference(conn, project_id, document_id, seq) for seq in seqs]
    return {"project_id": project_id, "document_id": document_id, "reference_ids": ids}


def _seq_map(conn, document_id: int) -> dict[int, int | None]:
    return {
        row[0]: row[1]
        for row in conn.execute(
            'SELECT id, seq_no FROM "references" WHERE document_id = ? AND deleted_at IS NULL',
            (document_id,),
        )
    }


def _active_numbers(conn, document_id: int) -> list[int]:
    return [
        row[0]
        for row in conn.execute(
            """SELECT seq_no FROM "references"
               WHERE document_id = ? AND deleted_at IS NULL ORDER BY seq_no""",
            (document_id,),
        )
    ]


# ---------------------------------------------------------------- 成功路径

def test_renumber_produces_contiguous_numbers(conn, db_path):
    data = _bootstrap(conn, [1, 3, 5, 7])
    result = reference_service.renumber(data["document_id"], "insert", "system", db_path=db_path)

    assert result["reference_count"] == 4
    assert result["changed_count"] == 3
    assert _active_numbers(conn, data["document_id"]) == [1, 2, 3, 4]


def test_renumber_writes_audit_rows_with_old_and_new(conn, db_path):
    data = _bootstrap(conn, [1, 2, 5])
    result = reference_service.renumber(data["document_id"], "delete", "student", db_path=db_path)
    rows = conn.execute(
        """SELECT reference_id, old_seq, new_seq, reason, actor_role, operation_id
           FROM reference_number_changes WHERE operation_id = ?""",
        (result["operation_id"],),
    ).fetchall()
    assert rows == [(data["reference_ids"][2], 5, 3, "delete", "student", result["operation_id"])]


def test_renumber_sets_citation_sync_and_operation_id(conn, db_path):
    data = _bootstrap(conn, [1, 2], citation_sync="synced")
    result = reference_service.renumber(
        data["document_id"], "manual_reorder", "teacher", db_path=db_path
    )
    citation_sync, operation_id = conn.execute(
        "SELECT citation_sync, citation_sync_operation_id FROM documents WHERE id = ?",
        (data["document_id"],),
    ).fetchone()
    assert citation_sync == "not_synced"
    assert operation_id == result["operation_id"] == conn.execute(
        "SELECT citation_sync_operation_id FROM documents WHERE id = ?",
        (data["document_id"],),
    ).fetchone()[0]


def test_renumber_removes_guard_after_success(conn, db_path):
    data = _bootstrap(conn, [2, 4])
    reference_service.renumber(data["document_id"], "insert", "system", db_path=db_path)
    assert conn.execute(
        "SELECT COUNT(*) FROM renumber_guard WHERE document_id = ?", (data["document_id"],)
    ).fetchone()[0] == 0


def test_renumber_does_not_return_or_expose_token(conn, db_path):
    data = _bootstrap(conn, [3])
    result = reference_service.renumber(data["document_id"], "insert", "system", db_path=db_path)
    assert "token" not in result
    assert all("token" not in key for key in result)


def test_renumber_does_not_touch_other_document(conn, db_path):
    data = _bootstrap(conn, [2, 4])
    other_project = _make_project(conn)
    other_document = _make_document(conn, other_project)
    _add_reference(conn, other_project, other_document, 9)
    before = _seq_map(conn, other_document)

    reference_service.renumber(data["document_id"], "insert", "system", db_path=db_path)

    assert _seq_map(conn, other_document) == before


def test_renumber_ignores_soft_deleted_rows(conn, db_path):
    data = _bootstrap(conn, [1, 4])
    deleted_id = _add_reference(conn, data["project_id"], data["document_id"], None, deleted=True)

    result = reference_service.renumber(data["document_id"], "delete", "student", db_path=db_path)

    assert result["reference_count"] == 2
    assert _active_numbers(conn, data["document_id"]) == [1, 2]
    assert conn.execute(
        'SELECT seq_no FROM "references" WHERE id = ?', (deleted_id,)
    ).fetchone()[0] is None


def test_renumber_empty_document_is_consistent(conn, db_path):
    project_id = _make_project(conn)
    document_id = _make_document(conn, project_id)

    result = reference_service.renumber(document_id, "delete", "system", db_path=db_path)

    assert result["reference_count"] == 0
    assert result["changed_count"] == 0
    assert result["citation_sync"] == "not_synced"
    assert conn.execute(
        "SELECT COUNT(*) FROM renumber_guard WHERE document_id = ?", (document_id,)
    ).fetchone()[0] == 0


def test_renumber_last_reference_delete_has_no_audit_rows(conn, db_path):
    data = _bootstrap(conn, [1])
    conn.execute(
        'UPDATE "references" SET deleted_at = ? WHERE id = ?',
        ("2026-12-13T00:00:00.000Z", data["reference_ids"][0]),
    )

    result = reference_service.renumber(data["document_id"], "delete", "student", db_path=db_path)

    assert result["reference_count"] == 0
    assert conn.execute("SELECT COUNT(*) FROM reference_number_changes").fetchone()[0] == 0


def test_manual_reorder_uses_current_order(conn, db_path):
    data = _bootstrap(conn, [1, 2, 3])
    first, second, third = data["reference_ids"]
    # 交换为 third, second, first 的显示顺序
    conn.execute('UPDATE "references" SET seq_no = 100 WHERE id = ?', (first,))
    conn.execute('UPDATE "references" SET seq_no = 1 WHERE id = ?', (third,))
    conn.execute('UPDATE "references" SET seq_no = 3 WHERE id = ?', (first,))

    reference_service.renumber(data["document_id"], "manual_reorder", "teacher", db_path=db_path)

    assert _seq_map(conn, data["document_id"]) == {third: 1, second: 2, first: 3}


# ---------------------------------------------------------------- 同步状态

def test_reference_list_sync_unknown_stays_unknown(conn, db_path):
    data = _bootstrap(conn, [1, 3], list_sync="unknown")
    result = reference_service.renumber(data["document_id"], "insert", "system", db_path=db_path)
    assert result["reference_list_sync"] == "unknown"
    assert conn.execute(
        "SELECT reference_list_sync FROM documents WHERE id = ?", (data["document_id"],)
    ).fetchone()[0] == "unknown"


def test_reference_list_sync_synced_is_recomputed_not_trusted(conn, db_path):
    """重排后必须重算 reference_list_sync：无 DOCX 章节元数据时为 unknown。"""

    data = _bootstrap(conn, [1, 3], list_sync="synced")
    result = reference_service.renumber(data["document_id"], "insert", "system", db_path=db_path)
    assert result["reference_list_sync"] == "unknown"
    assert result["reference_list_sync_reason"] == "metadata_unavailable"
    checked_at, detail = conn.execute(
        """SELECT reference_list_sync_checked_at, reference_list_sync_detail_json
           FROM documents WHERE id = ?""",
        (data["document_id"],),
    ).fetchone()
    assert checked_at is not None
    assert '"metadata_unavailable"' in detail
    assert conn.execute(
        "SELECT reference_list_sync FROM documents WHERE id = ?", (data["document_id"],)
    ).fetchone()[0] == "unknown"


# ---------------------------------------------------------------- 失败与回滚

def test_renumber_rolls_back_everything_on_failure(conn, db_path):
    data = _bootstrap(conn, [1, 4], citation_sync="synced", list_sync="synced")
    before_seqs = _seq_map(conn, data["document_id"])
    conn.execute(
        """CREATE TRIGGER test_abort_audit BEFORE INSERT ON reference_number_changes
           BEGIN SELECT RAISE(ABORT, 'injected failure'); END"""
    )

    with pytest.raises(sqlite3.IntegrityError, match="injected failure"):
        reference_service.renumber(data["document_id"], "insert", "system", db_path=db_path)

    conn.execute("DROP TRIGGER test_abort_audit")
    assert _seq_map(conn, data["document_id"]) == before_seqs
    assert conn.execute("SELECT COUNT(*) FROM reference_number_changes").fetchone()[0] == 0
    assert conn.execute(
        "SELECT COUNT(*) FROM renumber_guard WHERE document_id = ?", (data["document_id"],)
    ).fetchone()[0] == 0
    sync, op = conn.execute(
        "SELECT citation_sync, citation_sync_operation_id FROM documents WHERE id = ?",
        (data["document_id"],),
    ).fetchone()
    assert sync == "synced" and op is None


def test_existing_guard_blocks_renumber(conn, db_path):
    data = _bootstrap(conn, [1, 2])
    conn.execute(
        "INSERT INTO renumber_guard(document_id, operation_id, token) VALUES (?, 'stale-op', ?)",
        (data["document_id"], TOKEN),
    )

    with pytest.raises(reference_service.RenumberGuardConflict):
        reference_service.renumber(data["document_id"], "insert", "system", db_path=db_path)

    assert conn.execute(
        "SELECT COUNT(*) FROM renumber_guard WHERE document_id = ?", (data["document_id"],)
    ).fetchone()[0] == 1
    assert _active_numbers(conn, data["document_id"]) == [1, 2]


def test_missing_document_raises(conn, db_path):
    with pytest.raises(reference_service.DocumentNotFoundError):
        reference_service.renumber(9999, "insert", "system", db_path=db_path)
    assert conn.execute("SELECT COUNT(*) FROM renumber_guard").fetchone()[0] == 0


@pytest.mark.parametrize("trigger, actor", [("append", "system"), ("insert", "admin")])
def test_invalid_arguments_rejected(conn, db_path, trigger, actor):
    data = _bootstrap(conn, [1])
    with pytest.raises(ValueError):
        reference_service.renumber(data["document_id"], trigger, actor, db_path=db_path)


# ---------------------------------------------------------------- 触发器边界

def test_active_null_insert_requires_guard(conn):
    data = _bootstrap(conn, [1])
    with pytest.raises(sqlite3.IntegrityError, match="active reference requires"):
        _add_reference(conn, data["project_id"], data["document_id"], None)


def test_active_null_update_requires_guard(conn):
    data = _bootstrap(conn, [1])
    with pytest.raises(sqlite3.IntegrityError, match="active reference requires"):
        conn.execute('UPDATE "references" SET seq_no = NULL WHERE id = ?', (data["reference_ids"][0],))


def test_guard_allows_temp_null_only_for_its_document(conn):
    data = _bootstrap(conn, [1])
    other_project = _make_project(conn)
    other_document = _make_document(conn, other_project)
    other_ref = _add_reference(conn, other_project, other_document, 1)
    conn.execute(
        "INSERT INTO renumber_guard(document_id, operation_id, token) VALUES (?, 'op-a', ?)",
        (data["document_id"], TOKEN),
    )

    conn.execute('UPDATE "references" SET seq_no = NULL WHERE id = ?', (data["reference_ids"][0],))
    with pytest.raises(sqlite3.IntegrityError, match="active reference requires"):
        conn.execute('UPDATE "references" SET seq_no = NULL WHERE id = ?', (other_ref,))

    conn.execute('UPDATE "references" SET seq_no = 1 WHERE id = ?', (data["reference_ids"][0],))
    conn.execute("DELETE FROM renumber_guard WHERE document_id = ?", (data["document_id"],))


def test_guard_cannot_be_deleted_while_null_remains(conn):
    data = _bootstrap(conn, [1])
    conn.execute(
        "INSERT INTO renumber_guard(document_id, operation_id, token) VALUES (?, 'op-a', ?)",
        (data["document_id"], TOKEN),
    )
    conn.execute('UPDATE "references" SET seq_no = NULL WHERE id = ?', (data["reference_ids"][0],))

    with pytest.raises(sqlite3.IntegrityError, match="renumber incomplete"):
        conn.execute("DELETE FROM renumber_guard WHERE document_id = ?", (data["document_id"],))

    conn.execute('UPDATE "references" SET seq_no = 1 WHERE id = ?', (data["reference_ids"][0],))
    conn.execute("DELETE FROM renumber_guard WHERE document_id = ?", (data["document_id"],))


def test_only_one_guard_per_document(conn):
    data = _bootstrap(conn, [1])
    conn.execute(
        "INSERT INTO renumber_guard(document_id, operation_id, token) VALUES (?, 'op-a', ?)",
        (data["document_id"], TOKEN),
    )
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO renumber_guard(document_id, operation_id, token) VALUES (?, 'op-b', ?)",
            (data["document_id"], TOKEN),
        )


def test_guard_cannot_be_updated(conn):
    data = _bootstrap(conn, [1])
    conn.execute(
        "INSERT INTO renumber_guard(document_id, operation_id, token) VALUES (?, 'op-a', ?)",
        (data["document_id"], TOKEN),
    )
    with pytest.raises(sqlite3.IntegrityError, match="not updatable"):
        conn.execute(
            "UPDATE renumber_guard SET token = ? WHERE document_id = ?",
            ("u" * 32, data["document_id"]),
        )


def test_guard_requires_minimum_token_length(conn):
    data = _bootstrap(conn, [1])
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO renumber_guard(document_id, operation_id, token) VALUES (?, 'op-a', 'short')",
            (data["document_id"],),
        )


def test_renumber_is_scoped_inside_write_transaction(conn, db_path):
    """重排完成后连接上不应残留事务或 guard。"""

    data = _bootstrap(conn, [1, 2])
    reference_service.renumber(data["document_id"], "insert", "system", db_path=db_path)
    assert conn.in_transaction is False
    assert conn.execute("SELECT COUNT(*) FROM renumber_guard").fetchone()[0] == 0
    assert db.read_schema_version(conn) >= 2300
