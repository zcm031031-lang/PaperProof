"""项目级状态查询服务（G1）。

页面层不得直接写 SQL：项目状态一律通过本服务读取，服务内部使用一致性读事务。
"""

from __future__ import annotations

from pathlib import Path

from database import db
from repositories import project_repo


class ProjectNotFoundError(LookupError):
    """请求的项目不存在。"""


def list_projects(*, db_path: Path | str | None = None) -> list[dict]:
    """返回项目列表（页面只读；不写 SQL）。"""

    return db.read_transaction(
        lambda conn: project_repo.list_projects(conn), db_path=db_path
    )


def create_project(
    title: str, *, is_demo: bool = True, db_path: Path | str | None = None
) -> int:
    """创建项目；比赛演示模式默认 ``is_demo=1``。"""

    title = (title or "").strip()
    if not title:
        raise ValueError("项目标题不能为空")

    def _run(conn):
        cursor = conn.execute(
            "INSERT INTO projects(title, is_demo) VALUES (?, ?)",
            (title, 1 if is_demo else 0),
        )
        return int(cursor.lastrowid)

    return db.write_transaction(_run, db_path=db_path)


def get_project_status(project_id: int, *, db_path: Path | str | None = None) -> dict:
    """返回 PDR 13.6 五事实与各类计数；项目不存在抛 ``ProjectNotFoundError``。"""

    if not isinstance(project_id, int) or isinstance(project_id, bool):
        raise ValueError("project_id 必须为整数")

    status = db.read_transaction(
        lambda conn: project_repo.fetch_project_status(conn, project_id),
        db_path=db_path,
    )
    if status is None:
        raise ProjectNotFoundError(f"项目不存在：{project_id}")
    return status
