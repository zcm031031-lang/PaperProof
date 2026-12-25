"""固定自包含 HTML 证据报告（Phase 3，ADR-024 / PDR 8.11、12.5、12.6）。

固定语义（必须保留）：
- 报告是**生成时刻的固定快照**：打开历史报告只读原文件，不按当前
  ``references`` / ``findings`` / ``reviews`` 重新拼装。
- 一致性读：``collect_report_data`` 只用**一个**读事务取数，并以
  ``review_event_watermark = MAX(reviews.id)`` 为截止标识；水位之后的回应与
  附件不进入本次快照。
- 发布顺序固定：取数 → 门禁 → 渲染 → 写 ``.tmp`` → flush+fsync → 校验 →
  确认目标不存在后 ``os.replace`` → 重读算 sha256 → 校验通过才 INSERT。
  绝不允许出现「库里有记录、盘上没有文件」。
- 文件写入与数据库事务不具天然原子性：INSERT 失败时必须尽力删除本次落定
  文件，删除失败要留下可诊断错误（含相对路径），不得静默。
- ``report_snapshots.sha256`` 只存**整个 HTML 文件字节**的摘要；
  ``document_version`` 只存 ``documents.sha256``（64 位十六进制内容标识），
  **绝不写 v1/v2 这类版本号**。
- 历史读取发现文件缺失 / 哈希不符 / 路径非法时，明确提示「快照异常，非原报告」，
  不自动删除、不重建、不改历史记录。

边界（写入报告正文，不得省略）：
- SHA-256 只作完整性辅助校验，不声称防篡改、可信时间戳或作者身份证明。
- ``not_found`` 是成功查询结果，**不等于**文献不存在；
  ``needs_review`` 必须如实列出，不得显示为匹配成功。
- 零条 Finding 不构成「教师已逐项复核」。
- 检测只覆盖方括号 / 上标数字引用，不判断引用是否支持观点、是否读过文献。

G1 三档（PDR Addendum 04）：
- 档 A 覆盖充分 → 通过；档 B 有缺口但缺口已枚举 → 允许终版，但必须履行五条展示义务
  （首部固定警示、逐条列出缺口、摘要标 ``limited_coverage``、零 Finding 时写明
  「零条提示不等于已复核且未覆盖区域提示可能缺失」、全文禁止「全文已扫描/全文覆盖」表述）；
- 档 C 一律草稿。
- ``declared`` 只是**存在性**标记，任何代码路径都不得由 ``declared=true`` 推出
  「覆盖充分」或「检查完整」。
"""

from __future__ import annotations

import hashlib
import html
import json
import logging
import os
import re
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path

import config
from database import db
from repositories import (
    document_repo,
    finding_repo,
    reference_repo,
    report_repo,
    verification_repo,
)
from services import confirmation_service, reference_edit_service, verification_service

logger = logging.getLogger(__name__)

#: 单字段超过该长度时给出「已完整保留、未截断」告警（A6）。
MAX_INLINE_TEXT = 4000

#: ``documents.sha256`` 的形状：64 位小写十六进制。
_DOCUMENT_SHA256 = re.compile(r"^[0-9a-f]{64}$")

#: ``snapshot_path`` 白名单：``{project_id}/{32 位小写十六进制}.html``。
_SNAPSHOT_PATH = re.compile(r"^([1-9][0-9]*)/([0-9a-f]{32})\.html$")

SNAPSHOT_STATUS_OK = "ok"
SNAPSHOT_STATUS_FILE_MISSING = "file_missing"
SNAPSHOT_STATUS_HASH_MISMATCH = "hash_mismatch"
SNAPSHOT_STATUS_INVALID_PATH = "invalid_path"
SNAPSHOT_STATUS_UNREADABLE = "unreadable"
SNAPSHOT_STATUS_ORPHAN_FILE = "orphan_file"
#: 快照与当前文档版本无关联（历史版本快照）：门禁结论不得当作当前结论。
SNAPSHOT_STATUS_NOT_CURRENT_VERSION = "not_current_document_version"

SNAPSHOT_STATUS_LABELS = {
    SNAPSHOT_STATUS_OK: "正常（文件与记录一致）",
    SNAPSHOT_STATUS_FILE_MISSING: "有记录无文件",
    SNAPSHOT_STATUS_HASH_MISMATCH: "哈希不符",
    SNAPSHOT_STATUS_INVALID_PATH: "路径非法",
    SNAPSHOT_STATUS_UNREADABLE: "文件不可读",
    SNAPSHOT_STATUS_ORPHAN_FILE: "有文件无记录",
    SNAPSHOT_STATUS_NOT_CURRENT_VERSION: "该快照不属于当前文档版本",
}

REPORT_STATUS_LABELS = {
    "final": "终版（final）",
    "draft": "草稿（draft）",
}

CONCLUSION_LABELS = {
    "cleared": "该条已清除（教师确认，仅针对该条 Finding）",
    "confirmed": "该条问题成立（教师确认，仅针对该条 Finding）",
    "need_more": "需要补充说明（仅针对该条 Finding）",
}

FINDING_STATUS_LABELS = {
    "open": "待学生说明",
    "student_submitted": "已提交，待教师复核",
    "awaiting_supplement": "教师要求补充说明",
    "closed_cleared": "已关闭（该条已清除，教师确认）",
    "closed_confirmed": "已关闭（该条问题成立，教师确认）",
}

#: 报告生成状态（终版/草稿）的准确含义（必须醒目写出，不能只给标签）。
REPORT_FINAL_MEANING_TEXT = (
    "终版（final）只表示 G1–G7 七条门禁全部通过；"
    "不等于全部文献已确认匹配，不等于没有遗留事项，"
    "更不等于学校或任何机构的审核结论。"
)

REPORT_DRAFT_MEANING_TEXT = (
    "草稿（draft）表示至少一条门禁未通过，不得当作终版使用；"
    "草稿同样不代表学校或任何机构的审核结论。"
)

#: 零 Finding 的固定表述：不得写成“论文没有问题”这类结论。
ZERO_FINDINGS_TEXT = "本次未产生提示，不等于已复核，也不等于文献正确。"

#: 零文献的固定表述：不得写成覆盖完整或全部已核验。
ZERO_REFERENCES_TEXT = "有效参考文献 0 条，未执行任何核验。"

#: 零有效文献三种成因的独立原因码（不得混为一谈）。
ZERO_REF_REASON_TRUE_ZERO = "zero_references"
ZERO_REF_REASON_PARSE_FAILED = "zero_references_parse_failed"
ZERO_REF_REASON_INCOMPLETE_COVERAGE = "zero_references_coverage_incomplete"


def classify_zero_references(document: dict | None, coverage) -> dict:
    """区分零有效文献的三种成因，返回独立原因码与文案。

    - 真实零文献：``parse_status='success'`` 且覆盖声明充分，确实无文献条目；
    - 解析失败：``parse_status`` 非 success/partial（failed/pending/未知），
      文献列表不可信，不得表述为“文档没有参考文献”；
    - 解析覆盖不完整：partial、内容截断、章节覆盖不足、未检出参考文献章节等，
      文献列表可能缺失，同样不得表述为“文档没有参考文献”。
    """

    parse_status = (document or {}).get("parse_status")
    if parse_status not in {"success", "partial"}:
        return {
            "code": ZERO_REF_REASON_PARSE_FAILED,
            "cause": "parse_failed",
            "detail": (
                f"{ZERO_REFERENCES_TEXT}解析未成功（parse_status={parse_status!r}），"
                "文献列表不可信，不能据此判定文献情况"
            ),
        }

    coverage_dict = coverage if isinstance(coverage, dict) else {}
    issues = (
        coverage_dict.get("issues")
        if isinstance(coverage_dict.get("issues"), list)
        else []
    )
    issue_codes = {
        item.get("code")
        for item in issues
        if isinstance(item, dict) and item.get("code")
    }
    flags: list[str] = []
    if parse_status == "partial":
        flags.append("parse_status=partial")
    if not isinstance(coverage, dict) or not coverage:
        flags.append("覆盖声明缺失")
    if coverage_dict.get("content_truncated") is not False:
        if coverage_dict.get("content_truncated") is True:
            flags.append("content_truncated=true")
        elif coverage:
            flags.append("content_truncated 未声明为 false")
    if coverage_dict.get("section_coverage_sufficient") is not True:
        if coverage_dict.get("section_coverage_sufficient") is False:
            flags.append("section_coverage_sufficient=false")
        elif coverage:
            flags.append("section_coverage_sufficient 未声明为 true")
    if coverage_dict.get("reference_section_detected") is not True:
        if coverage_dict.get("reference_section_detected") is False:
            flags.append("reference_section_detected=false")
        elif coverage:
            flags.append("reference_section_detected 未声明为 true")
    for code in (
        "content_truncated",
        "reference_section_coverage_insufficient",
        "reference_section_not_found",
    ):
        if code in issue_codes:
            flags.append(f"issues.code={code}")
    if flags:
        return {
            "code": ZERO_REF_REASON_INCOMPLETE_COVERAGE,
            "cause": "coverage_incomplete",
            "detail": (
                f"{ZERO_REFERENCES_TEXT}解析覆盖不完整（{'、'.join(flags)}），"
                "文献列表可能缺失，不能据此判定文献情况"
            ),
        }
    return {
        "code": ZERO_REF_REASON_TRUE_ZERO,
        "cause": "true_zero",
        "detail": (
            f"{ZERO_REFERENCES_TEXT}解析状态 parse_status=success 且覆盖声明充分，"
            "确认文献条目为 0 条"
        ),
    }

#: B 线“不记内容指纹”的披露（与页面共用同一文案）。
B_LINE_NO_FINGERPRINT_DISCLOSURE = confirmation_service.NO_FINGERPRINT_DISCLOSURE

#: 教师确认单条 Finding 的范围限定。
TEACHER_FINDING_SCOPE_TEXT = (
    "教师对单条 Finding 的结论只表示这一条已由教师确认为已清除或已确认，"
    "不代表论文整体通过，也不构成任何机构的审核结论。"
)

MATCH_STATUS_ORDER = ("matched", "not_found", "inconsistent", "needs_review", "unverified")

#: 非实时来源（缓存/演示数据）属于需要披露的“回退”。
_SOURCE_FALLBACK_TYPES = {"local_cache", "demo_data"}

_WORKFLOW_STATUS_ORDER = (
    "open",
    "student_submitted",
    "awaiting_supplement",
    "closed_cleared",
    "closed_confirmed",
)

SIGNAL_LABELS = {
    "dangling_citation": "正文引用编号无法映射",
    "uncited_reference": "参考文献未被正文引用",
    "no_citation_marker": "结论性段落无引用标记",
}

BOUNDARY_TEXT = "\n".join(
    [
        "- 本报告是**生成时刻的固定快照**：内容固化在文件内，打开不读取最新数据库，"
        "后续新增回应或结论不会改变既有快照。",
        "- `sha256` 是整个 HTML 文件字节的摘要，仅用于完整性辅助校验，"
        "**不构成**防篡改证明、可信时间戳或作者身份证明。",
        "- 报告生成状态（终版/草稿）只表示门禁结论，**不等于**全部文献已确认匹配、"
        "**不等于**没有遗留事项，也不是学校或任何机构的审核结论。",
        "- `not_found`（未找到记录）是查询成功的结果，**不等于**文献不存在；"
        "`needs_review`（仅候选记录）不得当作匹配成功。",
        "- 零条审查提示（zero_findings）不等于「教师已逐项复核」，也不等于文献正确。",
        "- 教师对单条 Finding 的结论只针对该条 Finding，不代表论文整体通过。",
        f"- {B_LINE_NO_FINGERPRINT_DISCLOSURE}",
        "- 检测只覆盖方括号数字引用与上标数字引用，不判断引用是否支持观点、"
        "不判断是否读过文献，也不构成学术不端结论。",
    ]
)


class ReportError(RuntimeError):
    """报告生成或读取失败（可展示给用户）。"""


class ReportNotFoundError(ReportError, LookupError):
    """项目或报告快照不存在。"""


class SnapshotPathError(ReportError):
    """快照路径非法（越界、格式不符或指向报告根目录之外）。"""


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _load_json(value):
    if not value:
        return None
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return None


def _snapshot_key() -> str:
    """快照标识：写文件前由应用生成，独立于数据库主键。"""

    return uuid.uuid4().hex


def _reports_root(reports_dir: Path | str | None = None) -> Path:
    root = Path(reports_dir) if reports_dir is not None else Path(config.REPORTS_DIR)
    config.assert_storage_path_allowed(root, "报告存储")
    return root


def _resolve_snapshot_path(relative: str, root: Path | str | None = None) -> Path:
    """受控路径解析：白名单格式 + 解析后必须仍在报告根目录内。

    ``Path.resolve()`` 会展开符号链接，因此指向根目录之外的链接会被
    ``root not in path.parents`` 拒绝（与 ``attachment_service`` 的范式一致）。
    """

    if not isinstance(relative, str) or not _SNAPSHOT_PATH.match(relative):
        raise SnapshotPathError(f"非法的快照路径：{relative!r}")
    base = _reports_root(root).resolve()
    path = (base / relative).resolve()
    if base not in path.parents:
        raise SnapshotPathError("快照路径越界，已拒绝访问")
    return path


# ---------------------------------------------------------------- 取数（单读事务）


def _reference_state(conn: sqlite3.Connection, reference: dict) -> dict:
    """单个文献的核验状态（与页面同一口径，全部为纯函数 + 传入连接）。"""

    records = verification_repo.fetch_records(conn, reference["id"])
    query = verification_service.build_query(reference)
    for record in records:
        record["is_current"] = bool(
            not query["insufficient"]
            and record["query_hash"]
            == verification_service.query_hash(query, record["source_name"], reference)
        )
    current_success = [
        record for record in records
        if record["query_status"] == "success" and record["is_current"]
    ]
    latest_success = next(
        (
            record
            for record in current_success
            if record["source_name"] == reference.get("source_name")
        ),
        current_success[0] if current_success else None,
    )
    latest_failure = next(
        (
            record
            for record in records
            if record["query_status"] != "success" and record["is_current"]
        ),
        None,
    )
    status = verification_service.display_status(
        reference, query, latest_success, latest_failure
    )
    diff = _load_json(reference.get("diff_json")) or {}
    slim_records = [
        {
            "id": record["id"],
            "source_name": record["source_name"],
            "source_type": record["source_type"],
            "query_status": record["query_status"],
            "match_status": record["match_status"],
            "query_time": record["query_time"],
            "http_status": record["http_status"],
            "is_current": record["is_current"],
            "candidate_count": record["candidate_count"],
            "error_code": record["error_code"],
            "error_message": record["error_message"],
        }
        for record in records
    ]
    return {
        "status": status,
        "status_label": verification_service.STATUS_LABELS.get(status, status),
        "query": query,
        "records": slim_records,
        "latest_success": latest_success,
        "latest_failure": latest_failure,
        "conflicts": diff.get("conflicts") or [],
        "source_conflict": diff.get("source_conflict") or [],
    }


def _collect(conn: sqlite3.Connection, project_id: int) -> dict:
    """单读事务取齐报告数据；作用域统一为**当前文档版本**。"""

    row = conn.execute(
        "SELECT id, title, is_demo FROM projects WHERE id = ?", (int(project_id),)
    ).fetchone()
    if row is None:
        raise ReportNotFoundError(f"项目不存在：{project_id}")
    project = {"id": int(row[0]), "title": row[1], "is_demo": bool(row[2])}

    watermark = report_repo.max_review_id(conn, project_id)
    document = document_repo.fetch_current_document(conn, project_id)
    result = {
        "project": project,
        "document": document,
        "watermark": watermark,
        "reviews": [],
        "attachments": [],
        "findings": [],
        "references": [],
        "references_state": {},
        "current_batches": [],
        "batch": None,
        "batch_facts": None,
        "confirmations": {},
        "coverage": None,
    }
    if document is None:
        return result

    findings = finding_repo.list_findings(conn, project_id, document["id"])
    # 作用域统一：回应只取当前文档版本 Finding 的事件，附件只取这些回应上的附件。
    # 旧版本回应仍在库中（不删除任何数据），但不进入当前报告。
    reviews = report_repo.list_reviews_by_findings(
        conn, [int(item["id"]) for item in findings], watermark
    )
    attachments = report_repo.list_attachments_by_reviews(
        conn, [int(item["id"]) for item in reviews]
    )
    attachments_by_review: dict[int, list[dict]] = {}
    for item in attachments:
        attachments_by_review.setdefault(int(item["review_id"]), []).append(item)
    events_by_finding: dict[int, list[dict]] = {}
    for event in reviews:
        event["attachments"] = attachments_by_review.get(int(event["id"]), [])
        events_by_finding.setdefault(int(event["finding_id"]), []).append(event)

    for finding in findings:
        events = events_by_finding.get(int(finding["id"]), [])
        finding["events"] = events
        finding["student_submissions"] = [
            event for event in events if event["action_type"] == "student_submission"
        ]
        finding["teacher_decisions"] = [
            event for event in events if event["action_type"] == "teacher_decision"
        ]
        finding["ref_snapshots"] = _load_json(finding.get("ref_snapshots_json")) or []

    references = reference_repo.fetch_active(conn, document["id"])
    for reference in references:
        reference["content_confirmation"] = _content_confirmation(reference)
    states = {
        int(reference["id"]): _reference_state(conn, reference)
        for reference in references
    }

    # G6：只认当前文档版本下 is_current=1 的批次；>1 条即批次数据完整性异常。
    current_batches = verification_repo.fetch_current_batches(conn, document["id"])
    batch = current_batches[0] if len(current_batches) == 1 else None
    batch_facts = None
    if batch is not None:
        from services import batch_service  # 延迟导入，避免服务层初始化顺序耦合

        batch_facts = batch_service.recompute_counts(conn, batch)

    result.update(
        {
            "findings": findings,
            "reviews": reviews,
            "attachments": attachments,
            "references": references,
            "references_state": states,
            "current_batches": current_batches,
            "batch": batch,
            "batch_facts": batch_facts,
            "confirmations": reference_repo.list_confirmations(conn, document["id"]),
            "coverage": _load_json(document.get("scan_coverage_json")),
        }
    )
    return result


def collect_report_data(
    project_id: int, *, db_path: Path | str | None = None
) -> dict:
    """单读事务取齐报告所需数据（水位、文档、文献、核验、Finding、事件、批次）。"""

    if not isinstance(project_id, int) or isinstance(project_id, bool):
        raise ValueError("project_id 必须为整数")

    return db.read_transaction(
        lambda conn: _collect(conn, project_id), db_path=db_path
    )


# ---------------------------------------------------------------- 门禁（G1–G7）


def _gate_item(code: str, name: str, passed: bool, detail: str) -> dict:
    return {"gate": code, "name": name, "passed": bool(passed), "detail": detail}


def _resolve_batch_failures(batch: dict | None) -> tuple[bool, str]:
    """兼容入口：旧口径（无批次即通过）。G6 已改为覆盖集合判定，见 ``_assess_g6``。"""

    if batch is None:
        return False, "无当前核验批次，无法判定覆盖集合（G6 不通过）"
    unresolved = int(batch.get("unresolved_failures") or 0)
    return unresolved == 0, f"当前批次 #{batch['id']}：unresolved_failures={unresolved}"


G1_SECOND_PATH_NOTE = (
    "G1 第二条路径（“学生已确认处理解析问题”）当前没有持久化事件数据源，未实现；"
    "一旦该事件存在，只能把“不通过”改述为“不通过（覆盖不足，已由学生确认处理，系统未验证）”，"
    "不改变草稿结论、不产生终版。不得用页面状态或备注冒充该事件。"
)

G1_BAND_A = "A"
G1_BAND_B = "B"
G1_BAND_C = "C"

G1_BAND_LABELS = {
    G1_BAND_A: "档 A（覆盖充分）",
    G1_BAND_B: "档 B（有缺口但已枚举）",
    G1_BAND_C: "档 C（覆盖不足）",
}

#: 覆盖声明中必须存在且为布尔的三键（PDR Addendum 04）。
_COVERAGE_BOOL_KEYS = (
    "section_coverage_sufficient",
    "content_truncated",
    "reference_section_detected",
)


def _is_plain_int(value) -> bool:
    """整数判定：显式排除 ``bool``（``True`` 是 ``int`` 子类，不能计入数值）。"""

    return isinstance(value, int) and not isinstance(value, bool)


def _g1_result(band: str, codes: list[str], detail: str, flags: dict) -> dict:
    return {
        "band": band,
        "passed": band in {G1_BAND_A, G1_BAND_B},
        "reason_codes": list(codes),
        "detail": detail,
        "coverage_flags": flags,
    }


def assess_g1(document: dict | None, coverage) -> dict:
    """G1 三档判定（纯函数，PDR Addendum 04）。

    七项合法性：顶层非空对象；``declared`` 严格布尔 true；三个布尔键存在且为布尔；
    ``paragraph_count`` 为 ≥1 整数且 ``scanned_paragraphs`` 在 0..paragraph_count；
    ``issues`` 为 list。三条自洽：``reference_section_detected=true`` 时
    ``section_coverage_sufficient`` 必须与缺口列表是否为空一致；``content_truncated=false``
    时 ``scanned_paragraphs`` 必须等于 ``paragraph_count``；计数不得为布尔或浮点。

    ``declared`` 仅作**存在性**标记：它不参与“覆盖充分”的推论。
    """

    flags = {
        "declared": None,
        "section_coverage_sufficient": None,
        "content_truncated": None,
        "reference_section_detected": None,
    }
    if not document:
        return _g1_result(
            G1_BAND_C,
            ["no_document"],
            "不通过：没有当前 DOCX 文档，无法确认解析完成；档位=档 C（覆盖不足）；"
            "原因码：no_document",
            flags,
        )
    parse_status = document.get("parse_status")
    for status, code, text in (
        ("pending", "parse_status_pending", "解析尚未完成"),
        ("failed", "parse_status_failed", "解析失败"),
    ):
        if parse_status == status:
            return _g1_result(
                G1_BAND_C,
                [code],
                f"不通过：parse_status={status}（{text}）；档位=档 C（覆盖不足）；"
                f"原因码：{code}",
                flags,
            )
    if parse_status not in {"success", "partial"}:
        code = f"parse_status_unknown:{parse_status}"
        return _g1_result(
            G1_BAND_C,
            [code],
            f"不通过：parse_status={parse_status!r} 无法可靠判断解析是否完成；"
            f"档位=档 C（覆盖不足）；原因码：{code}",
            flags,
        )

    if coverage is None:
        return _g1_result(
            G1_BAND_C,
            ["coverage_missing"],
            "不通过：缺少覆盖声明（scan_coverage_json 为空），无法确认覆盖范围；"
            "档位=档 C（覆盖不足）；原因码：coverage_missing",
            flags,
        )
    if not isinstance(coverage, dict) or not coverage:
        return _g1_result(
            G1_BAND_C,
            ["coverage_not_object"],
            "不通过：覆盖声明不是非空对象，无法确认覆盖范围；"
            "档位=档 C（覆盖不足）；原因码：coverage_not_object",
            flags,
        )

    flags = {
        "declared": coverage.get("declared"),
        "section_coverage_sufficient": coverage.get("section_coverage_sufficient"),
        "content_truncated": coverage.get("content_truncated"),
        "reference_section_detected": coverage.get("reference_section_detected"),
    }
    codes: list[str] = []

    if coverage.get("declared") is not True:
        codes.append(
            "coverage_declared_missing"
            if "declared" not in coverage
            else "coverage_declared_not_true"
        )
    for key in _COVERAGE_BOOL_KEYS:
        if key not in coverage:
            codes.append(f"coverage_missing_key:{key}")
        elif not isinstance(coverage.get(key), bool):
            codes.append(f"coverage_key_not_bool:{key}")

    paragraph_count = coverage.get("paragraph_count")
    scanned = coverage.get("scanned_paragraphs")
    if not _is_plain_int(paragraph_count) or int(paragraph_count) < 1:
        codes.append("coverage_paragraph_count_invalid")
    if not _is_plain_int(scanned):
        codes.append("coverage_scanned_paragraphs_invalid")
    elif _is_plain_int(paragraph_count) and not 0 <= int(scanned) <= int(paragraph_count):
        codes.append("coverage_scanned_out_of_range")
    if not isinstance(coverage.get("issues"), list):
        codes.append("coverage_issues_not_list")

    section_gaps = coverage.get("section_affecting_unsupported")
    global_gaps = coverage.get("global_uncovered")
    if not isinstance(section_gaps, list):
        codes.append("coverage_gaps_not_enumerated:section_affecting_unsupported")
        section_gaps = []
    if not isinstance(global_gaps, list):
        codes.append("coverage_gaps_not_enumerated:global_uncovered")
        global_gaps = []

    detected = coverage.get("reference_section_detected")
    sufficient = coverage.get("section_coverage_sufficient")
    if detected is True and isinstance(sufficient, bool):
        # 自洽：声明“参考文献章节覆盖充分”与“缺口列表为空”必须一致。
        if sufficient != (not section_gaps):
            codes.append("coverage_section_flag_inconsistent")
    truncated = coverage.get("content_truncated")
    if truncated is False and _is_plain_int(scanned) and _is_plain_int(paragraph_count):
        if int(scanned) != int(paragraph_count):
            codes.append("coverage_truncation_count_mismatch")
    if truncated is True and not section_gaps:
        # 截断必须被枚举为缺口，否则读者会把不完整覆盖当成完整。
        codes.append("coverage_truncation_not_disclosed")

    gaps = list(section_gaps) + list(global_gaps)
    if not codes:
        if detected is False:
            codes.append("reference_section_not_detected")
        elif not gaps and truncated is not True and sufficient is True:
            return _g1_result(
                G1_BAND_A,
                [],
                "通过：parse_status="
                f"{parse_status}；档位=档 A（覆盖充分）；覆盖声明七项合法且无覆盖缺口",
                flags,
            )
        elif gaps:
            return _g1_result(
                G1_BAND_B,
                [],
                "通过：parse_status="
                f"{parse_status}；档位=档 B（有缺口但已枚举），"
                f"section_affecting_unsupported={len(section_gaps)} 项、"
                f"global_uncovered={len(global_gaps)} 项；报告必须履行五条展示义务",
                flags,
            )
        else:
            codes.append("coverage_status_undetermined")

    return _g1_result(
        G1_BAND_C,
        codes,
        "不通过：parse_status="
        f"{parse_status}；档位=档 C（覆盖不足）；原因码：{'、'.join(codes)}",
        flags,
    )


#: 第一阶段（仅批次状态门控）的披露标识与固定说明（Addendum 05 第 4.0 节）。
G6_PHASE1_DISCLOSURE = "phase1_batch_status_gating_only"
G6_PHASE1_TEXT = (
    "第一阶段：仅完成批次状态门控，未完成内容级证据资格验证"
    f"（{G6_PHASE1_DISCLOSURE}）"
)

#: 非 completed 批次状态的阻断原因码；其余/未知/缺失一律 fail-closed。
G6_BATCH_STATUS_REASON_CODES = {
    "failed": "batch_failed",
    "running": "batch_running",
    "pending": "batch_pending",
    "interrupted": "batch_interrupted",
    "partial": "batch_partial",
}


def _g6_detail(detail: str) -> str:
    """给 G6 detail 统一附加第一阶段披露，避免任何分支被误读为已完成证据资格验证。"""

    return f"{detail}；{G6_PHASE1_TEXT}"


def _assess_g6(data: dict) -> tuple[bool, str, dict]:
    """G6：批次状态门控 + 按覆盖集合判定当前批次（PDR 12.2 / 12.4）。

    第一阶段仅新增批次状态门控：当前文档版本必须存在唯一 ``is_current=1`` 批次、
    归属当前项目且 ``batch_status='completed'``；其余状态与异常一律 fail-closed。
    零有效参考文献时无论批次状态与计数如何一律阻断，并按三种成因给出不同原因码。
    本阶段不构成内容级证据资格验证（不校验内容指纹、快照或缓存血缘）。
    """

    document = data.get("document") or {}
    current = data.get("current_batches") or []
    if document.get("id") is None:
        return (
            False,
            _g6_detail("不通过：没有当前文档版本，无法判定核验批次（原因码：no_document）"),
            {},
        )

    references = data.get("references") or []
    if len(references) == 0:
        zero = classify_zero_references(document, data.get("coverage"))
        return (
            False,
            _g6_detail(
                f"不通过：{zero['detail']}（原因码：{zero['code']}），只能出草稿"
            ),
            {},
        )

    if not current:
        return (
            False,
            _g6_detail(
                "不通过：没有当前核验批次（报告生成不会创建批次；需先显式开始本轮核验）"
                "；原因码：no_current_batch"
            ),
            {},
        )
    if len(current) > 1:
        return (
            False,
            _g6_detail(
                "不通过：批次数据完整性异常（同一文档存在 "
                f"{len(current)} 条 is_current=1 的批次；原因码：multiple_current_batches），"
                "只能出草稿"
            ),
            {},
        )

    batch = current[0]
    if int(batch.get("project_id") or 0) != int(document.get("project_id") or 0):
        return (
            False,
            _g6_detail(
                f"不通过：当前批次 #{batch['id']} 的项目归属与当前文档不一致"
                "（批次数据完整性异常；原因码：project_mismatch）"
            ),
            {},
        )

    batch_status = batch.get("batch_status")
    if batch_status != "completed":
        code = G6_BATCH_STATUS_REASON_CODES.get(batch_status, "batch_status_unknown")
        if code == "batch_status_unknown":
            reason = f"批次状态未知/非法（batch_status={batch_status!r}），按 fail-closed 阻断"
        else:
            reason = f"batch_status={batch_status}，不是 completed，不能作为完整成功批次"
            if batch_status == "partial":
                reason += "（本轮 partial 不允许放行，只能出草稿）"
        return (
            False,
            _g6_detail(
                f"不通过：批次状态门控（状态异常）：当前批次 #{batch['id']} 的 {reason}"
                f"（原因码：{code}），只能出草稿"
            ),
            {},
        )

    facts = data.get("batch_facts") or {}
    counts = {
        "total_refs": int(facts.get("total_refs") or 0),
        "done_refs": int(facts.get("done_refs") or 0),
        "failed_refs": int(facts.get("failed_refs") or 0),
        "unresolved_failures": int(facts.get("unresolved_failures") or 0),
    }
    detail = (
        f"当前批次 #{batch['id']}：batch_status={batch.get('batch_status')}，"
        f"total_refs={batch.get('total_refs')}、done_refs={batch.get('done_refs')}、"
        f"failed_refs={batch.get('failed_refs')}、"
        f"unresolved_failures={batch.get('unresolved_failures')}；"
        f"按记录重算：total={counts['total_refs']}、done={counts['done_refs']}、"
        f"failed={counts['failed_refs']}、unresolved={counts['unresolved_failures']}"
    )

    stored = {
        "total_refs": batch.get("total_refs"),
        "done_refs": batch.get("done_refs"),
        "failed_refs": batch.get("failed_refs"),
        "unresolved_failures": batch.get("unresolved_failures"),
    }
    if stored != counts:
        diffs = {
            key: {"stored": stored[key], "recomputed": counts[key]}
            for key in stored
            if stored[key] != counts[key]
        }
        diff_text = "、".join(
            f"{key} 存储={item['stored']} 重算={item['recomputed']}"
            for key, item in diffs.items()
        )
        return (
            False,
            _g6_detail(
                detail
                + "；行内计数与重算值不一致（批次计数不可信；"
                f"差异项：{diff_text}；原因码：batch_counts_drift），只能出草稿"
            ),
            counts,
        )
    missing = facts.get("missing_seq_nos") or []
    if missing:
        listed = "、".join(f"#{item}" for item in missing[:20])
        more = f" 等 {len(missing)} 条" if len(missing) > 20 else ""
        codes = "batch_status_inconsistent、coverage_set_mismatch"
        return (
            False,
            _g6_detail(
                detail
                + f"；以下有效文献在本批次内没有当前内容的成功记录：{listed}{more}"
                + f"（实际覆盖集合与 completed 状态/重算结果不一致；原因码：{codes}）"
            ),
            counts,
        )
    if counts["unresolved_failures"] != 0:
        unresolved_seqs = [
            item.get("seq_no")
            for item in facts.get("references") or []
            if item.get("has_current_failure") and not item.get("has_current_success")
        ]
        listed = "、".join(f"#{item}" for item in unresolved_seqs[:20])
        suffix = f"（文献：{listed}）" if listed else ""
        return (
            False,
            _g6_detail(
                detail
                + f"；未解决失败 {counts['unresolved_failures']} 条{suffix}，只能出草稿"
                + "（原因码：batch_status_inconsistent、unresolved_failures）"
            ),
            counts,
        )
    return True, _g6_detail(detail + "；覆盖集合完整，无未解决失败"), counts


def _content_confirmation(reference: dict) -> dict:
    """内容确认（A 线）真实状态：解析 ``edited_fields.confirmed`` 并与当前内容比对指纹。

    这只是“用户确认了当前书目内容”，不代表文献存在、也不代表机器核验结论被人工复核。
    JSON 损坏时不让报告失败，只如实标注“确认历史损坏”。
    """

    raw = reference.get("edited_fields")
    if not raw:
        return {"code": "none", "label": "未确认（无内容确认记录）", "at": None, "role": None}
    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        return {
            "code": "corrupt",
            "label": "确认历史损坏（edited_fields 无法解析）",
            "at": None,
            "role": None,
        }
    if not isinstance(data, dict):
        return {
            "code": "corrupt",
            "label": "确认历史损坏（edited_fields 结构异常）",
            "at": None,
            "role": None,
        }
    confirmed = data.get("confirmed")
    if not isinstance(confirmed, dict):
        return {"code": "none", "label": "未确认（无内容确认记录）", "at": None, "role": None}
    fingerprint = confirmed.get("fingerprint")
    at = confirmed.get("at")
    role = confirmed.get("role")
    if not fingerprint:
        return {
            "code": "legacy",
            "label": "旧确认痕迹、无法校验（无内容指纹）",
            "at": at,
            "role": role,
        }
    if fingerprint == reference_edit_service.fingerprint(reference):
        return {"code": "current", "label": "已确认（当前内容）", "at": at, "role": role}
    return {
        "code": "changed",
        "label": "已确认（内容已变更）",
        "at": at,
        "role": role,
    }


def evaluate_gate(data: dict) -> dict:
    """按 PDR 12.6 判定 G1–G7；任一不通过即只出草稿。"""

    document = data.get("document")
    findings = data.get("findings") or []
    references = data.get("references") or []
    states = data.get("references_state") or {}
    items: list[dict] = []

    # G1 文档解析完成且覆盖声明通过校验（三档，Addendum 04）
    g1 = assess_g1(document, data.get("coverage"))
    items.append(
        _gate_item("G1", "文档解析完成且覆盖声明通过校验", g1["passed"], g1["detail"])
    )

    # G2 每条有效文献至少一次当前内容的成功查询；零有效文献不得空集通过
    if len(references) == 0:
        zero = classify_zero_references(document, data.get("coverage"))
        g2_pass = False
        g2_detail = (
            f"{zero['detail']}；原因码：{zero['code']}（G2 不得以空集通过）"
        )
    else:
        covered = 0
        missing: list[str] = []
        for reference in references:
            state = states.get(int(reference["id"])) or {}
            if state.get("latest_success") is not None:
                covered += 1
            else:
                missing.append(f"#{reference.get('seq_no')}")
        g2_pass = len(missing) == 0
        g2_detail = f"有效参考文献 {len(references)} 条，已取得当前内容成功查询 {covered} 条"
        if not g2_pass:
            g2_detail += f"；未完成查询：{'、'.join(missing[:20])}"
            if len(missing) > 20:
                g2_detail += f" 等 {len(missing)} 条"
    items.append(_gate_item("G2", "有效文献完成既定查询策略", g2_pass, g2_detail))

    # G3 无未处理 unverified
    unverified = [
        reference for reference in references
        if (reference.get("match_status") or "unverified") == "unverified"
    ]
    items.append(
        _gate_item(
            "G3",
            "无未处理 unverified",
            len(unverified) == 0,
            f"仍为 unverified 的文献 {len(unverified)} 条"
            + (
                "：" + "、".join(f"#{item.get('seq_no')}" for item in unverified[:20])
                if unverified
                else ""
            ),
        )
    )

    # G4 Finding 全关闭（零条亦满足，但必须标 zero_findings）
    closed = [
        finding for finding in findings
        if (finding.get("status") or "").startswith("closed_")
    ]
    g4_pass = len(closed) == len(findings)
    zero_findings = len(findings) == 0
    g4_detail = f"Finding 共 {len(findings)} 条，已关闭 {len(closed)} 条"
    if zero_findings:
        g4_detail += "；zero_findings：本次未生成任何审查提示（不等于已复核）"
    items.append(_gate_item("G4", "审查提示全部关闭", g4_pass, g4_detail))

    # G5 无 awaiting_supplement
    awaiting_supplement = [
        finding for finding in findings
        if finding.get("status") == "awaiting_supplement"
    ]
    items.append(
        _gate_item(
            "G5",
            "无待补充说明",
            len(awaiting_supplement) == 0,
            f"awaiting_supplement {len(awaiting_supplement)} 条",
        )
    )

    # G6 当前批次状态为 completed，且覆盖集合完整、无未解决失败
    g6_pass, g6_detail, g6_counts = _assess_g6(data)
    items.append(
        _gate_item(
            "G6",
            "当前批次状态为 completed 且覆盖集合完整、无未解决失败",
            g6_pass,
            g6_detail,
        )
    )

    # G7 事件水位明确（生成后由回读校验落定，见 ``_apply_readback``）
    watermark = int(data.get("watermark") or 0)
    items.append(
        _gate_item(
            "G7",
            "事件水位明确",
            True,
            f"review_event_watermark={watermark}（纳入 reviews.id ≤ {watermark} 的回应与附件）；"
            "生成后回读快照校验文档版本、水位、文献条目数与 G1 结论",
        )
    )

    passed = all(item["passed"] for item in items)
    blocking = [item["gate"] for item in items if not item["passed"]]

    notes: list[str] = [G1_SECOND_PATH_NOTE]
    if zero_findings:
        notes.append(
            "zero_findings：零条审查提示可满足 G4，但不代表教师已逐项复核。"
        )
    if g1["band"] == G1_BAND_B:
        notes.append(
            "limited_coverage：G1 档 B（有缺口但已枚举），允许终版，但缺口必须逐条列出，"
            "且不得把本报告说成完整覆盖或已扫描完毕；未覆盖区域的提示可能缺失。"
        )
    if g6_pass and not all(item["passed"] for item in items if item["gate"] == "G2"):
        # 结构上不可能发生：G6 通过意味着每条有效文献都有本批次当前内容成功记录。
        notes.append("内部一致性提示：G6 通过但 G2 不通过，请复核批次记录。")
    labeled = {
        "not_found": [ref for ref in references if (ref.get("match_status") or "") == "not_found"],
        "needs_review": [ref for ref in references if (ref.get("match_status") or "") == "needs_review"],
        "inconsistent": [ref for ref in references if (ref.get("match_status") or "") == "inconsistent"],
    }
    if labeled["not_found"]:
        notes.append(
            f"存在 {len(labeled['not_found'])} 条 not_found（未找到记录）：这是成功查询结果，"
            "不等于文献不存在，已如实列出。"
        )
    if labeled["needs_review"]:
        notes.append(
            f"存在 {len(labeled['needs_review'])} 条 needs_review（仅候选记录）："
            "证据不足，已如实列出，未作为匹配成功。"
        )
    if labeled["inconsistent"]:
        notes.append(
            f"存在 {len(labeled['inconsistent'])} 条 inconsistent（与外部记录冲突）："
            "冲突字段在文献核验区列出，不覆盖用户数据。"
        )

    return {
        "status": "final" if passed else "draft",
        "status_label": REPORT_STATUS_LABELS["final" if passed else "draft"],
        "passed": passed,
        "items": items,
        "blocking": blocking,
        "notes": notes,
        "zero_findings": zero_findings,
        "g1": g1,
        "coverage_band": g1["band"],
        "limited_coverage": g1["band"] == G1_BAND_B,
        "g1_reason_codes": g1["reason_codes"],
        "batch_counts": g6_counts,
    }


def _apply_readback(gate: dict, passed: bool, detail: str) -> dict:
    """把 G7 回读校验结果写回门禁，并重算状态（不通过即草稿）。"""

    items = []
    for item in gate["items"]:
        if item["gate"] == "G7":
            items.append(
                {
                    "gate": "G7",
                    "name": item["name"],
                    "passed": bool(passed),
                    "detail": detail,
                }
            )
        else:
            items.append(dict(item))
    gate = dict(gate)
    gate["items"] = items
    gate["passed"] = all(item["passed"] for item in items)
    gate["blocking"] = [item["gate"] for item in items if not item["passed"]]
    gate["status"] = "final" if gate["passed"] else "draft"
    gate["status_label"] = REPORT_STATUS_LABELS[gate["status"]]
    return gate


def _counts(data: dict) -> dict:
    findings = data.get("findings") or []
    references = data.get("references") or []
    return {
        "references": len(references),
        "findings": len(findings),
        "findings_closed": sum(
            1 for finding in findings if (finding.get("status") or "").startswith("closed_")
        ),
        "findings_unresolved": sum(
            1 for finding in findings if not (finding.get("status") or "").startswith("closed_")
        ),
        "reviews": len(data.get("reviews") or []),
        "attachments": len(data.get("attachments") or []),
    }


def _legacy_reason(status: str, state: dict, source_type: str | None) -> str:
    """给非 matched / 未核验 / 缓存回退项写出读者能看懂的原因。"""

    if status == "inconsistent":
        conflicts = state.get("conflicts") or []
        if conflicts:
            parts = []
            for item in conflicts:
                parts.append(
                    f"{item.get('field')}（本地={item.get('local') or '—'}，"
                    f"外部={item.get('external') or '—'}）"
                )
            return "与外部记录冲突字段：" + "；".join(parts)
        return "与外部记录冲突（详见冲突字段）"
    if status == "needs_review":
        return "仅候选记录，证据不足，未作为匹配成功"
    if status == "not_found":
        return "未找到记录（成功查询结果，不等于文献不存在）"
    if status == "unverified":
        return "待核验（尚未完成核验）"
    if status == "matched" and source_type in _SOURCE_FALLBACK_TYPES:
        return "匹配成功，但来源不是本次实时查询"
    return "非 matched 状态"


def _verification_summary(data: dict) -> dict:
    """文献核验维度汇总：逐状态计数 + 非 matched / 缓存回退明细（纯数据，可写入 JSON）。"""

    references = data.get("references") or []
    states = data.get("references_state") or {}
    counts = {status: 0 for status in MATCH_STATUS_ORDER}
    other_count = 0
    legacy_items: list[dict] = []
    cache_fallback: list[dict] = []

    for reference in references:
        status = reference.get("match_status") or "unverified"
        if status in counts:
            counts[status] += 1
        else:
            other_count += 1
        state = states.get(int(reference["id"])) or {}
        latest_success = state.get("latest_success") or {}
        source_type = latest_success.get("source_type") or reference.get("source_type")
        source_name = latest_success.get("source_name") or reference.get("source_name")
        query_time = latest_success.get("query_time") or reference.get("query_time")
        display_status = state.get("status") or status
        display_label = state.get("status_label") or verification_service.STATUS_LABELS.get(
            display_status, display_status
        )
        source_type_label = verification_service.SOURCE_TYPE_LABELS.get(
            source_type or "", source_type
        )
        is_cache_fallback = source_type in _SOURCE_FALLBACK_TYPES
        if is_cache_fallback:
            cache_fallback.append(
                {
                    "seq_no": reference.get("seq_no"),
                    "title": reference.get("title") or reference.get("raw_text"),
                    "source_name": source_name,
                    "source_type": source_type,
                    "source_type_label": source_type_label,
                    "query_time": query_time,
                    "match_status": status,
                }
            )
        if status != "matched" or display_status != status or is_cache_fallback:
            legacy_items.append(
                {
                    "seq_no": reference.get("seq_no"),
                    "title": reference.get("title") or reference.get("raw_text"),
                    "match_status": status,
                    "match_status_label": verification_service.STATUS_LABELS.get(status, status),
                    "display_status": display_status,
                    "display_status_label": display_label,
                    "reason": _legacy_reason(status, state, source_type),
                    "source_name": source_name,
                    "source_type": source_type,
                    "source_type_label": source_type_label,
                    "query_time": query_time,
                    "conflicts": state.get("conflicts") or [],
                    "cache_fallback": bool(is_cache_fallback),
                }
            )

    zero_info = (
        classify_zero_references(data.get("document"), data.get("coverage"))
        if len(references) == 0
        else None
    )
    return {
        "reference_count": len(references),
        "counts": {**counts, "other": other_count},
        "matched_count": counts["matched"],
        "not_found_count": counts["not_found"],
        "inconsistent_count": counts["inconsistent"],
        "needs_review_count": counts["needs_review"],
        "unverified_count": counts["unverified"],
        "other_count": other_count,
        "non_matched_count": len(references) - counts["matched"],
        "cache_fallback_count": len(cache_fallback),
        "legacy_count": len(legacy_items),
        "legacy_items": legacy_items,
        "cache_fallback": cache_fallback,
        "zero_references": len(references) == 0,
        "zero_references_reason_code": zero_info["code"] if zero_info else None,
        "zero_references_cause": zero_info["cause"] if zero_info else None,
        "zero_references_detail": zero_info["detail"] if zero_info else None,
    }


def _workflow_summary(data: dict) -> dict:
    """审查流程维度汇总：未关闭 Finding、等待学生补充、等待教师复核分别计数。"""

    findings = data.get("findings") or []
    counts = {status: 0 for status in _WORKFLOW_STATUS_ORDER}
    other_count = 0
    for finding in findings:
        status = finding.get("status") or ""
        if status in counts:
            counts[status] += 1
        else:
            other_count += 1
    unresolved = [
        finding for finding in findings
        if not (finding.get("status") or "").startswith("closed_")
    ]
    closed = [
        finding for finding in findings
        if (finding.get("status") or "").startswith("closed_")
    ]
    return {
        "total_findings": len(findings),
        "unresolved_findings": len(unresolved),
        "closed_findings": len(closed),
        "open_count": counts["open"],
        "student_submitted_count": counts["student_submitted"],
        "awaiting_supplement_count": counts["awaiting_supplement"],
        "closed_cleared_count": counts["closed_cleared"],
        "closed_confirmed_count": counts["closed_confirmed"],
        "other_count": other_count,
        "waiting_student_count": counts["open"] + counts["awaiting_supplement"],
        "waiting_teacher_count": counts["student_submitted"],
        "zero_findings": len(findings) == 0,
        "zero_unresolved_findings": len(unresolved) == 0,
    }


def _status_dimensions(data: dict, gate: dict, report_status: str) -> dict:
    """三个互不等价的状态维度（报告生成 / 文献核验 / 审查流程）。"""

    report_status = report_status or (gate or {}).get("status") or "draft"
    return {
        "report_generation": {
            "status": report_status,
            "label": REPORT_STATUS_LABELS.get(report_status, report_status),
            "meaning": (
                REPORT_FINAL_MEANING_TEXT
                if report_status == "final"
                else REPORT_DRAFT_MEANING_TEXT
            ),
            "gate_passed": bool((gate or {}).get("passed")),
            "blocking_gates": list((gate or {}).get("blocking") or []),
        },
        "reference_verification": _verification_summary(data),
        "review_workflow": _workflow_summary(data),
    }


def _verification_counts_text(summary: dict) -> str:
    if summary.get("zero_references"):
        return summary.get("zero_references_detail") or ZERO_REFERENCES_TEXT
    return (
        f"matched {summary.get('matched_count', 0)} 条；"
        f"not_found {summary.get('not_found_count', 0)} 条；"
        f"inconsistent {summary.get('inconsistent_count', 0)} 条；"
        f"needs_review {summary.get('needs_review_count', 0)} 条；"
        f"unverified {summary.get('unverified_count', 0)} 条；"
        f"其他 {summary.get('other_count', 0)} 条；"
        f"缓存/非实时来源回退 {summary.get('cache_fallback_count', 0)} 条"
    )


def _workflow_counts_text(workflow: dict) -> str:
    if workflow.get("zero_findings"):
        return f"Finding 0 条；{ZERO_FINDINGS_TEXT}"
    return (
        f"Finding 共 {workflow.get('total_findings', 0)} 条："
        f"未关闭 {workflow.get('unresolved_findings', 0)} 条"
        f"（待学生说明 {workflow.get('open_count', 0)}、"
        f"已提交待教师复核 {workflow.get('student_submitted_count', 0)}、"
        f"教师要求补充说明 {workflow.get('awaiting_supplement_count', 0)}），"
        f"已关闭 {workflow.get('closed_findings', 0)} 条"
    )


def preview_report(
    project_id: int, *, db_path: Path | str | None = None
) -> dict:
    """只读预览：取数与门禁结果，不写文件、不写记录（页面生成前展示）。"""

    data = collect_report_data(project_id, db_path=db_path)
    gate = evaluate_gate(data) if data["document"] is not None else None
    report_status = (gate or {}).get("status") or "draft"
    verification_summary = _verification_summary(data)
    workflow_summary = _workflow_summary(data)
    return {
        "project": data["project"],
        "document": data["document"],
        "watermark": data["watermark"],
        "batch": data["batch"],
        "batch_facts": data["batch_facts"],
        "current_batch_count": len(data.get("current_batches") or []),
        "gate": gate,
        "g1": (gate or {}).get("g1"),
        "coverage_band": (gate or {}).get("coverage_band"),
        "limited_coverage": (gate or {}).get("limited_coverage"),
        "counts": _counts(data),
        "warnings": _long_field_warnings(data),
        "citation_sync": (data["document"] or {}).get("citation_sync"),
        "reference_list_sync": (data["document"] or {}).get("reference_list_sync"),
        "verification_summary": verification_summary,
        "workflow_summary": workflow_summary,
        "status_dimensions": _status_dimensions(data, gate or {}, report_status),
        "b_line_no_fingerprint_disclosure": B_LINE_NO_FINGERPRINT_DISCLOSURE,
    }


# ---------------------------------------------------------------- 渲染


def _esc(value) -> str:
    if value is None or value == "":
        return "—"
    return html.escape(str(value), quote=True)


def _esc_block(value) -> str:
    if value is None or value == "":
        return '<p class="muted">（空）</p>'
    return f"<pre>{html.escape(str(value), quote=True)}</pre>"


def _plain_text(value: str) -> str:
    """去掉仅用于页面展示的 Markdown 记号（报告正文是纯 HTML）。"""

    return str(value).replace("**", "").replace("`", "")


def _json_for_script(payload) -> str:
    """把 JSON 安全地放进 ``<script type="application/json">``：阻断提前闭合。"""

    text = json.dumps(payload, ensure_ascii=False, sort_keys=True)
    return text.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")


def _ref_state_json(data: dict, gate: dict | None = None) -> str:
    document = data.get("document") or {}
    batch = data.get("batch") or {}
    g1 = data.get("g1") or assess_g1(document, data.get("coverage"))
    gate = gate or {}
    report_status = gate.get("status") or "draft"
    verification_summary = _verification_summary(data)
    workflow_summary = _workflow_summary(data)
    status_dimensions = _status_dimensions(data, gate, report_status)
    facts = (data.get("batch_facts") or {}).get("references") or []
    facts_by_reference = {int(item["reference_id"]): item for item in facts}
    confirmations = data.get("confirmations") or {}
    references = []
    for reference in data.get("references") or []:
        state = (data.get("references_state") or {}).get(int(reference["id"])) or {}
        fact = facts_by_reference.get(int(reference["id"])) or {}
        history = confirmations.get(int(reference["id"])) or []
        references.append(
            {
                "reference_id": reference["id"],
                "seq_no": reference.get("seq_no"),
                "raw_text": reference.get("raw_text"),
                "confirmed_text": reference.get("confirmed_text"),
                "title": reference.get("title"),
                "authors": reference.get("authors"),
                "venue": reference.get("venue"),
                "year": reference.get("year"),
                "doi": reference.get("doi"),
                "origin": reference.get("origin"),
                "match_status": reference.get("match_status"),
                "human_review_status": reference.get("human_review_status"),
                "source_name": reference.get("source_name"),
                "source_type": reference.get("source_type"),
                "query_time": reference.get("query_time"),
                "display_status": state.get("status"),
                "query_hash": fact.get("query_hash"),
                "in_batch": bool(fact.get("in_batch")),
                "has_current_success": bool(fact.get("has_current_success")),
                "content_confirmation": reference.get("content_confirmation"),
                "human_review_events": [
                    {
                        "confirmed_at": item.get("confirmed_at"),
                        "previous_status": item.get("previous_status"),
                        "confirmed_status": item.get("confirmed_status"),
                        "confirmed_by_role": item.get("confirmed_by_role"),
                        "confirmed_by_label": item.get("confirmed_by_label"),
                        "actor_mode": item.get("actor_mode"),
                        "reason": item.get("reason"),
                    }
                    for item in history
                ],
                "records": state.get("records") or [],
                "conflicts": state.get("conflicts") or [],
                "source_conflict": state.get("source_conflict") or [],
            }
        )
    payload = {
        "citation_sync": document.get("citation_sync"),
        "reference_list_sync": document.get("reference_list_sync"),
        "document": {
            "id": document.get("id"),
            "sha256": document.get("sha256"),
            "parse_status": document.get("parse_status"),
            "original_filename": document.get("original_filename"),
        },
        "verification_batch_id": batch.get("id"),
        "verification_batch": (
            {
                "id": batch.get("id"),
                "document_id": batch.get("document_id"),
                "project_id": batch.get("project_id"),
                "batch_status": batch.get("batch_status"),
                "total_refs": batch.get("total_refs"),
                "done_refs": batch.get("done_refs"),
                "failed_refs": batch.get("failed_refs"),
                "unresolved_failures": batch.get("unresolved_failures"),
            }
            if batch
            else None
        ),
        "batch_counts": {
            key: (data.get("batch_facts") or {}).get(key)
            for key in ("total_refs", "done_refs", "failed_refs", "unresolved_failures")
        },
        "review_event_watermark": int(data.get("watermark") or 0),
        "g1_verdict": {
            "band": g1.get("band"),
            "passed": g1.get("passed"),
            "reason_codes": g1.get("reason_codes") or [],
            "coverage": g1.get("coverage_flags") or {},
        },
        "g1_reason_codes": g1.get("reason_codes") or [],
        "verification_summary": verification_summary,
        "workflow_summary": workflow_summary,
        "status_dimensions": status_dimensions,
        "b_line_no_fingerprint_disclosure": B_LINE_NO_FINGERPRINT_DISCLOSURE,
        "references": references,
    }
    return json.dumps(payload, ensure_ascii=False, sort_keys=True)


def _long_field_warnings(data: dict) -> list[str]:
    """超长字段告警：完整保留，不静默截断（A6）。"""

    warnings: list[str] = []
    for finding in data.get("findings") or []:
        quote = finding.get("quote") or ""
        if len(quote) > MAX_INLINE_TEXT:
            warnings.append(
                f"Finding #{finding['id']} 的 quote 共 {len(quote)} 字符"
                f"（超过 {MAX_INLINE_TEXT} 字符，已完整保留，未截断）"
            )
        for event in finding.get("events") or []:
            for field, label in (("statement", "学生说明"), ("reason", "教师意见")):
                text = event.get(field) or ""
                if len(text) > MAX_INLINE_TEXT:
                    warnings.append(
                        f"Finding #{finding['id']} 第 {event['round_no']} 轮{label}"
                        f"（review #{event['id']}）共 {len(text)} 字符"
                        f"（超过 {MAX_INLINE_TEXT} 字符，已完整保留，未截断）"
                    )
    return warnings


def _table(headers: list[str], rows: list[list[str]]) -> str:
    head = "".join(f"<th>{_esc(header)}</th>" for header in headers)
    body = "".join(
        "<tr>" + "".join(f"<td>{cell}</td>" for cell in row) + "</tr>" for row in rows
    )
    if not rows:
        body = f'<tr><td colspan="{len(headers)}" class="muted">无记录</td></tr>'
    return f'<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>'


def _section(title: str, body: str, anchor: str) -> str:
    return f'<section id="{anchor}"><h2>{_esc(title)}</h2>{body}</section>'


def _render_gate(gate: dict) -> str:
    rows = [
        [
            _esc(item["gate"]),
            _esc(item["name"]),
            "通过" if item["passed"] else "不通过",
            _esc(item["detail"]),
        ]
        for item in gate["items"]
    ]
    notes = "".join(f"<li>{_esc(note)}</li>" for note in gate["notes"])
    notes_block = f"<ul>{notes}</ul>" if notes else ""
    return (
        f'<p class="status">拟定报告状态：<strong>{_esc(gate["status_label"])}</strong></p>'
        f'{_table(["门禁", "条件", "结果", "说明"], rows)}{notes_block}'
    )


def _render_document(document: dict) -> str:
    coverage = _load_json(document.get("scan_coverage_json")) or {}
    rows = [
        ["document_id", _esc(document.get("id"))],
        ["原始文件名", _esc(document.get("original_filename"))],
        ["文件大小（字节）", _esc(document.get("file_size"))],
        ["documents.sha256（内容标识）", _esc(document.get("sha256"))],
        ["解析状态", _esc(document.get("parse_status"))],
        ["解析说明", _esc(document.get("parse_message"))],
        ["正文引用一致性（citation_sync）", _esc(document.get("citation_sync"))],
        ["参考文献章节一致性（reference_list_sync）", _esc(document.get("reference_list_sync"))],
        ["文档入库时间（UTC）", _esc(document.get("created_at"))],
        ["覆盖声明（scan_coverage_json）", _esc(json.dumps(coverage, ensure_ascii=False))],
    ]
    return _table(["字段", "值"], rows)


def _legacy_items_table(summary: dict) -> str:
    rows = [
        [
            _esc(item.get("seq_no")),
            _esc(item.get("title")),
            _esc(f"{item.get('match_status')}（{item.get('match_status_label')}）"),
            _esc(f"{item.get('display_status')}（{item.get('display_status_label')}）"),
            _esc(item.get("reason")),
            _esc(
                f"{item.get('source_name') or '—'}｜"
                f"{item.get('source_type_label') or '—'}｜"
                f"{item.get('query_time') or '—'}"
            ),
        ]
        for item in summary.get("legacy_items") or []
    ]
    return _table(
        ["编号", "文献", "机器匹配结果", "展示状态", "原因", "来源/方式/时间"],
        rows,
    )


def _render_status_dimensions(data: dict, gate: dict, report_status: str) -> str:
    verification = _verification_summary(data)
    workflow = _workflow_summary(data)
    meaning = (
        REPORT_FINAL_MEANING_TEXT
        if report_status == "final"
        else REPORT_DRAFT_MEANING_TEXT
    )
    rows = [
        [
            "1. 报告生成状态",
            _esc(f"{REPORT_STATUS_LABELS.get(report_status, report_status)} — {meaning}"),
        ],
        ["2. 文献核验状态", _esc(_verification_counts_text(verification))],
        ["3. 审查流程状态", _esc(_workflow_counts_text(workflow))],
    ]
    return (
        '<div class="note"><p><strong>状态语义说明（三个维度互不等价）：</strong></p>'
        + _table(["维度", "当前状态与含义"], rows)
        + '<p class="muted">报告状态只表示门禁结论，不得被当作审核结论或机构认可；'
        "文献核验状态和审查流程状态如实独立列出，不会因报告为终版而消失。</p></div>"
    )


def _render_verification_overview(data: dict) -> str:
    summary = _verification_summary(data)
    if summary.get("zero_references"):
        detail = summary.get("zero_references_detail") or ZERO_REFERENCES_TEXT
        return f'<p class="note"><strong>{_esc(detail)}</strong></p>'
    count_rows = [
        [_esc(label), _esc(count)]
        for label, count in (
            ("matched（匹配成功）", summary["matched_count"]),
            ("not_found（未找到记录，成功查询，不等于文献不存在）", summary["not_found_count"]),
            ("inconsistent（与外部记录冲突）", summary["inconsistent_count"]),
            ("needs_review（仅候选记录，证据不足）", summary["needs_review_count"]),
            ("unverified（待核验）", summary["unverified_count"]),
            ("其他状态", summary["other_count"]),
            (
                "缓存/非实时来源回退（local_cache / demo_data）",
                summary["cache_fallback_count"],
            ),
        )
    ]
    parts = [
        "<h3>文献核验状态汇总（非 matched 状态醒目标注）</h3>",
        _table(["文献核验状态", "条数"], count_rows),
    ]
    if summary["legacy_count"]:
        parts.append(
            '<p class="note"><strong>存在文献核验遗留：</strong>'
            f"非 matched {summary['non_matched_count']} 条、"
            f"未核验 {summary['unverified_count']} 条、"
            f"缓存/非实时来源回退 {summary['cache_fallback_count']} 条"
            f"（去重合计 {summary['legacy_count']} 条；这些状态不因报告为终版而消失）。</p>"
        )
        parts.append(_legacy_items_table(summary))
    else:
        parts.append(
            '<p class="muted">未发现非 matched、未核验或缓存回退项；'
            "该结论只针对已列出的文献核验状态，不构成审核结论。</p>"
        )
    return "".join(parts)


def _render_references(data: dict) -> str:
    references = data.get("references") or []
    states = data.get("references_state") or {}
    overview = _render_verification_overview(data)
    if not references:
        return overview
    rows = []
    for reference in references:
        state = states.get(int(reference["id"])) or {}
        records = state.get("records") or []
        record_text = "；".join(
            f"{record['source_name']}｜"
            f"{verification_service.SOURCE_TYPE_LABELS.get(record.get('source_type'), record.get('source_type'))}｜"
            f"{record['query_status']}｜"
            f"{record['match_status'] or '—'}｜{record['query_time']}"
            f"{'（历史结果）' if not record['is_current'] else ''}"
            for record in records
        ) or "无查询记录"
        confirmation = reference.get("content_confirmation") or _content_confirmation(reference)
        rows.append(
            [
                _esc(reference.get("seq_no")),
                _esc(reference.get("title") or reference.get("raw_text")),
                _esc(reference.get("doi")),
                _esc(reference.get("match_status")),
                _esc(state.get("status_label")),
                _esc(confirmation.get("label")),
                _esc(_HUMAN_REVIEW_LABELS.get(reference.get("human_review_status"), reference.get("human_review_status"))),
                _esc(record_text),
            ]
        )
    table = _table(
        [
            "编号",
            "文献（标题或原文）",
            "DOI",
            "机器匹配结果（match_status）",
            "展示状态",
            "内容人工确认（A 线）",
            "机器结论人工复核（B 线，当前值）",
            "查询记录（来源｜方式｜结果｜匹配｜时间）",
        ],
        rows,
    )
    return (
        overview
        + "<p>三块互不覆盖：<strong>机器匹配结果</strong>只来自外部查询；"
        "<strong>内容人工确认</strong>只表示用户确认了当前书目文字，不代表文献存在；"
        "<strong>机器结论人工复核</strong>是对机器匹配结论的人工判断，不改写机器结果。</p>"
        "<p>查询结果按来源逐条列出；历史结果（内容已变化）明确标注，不作为当前结论。</p>"
        + table
    )


_HUMAN_REVIEW_LABELS = {
    "none": "未经人工复核（none）",
    "matched": "人工复核：匹配成立（matched）",
    "inconsistent": "人工复核：确认冲突（inconsistent）",
    "needs_review": "人工复核：仍需要复核（needs_review）",
}


def _render_human_review(data: dict) -> str:
    """B 线：机器结论人工复核（当前投影 + 历史确认条目）。"""

    references = data.get("references") or []
    confirmations = data.get("confirmations") or {}
    b_line_disclosure = (
        f'<p class="note"><strong>B 线披露：</strong>'
        f"{_esc(B_LINE_NO_FINGERPRINT_DISCLOSURE)}</p>"
    )
    if not references:
        return (
            f'<p class="note"><strong>{_esc(ZERO_REFERENCES_TEXT)}</strong></p>'
            + b_line_disclosure
        )
    summary_rows = [
        [
            _esc(reference.get("seq_no")),
            _esc(reference.get("title") or reference.get("raw_text")),
            _esc(reference.get("match_status")),
            _esc(
                _HUMAN_REVIEW_LABELS.get(
                    reference.get("human_review_status"), reference.get("human_review_status")
                )
            ),
            _esc(len(confirmations.get(int(reference["id"])) or [])),
        ]
        for reference in references
    ]
    history_rows = []
    for reference in references:
        for item in confirmations.get(int(reference["id"])) or []:
            history_rows.append(
                [
                    _esc(reference.get("seq_no")),
                    _esc(item.get("confirmed_at")),
                    _esc(item.get("previous_status") or "NULL"),
                    _esc(item.get("confirmed_status")),
                    _esc(item.get("confirmed_by_role")),
                    _esc(item.get("confirmed_by_label")),
                    _esc(item.get("actor_mode")),
                    _esc(item.get("reason")),
                ]
            )
    disclosure = (
        '<p class="muted">本期不支持对 <code>not_found</code> 记录做人工结论：'
        "``reference_confirmations.confirmed_status`` 的 CHECK 只允许 "
        "matched / inconsistent / needs_review，扩展取值需要重建表（数据库迁移禁区）。"
        "因此 <code>not_found</code> 文献只能保持“未经人工复核”。</p>"
        '<p class="muted">确认历史是追加式事实源；投影（当前值）与历史不一致时只报告、'
        "不改数据，修复方式是追加一条新的确认事件。演示身份（actor_mode=demo）"
        "表示身份未经真实认证。</p>"
    )
    return (
        b_line_disclosure
        + "<h3>当前人工复核状态（投影）</h3>"
        + _table(["编号", "文献", "机器匹配结果", "人工复核当前值", "确认事件数"], summary_rows)
        + "<h3>确认历史（追加式）</h3>"
        + _table(
            [
                "编号",
                "确认时间（UTC）",
                "previous_status",
                "confirmed_status",
                "角色",
                "操作者标签",
                "身份模式",
                "理由",
            ],
            history_rows,
        )
        + disclosure
    )


def _render_finding(finding: dict) -> str:
    status = finding.get("status")
    status_label = FINDING_STATUS_LABELS.get(status, status)
    signal_label = SIGNAL_LABELS.get(finding.get("signal_type"), finding.get("signal_type"))
    ref_snapshots = finding.get("ref_snapshots") or []
    refs_text = "、".join(
        f"#{item.get('seq_no')}" if isinstance(item, dict) else str(item)
        for item in ref_snapshots
    ) or "无"
    header = (
        f"<h3>Finding #{_esc(finding.get('id'))} · {_esc(signal_label)} · "
        f"{_esc(status_label)}</h3>"
    )
    char_range = (
        f"{finding.get('char_start')} / {finding.get('char_end')}"
        if finding.get("char_start") is not None or finding.get("char_end") is not None
        else "—（未记录）"
    )
    facts = _table(
        ["字段", "值"],
        [
            ["signal_type", _esc(finding.get("signal_type"))],
            ["trigger_reason", _esc(finding.get("trigger_reason"))],
            ["section_title", _esc(finding.get("section_title"))],
            ["paragraph_index", _esc(finding.get("paragraph_index"))],
            ["char_start / char_end", _esc(char_range)],
            ["detection_source", _esc(finding.get("detection_source"))],
            ["quote_hash", _esc(finding.get("quote_hash"))],
            ["关联编号快照", _esc(refs_text)],
            [
                "snapshot_incomplete",
                "是（编号快照不完整，证据仅供参考）"
                if finding.get("snapshot_incomplete")
                else "否",
            ],
            ["student_flag", _esc(finding.get("student_flag"))],
            ["当前状态", _esc(status)],
        ],
    )
    quote = f"<h4>原文引用（quote，完整保留）</h4>{_esc_block(finding.get('quote'))}"

    submissions = finding.get("student_submissions") or []
    if submissions:
        blocks = []
        for event in submissions:
            attachment_rows = [
                [
                    _esc(item.get("original_filename")),
                    _esc(item.get("mime_type")),
                    _esc(item.get("file_size")),
                    _esc(item.get("sha256")),
                    _esc(item.get("uploaded_by_role")),
                ]
                for item in event.get("attachments") or []
            ]
            attachment_block = (
                "<p>附件：</p>"
                + _table(
                    ["文件名", "MIME", "大小（字节）", "SHA-256", "上传角色"],
                    attachment_rows,
                )
                if attachment_rows
                else '<p class="muted">本轮没有附件。</p>'
            )
            blocks.append(
                f"<h5>第 {_esc(event.get('round_no'))} 轮学生说明"
                f"（review #{_esc(event.get('id'))} · {_esc(event.get('created_at'))}）</h5>"
                f"{_esc_block(event.get('statement'))}{attachment_block}"
            )
        submission_block = "".join(blocks)
    else:
        submission_block = '<p class="muted">学生尚未提交说明。</p>'

    decisions = finding.get("teacher_decisions") or []
    if decisions:
        decision_rows = [
            [
                _esc(event.get("created_at")),
                _esc(event.get("round_no")),
                _esc(CONCLUSION_LABELS.get(event.get("conclusion"), event.get("conclusion"))),
                _esc(event.get("in_response_to_review_id")),
                _esc(event.get("reason")),
            ]
            for event in decisions
        ]
        decision_block = _table(
            ["时间（UTC）", "轮次", "结论", "针对回应 review_id", "复核意见"],
            decision_rows,
        )
    else:
        decision_block = '<p class="muted">教师尚未提交正式结论。</p>'

    return (
        f'<article class="finding">{header}{facts}{quote}'
        f"<h4>学生回应</h4>{submission_block}"
        f"<h4>教师结论</h4>{decision_block}</article>"
    )


def _render_findings(data: dict, gate: dict | None = None) -> str:
    findings = data.get("findings") or []
    band = (gate or {}).get("coverage_band")
    if not findings:
        text = (
            '<p class="muted">本次未生成任何审查提示（zero_findings）。'
            f"{ZERO_FINDINGS_TEXT}"
            "这不代表教师已逐项复核。</p>"
        )
        if band == G1_BAND_B:
            text += (
                '<p class="muted">同时：当前覆盖等级为 limited_coverage（档 B），'
                "零条提示不等于已复核，且未覆盖区域的提示可能缺失。</p>"
            )
        return text
    notice = (
        '<p class="muted">说明：每条 Finding 的教师结论只针对该条 Finding；'
        f"{TEACHER_FINDING_SCOPE_TEXT}</p>"
    )
    return notice + "".join(_render_finding(finding) for finding in findings)


def _render_timeline(data: dict) -> str:
    entries = []
    for event in data.get("reviews") or []:
        label = (
            "学生回应"
            if event.get("action_type") == "student_submission"
            else f"教师结论（{CONCLUSION_LABELS.get(event.get('conclusion'), event.get('conclusion'))}）"
        )
        content = event.get("statement") if event.get("action_type") == "student_submission" else event.get("reason")
        entries.append(
            (
                event.get("created_at") or "",
                0,
                int(event["id"]),
                [
                    _esc(event.get("created_at")),
                    _esc(f"review #{event['id']} · Finding #{event['finding_id']}"),
                    _esc(f"{label}（第 {event.get('round_no')} 轮）"),
                    _esc(content),
                ],
            )
        )
    for attachment in data.get("attachments") or []:
        entries.append(
            (
                attachment.get("created_at") or "",
                1,
                int(attachment["id"]),
                [
                    _esc(attachment.get("created_at")),
                    _esc(f"attachment #{attachment['id']} · review #{attachment.get('review_id')}"),
                    "附件上传",
                    _esc(
                        f"{attachment.get('original_filename')}（{attachment.get('file_size')} 字节，"
                        f"{attachment.get('mime_type')}）"
                    ),
                ],
            )
        )
    entries.sort(key=lambda item: (item[0], item[1], item[2]))
    rows = [item[3] for item in entries]
    return (
        "<p>按发生时间升序合并全部回应、结论与附件；页面浏览与报告下载不产生事件。</p>"
        + _table(["时间（UTC）", "事件", "类型", "内容"], rows)
    )


def _render_unresolved(data: dict) -> str:
    findings = [
        finding for finding in data.get("findings") or []
        if not (finding.get("status") or "").startswith("closed_")
    ]
    rows = [
        [
            _esc(finding.get("id")),
            _esc(SIGNAL_LABELS.get(finding.get("signal_type"), finding.get("signal_type"))),
            _esc(FINDING_STATUS_LABELS.get(finding.get("status"), finding.get("status"))),
            _esc(finding.get("section_title")),
            _esc(finding.get("paragraph_index")),
        ]
        for finding in findings
    ]
    workflow = _workflow_summary(data)
    if findings:
        findings_block = _table(["Finding", "类型", "状态", "章节", "段落"], rows)
    elif workflow["zero_findings"]:
        findings_block = (
            '<p class="muted">未关闭的审查提示 0 条：'
            f"{_esc(ZERO_FINDINGS_TEXT)}</p>"
        )
    else:
        findings_block = (
            f'<p class="muted">未关闭的审查提示 0 条（已关闭 {workflow["closed_findings"]} 条；'
            f"{_esc(TEACHER_FINDING_SCOPE_TEXT)}）</p>"
        )

    summary = _verification_summary(data)
    if summary["zero_references"]:
        legacy_block = (
            '<p class="note">文献核验遗留 0 条：'
            f"{_esc(summary.get('zero_references_detail') or ZERO_REFERENCES_TEXT)}</p>"
        )
    elif summary["legacy_count"]:
        legacy_block = (
            '<p class="note">文献核验遗留合计 '
            f"{summary['legacy_count']} 条：非 matched {summary['non_matched_count']} 条"
            f"（not_found {summary['not_found_count']}、"
            f"inconsistent {summary['inconsistent_count']}、"
            f"needs_review {summary['needs_review_count']}、"
            f"unverified {summary['unverified_count']}、"
            f"其他 {summary['other_count']}），"
            f"缓存/非实时来源回退 {summary['cache_fallback_count']} 条；"
            "这些与未关闭 Finding 分开统计，不因报告为终版而消失。</p>"
            + _legacy_items_table(summary)
        )
    else:
        legacy_block = (
            '<p class="muted">文献核验遗留 0 条：有效文献均为 matched，'
            "无未核验或缓存回退项。</p>"
        )

    document = data.get("document") or {}
    coverage = data.get("coverage") or {}
    coverage_items = [
        f"覆盖声明：{html.escape(json.dumps(coverage, ensure_ascii=False), quote=True)}"
        if coverage
        else "覆盖声明：缺失（无法确认解析覆盖范围）",
        "检测范围：仅方括号数字引用与上标数字引用；"
        "不判断引用是否支持观点、不判断是否读过文献。",
        f"两种一致性：正文引用一致性={html.escape(str(document.get('citation_sync')), quote=True)}；"
        f"参考文献章节一致性={html.escape(str(document.get('reference_list_sync')), quote=True)}。",
    ]
    # 上游解析已截断或覆盖不足时，报告必须如实披露缺口，不得让读者以为全文已覆盖。
    coverage_items.extend(
        f"覆盖缺口：{html.escape(item, quote=True)}" for item in _coverage_gaps(coverage)
    )
    return (
        f"<h3>遗留事项一：未关闭的审查提示（审查流程遗留，共 {workflow['unresolved_findings']} 条）</h3>"
        + findings_block
        + f"<h3>遗留事项二：文献核验遗留（非 matched / 未核验 / 缓存回退，共 {summary['legacy_count']} 条）</h3>"
        + legacy_block
        + "<h3>检测覆盖范围</h3><ul>"
        + "".join(f"<li>{item}</li>" for item in coverage_items)
        + "</ul>"
    )


def _coverage_gaps(coverage) -> list[str]:
    """把上游解析的覆盖缺口转成可披露的条目（无缺口返回空列表）。"""

    if not isinstance(coverage, dict):
        return ["缺少可解析的覆盖声明，无法确认覆盖范围"]
    gaps: list[str] = []
    if coverage.get("content_truncated"):
        gaps.append("正文内容在上游解析时已被截断，本报告覆盖不完整")
    if coverage.get("section_coverage_sufficient") is False:
        gaps.append("章节覆盖不足（section_coverage_sufficient=false），可能存在未检测区域")
    for item in coverage.get("global_uncovered") or []:
        gaps.append(f"未覆盖区域：{item}")
    for item in coverage.get("section_affecting_unsupported") or []:
        # 档 B 的展示义务：section_affecting_unsupported 必须逐条列出，不能只堆在 JSON 里。
        gaps.append(f"影响参考文献章节判定：{item}")
    for item in coverage.get("issues") or []:
        if isinstance(item, dict):
            message = item.get("message") or item.get("code")
            if message:
                gaps.append(f"解析提示：{message}")
        elif item:
            gaps.append(f"解析提示：{item}")
    return gaps


def _render_warnings(warnings: list[str]) -> str:
    if not warnings:
        return ""
    items = "".join(f"<li>{_esc(item)}</li>" for item in warnings)
    return _section("长内容告警（已完整保留，未截断）", f"<ul>{items}</ul>", "warnings")


_STYLE = """
body{font-family:-apple-system,"Segoe UI","Microsoft YaHei",sans-serif;margin:0;
     padding:24px 32px;color:#1f2328;background:#fff;line-height:1.6;}
h1{font-size:22px;margin:0 0 4px;}
h2{font-size:18px;margin:28px 0 8px;border-bottom:1px solid #d8dee4;padding-bottom:4px;}
h3{font-size:15px;margin:18px 0 6px;}
h4{font-size:14px;margin:12px 0 4px;} h5{font-size:13px;margin:10px 0 4px;}
table{border-collapse:collapse;width:100%;margin:8px 0;font-size:13px;}
th,td{border:1px solid #d8dee4;padding:4px 6px;vertical-align:top;text-align:left;}
th{background:#f6f8fa;}
pre{background:#f6f8fa;border:1px solid #d8dee4;padding:8px;white-space:pre-wrap;
    word-break:break-word;font-size:12px;margin:4px 0;}
.muted{color:#656d76;}
.summary{background:#f6f8fa;border:1px solid #d8dee4;padding:10px 12px;margin:12px 0;}
.finding{border:1px solid #d8dee4;border-radius:6px;padding:8px 12px;margin:12px 0;}
.note{border-left:3px solid #bf8700;background:#fff8c5;padding:8px 12px;margin:12px 0;}
footer{margin-top:32px;color:#656d76;font-size:12px;}
"""


#: 覆盖等级为档 B 时的首部固定警示（不得省略；文案本身不得包含被禁止的覆盖表述）。
LIMITED_COVERAGE_BANNER = (
    "覆盖受限警示（limited_coverage）：G1 判定为档 B（有缺口但已枚举）。"
    "本报告不得被当作完整覆盖或已扫描完毕的证据；未覆盖区域的提示可能缺失，"
    "逐条缺口见「遗留事项与覆盖范围」。"
)

#: 档 C 的首部警示：只能作为草稿使用。
INSUFFICIENT_COVERAGE_BANNER = (
    "覆盖不足警示（档 C）：覆盖声明未通过校验或未枚举缺口，本报告只能是草稿，"
    "不得作为终版使用；未覆盖区域的提示可能缺失。"
)

#: 全文禁止的覆盖类表述（渲染后自检，命中即拒绝发布）。
_FORBIDDEN_COVERAGE_CLAIMS = (
    "全文已扫描",
    "全文覆盖",
    "全文已覆盖",
    "已扫描全文",
    "覆盖了全文",
)


#: 报告状态不得被当作审核结论：这些措辞一旦出现在正文即拒绝发布。
_FORBIDDEN_APPROVAL_CLAIMS = ("审核通过", "检查合格")


def _assert_no_coverage_claims(html_text: str) -> None:
    hits = [item for item in _FORBIDDEN_COVERAGE_CLAIMS if item in html_text]
    if hits:
        raise ReportError(
            "报告正文出现被禁止的覆盖类表述（会误导读者以为已覆盖全文）："
            + "、".join(hits)
        )


def _assert_no_approval_claims(html_text: str) -> None:
    hits = [item for item in _FORBIDDEN_APPROVAL_CLAIMS if item in html_text]
    if hits:
        raise ReportError(
            "报告正文出现被禁止的审核结论类表述（报告状态不是审核结论）："
            + "、".join(hits)
        )


def _coverage_banner(gate: dict) -> str:
    band = (gate or {}).get("coverage_band")
    if band == G1_BAND_B:
        return f'<div class="note">{_esc(LIMITED_COVERAGE_BANNER)}</div>'
    if band == G1_BAND_C:
        return f'<div class="note">{_esc(INSUFFICIENT_COVERAGE_BANNER)}</div>'
    return ""


def render_html(
    data: dict,
    gate: dict,
    *,
    generated_at: str,
    ref_state_json: str,
    report_status: str,
    snapshot_sha256_note: str = "",
) -> str:
    """渲染自包含 HTML（不引用任何外部资源与脚本）。"""

    document = data.get("document") or {}
    project = data.get("project") or {}
    batch = data.get("batch") or {}
    counts = _counts(data)
    warnings = _long_field_warnings(data)
    batch_id = batch.get("id")
    watermark = int(data.get("watermark") or 0)
    verification_summary = _verification_summary(data)
    workflow_summary = _workflow_summary(data)
    status_dimensions = _status_dimensions(data, gate, report_status)
    status_meaning = (
        REPORT_FINAL_MEANING_TEXT
        if report_status == "final"
        else REPORT_DRAFT_MEANING_TEXT
    )

    summary_rows = [
        ["报告状态", _esc(REPORT_STATUS_LABELS.get(report_status, report_status))],
        ["报告状态含义", _esc(status_meaning)],
        ["文献核验状态汇总", _esc(_verification_counts_text(verification_summary))],
        ["审查流程状态汇总", _esc(_workflow_counts_text(workflow_summary))],
        ["覆盖等级（G1）", _esc(
            G1_BAND_LABELS.get(gate.get("coverage_band"), "未判定")
            + ("｜limited_coverage" if gate.get("limited_coverage") else "")
        )],
        ["生成时间（UTC）", _esc(generated_at)],
        ["项目", f"#{_esc(project.get('id'))} {_esc(project.get('title'))}"],
        ["document_id", _esc(document.get("id"))],
        ["documents.sha256（内容标识，非版本号）", _esc(document.get("sha256"))],
        ["review_event_watermark", _esc(watermark)],
        ["verification_batch_id", _esc(batch_id)],
        ["正文引用一致性", _esc(document.get("citation_sync"))],
        ["参考文献章节一致性", _esc(document.get("reference_list_sync"))],
        ["计数", _esc(
            f"有效文献 {counts['references']} 条；Finding {counts['findings']} 条"
            f"（未关闭 {counts['findings_unresolved']} 条）；"
            f"回应/结论 {counts['reviews']} 条；附件 {counts['attachments']} 个"
        )],
    ]

    meta = {
        "report_status": report_status,
        "generated_at": generated_at,
        "project_id": project.get("id"),
        "project_title": project.get("title"),
        "document_id": document.get("id"),
        "document_sha256": document.get("sha256"),
        "review_event_watermark": watermark,
        "verification_batch_id": batch_id,
        "reference_count": counts["references"],
        "citation_sync": document.get("citation_sync"),
        "reference_list_sync": document.get("reference_list_sync"),
        "counts": counts,
        "gate": gate,
        "g1_verdict": gate.get("g1"),
        "g1_reason_codes": gate.get("g1_reason_codes") or [],
        "coverage_band": gate.get("coverage_band"),
        "limited_coverage": bool(gate.get("limited_coverage")),
        "sha256_note": snapshot_sha256_note,
        "verification_summary": verification_summary,
        "workflow_summary": workflow_summary,
        "status_dimensions": status_dimensions,
        "b_line_no_fingerprint_disclosure": B_LINE_NO_FINGERPRINT_DISCLOSURE,
        "zero_references": bool(verification_summary.get("zero_references")),
    }

    boundary = "".join(
        f"<li>{html.escape(_plain_text(line.lstrip('- ')), quote=True)}</li>"
        for line in BOUNDARY_TEXT.splitlines()
        if line.strip()
    )

    body = "".join(
        [
            _coverage_banner(gate),
            '<div class="summary">',
            _table(["项目", "值"], summary_rows),
            "</div>",
            _render_status_dimensions(data, gate, report_status),
            '<div class="note">本文件为自包含固定快照：打开不读取数据库、不发起网络请求；'
            "历史报告只读原文件，文件缺失或哈希不符时必须提示“快照异常，非原报告”。</div>",
            _section("报告门禁（PDR 12.6）", _render_gate(gate), "gate"),
            _section("文档信息", _render_document(document), "document"),
            _section("参考文献与核验信息", _render_references(data), "references"),
            _section("机器结论人工复核（D7 B 线）", _render_human_review(data), "confirmations"),
            _section("审查提示与证据（Finding）", _render_findings(data, gate), "findings"),
            _section("审计时间线", _render_timeline(data), "timeline"),
            _section("遗留事项与覆盖范围", _render_unresolved(data), "unresolved"),
            _render_warnings(warnings),
            _section("边界与限制", f"<ul>{boundary}</ul>", "boundary"),
            f"<footer>PaperProof · 证据报告快照 · 生成时间 {_esc(generated_at)} · "
            f"事件水位 {_esc(watermark)}</footer>",
        ]
    )

    html_text = (
        "<!DOCTYPE html>\n"
        '<html lang="zh-CN"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        f"<title>PaperProof 证据报告 · 项目 {_esc(project.get('id'))} · "
        f"{_esc(REPORT_STATUS_LABELS.get(report_status, report_status))}</title>"
        f"<style>{_STYLE}</style></head><body>"
        f"<h1>PaperProof 证据报告</h1>"
        f'<p class="muted">项目 #{_esc(project.get("id"))} · {_esc(project.get("title"))} · '
        f"{_esc(REPORT_STATUS_LABELS.get(report_status, report_status))}</p>"
        f"{body}"
        f'<script type="application/json" id="pp-report-meta">{_json_for_script(meta)}</script>'
        f'<script type="application/json" id="pp-ref-state">{_json_for_script(json.loads(ref_state_json))}</script>'
        "</body></html>\n"
    )
    _assert_no_coverage_claims(html_text)
    _assert_no_approval_claims(html_text)
    return html_text


# ---------------------------------------------------------------- 发布（固定顺序）


def _write_tmp(path: Path, payload: bytes) -> None:
    """写临时文件并 flush + fsync（磁盘落定后才允许重命名）。"""

    with open(path, "wb") as handle:
        handle.write(payload)
        handle.flush()
        os.fsync(handle.fileno())


def _sha256_bytes(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def _readback_check(path: Path, *, data: dict, gate: dict) -> tuple[bool, str]:
    """生成后**真实回读**刚写出的 HTML，比对文档版本、水位、文献条目数与 G1 结论。

    同时覆盖新增的状态语义键（状态维度、文献核验汇总、审查流程汇总、B 线无指纹披露），
    任一不等即 G7 不通过（报告只能出草稿）。回读失败不猜测原因，只如实列出差异项。
    """

    document = data.get("document") or {}
    watermark = int(data.get("watermark") or 0)
    reference_count = len(data.get("references") or [])
    batch = data.get("batch") or {}
    g1 = (gate.get("g1") or {})
    expected_verification = _verification_summary(data)
    expected_workflow = _workflow_summary(data)
    expected_dimensions = _status_dimensions(
        data, gate or {}, (gate or {}).get("status") or "draft"
    )

    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        return False, f"生成后回读校验不通过：无法读取刚写入的文件（{exc}）"

    meta_match = re.search(
        r'<script type="application/json" id="pp-report-meta">(.*?)</script>', text, re.S
    )
    ref_match = re.search(
        r'<script type="application/json" id="pp-ref-state">(.*?)</script>', text, re.S
    )
    if meta_match is None or ref_match is None:
        return False, "生成后回读校验不通过：快照内嵌结构化 JSON 缺失"

    try:
        meta = json.loads(meta_match.group(1))
        ref_state = json.loads(ref_match.group(1))
    except ValueError as exc:
        return False, f"生成后回读校验不通过：内嵌 JSON 无法解析（{exc}）"

    problems: list[str] = []
    if meta.get("document_sha256") != document.get("sha256"):
        problems.append(
            f"文档版本不一致（快照 {meta.get('document_sha256')} ≠ 本轮 {document.get('sha256')}）"
        )
    if meta.get("document_id") != document.get("id"):
        problems.append(f"document_id 不一致（{meta.get('document_id')} ≠ {document.get('id')}）")
    def _as_int(value):
        return value if _is_plain_int(value) else None

    if _as_int(meta.get("review_event_watermark")) != watermark:
        problems.append(
            f"事件水位不一致（快照 {meta.get('review_event_watermark')} ≠ 本轮 {watermark}）"
        )
    if _as_int(ref_state.get("review_event_watermark")) != watermark:
        problems.append(
            "文献状态块的事件水位不一致"
            f"（{ref_state.get('review_event_watermark')} ≠ {watermark}）"
        )
    if meta.get("verification_batch_id") != batch.get("id"):
        problems.append(
            f"批次标识不一致（快照 {meta.get('verification_batch_id')} ≠ {batch.get('id')}）"
        )
    if len(ref_state.get("references") or []) != reference_count:
        problems.append(
            f"文献条目数不一致（快照 {len(ref_state.get('references') or [])} ≠ 本轮 {reference_count}）"
        )
    embedded_g1 = ref_state.get("g1_verdict") or {}
    if bool(embedded_g1.get("passed")) != bool(g1.get("passed")) or embedded_g1.get(
        "band"
    ) != g1.get("band"):
        problems.append(
            f"G1 结论不一致（快照 {embedded_g1.get('band')}/{embedded_g1.get('passed')} "
            f"≠ 本轮 {g1.get('band')}/{g1.get('passed')}）"
        )
    if meta.get("verification_summary") != expected_verification:
        problems.append("文献核验汇总不一致（pp-report-meta.verification_summary）")
    if meta.get("workflow_summary") != expected_workflow:
        problems.append("审查流程汇总不一致（pp-report-meta.workflow_summary）")
    if meta.get("status_dimensions") != expected_dimensions:
        problems.append("状态维度不一致（pp-report-meta.status_dimensions）")
    if meta.get("b_line_no_fingerprint_disclosure") != B_LINE_NO_FINGERPRINT_DISCLOSURE:
        problems.append(
            "B 线无指纹披露不一致（pp-report-meta.b_line_no_fingerprint_disclosure）"
        )
    if ref_state.get("verification_summary") != expected_verification:
        problems.append("文献核验汇总不一致（pp-ref-state.verification_summary）")
    if ref_state.get("workflow_summary") != expected_workflow:
        problems.append("审查流程汇总不一致（pp-ref-state.workflow_summary）")
    if ref_state.get("status_dimensions") != expected_dimensions:
        problems.append("状态维度不一致（pp-ref-state.status_dimensions）")
    if ref_state.get("b_line_no_fingerprint_disclosure") != B_LINE_NO_FINGERPRINT_DISCLOSURE:
        problems.append(
            "B 线无指纹披露不一致（pp-ref-state.b_line_no_fingerprint_disclosure）"
        )

    if problems:
        return False, "生成后回读校验不通过：" + "；".join(problems)
    return True, (
        "生成后回读校验通过：document_version="
        f"{document.get('sha256')}，review_event_watermark={watermark}，"
        f"文献条目数={reference_count}，"
        f"G1={G1_BAND_LABELS.get(g1.get('band'), g1.get('band'))}"
        f"（{'通过' if g1.get('passed') else '不通过'}）；"
        "状态维度/文献核验汇总/审查流程汇总/B 线无指纹披露回读一致"
    )


def generate_report(
    project_id: int,
    *,
    db_path: Path | str | None = None,
    reports_dir: Path | str | None = None,
) -> dict:
    """生成并登记一份固定快照；成功才返回，失败必须明确抛错。

    顺序严格固定：取数 → 门禁 → 渲染 → 写 ``.tmp`` → flush+fsync → 校验 →
    确认目标不存在后 ``os.replace`` → 重读算 sha256 → 全部校验通过才 INSERT。
    """

    if not isinstance(project_id, int) or isinstance(project_id, bool):
        raise ValueError("project_id 必须为整数")

    config.assert_mutation_allowed("生成证据报告快照")

    generated_at = _utc_now()
    data = collect_report_data(project_id, db_path=db_path)
    document = data.get("document")
    if document is None:
        raise ReportError("该项目尚未上传 DOCX，无法生成证据报告")

    document_sha256 = document.get("sha256") or ""
    if not _DOCUMENT_SHA256.match(document_sha256):
        raise ReportError(
            f"文档内容标识异常（应为 64 位十六进制），拒绝写入快照：{document_sha256!r}"
        )

    gate = evaluate_gate(data)
    data["g1"] = gate["g1"]
    ref_state_json = _ref_state_json(data, gate)
    html_text = render_html(
        data,
        gate,
        generated_at=generated_at,
        ref_state_json=ref_state_json,
        report_status=gate["status"],
    )
    payload = html_text.encode("utf-8")
    if not payload:
        raise ReportError("报告渲染结果为空，拒绝写入快照")

    root = _reports_root(reports_dir)
    root.mkdir(parents=True, exist_ok=True)
    relative = f"{int(project_id)}/{_snapshot_key()}.html"
    path = _resolve_snapshot_path(relative, root)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")

    try:
        _write_tmp(tmp, payload)
    except OSError as exc:
        tmp.unlink(missing_ok=True)
        raise ReportError(f"报告文件写入失败：{relative}（{exc}）") from exc

    # G7 真实回读校验：读回刚写出的文件，比对文档版本 / 水位 / 文献条目数 / G1 结论。
    readback_ok, readback_detail = _readback_check(tmp, data=data, gate=gate)
    if not readback_ok:
        # fail-closed：一旦检测到不一致，本次快照的 G7 永久为不通过（只能出草稿）；
        # 重渲染只为产出自身一致的快照文件（把 G7 不通过写进正文），不用于“洗掉”失败。
        gate = _apply_readback(gate, False, readback_detail)
        ref_state_json = _ref_state_json(data, gate)
        html_text = render_html(
            data,
            gate,
            generated_at=generated_at,
            ref_state_json=ref_state_json,
            report_status=gate["status"],
        )
        payload = html_text.encode("utf-8")
        try:
            _write_tmp(tmp, payload)
        except OSError as exc:
            tmp.unlink(missing_ok=True)
            raise ReportError(f"报告文件写入失败：{relative}（{exc}）") from exc
        second_ok, second_detail = _readback_check(tmp, data=data, gate=gate)
        detail = readback_detail if second_ok else f"{readback_detail}；{second_detail}"
        gate = _apply_readback(gate, False, detail)
    else:
        gate = _apply_readback(gate, True, readback_detail)

    placed = False
    try:
        if tmp.stat().st_size != len(payload):
            raise ReportError(f"报告文件写入不完整：{relative}（大小与渲染结果不一致）")
        if path.exists():
            raise ReportError(f"报告快照目标已存在，拒绝覆盖：{relative}")
        os.replace(tmp, path)
        placed = True
        actual_sha256 = _sha256_bytes(path.read_bytes())
        if actual_sha256 != _sha256_bytes(payload):
            raise ReportError(f"报告文件校验失败：{relative}（落盘内容与渲染结果不一致）")
    except BaseException:
        tmp.unlink(missing_ok=True)
        if placed:
            try:
                path.unlink(missing_ok=True)
            except OSError as cleanup_exc:
                logger.error(
                    "报告快照发布后校验失败且无法清理文件：path=%s error=%s",
                    relative,
                    cleanup_exc,
                )
        raise

    batch = data.get("batch") or {}
    fields = {
        "project_id": int(project_id),
        "document_id": int(document["id"]),
        "verification_batch_id": batch.get("id"),
        "report_status": gate["status"],
        "generated_at": generated_at,
        "snapshot_path": relative,
        "sha256": actual_sha256,
        "document_version": document_sha256,
        "review_event_watermark": int(data.get("watermark") or 0),
        "ref_state_json": ref_state_json,
        "citation_sync_snapshot": str(document.get("citation_sync") or "unknown"),
        "reference_list_sync_snapshot": str(
            document.get("reference_list_sync") or "unknown"
        ),
    }
    try:
        snapshot_id = db.write_transaction(
            lambda conn: report_repo.insert_snapshot(conn, **fields),
            db_path=db_path,
        )
    except BaseException as exc:
        # 只清理本次写入的文件；绝不允许「库有记录、盘无文件」。
        try:
            path.unlink(missing_ok=True)
        except OSError as cleanup_exc:
            logger.error(
                "报告快照登记失败且无法清理孤立文件：path=%s 原因=%s 错误=%s",
                relative,
                exc,
                cleanup_exc,
            )
        raise ReportError(
            f"报告快照登记失败（文件 {relative} 已尝试清理；若目录内仍存在该文件，"
            f"请人工确认）：{exc}"
        ) from exc

    return {
        "snapshot_id": snapshot_id,
        "report_status": gate["status"],
        "status_label": gate["status_label"],
        "snapshot_path": relative,
        "path": str(path),
        "sha256": actual_sha256,
        "generated_at": generated_at,
        "review_event_watermark": int(data.get("watermark") or 0),
        "document_id": int(document["id"]),
        "document_version": document_sha256,
        "verification_batch_id": batch.get("id"),
        "gate": gate,
        "warnings": _long_field_warnings(data),
        "content": payload,
    }


# ---------------------------------------------------------------- 历史读取与异常分类


def _load_snapshot_content(
    path: Path, expected_sha256: str
) -> tuple[str, bytes | None, str]:
    try:
        content = path.read_bytes()
    except FileNotFoundError:
        return (
            SNAPSHOT_STATUS_FILE_MISSING,
            None,
            "快照异常，非原报告：报告文件缺失（数据库记录仍保留，未自动重建）",
        )
    except OSError as exc:
        return (
            SNAPSHOT_STATUS_UNREADABLE,
            None,
            f"快照异常，非原报告：报告文件不可读（{exc}）",
        )
    actual = _sha256_bytes(content)
    if actual != (expected_sha256 or ""):
        return (
            SNAPSHOT_STATUS_HASH_MISMATCH,
            None,
            "快照异常，非原报告：文件内容哈希与快照记录不一致",
        )
    return SNAPSHOT_STATUS_OK, content, ""


def _check_record(record: dict, reports_dir: Path | str | None = None) -> dict:
    """对单条快照记录做**实际文件校验**，返回状态 / 路径 / 内容 / 原因。

    列表展示与单条读取共用此函数，避免「拿 DB 记录直接标正常」。
    """

    result = {
        "status": SNAPSHOT_STATUS_OK,
        "path": None,
        "sha256": None,
        "content": None,
        "message": "",
    }
    try:
        path = _resolve_snapshot_path(record["snapshot_path"], reports_dir)
    except SnapshotPathError as exc:
        result.update(
            status=SNAPSHOT_STATUS_INVALID_PATH,
            message=f"快照异常，非原报告：{exc}",
        )
        return result
    result["path"] = str(path)
    status, content, message = _load_snapshot_content(path, record["sha256"])
    result.update(status=status, content=content, message=message)
    if content is not None:
        result["sha256"] = _sha256_bytes(content)
    return result


def read_snapshot(
    snapshot_id: int,
    *,
    db_path: Path | str | None = None,
    reports_dir: Path | str | None = None,
) -> dict:
    """读取历史快照：只读原文件，不重新生成、不改历史记录。

    返回的 ``status`` 区分四类异常：``file_missing``（有记录无文件）、
    ``hash_mismatch``（哈希不符）、``invalid_path``（路径非法）、
    ``unreadable``（不可读）。异常时不返回内容，避免被当作原报告展示。
    """

    if not isinstance(snapshot_id, int) or isinstance(snapshot_id, bool):
        raise ValueError("snapshot_id 必须为整数")

    record = db.read_transaction(
        lambda conn: report_repo.fetch_snapshot(conn, snapshot_id), db_path=db_path
    )
    if record is None:
        raise ReportNotFoundError(f"报告快照不存在：{snapshot_id}")

    check = _check_record(record, reports_dir)
    return {
        "snapshot": record,
        "status": check["status"],
        "status_label": SNAPSHOT_STATUS_LABELS[check["status"]],
        "path": check["path"],
        "sha256": check["sha256"],
        "content": check["content"],
        "message": check["message"],
    }


def audit_snapshots(
    project_id: int | None = None,
    *,
    db_path: Path | str | None = None,
    reports_dir: Path | str | None = None,
) -> dict:
    """只读审计：四类文件异常 + 快照与当前文档版本的关联校验。

    ``snapshots`` 逐条给出**实际文件校验**后的状态，供页面直接展示；
    不删除、不重建、不改历史记录，只输出可诊断清单。

    关联校验（P0-c）：快照的 ``document_id`` 必须是该项目的当前文档、且
    ``document_version`` 必须等于该文档的 ``documents.sha256``；任一不符即标注
    “该快照不属于当前文档版本”，其门禁结论（final/draft）**不得**当作当前结论。
    """

    records = db.read_transaction(
        lambda conn: report_repo.list_snapshots(conn, project_id), db_path=db_path
    )
    versions = db.read_transaction(
        lambda conn: {
            "current_by_project": {
                int(row[0]): int(row[1])
                for row in conn.execute(
                    """SELECT project_id, id FROM documents
                        WHERE role = 'main' AND is_current = 1"""
                ).fetchall()
            },
            "sha_by_document": {
                int(row[0]): row[1]
                for row in conn.execute("SELECT id, sha256 FROM documents").fetchall()
            },
        },
        db_path=db_path,
    )
    root = _reports_root(reports_dir)
    root_resolved = root.resolve()
    known: set[Path] = set()
    issues: list[dict] = []
    snapshots: list[dict] = []

    for record in records:
        check = _check_record(record, root)
        current_document_id = versions["current_by_project"].get(int(record["project_id"]))
        document_sha = versions["sha_by_document"].get(int(record["document_id"]))
        belongs = current_document_id == int(record["document_id"])
        version_matches = document_sha is not None and record["document_version"] == document_sha
        if not belongs:
            version_message = (
                "该快照不属于当前文档版本"
                f"（快照 document_id={record['document_id']}，当前 document_id={current_document_id}）；"
                "其门禁结论不作为当前结论"
            )
        elif not version_matches:
            version_message = (
                "该快照不属于当前文档版本（document_version 与 documents.sha256 不一致）；"
                "其门禁结论不作为当前结论"
            )
        else:
            version_message = ""
        snapshots.append(
            {
                "id": record["id"],
                "project_id": record["project_id"],
                "document_id": record["document_id"],
                "report_status": record["report_status"],
                "generated_at": record["generated_at"],
                "snapshot_path": record["snapshot_path"],
                "sha256": record["sha256"],
                "document_version": record["document_version"],
                "review_event_watermark": record["review_event_watermark"],
                "verification_batch_id": record["verification_batch_id"],
                "belongs_to_current_version": belongs and version_matches,
                "version_message": version_message,
                "current_conclusion": bool(belongs and version_matches),
                "status": check["status"],
                "status_label": SNAPSHOT_STATUS_LABELS[check["status"]],
                "path": check["path"],
                "actual_sha256": check["sha256"],
                "message": check["message"],
            }
        )
        if version_message:
            issues.append(
                {
                    "kind": SNAPSHOT_STATUS_NOT_CURRENT_VERSION,
                    "snapshot_id": record["id"],
                    "snapshot_path": record["snapshot_path"],
                    "message": version_message,
                }
            )
        if check["path"] is not None:
            known.add(Path(check["path"]))
        if check["status"] != SNAPSHOT_STATUS_OK:
            issues.append(
                {
                    "kind": check["status"],
                    "snapshot_id": record["id"],
                    "snapshot_path": record["snapshot_path"],
                    "message": check["message"],
                }
            )

    orphan_files: list[str] = []
    if root_resolved.exists():
        # 孤立文件扫描必须与查询范围一致：按项目审计时只扫描该项目子目录，
        # 否则其他项目的正常快照会被误报为“有文件无记录”。
        scan_root = (
            root_resolved / str(int(project_id)) if project_id is not None else root_resolved
        )
        for item in sorted(scan_root.rglob("*.html")) if scan_root.exists() else []:
            if not item.is_file():
                continue
            if item.resolve() in known:
                continue
            orphan_files.append(item.relative_to(root_resolved).as_posix())
            issues.append(
                {
                    "kind": SNAPSHOT_STATUS_ORPHAN_FILE,
                    "snapshot_id": None,
                    "snapshot_path": orphan_files[-1],
                    "message": "有文件无记录：候选孤立快照文件（未删除、未合并）",
                }
            )

    return {
        "root": str(root_resolved),
        "snapshot_count": len(records),
        "snapshots": snapshots,
        "orphan_files": orphan_files,
        "issues": issues,
        "status_labels": SNAPSHOT_STATUS_LABELS,
    }
