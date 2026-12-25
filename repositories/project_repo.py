"""项目级状态聚合查询（G1）。

依据 PDR 13.6：项目级状态**不落库**，由 ``findings`` 与 ``report_snapshots``
聚合为五个事实。五个事实可同时成立（例如零 finding 且已生成报告），
不得压缩成单一枚举。

边界（必须保留在文档与界面）：
- ``zero_findings`` 不等于"已复核"；
- ``teacher_review_completed`` 只表示所有 finding 均为 ``closed_*``；
- ``report_generated`` 只表示存在终版快照，不表示内容正确或已审核。
"""

from __future__ import annotations

import sqlite3

FACTS = (
    "awaiting_student",
    "awaiting_teacher",
    "teacher_review_completed",
    "zero_findings",
    "report_generated",
)


def fetch_project_status(conn: sqlite3.Connection, project_id: int) -> dict | None:
    """返回项目级五事实与各类 finding 计数；项目不存在返回 ``None``。"""

    exists = conn.execute("SELECT 1 FROM projects WHERE id = ?", (project_id,)).fetchone()
    if exists is None:
        return None

    total, open_count, supplement, submitted, cleared, confirmed = conn.execute(
        """SELECT COUNT(*),
                  COALESCE(SUM(CASE WHEN status = 'open' THEN 1 ELSE 0 END), 0),
                  COALESCE(SUM(CASE WHEN status = 'awaiting_supplement' THEN 1 ELSE 0 END), 0),
                  COALESCE(SUM(CASE WHEN status = 'student_submitted' THEN 1 ELSE 0 END), 0),
                  COALESCE(SUM(CASE WHEN status = 'closed_cleared' THEN 1 ELSE 0 END), 0),
                  COALESCE(SUM(CASE WHEN status = 'closed_confirmed' THEN 1 ELSE 0 END), 0)
           FROM findings WHERE project_id = ?""",
        (project_id,),
    ).fetchone()

    final_reports = conn.execute(
        """SELECT COUNT(*) FROM report_snapshots
           WHERE project_id = ? AND report_status = 'final'""",
        (project_id,),
    ).fetchone()[0]

    closed = cleared + confirmed
    facts = {
        "awaiting_student": (open_count + supplement) > 0,
        "awaiting_teacher": submitted > 0,
        "teacher_review_completed": total > 0 and closed == total,
        "zero_findings": total == 0,
        "report_generated": final_reports > 0,
    }

    return {
        "project_id": project_id,
        "facts": facts,
        "finding_counts": {
            "total": total,
            "open": open_count,
            "awaiting_supplement": supplement,
            "student_submitted": submitted,
            "closed_cleared": cleared,
            "closed_confirmed": confirmed,
        },
        "final_report_count": final_reports,
    }


def list_projects(conn: sqlite3.Connection) -> list[dict]:
    rows = conn.execute(
        """SELECT id, title, student_label, teacher_label, is_demo,
                  created_at, updated_at
           FROM projects ORDER BY id"""
    ).fetchall()
    return [
        {
            "id": row[0],
            "title": row[1],
            "student_label": row[2],
            "teacher_label": row[3],
            "is_demo": bool(row[4]),
            "created_at": row[5],
            "updated_at": row[6],
        }
        for row in rows
    ]
