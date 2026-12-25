"""reviews 表的集中数据访问（0.4 Phase 2A，PDR 8.7 / 13）。

职责边界（必须保留）：
- 本模块只提供 SQL 读写与**关联校验查询**，不做事务编排、不决定状态机策略；
  事务编排（事件与投影同事务）在 ``services.review_service``。
- ``reviews`` 是追加式事实源：本模块**不提供** UPDATE / DELETE 接口。
  数据库层的 ``trg_reviews_no_update`` / ``trg_reviews_no_delete`` 继续兜底
  （仅 Demo 受控重置例外）。
- ``findings.status`` 是投影，只能经 ``update_finding_status`` 由服务层在同一事务内更新。
"""

from __future__ import annotations

import sqlite3

_REVIEW_COLUMNS = (
    "id", "project_id", "finding_id", "role", "action_type", "round_no",
    "statement", "conclusion", "reason", "operator_label", "idempotency_key",
    "payload_hash", "in_response_to_review_id", "created_at", "updated_at",
)
_SELECT_COLUMNS = ", ".join(_REVIEW_COLUMNS)


class ReviewLinkError(ValueError):
    """关联校验失败：被引用记录不存在、非学生回应、跨 finding / 跨项目或构成非法链。"""


class ReviewNotFoundError(ValueError):
    """目标 finding 或 review 不存在。"""


def insert_review(
    conn: sqlite3.Connection,
    *,
    project_id: int,
    finding_id: int,
    role: str,
    action_type: str,
    round_no: int,
    statement: str | None = None,
    conclusion: str | None = None,
    reason: str | None = None,
    operator_label: str | None = None,
    idempotency_key: str | None = None,
    payload_hash: str | None = None,
    in_response_to_review_id: int | None = None,
) -> int:
    """追加一条事件；``created_at`` / ``updated_at`` 由数据库默认值取同一时间戳。"""

    cursor = conn.execute(
        """INSERT INTO reviews(
               project_id, finding_id, role, action_type, round_no, statement,
               conclusion, reason, operator_label, idempotency_key, payload_hash,
               in_response_to_review_id)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            project_id,
            finding_id,
            role,
            action_type,
            round_no,
            statement,
            conclusion,
            reason,
            operator_label,
            idempotency_key,
            payload_hash,
            in_response_to_review_id,
        ),
    )
    return int(cursor.lastrowid)


def fetch_review(conn: sqlite3.Connection, review_id: int) -> dict | None:
    row = conn.execute(
        f"SELECT {_SELECT_COLUMNS} FROM reviews WHERE id = ?", (review_id,)
    ).fetchone()
    return _row_to_dict(row)


def fetch_by_idempotency_key(conn: sqlite3.Connection, key: str) -> dict | None:
    row = conn.execute(
        f"SELECT {_SELECT_COLUMNS} FROM reviews WHERE idempotency_key = ?", (key,)
    ).fetchone()
    return _row_to_dict(row)


def list_by_finding(conn: sqlite3.Connection, finding_id: int) -> list[dict]:
    """按事件顺序返回该 finding 的全部回应与复核（append-only 时间线）。"""

    rows = conn.execute(
        f"""SELECT {_SELECT_COLUMNS} FROM reviews
            WHERE finding_id = ? ORDER BY id""",
        (finding_id,),
    ).fetchall()
    return [_row_to_dict(row) for row in rows]


def list_by_project(conn: sqlite3.Connection, project_id: int) -> list[dict]:
    rows = conn.execute(
        f"""SELECT {_SELECT_COLUMNS} FROM reviews
            WHERE project_id = ? ORDER BY id""",
        (project_id,),
    ).fetchall()
    return [_row_to_dict(row) for row in rows]


def list_by_document(conn: sqlite3.Connection, document_id: int) -> list[dict]:
    """按文档（版本）查询：reviews 无 document_id 列，经 findings.document_id 关联。"""

    rows = conn.execute(
        f"""SELECT {', '.join('r.' + name for name in _REVIEW_COLUMNS)}
            FROM reviews r JOIN findings f ON f.id = r.finding_id
            WHERE f.document_id = ? ORDER BY r.id""",
        (document_id,),
    ).fetchall()
    return [_row_to_dict(row) for row in rows]


def count_teacher_decisions(conn: sqlite3.Connection, finding_id: int) -> int:
    return int(
        conn.execute(
            """SELECT COUNT(*) FROM reviews
               WHERE finding_id = ? AND role = 'teacher'
                 AND action_type = 'teacher_decision'""",
            (finding_id,),
        ).fetchone()[0]
    )


def fetch_finding(conn: sqlite3.Connection, finding_id: int) -> dict | None:
    row = conn.execute(
        "SELECT id, project_id, document_id, status FROM findings WHERE id = ?",
        (finding_id,),
    ).fetchone()
    if row is None:
        return None
    return {
        "id": row[0],
        "project_id": row[1],
        "document_id": row[2],
        "status": row[3],
    }


def validate_response_target(
    conn: sqlite3.Connection,
    *,
    project_id: int,
    finding_id: int,
    target_review_id: int,
) -> dict:
    """校验 ``in_response_to_review_id`` 指向的确实是本 finding 的学生回应事件。

    外键只能保证「被引用行存在」，以下四条必须由本函数断言（ADR-023 D-04）：
    1. 被引用行存在；
    2. 被引用行 ``role='student'`` 且 ``action_type='student_submission'``；
    3. 被引用行与本 finding 同属一个 finding_id；
    4. 被引用行与本 finding 同属一个 project_id（不跨项目）。
    「无自指/无非法链」由此隐含保证：新建行的 id 尚未产生，且目标必须是学生回应，
    教师结论不可能被再次引用为「回应对象」。
    """

    target = fetch_review(conn, target_review_id)
    if target is None:
        raise ReviewLinkError(f"被引用的回应事件不存在：review_id={target_review_id}")
    if target["role"] != "student" or target["action_type"] != "student_submission":
        raise ReviewLinkError(
            f"被引用事件必须是学生回应（student_submission）："
            f"role={target['role']} action_type={target['action_type']}"
        )
    if target["finding_id"] != finding_id:
        raise ReviewLinkError(
            f"被引用回应属于 finding {target['finding_id']}，与目标 finding {finding_id} 不一致"
        )
    if target["project_id"] != project_id:
        raise ReviewLinkError(
            f"被引用回应属于 project {target['project_id']}，与目标 project {project_id} 不一致"
        )
    return target


def update_finding_status(
    conn: sqlite3.Connection,
    finding_id: int,
    *,
    new_status: str,
    expected_status: str,
) -> int:
    """投影更新：仅在当前状态等于 ``expected_status`` 时生效（乐观并发保护）。

    返回受影响行数；0 表示状态已被其他操作改变，调用方必须中止并整体回滚。
    """

    cursor = conn.execute(
        "UPDATE findings SET status = ? WHERE id = ? AND status = ?",
        (new_status, finding_id, expected_status),
    )
    return cursor.rowcount


def _row_to_dict(row: sqlite3.Row | tuple | None) -> dict | None:
    if row is None:
        return None
    if isinstance(row, sqlite3.Row):
        return dict(row)
    return dict(zip(_REVIEW_COLUMNS, row))
