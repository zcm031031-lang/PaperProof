"""schema 结构与约束测试（依据 PDR 第 8 章 / SCHEMA_CHANGES）。"""

from __future__ import annotations

import re
import sqlite3
import time

import pytest

EXPECTED_TABLES = {
    "projects",
    "documents",
    "references",
    "findings",
    "reviews",
    "attachments",
    "verification_records",
    "verification_batches",
    "report_snapshots",
    "reference_number_changes",
    "reference_confirmations",
    "projection_repairs",
    "reset_guard",
    "renumber_guard",
}

EXPECTED_INDEXES = {
    "idx_projects_demo",
    "ux_documents_current_main",
    "idx_documents_project",
    "idx_documents_sha256",
    "ux_refs_seq_active",
    "ix_refs_doc_active",
    "idx_refs_doi",
    "ux_findings_dedup",
    "idx_findings_project_status",
    "idx_findings_document",
    "ux_reviews_round_action",
    "ux_reviews_idem",
    "idx_reviews_in_response",
    "idx_attachments_sha256",
    "idx_vr_ref_time",
    "idx_vr_cache",
    "idx_vr_batch",
    "idx_rnc_op",
    "idx_rc_ref_time",
    "idx_rc_doc",
}

EXPECTED_TRIGGERS = {
    "trg_documents_immutable",
    "trg_refs_valid_required_insert",
    "trg_refs_valid_required_update",
    "trg_reviews_no_update",
    "trg_reviews_no_delete",
    "trg_rs_no_update",
    "trg_rs_no_delete",
    "trg_rnc_no_update",
    "trg_rnc_no_delete",
    "trg_rc_no_update",
    "trg_rc_no_delete",
    "trg_pr_no_update",
    "trg_pr_no_delete",
    "trg_projects_updated_at",
    "trg_documents_updated_at",
    "trg_refs_updated_at",
    "trg_findings_updated_at",
    "trg_attachments_updated_at",
    "trg_vr_updated_at",
    "trg_vb_updated_at",
    "trg_renumber_guard_no_update",
    "trg_renumber_guard_delete_requires_complete",
}

TIMESTAMP_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$")


def _names(conn, kind: str) -> set[str]:
    return {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = ?", (kind,))}


def test_all_tables_exist(conn):
    assert EXPECTED_TABLES <= _names(conn, "table")


def test_all_indexes_exist(conn):
    assert EXPECTED_INDEXES <= _names(conn, "index")


def test_all_triggers_exist(conn):
    assert EXPECTED_TRIGGERS <= _names(conn, "trigger")


def test_documents_citation_sync_defaults_to_unknown_and_detail_null(conn):
    """保护 P0 原始语义：新文档未检查时状态默认 unknown，诊断字段为空。"""

    info = {
        row[1]: row[4]
        for row in conn.execute("PRAGMA table_info(documents)").fetchall()
    }
    assert info["citation_sync"] == "'unknown'"
    assert info["citation_sync_detail_json"] is None
    assert info["citation_sync_checked_at"] is None


def test_updated_at_triggers_not_installed_on_audit_tables(conn):
    rows = conn.execute(
        "SELECT name, tbl_name FROM sqlite_master WHERE type = 'trigger' AND name LIKE '%_updated_at'"
    ).fetchall()
    audit_tables = {"reviews", "reference_number_changes", "reference_confirmations",
                    "report_snapshots", "projection_repairs"}
    assert not [r for r in rows if r[1] in audit_tables], rows


def test_foreign_key_check_empty_after_full_seed(conn, seed):
    data = seed()
    conn.execute(
        "INSERT INTO attachments(project_id, finding_id, original_filename, stored_key, mime_type,"
        " file_ext, file_size, sha256, uploaded_by_role) VALUES (?, ?, 'a.pdf', 'att-1', 'application/pdf',"
        " 'pdf', 3, 'sha-att', 'student')",
        (data["project_id"], data["finding_id"]),
    )
    conn.execute(
        "INSERT INTO verification_batches(project_id, document_id) VALUES (?, ?)",
        (data["project_id"], data["document_id"]),
    )
    batch_id = conn.execute("SELECT MAX(id) FROM verification_batches").fetchone()[0]
    conn.execute(
        """INSERT INTO verification_records(reference_id, batch_id, source_type, source_name,
                                             query_kind, query_hash, query_time)
           VALUES (?, ?, 'live_api', 'Crossref', 'doi_lookup', 'qh', '2026-12-13T00:00:00.000Z')""",
        (data["reference_id"], batch_id),
    )
    assert conn.execute("PRAGMA foreign_key_check").fetchall() == []


def test_timestamp_format(conn, seed):
    seed()
    created = conn.execute("SELECT created_at FROM projects").fetchone()[0]
    assert TIMESTAMP_RE.match(created), created


def _insert_audit_rows(conn, data) -> dict[str, int]:
    review_id = conn.execute(
        """INSERT INTO reviews(project_id, finding_id, role, action_type, statement)
           VALUES (?, ?, 'student', 'student_submission', '说明')""",
        (data["project_id"], data["finding_id"]),
    ).lastrowid
    rnc_id = conn.execute(
        """INSERT INTO reference_number_changes(operation_id, document_id, reference_id, reason,
                                                actor_role, changed_at)
           VALUES ('op-1', ?, ?, 'insert', 'system', '2026-12-13T00:00:00.000Z')""",
        (data["document_id"], data["reference_id"]),
    ).lastrowid
    rc_id = conn.execute(
        """INSERT INTO reference_confirmations(reference_id, document_id, confirmed_status,
                                               confirmed_by_role, confirmed_by_label, confirmed_at, reason)
           VALUES (?, ?, 'matched', 'teacher', '演示教师', '2026-12-13T00:00:00.000Z', '理由足够长十字符')""",
        (data["reference_id"], data["document_id"]),
    ).lastrowid
    rs_id = conn.execute(
        """INSERT INTO report_snapshots(project_id, document_id, report_status, generated_at,
                                        snapshot_path, sha256, document_version, review_event_watermark,
                                        ref_state_json, citation_sync_snapshot, reference_list_sync_snapshot)
           VALUES (?, ?, 'draft', '2026-12-13T00:00:00.000Z', 'reports/1/r.html', 'abc', 'v1', 1,
                   '[]', 'unknown', 'unknown')""",
        (data["project_id"], data["document_id"]),
    ).lastrowid
    pr_id = conn.execute(
        """INSERT INTO projection_repairs(finding_id, before_status, after_status, repaired_at, reason)
           VALUES (?, 'open', 'student_submitted', '2026-12-13T00:00:00.000Z', '修复')""",
        (data["finding_id"],),
    ).lastrowid
    return {"reviews": review_id, "reference_number_changes": rnc_id,
            "reference_confirmations": rc_id, "report_snapshots": rs_id,
            "projection_repairs": pr_id}


@pytest.mark.parametrize("table,column", [
    ("reviews", "statement"),
    ("reference_number_changes", "detail_json"),
    ("reference_confirmations", "reason"),
    ("report_snapshots", "sha256"),
    ("projection_repairs", "reason"),
])
def test_audit_tables_are_append_only(conn, seed, table, column):
    data = seed()
    ids = _insert_audit_rows(conn, data)
    row_id = ids[table]

    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        conn.execute(f"UPDATE {table} SET {column} = 'x' WHERE id = ?", (row_id,))
    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        conn.execute(f"DELETE FROM {table} WHERE id = ?", (row_id,))
    assert conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 1


def test_audit_table_updated_at_equals_created_at(conn, seed):
    data = seed()
    _insert_audit_rows(conn, data)
    for table in ("reviews", "reference_number_changes", "reference_confirmations",
                  "report_snapshots", "projection_repairs"):
        created, updated = conn.execute(f"SELECT created_at, updated_at FROM {table}").fetchone()
        assert created == updated, table


def test_audit_table_rejects_different_updated_at(conn, seed):
    data = seed()
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            """INSERT INTO reviews(project_id, finding_id, role, action_type, statement,
                                   created_at, updated_at)
               VALUES (?, ?, 'student', 'student_submission', 'x',
                       '2026-01-01T00:00:00.000Z', '2026-02-02T00:00:00.000Z')""",
            (data["project_id"], data["finding_id"]),
        )


def test_documents_immutable_columns(conn, seed):
    data = seed()
    with pytest.raises(sqlite3.IntegrityError, match="immutable document content"):
        conn.execute("UPDATE documents SET sha256 = 'changed' WHERE id = ?", (data["document_id"],))

    time.sleep(0.01)  # 时间戳精度为毫秒，等待跨毫秒后再验证刷新
    conn.execute("UPDATE documents SET parse_status = 'partial' WHERE id = ?", (data["document_id"],))
    row = conn.execute(
        "SELECT parse_status, created_at, updated_at FROM documents WHERE id = ?", (data["document_id"],)
    ).fetchone()
    assert row[0] == "partial"
    assert row[2] != row[1], "普通表 updated_at 应由触发器刷新"


def test_active_reference_requires_document_and_seq(conn, seed):
    data = seed()
    with pytest.raises(sqlite3.IntegrityError, match="active reference requires"):
        conn.execute(
            """INSERT INTO "references"(project_id, document_id, seq_no, raw_text, origin)
               VALUES (?, NULL, 2, 'raw', 'auto')""",
            (data["project_id"],),
        )
    with pytest.raises(sqlite3.IntegrityError, match="active reference requires"):
        conn.execute(
            """INSERT INTO "references"(project_id, document_id, seq_no, raw_text, origin)
               VALUES (?, ?, NULL, 'raw', 'auto')""",
            (data["project_id"], data["document_id"]),
        )
    # 软删除行允许缺 document_id / seq_no
    conn.execute(
        """INSERT INTO "references"(project_id, document_id, seq_no, raw_text, origin, deleted_at)
           VALUES (?, NULL, NULL, 'raw', 'auto', '2026-12-13T00:00:00.000Z')""",
        (data["project_id"],),
    )


def test_partial_unique_index_allows_reuse_after_soft_delete(conn, seed):
    data = seed()
    conn.execute(
        """INSERT INTO "references"(project_id, document_id, seq_no, raw_text, origin)
           VALUES (?, ?, 2, 'raw2', 'manual')""",
        (data["project_id"], data["document_id"]),
    )
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            """INSERT INTO "references"(project_id, document_id, seq_no, raw_text, origin)
               VALUES (?, ?, 2, 'dup', 'manual')""",
            (data["project_id"], data["document_id"]),
        )
    conn.execute(
        """UPDATE "references" SET deleted_at = '2026-12-13T00:00:00.000Z'
           WHERE document_id = ? AND seq_no = 2""",
        (data["document_id"],),
    )
    conn.execute(
        """INSERT INTO "references"(project_id, document_id, seq_no, raw_text, origin)
           VALUES (?, ?, 2, 'reuse', 'manual')""",
        (data["project_id"], data["document_id"]),
    )
    active = conn.execute(
        """SELECT COUNT(*) FROM "references"
           WHERE document_id = ? AND seq_no = 2 AND deleted_at IS NULL""",
        (data["document_id"],),
    ).fetchone()[0]
    assert active == 1


def test_review_round_and_idempotency_unique(conn, seed):
    data = seed()
    conn.execute(
        """INSERT INTO reviews(project_id, finding_id, role, action_type, round_no, statement)
           VALUES (?, ?, 'student', 'student_submission', 1, '一次')""",
        (data["project_id"], data["finding_id"]),
    )
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            """INSERT INTO reviews(project_id, finding_id, role, action_type, round_no, statement)
               VALUES (?, ?, 'student', 'student_submission', 1, '重复轮次')""",
            (data["project_id"], data["finding_id"]),
        )
    conn.execute(
        """INSERT INTO reviews(project_id, finding_id, role, action_type, round_no, statement)
           VALUES (?, ?, 'student', 'student_submission', 2, '二次')""",
        (data["project_id"], data["finding_id"]),
    )


def test_enum_checks_reject_invalid_values(conn, seed):
    data = seed()
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            """INSERT INTO "references"(project_id, document_id, seq_no, raw_text, origin, match_status)
               VALUES (?, ?, 9, 'raw', 'auto', 'unknown_status')""",
            (data["project_id"], data["document_id"]),
        )
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("UPDATE findings SET status = 'done' WHERE id = ?", (data["finding_id"],))
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO projects(title, is_demo) VALUES ('x', 3)")


def test_reset_guard_controls_audit_delete(conn, seed):
    data = seed()
    ids = _insert_audit_rows(conn, data)
    other = seed(seq_no=2)

    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("DELETE FROM reviews WHERE id = ?", (ids["reviews"],))

    conn.execute("UPDATE reset_guard SET is_resetting = 1, project_id = ? WHERE id = 1", (other["project_id"],))
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("DELETE FROM reviews WHERE id = ?", (ids["reviews"],))

    conn.execute("UPDATE reset_guard SET is_resetting = 1, project_id = ? WHERE id = 1", (data["project_id"],))
    for table in ("reviews", "reference_number_changes", "reference_confirmations",
                  "report_snapshots", "projection_repairs"):
        conn.execute(f"DELETE FROM {table} WHERE id = ?", (ids[table],))
    assert conn.execute("SELECT COUNT(*) FROM reviews").fetchone()[0] == 0

    conn.execute("UPDATE reset_guard SET is_resetting = 0, project_id = NULL WHERE id = 1")
    remaining = conn.execute(
        """INSERT INTO reviews(project_id, finding_id, role, action_type, statement)
           VALUES (?, ?, 'teacher', 'teacher_decision', '教师意见')""",
        (data["project_id"], data["finding_id"]),
    ).lastrowid
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("DELETE FROM reviews WHERE id = ?", (remaining,))


def test_cascade_and_restrict_policies(conn, seed):
    data = seed()
    _insert_audit_rows(conn, data)

    with pytest.raises(sqlite3.IntegrityError):
        conn.execute('DELETE FROM "references" WHERE id = ?', (data["reference_id"],))

    plain = seed(seq_no=5)
    conn.execute("DELETE FROM projects WHERE id = ?", (plain["project_id"],))
    assert conn.execute(
        'SELECT COUNT(*) FROM "references" WHERE project_id = ?', (plain["project_id"],)
    ).fetchone()[0] == 0
    assert conn.execute(
        "SELECT COUNT(*) FROM findings WHERE project_id = ?", (plain["project_id"],)
    ).fetchone()[0] == 0
