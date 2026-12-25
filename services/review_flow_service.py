"""复核闭环的只读视图与投影校验（0.4 Phase 2C）。

边界：
- 本模块**只读**：不写 ``reviews``、不改 ``findings.status``；状态推进只经
  ``services.review_service``（事件 + 投影同事务）。
- ``verify_projection()`` 默认只报告 ``reviews`` 与 ``findings.status`` 的不一致，
  **不自动修复**（修复入口属后续阶段，且必须写 ``projection_repairs``）。
- 页面渲染所需的数据组装（Finding + 学生历次说明 + 每轮附件 + 教师结论）在此完成，
  避免页面层写 SQL。
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

from database import db
from repositories import finding_repo, review_repo
from services import attachment_service, review_service

CONCLUSION_LABELS = {
    "cleared": "该条已清除（教师确认，仅针对该条 Finding）",
    "confirmed": "该条问题成立（教师确认，仅针对该条 Finding）",
    "need_more": "需要补充说明（仅针对该条 Finding）",
}

STATUS_LABELS = {
    "open": "待学生说明",
    "student_submitted": "已提交，待教师复核",
    "awaiting_supplement": "教师要求补充说明",
    "closed_cleared": "已关闭（该条已清除，教师确认）",
    "closed_confirmed": "已关闭（该条问题成立，教师确认）",
}

SIGNAL_LABELS = {
    "dangling_citation": "正文引用编号无法映射",
    "uncited_reference": "参考文献未被正文引用",
    "no_citation_marker": "结论性段落无引用标记",
}

BOUNDARY_NOTE = (
    "以上均为系统按既定规则给出的**审查提示**，不代表学术不端结论；"
    "是否成立由教师结合学生说明判断。"
)


def expected_status(events: list[dict]) -> str:
    """由 append-only 事件推导期望投影状态（与 ``review_service`` 的映射一致）。"""

    if not events:
        return "open"
    last = events[-1]
    if last["action_type"] == "student_submission":
        return "student_submitted"
    return review_service.CONCLUSION_TO_STATUS[last["conclusion"]]


def _sync_summary(document: dict | None) -> dict:
    if document is None:
        return {"available": False}
    return {
        "available": True,
        "document_id": document["id"],
        "citation_sync": document["citation_sync"],
        "reference_list_sync": document["reference_list_sync"],
        "note": (
            "两种一致性严格独立：正文引用一致性只看编号映射，"
            "参考文献章节一致性只看章节条目与系统列表的机械比对；任一为 unknown 时不得视为通过。"
        ),
    }


def list_project_findings(
    project_id: int,
    *,
    document_id: int | None = None,
    db_path: Path | str | None = None,
) -> list[dict]:
    """当前（或指定）文档版本的 Finding 清单，含轮次与附件数量。"""

    def _read(conn: sqlite3.Connection) -> list[dict]:
        rows = finding_repo.list_findings(conn, project_id, document_id)
        counts = {
            int(row[0]): (int(row[1]), int(row[2]))
            for row in conn.execute(
                """SELECT finding_id,
                          SUM(CASE WHEN action_type = 'student_submission' THEN 1 ELSE 0 END),
                          SUM(CASE WHEN action_type = 'teacher_decision' THEN 1 ELSE 0 END)
                     FROM reviews WHERE project_id = ? GROUP BY finding_id""",
                (project_id,),
            ).fetchall()
        }
        attachment_counts = {
            int(row[0]): int(row[1])
            for row in conn.execute(
                "SELECT finding_id, COUNT(*) FROM attachments WHERE project_id = ? GROUP BY finding_id",
                (project_id,),
            ).fetchall()
        }
        result = []
        for row in rows:
            submissions, decisions = counts.get(int(row["id"]), (0, 0))
            result.append(
                {
                    **row,
                    "student_rounds": submissions,
                    "teacher_decisions": decisions,
                    "attachment_count": attachment_counts.get(int(row["id"]), 0),
                }
            )
        return result

    return db.read_transaction(_read, db_path=db_path)


def finding_detail(finding_id: int, *, db_path: Path | str | None = None) -> dict | None:
    """Finding 详情 + 时间线 + 每轮附件 + 文档与两种同步状态。"""

    def _read(conn: sqlite3.Connection) -> dict | None:
        finding = finding_repo.fetch_finding(conn, finding_id)
        if finding is None:
            return None
        events = review_repo.list_by_finding(conn, finding_id)
        document = conn.execute(
            """SELECT id, project_id, original_filename, sha256, parse_status,
                      citation_sync, reference_list_sync, is_current
                 FROM documents WHERE id = ?""",
            (finding["document_id"],),
        ).fetchone()
        document_dict = (
            {
                "id": document[0],
                "project_id": document[1],
                "original_filename": document[2],
                "sha256": document[3],
                "parse_status": document[4],
                "citation_sync": document[5],
                "reference_list_sync": document[6],
                "is_current": document[7],
            }
            if document
            else None
        )
        return {
            "finding": finding,
            "events": events,
            "document": document_dict,
        }

    data = db.read_transaction(_read, db_path=db_path)
    if data is None:
        return None

    events = data["events"]
    grouped = attachment_service.list_for_reviews(
        [int(event["id"]) for event in events], db_path=db_path
    )
    for event in events:
        event["attachments"] = grouped.get(int(event["id"]), [])
    data["student_submissions"] = [
        event for event in events if event["action_type"] == "student_submission"
    ]
    data["teacher_decisions"] = [
        event for event in events if event["action_type"] == "teacher_decision"
    ]
    reviewed_ids = {
        int(event["in_response_to_review_id"])
        for event in data["teacher_decisions"]
        if event.get("in_response_to_review_id") is not None
    }
    # 当前等待复核的学生回应：尚无教师结论的最新一轮学生提交。
    pending = [
        event
        for event in data["student_submissions"]
        if int(event["id"]) not in reviewed_ids
    ]
    data["pending_response"] = pending[-1] if pending else None
    data["expected_status"] = expected_status(events)
    data["sync"] = _sync_summary(data["document"])
    return data


def pending_findings(
    project_id: int,
    *,
    document_id: int | None = None,
    db_path: Path | str | None = None,
) -> list[dict]:
    """教师待复核清单：投影状态为 ``student_submitted`` 的 Finding。"""

    return [
        item
        for item in list_project_findings(
            project_id, document_id=document_id, db_path=db_path
        )
        if item["status"] == "student_submitted"
    ]


def verify_projection(
    project_id: int | None = None,
    *,
    document_id: int | None = None,
    db_path: Path | str | None = None,
    repair: bool = False,
) -> dict:
    """校验投影与事件事实源是否一致；默认**只报告不修改**。

    ``repair=True`` 需显式传入，且当前实现仍只返回可修复项（不写入），
    修复必须走后续独立的 ``projection_repairs`` 流程。
    """

    def _read(conn: sqlite3.Connection) -> dict:
        sql = "SELECT id, project_id, document_id, status, signal_type FROM findings WHERE 1 = 1"
        params: list = []
        if project_id is not None:
            sql += " AND project_id = ?"
            params.append(project_id)
        if document_id is not None:
            sql += " AND document_id = ?"
            params.append(document_id)
        sql += " ORDER BY id"
        rows = conn.execute(sql, tuple(params)).fetchall()

        mismatches = []
        for row in rows:
            events = review_repo.list_by_finding(conn, int(row[0]))
            expected = expected_status(events)
            if expected != row[3]:
                mismatches.append(
                    {
                        "finding_id": int(row[0]),
                        "project_id": int(row[1]),
                        "document_id": int(row[2]),
                        "signal_type": row[4],
                        "stored_status": row[3],
                        "expected_status": expected,
                        "event_count": len(events),
                        "last_event_id": int(events[-1]["id"]) if events else None,
                    }
                )
        return {
            "checked": len(rows),
            "mismatches": mismatches,
            "repaired": 0,
            "repair_requested": bool(repair),
            "note": (
                "只做一致性检查：不一致不会自动修复；reviews 是事实源，"
                "findings.status 是投影。"
            ),
        }

    return db.read_transaction(_read, db_path=db_path)
