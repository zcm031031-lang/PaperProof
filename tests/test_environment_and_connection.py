"""环境、连接参数与错误分类测试。"""

from __future__ import annotations

import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]

import config  # noqa: E402
from database import db  # noqa: E402


# ---------------------------------------------------------------- 环境与配置

def test_venv_interpreter_is_used():
    assert sys.version_info[:2] == (3, 11), sys.version
    assert ".venv" in sys.executable.lower(), sys.executable


def test_sqlite_runtime_version_meets_project_minimum():
    version = tuple(int(part) for part in sqlite3.sqlite_version.split("."))
    assert version >= (3, 35, 0), sqlite3.sqlite_version


def test_config_paths_do_not_depend_on_cwd(tmp_path):
    env = dict(os.environ)
    env["PYTHONPATH"] = str(PROJECT_ROOT)
    code = (
        "import config, os;"
        "print(config.BASE_DIR);"
        f"print(config.DB_PATH);"
        f"print(os.path.basename(os.getcwd()))"
    )
    out = subprocess.run(
        [sys.executable, "-c", code],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip().splitlines()
    assert Path(out[0]) == PROJECT_ROOT
    assert Path(out[1]) == PROJECT_ROOT / "data" / "paperproof.db"
    assert out[2] == tmp_path.name


# ---------------------------------------------------------------- 连接参数

def test_connection_pragmas_are_verified(conn):
    assert conn.execute("PRAGMA journal_mode").fetchone()[0].lower() == "wal"
    assert conn.execute("PRAGMA synchronous").fetchone()[0] == 2  # FULL
    assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    assert conn.execute("PRAGMA busy_timeout").fetchone()[0] == config.BUSY_TIMEOUT_MS
    assert conn.isolation_level is None


def test_foreign_keys_block_orphan_rows(conn):
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO documents(project_id, original_filename, stored_key, mime_type,"
            " file_ext, file_size, sha256, parse_status) "
            "VALUES (999999, 'x.docx', 'k', 'm', 'docx', 1, 's', 'pending')"
        )


def test_read_only_connection_can_read_but_not_write(db_path):
    ro = db.connect(db_path, read_only=True)
    try:
        assert ro.execute("SELECT COUNT(*) FROM projects").fetchone()[0] == 0
        with pytest.raises(sqlite3.OperationalError):
            ro.execute("INSERT INTO projects(title) VALUES ('x')")
    finally:
        ro.close()


def test_read_only_connection_requires_existing_file(tmp_path):
    with pytest.raises(db.DatabaseConfigurationError):
        db.connect(tmp_path / "missing.db", read_only=True)


# ---------------------------------------------------------------- 错误分类

def test_classify_constraint_error(conn):
    try:
        conn.execute("INSERT INTO projects(title, is_demo) VALUES ('x', 5)")
    except sqlite3.IntegrityError as exc:
        assert db.classify_error(exc) == "constraint"
    else:  # pragma: no cover
        pytest.fail("CHECK 约束未生效")


def test_classify_busy_error_from_real_lock(db_path):
    error = make_busy_error(db_path)
    assert db.classify_error(error) == "busy"
    assert db.is_retryable(error) is True


def test_classify_busy_snapshot_has_priority_over_busy(db_path):
    error = make_busy_snapshot_error(db_path)
    # 普通 BUSY 与 BUSY_SNAPSHOT 的 errorcode 低 8 位相同，必须按扩展码优先识别
    assert db.error_code(error) == db.SQLITE_BUSY_SNAPSHOT, (db.error_code(error), db.error_name(error))
    assert db.classify_error(error) == "busy_snapshot"


# ---------------------------------------------------------------- 构造真实错误的工具

def make_busy_error(path: Path) -> sqlite3.OperationalError:
    """两个连接竞争写锁，捕获真实的 SQLITE_BUSY。"""

    holder = sqlite3.connect(str(path), isolation_level=None, timeout=0)
    contender = sqlite3.connect(str(path), isolation_level=None, timeout=0)
    try:
        holder.execute("PRAGMA journal_mode=WAL")
        holder.execute("CREATE TABLE IF NOT EXISTS lock_probe(x)")
        holder.execute("BEGIN IMMEDIATE")
        try:
            contender.execute("BEGIN IMMEDIATE")
        except sqlite3.OperationalError as exc:
            return exc
        finally:
            if holder.in_transaction:
                holder.execute("ROLLBACK")
        raise AssertionError("预期 SQLITE_BUSY 未发生")
    finally:
        contender.close()
        holder.close()


def make_busy_snapshot_error(path: Path) -> sqlite3.OperationalError:
    """WAL 下：读事务基于旧快照升级写入时，SQLite 返回 SQLITE_BUSY_SNAPSHOT。"""

    reader = sqlite3.connect(str(path), isolation_level=None, timeout=0)
    writer = sqlite3.connect(str(path), isolation_level=None, timeout=0)
    try:
        reader.execute("PRAGMA journal_mode=WAL")
        reader.execute("PRAGMA busy_timeout=0")
        reader.execute("CREATE TABLE IF NOT EXISTS snap_probe(x INTEGER)")
        reader.execute("INSERT INTO snap_probe(x) VALUES (1)")
        reader.execute("BEGIN")
        reader.execute("SELECT COUNT(*) FROM snap_probe").fetchone()  # 建立读快照
        writer.execute("BEGIN IMMEDIATE")
        writer.execute("INSERT INTO snap_probe(x) VALUES (2)")
        writer.execute("COMMIT")
        try:
            reader.execute("INSERT INTO snap_probe(x) VALUES (3)")
        except sqlite3.OperationalError as exc:
            return exc
        finally:
            if reader.in_transaction:
                reader.execute("ROLLBACK")
        raise AssertionError("预期 SQLITE_BUSY_SNAPSHOT 未发生")
    finally:
        writer.close()
        reader.close()
