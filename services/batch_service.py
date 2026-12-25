"""核验批次（G6）：生命周期、归属与计数实时重算（PDR 12.2 / 12.4）。

约束（本期不得突破）：
- 生命周期固定 ``running → completed | partial | failed``；启动新一轮时把**残留**
  ``running`` 归一为 ``interrupted``（UPDATE 必须带 ``batch_status='running'`` 条件，
  不得翻转 ``completed`` / ``partial`` / ``failed``）。
- 批次按 ``document_id`` 归属；新一轮开始只把旧批次的 ``is_current`` 降为 0，
  不改写旧批次的其他字段。
- 报告生成**绝不**创建批次：本模块的写入口只被显式“开始本轮核验”与单条核验的
  懒开批调用。
- 计数一律由 ``verification_records`` 实时重算，行内计数只作为重算结果的落库副本；
  失败记录不得写成 ``not_found``，也不得回写 ``references.match_status``。
"""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from database import db
from repositories import document_repo, reference_repo, verification_repo
from services import verification_service

BATCH_RUNNING = "running"
BATCH_COMPLETED = "completed"
BATCH_PARTIAL = "partial"
BATCH_FAILED = "failed"
BATCH_INTERRUPTED = "interrupted"

BATCH_STATUS_LABELS = {
    "pending": "尚未开始",
    "running": "进行中",
    "completed": "已完成",
    "partial": "部分完成",
    "failed": "失败",
    "interrupted": "已中断（残留 running 归一）",
}

#: 未解决失败的原因码（供 G6 detail 与页面展示）。
UNRESOLVED_NO_CURRENT_SUCCESS = "no_current_success_record"


class BatchError(RuntimeError):
    """批次前置条件或状态错误（可直接展示给用户）。"""


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def reference_facts(conn: sqlite3.Connection, document_id: int) -> list[dict]:
    """每条有效文献的当前内容标识（纯读，供计数重算与报告内嵌 JSON 共用）。"""

    facts: list[dict] = []
    for reference in reference_repo.fetch_active(conn, document_id):
        query = verification_service.build_query(reference)
        qhash = (
            None
            if query["insufficient"]
            else verification_service.query_hash(query, "any", reference)
        )
        facts.append(
            {
                "reference_id": int(reference["id"]),
                "seq_no": reference.get("seq_no"),
                "query_hash": qhash,
                "insufficient": bool(query["insufficient"]),
            }
        )
    return facts


def recompute_counts(
    conn: sqlite3.Connection, batch: dict, *, facts: list[dict] | None = None
) -> dict:
    """按记录实时重算批次覆盖集合（纯读，不写库）。

    通过条件（与 G6 同源）：每条有效文献在本批次内存在 ``query_hash`` 等于当前内容
    的**成功**记录。``unresolved_failures`` 只统计“本批次内有当前内容失败记录且
    全局没有任何当前内容成功记录”的文献（PDR 12.4：回退未完成且仍 unverified）。
    """

    document_id = int(batch["document_id"])
    batch_id = int(batch["id"])
    facts = facts if facts is not None else reference_facts(conn, document_id)
    in_batch = verification_repo.batch_record_facts(conn, batch_id)
    success_anywhere = verification_repo.success_hash_map(conn, document_id)

    success_in_batch: dict[int, set[str]] = {}
    failure_in_batch: dict[int, set[str]] = {}
    for record in in_batch:
        target = success_in_batch if record["query_status"] == "success" else failure_in_batch
        target.setdefault(int(record["reference_id"]), set()).add(record["query_hash"])

    done = 0
    failed = 0
    unresolved = 0
    missing: list = []
    per_reference: list[dict] = []
    for fact in facts:
        reference_id = int(fact["reference_id"])
        qhash = fact["query_hash"]
        covered = bool(qhash) and qhash in success_in_batch.get(reference_id, set())
        current_success_anywhere = bool(qhash) and qhash in success_anywhere.get(reference_id, set())
        has_failure = bool(qhash) and qhash in failure_in_batch.get(reference_id, set())
        if covered:
            done += 1
        elif has_failure:
            failed += 1
            if not current_success_anywhere:
                unresolved += 1
        else:
            missing.append(fact.get("seq_no"))
        per_reference.append(
            {
                "reference_id": reference_id,
                "seq_no": fact.get("seq_no"),
                "query_hash": qhash,
                "in_batch": covered,
                "has_current_success": current_success_anywhere,
                "has_current_failure": has_failure,
            }
        )

    total = len(facts)
    return {
        "batch_id": batch_id,
        "document_id": document_id,
        "total_refs": total,
        "done_refs": done,
        "failed_refs": failed,
        "unresolved_failures": unresolved,
        "missing_count": len(missing),
        "missing_seq_nos": missing,
        "covered_all": total >= 0 and done == total,
        "references": per_reference,
    }


def _status_from_counts(counts: dict) -> str:
    if counts["done_refs"] >= counts["total_refs"]:
        return BATCH_COMPLETED
    if counts["done_refs"] > 0:
        return BATCH_PARTIAL
    return BATCH_FAILED


def refresh_current_batch_counts(
    conn: sqlite3.Connection,
    document_id: int,
    *,
    project_id: int | None = None,
) -> list[dict]:
    """在**调用方已开启的写事务内**刷新当前批次计数（不自行开事务、不改状态）。

    只刷新该文档下 ``is_current=1`` 且归属该项目（未传入时按文档项目解析）的批次；
    ``is_current=0`` 的已终态/历史批次一律不改写。业务数据变更与计数刷新共享同一
    事务，任一步失败都会一起回滚。
    """

    if not conn.in_transaction:
        raise BatchError("批次计数刷新必须在显式写事务内执行")

    if project_id is None:
        document = document_repo.fetch_document(conn, int(document_id))
        if document is None:
            return []
        project_id = int(document["project_id"])

    refreshed: list[dict] = []
    for batch in verification_repo.fetch_current_batches(conn, int(document_id)):
        if int(batch["project_id"]) != int(project_id):
            continue
        counts = recompute_counts(conn, batch)
        verification_repo.update_batch(
            conn,
            int(batch["id"]),
            total_refs=counts["total_refs"],
            done_refs=counts["done_refs"],
            failed_refs=counts["failed_refs"],
            unresolved_failures=counts["unresolved_failures"],
        )
        refreshed.append(counts)
    return refreshed


def start_batch(
    project_id: int,
    *,
    actor_role: str = "student",
    db_path: Path | str | None = None,
) -> dict:
    """显式“开始本轮核验”：归一残留 running → 降级旧 current → 插入新 current。"""

    def _write(conn: sqlite3.Connection) -> dict:
        document = document_repo.fetch_current_document(conn, int(project_id))
        if document is None:
            raise BatchError("该项目尚未上传 DOCX，无法开始核验批次")
        if document.get("parse_status") in {"pending", "failed"}:
            raise BatchError(
                f"当前文档 parse_status={document.get('parse_status')}，无法开始核验批次"
            )
        verification_repo.normalize_running_batches(conn, document["id"])
        verification_repo.demote_current_batches(conn, document["id"])
        facts = reference_facts(conn, document["id"])
        now = _utc_now()
        batch_id = verification_repo.insert_batch(
            conn,
            project_id=int(project_id),
            document_id=int(document["id"]),
            total_refs=len(facts),
            started_at=now,
        )
        batch = verification_repo.fetch_batch(conn, batch_id)
        if batch is None:  # pragma: no cover - 插入后立刻读取，正常不会发生
            raise BatchError("批次创建失败：插入后无法读回")
        batch["actor_role"] = actor_role
        return batch

    return db.write_transaction(_write, db_path=db_path)


def ensure_current_batch(
    project_id: int,
    document_id: int,
    *,
    actor_role: str = "student",
    db_path: Path | str | None = None,
) -> dict:
    """单条核验的懒开批：有可复用的当前批次则复用，否则新建一轮。"""

    def _read(conn: sqlite3.Connection) -> list[dict]:
        return verification_repo.fetch_current_batches(conn, int(document_id))

    current = db.read_transaction(_read, db_path=db_path)
    reusable = [
        batch
        for batch in current
        if int(batch["project_id"]) == int(project_id)
        and batch["batch_status"] in {BATCH_RUNNING, BATCH_PARTIAL, "pending"}
    ]
    if len(reusable) == 1:
        return reusable[0]
    return start_batch(project_id, actor_role=actor_role, db_path=db_path)


def finish_batch(batch_id: int, *, db_path: Path | str | None = None) -> dict:
    """结束本轮：按重算计数落定 ``completed | partial | failed``。"""

    def _write(conn: sqlite3.Connection) -> dict:
        batch = verification_repo.fetch_batch(conn, int(batch_id))
        if batch is None:
            raise BatchError(f"核验批次不存在：{batch_id}")
        counts = recompute_counts(conn, batch)
        status = _status_from_counts(counts)
        now = _utc_now()
        verification_repo.update_batch(
            conn,
            int(batch_id),
            batch_status=status,
            total_refs=counts["total_refs"],
            done_refs=counts["done_refs"],
            failed_refs=counts["failed_refs"],
            unresolved_failures=counts["unresolved_failures"],
            completed_at=now,
        )
        batch = verification_repo.fetch_batch(conn, int(batch_id)) or batch
        batch["counts"] = counts
        return batch

    return db.write_transaction(_write, db_path=db_path)


def current_batch_summary(
    document_id: int,
    *,
    project_id: int | None = None,
    db_path: Path | str | None = None,
) -> dict:
    """页面用只读摘要：当前批次、完整性异常与实时重算计数。"""

    def _read(conn: sqlite3.Connection) -> dict:
        current = verification_repo.fetch_current_batches(conn, int(document_id))
        valid = [
            batch
            for batch in current
            if project_id is None or int(batch["project_id"]) == int(project_id)
        ]
        result: dict = {
            "document_id": int(document_id),
            "current_count": len(valid),
            "integrity_error": len(valid) > 1,
            "batch": valid[0] if len(valid) == 1 else None,
            "counts": None,
        }
        if result["batch"] is not None:
            result["counts"] = recompute_counts(conn, result["batch"])
        return result

    return db.read_transaction(_read, db_path=db_path)
