"""迁移 2303 → 2304（reviews.in_response_to_review_id）正向 / 回滚 / 幂等测试。

说明：工作区没有真实 2303 生产库。本文件的 2303 fixture 是**构造 fixture**：
由当前 2304 结构反向还原（删索引 + DROP COLUMN），用于验证 2303→2304 与回滚。
它不代表真实 2303 样本，也不触碰 data/paperproof.db。
"""

from __future__ import annotations

import sqlite3

import config
from database import db
from scripts import init_db

ROLLBACK_SCRIPT = config.MIGRATIONS_DIR / "rollback" / "0004_2304_to_2303_rollback.sql"

REVIEW_COLUMNS_BEFORE = [
    "id", "project_id", "finding_id", "role", "action_type", "round_no", "statement",
    "conclusion", "reason", "operator_label", "idempotency_key", "payload_hash",
    "created_at", "updated_at",
]
REVIEW_COLUMNS_AFTER = REVIEW_COLUMNS_BEFORE + ["in_response_to_review_id"]


def _make_2303_fixture(path) -> None:
    """构造 2303 结构（标注：构造 fixture，非真实历史库）。"""

    conn = db.connect(path)
    try:
        db.apply_schema(conn)  # 先建 2304 结构，再反向还原到 2303 形态
        conn.execute("DROP INDEX idx_reviews_in_response")
        conn.execute("ALTER TABLE reviews DROP COLUMN in_response_to_review_id")
        db.set_schema_version(conn, 2303)

        project_id = conn.execute(
            "INSERT INTO projects(title, is_demo) VALUES ('迁移保留', 1)"
        ).lastrowid
        document_id = conn.execute(
            """INSERT INTO documents(project_id, original_filename, stored_key, mime_type,
                                     file_ext, file_size, sha256, parse_status, content_text)
               VALUES (?, 'keep.docx', 'keep-key', 'm', 'docx', 10, 'keep-sha', 'success', '正文')""",
            (project_id,),
        ).lastrowid
        finding_id = conn.execute(
            """INSERT INTO findings(project_id, document_id, finding_type, signal_type,
                                    paragraph_index, quote, trigger_reason, detection_source,
                                    quote_hash)
               VALUES (?, ?, 'citation_structure', 'dangling_citation', 1, '保留片段',
                       '迁移测试', 'rule_baseline', 'keep-qh')""",
            (project_id, document_id),
        ).lastrowid
        conn.execute(
            """INSERT INTO reviews(project_id, finding_id, role, action_type, round_no, statement)
               VALUES (?, ?, 'student', 'student_submission', 1, '历史说明')""",
            (project_id, finding_id),
        )
    finally:
        conn.close()


def _review_columns(path) -> list[str]:
    conn = sqlite3.connect(str(path))
    try:
        return [row[1] for row in conn.execute("PRAGMA table_info(reviews)")]
    finally:
        conn.close()


def _indexes(path) -> set[str]:
    conn = sqlite3.connect(str(path))
    try:
        return {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='index'")}
    finally:
        conn.close()


def _scalar(path, sql, params=()):
    conn = sqlite3.connect(str(path))
    try:
        return conn.execute(sql, params).fetchone()[0]
    finally:
        conn.close()


def _apply_rollback(path) -> None:
    """在隔离库上执行回滚脚本并写回 user_version（脚本本身不写版本位）。"""

    script = ROLLBACK_SCRIPT.read_text(encoding="utf-8")
    conn = db.connect(path)
    try:
        conn.execute("BEGIN IMMEDIATE")
        init_db._execute_sql_script(conn, script)
        conn.execute("PRAGMA user_version = 2303")
        conn.execute("COMMIT")
    finally:
        conn.close()


# ---------------------------------------------------------------- 正向迁移


def test_migration_2303_to_2304_adds_column_and_index(tmp_path, monkeypatch, capsys):
    path = tmp_path / "paperproof_2303.db"
    _make_2303_fixture(path)
    assert init_db._existing_version(path) == 2303
    assert _review_columns(path) == REVIEW_COLUMNS_BEFORE
    assert "idx_reviews_in_response" not in _indexes(path)

    monkeypatch.setattr(config, "BACKUPS_DIR", tmp_path / "backups")

    assert init_db.initialize(path) == 0
    out = capsys.readouterr().out
    assert "[BACKUP]" in out and "[MIGRATE]" in out and "[OK]" in out

    assert init_db._existing_version(path) == db.SCHEMA_VERSION == 2304
    assert _review_columns(path) == REVIEW_COLUMNS_AFTER
    assert "idx_reviews_in_response" in _indexes(path)
    # 旧数据保留，且历史行新列为 NULL
    assert _scalar(path, "SELECT statement FROM reviews") == "历史说明"
    assert _scalar(path, "SELECT COUNT(*) FROM reviews WHERE in_response_to_review_id IS NULL") == 1

    conn = sqlite3.connect(str(path))
    try:
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
        fk_list = conn.execute("PRAGMA foreign_key_list(reviews)").fetchall()
        assert any(row[3] == "in_response_to_review_id" and row[2] == "reviews" for row in fk_list)
    finally:
        conn.close()

    backups = list((tmp_path / "backups").glob("*.bak"))
    assert len(backups) == 1
    assert "v2303" in backups[0].name
    assert _scalar(backups[0], "PRAGMA user_version") == 2303


def test_migration_is_idempotent(tmp_path, monkeypatch, capsys):
    path = tmp_path / "paperproof_2303.db"
    _make_2303_fixture(path)
    monkeypatch.setattr(config, "BACKUPS_DIR", tmp_path / "backups")

    assert init_db.initialize(path) == 0
    capsys.readouterr()

    assert init_db.initialize(path) == 0
    assert "[SKIP]" in capsys.readouterr().out
    assert init_db._existing_version(path) == db.SCHEMA_VERSION


def test_migration_failure_rolls_back(tmp_path, monkeypatch, capsys):
    path = tmp_path / "paperproof_2303.db"
    _make_2303_fixture(path)

    migrations = tmp_path / "migrations"
    migrations.mkdir()
    (migrations / "0004_2303_to_2304.sql").write_text(
        "ALTER TABLE reviews ADD COLUMN in_response_to_review_id INTEGER REFERENCES reviews(id);\n"
        "INSERT INTO no_such_table VALUES (1);\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(config, "MIGRATIONS_DIR", migrations)
    monkeypatch.setattr(config, "BACKUPS_DIR", tmp_path / "backups")

    assert init_db.initialize(path) == 2
    out = capsys.readouterr().out
    assert "[FAIL]" in out and "已整体回滚" in out

    assert init_db._existing_version(path) == 2303
    assert _review_columns(path) == REVIEW_COLUMNS_BEFORE
    assert _scalar(path, "SELECT COUNT(*) FROM reviews") == 1


# ---------------------------------------------------------------- 回滚


def test_rollback_restores_2303_structure_without_residue(tmp_path, monkeypatch, capsys):
    path = tmp_path / "paperproof_2303.db"
    _make_2303_fixture(path)
    monkeypatch.setattr(config, "BACKUPS_DIR", tmp_path / "backups")
    assert init_db.initialize(path) == 0
    capsys.readouterr()
    assert init_db._existing_version(path) == 2304

    _apply_rollback(path)

    assert init_db._existing_version(path) == 2303
    assert _review_columns(path) == REVIEW_COLUMNS_BEFORE
    assert "idx_reviews_in_response" not in _indexes(path)
    # 既有索引 / 触发器未被破坏
    assert {"ux_reviews_round_action", "ux_reviews_idem"} <= _indexes(path)
    conn = sqlite3.connect(str(path))
    try:
        triggers = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='trigger'")}
        assert {"trg_reviews_no_update", "trg_reviews_no_delete"} <= triggers
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
        assert conn.execute("SELECT COUNT(*) FROM reviews").fetchone()[0] == 1
        assert conn.execute("SELECT statement FROM reviews").fetchone()[0] == "历史说明"
    finally:
        conn.close()


def test_rollback_then_upgrade_again(tmp_path, monkeypatch, capsys):
    """回滚后可再次正向迁移，证明回滚是双向可执行、无残留。"""

    path = tmp_path / "paperproof_2303.db"
    _make_2303_fixture(path)
    monkeypatch.setattr(config, "BACKUPS_DIR", tmp_path / "backups")
    assert init_db.initialize(path) == 0
    capsys.readouterr()

    _apply_rollback(path)
    assert init_db._existing_version(path) == 2303

    assert init_db.initialize(path) == 0
    assert init_db._existing_version(path) == 2304
    assert _review_columns(path) == REVIEW_COLUMNS_AFTER
    assert "idx_reviews_in_response" in _indexes(path)
    assert _scalar(path, "SELECT COUNT(*) FROM reviews") == 1
