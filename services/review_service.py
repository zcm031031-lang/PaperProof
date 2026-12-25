"""Review 事件追加与投影更新（0.4 Phase 2A，PDR 13 / ADR-022 D-03、ADR-023 D-05）。

阶段边界（必须保留）：
- Phase 2A 只交付**数据层**：事件追加、关联校验、与 ``findings.status`` 投影的
  同事务提交。页面、附件挂接、投影校验修复（``verify_projection`` /
  ``projection_repairs``）属 Phase 2B/2C，本模块不实现。
- ``reviews`` 是追加式事实源，``findings.status`` 是投影：任何状态变化只能经本模块
  「写事件 + 同事务更新投影」进入；**不提供** UPDATE / DELETE 事件的接口。
- 系统问题（解析失败、核验 API 超时等）不产生本模块事件，也不伪装成学生回应或
  教师结论。
"""

from __future__ import annotations

import hashlib
import sqlite3
from pathlib import Path

from database import db
from repositories import review_repo

CONCLUSIONS = frozenset({"cleared", "confirmed", "need_more"})

#: 教师结论 → 投影状态（ADR-022 D-03，禁止使用 closed_accepted / closed_valid / need supplement）。
CONCLUSION_TO_STATUS = {
    "cleared": "closed_cleared",
    "confirmed": "closed_confirmed",
    "need_more": "awaiting_supplement",
}

#: 允许学生提交说明的投影状态。
STUDENT_SUBMITTABLE = frozenset({"open", "awaiting_supplement"})


class ReviewError(ValueError):
    """Review 数据层错误的基类（可直接展示给用户）。"""


class ReviewNotFoundError(ReviewError):
    """目标 finding 不存在。"""


class ReviewStateError(ReviewError):
    """当前投影状态不允许该操作，或投影在写入期间被并发改变。"""


class ReviewConflictError(ReviewError):
    """同轮次已存在不同内容的事件；不覆盖既有事实。"""


def build_idempotency_key(
    finding_id: int,
    role: str,
    action_type: str,
    round_no: int,
    payload_hash: str,
) -> str:
    """幂等键 = sha256(finding_id | role | action_type | round_no | payload_hash)（PDR 13.4）。"""

    raw = f"{finding_id}|{role}|{action_type}|{round_no}|{payload_hash}"
    return "sha256:" + hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _payload_hash(text: str) -> str:
    return hashlib.sha256((text or "").encode("utf-8")).hexdigest()


def _append(
    conn: sqlite3.Connection,
    *,
    finding: dict,
    role: str,
    action_type: str,
    round_no: int,
    new_status: str,
    expected_status: str,
    statement: str | None = None,
    conclusion: str | None = None,
    reason: str | None = None,
    operator_label: str | None = None,
    payload_hash: str | None = None,
    idempotency_key: str | None = None,
    in_response_to_review_id: int | None = None,
) -> dict:
    """在同一事务内：幂等判定 → 追加事件 → 更新投影；任一步失败由调用方整体回滚。"""

    key = idempotency_key or build_idempotency_key(
        finding["id"], role, action_type, round_no, payload_hash
    )

    existing = review_repo.fetch_by_idempotency_key(conn, key)
    if existing is not None:
        return {"review": existing, "created": False, "finding_status": finding["status"]}

    try:
        review_id = review_repo.insert_review(
            conn,
            project_id=finding["project_id"],
            finding_id=finding["id"],
            role=role,
            action_type=action_type,
            round_no=round_no,
            statement=statement,
            conclusion=conclusion,
            reason=reason,
            operator_label=operator_label,
            idempotency_key=key,
            payload_hash=payload_hash,
            in_response_to_review_id=in_response_to_review_id,
        )
    except sqlite3.IntegrityError as exc:
        # 并发兜底：同幂等键已被其他事务写入 → 幂等返回既有事件；
        # 同轮次不同内容 → 明确冲突，不覆盖既有事实。
        concurrent = review_repo.fetch_by_idempotency_key(conn, key)
        if concurrent is not None:
            return {
                "review": concurrent,
                "created": False,
                "finding_status": finding["status"],
            }
        raise ReviewConflictError(
            f"finding {finding['id']} 的 round_no={round_no} 已存在 {role}/{action_type} 事件，"
            "同轮不同内容不得覆盖"
        ) from exc

    changed = review_repo.update_finding_status(
        conn,
        finding["id"],
        new_status=new_status,
        expected_status=expected_status,
    )
    if changed != 1:
        raise ReviewStateError(
            f"投影更新失败：finding {finding['id']} 的当前状态已不是 {expected_status}，本次写入整体回滚"
        )

    return {
        "review": review_repo.fetch_review(conn, review_id),
        "created": True,
        "finding_status": new_status,
    }


def append_student_submission(
    *,
    finding_id: int,
    statement: str,
    operator_label: str | None = None,
    payload_hash: str | None = None,
    idempotency_key: str | None = None,
    db_path: Path | str | None = None,
) -> dict:
    """学生提交说明：写入 student_submission 事件并把投影推进为 ``student_submitted``。

    前置：当前投影 ∈ {``open``, ``awaiting_supplement``}；``conclusion`` 必须为空。
    返回 ``{"review", "created", "finding_status"}``。
    """

    text = (statement or "").strip()
    if not text:
        raise ReviewError("学生说明不能为空")

    def _run(conn: sqlite3.Connection) -> dict:
        finding = review_repo.fetch_finding(conn, finding_id)
        if finding is None:
            raise ReviewNotFoundError(f"finding 不存在：{finding_id}")
        round_no = review_repo.count_teacher_decisions(conn, finding_id) + 1
        effective_payload = payload_hash or _payload_hash(text)
        key = idempotency_key or build_idempotency_key(
            finding_id, "student", "student_submission", round_no, effective_payload
        )
        # 幂等判定先于状态判定：同一事件重复提交（网络重试/页面重复点击）返回既有事件，
        # 而不是因为投影已被自己推进而报状态错误（PDR 13.4）。
        existing = review_repo.fetch_by_idempotency_key(conn, key)
        if existing is not None:
            return {
                "review": existing,
                "created": False,
                "finding_status": finding["status"],
            }
        if finding["status"] not in STUDENT_SUBMITTABLE:
            raise ReviewStateError(
                f"finding {finding_id} 当前状态为 {finding['status']}，不允许学生提交说明"
            )
        return _append(
            conn,
            finding=finding,
            role="student",
            action_type="student_submission",
            round_no=round_no,
            new_status="student_submitted",
            expected_status=finding["status"],
            statement=text,
            operator_label=operator_label,
            payload_hash=effective_payload,
            idempotency_key=key,
        )

    return db.write_transaction(_run, db_path=db_path)


def append_teacher_decision(
    *,
    finding_id: int,
    conclusion: str,
    reason: str | None,
    in_response_to_review_id: int,
    operator_label: str | None = None,
    payload_hash: str | None = None,
    idempotency_key: str | None = None,
    db_path: Path | str | None = None,
) -> dict:
    """教师复核：写入 teacher_decision 事件并把投影推进为对应状态。

    前置：当前投影 = ``student_submitted``；``conclusion ∈ {cleared, confirmed, need_more}``；
    ``cleared`` / ``confirmed`` 必须有理由；``in_response_to_review_id`` 必须指向
    本 finding、同 project 的 student_submission 事件（外键只保证存在，其余由校验补足）。
    """

    if conclusion not in CONCLUSIONS:
        raise ReviewError(f"conclusion 必须是 {sorted(CONCLUSIONS)} 之一")
    reason_text = (reason or "").strip() or None
    if conclusion in {"cleared", "confirmed"} and reason_text is None:
        raise ReviewError(f"结论 {conclusion} 必须填写理由")
    if not isinstance(in_response_to_review_id, int):
        raise ReviewError("必须提供 in_response_to_review_id，指向本次复核所依据的学生回应")

    def _run(conn: sqlite3.Connection) -> dict:
        finding = review_repo.fetch_finding(conn, finding_id)
        if finding is None:
            raise ReviewNotFoundError(f"finding 不存在：{finding_id}")
        # 关联校验不受投影状态影响，先做；它同时给出本次复核应对齐的轮次。
        target = review_repo.validate_response_target(
            conn,
            project_id=finding["project_id"],
            finding_id=finding_id,
            target_review_id=in_response_to_review_id,
        )
        round_no = int(target["round_no"])
        effective_payload = payload_hash or _payload_hash(
            f"{conclusion}|{reason_text or ''}|{in_response_to_review_id}"
        )
        key = idempotency_key or build_idempotency_key(
            finding_id, "teacher", "teacher_decision", round_no, effective_payload
        )
        # 幂等判定先于状态判定：重复提交同一结论返回既有事件（PDR 13.4）。
        existing = review_repo.fetch_by_idempotency_key(conn, key)
        if existing is not None:
            return {
                "review": existing,
                "created": False,
                "finding_status": finding["status"],
            }
        if finding["status"] != "student_submitted":
            raise ReviewStateError(
                f"finding {finding_id} 当前状态为 {finding['status']}，不允许教师提交结论"
            )
        return _append(
            conn,
            finding=finding,
            role="teacher",
            action_type="teacher_decision",
            round_no=round_no,
            new_status=CONCLUSION_TO_STATUS[conclusion],
            expected_status="student_submitted",
            conclusion=conclusion,
            reason=reason_text,
            operator_label=operator_label,
            payload_hash=effective_payload,
            idempotency_key=key,
            in_response_to_review_id=in_response_to_review_id,
        )

    return db.write_transaction(_run, db_path=db_path)
