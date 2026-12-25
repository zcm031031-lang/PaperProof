"""参考文献表的集中数据访问（PDR 7.4）。

编号分配与重排仍只在 ``services.reference_service`` 的写事务内完成；
本模块只提供 SQL 读写，不计算编号、不改同步状态。
"""

from __future__ import annotations

import sqlite3

from parsers.normalization import normalize_reference

_REFERENCE_COLUMNS = (
    "id", "project_id", "document_id", "seq_no", "deleted_at", "raw_text",
    "confirmed_text", "origin", "edited_fields", "title_raw", "title_main",
    "title_sub", "title", "authors", "venue", "year", "doi", "match_status",
    "human_review_status", "confidence", "diff_json", "source_type",
    "source_name", "query_time", "created_at", "updated_at",
)
_SELECT_COLUMNS = ", ".join(_REFERENCE_COLUMNS)


def fetch_active(
    conn: sqlite3.Connection, document_id: int, *, order_by_seq: bool = True
) -> list[dict]:
    order = "seq_no, id" if order_by_seq else "id"
    rows = conn.execute(
        f"""SELECT {_SELECT_COLUMNS} FROM "references"
            WHERE document_id = ? AND deleted_at IS NULL
            ORDER BY {order}""",
        (document_id,),
    ).fetchall()
    return [_row_to_dict(row) for row in rows]


def fetch_active_seq_map(conn: sqlite3.Connection, document_id: int) -> dict[int, int | None]:
    rows = conn.execute(
        """SELECT id, seq_no FROM "references"
           WHERE document_id = ? AND deleted_at IS NULL""",
        (document_id,),
    ).fetchall()
    return {int(row[0]): row[1] for row in rows}


def fetch_reference(conn: sqlite3.Connection, reference_id: int) -> dict | None:
    row = conn.execute(
        f'SELECT {_SELECT_COLUMNS} FROM "references" WHERE id = ?',
        (reference_id,),
    ).fetchone()
    return _row_to_dict(row)


def insert_reference(
    conn: sqlite3.Connection,
    *,
    project_id: int,
    document_id: int,
    seq_no: int | None,
    raw_text: str,
    origin: str,
    confirmed_text: str | None = None,
    title: str | None = None,
    authors: str | None = None,
    venue: str | None = None,
    year: int | None = None,
    doi: str | None = None,
) -> int:
    cursor = conn.execute(
        """INSERT INTO "references"(
               project_id, document_id, seq_no, raw_text, confirmed_text,
               origin, title, authors, venue, year, doi)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            project_id,
            document_id,
            seq_no,
            raw_text,
            confirmed_text,
            origin,
            title,
            authors,
            venue,
            year,
            doi,
        ),
    )
    return int(cursor.lastrowid)


def mark_deleted(conn: sqlite3.Connection, reference_id: int, deleted_at: str) -> int:
    cursor = conn.execute(
        'UPDATE "references" SET deleted_at = ? WHERE id = ? AND deleted_at IS NULL',
        (deleted_at, reference_id),
    )
    return cursor.rowcount


def clear_deleted(conn: sqlite3.Connection, reference_id: int) -> int:
    cursor = conn.execute(
        'UPDATE "references" SET deleted_at = NULL WHERE id = ? AND deleted_at IS NOT NULL',
        (reference_id,),
    )
    return cursor.rowcount


def fetch_all(conn: sqlite3.Connection, document_id: int) -> list[dict]:
    """返回全部条目（含软删除），供页面展示与恢复操作选择。"""

    rows = conn.execute(
        f"""SELECT {_SELECT_COLUMNS} FROM "references"
            WHERE document_id = ? ORDER BY seq_no, id""",
        (document_id,),
    ).fetchall()
    return [_row_to_dict(row) for row in rows]


def update_editable_fields(
    conn: sqlite3.Connection,
    reference_id: int,
    *,
    confirmed_text: str | None,
    title: str | None,
    authors: str | None,
    venue: str | None,
    year: int | None,
    doi: str | None,
    edited_fields: str,
    updated_at: str,
    expected_updated_at: str | None = None,
) -> int:
    """写入人工确认后的书目字段；``raw_text`` 永不在此处修改。"""

    sql = """UPDATE "references"
                SET confirmed_text = ?, title = ?, authors = ?, venue = ?, year = ?,
                    doi = ?, edited_fields = ?, updated_at = ?
              WHERE id = ? AND deleted_at IS NULL"""
    params: list = [
        confirmed_text,
        title,
        authors,
        venue,
        year,
        doi,
        edited_fields,
        updated_at,
        reference_id,
    ]
    if expected_updated_at is not None:
        sql += " AND updated_at = ?"
        params.append(expected_updated_at)
    cursor = conn.execute(sql, tuple(params))
    return cursor.rowcount


def update_verification(
    conn: sqlite3.Connection,
    reference_id: int,
    *,
    match_status: str | None,
    confidence: float | None,
    diff_json: str | None,
    source_type: str | None,
    source_name: str | None,
    query_time: str | None,
    updated_at: str,
    expected_updated_at: str | None = None,
) -> int:
    """写入核验结论（不改动文本字段）。

    ``expected_updated_at`` 用于拒绝“迟到响应”：内容在核验期间被编辑后，
    旧查询结果不得写入当前状态。
    """

    sql = """UPDATE "references"
                SET match_status = ?, confidence = ?, diff_json = ?,
                    source_type = ?, source_name = ?, query_time = ?, updated_at = ?
              WHERE id = ? AND deleted_at IS NULL"""
    params: list = [
        match_status,
        confidence,
        diff_json,
        source_type,
        source_name,
        query_time,
        updated_at,
        reference_id,
    ]
    if expected_updated_at is not None:
        sql += " AND updated_at = ?"
        params.append(expected_updated_at)
    cursor = conn.execute(sql, tuple(params))
    return cursor.rowcount


_CONFIRMATION_COLUMNS = (
    "id", "reference_id", "document_id", "previous_status", "confirmed_status",
    "confirmed_by_role", "confirmed_by_user_id", "confirmed_by_label", "actor_mode",
    "confirmed_at", "reason", "created_at",
)
_CONFIRMATION_SELECT = ", ".join(_CONFIRMATION_COLUMNS)


def list_confirmations(
    conn: sqlite3.Connection, document_id: int
) -> dict[int, list[dict]]:
    """按文献聚合的确认历史（追加式，时间倒序）；只读，不修补任何投影。"""

    rows = conn.execute(
        f"""SELECT {_CONFIRMATION_SELECT} FROM reference_confirmations
            WHERE document_id = ? ORDER BY confirmed_at DESC, id DESC""",
        (int(document_id),),
    ).fetchall()
    grouped: dict[int, list[dict]] = {}
    for row in rows:
        item = dict(row) if isinstance(row, sqlite3.Row) else dict(zip(_CONFIRMATION_COLUMNS, row))
        grouped.setdefault(int(item["reference_id"]), []).append(item)
    return grouped


def latest_confirmation(conn: sqlite3.Connection, reference_id: int) -> dict | None:
    row = conn.execute(
        f"""SELECT {_CONFIRMATION_SELECT} FROM reference_confirmations
            WHERE reference_id = ? ORDER BY confirmed_at DESC, id DESC LIMIT 1""",
        (int(reference_id),),
    ).fetchone()
    if row is None:
        return None
    return dict(row) if isinstance(row, sqlite3.Row) else dict(zip(_CONFIRMATION_COLUMNS, row))


def insert_confirmation(
    conn: sqlite3.Connection,
    *,
    reference_id: int,
    document_id: int,
    previous_status: str | None,
    confirmed_status: str,
    confirmed_by_role: str,
    confirmed_by_user_id: str | None,
    confirmed_by_label: str,
    actor_mode: str,
    confirmed_at: str,
    reason: str,
) -> int:
    cursor = conn.execute(
        """INSERT INTO reference_confirmations(
               reference_id, document_id, previous_status, confirmed_status,
               confirmed_by_role, confirmed_by_user_id, confirmed_by_label,
               actor_mode, confirmed_at, reason)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            int(reference_id),
            int(document_id),
            previous_status,
            confirmed_status,
            confirmed_by_role,
            confirmed_by_user_id,
            confirmed_by_label,
            actor_mode,
            confirmed_at,
            reason,
        ),
    )
    return int(cursor.lastrowid)


def update_human_review_status(
    conn: sqlite3.Connection,
    reference_id: int,
    *,
    human_review_status: str,
    updated_at: str,
) -> int:
    """人工投影（B 线专用）：只改 ``human_review_status``，绝不触碰 ``match_status``。"""

    cursor = conn.execute(
        """UPDATE "references" SET human_review_status = ?, updated_at = ?
            WHERE id = ? AND deleted_at IS NULL""",
        (human_review_status, updated_at, int(reference_id)),
    )
    return cursor.rowcount


def system_entries(conn: sqlite3.Connection, document_id: int) -> list[dict]:
    """用于章节匹配的系统侧条目：系统编号 + 当前有效文本。"""

    entries: list[dict] = []
    for row in fetch_active(conn, document_id):
        text = row["confirmed_text"] if row["confirmed_text"] else row["raw_text"]
        normalized = normalize_reference(text)
        entries.append(
            {
                "reference_id": row["id"],
                "seq_no": row["seq_no"],
                "raw_text": text,
                "normalized": normalized["normalized"],
                "doi": row["doi"] or normalized["doi"],
            }
        )
    return entries


def _row_to_dict(row: sqlite3.Row | tuple | None) -> dict | None:
    if row is None:
        return None
    if isinstance(row, sqlite3.Row):
        return dict(row)
    return dict(zip(_REFERENCE_COLUMNS, row))
