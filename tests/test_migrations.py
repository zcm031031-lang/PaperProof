"""迁移 2300 → 2302（含 2301）与迁移链/失败回滚测试。

说明：工作区没有真实 2.2 数据库，也没有 2.2 PDR。本文件的 2300 fixture 是
**构造 fixture**：由当前 2302 结构反向还原出迁移前形态（projects.status +
(is_demo,status) 索引 + 旧必填触发器 + 无 renumber_guard + 无 P1 诊断列），
用于验证 2300→2301→2302。它不代表真实 2.2 样本，也不能替代 2.2→2.3 的全链路验证。
"""

from __future__ import annotations

import sqlite3

import config
from database import db
from scripts import init_db


def _make_2300_fixture(path) -> None:
    """构造 2300 结构（标注：构造 fixture，非真实历史库）。"""

    conn = db.connect(path)
    try:
        db.apply_schema(conn)  # 先建 2301 结构，再反向还原到 2300 形态
        conn.executescript(
            """
            DROP TRIGGER trg_renumber_guard_no_update;
            DROP TRIGGER trg_renumber_guard_delete_requires_complete;
            DROP TRIGGER trg_refs_valid_required_insert;
            DROP TRIGGER trg_refs_valid_required_update;
            DROP TABLE renumber_guard;

            ALTER TABLE documents DROP COLUMN citation_sync_detail_json;
            ALTER TABLE documents DROP COLUMN citation_sync_checked_at;

            CREATE TRIGGER trg_refs_valid_required_insert
            BEFORE INSERT ON "references"
            WHEN NEW.deleted_at IS NULL AND (NEW.document_id IS NULL OR NEW.seq_no IS NULL)
            BEGIN
                SELECT RAISE(ABORT, 'active reference requires document_id and seq_no');
            END;

            CREATE TRIGGER trg_refs_valid_required_update
            BEFORE UPDATE ON "references"
            WHEN NEW.deleted_at IS NULL AND (NEW.document_id IS NULL OR NEW.seq_no IS NULL)
            BEGIN
                SELECT RAISE(ABORT, 'active reference requires document_id and seq_no');
            END;

            DROP INDEX idx_projects_demo;
            ALTER TABLE projects ADD COLUMN status TEXT NOT NULL DEFAULT 'open';
            CREATE INDEX idx_projects_demo ON projects(is_demo, status);

            PRAGMA user_version = 2300;
            """
        )
        # 2300 还没有 0.4 Phase 2A 的 reviews 关联列（2304 才引入），一并反向还原。
        conn.execute("DROP INDEX idx_reviews_in_response")
        conn.execute("ALTER TABLE reviews DROP COLUMN in_response_to_review_id")
        project_id = conn.execute(
            "INSERT INTO projects(title, status, is_demo) VALUES ('迁移保留项目', 'open', 1)"
        ).lastrowid
        document_id = conn.execute(
            """INSERT INTO documents(project_id, original_filename, stored_key, mime_type,
                                     file_ext, file_size, sha256, parse_status, content_text)
               VALUES (?, 'keep.docx', 'keep-key', 'm', 'docx', 10, 'keep-sha', 'success', '正文')""",
            (project_id,),
        ).lastrowid
        conn.execute(
            """INSERT INTO "references"(project_id, document_id, seq_no, raw_text, origin)
               VALUES (?, ?, 1, '[1] 保留文献', 'auto')""",
            (project_id, document_id),
        )
        conn.execute(
            """INSERT INTO findings(project_id, document_id, finding_type, signal_type,
                                    paragraph_index, quote, trigger_reason, detection_source, quote_hash)
               VALUES (?, ?, 'citation_structure', 'dangling_citation', 1, '保留片段',
                       '迁移测试', 'rule_baseline', 'keep-qh')""",
            (project_id, document_id),
        )
    finally:
        conn.close()


def _columns(path, table: str) -> set[str]:
    conn = sqlite3.connect(str(path))
    try:
        return {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}
    finally:
        conn.close()


def _scalar(path, sql: str, params=()):
    conn = sqlite3.connect(str(path))
    try:
        return conn.execute(sql, params).fetchone()[0]
    finally:
        conn.close()


def test_migration_2300_to_latest_succeeds_and_preserves_data(tmp_path, monkeypatch, capsys):
    path = tmp_path / "paperproof_2300.db"
    _make_2300_fixture(path)
    assert init_db._existing_version(path) == 2300
    assert "status" in _columns(path, "projects")

    backups = tmp_path / "backups"
    monkeypatch.setattr(config, "BACKUPS_DIR", backups)

    assert init_db.initialize(path) == 0
    out = capsys.readouterr().out
    assert "[BACKUP]" in out and "[MIGRATE]" in out and "[OK]" in out

    assert init_db._existing_version(path) == db.SCHEMA_VERSION == 2304
    assert "status" not in _columns(path, "projects")
    assert "citation_sync_detail_json" in _columns(path, "documents")
    assert "renumber_guard" in {
        row[0] for row in sqlite3.connect(str(path)).execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        )
    }
    assert _scalar(path, "SELECT title FROM projects") == "迁移保留项目"
    assert _scalar(path, 'SELECT raw_text FROM "references"') == "[1] 保留文献"
    assert _scalar(path, "SELECT COUNT(*) FROM findings") == 1

    backup_files = list(backups.glob("*.bak"))
    assert len(backup_files) == 1
    assert "v2300" in backup_files[0].name
    assert _scalar(backup_files[0], "PRAGMA user_version") == 2300
    assert "status" in _columns(backup_files[0], "projects"), "备份必须是迁移前状态"


def test_migration_is_idempotent(tmp_path, monkeypatch, capsys):
    path = tmp_path / "paperproof_2300.db"
    _make_2300_fixture(path)
    monkeypatch.setattr(config, "BACKUPS_DIR", tmp_path / "backups")
    assert init_db.initialize(path) == 0
    capsys.readouterr()

    assert init_db.initialize(path) == 0
    assert "[SKIP]" in capsys.readouterr().out
    assert init_db._existing_version(path) == db.SCHEMA_VERSION


def test_migration_failure_rolls_back_entirely(tmp_path, monkeypatch, capsys):
    path = tmp_path / "paperproof_2300.db"
    _make_2300_fixture(path)

    migrations = tmp_path / "migrations"
    migrations.mkdir()
    for name in ("0001_2300_to_2301.sql", "0002_2301_to_2302.sql",
                 "0003_2302_to_2303.sql", "0004_2303_to_2304.sql"):
        (migrations / name).write_text(
            (config.MIGRATIONS_DIR / name).read_text(encoding="utf-8"),
            encoding="utf-8",
        )
    (migrations / "0002_2301_to_2302.sql").write_text(
        "ALTER TABLE documents ADD COLUMN injected TEXT;\n"
        "INSERT INTO no_such_table VALUES (1);\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(config, "MIGRATIONS_DIR", migrations)
    monkeypatch.setattr(config, "BACKUPS_DIR", tmp_path / "backups")

    assert init_db.initialize(path) == 2
    out = capsys.readouterr().out
    assert "[FAIL]" in out and "已整体回滚" in out

    assert init_db._existing_version(path) == 2300
    columns = _columns(path, "projects")
    assert "injected" not in columns
    assert "status" in columns
    assert _scalar(
        path, "SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name='renumber_guard'"
    ) == 0, "G6 对象不得在失败迁移中残留"
    assert _scalar(path, "SELECT title FROM projects") == "迁移保留项目"
    assert len(list((tmp_path / "backups").glob("*.bak"))) == 1


def test_migration_chain_gap_stops_without_touching_db(tmp_path, monkeypatch, capsys):
    path = tmp_path / "paperproof_2100.db"
    _make_2300_fixture(path)
    conn = sqlite3.connect(str(path))
    conn.execute("PRAGMA user_version = 2100")
    conn.commit()
    conn.close()

    backups = tmp_path / "backups"
    monkeypatch.setattr(config, "BACKUPS_DIR", backups)

    assert init_db.initialize(path) == 2
    out = capsys.readouterr().out
    assert "迁移链断裂" in out
    assert init_db._existing_version(path) == 2100
    assert "status" in _columns(path, "projects")
    assert not backups.exists() or not list(backups.glob("*.bak"))


def test_new_database_is_created_at_latest_version(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "BACKUPS_DIR", tmp_path / "backups")
    path = tmp_path / "fresh.db"
    assert init_db.initialize(path) == 0
    assert init_db._existing_version(path) == db.SCHEMA_VERSION == 2304
    assert "status" not in _columns(path, "projects")
    assert "citation_sync_detail_json" in _columns(path, "documents")
    assert _scalar(
        path, "SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name='renumber_guard'"
    ) == 1
    conn = db.connect(path)
    try:
        assert init_db._verify(conn) == []
    finally:
        conn.close()
