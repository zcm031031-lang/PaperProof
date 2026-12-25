"""核验记录的集中数据访问（PDR 5.4 / 7.4）。

只做 SQL 读写；匹配判定与状态流转在 ``services.verification_service``。
"""

from __future__ import annotations

import json
import sqlite3

_COLUMNS = (
    "id", "reference_id", "batch_id", "query_hash", "query_kind", "query_value",
    "source_name", "source_type", "query_time", "query_status", "match_status",
    "http_status", "latency_ms", "candidates_json", "error_code",
    "error_message", "created_at",
)
_SELECT = ", ".join(_COLUMNS)


def insert_record(
    conn: sqlite3.Connection,
    *,
    reference_id: int,
    query_hash: str,
    query_kind: str,
    query_value: str,
    source_name: str,
    source_type: str,
    query_time: str,
    query_status: str,
    match_status: str | None,
    http_status: int | None,
    latency_ms: int | None,
    candidates: list[dict],
    error_code: str | None,
    error_message: str | None,
    created_at: str,
    batch_id: int | None = None,
) -> int:
    cursor = conn.execute(
        """INSERT INTO "verification_records"(
               reference_id, batch_id, query_hash, query_kind, query_value,
               source_name, source_type, query_time, query_status, match_status,
               http_status, latency_ms, candidates_json, error_code,
               error_message, created_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            reference_id,
            batch_id,
            query_hash,
            query_kind,
            query_value,
            source_name,
            source_type,
            query_time,
            query_status,
            match_status,
            http_status,
            latency_ms,
            json.dumps(candidates, ensure_ascii=False),
            error_code,
            error_message,
            created_at,
        ),
    )
    return int(cursor.lastrowid)


def fetch_records(conn: sqlite3.Connection, reference_id: int) -> list[dict]:
    rows = conn.execute(
        f'SELECT {_SELECT} FROM "verification_records" WHERE reference_id = ? '
        "ORDER BY id DESC",
        (reference_id,),
    ).fetchall()
    records = []
    for row in rows:
        item = dict(zip(_COLUMNS, row)) if not isinstance(row, sqlite3.Row) else dict(row)
        item["candidates"] = json.loads(item.pop("candidates_json") or "[]")
        item["candidate_count"] = len(item["candidates"])
        records.append(item)
    return records


def find_cached_success(
    conn: sqlite3.Connection,
    *,
    source_name: str,
    query_kind: str,
    query_hash: str,
    since: str,
) -> dict | None:
    """查找缓存窗口内同一查询的成功记录（优先真实接口查询）。"""

    row = conn.execute(
        f"""SELECT {_SELECT} FROM "verification_records"
             WHERE source_name = ? AND query_kind = ? AND query_hash = ?
               AND query_status = 'success' AND query_time >= ?
             ORDER BY (source_type = 'live_api') DESC, id DESC
             LIMIT 1""",
        (source_name, query_kind, query_hash, since),
    ).fetchone()
    if row is None:
        return None
    item = dict(zip(_COLUMNS, row)) if not isinstance(row, sqlite3.Row) else dict(row)
    item["candidates"] = json.loads(item.pop("candidates_json") or "[]")
    item["candidate_count"] = len(item["candidates"])
    return item


# ---------------------------------------------------------------- 核验批次（G6）

_BATCH_COLUMNS = (
    "id", "project_id", "document_id", "batch_status", "total_refs", "done_refs",
    "failed_refs", "unresolved_failures", "is_current", "started_at", "completed_at",
)
_BATCH_SELECT = ", ".join(_BATCH_COLUMNS)


def fetch_current_batches(conn: sqlite3.Connection, document_id: int) -> list[dict]:
    """该文档下全部 ``is_current=1`` 的批次（>1 条即批次数据完整性异常）。"""

    rows = conn.execute(
        f"""SELECT {_BATCH_SELECT} FROM verification_batches
            WHERE document_id = ? AND is_current = 1 ORDER BY id""",
        (int(document_id),),
    ).fetchall()
    return [dict(zip(_BATCH_COLUMNS, row)) if not isinstance(row, sqlite3.Row) else dict(row) for row in rows]


def fetch_batch(conn: sqlite3.Connection, batch_id: int) -> dict | None:
    row = conn.execute(
        f"SELECT {_BATCH_SELECT} FROM verification_batches WHERE id = ?",
        (int(batch_id),),
    ).fetchone()
    if row is None:
        return None
    return dict(zip(_BATCH_COLUMNS, row)) if not isinstance(row, sqlite3.Row) else dict(row)


def insert_batch(
    conn: sqlite3.Connection,
    *,
    project_id: int,
    document_id: int,
    total_refs: int,
    started_at: str,
) -> int:
    """插入一条 ``running`` + ``is_current=1`` 的批次。"""

    cursor = conn.execute(
        """INSERT INTO verification_batches(project_id, document_id, batch_status,
                                             total_refs, done_refs, failed_refs,
                                             unresolved_failures, is_current, started_at)
           VALUES (?, ?, 'running', ?, 0, 0, 0, 1, ?)""",
        (int(project_id), int(document_id), int(total_refs), started_at),
    )
    return int(cursor.lastrowid)


def demote_current_batches(conn: sqlite3.Connection, document_id: int) -> int:
    """只把当前标记降级为 0；不改写其他字段（历史批次事实保持原样）。"""

    cursor = conn.execute(
        """UPDATE verification_batches SET is_current = 0
            WHERE document_id = ? AND is_current = 1""",
        (int(document_id),),
    )
    return cursor.rowcount


def normalize_running_batches(conn: sqlite3.Connection, document_id: int) -> int:
    """把残留 ``running`` 归一为 ``interrupted``（必须带状态条件，不翻转已完成批次）。"""

    cursor = conn.execute(
        """UPDATE verification_batches SET batch_status = 'interrupted'
            WHERE document_id = ? AND batch_status = 'running'""",
        (int(document_id),),
    )
    return cursor.rowcount


def update_batch(
    conn: sqlite3.Connection,
    batch_id: int,
    *,
    batch_status: str | None = None,
    total_refs: int | None = None,
    done_refs: int | None = None,
    failed_refs: int | None = None,
    unresolved_failures: int | None = None,
    completed_at: str | None = None,
) -> int:
    """更新批次计数与状态（只允许服务层在写事务内调用）。"""

    assignments: list[str] = []
    params: list = []
    for column, value in (
        ("batch_status", batch_status),
        ("total_refs", total_refs),
        ("done_refs", done_refs),
        ("failed_refs", failed_refs),
        ("unresolved_failures", unresolved_failures),
        ("completed_at", completed_at),
    ):
        if value is not None:
            assignments.append(f"{column} = ?")
            params.append(value)
    if not assignments:
        return 0
    params.append(int(batch_id))
    cursor = conn.execute(
        f"UPDATE verification_batches SET {', '.join(assignments)} WHERE id = ?",
        tuple(params),
    )
    return cursor.rowcount


def batch_record_facts(conn: sqlite3.Connection, batch_id: int) -> list[dict]:
    """该批次内每条记录的文献归属、内容标识与结果（只读，用于实时重算）。"""

    rows = conn.execute(
        """SELECT id, reference_id, query_hash, query_status, source_name, query_time
             FROM verification_records WHERE batch_id = ? ORDER BY id""",
        (int(batch_id),),
    ).fetchall()
    keys = ("id", "reference_id", "query_hash", "query_status", "source_name", "query_time")
    return [dict(zip(keys, row)) if not isinstance(row, sqlite3.Row) else dict(row) for row in rows]


def success_hash_map(conn: sqlite3.Connection, document_id: int) -> dict[int, set[str]]:
    """该文档下每条文献的**全部**成功记录内容标识（不限批次），用于判定“当前内容已有成功查询”。"""

    rows = conn.execute(
        """SELECT r.reference_id, r.query_hash
             FROM verification_records r
             JOIN "references" f ON f.id = r.reference_id
            WHERE f.document_id = ? AND r.query_status = 'success'""",
        (int(document_id),),
    ).fetchall()
    result: dict[int, set[str]] = {}
    for reference_id, query_hash in rows:
        result.setdefault(int(reference_id), set()).add(query_hash)
    return result
