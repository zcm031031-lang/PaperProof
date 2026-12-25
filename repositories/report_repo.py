"""报告快照与报告取数的集中数据访问（Phase 3，PDR 8.11 / 12.5）。

职责边界：
- 本模块只提供 SQL 读写，**不做**门禁判定、不渲染 HTML、不计算哈希。
- ``report_snapshots`` 是追加式审计表：本模块不提供 UPDATE / DELETE 接口，
  数据库触发器 ``trg_rs_no_update`` / ``trg_rs_no_delete`` 继续兜底。
- 报告生成需要的一致性读（单事务、事件水位过滤）由 ``services.report_service``
  编排；本模块的函数全部接收调用方的连接，不自行开事务。
"""

from __future__ import annotations

import sqlite3

_SNAPSHOT_COLUMNS = (
    "id",
    "project_id",
    "document_id",
    "verification_batch_id",
    "report_status",
    "generated_at",
    "snapshot_path",
    "sha256",
    "document_version",
    "review_event_watermark",
    "ref_state_json",
    "citation_sync_snapshot",
    "reference_list_sync_snapshot",
    "created_at",
    "updated_at",
)
_SELECT_COLUMNS = ", ".join(_SNAPSHOT_COLUMNS)

_ATTACHMENT_COLUMNS = (
    "id",
    "project_id",
    "finding_id",
    "review_id",
    "original_filename",
    "mime_type",
    "file_ext",
    "file_size",
    "sha256",
    "uploaded_by_role",
    "created_at",
)
_ATTACHMENT_SELECT = ", ".join(_ATTACHMENT_COLUMNS)

_REVIEW_COLUMNS = (
    "id",
    "project_id",
    "finding_id",
    "role",
    "action_type",
    "round_no",
    "statement",
    "conclusion",
    "reason",
    "operator_label",
    "in_response_to_review_id",
    "created_at",
)
_REVIEW_SELECT = ", ".join(_REVIEW_COLUMNS)


class SnapshotConflictError(ValueError):
    """快照路径已存在：生成流程必须中止，绝不覆盖历史快照。"""


def max_review_id(conn: sqlite3.Connection, project_id: int) -> int:
    """项目级事件水位：纳入快照的最大 ``reviews.id``（无事件返回 0）。"""

    return int(
        conn.execute(
            "SELECT COALESCE(MAX(id), 0) FROM reviews WHERE project_id = ?",
            (int(project_id),),
        ).fetchone()[0]
    )


def list_reviews_by_findings(
    conn: sqlite3.Connection, finding_ids: list[int], watermark: int
) -> list[dict]:
    """按**当前文档版本**的 Finding 集合读取水位内事件（作用域统一）。"""

    ids = sorted({int(item) for item in finding_ids})
    if not ids:
        return []
    placeholders = ", ".join("?" for _ in ids)
    rows = conn.execute(
        f"""SELECT {_REVIEW_SELECT} FROM reviews
            WHERE finding_id IN ({placeholders}) AND id <= ? ORDER BY id""",
        (*ids, int(watermark)),
    ).fetchall()
    return [_row_to_dict(row, _REVIEW_COLUMNS) for row in rows]


def list_attachments_by_reviews(
    conn: sqlite3.Connection, review_ids: list[int]
) -> list[dict]:
    """只取属于给定回应集合的附件（旧版本回应上的附件不进入当前报告）。"""

    ids = sorted({int(item) for item in review_ids})
    if not ids:
        return []
    placeholders = ", ".join("?" for _ in ids)
    rows = conn.execute(
        f"""SELECT {_ATTACHMENT_SELECT} FROM attachments
            WHERE review_id IN ({placeholders}) ORDER BY id""",
        tuple(ids),
    ).fetchall()
    return [_row_to_dict(row, _ATTACHMENT_COLUMNS) for row in rows]


def insert_snapshot(
    conn: sqlite3.Connection,
    *,
    project_id: int,
    document_id: int,
    verification_batch_id: int | None,
    report_status: str,
    generated_at: str,
    snapshot_path: str,
    sha256: str,
    document_version: str,
    review_event_watermark: int,
    ref_state_json: str,
    citation_sync_snapshot: str,
    reference_list_sync_snapshot: str,
) -> int:
    """追加一条快照记录；``created_at`` / ``updated_at`` 取数据库同一默认值。"""

    try:
        cursor = conn.execute(
            """INSERT INTO report_snapshots(
                   project_id, document_id, verification_batch_id, report_status,
                   generated_at, snapshot_path, sha256, document_version,
                   review_event_watermark, ref_state_json, citation_sync_snapshot,
                   reference_list_sync_snapshot)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                int(project_id),
                int(document_id),
                None if verification_batch_id is None else int(verification_batch_id),
                report_status,
                generated_at,
                snapshot_path,
                sha256,
                document_version,
                int(review_event_watermark),
                ref_state_json,
                citation_sync_snapshot,
                reference_list_sync_snapshot,
            ),
        )
    except sqlite3.IntegrityError as exc:
        if "snapshot_path" in str(exc):
            raise SnapshotConflictError(f"快照路径已存在：{snapshot_path}") from exc
        raise
    return int(cursor.lastrowid)


def fetch_snapshot(conn: sqlite3.Connection, snapshot_id: int) -> dict | None:
    row = conn.execute(
        f"SELECT {_SELECT_COLUMNS} FROM report_snapshots WHERE id = ?",
        (int(snapshot_id),),
    ).fetchone()
    return _row_to_dict(row, _SNAPSHOT_COLUMNS)


def list_snapshots(conn: sqlite3.Connection, project_id: int | None = None) -> list[dict]:
    """按项目（或不限项目）列出快照元数据；只读，不触发重新生成。"""

    if project_id is None:
        rows = conn.execute(
            f"SELECT {_SELECT_COLUMNS} FROM report_snapshots ORDER BY id"
        ).fetchall()
    else:
        rows = conn.execute(
            f"""SELECT {_SELECT_COLUMNS} FROM report_snapshots
                WHERE project_id = ? ORDER BY id""",
            (int(project_id),),
        ).fetchall()
    return [_row_to_dict(row, _SNAPSHOT_COLUMNS) for row in rows]


def _row_to_dict(row, columns: tuple[str, ...]) -> dict | None:
    if row is None:
        return None
    if isinstance(row, sqlite3.Row):
        return dict(row)
    return dict(zip(columns, row))
