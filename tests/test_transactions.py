"""事务语义、重试、错误分类与外部 I/O 拦截测试。"""

from __future__ import annotations

import sqlite3
import threading
import time

import pytest

import config
from database import db
from test_environment_and_connection import make_busy_error, make_busy_snapshot_error


def _fast_timeout(monkeypatch, ms: int = 120) -> None:
    monkeypatch.setattr(config, "BUSY_TIMEOUT_MS", ms)
    monkeypatch.setattr(config, "SQLITE_CONNECT_TIMEOUT_S", ms / 1000)


def _holder(path) -> sqlite3.Connection:
    conn = sqlite3.connect(str(path), isolation_level=None, timeout=0)
    conn.execute("BEGIN IMMEDIATE")
    return conn


def test_begin_immediate_blocks_second_writer(db_path, monkeypatch):
    _fast_timeout(monkeypatch, 300)
    holder = sqlite3.connect(str(db_path), isolation_level=None, timeout=0)
    try:
        holder.execute("BEGIN IMMEDIATE")
        started = time.perf_counter()
        contender = db.connect(db_path)
        try:
            with pytest.raises(sqlite3.OperationalError):
                contender.execute("BEGIN IMMEDIATE")
        finally:
            contender.close()
        waited = time.perf_counter() - started
        assert waited >= 0.25, f"第二个写者应阻塞等待，实际 {waited:.3f}s"
    finally:
        holder.execute("ROLLBACK")
        holder.close()

    # 释放锁后可正常写入
    result = db.write_transaction(
        lambda c: c.execute("INSERT INTO projects(title) VALUES ('ok')").rowcount,
        db_path=db_path,
    )
    assert result == 1


def test_transaction_rolls_back_all_tables(db_path):
    def callback(c):
        cur = c.execute("INSERT INTO projects(title) VALUES ('回滚项目')")
        project_id = cur.lastrowid
        cur = c.execute(
            """INSERT INTO documents(project_id, original_filename, stored_key, mime_type,
                                     file_ext, file_size, sha256, parse_status)
               VALUES (?, 'r.docx', 'rollback-key', 'm', 'docx', 1, 'rs', 'pending')""",
            (project_id,),
        )
        document_id = cur.lastrowid
        c.execute(
            """INSERT INTO "references"(project_id, document_id, seq_no, raw_text, origin)
               VALUES (?, ?, 1, 'raw', 'auto')""",
            (project_id, document_id),
        )
        c.execute(
            """INSERT INTO findings(project_id, document_id, finding_type, signal_type,
                                    paragraph_index, quote, trigger_reason, detection_source, quote_hash)
               VALUES (?, ?, 'evidence_gap', 'no_citation_marker', 1, 'q', 'r', 'rule_baseline', 'h')""",
            (project_id, document_id),
        )
        raise RuntimeError("事务中途失败")

    with pytest.raises(RuntimeError):
        db.write_transaction(callback, db_path=db_path)

    conn = db.connect(db_path)
    try:
        assert conn.execute("SELECT COUNT(*) FROM projects").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM documents").fetchone()[0] == 0
        assert conn.execute('SELECT COUNT(*) FROM "references"').fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM findings").fetchone()[0] == 0
    finally:
        conn.close()


def test_retry_replays_whole_transaction(db_path):
    busy = make_busy_error(db_path)
    calls: list[int] = []

    def callback(c):
        calls.append(len(calls) + 1)
        c.execute("INSERT INTO projects(title) VALUES (?)", (f"attempt-{len(calls)}",))
        if len(calls) == 1:
            raise busy
        return "done"

    result = db.write_transaction(callback, db_path=db_path, sleep=lambda _: None)
    assert result == "done"
    assert calls == [1, 2]

    conn = db.connect(db_path)
    try:
        titles = [row[0] for row in conn.execute("SELECT title FROM projects ORDER BY id")]
    finally:
        conn.close()
    # 若只重试最后一条 SQL，第一次尝试的行会残留；整事务重做后只保留第二次
    assert titles == ["attempt-2"], titles


def test_retry_succeeds_after_lock_released(db_path, monkeypatch):
    _fast_timeout(monkeypatch, 100)
    holder = _holder(db_path)
    outcome: dict[str, object] = {}
    retries: list[int] = []

    def worker():
        try:
            outcome["value"] = db.write_transaction(
                lambda c: c.execute("INSERT INTO projects(title) VALUES ('并发')").rowcount,
                db_path=db_path,
                on_retry=lambda attempt, exc: retries.append(attempt),
                sleep=lambda s: None,
            )
        except BaseException as exc:  # pragma: no cover
            outcome["error"] = exc

    thread = threading.Thread(target=worker)
    thread.start()
    time.sleep(0.35)
    holder.execute("ROLLBACK")
    holder.close()
    thread.join(timeout=20)

    assert "error" not in outcome, outcome.get("error")
    assert outcome["value"] == 1
    assert retries, "至少发生一次因 SQLITE_BUSY 的重试"


def test_attempt_cap_is_three(db_path, monkeypatch):
    _fast_timeout(monkeypatch, 80)
    holder = _holder(db_path)
    retries: list[int] = []
    started = time.perf_counter()
    try:
        with pytest.raises(db.TransactionRetryExhausted) as excinfo:
            db.write_transaction(
                lambda c: c.execute("INSERT INTO projects(title) VALUES ('x')"),
                db_path=db_path,
                on_retry=lambda attempt, exc: retries.append(attempt),
            )
    finally:
        holder.execute("ROLLBACK")
        holder.close()
    elapsed = time.perf_counter() - started

    assert excinfo.value.attempts == 3
    assert retries == [1, 2]
    assert isinstance(excinfo.value.last_error, sqlite3.OperationalError)
    assert elapsed >= 0.2, f"3 次尝试应有累计等待，实际 {elapsed:.3f}s"


def test_constraint_error_is_not_retried(db_path):
    calls: list[int] = []
    retries: list[int] = []

    def callback(c):
        calls.append(1)
        c.execute("INSERT INTO projects(title, is_demo) VALUES ('非法', 9)")

    with pytest.raises(sqlite3.IntegrityError):
        db.write_transaction(callback, db_path=db_path, on_retry=lambda a, e: retries.append(a))

    assert len(calls) == 1
    assert retries == []


def test_foreign_key_error_is_not_retried(db_path):
    calls: list[int] = []

    def callback(c):
        calls.append(1)
        c.execute(
            """INSERT INTO documents(project_id, original_filename, stored_key, mime_type,
                                     file_ext, file_size, sha256, parse_status)
               VALUES (123456, 'x.docx', 'fk-key', 'm', 'docx', 1, 'fk', 'pending')"""
        )

    with pytest.raises(sqlite3.IntegrityError):
        db.write_transaction(callback, db_path=db_path)
    assert len(calls) == 1


def test_locked_error_is_not_retried(db_path):
    error = make_locked_error(db_path)
    if error is None:
        pytest.skip("当前环境无法构造 SQLITE_LOCKED（共享缓存表锁未触发）")

    retries: list[int] = []

    def callback(c):
        raise error

    with pytest.raises(db.LockDiagnosisError) as excinfo:
        db.write_transaction(callback, db_path=db_path, on_retry=lambda a, e: retries.append(a))

    assert retries == []
    assert "hint" in excinfo.value.detail


def test_busy_snapshot_is_retried_as_whole_transaction(db_path):
    error = make_busy_snapshot_error(db_path)
    calls: list[int] = []
    kinds: list[str] = []

    def callback(c):
        calls.append(1)
        if len(calls) == 1:
            raise error
        return c.execute("SELECT COUNT(*) FROM projects").fetchone()[0]

    result = db.write_transaction(
        callback,
        db_path=db_path,
        on_retry=lambda attempt, exc: kinds.append(db.classify_error(exc)),
        sleep=lambda _: None,
    )
    assert result == 0
    assert len(calls) == 2, calls
    assert kinds == ["busy_snapshot"]


def test_external_io_is_blocked_inside_write_transaction(db_path):
    def callback(c):
        db.assert_no_external_io("crossref.lookup")
        c.execute("INSERT INTO projects(title) VALUES ('不该提交')")

    with pytest.raises(db.ExternalIoInTransactionError):
        db.write_transaction(callback, db_path=db_path)

    db.assert_no_external_io("事务外调用允许")

    conn = db.connect(db_path)
    try:
        assert conn.execute("SELECT COUNT(*) FROM projects").fetchone()[0] == 0
    finally:
        conn.close()


def test_idempotency_key_unique_with_retry(db_path, seed):
    data = seed()

    def submit():
        return db.write_transaction(
            lambda c: c.execute(
                """INSERT INTO reviews(project_id, finding_id, role, action_type, round_no,
                                       statement, idempotency_key, payload_hash)
                   VALUES (?, ?, 'student', 'student_submission', 1, '说明', 'idem-1', 'hash-1')""",
                (data["project_id"], data["finding_id"]),
            ).rowcount,
            db_path=db_path,
        )

    assert submit() == 1
    with pytest.raises(sqlite3.IntegrityError):
        submit()

    conn = db.connect(db_path)
    try:
        assert conn.execute("SELECT COUNT(*) FROM reviews").fetchone()[0] == 1
    finally:
        conn.close()


def make_locked_error(path):
    """共享缓存模式下制造表级锁，捕获 SQLITE_LOCKED（失败则返回 None）。"""

    uri = f"file:{path.as_posix()}?cache=shared"
    first = sqlite3.connect(uri, uri=True, isolation_level=None, timeout=0)
    second = sqlite3.connect(uri, uri=True, isolation_level=None, timeout=0)
    try:
        first.execute("BEGIN")
        first.execute("SELECT COUNT(*) FROM projects").fetchone()
        try:
            second.execute("DROP TABLE projection_repairs")
        except sqlite3.OperationalError as exc:
            if db.classify_error(exc) == "locked":
                return exc
            return None
        finally:
            if first.in_transaction:
                first.execute("ROLLBACK")
        return None
    finally:
        second.close()
        first.close()
