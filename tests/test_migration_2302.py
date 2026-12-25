"""迁移 2302 → 2303（findings 去重索引纳入 document_id）与失败回滚测试。

说明：工作区没有真实 2302 生产库。本文件的 2302 fixture 是**构造 fixture**：
由当前 2303 结构反向还原出迁移前形态（旧去重索引，无 document_id），
用于验证 2302→2303。它不代表真实 2302 样本，也不触碰 data/paperproof.db。
"""

from __future__ import annotations

import sqlite3

import config
from database import db
from scripts import init_db

OLD_DEDUP_COLUMNS = ["project_id", "paragraph_index", "signal_type", "quote_hash"]
NEW_DEDUP_COLUMNS = ["project_id", "document_id", "paragraph_index", "signal_type", "quote_hash"]


def _make_2302_fixture(path) -> None:
    """构造 2302 结构（标注：构造 fixture，非真实历史库）。"""

    conn = db.connect(path)
    try:
        db.apply_schema(conn)  # 先建 2303 结构，再反向还原去重索引到 2302 形态
        conn.executescript(
            """
            DROP INDEX ux_findings_dedup;
            CREATE UNIQUE INDEX ux_findings_dedup
                ON findings(project_id, paragraph_index, signal_type, quote_hash);
            PRAGMA user_version = 2302;
            """
        )
        # 2302 还没有 0.4 Phase 2A 的 reviews 关联列（2304 才引入），一并反向还原。
        conn.execute("DROP INDEX idx_reviews_in_response")
        conn.execute("ALTER TABLE reviews DROP COLUMN in_response_to_review_id")
        project_id = conn.execute(
            "INSERT INTO projects(title, is_demo) VALUES ('迁移保留', 1)"
        ).lastrowid
        document_id = conn.execute(
            """INSERT INTO documents(project_id, original_filename, stored_key, mime_type,
                                     file_ext, file_size, sha256, parse_status, content_text)
               VALUES (?, 'keep.docx', 'keep-key', 'm', 'docx', 10, 'keep-sha', 'success', '正文')""",
            (project_id,),
        ).lastrowid
        conn.execute(
            """INSERT INTO findings(project_id, document_id, finding_type, signal_type,
                                    paragraph_index, quote, trigger_reason, detection_source, quote_hash)
               VALUES (?, ?, 'citation_structure', 'dangling_citation', 1, '保留片段',
                       '迁移测试', 'rule_baseline', 'keep-qh')""",
            (project_id, document_id),
        )
    finally:
        conn.close()


def _index_columns(path, index: str) -> list[str]:
    conn = sqlite3.connect(str(path))
    try:
        return [row[2] for row in conn.execute(f"PRAGMA index_info({index})")]
    finally:
        conn.close()


def _scalar(path, sql, params=()):
    conn = sqlite3.connect(str(path))
    try:
        return conn.execute(sql, params).fetchone()[0]
    finally:
        conn.close()


def test_migration_2302_to_2303_preserves_findings(tmp_path, monkeypatch, capsys):
    path = tmp_path / "paperproof_2302.db"
    _make_2302_fixture(path)
    assert init_db._existing_version(path) == 2302
    assert _index_columns(path, "ux_findings_dedup") == OLD_DEDUP_COLUMNS

    monkeypatch.setattr(config, "BACKUPS_DIR", tmp_path / "backups")

    assert init_db.initialize(path) == 0
    out = capsys.readouterr().out
    assert "[BACKUP]" in out and "[MIGRATE]" in out and "[OK]" in out

    assert init_db._existing_version(path) == db.SCHEMA_VERSION == 2304
    assert _index_columns(path, "ux_findings_dedup") == NEW_DEDUP_COLUMNS
    assert _scalar(path, "SELECT COUNT(*) FROM findings") == 1
    assert _scalar(path, "SELECT quote FROM findings") == "保留片段"

    conn = sqlite3.connect(str(path))
    try:
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
    finally:
        conn.close()

    backup_files = list((tmp_path / "backups").glob("*.bak"))
    assert len(backup_files) == 1
    assert "v2302" in backup_files[0].name
    assert _scalar(backup_files[0], "PRAGMA user_version") == 2302


def test_migration_is_idempotent(tmp_path, monkeypatch, capsys):
    path = tmp_path / "paperproof_2302.db"
    _make_2302_fixture(path)
    monkeypatch.setattr(config, "BACKUPS_DIR", tmp_path / "backups")

    assert init_db.initialize(path) == 0
    capsys.readouterr()

    assert init_db.initialize(path) == 0
    assert "[SKIP]" in capsys.readouterr().out
    assert init_db._existing_version(path) == db.SCHEMA_VERSION


def test_migration_failure_rolls_back(tmp_path, monkeypatch, capsys):
    path = tmp_path / "paperproof_2302.db"
    _make_2302_fixture(path)

    migrations = tmp_path / "migrations"
    migrations.mkdir()
    (migrations / "0003_2302_to_2303.sql").write_text(
        "DROP INDEX ux_findings_dedup;\n"
        "INSERT INTO no_such_table VALUES (1);\n",
        encoding="utf-8",
    )
    (migrations / "0004_2303_to_2304.sql").write_text(
        (config.MIGRATIONS_DIR / "0004_2303_to_2304.sql").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    monkeypatch.setattr(config, "MIGRATIONS_DIR", migrations)
    monkeypatch.setattr(config, "BACKUPS_DIR", tmp_path / "backups")

    assert init_db.initialize(path) == 2
    out = capsys.readouterr().out
    assert "[FAIL]" in out and "已整体回滚" in out

    assert init_db._existing_version(path) == 2302
    assert _index_columns(path, "ux_findings_dedup") == OLD_DEDUP_COLUMNS
    assert _scalar(path, "SELECT COUNT(*) FROM findings") == 1
