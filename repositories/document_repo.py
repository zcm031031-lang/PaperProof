"""文档表的集中数据访问（PDR 7.4：数据库访问集中在 repositories）。"""

from __future__ import annotations

import sqlite3

_DOCUMENT_COLUMNS = (
    "id", "project_id", "role", "original_filename", "stored_key", "mime_type",
    "file_ext", "file_size", "sha256", "parse_status", "parse_message",
    "content_text", "outline_json", "para_map_json", "title_extracted",
    "abstract_extracted", "scan_coverage_json", "citation_parse_issues_json",
    "citation_sync", "citation_sync_acked_at", "citation_sync_operation_id",
    "citation_sync_detail_json", "citation_sync_checked_at",
    "reference_list_sync", "reference_list_sync_checked_at",
    "reference_list_sync_detail_json", "is_current", "created_at", "updated_at",
)
_SELECT_COLUMNS = ", ".join(_DOCUMENT_COLUMNS)


def fetch_current_document(conn: sqlite3.Connection, project_id: int) -> dict | None:
    row = conn.execute(
        f"""SELECT {_SELECT_COLUMNS} FROM documents
            WHERE project_id = ? AND role = 'main' AND is_current = 1""",
        (project_id,),
    ).fetchone()
    return _row_to_dict(row)


def fetch_document(conn: sqlite3.Connection, document_id: int) -> dict | None:
    row = conn.execute(
        f"SELECT {_SELECT_COLUMNS} FROM documents WHERE id = ?",
        (document_id,),
    ).fetchone()
    return _row_to_dict(row)


def list_documents(conn: sqlite3.Connection, project_id: int) -> list[dict]:
    rows = conn.execute(
        f"""SELECT {_SELECT_COLUMNS} FROM documents
            WHERE project_id = ? ORDER BY id DESC""",
        (project_id,),
    ).fetchall()
    return [_row_to_dict(row) for row in rows]


def demote_current_main(conn: sqlite3.Connection, project_id: int) -> int:
    cursor = conn.execute(
        """UPDATE documents SET is_current = 0
           WHERE project_id = ? AND role = 'main' AND is_current = 1""",
        (project_id,),
    )
    return cursor.rowcount


def insert_document(
    conn: sqlite3.Connection,
    *,
    project_id: int,
    original_filename: str,
    stored_key: str,
    mime_type: str,
    file_ext: str,
    file_size: int,
    sha256: str,
    parse_status: str,
    parse_message: str | None,
    content_text: str | None,
    outline_json: str | None,
    para_map_json: str | None,
    title_extracted: str | None,
    abstract_extracted: str | None,
    scan_coverage_json: str | None,
    role: str = "main",
) -> int:
    cursor = conn.execute(
        """INSERT INTO documents(
               project_id, role, original_filename, stored_key, mime_type, file_ext,
               file_size, sha256, parse_status, parse_message, content_text,
               outline_json, para_map_json, title_extracted, abstract_extracted,
               scan_coverage_json, is_current)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            project_id,
            role,
            original_filename,
            stored_key,
            mime_type,
            file_ext,
            file_size,
            sha256,
            parse_status,
            parse_message,
            content_text,
            outline_json,
            para_map_json,
            title_extracted,
            abstract_extracted,
            scan_coverage_json,
            1 if role == "main" else 0,
        ),
    )
    return int(cursor.lastrowid)


def _row_to_dict(row: sqlite3.Row | tuple | None) -> dict | None:
    if row is None:
        return None
    if isinstance(row, sqlite3.Row):
        return dict(row)
    return dict(zip(_DOCUMENT_COLUMNS, row))
