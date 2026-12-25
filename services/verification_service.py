"""Crossref / OpenAlex 元数据核验（PDR 5.4 / 5.5）。

状态语义（页面必须区分）：
- ``matched`` 匹配成功：DOI 相同，或标题精确一致且有年份/作者佐证；
- ``needs_review`` 仅候选：有外部记录但证据不足（禁止仅凭标题相似判成功）；
- ``inconsistent`` 与外部记录冲突：冲突字段会明确展示，不覆盖用户数据；
- ``not_found`` 未找到记录：**不等于文献不存在**；
- ``unverified`` 待核验：尚未查询；
- ``query_failed`` 查询失败：网络/限流/超时/接口异常，不影响已有数据；
- ``insufficient_information`` 信息不足：没有 DOI 且标题缺失或过短，未发起查询。

匹配成功也不代表文献内容支持论点。
"""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

import config
from database import db
from integrations import build_client
from integrations.http_json import IntegrationError
from parsers.bibliography import extract_bibliographic_fields
from parsers.normalization import extract_doi
from repositories import document_repo, reference_repo, verification_repo

SOURCE_TYPES = ("live_api", "local_cache", "demo_data")

#: 内部查询类型 → 数据库 ``verification_records.query_kind`` 允许值。
_QUERY_KIND_TO_DB = {"doi": "doi_lookup", "bibliographic": "title_search"}

#: 外部失败原因码 → ``verification_records.query_status`` 允许值（如实区分，不写 not_found）。
_FAILURE_QUERY_STATUS = {
    "timeout": "timeout",
    "rate_limited": "rate_limited",
    "invalid_response": "invalid_response",
}

STATUS_LABELS = {
    "matched": "匹配成功",
    "needs_review": "仅候选记录",
    "inconsistent": "与外部记录冲突",
    "not_found": "未找到记录",
    "unverified": "待核验",
    "query_failed": "查询失败",
    "insufficient_information": "信息不足",
}

SOURCE_TYPE_LABELS = {
    "live_api": "实时接口",
    "local_cache": "本地缓存（非本次实时查询）",
    "demo_data": "预置演示数据",
}

_STATUS_PRIORITY = {"matched": 3, "inconsistent": 2, "needs_review": 1, "not_found": 0}

_WORD = re.compile(r"[\W_]+", re.UNICODE)
_NAME_SEPARATOR = re.compile(r"[,;，；、]| and ")
_NAME_TOKEN = re.compile(r"[\s.]+")


class VerificationError(RuntimeError):
    """核验前置条件不满足（可展示给用户）。"""


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _build_client(source_name: str):
    """默认客户端工厂；测试通过 monkeypatch 本函数注入假客户端。"""

    return build_client(source_name)


def normalize_title(value: str | None) -> str:
    if not value:
        return ""
    return _WORD.sub("", value).lower()


def _author_names(value: str | None) -> list[str]:
    if not value:
        return []
    return [part.strip() for part in _NAME_SEPARATOR.split(str(value)) if part.strip()]


def _name_matches(left: str, right: str) -> bool:
    """单个姓名比较：完全相同，或共享 ≥3 字符的拉丁姓名片段。

    阈值 3 是为了避免 "Li Si"/"Li Ming" 这类两位片段被误判为同一作者；
    Crossref 为“姓 名”、OpenAlex 为“名 姓”，因此不能只取首词。
    """

    if left.strip().lower() == right.strip().lower():
        return True
    left_tokens = {token for token in _NAME_TOKEN.split(left.lower()) if token}
    right_tokens = {token for token in _NAME_TOKEN.split(right.lower()) if token}
    return any(len(token) >= 3 for token in left_tokens & right_tokens)


def _author_relation(
    ref_value: str | None, cand_names: list[str]
) -> tuple[bool, bool]:
    """返回 (是否有作者交集, 是否明确冲突)；任一侧缺失时两者都为 False。"""

    ref_names = _author_names(ref_value)
    cand = [str(name).strip() for name in (cand_names or []) if str(name).strip()]
    if not ref_names or not cand:
        return False, False
    overlap = any(_name_matches(left, right) for left in ref_names for right in cand)
    return overlap, not overlap


def build_query(reference: dict) -> dict:
    """构造查询：优先 DOI，其次标题（必须有足够信息才发起查询）。"""

    doi = extract_doi(reference.get("doi")) or extract_doi(reference.get("raw_text"))
    inferred = extract_bibliographic_fields(reference.get("raw_text"))
    title = reference.get("title") or inferred.get("title")
    authors = reference.get("authors") or inferred.get("authors")
    year = reference.get("year") or inferred.get("year")

    if doi:
        kind, value = "doi", doi
    elif title and len(normalize_title(title)) >= 8:
        kind, value = "bibliographic", title
    else:
        return {
            "kind": None,
            "value": None,
            "doi": doi,
            "title": title,
            "authors": authors,
            "year": year,
            "insufficient": True,
        }
    return {
        "kind": kind,
        "value": value,
        "doi": doi,
        "title": title,
        "authors": authors,
        "year": year,
        "insufficient": False,
    }


def query_hash(query: dict, source_name: str, reference: dict) -> str:
    """查询标识：包含当前书目内容，内容变化后旧记录/缓存自动失配。

    不含来源名：同一内容在不同来源下的结果共享标识，便于跨来源聚合；
    缓存与历史仍按 ``source_name`` 分别读取。
    """

    payload = {
        "kind": query.get("kind"),
        "value": (query.get("value") or "").lower(),
        "title": (query.get("title") or "").strip().lower(),
        "authors": (query.get("authors") or "").strip().lower(),
        "year": query.get("year"),
        "doi": (query.get("doi") or "").lower(),
        "text": (reference.get("confirmed_text") or reference.get("raw_text") or "").strip(),
    }
    canonical = json.dumps(payload, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def decide(reference: dict, candidates: list[dict]) -> dict:
    """单源判定：严格遵守 PDR 12.1（作者/年份缺失不得判 matched，DOI 相同不等于字段无误）。

    - DOI 相同：仍须检查年份/作者/标题冲突，有冲突 → ``inconsistent`` 或 ``needs_review``；
    - 标题精确一致：必须同时有年份一致与作者交集才可 ``matched``；
    - DOI 不同但标题高度相似 → ``needs_review``（不得判 ``inconsistent``）；
    - 多候选结论不一致 → ``needs_review``。
    """

    ref_doi = extract_doi(reference.get("doi")) or extract_doi(reference.get("raw_text"))
    inferred = extract_bibliographic_fields(reference.get("raw_text"))
    ref_title = normalize_title(reference.get("title") or inferred.get("title"))
    ref_year = reference.get("year") or inferred.get("year")
    ref_author_value = reference.get("authors") or inferred.get("authors")

    if not candidates:
        return {
            "match_status": "not_found",
            "confidence": 0.0,
            "conflicts": [],
            "candidate": None,
        }

    evaluated: list[dict] = []
    for candidate in candidates:
        cand_doi = extract_doi(candidate.get("doi"))
        cand_title = normalize_title(candidate.get("title"))
        cand_year = candidate.get("year")
        cand_author_names = list(candidate.get("authors") or [])

        conflicts = []
        doi_equal = bool(ref_doi and cand_doi and ref_doi == cand_doi)
        doi_diff = bool(ref_doi and cand_doi and ref_doi != cand_doi)
        title_exact = bool(ref_title and cand_title and ref_title == cand_title)
        title_related = bool(
            title_exact
            or (
                ref_title
                and cand_title
                and (cand_title.startswith(ref_title) or ref_title.startswith(cand_title))
            )
        )
        title_similar = bool(
            ref_title
            and cand_title
            and not title_exact
            and _similarity(ref_title, cand_title) >= 0.9
        )
        year_equal = bool(
            ref_year and cand_year and int(ref_year) == int(cand_year)
        )
        year_conflict = bool(
            ref_year and cand_year and int(ref_year) != int(cand_year)
        )
        author_overlap, author_conflict = _author_relation(
            ref_author_value, cand_author_names
        )
        # PDR 12.1-4：任一侧作者缺失都没有正向身份证据，不得据此判定。
        author_present = bool(_author_names(ref_author_value)) and bool(
            [name for name in cand_author_names if str(name).strip()]
        )

        if doi_diff:
            conflicts.append({"field": "DOI", "local": ref_doi, "external": cand_doi})
        if year_conflict:
            conflicts.append(
                {"field": "年份", "local": str(ref_year), "external": str(cand_year)}
            )
        if author_conflict:
            conflicts.append(
                {
                    "field": "作者",
                    "local": ref_author_value or "",
                    "external": ", ".join(candidate.get("authors") or []),
                }
            )
        if ref_title and cand_title and not title_related:
            conflicts.append(
                {
                    "field": "标题",
                    "local": reference.get("title") or inferred.get("title") or "",
                    "external": candidate.get("title") or "",
                }
            )

        if doi_equal:
            if year_conflict:
                # 年份冲突要保留冲突信息并交人工复核，不得只凭 DOI 相同判冲突或匹配。
                status, confidence = "needs_review", 0.8
            elif author_conflict:
                status, confidence = "inconsistent", 0.8
            elif not author_present:
                # PDR 12.1-4：作者缺失不得 matched，DOI 相同也不例外。
                status, confidence = "needs_review", 0.7
            elif ref_title and cand_title and not title_related:
                status, confidence = "needs_review", 0.6
            elif ref_title and cand_title and not title_exact:
                # PDR 12.1-11：DOI 一致、主标题相符但副标题有差异 → needs_review。
                status, confidence = "needs_review", 0.6
            else:
                status, confidence = "matched", 0.95
        elif title_exact:
            if doi_diff:
                # PDR 12.1-7：DOI 冲突不得被标题/作者的强证据抵消。
                status, confidence = "needs_review", 0.6
            elif year_conflict:
                # 年份冲突保留冲突信息，交人工复核。
                status, confidence = "needs_review", 0.6
            elif author_conflict:
                # 仅在双方作者都可解析且明确 disjoint 时构成作者冲突。
                status, confidence = "inconsistent", 0.8
            elif year_equal and author_overlap:
                status, confidence = "matched", 0.9
            elif year_equal or author_overlap:
                status, confidence = "needs_review", 0.6
            else:
                # 作者与年份都缺失：不得判 matched。
                status, confidence = "needs_review", 0.55
        elif doi_diff:
            # PDR 12.1-7：双方 DOI 均存在且不同 → 一律人工复核，不判 inconsistent。
            status, confidence = "needs_review", 0.6
        elif title_similar and ref_year and year_equal:
            status, confidence = "needs_review", 0.5
        else:
            continue

        evaluated.append(
            {
                "match_status": status,
                "confidence": confidence,
                "conflicts": conflicts,
                "candidate": candidate,
            }
        )

    if not evaluated:
        return {
            "match_status": "needs_review",
            "confidence": 0.3,
            "conflicts": [],
            "candidate": candidates[0],
        }

    statuses = {item["match_status"] for item in evaluated}
    best = max(
        evaluated,
        key=lambda item: (_STATUS_PRIORITY[item["match_status"]], item["confidence"]),
    )
    if len(statuses) > 1:
        # PDR 12.1-8：多候选无法用字段规则区分 → needs_review。
        return {
            "match_status": "needs_review",
            "confidence": 0.5,
            "conflicts": best["conflicts"],
            "candidate": best["candidate"],
        }
    if best["match_status"] == "matched" and len(evaluated) > 1:
        titles = {normalize_title(item["candidate"].get("title")) for item in evaluated}
        if len(titles) > 1:
            return {
                "match_status": "needs_review",
                "confidence": 0.5,
                "conflicts": best["conflicts"],
                "candidate": best["candidate"],
            }
    return best


def _similarity(left: str, right: str) -> float:
    if not left or not right:
        return 0.0
    left_tokens = set(left)
    right_tokens = set(right)
    union = left_tokens | right_tokens
    if not union:
        return 0.0
    return len(left_tokens & right_tokens) / len(union)


def _slim_candidate(candidate: dict) -> dict:
    return {
        "source": candidate.get("source"),
        "title": candidate.get("title"),
        "authors": list(candidate.get("authors") or [])[:6],
        "year": candidate.get("year"),
        "venue": candidate.get("venue"),
        "doi": candidate.get("doi"),
        "url": candidate.get("url"),
        "type": candidate.get("type"),
    }


def _db_query_kind(kind: str | None) -> str:
    return _QUERY_KIND_TO_DB.get(kind or "", "title_search")


def _read_cache(
    *, source_name: str, query: dict, qhash: str, db_path: Path | str | None
) -> dict | None:
    """读取 TTL 内的真实成功缓存；只在实时接口失败时作为回退使用。"""

    since = (
        datetime.now(timezone.utc) - timedelta(seconds=config.VERIFY_CACHE_TTL_S)
    ).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    return db.read_transaction(
        lambda conn: verification_repo.find_cached_success(
            conn,
            source_name=source_name,
            query_kind=_db_query_kind(query["kind"]),
            query_hash=qhash,
            since=since,
        ),
        db_path=db_path,
    )


def verify_reference(
    reference_id: int,
    *,
    source_name: str = "Crossref",
    actor_role: str = "student",
    client=None,
    batch_id: int | None = None,
    db_path: Path | str | None = None,
) -> dict:
    """执行一次核验；外部失败不改动已有结论，也不阻断其他流程。

    ``batch_id`` 为 None 时按“单条核验懒开批”处理：能复用当前批次就复用，
    否则为**当前文档版本**开新一轮；非当前文档版本的文献不进入任何批次。
    本函数不创建报告快照，报告生成路径也不会调用它。
    """

    config.assert_mutation_allowed("外部元数据核验")
    if not config.VERIFY_ENABLED:
        raise VerificationError("外部核验已关闭（config.VERIFY_ENABLED=False）")

    reference = db.read_transaction(
        lambda conn: reference_repo.fetch_reference(conn, reference_id), db_path=db_path
    )
    if reference is None or reference.get("deleted_at") is not None:
        raise VerificationError("文献不存在或已删除")

    batch_id = batch_id or _resolve_batch_id(reference, actor_role=actor_role, db_path=db_path)

    query = build_query(reference)
    if query["insufficient"]:
        return {
            "status": "insufficient_information",
            "status_label": STATUS_LABELS["insufficient_information"],
            "source_name": source_name,
            "batch_id": batch_id,
            "reason": "缺少 DOI，且未能识别出足够长的标题；可先编辑标题/作者或补充 DOI",
            "reference_id": reference_id,
            "candidates": [],
            "conflicts": [],
            # applied 语义：本次核验是否把结论写入当前状态；信息不足未产生结论，故为 None。
            "applied": None,
        }

    qhash = query_hash(query, source_name, reference)
    now = _utc_now()

    # PDR 5.5：优先请求实时 API；只有实时失败时才回退到此前保存的真实缓存。
    db.assert_no_external_io("metadata_verification")
    client = client or _build_client(source_name)
    try:
        candidates = client.lookup(query)
    except IntegrationError as exc:
        record_id = _persist_failure(
            reference_id=reference_id,
            source_name=source_name,
            query=query,
            qhash=qhash,
            code=exc.code,
            message=exc.message,
            http_status=exc.http_status,
            latency_ms=getattr(exc, "latency_ms", None),
            query_time=now,
            batch_id=batch_id,
            db_path=db_path,
        )
        cached = _read_cache(source_name=source_name, query=query, qhash=qhash, db_path=db_path)
        if cached is None:
            return {
                "status": "query_failed",
                "status_label": STATUS_LABELS["query_failed"],
                "source_name": source_name,
                "batch_id": batch_id,
                "reason": exc.message,
                "error_code": exc.code,
                "query_status": _FAILURE_QUERY_STATUS.get(exc.code, "error"),
                "http_status": exc.http_status,
                "reference_id": reference_id,
                "record_id": record_id,
                "candidates": [],
                "conflicts": [],
                # applied 语义：查询失败未产生结论，故为 None（与 insufficient_information 一致）。
                "applied": None,
            }
        fallback_candidates = cached.get("candidates") or []
        result = _persist_result(
            reference=reference,
            source_name=source_name,
            query=query,
            qhash=qhash,
            candidates=fallback_candidates,
            decision=decide(reference, fallback_candidates),
            source_type="local_cache",
            http_status=cached.get("http_status"),
            # 缓存回退不是本次实时请求，不写 0，避免被误读为“0 毫秒响应”。
            latency_ms=None,
            query_time=cached.get("query_time") or now,
            db_path=db_path,
            expected_updated_at=reference.get("updated_at"),
            batch_id=batch_id,
        )
        result["error_record_id"] = record_id
        result["fallback_reason"] = exc.message
        result["fallback_error_code"] = exc.code
        return result

    slim = [_slim_candidate(item) for item in candidates[: config.VERIFY_MAX_CANDIDATES]]
    decision = decide(reference, slim)
    return _persist_result(
        reference=reference,
        source_name=source_name,
        query=query,
        qhash=qhash,
        candidates=slim,
        decision=decision,
        source_type="live_api",
        http_status=getattr(client, "last_http_status", 200),
        latency_ms=getattr(client, "last_latency_ms", None),
        query_time=now,
        db_path=db_path,
        expected_updated_at=reference.get("updated_at"),
        batch_id=batch_id,
    )


def _resolve_batch_id(
    reference: dict, *, actor_role: str, db_path: Path | str | None
) -> int | None:
    """单条核验的懒开批：只对**当前文档版本**的文献开批，否则返回 None。

    可复用的当前批次仅限 ``running`` / ``partial`` / ``pending``；已 ``completed`` /
    ``failed`` 的当前批次作为历史事实保留，不因单条核验被改写。
    """

    from services import batch_service  # 延迟导入，避免与 batch_service 循环依赖

    document_id = reference.get("document_id")
    project_id = reference.get("project_id")
    if document_id is None or project_id is None:
        return None

    def _read(conn: sqlite3.Connection) -> tuple[str, int | None]:
        current = verification_repo.fetch_current_batches(conn, int(document_id))
        valid = [item for item in current if int(item["project_id"]) == int(project_id)]
        if len(valid) == 1 and valid[0]["batch_status"] in {"running", "partial", "pending"}:
            return "batch", int(valid[0]["id"])
        document = document_repo.fetch_current_document(conn, int(project_id))
        if document is not None and int(document["id"]) == int(document_id):
            return "open", None
        return "none", None

    kind, batch_id = db.read_transaction(_read, db_path=db_path)
    if kind == "batch":
        return batch_id
    if kind == "open":
        opened = batch_service.start_batch(
            int(project_id), actor_role=actor_role, db_path=db_path
        )
        return int(opened["id"])
    return None


def _persist_result(
    *,
    reference: dict,
    source_name: str,
    query: dict,
    qhash: str,
    candidates: list[dict],
    decision: dict,
    source_type: str,
    http_status: int | None,
    latency_ms: int | None,
    query_time: str,
    db_path: Path | str | None,
    expected_updated_at: str | None = None,
    batch_id: int | None = None,
) -> dict:
    now = _utc_now()

    def _write(conn: sqlite3.Connection) -> dict:
        # 迟到响应保护：核验发起后若文献已被编辑，结论不得写入当前状态，
        # 但本次查询记录仍保留（query_hash 已绑定查询时的内容）。
        current = reference_repo.fetch_reference(conn, reference["id"])
        applied = bool(
            current
            and current.get("deleted_at") is None
            and (
                expected_updated_at is None
                or current.get("updated_at") == expected_updated_at
            )
        )
        record_id = verification_repo.insert_record(
            conn,
            reference_id=reference["id"],
            query_hash=qhash,
            query_kind=_db_query_kind(query["kind"]),
            query_value=str(query["value"]),
            source_name=source_name,
            source_type=source_type,
            query_time=query_time,
            query_status="success",
            match_status=decision.get("match_status"),
            http_status=http_status,
            latency_ms=latency_ms,
            candidates=candidates,
            error_code=None,
            error_message=None,
            created_at=now,
            batch_id=batch_id,
        )
        aggregate = _aggregate_status(conn, reference, qhash, now)
        conflict_payload = {
            "conflicts": decision.get("conflicts") or [],
            "candidate": _slim_candidate(decision["candidate"])
            if decision.get("candidate")
            else None,
        }
        if aggregate.get("source_conflict"):
            # PDR 12.1-9：跨来源结论冲突 → needs_review，冲突来源必须可见。
            conflict_payload["source_conflict"] = aggregate["source_conflict"]
        if applied:
            reference_repo.update_verification(
                conn,
                reference["id"],
                match_status=aggregate["match_status"],
                confidence=aggregate["confidence"],
                diff_json=json.dumps(conflict_payload, ensure_ascii=False),
                source_type=source_type,
                source_name=aggregate["source_name"],
                query_time=query_time,
                updated_at=now,
                expected_updated_at=expected_updated_at,
            )
        if batch_id is not None and reference.get("document_id") is not None:
            # 计数刷新与记录写入同一事务，避免“记录已提交、计数未刷新”的半状态。
            from services import batch_service  # 延迟导入，避免循环依赖

            batch_service.refresh_current_batch_counts(
                conn,
                int(reference["document_id"]),
                project_id=reference.get("project_id"),
            )
        return {
            "record_id": record_id,
            "aggregate": aggregate,
            "conflict_payload": conflict_payload,
            "applied": applied,
        }

    written = db.write_transaction(_write, db_path=db_path)
    applied = written["applied"]
    if not applied:
        return {
            "status": None,
            "status_label": "内容已变更，本次结果未写入当前状态",
            "applied": False,
            "source_name": source_name,
            "source_type": source_type,
            "source_type_label": SOURCE_TYPE_LABELS.get(source_type, source_type),
            "query_time": query_time,
            "query_kind": query["kind"],
            "query_value": query["value"],
            "reference_id": reference["id"],
            "record_id": written["record_id"],
            "batch_id": batch_id,
            "candidates": candidates,
            "conflicts": written["conflict_payload"]["conflicts"],
            "source_conflict": [],
            "confidence": None,
            "cached": source_type == "local_cache",
        }
    aggregate = written["aggregate"]
    conflict_payload = written["conflict_payload"]
    return {
        "status": aggregate["match_status"],
        "status_label": STATUS_LABELS.get(aggregate["match_status"], aggregate["match_status"]),
        "applied": True,
        "source_name": aggregate["source_name"],
        "source_type": source_type,
        "source_type_label": SOURCE_TYPE_LABELS.get(source_type, source_type),
        "query_time": query_time,
        "query_kind": query["kind"],
        "query_value": query["value"],
        "reference_id": reference["id"],
        "record_id": written["record_id"],
        "batch_id": batch_id,
        "candidates": candidates,
        "conflicts": conflict_payload["conflicts"],
        "source_conflict": conflict_payload.get("source_conflict") or [],
        "confidence": aggregate["confidence"],
        "cached": source_type == "local_cache",
    }


def _aggregate_status(
    conn: sqlite3.Connection, reference: dict, qhash: str, now: str
) -> dict:
    """跨来源聚合最近一次成功结果（不把候选升级为确认）。"""

    rows = conn.execute(
        """SELECT source_name, source_type, query_time, candidates_json
             FROM "verification_records"
            WHERE reference_id = ? AND query_hash = ? AND query_status = 'success'
            ORDER BY id DESC""",
        (reference["id"], qhash),
    ).fetchall()
    latest_per_source: dict[str, dict] = {}
    for source_name, source_type, query_time, candidates_json in rows:
        if source_name in latest_per_source:
            continue
        latest_per_source[source_name] = {
            "source_type": source_type,
            "query_time": query_time,
            "candidates": json.loads(candidates_json or "[]"),
        }
    if not latest_per_source:
        return {"match_status": "unverified", "confidence": None, "source_name": None}

    best = None
    per_source: dict[str, str] = {}
    for source_name, item in latest_per_source.items():
        result = decide(reference, item["candidates"])
        item["result"] = result
        per_source[source_name] = result["match_status"]
        if best is None or _STATUS_PRIORITY[result["match_status"]] > _STATUS_PRIORITY[
            best[1]["result"]["match_status"]
        ]:
            best = (source_name, item)
    assert best is not None
    source_name, item = best

    if len(set(per_source.values())) > 1:
        # PDR 12.1-9 / 12.3：来源结论冲突 → needs_review（不得静默取优）。
        return {
            "match_status": "needs_review",
            "confidence": 0.5,
            "source_name": source_name,
            "source_type": item["source_type"],
            "query_time": item["query_time"],
            "source_conflict": [
                {"source": name, "status": status}
                for name, status in sorted(per_source.items())
            ],
        }
    return {
        "match_status": item["result"]["match_status"],
        "confidence": item["result"]["confidence"],
        "source_name": source_name,
        "source_type": item["source_type"],
        "query_time": item["query_time"],
    }


def _persist_failure(
    *,
    reference_id: int,
    source_name: str,
    query: dict,
    qhash: str,
    code: str,
    message: str,
    http_status: int | None,
    latency_ms: int | None,
    query_time: str,
    db_path: Path | str | None,
    batch_id: int | None = None,
) -> int:
    """失败只追加记录，不改动 references 上已有的核验结论。

    ``query_status`` 按外部错误码如实区分（``timeout`` / ``rate_limited`` /
    ``invalid_response``，其余为 ``error``）；``match_status`` 恒为 NULL，
    因此失败不会被写成 ``not_found``。
    """

    now = _utc_now()

    def _write(conn: sqlite3.Connection) -> int:
        record_id = verification_repo.insert_record(
            conn,
            reference_id=reference_id,
            query_hash=qhash,
            query_kind=_db_query_kind(query["kind"]),
            query_value=str(query.get("value") or ""),
            source_name=source_name,
            source_type="live_api",
            query_time=query_time,
            query_status=_FAILURE_QUERY_STATUS.get(code, "error"),
            match_status=None,
            http_status=http_status,
            latency_ms=latency_ms,
            candidates=[],
            error_code=code,
            error_message=message,
            created_at=now,
            batch_id=batch_id,
        )
        if batch_id is not None:
            from services import batch_service  # 延迟导入，避免循环依赖

            reference = reference_repo.fetch_reference(conn, reference_id)
            if reference is not None and reference.get("document_id") is not None:
                batch_service.refresh_current_batch_counts(
                    conn,
                    int(reference["document_id"]),
                    project_id=reference.get("project_id"),
                )
        return record_id

    return db.write_transaction(_write, db_path=db_path)


def verification_states(
    document_id: int, *, db_path: Path | str | None = None
) -> dict[int, dict]:
    """每个文献的核验展示状态；区分“当前内容对应结果”与“历史结果”。"""

    def _read(conn: sqlite3.Connection) -> dict[int, dict]:
        document = document_repo.fetch_document(conn, document_id)
        if document is None:
            return {}
        states: dict[int, dict] = {}
        for reference in reference_repo.fetch_active(conn, document_id):
            records = verification_repo.fetch_records(conn, reference["id"])
            query = build_query(reference)
            for record in records:
                # 每个来源的查询标识不同：内容修改后旧记录自动判为“历史结果”。
                record["is_current"] = bool(
                    not query["insufficient"]
                    and record["query_hash"]
                    == query_hash(query, record["source_name"], reference)
                )
            success_records = [
                r for r in records if r["query_status"] == "success" and r["is_current"]
            ]
            # 展示的候选要与聚合出的结论同源（references.source_name 为胜出来源）。
            latest_success = next(
                (r for r in success_records if r["source_name"] == reference.get("source_name")),
                success_records[0] if success_records else None,
            )
            latest_failure = next(
                (r for r in records if r["query_status"] != "success" and r["is_current"]),
                None,
            )
            display_status = _display_status(reference, query, latest_success, latest_failure)
            diff = {}
            if reference.get("diff_json"):
                try:
                    diff = json.loads(reference["diff_json"]) or {}
                except (TypeError, ValueError):
                    diff = {}
            states[reference["id"]] = {
                "status": display_status,
                "status_label": STATUS_LABELS.get(display_status, display_status),
                "latest_success": latest_success,
                "latest_failure": latest_failure,
                "records": records,
                "query": query,
                "conflicts": diff.get("conflicts") or [],
                "source_conflict": diff.get("source_conflict") or [],
                "source_type_label": SOURCE_TYPE_LABELS.get(
                    (latest_success or {}).get("source_type", ""), None
                ),
            }
        return states

    return db.read_transaction(_read, db_path=db_path)


def _display_status(
    reference: dict, query: dict, latest_success: dict | None, latest_failure: dict | None
) -> str:
    if query["insufficient"] and latest_success is None:
        return "insufficient_information"
    if latest_success is not None:
        return reference.get("match_status") or "unverified"
    if latest_failure is not None:
        return "query_failed"
    return reference.get("match_status") or "unverified"


def display_status(
    reference: dict, query: dict, latest_success: dict | None, latest_failure: dict | None
) -> str:
    """公开的纯函数别名：供报告服务在**同一读事务内**复用相同展示口径。

    行为与 ``_display_status`` 完全一致，仅改变可见性；不得在此增加分支，
    否则报告与页面会出现两套状态口径。
    """

    return _display_status(reference, query, latest_success, latest_failure)
