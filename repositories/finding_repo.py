"""Finding 表的集中数据访问（0.4 Phase 1）。

职责：只提供 SQL 读写，不计算 ``quote_hash``、不做幂等判定、不推进状态。
身份 / 幂等 / 生成逻辑在 ``services.finding_service``。
"""

from __future__ import annotations

import sqlite3

_FINDING_COLUMNS = (
    "id", "project_id", "document_id", "finding_type", "signal_type",
    "reason_code", "section_title", "paragraph_index", "char_start", "char_end",
    "quote", "locations_json", "ref_snapshots_json", "snapshot_incomplete",
    "trigger_reason", "detection_source", "llm_confidence", "status",
    "student_flag", "quote_hash", "created_at", "updated_at",
)
_SELECT_COLUMNS = ", ".join(_FINDING_COLUMNS)


def insert_finding(
    conn: sqlite3.Connection,
    *,
    project_id: int,
    document_id: int,
    finding_type: str,
    signal_type: str,
    paragraph_index: int,
    quote: str,
    trigger_reason: str,
    quote_hash: str,
    detection_source: str = "rule_baseline",
    reason_code: str | None = None,
    section_title: str | None = None,
    char_start: int | None = None,
    char_end: int | None = None,
    locations_json: str | None = None,
    ref_snapshots_json: str | None = None,
    snapshot_incomplete: int = 0,
    llm_confidence: float | None = None,
    student_flag: str | None = None,
) -> int:
    cursor = conn.execute(
        """INSERT INTO findings(
               project_id, document_id, finding_type, signal_type, reason_code,
               section_title, paragraph_index, char_start, char_end, quote,
               locations_json, ref_snapshots_json, snapshot_incomplete,
               trigger_reason, detection_source, llm_confidence, student_flag,
               quote_hash)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            project_id,
            document_id,
            finding_type,
            signal_type,
            reason_code,
            section_title,
            paragraph_index,
            char_start,
            char_end,
            quote,
            locations_json,
            ref_snapshots_json or "[]",
            snapshot_incomplete,
            trigger_reason,
            detection_source,
            llm_confidence,
            student_flag,
            quote_hash,
        ),
    )
    return int(cursor.lastrowid)


def fetch_finding(conn: sqlite3.Connection, finding_id: int) -> dict | None:
    row = conn.execute(
        f"SELECT {_SELECT_COLUMNS} FROM findings WHERE id = ?", (finding_id,)
    ).fetchone()
    return _row_to_dict(row)


def fetch_by_key(
    conn: sqlite3.Connection,
    project_id: int,
    document_id: int,
    paragraph_index: int,
    signal_type: str,
    quote_hash: str,
) -> dict | None:
    row = conn.execute(
        f"""SELECT {_SELECT_COLUMNS} FROM findings
            WHERE project_id = ? AND document_id = ? AND paragraph_index = ?
              AND signal_type = ? AND quote_hash = ?""",
        (project_id, document_id, paragraph_index, signal_type, quote_hash),
    ).fetchone()
    return _row_to_dict(row)


def list_findings(
    conn: sqlite3.Connection, project_id: int, document_id: int | None = None
) -> list[dict]:
    sql = f"SELECT {_SELECT_COLUMNS} FROM findings WHERE project_id = ?"
    params: list = [project_id]
    if document_id is not None:
        sql += " AND document_id = ?"
        params.append(document_id)
    sql += " ORDER BY id"
    rows = conn.execute(sql, tuple(params)).fetchall()
    return [_row_to_dict(row) for row in rows]


def _row_to_dict(row: sqlite3.Row | tuple | None) -> dict | None:
    if row is None:
        return None
    if isinstance(row, sqlite3.Row):
        return dict(row)
    return dict(zip(_FINDING_COLUMNS, row))
