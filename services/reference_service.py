"""参考文献编号管理（G6 / PDR 9、10）。

包含：
- 末尾追加快路径（PDR 9.2）：不触发全量重排，不改已有编号，不修改 ``citation_sync``。
- 中间插入 / 软删除 / 恢复 / 手动排序的全量重排（PDR 9.3 的 19 步）。
- 追加式编号变更日志（``reference_number_changes``）。

职责边界（必须保留）：
- 应用层：生成 ``operation_id`` 与随机 ``token``；在**同一连接、同一事务**内
  创建 guard、校验 token 归属、提交前断言、删除 guard 并复查。
- 触发器：只能读取 OLD/NEW 与库内 ``renumber_guard``。它保证：
  目标 document 持有有效 guard 时才允许临时 ``seq_no=NULL``；
  普通 INSERT/UPDATE 不得写 NULL；guard 不放宽其他 document；
  仍有 NULL 编号时不得删除 guard。
  **不得**宣称"触发器验证了 Python token"，本实现也不具备数据库级权限隔离。
- ``citation_sync`` 与 ``reference_list_sync`` 只能由 ``services.sync_service`` 计算；
  本模块在写事务内调用它，不自行推导另一状态。
"""

from __future__ import annotations

import secrets
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path

from database import db
from parsers.normalization import extract_doi
from repositories import document_repo, reference_repo
from services import batch_service, sync_service

RENUMBER_TRIGGERS = frozenset({"insert", "delete", "restore", "manual_reorder"})
ACTOR_ROLES = frozenset({"student", "teacher", "system"})

#: 16 字节随机 token → 32 位十六进制字符，满足 renumber_guard 的长度约束。
TOKEN_BYTES = 16


class RenumberError(RuntimeError):
    """重排失败基类；抛出即由写事务整体回滚。"""


class RenumberGuardConflict(RenumberError):
    """目标 document 已存在有效 guard（异常残留或重复进入）。"""


class RenumberInconsistent(RenumberError):
    """现有编号/事务结果不满足守恒条件，拒绝提交。"""


class DocumentNotFoundError(RenumberError):
    """目标文档不存在。"""


class ReferenceListRequiresRepair(RenumberError):
    """现有有效编号不连续/为空/重复，必须转人工修复，不得继续分配。"""


class StaleReferenceStateError(RenumberError):
    """进入写事务后发现文档版本或编号映射已变化，中止本次写入。"""


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


# ---------------------------------------------------------------- 通用校验


def _require_document(conn: sqlite3.Connection, document_id: int) -> dict:
    document = document_repo.fetch_document(conn, document_id)
    if document is None:
        raise DocumentNotFoundError(f"文档不存在：{document_id}")
    return document


def _require_no_guard(conn: sqlite3.Connection, document_id: int) -> None:
    if conn.execute(
        "SELECT 1 FROM renumber_guard WHERE document_id = ?", (document_id,)
    ).fetchone() is not None:
        raise RenumberGuardConflict(f"文档 {document_id} 已存在有效重排 guard，拒绝重入")


def _assert_expected_state(
    conn: sqlite3.Connection,
    document_id: int,
    *,
    expected_document_updated_at: str | None,
    expected_seq_map: dict | None,
) -> None:
    """在 BEGIN IMMEDIATE 内重新校验文档版本与编号映射（防止过期结果覆盖）。"""

    if expected_document_updated_at is not None:
        row = conn.execute(
            "SELECT updated_at FROM documents WHERE id = ?", (document_id,)
        ).fetchone()
        if row is None or row[0] != expected_document_updated_at:
            raise StaleReferenceStateError(
                "文档版本已变化（updated_at 不一致），已中止本次写入，请刷新后重试"
            )

    if expected_seq_map is not None:
        current = reference_repo.fetch_active_seq_map(conn, document_id)
        expected = {int(key): value for key, value in expected_seq_map.items()}
        if current != expected:
            raise StaleReferenceStateError(
                "有效参考文献编号映射已变化，已中止本次写入，请刷新后重试"
            )


def _read_active(conn: sqlite3.Connection, document_id: int) -> list[tuple[int, int]]:
    rows = conn.execute(
        """SELECT id, seq_no FROM "references"
           WHERE document_id = ? AND deleted_at IS NULL
           ORDER BY seq_no, id""",
        (document_id,),
    ).fetchall()
    return [(int(row[0]), row[1]) for row in rows]


def _validate_orderable(rows: list[tuple[int, int | None]]) -> None:
    """全量重排只要求现有编号可确定顺序（唯一且非 NULL）；不要求已连续。"""

    reference_ids = [row[0] for row in rows]
    seqs = [row[1] for row in rows]
    if len(reference_ids) != len(set(reference_ids)):
        raise ReferenceListRequiresRepair("有效参考文献出现重复 reference_id，需人工修复")
    if any(seq is None for seq in seqs):
        raise ReferenceListRequiresRepair("有效参考文献存在 NULL 编号，需人工修复")
    if len(seqs) != len(set(seqs)):
        raise ReferenceListRequiresRepair("有效参考文献编号重复，需人工修复")


def _validate_contiguous(rows: list[tuple[int, int | None]]) -> None:
    """末尾追加快路径要求现有编号从 1 开始连续；不连续必须转人工修复。"""

    _validate_orderable(rows)
    seqs = [row[1] for row in rows]
    if seqs != list(range(1, len(seqs) + 1)):
        raise ReferenceListRequiresRepair(
            f"有效参考文献编号不是从 1 开始的连续序列：{seqs}，需人工修复"
        )


def _assert_contiguous(conn: sqlite3.Connection, document_id: int, *, expected: int) -> None:
    total, nulls, minimum, maximum, distinct = conn.execute(
        """SELECT COUNT(*),
                  COALESCE(SUM(CASE WHEN seq_no IS NULL THEN 1 ELSE 0 END), 0),
                  MIN(seq_no), MAX(seq_no), COUNT(DISTINCT seq_no)
           FROM "references"
           WHERE document_id = ? AND deleted_at IS NULL""",
        (document_id,),
    ).fetchone()

    if total != expected:
        raise RenumberInconsistent(f"有效参考文献数量变化：期望 {expected}，实际 {total}")
    if nulls:
        raise RenumberInconsistent(f"仍存在 {nulls} 条 NULL 编号")
    if total == 0:
        return
    if minimum != 1 or maximum != total or distinct != total:
        raise RenumberInconsistent(
            f"编号不连续或不唯一：MIN={minimum} MAX={maximum} DISTINCT={distinct} 总数={total}"
        )


def _active_seq_map(conn: sqlite3.Connection, *, exclude_document_id: int) -> dict[int, int]:
    """其他 document 的有效编号快照，用于证明重排未波及其他文档。"""

    rows = conn.execute(
        """SELECT id, seq_no FROM "references"
           WHERE deleted_at IS NULL
             AND (document_id IS NULL OR document_id <> ?)""",
        (exclude_document_id,),
    ).fetchall()
    return {row[0]: row[1] for row in rows}


# ---------------------------------------------------------------- guard


def _open_guard(conn: sqlite3.Connection, document_id: int) -> tuple[str, str]:
    _require_no_guard(conn, document_id)
    operation_id = str(uuid.uuid4())
    token = secrets.token_hex(TOKEN_BYTES)
    conn.execute(
        "INSERT INTO renumber_guard(document_id, operation_id, token) VALUES (?, ?, ?)",
        (document_id, operation_id, token),
    )
    return operation_id, token


def _close_guard(conn: sqlite3.Connection, document_id: int, token: str) -> None:
    guard = conn.execute(
        "SELECT token FROM renumber_guard WHERE document_id = ?", (document_id,)
    ).fetchone()
    if guard is None or guard[0] != token:
        raise RenumberError("renumber_guard token 归属校验失败")
    cursor = conn.execute(
        "DELETE FROM renumber_guard WHERE document_id = ? AND token = ?",
        (document_id, token),
    )
    if cursor.rowcount != 1:
        raise RenumberError("renumber_guard 删除失败")
    if conn.execute(
        "SELECT 1 FROM renumber_guard WHERE document_id = ?", (document_id,)
    ).fetchone() is not None:
        raise RenumberError("renumber_guard 删除后仍有残留")


# ---------------------------------------------------------------- 重排核心（19 步）


def _apply_renumber(
    conn: sqlite3.Connection,
    *,
    document_id: int,
    operation_id: str,
    trigger: str,
    actor_role: str,
    ordered_ids: list[int],
    old_map: dict[int, int | None],
) -> dict:
    """在已持有 guard 的事务内完成 NULL → 连续回填 → 审计 → 同步状态 → 断言。"""

    if len(ordered_ids) != len(set(ordered_ids)):
        raise RenumberInconsistent("重排目标列表出现重复 reference_id")
    if set(ordered_ids) != set(old_map.keys()):
        raise RenumberInconsistent("重排目标集合与当前有效参考文献不一致")

    new_map = {reference_id: index + 1 for index, reference_id in enumerate(ordered_ids)}
    changed = [
        (reference_id, old_map[reference_id], new_map[reference_id])
        for reference_id in ordered_ids
        if old_map[reference_id] is None or old_map[reference_id] != new_map[reference_id]
    ]

    others_before = _active_seq_map(conn, exclude_document_id=document_id)

    if ordered_ids:
        conn.execute(
            """UPDATE "references" SET seq_no = NULL
               WHERE document_id = ? AND deleted_at IS NULL""",
            (document_id,),
        )
    for reference_id in ordered_ids:
        cursor = conn.execute(
            """UPDATE "references" SET seq_no = ?
               WHERE id = ? AND document_id = ? AND deleted_at IS NULL""",
            (new_map[reference_id], reference_id, document_id),
        )
        if cursor.rowcount != 1:
            raise RenumberInconsistent(f"回填编号失败：reference_id={reference_id}")

    changed_at = _utc_now()
    for reference_id, old_seq, new_seq in changed:
        conn.execute(
            """INSERT INTO reference_number_changes(
                   operation_id, document_id, reference_id, old_seq, new_seq,
                   reason, actor_role, changed_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (operation_id, document_id, reference_id, old_seq, new_seq,
             trigger, actor_role, changed_at),
        )

    previous_citation = sync_service.mark_citation_not_synced(
        conn, document_id, operation_id
    )
    detail = sync_service.recompute_reference_list_sync(
        conn, document_id, checked_at=changed_at
    )

    _assert_contiguous(conn, document_id, expected=len(ordered_ids))

    others_after = _active_seq_map(conn, exclude_document_id=document_id)
    if others_before != others_after:
        raise RenumberInconsistent("重排波及其他 document 的有效编号")

    audit_count = conn.execute(
        "SELECT COUNT(*) FROM reference_number_changes WHERE operation_id = ?",
        (operation_id,),
    ).fetchone()[0]
    if audit_count != len(changed):
        raise RenumberInconsistent(f"审计行数不符：期望 {len(changed)}，实际 {audit_count}")

    citation_sync, sync_op = conn.execute(
        "SELECT citation_sync, citation_sync_operation_id FROM documents WHERE id = ?",
        (document_id,),
    ).fetchone()
    if citation_sync != "not_synced" or sync_op != operation_id:
        raise RenumberInconsistent("citation_sync 未按重排要求更新")

    # 有效文献集合/内容变化后，当前批次计数与业务变更同一事务提交或回滚。
    batch_service.refresh_current_batch_counts(conn, document_id)

    return {
        "document_id": document_id,
        "operation_id": operation_id,
        "trigger": trigger,
        "actor_role": actor_role,
        "reference_count": len(ordered_ids),
        "changed_count": len(changed),
        "citation_sync": citation_sync,
        "previous_citation_sync": previous_citation,
        "reference_list_sync": detail["status"],
        "reference_list_sync_reason": detail["reason_code"],
    }


# ---------------------------------------------------------------- 全量重排


def renumber(
    document_id: int,
    trigger: str,
    actor_role: str,
    *,
    db_path: Path | str | None = None,
) -> dict:
    """在单一 ``BEGIN IMMEDIATE`` 事务内完成全量重排，失败整体回滚。"""

    if trigger not in RENUMBER_TRIGGERS:
        raise ValueError(f"trigger 必须是 {sorted(RENUMBER_TRIGGERS)} 之一")
    if actor_role not in ACTOR_ROLES:
        raise ValueError(f"actor_role 必须是 {sorted(ACTOR_ROLES)} 之一")

    def _run(conn: sqlite3.Connection) -> dict:
        if not conn.in_transaction:
            raise RenumberError("重排必须在显式 BEGIN IMMEDIATE 事务内执行")
        _require_document(conn, document_id)
        _require_no_guard(conn, document_id)

        rows = _read_active(conn, document_id)
        _validate_orderable(rows)
        old_map = {reference_id: seq for reference_id, seq in rows}
        ordered_ids = [reference_id for reference_id, _ in rows]

        operation_id, token = _open_guard(conn, document_id)
        result = _apply_renumber(
            conn,
            document_id=document_id,
            operation_id=operation_id,
            trigger=trigger,
            actor_role=actor_role,
            ordered_ids=ordered_ids,
            old_map=old_map,
        )
        _close_guard(conn, document_id, token)
        return result

    return db.write_transaction(_run, db_path=db_path)


# ---------------------------------------------------------------- 末尾追加（PDR 9.2）


def append_reference(
    document_id: int,
    payload: dict,
    actor_role: str,
    *,
    db_path: Path | str | None = None,
    expected_document_updated_at: str | None = None,
    expected_seq_map: dict | None = None,
) -> dict:
    """末尾追加快路径：新编号 = 最大值 + 1，不改已有编号，不触发重排。"""

    if actor_role not in ACTOR_ROLES:
        raise ValueError(f"actor_role 必须是 {sorted(ACTOR_ROLES)} 之一")
    raw_text = (payload.get("raw_text") or "").strip()
    if not raw_text:
        raise ValueError("参考文献原文不能为空")

    def _run(conn: sqlite3.Connection) -> dict:
        if not conn.in_transaction:
            raise RenumberError("追加必须在显式 BEGIN IMMEDIATE 事务内执行")
        _require_document(conn, document_id)
        _require_no_guard(conn, document_id)
        _assert_expected_state(
            conn,
            document_id,
            expected_document_updated_at=expected_document_updated_at,
            expected_seq_map=expected_seq_map,
        )

        citation_before = conn.execute(
            "SELECT citation_sync FROM documents WHERE id = ?", (document_id,)
        ).fetchone()[0]

        rows = _read_active(conn, document_id)
        _validate_contiguous(rows)
        new_seq = len(rows) + 1
        if any(seq == new_seq for _, seq in rows):
            raise ReferenceListRequiresRepair(f"编号 {new_seq} 已被占用，需人工修复")

        document = _require_document(conn, document_id)
        new_reference_id = reference_repo.insert_reference(
            conn,
            project_id=document["project_id"],
            document_id=document_id,
            seq_no=new_seq,
            raw_text=raw_text,
            origin=payload.get("origin") or "manual",
            confirmed_text=payload.get("confirmed_text") or raw_text,
            title=payload.get("title"),
            authors=payload.get("authors"),
            venue=payload.get("venue"),
            year=payload.get("year"),
            doi=(payload.get("doi") or None)
            and payload["doi"].strip().lower(),
        )

        operation_id = str(uuid.uuid4())
        changed_at = _utc_now()
        conn.execute(
            """INSERT INTO reference_number_changes(
                   operation_id, document_id, reference_id, old_seq, new_seq,
                   reason, actor_role, changed_at)
               VALUES (?, ?, ?, NULL, ?, 'append', ?, ?)""",
            (operation_id, document_id, new_reference_id, new_seq, actor_role, changed_at),
        )

        detail = sync_service.recompute_reference_list_sync(
            conn, document_id, checked_at=changed_at
        )
        citation_detail = sync_service.recompute_citation_sync(
            conn,
            document_id,
            checked_at=changed_at,
            preserve_status=True,
        )

        _assert_contiguous(conn, document_id, expected=len(rows) + 1)
        citation_after = conn.execute(
            "SELECT citation_sync FROM documents WHERE id = ?", (document_id,)
        ).fetchone()[0]
        if citation_after != citation_before:
            raise RenumberInconsistent("末尾追加不得修改 citation_sync")

        # 追加改变有效文献集合：当前批次计数必须与插入同一事务提交/回滚。
        batch_service.refresh_current_batch_counts(
            conn, document_id, project_id=int(document["project_id"])
        )

        return {
            "document_id": document_id,
            "operation_id": operation_id,
            "reference_id": new_reference_id,
            "seq_no": new_seq,
            "reference_count": len(rows) + 1,
            "citation_sync": citation_after,
            "citation_check": {
                "status": citation_detail["status"],
                "reason_code": citation_detail["reason_code"],
                "occurrence_count": citation_detail["occurrence_count"],
                "dangling_occurrence_count": citation_detail["dangling_occurrence_count"],
                "uncited_reference_count": citation_detail["uncited_reference_count"],
            },
            "reference_list_sync": detail["status"],
            "reference_list_sync_reason": detail["reason_code"],
        }

    return db.write_transaction(_run, db_path=db_path)


# ---------------------------------------------------------------- 中间插入


def insert_reference(
    document_id: int,
    position: int,
    payload: dict,
    actor_role: str,
    *,
    db_path: Path | str | None = None,
    expected_document_updated_at: str | None = None,
    expected_seq_map: dict | None = None,
) -> dict:
    """中间插入：必须触发全量重排（末尾追加请使用 ``append_reference``）。"""

    if actor_role not in ACTOR_ROLES:
        raise ValueError(f"actor_role 必须是 {sorted(ACTOR_ROLES)} 之一")
    raw_text = (payload.get("raw_text") or "").strip()
    if not raw_text:
        raise ValueError("参考文献原文不能为空")

    def _run(conn: sqlite3.Connection) -> dict:
        if not conn.in_transaction:
            raise RenumberError("插入必须在显式 BEGIN IMMEDIATE 事务内执行")
        _require_document(conn, document_id)
        _require_no_guard(conn, document_id)
        _assert_expected_state(
            conn,
            document_id,
            expected_document_updated_at=expected_document_updated_at,
            expected_seq_map=expected_seq_map,
        )

        rows = _read_active(conn, document_id)
        _validate_orderable(rows)
        if not isinstance(position, int) or position < 1 or position > len(rows):
            raise ValueError(
                f"中间插入位置必须在 1..{len(rows)} 之间；末尾追加请使用 append_reference"
            )

        document = _require_document(conn, document_id)
        operation_id, token = _open_guard(conn, document_id)
        try:
            new_reference_id = reference_repo.insert_reference(
                conn,
                project_id=document["project_id"],
                document_id=document_id,
                seq_no=None,
                raw_text=raw_text,
                origin=payload.get("origin") or "manual",
                confirmed_text=payload.get("confirmed_text") or raw_text,
                title=payload.get("title"),
                authors=payload.get("authors"),
                venue=payload.get("venue"),
                year=payload.get("year"),
                doi=(payload.get("doi") or None) and payload["doi"].strip().lower(),
            )
            old_map = {reference_id: seq for reference_id, seq in rows}
            old_map[new_reference_id] = None
            ordered_ids = [reference_id for reference_id, _ in rows]
            ordered_ids.insert(position - 1, new_reference_id)
            result = _apply_renumber(
                conn,
                document_id=document_id,
                operation_id=operation_id,
                trigger="insert",
                actor_role=actor_role,
                ordered_ids=ordered_ids,
                old_map=old_map,
            )
            _close_guard(conn, document_id, token)
        except BaseException:
            raise
        result["reference_id"] = new_reference_id
        result["seq_no"] = ordered_ids.index(new_reference_id) + 1
        return result

    return db.write_transaction(_run, db_path=db_path)


# ---------------------------------------------------------------- 软删除


def delete_reference(
    document_id: int,
    reference_id: int,
    actor_role: str,
    *,
    db_path: Path | str | None = None,
    expected_document_updated_at: str | None = None,
    expected_seq_map: dict | None = None,
) -> dict:
    """软删除后触发全量重排；保留原编号与稳定身份。"""

    if actor_role not in ACTOR_ROLES:
        raise ValueError(f"actor_role 必须是 {sorted(ACTOR_ROLES)} 之一")

    def _run(conn: sqlite3.Connection) -> dict:
        if not conn.in_transaction:
            raise RenumberError("删除必须在显式 BEGIN IMMEDIATE 事务内执行")
        _require_document(conn, document_id)
        _require_no_guard(conn, document_id)
        _assert_expected_state(
            conn,
            document_id,
            expected_document_updated_at=expected_document_updated_at,
            expected_seq_map=expected_seq_map,
        )

        target = reference_repo.fetch_reference(conn, reference_id)
        if target is None or target["document_id"] != document_id:
            raise DocumentNotFoundError(f"参考文献不存在或不属于该文档：{reference_id}")
        if target["deleted_at"] is not None:
            raise RenumberInconsistent(f"参考文献已处于删除状态：{reference_id}")

        deleted_at = _utc_now()
        if reference_repo.mark_deleted(conn, reference_id, deleted_at) != 1:
            raise RenumberInconsistent(f"软删除失败：{reference_id}")

        rows = _read_active(conn, document_id)
        _validate_orderable(rows)
        old_map = {item_id: seq for item_id, seq in rows}
        ordered_ids = [item_id for item_id, _ in rows]

        operation_id, token = _open_guard(conn, document_id)
        result = _apply_renumber(
            conn,
            document_id=document_id,
            operation_id=operation_id,
            trigger="delete",
            actor_role=actor_role,
            ordered_ids=ordered_ids,
            old_map=old_map,
        )
        _close_guard(conn, document_id, token)
        result["reference_id"] = reference_id
        result["deleted_at"] = deleted_at
        return result

    return db.write_transaction(_run, db_path=db_path)


# ---------------------------------------------------------------- 恢复


def restore_reference(
    document_id: int,
    reference_id: int,
    actor_role: str,
    *,
    db_path: Path | str | None = None,
    expected_document_updated_at: str | None = None,
    expected_seq_map: dict | None = None,
) -> dict:
    """恢复软删除条目：按原编号位置回到连续序列，并触发全量重排。"""

    if actor_role not in ACTOR_ROLES:
        raise ValueError(f"actor_role 必须是 {sorted(ACTOR_ROLES)} 之一")

    def _run(conn: sqlite3.Connection) -> dict:
        if not conn.in_transaction:
            raise RenumberError("恢复必须在显式 BEGIN IMMEDIATE 事务内执行")
        _require_document(conn, document_id)
        _require_no_guard(conn, document_id)
        _assert_expected_state(
            conn,
            document_id,
            expected_document_updated_at=expected_document_updated_at,
            expected_seq_map=expected_seq_map,
        )

        target = reference_repo.fetch_reference(conn, reference_id)
        if target is None or target["document_id"] != document_id:
            raise DocumentNotFoundError(f"参考文献不存在或不属于该文档：{reference_id}")
        if target["deleted_at"] is None:
            raise RenumberInconsistent(f"参考文献未处于删除状态：{reference_id}")

        rows = _read_active(conn, document_id)
        _validate_orderable(rows)
        original_seq = target["seq_no"]
        index = len(rows)
        if isinstance(original_seq, int):
            index = max(0, min(original_seq - 1, len(rows)))

        operation_id, token = _open_guard(conn, document_id)
        cursor = conn.execute(
            """UPDATE "references" SET deleted_at = NULL, seq_no = NULL
               WHERE id = ? AND document_id = ? AND deleted_at IS NOT NULL""",
            (reference_id, document_id),
        )
        if cursor.rowcount != 1:
            raise RenumberInconsistent(f"恢复失败：{reference_id}")

        old_map = {item_id: seq for item_id, seq in rows}
        old_map[reference_id] = None
        ordered_ids = [item_id for item_id, _ in rows]
        ordered_ids.insert(index, reference_id)

        result = _apply_renumber(
            conn,
            document_id=document_id,
            operation_id=operation_id,
            trigger="restore",
            actor_role=actor_role,
            ordered_ids=ordered_ids,
            old_map=old_map,
        )
        _close_guard(conn, document_id, token)
        result["reference_id"] = reference_id
        result["seq_no"] = index + 1
        return result

    return db.write_transaction(_run, db_path=db_path)


# ---------------------------------------------------------------- 手动排序


def reorder_references(
    document_id: int,
    ordered_reference_ids: list[int],
    actor_role: str,
    *,
    db_path: Path | str | None = None,
    expected_document_updated_at: str | None = None,
    expected_seq_map: dict | None = None,
) -> dict:
    """按给定顺序重排全部有效条目（集合必须与当前有效集合一致）。"""

    if actor_role not in ACTOR_ROLES:
        raise ValueError(f"actor_role 必须是 {sorted(ACTOR_ROLES)} 之一")

    def _run(conn: sqlite3.Connection) -> dict:
        if not conn.in_transaction:
            raise RenumberError("手动排序必须在显式 BEGIN IMMEDIATE 事务内执行")
        _require_document(conn, document_id)
        _require_no_guard(conn, document_id)
        _assert_expected_state(
            conn,
            document_id,
            expected_document_updated_at=expected_document_updated_at,
            expected_seq_map=expected_seq_map,
        )

        rows = _read_active(conn, document_id)
        _validate_orderable(rows)
        current_ids = [reference_id for reference_id, _ in rows]
        if sorted(ordered_reference_ids) != sorted(current_ids):
            raise StaleReferenceStateError(
                "排序目标集合与当前有效参考文献不一致，已中止，请刷新后重试"
            )
        old_map = {reference_id: seq for reference_id, seq in rows}

        operation_id, token = _open_guard(conn, document_id)
        result = _apply_renumber(
            conn,
            document_id=document_id,
            operation_id=operation_id,
            trigger="manual_reorder",
            actor_role=actor_role,
            ordered_ids=list(ordered_reference_ids),
            old_map=old_map,
        )
        _close_guard(conn, document_id, token)
        return result

    return db.write_transaction(_run, db_path=db_path)
