"""D7 B 线：机器核验结论的人工复核（PDR 11.1 / 11.2 / 11.3 / 11.4 / 11.5）。

与 A 线（内容确认，``services.reference_edit_service``）严格分离：

- A 线只写 ``references.edited_fields``（确认当前书目文字），**不写**本模块的两张表；
- B 线只写 ``reference_confirmations``（追加式事实源）与 ``references.human_review_status``
  （投影），且两者必须在**同一事务**内；
- B 线不得修改 ``match_status``、不得新增成功记录、不得让 G3 变通过。

本期限制（如实披露，不用伪造字段绕开）：
- ``reference_confirmations`` 没有承载内容指纹的列，因此本期**不记**指纹；
- ``confirmed_status`` 的 CHECK 只有 ``matched`` / ``inconsistent`` / ``needs_review``，
  扩到 ``not_found`` 需要重建表（数据库迁移禁区），故本期不支持对 ``not_found``
  记录做人工结论；
- ``projection_repairs`` 以 ``finding_id`` 为外键，结构上不适用于本场景，
  因此投影漂移的修复方式只能是**追加一条新的确认事件**，不得 UPDATE 投影。
"""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from database import db
from repositories import reference_repo

#: 合法的人工结论值（沿用 schema 的三值；拒绝 not_found / unverified / none 等非法值）。
VALID_CONFIRMED_STATUSES = ("matched", "inconsistent", "needs_review")

#: 理由最小长度：按**字符**计（Python ``len``），不按 UTF-8 字节。
MIN_REASON_CHARS = 10

ACTOR_MODES = ("demo", "authenticated")

#: Demo 身份标签必须包含的字样（PDR 11.5）。
DEMO_LABEL_HINT = "演示"

NOT_FOUND_DISCLOSURE = (
    "本期不支持对 not_found 记录做人工结论：confirmed_status 的 CHECK 只允许 "
    "matched / inconsistent / needs_review，扩展取值需重建表（迁移禁区）。"
)

#: B 线“不记内容指纹”的强制披露（页面与报告都必须出现）。
NO_FINGERPRINT_DISCLOSURE = (
    "本期 B 线人工复核事件不含内容指纹，无法判断其针对的是哪一版书目文字；"
    "系统不回填、不推断。"
)


class ConfirmationError(ValueError):
    """确认输入或状态错误（可直接展示给用户）。"""


class ConfirmationStaleError(ConfirmationError):
    """文献在确认期间被其他操作修改，需要重新加载。"""


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def normalize_previous_status(value: str | None) -> str | None:
    """``none``（schema 的默认投影）在确认事件里映射为 NULL（PDR 11.2 同一映射）。"""

    if value is None or value == "none":
        return None
    return value


def _validate(status: str, reason: str, actor_role: str, actor_label: str, actor_mode: str,
              actor_user_id: str | None) -> str:
    if status not in VALID_CONFIRMED_STATUSES:
        raise ConfirmationError(
            f"人工结论只能取 {'/'.join(VALID_CONFIRMED_STATUSES)}，收到：{status!r}"
            f"（{NOT_FOUND_DISCLOSURE}）"
        )
    if actor_role not in {"student", "teacher"}:
        raise ConfirmationError("角色只能是 student 或 teacher")
    if actor_mode not in ACTOR_MODES:
        raise ConfirmationError(f"身份模式只能是 {'/'.join(ACTOR_MODES)}")
    label = (actor_label or "").strip()
    if not label:
        raise ConfirmationError("操作者标签不能为空（不要虚构真实姓名）")
    if actor_mode == "demo":
        if actor_user_id:
            raise ConfirmationError("demo 身份不得填写用户 ID")
        if DEMO_LABEL_HINT not in label:
            raise ConfirmationError(f"demo 身份的标签必须包含“{DEMO_LABEL_HINT}”")
    reason_norm = (reason or "").strip()
    if len(reason_norm) < MIN_REASON_CHARS:
        raise ConfirmationError(
            f"理由至少 {MIN_REASON_CHARS} 个字符（按字符计，不是字节）；"
            f"当前 {len(reason_norm)} 个字符"
        )
    return reason_norm


def confirm_reference(
    reference_id: int,
    *,
    confirmed_status: str,
    reason: str,
    actor_label: str,
    actor_role: str = "student",
    actor_mode: str = "demo",
    actor_user_id: str | None = None,
    expected_updated_at: str | None = None,
    force_append: bool = False,
    db_path: Path | str | None = None,
) -> dict:
    """写入一条人工复核结论并同步投影（同一事务；重复提交同结论幂等）。

    ``force_append=True`` 只供 :func:`repair_projection` 使用：即使结论与当前投影
    相同也必须追加事件，因为修复投影的方式只能是追加新事件。
    """

    reason_norm = _validate(
        confirmed_status, reason, actor_role, actor_label, actor_mode, actor_user_id
    )
    now = _utc_now()

    def _write(conn: sqlite3.Connection) -> dict:
        row = reference_repo.fetch_reference(conn, int(reference_id))
        if row is None or row.get("deleted_at") is not None:
            raise ConfirmationError("文献不存在或已删除，无法记录人工复核")
        if expected_updated_at is not None and row["updated_at"] != expected_updated_at:
            raise ConfirmationStaleError("该文献已被其他操作修改，请刷新后重试")
        if row.get("match_status") == "not_found":
            raise ConfirmationError(
                "该文献的机器结果为 not_found，本期不支持对该状态做人工结论。"
                + NOT_FOUND_DISCLOSURE
            )

        previous = normalize_previous_status(row.get("human_review_status"))
        latest = reference_repo.latest_confirmation(conn, int(reference_id))
        if (
            not force_append
            and latest is not None
            and latest["confirmed_status"] == confirmed_status
            and previous == confirmed_status
        ):
            return {
                "created": False,
                "event": latest,
                "previous_status": previous,
                "reference": row,
                "projection": confirmed_status,
                "idempotent": True,
            }

        event_id = reference_repo.insert_confirmation(
            conn,
            reference_id=int(reference_id),
            document_id=int(row["document_id"]),
            previous_status=previous,
            confirmed_status=confirmed_status,
            confirmed_by_role=actor_role,
            confirmed_by_user_id=actor_user_id if actor_mode == "authenticated" else None,
            confirmed_by_label=(actor_label or "").strip(),
            actor_mode=actor_mode,
            confirmed_at=now,
            reason=reason_norm,
        )
        updated = reference_repo.update_human_review_status(
            conn,
            int(reference_id),
            human_review_status=confirmed_status,
            updated_at=now,
        )
        if updated != 1:
            raise ConfirmationStaleError("该文献已被其他操作修改，请刷新后重试")
        fresh = reference_repo.fetch_reference(conn, int(reference_id))
        return {
            "created": True,
            "event_id": event_id,
            "previous_status": previous,
            "reference": fresh or row,
            "projection": confirmed_status,
            "idempotent": False,
        }

    return db.write_transaction(_write, db_path=db_path)


def projection_report(
    document_id: int, *, db_path: Path | str | None = None
) -> dict:
    """只读投影校验：最新确认事件 vs ``references.human_review_status``。

    无确认事件时期望 ``none``；不一致**只报告不改数据**。
    """

    def _read(conn: sqlite3.Connection) -> dict:
        mismatches = []
        checked = 0
        for row in reference_repo.fetch_active(conn, int(document_id)):
            checked += 1
            latest = reference_repo.latest_confirmation(conn, int(row["id"]))
            expected = latest["confirmed_status"] if latest else "none"
            actual = row.get("human_review_status") or "none"
            if expected != actual:
                mismatches.append(
                    {
                        "reference_id": int(row["id"]),
                        "seq_no": row.get("seq_no"),
                        "stored_status": actual,
                        "expected_status": expected,
                        "latest_event_id": latest["id"] if latest else None,
                        "latest_confirmed_at": latest["confirmed_at"] if latest else None,
                    }
                )
        return {
            "checked": checked,
            "mismatches": mismatches,
            "note": (
                "投影与确认历史不一致时只报告、不改数据；修复方式是追加一条新的确认事件，"
                "不得 UPDATE 投影，也不使用结构上不适用的 projection_repairs。"
            ),
        }

    return db.read_transaction(_read, db_path=db_path)


def repair_projection(
    reference_id: int,
    *,
    reason: str,
    actor_label: str,
    actor_role: str = "student",
    actor_mode: str = "demo",
    actor_user_id: str | None = None,
    db_path: Path | str | None = None,
) -> dict:
    """按最新确认事件重放一条新事件，使投影重新与历史一致（不直接改投影）。"""

    latest = db.read_transaction(
        lambda conn: reference_repo.latest_confirmation(conn, int(reference_id)),
        db_path=db_path,
    )
    if latest is None:
        raise ConfirmationError("该文献没有任何确认事件，无法凭空修复投影")
    return confirm_reference(
        reference_id,
        confirmed_status=latest["confirmed_status"],
        reason=reason,
        actor_label=actor_label,
        actor_role=actor_role,
        actor_mode=actor_mode,
        actor_user_id=actor_user_id,
        force_append=True,
        db_path=db_path,
    )


def confirmation_history(
    document_id: int, *, db_path: Path | str | None = None
) -> dict[int, list[dict]]:
    """报告与页面共用的只读历史（追加式，时间倒序）。"""

    return db.read_transaction(
        lambda conn: reference_repo.list_confirmations(conn, int(document_id)),
        db_path=db_path,
    )
