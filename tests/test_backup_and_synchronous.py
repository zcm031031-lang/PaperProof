"""在线备份、WAL 备份陷阱与 synchronous=FULL/NORMAL 台架对照。"""

from __future__ import annotations

import shutil
import sqlite3
import statistics
import time

import pytest

from database import db
from repositories import project_repo


def _table_counts(path) -> dict[str, int]:
    conn = sqlite3.connect(str(path), isolation_level=None)
    try:
        return {
            "projects": conn.execute("SELECT COUNT(*) FROM projects").fetchone()[0],
            "references": conn.execute('SELECT COUNT(*) FROM "references"').fetchone()[0],
            "integrity": conn.execute("PRAGMA integrity_check").fetchone()[0],
        }
    finally:
        conn.close()


def test_connection_backup_restores_consistent_data(db_path, seed, tmp_path):
    data = seed()
    assert data["project_id"] > 0

    dest = db.backup_database(db_path, dest_dir=tmp_path / "backups", version=db.SCHEMA_VERSION, method="backup_api")
    info = _table_counts(dest)
    assert info["integrity"] == "ok"
    assert info["projects"] == 1
    assert info["references"] == 1


def test_vacuum_into_backup_restores_consistent_data(db_path, seed, tmp_path):
    seed()
    dest = db.backup_database(db_path, dest_dir=tmp_path / "backups", version=db.SCHEMA_VERSION, method="vacuum_into")
    info = _table_counts(dest)
    assert info["integrity"] == "ok"
    assert info["projects"] == 1
    assert info["references"] == 1


def test_backup_api_restore_supports_application_reads(db_path, seed, tmp_path):
    """Connection.backup → 独立临时库 → 结构与业务读取全部可用。"""

    data = seed()
    dest = db.backup_database(
        db_path, dest_dir=tmp_path / "backups", version=db.SCHEMA_VERSION, method="backup_api"
    )

    restored = db.connect(dest)
    try:
        assert restored.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert restored.execute("PRAGMA foreign_key_check").fetchall() == []
        assert db.read_schema_version(restored) == db.SCHEMA_VERSION
        assert restored.execute(
            'SELECT COUNT(*) FROM "references" WHERE document_id = ?', (data["document_id"],)
        ).fetchone()[0] == 1
        assert restored.execute("SELECT COUNT(*) FROM renumber_guard").fetchone()[0] == 0
        status = project_repo.fetch_project_status(restored, data["project_id"])
        assert status is not None
        assert status["facts"]["awaiting_student"] is True
        assert status["finding_counts"]["total"] == 1
    finally:
        restored.close()


def test_wal_copy_without_sidecar_loses_committed_rows(tmp_path):
    """反例：WAL 模式下只复制 .db 文件不构成完整备份。"""

    source = tmp_path / "wal_source.db"
    holder = sqlite3.connect(str(source), isolation_level=None)
    try:
        holder.execute("PRAGMA journal_mode=WAL")
        holder.execute("CREATE TABLE t(id INTEGER PRIMARY KEY, v TEXT)")
        holder.execute("BEGIN IMMEDIATE")
        holder.execute("INSERT INTO t(v) VALUES ('已提交')")
        holder.execute("COMMIT")

        assert sqlite3.connect(str(source)).execute("SELECT COUNT(*) FROM t").fetchone()[0] == 1

        naive_copy = tmp_path / "naive_copy.db"
        shutil.copy2(source, naive_copy)
        naive_conn = sqlite3.connect(str(naive_copy))
        try:
            naive_count = naive_conn.execute("SELECT COUNT(*) FROM t").fetchone()[0]
            naive_note = "表存在但缺行"
        except sqlite3.OperationalError as exc:
            naive_count = 0
            naive_note = f"副本连表结构都缺失：{exc}"
        finally:
            naive_conn.close()

        holder.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        full_copy = tmp_path / "after_checkpoint.db"
        shutil.copy2(source, full_copy)
        full_count = sqlite3.connect(str(full_copy)).execute("SELECT COUNT(*) FROM t").fetchone()[0]
    finally:
        holder.close()

    assert naive_count == 0, f"只复制 .db 时应丢失仍未 checkpoint 的已提交数据（{naive_note}）"
    assert full_count == 1, "checkpoint 后复制才完整；正式备份应使用 backup API 或 VACUUM INTO"


def _benchmark(path, mode: str, samples: int = 120) -> dict[str, float]:
    conn = sqlite3.connect(str(path), isolation_level=None)
    try:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute(f"PRAGMA synchronous={mode}")
        assert conn.execute("PRAGMA synchronous").fetchone()[0] == {"FULL": 2, "NORMAL": 1}[mode]
        conn.execute("CREATE TABLE IF NOT EXISTS bench(id INTEGER PRIMARY KEY, v TEXT)")
        durations = []
        for index in range(samples):
            started = time.perf_counter()
            conn.execute("BEGIN IMMEDIATE")
            conn.execute("INSERT INTO bench(v) VALUES (?)", (f"v-{index}",))
            conn.execute("COMMIT")
            durations.append(time.perf_counter() - started)
        assert conn.execute("SELECT COUNT(*) FROM bench").fetchone()[0] == samples
    finally:
        conn.close()
    return {
        "samples": samples,
        "mean_ms": statistics.fmean(durations) * 1000,
        "median_ms": statistics.median(durations) * 1000,
        "max_ms": max(durations) * 1000,
        "min_ms": min(durations) * 1000,
    }


def test_synchronous_full_vs_normal_benchmark(tmp_path, capsys):
    """台架数据，不是生产结论：每次仅 1 行 INSERT，单事务提交。"""

    full = _benchmark(tmp_path / "sync_full.db", "FULL")
    normal = _benchmark(tmp_path / "sync_normal.db", "NORMAL")

    lines = [
        "synchronous 台架（每次 1 行 INSERT，单事务提交，WAL）",
        f"FULL  : n={full['samples']} mean={full['mean_ms']:.3f}ms median={full['median_ms']:.3f}ms "
        f"max={full['max_ms']:.3f}ms min={full['min_ms']:.3f}ms",
        f"NORMAL: n={normal['samples']} mean={normal['mean_ms']:.3f}ms median={normal['median_ms']:.3f}ms "
        f"max={normal['max_ms']:.3f}ms min={normal['min_ms']:.3f}ms",
        f"FULL/NORMAL mean 比值={full['mean_ms'] / normal['mean_ms']:.2f}x",
    ]
    for line in lines:
        print(line)
    assert full["samples"] == normal["samples"] == 120
