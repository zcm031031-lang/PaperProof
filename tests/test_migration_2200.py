"""迁移 A：2200（2.2）→ 2300（2.3）与全链路 2200→2302 测试。

fixture 性质：**构造 fixture（基于 2.2 PDR 构造，非真实历史数据库）**。
2.2 PDR 为用户提供的 2.2 版需求基准（939 行），没有列级 DDL，
本测试只依据其 8.1/8.2/8.3/8.4、5.2、5.7、5.8、13.2 构造。
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

import config
from database import db
from repositories import project_repo
from scripts import init_db

FIXTURE_SQL = Path(__file__).resolve().parent / "fixtures" / "schema_2200.sql"
MIGRATION_DIR = Path(__file__).resolve().parents[1] / "database" / "migrations"

SEED_SQL = """
INSERT INTO projects(id, title, status, is_demo, created_at, updated_at) VALUES
    (1, '项目一', 'in_review', 0, '2026-01-01T00:00:00.000Z', '2026-01-01T00:00:00.000Z'),
    (2, '演示项目', 'in_review', 1, '2026-01-01T00:00:00.000Z', '2026-01-01T00:00:00.000Z');

INSERT INTO documents(id, project_id, original_filename, stored_key, mime_type, file_ext,
                      file_size, sha256, parse_status, parse_message, content_text,
                      parse_summary_json, created_at, updated_at) VALUES
    (10, 1, 'a.docx', 'store-a', 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
     'docx', 100, 'sha-a', 'success', NULL, '论文正文', '{"chapters":3}',
     '2026-01-01T00:00:00.000Z', '2026-01-01T00:00:00.000Z'),
    (20, 2, 'demo.docx', 'store-demo', 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
     'docx', 50, 'sha-demo', 'partial', '章节不完整', '演示正文', '{"chapters":1}',
     '2026-01-01T00:00:00.000Z', '2026-01-01T00:00:00.000Z');

INSERT INTO "references"(id, project_id, raw_text, confirmed_text, origin, edited_fields,
                         title, authors, venue, year, doi, match_status, confidence, diff_json,
                         source_type, source_name, query_time, created_at, updated_at) VALUES
    (100, 1, '[1] 张三. 论文. 2020', '张三. 论文. 2020', 'auto', NULL,
     '论文一', '张三', '期刊', 2020, '10.1000/a', 'matched', 0.9, NULL,
     'live_api', 'Crossref', '2026-01-01T00:00:00.000Z',
     '2026-01-01T00:00:00.000Z', '2026-01-01T00:00:00.000Z'),
    (101, 1, '[2] 李四. 研究. 2021', '李四. 研究. 2021', 'manual', 'title',
     '研究二', '李四', '会议', 2021, NULL, 'inconsistent', 0.4, '{"title":"差异"}',
     'local_cache', 'OpenAlex', '2026-01-01T00:00:00.000Z',
     '2026-01-01T00:00:00.000Z', '2026-01-01T00:00:00.000Z'),
    (102, 1, '[3] 王五. 综述. 2019', '王五. 综述. 2019', 'auto', NULL,
     '综述三', '王五', '期刊', 2019, NULL, 'not_found', NULL, NULL,
     NULL, NULL, NULL,
     '2026-01-01T00:00:00.000Z', '2026-01-01T00:00:00.000Z'),
    (103, 2, '[1] 演示文献. 2022', NULL, 'manual', NULL,
     '演示文献', '演示作者', '演示期刊', 2022, '10.1000/demo', 'needs_review', NULL, NULL,
     NULL, NULL, NULL,
     '2026-01-01T00:00:00.000Z', '2026-01-01T00:00:00.000Z');

INSERT INTO findings(id, project_id, finding_type, signal_type, section_title,
                     paragraph_index, char_start, char_end, quote, ref_seq_snapshot,
                     trigger_reason, detection_source, llm_confidence, status,
                     student_flag, quote_hash, created_at, updated_at) VALUES
    (200, 1, 'citation_structure', 'dangling_citation', '结果', 1, 0, 4, '引用二', 2,
     '编号不在有效集合', 'rule_baseline', NULL, 'pending', NULL, 'h1',
     '2026-01-01T00:00:00.000Z', '2026-01-01T00:00:00.000Z'),
    (201, 1, 'evidence_gap', 'no_citation_marker', '结论', 2, 0, 4, '无引用', NULL,
     '无引用或数据标注', 'llm', 0.7, 'student_explained', NULL, 'h2',
     '2026-01-01T00:00:00.000Z', '2026-01-01T00:00:00.000Z'),
    (202, 1, 'citation_structure', 'dangling_citation', '结果', 3, 0, 4, '编号不存在', 99,
     '编号不在有效集合', 'rule_baseline', NULL, 'teacher_confirmed', NULL, 'h3',
     '2026-01-01T00:00:00.000Z', '2026-01-01T00:00:00.000Z'),
    (203, 1, 'citation_structure', 'dangling_citation', '结果', 4, 0, 4, '引用一', 1,
     '编号不在有效集合', 'rule_baseline', NULL, 'teacher_cleared', NULL, 'h4',
     '2026-01-01T00:00:00.000Z', '2026-01-01T00:00:00.000Z'),
    (204, 1, 'citation_structure', 'dangling_citation', '结果', 5, 0, 4, '引用三', 3,
     '编号不在有效集合', 'rule_baseline', NULL, 'teacher_need_more', NULL, 'h5',
     '2026-01-01T00:00:00.000Z', '2026-01-01T00:00:00.000Z');

INSERT INTO reviews(id, project_id, finding_id, role, action_type, statement,
                    conclusion, reason, operator_label, created_at, updated_at) VALUES
    (300, 1, 200, 'student', 'student_statement', '第一次说明', NULL, NULL, '演示学生',
     '2026-01-02T00:00:00.000Z', '2026-01-02T00:00:00.000Z'),
    (301, 1, 200, 'student', 'student_statement', '第二次说明', NULL, NULL, '演示学生',
     '2026-01-03T00:00:00.000Z', '2026-01-03T00:00:00.000Z'),
    (302, 1, 200, 'teacher', 'teacher_review', NULL, 'need_more', '请补充材料', '演示教师',
     '2026-01-04T00:00:00.000Z', '2026-01-04T00:00:00.000Z');

INSERT INTO attachments(id, project_id, finding_id, review_id, original_filename, stored_key,
                        mime_type, file_ext, file_size, sha256, uploaded_by_role,
                        created_at, updated_at) VALUES
    (400, 1, 200, 300, 'evidence.pdf', 'att-400', 'application/pdf', 'pdf', 30, 'sha-att',
     'student', '2026-01-02T00:00:00.000Z', '2026-01-02T00:00:00.000Z');

INSERT INTO verification_records(id, reference_id, source_type, source_name, query_time,
                                 query_status, match_status, candidates_json, diff_json,
                                 response_summary_json, created_at, updated_at) VALUES
    (500, 100, 'live_api', 'Crossref', '2026-01-01T00:00:00.000Z',
     'success', 'matched', '[{"title":"论文一"}]', NULL, '{"best":"论文一"}',
     '2026-01-01T00:00:00.000Z', '2026-01-01T00:00:00.000Z'),
    (501, 100, 'live_api', 'OpenAlex', '2026-01-01T00:00:00.000Z',
     'timeout', NULL, NULL, NULL, '{"error":"timeout"}',
     '2026-01-01T00:00:00.000Z', '2026-01-01T00:00:00.000Z');
"""


def _make_2200(path: Path, *, extra_sql: str = "") -> None:
    conn = db.connect(path)
    try:
        conn.executescript(FIXTURE_SQL.read_text(encoding="utf-8"))
        conn.executescript(SEED_SQL)
        if extra_sql:
            conn.executescript(extra_sql)
        conn.execute("PRAGMA user_version = 2200")
    finally:
        conn.close()


def _apply_2200_to_2300(path: Path) -> None:
    conn = db.connect(path)
    try:
        conn.execute("BEGIN IMMEDIATE")
        init_db._execute_sql_script(
            conn, (MIGRATION_DIR / "0000_2200_to_2300.sql").read_text(encoding="utf-8")
        )
        conn.execute("COMMIT")
        conn.execute("PRAGMA user_version = 2300")
    finally:
        conn.close()


def _scalar(path_or_conn, sql: str, params=()):
    own = isinstance(path_or_conn, (str, Path))
    conn = sqlite3.connect(str(path_or_conn)) if own else path_or_conn
    try:
        return conn.execute(sql, params).fetchone()[0]
    finally:
        if own:
            conn.close()


def _tables(conn) -> set[str]:
    return {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def _columns(conn, table: str) -> set[str]:
    return {row[1] for row in conn.execute(f'PRAGMA table_info("{table}")')}


# ---------------------------------------------------------------- 2.2 fixture 忠实性

def test_2_2_fixture_has_no_2_3_only_fields(tmp_path):
    path = tmp_path / "p22.db"
    _make_2200(path)
    conn = sqlite3.connect(str(path))
    try:
        assert "document_id" not in _columns(conn, "references")
        assert "document_id" not in _columns(conn, "findings")
        assert "seq_no" not in _columns(conn, "references")
        assert "deleted_at" not in _columns(conn, "references")
        assert "ref_snapshots_json" not in _columns(conn, "findings")
        assert "next_seq_no" not in _columns(conn, "documents")
        assert "role" not in _columns(conn, "documents")
        assert "is_current" not in _columns(conn, "documents")
        assert not {
            "manual_decision", "manual_decision_by", "manual_decision_at", "manual_decision_basis"
        } & _columns(conn, "references")
        assert "reference_confirmations" not in _tables(conn)
        assert "report_snapshots" not in _tables(conn)
        assert "renumber_guard" not in _tables(conn)
    finally:
        conn.close()


# ---------------------------------------------------------------- 2200 → 2300

def test_step_2200_to_2300_structure_and_data(tmp_path):
    path = tmp_path / "p22.db"
    _make_2200(path)
    _apply_2200_to_2300(path)

    conn = sqlite3.connect(str(path))
    try:
        assert init_db._existing_version(path) == 2300
        assert _scalar(conn, "SELECT COUNT(*) FROM projects") == 2
        assert _scalar(conn, "SELECT COUNT(*) FROM documents") == 2
        assert _scalar(conn, "SELECT COUNT(*) FROM reviews") == 3
        assert _scalar(conn, "SELECT COUNT(*) FROM attachments") == 1
        assert _scalar(conn, "SELECT COUNT(*) FROM verification_records") == 2
        assert _scalar(conn, "SELECT COUNT(*) FROM verification_batches") == 0
        assert _scalar(conn, "SELECT COUNT(*) FROM report_snapshots") == 0
        assert _scalar(conn, "SELECT COUNT(*) FROM projection_repairs") == 0
        assert _scalar(conn, "SELECT COUNT(*) FROM reset_guard") == 1

        # 主文档唯一 → role/is_current 回填
        assert conn.execute(
            "SELECT role, is_current FROM documents ORDER BY id"
        ).fetchall() == [("main", 1), ("main", 1)]

        # references.document_id / seq_no
        rows = conn.execute(
            """SELECT id, document_id, seq_no FROM "references" ORDER BY project_id, id"""
        ).fetchall()
        assert rows == [(100, 10, 1), (101, 10, 2), (102, 10, 3), (103, 20, 1)]

        # 旧表与旧索引不得残留
        leftovers = conn.execute(
            "SELECT name FROM sqlite_master WHERE name LIKE '_p22_%' OR name LIKE 'p22_%'"
        ).fetchall()
        assert leftovers == []

        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    finally:
        conn.close()


def test_reference_number_changes_are_initial_rows(tmp_path):
    path = tmp_path / "p22.db"
    _make_2200(path)
    _apply_2200_to_2300(path)

    conn = sqlite3.connect(str(path))
    try:
        rows = conn.execute(
            """SELECT operation_id, old_seq, new_seq, reason, actor_role
               FROM reference_number_changes ORDER BY reference_id"""
        ).fetchall()
        assert len(rows) == 4
        assert [r[2] for r in rows] == [1, 2, 3, 1]
        assert all(r[1] is None for r in rows)
        assert {r[3] for r in rows} == {"initial"}
        assert {r[4] for r in rows} == {"system"}
        assert {r[0] for r in rows} == {"migrate-2200-1", "migrate-2200-2"}
    finally:
        conn.close()


def test_finding_status_mapping(tmp_path):
    path = tmp_path / "p22.db"
    _make_2200(path)
    _apply_2200_to_2300(path)

    conn = sqlite3.connect(str(path))
    try:
        statuses = dict(conn.execute("SELECT id, status FROM findings").fetchall())
        assert statuses == {
            200: "open",
            201: "student_submitted",
            202: "closed_confirmed",
            203: "closed_cleared",
            204: "awaiting_supplement",
        }
    finally:
        conn.close()


def test_snapshot_migration_matches_only_unique_identity(tmp_path):
    path = tmp_path / "p22.db"
    _make_2200(path)
    _apply_2200_to_2300(path)

    conn = sqlite3.connect(str(path))
    try:
        rows = dict(
            (row[0], (row[1], row[2]))
            for row in conn.execute(
                "SELECT id, ref_snapshots_json, snapshot_incomplete FROM findings"
            )
        )
        # 唯一命中：seq 2 → reference_id=101
        payload = json.loads(rows[200][0])
        assert len(payload) == 1
        assert payload[0]["reference_id"] == 101
        assert payload[0]["seq_no"] == 2
        assert payload[0]["document_id"] == 10
        assert payload[0]["title"] == "研究二"
        assert payload[0]["location"]["paragraph_index"] == 1
        assert rows[200][1] == 0

        # 唯一命中：seq 1 / seq 3
        assert json.loads(rows[203][0])[0]["reference_id"] == 100
        assert json.loads(rows[204][0])[0]["reference_id"] == 102

        # 无匹配：不得编造 reference_id
        assert rows[202] == ("[]", 1)

        # 无引用类 finding：允许空数组，且不标不完整
        assert rows[201] == ("[]", 0)
    finally:
        conn.close()


def test_reviews_action_and_round_mapping(tmp_path):
    path = tmp_path / "p22.db"
    _make_2200(path)
    _apply_2200_to_2300(path)

    conn = sqlite3.connect(str(path))
    try:
        rows = conn.execute(
            """SELECT id, action_type, round_no, updated_at = created_at
               FROM reviews ORDER BY id"""
        ).fetchall()
        assert rows == [
            (300, "student_submission", 1, 1),
            (301, "student_submission", 2, 1),
            (302, "teacher_decision", 1, 1),
        ]
    finally:
        conn.close()


def test_verification_record_mapping(tmp_path):
    path = tmp_path / "p22.db"
    _make_2200(path)
    _apply_2200_to_2300(path)

    conn = sqlite3.connect(str(path))
    try:
        rows = conn.execute(
            """SELECT id, query_kind, query_hash, best_candidate_json, batch_id, query_value
               FROM verification_records ORDER BY id"""
        ).fetchall()
        assert rows[0][1] == "bibliographic_search"
        assert rows[0][2].startswith("legacy-2200:500:")
        assert rows[0][3] == '{"best":"论文一"}'
        assert rows[0][4] is None and rows[0][5] is None
        assert rows[1][3] == '{"error":"timeout"}'
    finally:
        conn.close()


def test_no_manual_confirmations_are_fabricated(tmp_path):
    path = tmp_path / "p22.db"
    _make_2200(path)
    _apply_2200_to_2300(path)
    assert _scalar(path, "SELECT COUNT(*) FROM reference_confirmations") == 0


def test_new_indexes_triggers_and_fk_integrity(tmp_path):
    path = tmp_path / "p22.db"
    _make_2200(path)
    _apply_2200_to_2300(path)

    conn = sqlite3.connect(str(path))
    try:
        indexes = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='index'")}
        triggers = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='trigger'")}
        for expected in (
            "idx_projects_demo", "ux_documents_current_main", "ux_refs_seq_active",
            "ix_refs_doc_active", "ux_findings_dedup", "ux_reviews_round_action",
            "idx_rnc_op", "idx_rc_doc", "idx_vr_batch",
        ):
            assert expected in indexes, expected
        for expected in (
            "trg_documents_immutable", "trg_refs_valid_required_insert",
            "trg_refs_valid_required_update", "trg_reviews_no_update",
            "trg_rs_no_delete", "trg_rnc_no_delete", "trg_rc_no_delete",
            "trg_pr_no_delete", "trg_vb_updated_at",
        ):
            assert expected in triggers, expected
        assert "trg_renumber_guard_no_update" not in triggers
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
    finally:
        conn.close()


def test_application_reads_after_2300(tmp_path):
    path = tmp_path / "p22.db"
    _make_2200(path)
    _apply_2200_to_2300(path)

    conn = db.connect(path)
    try:
        status = project_repo.fetch_project_status(conn, 1)
        assert status is not None
        assert status["facts"]["awaiting_student"] is True
        assert status["facts"]["awaiting_teacher"] is True
        assert status["facts"]["teacher_review_completed"] is False
        assert status["facts"]["report_generated"] is False
        assert status["finding_counts"] == {
            "total": 5,
            "open": 1,
            "awaiting_supplement": 1,
            "student_submitted": 1,
            "closed_cleared": 1,
            "closed_confirmed": 1,
        }
        assert conn.execute(
            'SELECT COUNT(*) FROM "references" WHERE document_id = 10'
        ).fetchone()[0] == 3
        assert conn.execute(
            "SELECT COUNT(*) FROM findings WHERE document_id = 10"
        ).fetchone()[0] == 5
    finally:
        conn.close()


# ---------------------------------------------------------------- 全链路与版本

def test_plan_has_continuous_steps(tmp_path):
    planned = init_db._plan_migrations(2200)
    assert [(p.name, v) for p, v in planned] == [
        ("0000_2200_to_2300.sql", 2300),
        ("0001_2300_to_2301.sql", 2301),
        ("0002_2301_to_2302.sql", 2302),
        ("0003_2302_to_2303.sql", 2303),
        ("0004_2303_to_2304.sql", 2304),
    ]


def test_migration_script_does_not_write_version(tmp_path):
    path = tmp_path / "p22.db"
    _make_2200(path)
    conn = db.connect(path)
    try:
        conn.execute("BEGIN IMMEDIATE")
        init_db._execute_sql_script(
            conn, (MIGRATION_DIR / "0000_2200_to_2300.sql").read_text(encoding="utf-8")
        )
        assert db.read_schema_version(conn) == 2200
        assert "student_label" in _columns(conn, "projects")
        assert "status" in _columns(conn, "projects")
        assert "renumber_guard" not in _tables(conn)
        conn.execute("ROLLBACK")
    finally:
        conn.close()


def test_full_chain_2200_to_latest(tmp_path, monkeypatch, capsys):
    path = tmp_path / "p22.db"
    _make_2200(path)
    monkeypatch.setattr(config, "BACKUPS_DIR", tmp_path / "backups")

    assert init_db.initialize(path) == 0
    out = capsys.readouterr().out
    assert "0000_2200_to_2300.sql → 2300" in out
    assert "0001_2300_to_2301.sql → 2301" in out
    assert "0002_2301_to_2302.sql → 2302" in out

    assert init_db._existing_version(path) == db.SCHEMA_VERSION
    conn = db.connect(path)
    try:
        assert "status" not in _columns(conn, "projects")
        assert "citation_sync_detail_json" in _columns(conn, "documents")
        assert "renumber_guard" in _tables(conn)
        assert "renumber_guard" in conn.execute(
            "SELECT sql FROM sqlite_master WHERE type='trigger' AND name='trg_refs_valid_required_insert'"
        ).fetchone()[0]
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
        assert conn.execute("SELECT COUNT(*) FROM findings").fetchone()[0] == 5
        assert conn.execute("SELECT COUNT(*) FROM reference_confirmations").fetchone()[0] == 0
        assert init_db._verify(conn) == []
    finally:
        conn.close()


def test_backup_is_taken_before_migration(tmp_path, monkeypatch):
    path = tmp_path / "p22.db"
    _make_2200(path)
    backups = tmp_path / "backups"
    monkeypatch.setattr(config, "BACKUPS_DIR", backups)

    assert init_db.initialize(path) == 0
    files = list(backups.glob("*.bak"))
    assert len(files) == 1
    assert "v2200" in files[0].name

    backup = sqlite3.connect(str(files[0]))
    try:
        assert backup.execute("PRAGMA user_version").fetchone()[0] == 2200
        assert "status" in _columns(backup, "projects")
        assert "student_label" not in _columns(backup, "projects")
        assert "verification_batches" not in _tables(backup)
        assert backup.execute("SELECT COUNT(*) FROM findings").fetchone()[0] == 5
    finally:
        backup.close()


def test_mid_migration_failure_rolls_back_without_residue(tmp_path, monkeypatch, capsys):
    path = tmp_path / "p22.db"
    _make_2200(path)

    migrations = tmp_path / "migrations"
    migrations.mkdir()
    broken = (MIGRATION_DIR / "0000_2200_to_2300.sql").read_text(encoding="utf-8")
    (migrations / "0000_2200_to_2300.sql").write_text(
        broken + "\nINSERT INTO no_such_table VALUES (1);\n", encoding="utf-8"
    )
    (migrations / "0001_2300_to_2301.sql").write_text(
        (MIGRATION_DIR / "0001_2300_to_2301.sql").read_text(encoding="utf-8"), encoding="utf-8"
    )
    (migrations / "0002_2301_to_2302.sql").write_text(
        (MIGRATION_DIR / "0002_2301_to_2302.sql").read_text(encoding="utf-8"), encoding="utf-8"
    )
    (migrations / "0003_2302_to_2303.sql").write_text(
        (MIGRATION_DIR / "0003_2302_to_2303.sql").read_text(encoding="utf-8"), encoding="utf-8"
    )
    (migrations / "0004_2303_to_2304.sql").write_text(
        (MIGRATION_DIR / "0004_2303_to_2304.sql").read_text(encoding="utf-8"), encoding="utf-8"
    )
    monkeypatch.setattr(config, "MIGRATIONS_DIR", migrations)
    monkeypatch.setattr(config, "BACKUPS_DIR", tmp_path / "backups")

    assert init_db.initialize(path) == 2
    out = capsys.readouterr().out
    assert "已整体回滚" in out

    conn = sqlite3.connect(str(path))
    try:
        assert init_db._existing_version(path) == 2200
        tables = _tables(conn)
        for forbidden in (
            "verification_batches", "report_snapshots", "reference_number_changes",
            "reference_confirmations", "projection_repairs", "reset_guard", "renumber_guard",
        ):
            assert forbidden not in tables, forbidden
        assert not [name for name in tables if name.startswith("_p22_")]
        indexes = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='index'")}
        triggers = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='trigger'")}
        assert "ux_documents_current_main" not in indexes
        assert "p22_idx_projects_demo" in indexes
        assert "trg_documents_immutable" not in triggers
        assert "p22_projects_updated_at" in triggers
        assert "status" in _columns(conn, "projects")
        assert "student_label" not in _columns(conn, "projects")
        assert conn.execute("SELECT COUNT(*) FROM findings").fetchone()[0] == 5
        assert conn.execute("SELECT COUNT(*) FROM reviews").fetchone()[0] == 3
        assert conn.execute("SELECT COUNT(*) FROM verification_records").fetchone()[0] == 2
    finally:
        conn.close()
    assert len(list((tmp_path / "backups").glob("*.bak"))) == 1


def test_version_is_written_only_after_checks(tmp_path, monkeypatch, capsys):
    path = tmp_path / "p22.db"
    _make_2200(path)
    monkeypatch.setattr(config, "BACKUPS_DIR", tmp_path / "backups")
    monkeypatch.setattr(init_db, "_verify", lambda conn: ["injected check failure"])

    assert init_db.initialize(path) == 2
    out = capsys.readouterr().out
    assert "injected check failure" in out
    assert init_db._existing_version(path) == 2200
    conn = sqlite3.connect(str(path))
    try:
        assert "status" in _columns(conn, "projects")
        assert "student_label" not in _columns(conn, "projects")
        assert "verification_batches" not in _tables(conn)
    finally:
        conn.close()


# ---------------------------------------------------------------- 歧义/缺失：停止并给清单

def test_ambiguous_main_document_stops_with_manual_list(tmp_path, monkeypatch, capsys):
    path = tmp_path / "p22.db"
    _make_2200(
        path,
        extra_sql="""INSERT INTO documents(id, project_id, original_filename, stored_key,
                       mime_type, file_ext, file_size, sha256, parse_status)
                   VALUES (11, 1, 'b.docx', 'store-b', 'm', 'docx', 10, 'sha-b', 'success');""",
    )
    backups = tmp_path / "backups"
    monkeypatch.setattr(config, "BACKUPS_DIR", backups)

    assert init_db.initialize(path) == 2
    out = capsys.readouterr().out
    assert "人工清单" in out
    assert "项目 1" in out and "无法唯一确定主文档" in out
    assert init_db._existing_version(path) == 2200
    conn = sqlite3.connect(str(path))
    try:
        assert "status" in _columns(conn, "projects")
    finally:
        conn.close()
    assert not backups.exists() or not list(backups.glob("*.bak"))


def test_missing_main_document_stops_with_manual_list(tmp_path, monkeypatch, capsys):
    path = tmp_path / "p22.db"
    _make_2200(path, extra_sql="DELETE FROM documents WHERE id = 20;")
    monkeypatch.setattr(config, "BACKUPS_DIR", tmp_path / "backups")

    assert init_db.initialize(path) == 2
    out = capsys.readouterr().out
    assert "主文档缺失" in out and "项目 2" in out
    assert init_db._existing_version(path) == 2200
    conn = sqlite3.connect(str(path))
    try:
        assert "status" in _columns(conn, "projects")
        assert conn.execute("SELECT COUNT(*) FROM findings").fetchone()[0] == 5
    finally:
        conn.close()


def test_unknown_2_2_status_stops(tmp_path, monkeypatch, capsys):
    path = tmp_path / "p22.db"
    _make_2200(path)
    conn = sqlite3.connect(str(path))
    conn.execute("PRAGMA ignore_check_constraints = ON")
    conn.execute("UPDATE findings SET status = 'legacy_unknown' WHERE id = 200")
    conn.commit()
    conn.close()

    assert init_db.initialize(path) == 2
    out = capsys.readouterr().out
    assert "无法映射的取值" in out
    assert init_db._existing_version(path) == 2200
