"""Finding 生成与幂等（0.4 Phase 1）。

职责边界（必须保留）：
- 本模块只负责 Finding 的**身份、生成、查询与幂等**，不实现「扫描正文识别
  ``dangling_citation`` / ``uncited_reference`` / ``no_citation_marker``」的检测
  规则——那是后续 detection 层的职责。
- 系统问题（DOCX 解析失败、核验 API 超时/限流/无效响应）**不得**经本模块生成
  Finding；它们走 ``documents.parse_status`` / ``verification_records.query_status``
  等自身错误字段，不伪装成学生学术问题。
- ``reviews`` 是事实源、``findings.status`` 是投影（PDR 13.3）。本模块在 Phase 1
  只创建 ``status='open'`` 的 Finding；状态推进由后续 ``review_service`` 负责。
- Finding 只针对三种 ``signal_type`` 的有限审查规则，不扩展为自动学术不端判定。
"""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import unicodedata
from pathlib import Path

from database import db
from repositories import document_repo, finding_repo

FINDING_TYPES = frozenset({"citation_structure", "evidence_gap"})
SIGNAL_TYPES = frozenset({"dangling_citation", "uncited_reference", "no_citation_marker"})
DETECTION_SOURCES = frozenset({"rule_baseline", "llm", "manual"})

#: 无正文段落定位的哨兵值（PDR 8.6 要求 ``paragraph_index`` NOT NULL）。
#: 仅 ``uncited_reference`` 允许使用；展示层必须渲染为「参考文献条目」。
NO_PARAGRAPH_INDEX = -1

_WHITESPACE = re.compile(r"\s+")

#: 去重身份的字段分隔符（U+001F），避免文本拼接产生歧义。
_IDENTITY_SEPARATOR = "\x1f"


class FindingError(ValueError):
    """Finding 生成/查询的输入或状态错误（可直接展示）。"""


class DocumentNotFoundError(FindingError):
    """归属文档不存在。"""


class ProjectMismatchError(FindingError):
    """project_id 与 document 所属 project 不一致。"""


def normalize_quote(text: str) -> str:
    """``quote_hash`` 的确定性归一化（ADR-021 D-03）。

    NFC → 换行替换为空格 → 连续空白折叠为单空格 → trim。不使用 NFKC（避免
    ①→1 等有义字符变化），不做标点映射、不做 DOI 归一化。
    """

    value = unicodedata.normalize("NFC", text or "")
    value = value.replace("\r\n", "\n").replace("\r", "\n").replace("\n", " ")
    value = _WHITESPACE.sub(" ", value).strip()
    return value


def compute_quote_hash(quote: str, *, identity: str | None = None) -> str:
    """``quote_hash = "sha256:" + hex(sha256(归一化文本[ + SEP + identity]))``。

    仅用于身份/去重/内容定位，不描述为防篡改证明。

    ``identity`` 用于「原文相同但业务身份不同」的无正文定位类 Finding
    （``uncited_reference`` 按 ``reference_id`` 区分）：PDR 8.6 把 ``quote_hash``
    定义为去重键，因此把稳定身份并入键是口径内的扩展；未传 ``identity`` 时
    与 0.4 Phase 1 完全一致（向后兼容，历史行不受影响）。
    """

    payload = normalize_quote(quote)
    if identity:
        payload = f"{payload}{_IDENTITY_SEPARATOR}{identity}"
    return "sha256:" + hashlib.sha256(payload.encode("utf-8")).hexdigest()


def location_label(finding: dict) -> str:
    """展示用定位文案：``paragraph_index = -1`` 必须显示为「参考文献条目」。"""

    if finding.get("paragraph_index") == NO_PARAGRAPH_INDEX:
        return "参考文献条目"
    return f"第 {finding.get('paragraph_index')} 段"


def _dump_json(value) -> str | None:
    if value is None:
        return None
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def create_finding(
    *,
    project_id: int,
    document_id: int,
    finding_type: str,
    signal_type: str,
    paragraph_index: int,
    quote: str,
    trigger_reason: str,
    detection_source: str = "rule_baseline",
    reason_code: str | None = None,
    section_title: str | None = None,
    char_start: int | None = None,
    char_end: int | None = None,
    locations: list | None = None,
    ref_snapshots: list | None = None,
    snapshot_incomplete: bool = False,
    llm_confidence: float | None = None,
    student_flag: str | None = None,
    dedup_identity: str | None = None,
    db_path: Path | str | None = None,
) -> dict:
    """幂等创建 Finding；返回 ``{"finding": {...}, "created": bool}``。

    幂等键 = ``(project_id, document_id, paragraph_index, signal_type, quote_hash)``。
    同一文档版本重复分析返回既有 Finding（``created=False``），不重复插入、不覆盖。

    ``dedup_identity``：并入 ``quote_hash`` 的稳定业务身份（如
    ``"reference_id:12"``），使「原文逐字相同但属于不同参考文献」的
    ``uncited_reference`` 各自独立。
    """

    if finding_type not in FINDING_TYPES:
        raise FindingError(f"finding_type 必须是 {sorted(FINDING_TYPES)} 之一")
    if signal_type not in SIGNAL_TYPES:
        raise FindingError(f"signal_type 必须是 {sorted(SIGNAL_TYPES)} 之一")
    if detection_source not in DETECTION_SOURCES:
        raise FindingError(f"detection_source 必须是 {sorted(DETECTION_SOURCES)} 之一")
    if student_flag is not None and student_flag != "misreport":
        raise FindingError("student_flag 仅允许 None 或 'misreport'")
    if not isinstance(paragraph_index, int):
        raise FindingError("paragraph_index 必须是整数")
    if paragraph_index == NO_PARAGRAPH_INDEX:
        if signal_type != "uncited_reference":
            raise FindingError(
                "paragraph_index = -1 仅允许用于 uncited_reference（无正文段落定位）"
            )
    elif paragraph_index < 0:
        raise FindingError("paragraph_index 必须是非负整数，或 uncited_reference 的 -1")
    if not (quote or "").strip():
        raise FindingError("quote 不能为空")

    quote_hash = compute_quote_hash(quote, identity=dedup_identity)

    def _run(conn: sqlite3.Connection) -> dict:
        document = document_repo.fetch_document(conn, document_id)
        if document is None:
            raise DocumentNotFoundError(f"文档不存在：{document_id}")
        if document["project_id"] != project_id:
            raise ProjectMismatchError(
                f"document {document_id} 属于 project {document['project_id']}，"
                f"与 project_id {project_id} 不一致"
            )

        existing = finding_repo.fetch_by_key(
            conn, project_id, document_id, paragraph_index, signal_type, quote_hash
        )
        if existing is not None:
            return {"finding": existing, "created": False}

        try:
            finding_id = finding_repo.insert_finding(
                conn,
                project_id=project_id,
                document_id=document_id,
                finding_type=finding_type,
                signal_type=signal_type,
                reason_code=reason_code,
                section_title=section_title,
                paragraph_index=paragraph_index,
                char_start=char_start,
                char_end=char_end,
                quote=quote,
                locations_json=_dump_json(locations),
                ref_snapshots_json=_dump_json(ref_snapshots) or "[]",
                snapshot_incomplete=1 if snapshot_incomplete else 0,
                trigger_reason=trigger_reason,
                detection_source=detection_source,
                llm_confidence=llm_confidence,
                student_flag=student_flag,
                quote_hash=quote_hash,
            )
        except sqlite3.IntegrityError:
            # 并发兜底：同键已被并发事务写入，回读既有行（幂等），不覆盖。
            existing = finding_repo.fetch_by_key(
                conn, project_id, document_id, paragraph_index, signal_type, quote_hash
            )
            if existing is not None:
                return {"finding": existing, "created": False}
            raise

        finding = finding_repo.fetch_finding(conn, finding_id)
        return {"finding": finding, "created": True}

    return db.write_transaction(_run, db_path=db_path)


def get_finding(finding_id: int, *, db_path: Path | str | None = None) -> dict | None:
    def _run(conn: sqlite3.Connection) -> dict | None:
        return finding_repo.fetch_finding(conn, finding_id)

    return db.read_transaction(_run, db_path=db_path)


def list_findings(
    project_id: int,
    document_id: int | None = None,
    *,
    db_path: Path | str | None = None,
) -> list[dict]:
    def _run(conn: sqlite3.Connection) -> list[dict]:
        return finding_repo.list_findings(conn, project_id, document_id)

    return db.read_transaction(_run, db_path=db_path)
