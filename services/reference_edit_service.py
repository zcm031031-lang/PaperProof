"""参考文献人工编辑与确认（PDR 5.2 / D7 的准备能力）。

约束：
- ``raw_text`` 是原始证据，任何操作都不覆盖；
- 人工确认只表示“用户确认当前书目信息”，不证明文献存在、也不证明内容支持观点；
- 编辑关键书目字段后，旧的核验结论立即失效（``match_status`` 回到 ``unverified``），
  修改后必须重新确认；
- 确认只写 ``references`` 既有字段，不写 D7 的机器结果确认历史（``reference_confirmations``
  记录的是对机器核验结论的确认，属 B 线 ``services.confirmation_service``，本模块不碰）。
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from database import db
from parsers.normalization import extract_doi
from repositories import document_repo, reference_repo
from services import batch_service, sync_service


class ReferenceEditError(ValueError):
    """编辑/确认的输入或状态错误（可直接展示给用户）。"""


class ReferenceStateStaleError(ReferenceEditError):
    """记录在编辑期间被其他操作修改，需要重新加载。"""


_FIELD_NAMES = ("title", "authors", "venue", "year", "doi")


class _Unset:
    """参数“未传入”的哨兵：与显式 ``None``（清空）区分。"""

    def __repr__(self) -> str:  # pragma: no cover - 仅调试用
        return "<unset>"


_UNSET = _Unset()


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _parse_json(raw: str | None) -> dict:
    if not raw:
        return {}
    try:
        value = json.loads(raw)
    except (TypeError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def fingerprint(row: dict) -> str:
    """当前内容指纹：确认状态与“当前内容”绑定的依据。"""

    payload = {
        "confirmed_text": row.get("confirmed_text") or row.get("raw_text") or "",
        "title": row.get("title"),
        "authors": row.get("authors"),
        "venue": row.get("venue"),
        "year": row.get("year"),
        "doi": row.get("doi"),
    }
    canonical = json.dumps(payload, ensure_ascii=False, sort_keys=True)
    return "sha256:" + hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def confirmation_state(row: dict) -> dict:
    """从既有字段推导确认状态：已确认 / 未确认 / 已过期。"""

    data = _parse_json(row.get("edited_fields"))
    confirmed = data.get("confirmed") or {}
    has_confirmation = bool(confirmed.get("fingerprint"))
    current = fingerprint(row)
    is_current = has_confirmation and confirmed.get("fingerprint") == current
    return {
        "confirmed": is_current,
        "stale": has_confirmation and not is_current,
        "at": confirmed.get("at"),
        "role": confirmed.get("role"),
        "edited_fields": list(data.get("fields") or []),
        "last_edited_at": data.get("at"),
    }


def list_references(document_id: int, *, db_path: Path | str | None = None) -> list[dict]:
    """当前文档版本的参考文献（含确认状态与字段来源标记）。"""

    def _read(conn: sqlite3.Connection) -> list[dict]:
        rows = reference_repo.fetch_active(conn, document_id)
        for row in rows:
            state = confirmation_state(row)
            row["confirmation"] = state
            row["display_text"] = row.get("confirmed_text") or row.get("raw_text")
            row["manual"] = bool(state["edited_fields"])
            row["field_origin"] = "人工修改" if row["manual"] else "自动提取"
        return rows

    return db.read_transaction(_read, db_path=db_path)


def save_reference_fields(
    document_id: int,
    reference_id: int,
    *,
    confirmed_text: str | None | _Unset = _UNSET,
    title: str | None | _Unset = _UNSET,
    authors: str | None | _Unset = _UNSET,
    venue: str | None | _Unset = _UNSET,
    year: int | None | _Unset = _UNSET,
    doi: str | None | _Unset = _UNSET,
    actor_role: str = "student",
    expected_updated_at: str | None = None,
    db_path: Path | str | None = None,
) -> dict:
    """保存人工编辑的书目字段；原始文本保持不变，旧核验结论失效。

    字段存在性语义（区分“未传入”与“显式清空”）：

    - 未传入：保留数据库原值，不参与变更检测；
    - 显式传入 ``None`` 或空串：按字段定义清空（写入 NULL）；
    - 传入新值：更新。

    不得用 ``value or old_value`` 实现，否则会把显式清空当成未传入。
    """

    provided = {
        "confirmed_text": confirmed_text is not _UNSET,
        "title": title is not _UNSET,
        "authors": authors is not _UNSET,
        "venue": venue is not _UNSET,
        "year": year is not _UNSET,
        "doi": doi is not _UNSET,
    }
    cleaned: dict[str, object] = {}
    if provided["confirmed_text"]:
        cleaned["confirmed_text"] = _clean(confirmed_text)  # type: ignore[arg-type]
    if provided["title"]:
        cleaned["title"] = _clean(title)  # type: ignore[arg-type]
    if provided["authors"]:
        cleaned["authors"] = _clean(authors)  # type: ignore[arg-type]
    if provided["venue"]:
        cleaned["venue"] = _clean(venue)  # type: ignore[arg-type]

    if provided["year"]:
        year_value = None if year is None else year
        if year_value is not None:
            try:
                year_value = int(year_value)
            except (TypeError, ValueError):
                raise ReferenceEditError("年份必须是整数") from None
            if not 1000 <= year_value <= 2100:
                raise ReferenceEditError("年份需在 1000–2100 之间")
        cleaned["year"] = year_value

    if provided["doi"]:
        doi_value = _clean(doi)  # type: ignore[arg-type]
        if doi_value:
            normalized = extract_doi(doi_value)
            if not normalized:
                raise ReferenceEditError("DOI 格式无法识别（示例：10.1000/xyz123）")
            doi_value = normalized
        cleaned["doi"] = doi_value

    def _write(conn: sqlite3.Connection) -> dict:
        document = document_repo.fetch_document(conn, document_id)
        if document is None:
            raise ReferenceEditError("文档不存在")
        row = reference_repo.fetch_reference(conn, reference_id)
        if row is None or row["document_id"] != document_id:
            raise ReferenceEditError("该文献不属于当前文档版本")
        if row["deleted_at"] is not None:
            raise ReferenceEditError("已删除的文献不能编辑")
        if expected_updated_at is not None and row["updated_at"] != expected_updated_at:
            raise ReferenceStateStaleError("该文献已被其他操作修改，请刷新后重试")

        # 未传入字段回落到原值；显式清空的值已在 cleaned 中归一为 None。
        target = {
            name: (cleaned.get(name) if provided[name] else row.get(name))
            for name in _FIELD_NAMES
        }
        final_text = (
            cleaned.get("confirmed_text")
            if provided["confirmed_text"]
            else (row.get("confirmed_text") or row.get("raw_text") or "")
        )

        changes = {}
        for name in _FIELD_NAMES:
            if target[name] != row.get(name):
                changes[name] = {"before": row.get(name), "after": target[name]}
        if provided["confirmed_text"] and cleaned.get("confirmed_text") != row.get(
            "confirmed_text"
        ):
            changes["confirmed_text"] = {
                "before": row.get("confirmed_text"),
                "after": cleaned.get("confirmed_text"),
            }
        if not changes:
            raise ReferenceEditError("没有需要保存的修改")

        previous = _parse_json(row.get("edited_fields"))
        now = _now_iso()
        payload = {
            "fields": sorted(changes),
            "at": now,
            "role": actor_role,
            "previous": {name: item["before"] for name, item in changes.items()},
            "change_count": int(previous.get("change_count") or 0) + 1,
        }
        if previous.get("confirmed"):
            # 保留确认历史：内容已变化 -> 指纹不匹配 -> 状态自动变为“确认已过期”。
            payload["confirmed"] = previous["confirmed"]
        updated = reference_repo.update_editable_fields(
            conn,
            reference_id,
            confirmed_text=final_text,
            title=target["title"],
            authors=target["authors"],
            venue=target["venue"],
            year=target["year"],
            doi=target["doi"],
            edited_fields=json.dumps(payload, ensure_ascii=False),
            updated_at=now,
            expected_updated_at=expected_updated_at,
        )
        if updated != 1:
            raise ReferenceStateStaleError("该文献已被其他操作修改，请刷新后重试")

        # 书目字段变化 -> 旧核验结论不再代表当前内容。
        reference_repo.update_verification(
            conn,
            reference_id,
            match_status="unverified",
            confidence=None,
            diff_json=None,
            source_type=None,
            source_name=None,
            query_time=None,
            updated_at=now,
        )
        sync_service.recompute_reference_list_sync(conn, document_id, checked_at=now)
        # 内容变化会改变当前批次的覆盖判定；计数必须与业务变更同一事务提交/回滚。
        batch_service.refresh_current_batch_counts(
            conn, document_id, project_id=int(document["project_id"])
        )

        fresh = reference_repo.fetch_reference(conn, reference_id)
        result = fresh or {}
        result["confirmation"] = confirmation_state(result)
        result["changed_fields"] = sorted(changes)
        return result

    return db.write_transaction(_write, db_path=db_path)


def save_and_reverify(
    document_id: int,
    reference_id: int,
    *,
    confirmed_text: str | None | _Unset = _UNSET,
    title: str | None | _Unset = _UNSET,
    authors: str | None | _Unset = _UNSET,
    venue: str | None | _Unset = _UNSET,
    year: int | None | _Unset = _UNSET,
    doi: str | None | _Unset = _UNSET,
    actor_role: str = "student",
    expected_updated_at: str | None = None,
    source_name: str = "Crossref",
    client=None,
    db_path: Path | str | None = None,
) -> dict:
    """保存编辑，并在事务提交后自动执行一次单来源核验（PDR 5.2）。

    阶段一（事务内）：由 :func:`save_reference_fields` 完成校验、保存、旧结论失效与
    章节一致性重算；任一步失败即抛错，**不会**发起任何外部请求。
    阶段二（事务外）：调用一次核验；核验失败只记录在返回值中，不回滚已保存的编辑。

    同一次调用只触发一次核验；本函数不做自动重试，避免重复写入查询记录。
    """

    edited = save_reference_fields(
        document_id,
        reference_id,
        confirmed_text=confirmed_text,
        title=title,
        authors=authors,
        venue=venue,
        year=year,
        doi=doi,
        actor_role=actor_role,
        expected_updated_at=expected_updated_at,
        db_path=db_path,
    )

    # 延迟导入，避免服务层初始化顺序耦合（核验服务不依赖本模块）。
    from services import verification_service

    outcome: dict = {
        "edit": edited,
        "verification": None,
        "verification_error": None,
    }
    try:
        outcome["verification"] = verification_service.verify_reference(
            reference_id,
            source_name=source_name,
            actor_role=actor_role,
            client=client,
            db_path=db_path,
        )
    except Exception as exc:  # noqa: BLE001 - 核验失败不得回滚已保存的编辑
        outcome["verification_error"] = str(exc)
    return outcome


def confirm_reference_content(
    document_id: int,
    reference_id: int,
    *,
    actor_role: str = "student",
    expected_updated_at: str | None = None,
    db_path: Path | str | None = None,
) -> dict:
    """A 线：把当前书目内容标记为“用户已确认”（仅内容确认，不代表外部核验）。

    名称带 ``_content`` 是为了与 B 线（机器结论人工复核，
    ``services.confirmation_service.confirm_reference``）区分：两者同名异义，
    本函数**不写** ``reference_confirmations``，也不改 ``human_review_status``。
    """

    def _write(conn: sqlite3.Connection) -> dict:
        document = document_repo.fetch_document(conn, document_id)
        if document is None:
            raise ReferenceEditError("文档不存在")
        row = reference_repo.fetch_reference(conn, reference_id)
        if row is None or row["document_id"] != document_id:
            raise ReferenceEditError("该文献不属于当前文档版本")
        if row["deleted_at"] is not None:
            raise ReferenceEditError("已删除的文献不能确认")
        if expected_updated_at is not None and row["updated_at"] != expected_updated_at:
            raise ReferenceStateStaleError("该文献已被其他操作修改，请刷新后重试")

        text = row.get("confirmed_text") or row.get("raw_text") or ""
        if not text.strip():
            raise ReferenceEditError("文献内容为空，无法确认")

        previous = _parse_json(row.get("edited_fields"))
        now = _now_iso()
        payload = dict(previous)
        payload.setdefault("fields", [])
        payload["confirmed"] = {
            "at": now,
            "role": actor_role,
            "fingerprint": fingerprint({**row, "confirmed_text": text}),
        }
        updated = reference_repo.update_editable_fields(
            conn,
            reference_id,
            confirmed_text=text,
            title=row.get("title"),
            authors=row.get("authors"),
            venue=row.get("venue"),
            year=row.get("year"),
            doi=row.get("doi"),
            edited_fields=json.dumps(payload, ensure_ascii=False),
            updated_at=now,
            expected_updated_at=expected_updated_at,
        )
        if updated != 1:
            raise ReferenceStateStaleError("该文献已被其他操作修改，请刷新后重试")
        sync_service.recompute_reference_list_sync(conn, document_id, checked_at=now)
        # 确认写路径同样与当前批次计数刷新保持同一事务边界。
        batch_service.refresh_current_batch_counts(
            conn, document_id, project_id=int(document["project_id"])
        )

        fresh = reference_repo.fetch_reference(conn, reference_id)
        result = fresh or {}
        result["confirmation"] = confirmation_state(result)
        return result

    return db.write_transaction(_write, db_path=db_path)


def _clean(value: str | None) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None
