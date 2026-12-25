"""Finding 检测（0.4 Phase 2B）：DOCX 已解析内容 → 候选证据 → ``finding_service`` 持久化。

职责分工（必须保留）：
- 本模块负责**扫描、规则判定、候选与原文证据校验**；
- 持久化、去重、幂等一律交给 ``services.finding_service.create_finding``，
  本模块**不得**直接写 ``findings``。
- 只生成 PDR 5.6 冻结的三种 ``signal_type``；不扩展到自动学术不端判定。
- 解析失败、部分解析、核验失败、编号不可靠等**系统问题**不生成 Finding。
- 覆盖不足时**宁可不出**：宁可漏报，也不凭不完整文本断言。

PDR 依据：
- 5.6「三类规则 finding（2.3 冻结）」：扫描范围、明确不生成项、reason_code 细分；
- 5.6「no_citation_marker 判定（冻结）」：章节集合、段落准入、排除项、结论词、
  豁免、降级、每段每规则 ≤ 1 条、全文上限 20；
- 8.6 ``findings`` 字段语义（``locations_json`` 合并位置、``ref_snapshots_json`` 快照、
  ``snapshot_incomplete``、``quote`` 必须可回查、``reason_code`` 细分）。
"""

from __future__ import annotations

import json
import re
import sqlite3
from pathlib import Path

from database import db
from parsers import reference_parser
from repositories import document_repo, reference_repo
from services import finding_service, sync_service

SIGNAL_DANGLING = "dangling_citation"
SIGNAL_UNCITED = "uncited_reference"
SIGNAL_NO_MARKER = "no_citation_marker"

FINDING_TYPE_STRUCTURE = "citation_structure"
FINDING_TYPE_EVIDENCE = "evidence_gap"

#: PDR 5.6：``no_citation_marker`` 的章节集合（另含学生手动指定章节，本阶段未接入）。
RESULT_SECTION_TITLES = frozenset(
    {
        "结果",
        "实验结果",
        "结果与分析",
        "实验结果与分析",
        "讨论",
        "结论",
        "结论与展望",
        "结语",
        "results",
        "discussion",
        "conclusion",
    }
)

#: PDR 5.6：结论性表达候选词（只做候选筛选，不证明该段是研究结论）。
CONCLUSION_PATTERN = re.compile(
    r"(表明|结果表明|说明|证明了?|验证了|优于|显著提升|显著改善|显著降低|"
    r"提高了?|达到|实现了|outperform|demonstrate|significant)",
    re.IGNORECASE,
)

#: PDR 5.6：候选降级线索（含图表/数据/附录线索时不生成正式提示）。
CLUE_PATTERN = re.compile(
    r"(图\s*\d+|表\s*\d+|Figure\s*\d+|Table\s*\d+|见附录|实验数据|本研究数据)",
    re.IGNORECASE,
)

#: 图表标题行（PDR 5.6 排除项）。
CAPTION_PATTERN = re.compile(r"^(图|表|Figure|Table)\s*\d+", re.IGNORECASE)

_CJK = re.compile(r"[\u4e00-\u9fff]")
_WORD = re.compile(r"[A-Za-z]+")
_HEADING_NUMBER_PREFIX = re.compile(
    r"^(?:第[一二三四五六七八九十百]+[章节]|\d+(?:\.\d+)*)[、.．\s]*"
)

#: PDR 5.6：全文 ``no_citation_marker`` 上限。
NO_MARKER_CAP = 20

#: PDR 5.6：段落准入长度。
NO_MARKER_MIN_CJK_CHARS = 80
NO_MARKER_MIN_EN_WORDS = 40

#: 参考文献条目原文作为证据时的截断长度（避免超长 quote，保持可回查）。
REFERENCE_QUOTE_LIMIT = 500


class DetectionError(ValueError):
    """检测前置条件不满足（如项目尚未上传 DOCX）。"""


def normalize_section_title(title: str | None) -> str:
    """去掉标题编号与空白，供 PDR 冻结章节集合比较。"""

    value = (title or "").replace("\u3000", " ").strip()
    value = _HEADING_NUMBER_PREFIX.sub("", value).strip()
    value = re.sub(r"\s+", "", value)
    return value.lower()


def is_result_section(title: str | None) -> bool:
    return normalize_section_title(title) in RESULT_SECTION_TITLES


#: ``resolve_citations`` 的细分原因文案（PDR 5.6 要求区分这五类）。
DANGLING_REASON_LABELS = {
    "out_of_range": "超出有效编号范围",
    "internal_gap": "有效编号内部缺号",
    "soft_deleted": "对应条目已软删除",
    "empty_text": "对应条目内容为空",
    "illegal_number": "非法编号",
}


def _admitted_length(text: str) -> bool:
    """PDR 5.6：中文 ≥ 80 字符 / 英文 ≥ 40 词。

    PDR 未规定中英混排段落的口径：本实现按**是否含 CJK 字符**二分
    （含中文走 80 字符，纯英文走 40 词），中英混排偏保守——标为待核实。
    """

    if _CJK.search(text):
        return len(text) >= NO_MARKER_MIN_CJK_CHARS
    return len(_WORD.findall(text)) >= NO_MARKER_MIN_EN_WORDS


def _is_pure_numeric(text: str) -> bool:
    return not _CJK.search(text) and not _WORD.search(text)


# ---------------------------------------------------------------- 候选构建（纯函数）


def build_candidates(
    *,
    document: dict,
    detail: dict,
    para_map: list[dict],
    active_rows: list[dict],
) -> dict:
    """把机械检查结果转换为候选 Finding，并做原文证据校验。

    返回 ``{"candidates": [...], "skipped": [...], "notes": [...], "no_marker_truncated": bool}``。
    每个候选带 ``persist`` 与 ``blocked_reason``：不适合持久化的候选仍会出现在结果里，
    保证不静默丢弃。
    """

    document_id = document["id"]
    section = reference_parser.detect_reference_section(para_map)
    section_range = section["paragraph_range"] if section else None

    paragraphs = {p.get("index"): p for p in para_map}
    candidates: list[dict] = []
    skipped: list[dict] = []
    notes: list[str] = []

    numbering_valid = bool(detail["numbering"]["valid"])
    coverage = detail.get("coverage") or {}

    # ---- dangling_citation -------------------------------------------------
    if detail["dangling"]:
        if not numbering_valid:
            skipped.append(
                {
                    "signal_type": SIGNAL_DANGLING,
                    "reason": "numbering_unreliable",
                    "count": len(detail["dangling"]),
                    "message": "系统参考文献编号不完整或重复，编号映射不可靠，不生成引用结构提示",
                }
            )
        else:
            grouped: dict[int, list[dict]] = {}
            for item in detail["dangling"]:
                grouped.setdefault(int(item["paragraph_index"]), []).append(item)
            for paragraph_index in sorted(grouped):
                items = grouped[paragraph_index]
                paragraph = paragraphs.get(paragraph_index)
                reason = _verify_paragraph_evidence(paragraph)
                if reason is not None:
                    skipped.append(
                        {
                            "signal_type": SIGNAL_DANGLING,
                            "reason": reason,
                            "count": len(items),
                            "message": f"段落 {paragraph_index} 的原文证据不可回查，未生成提示",
                        }
                    )
                    continue
                candidates.append(
                    _dangling_candidate(
                        document_id=document_id,
                        paragraph=paragraph,
                        items=items,
                    )
                )

    # ---- uncited_reference -------------------------------------------------
    assessments = detail.get("uncited_assessments") or []
    eligible = [item for item in assessments if item.get("finding_eligible")]
    explanation_connected = bool(
        (detail.get("explanation_link") or {}).get("connected")
    )
    if eligible:
        if not numbering_valid:
            skipped.append(
                {
                    "signal_type": SIGNAL_UNCITED,
                    "reason": "numbering_unreliable",
                    "count": len(eligible),
                    "message": "系统参考文献编号不可靠，不生成未被引用提示",
                }
            )
        else:
            for item in eligible:
                text = (item.get("text") or "").strip()
                reference_id = item.get("reference_id")
                if not text:
                    skipped.append(
                        {
                            "signal_type": SIGNAL_UNCITED,
                            "reason": "evidence_missing",
                            "count": 1,
                            "message": "参考文献条目原文为空，未生成提示",
                        }
                    )
                    continue
                if reference_id is None:
                    skipped.append(
                        {
                            "signal_type": SIGNAL_UNCITED,
                            "reason": "identity_missing",
                            "count": 1,
                            "message": "参考文献缺少稳定身份（reference_id），未生成提示",
                        }
                    )
                    continue
                candidates.append(
                    {
                        "signal_type": SIGNAL_UNCITED,
                        "finding_type": FINDING_TYPE_EVIDENCE,
                        "reason_code": "confirmed_uncited",
                        # 无正文段落定位：PDR 8.6 要求 paragraph_index NOT NULL，
                        # 用 -1 哨兵表示「参考文献条目」，不得伪造正文段落位置。
                        "paragraph_index": finding_service.NO_PARAGRAPH_INDEX,
                        "char_start": None,
                        "char_end": None,
                        "quote": text,
                        "locations": [
                            {
                                "reference_id": reference_id,
                                "seq_no": item.get("seq_no"),
                                "document_id": document_id,
                                "locator": "reference_entry",
                            }
                        ],
                        # PDR 15.3：无引用类 finding 允许空数组，不得编造正文引用快照。
                        "ref_snapshots": [],
                        "snapshot_incomplete": 0,
                        "dedup_identity": f"reference_id:{reference_id}",
                        "section_title": None,
                        "trigger_reason": (
                            f"参考文献第 {item.get('seq_no')} 条未出现在支持范围内的正文引用集合；"
                            "仅表示机械比对结果，不代表该文献未被使用，也不构成学术不端结论"
                            + (
                                ""
                                if explanation_connected
                                else "；学生用途说明链路尚未接通，已说明用途的条目本次未被排除"
                            )
                        ),
                        "persist": True,
                        "blocked_reason": None,
                    }
                )
            notes.append(
                "uncited_reference 使用 paragraph_index = -1 表示「无正文段落定位」，"
                "展示与报告必须渲染为「参考文献条目」，不得显示段落号。"
            )
            if not explanation_connected:
                notes.append(
                    "PDR 5.6 的「学生已说明用途的条目」排除条件尚未接通（说明链路未接入），"
                    "本次可能对已被学生说明的条目生成提示；该条件不计为已实现。"
                )

    # ---- no_citation_marker ------------------------------------------------
    valid_numbers = {
        int(row["seq_no"])
        for row in active_rows
        if row.get("seq_no") is not None
        and (row.get("text") or row.get("raw_text") or "").strip()
    }
    matched_by_paragraph: dict[int, set[int]] = {}
    for occurrence in detail.get("occurrences") or []:
        if occurrence.get("resolve_status") != "matched":
            continue
        matched_by_paragraph.setdefault(int(occurrence["paragraph_index"]), set()).add(
            int(occurrence["ref_number"])
        )

    no_marker_candidates: list[dict] = []
    for paragraph in para_map:
        index = paragraph.get("index")
        text = (paragraph.get("text") or "").strip()
        if section_range and section_range[0] <= index < section_range[1]:
            continue
        if not text or paragraph.get("is_heading"):
            continue
        if not paragraph.get("included_in_content"):
            skipped.append(
                {
                    "signal_type": SIGNAL_NO_MARKER,
                    "reason": "evidence_not_stored",
                    "count": 1,
                    "message": f"段落 {index} 未纳入正文内容，原文证据不可回查",
                }
            )
            continue
        if paragraph.get("has_math"):
            continue  # 公式段
        if not is_result_section(paragraph.get("section_title")):
            continue
        if _is_pure_numeric(text) or CAPTION_PATTERN.match(text):
            continue
        if not _admitted_length(text):
            continue
        matched = matched_by_paragraph.get(index, set())
        if matched & valid_numbers:
            continue  # 豁免：段内含有效引用编号
        if not CONCLUSION_PATTERN.search(text):
            continue
        if CLUE_PATTERN.search(text):
            continue  # 降级：已识别依据候选，不生成正式提示
        no_marker_candidates.append(
            {
                "signal_type": SIGNAL_NO_MARKER,
                "finding_type": FINDING_TYPE_EVIDENCE,
                "reason_code": "no_citation_marker",
                "paragraph_index": index,
                "char_start": 0,
                "char_end": len(text),
                "quote": text,
                "locations": [
                    {
                        "paragraph_index": index,
                        "char_start": 0,
                        "char_end": len(text),
                    }
                ],
                "ref_snapshots": [],
                "snapshot_incomplete": 0,
                "section_title": paragraph.get("section_title"),
                "trigger_reason": (
                    f"该段位于「{paragraph.get('section_title')}」章节，含结论性表达，"
                    "且未检测到有效引用标记或图表/实验数据/附录线索；"
                    "仅反映系统当前识别情况，不代表该段实际缺乏研究依据"
                ),
                "persist": True,
                "blocked_reason": None,
            }
        )

    truncated = len(no_marker_candidates) > NO_MARKER_CAP
    if truncated:
        notes.append(
            f"no_citation_marker 候选超过全文上限 {NO_MARKER_CAP} 条，"
            f"本次仅保留前 {NO_MARKER_CAP} 条；超出部分（{len(no_marker_candidates) - NO_MARKER_CAP} 条）"
            "须向用户说明，不得静默丢弃"
        )
        no_marker_candidates = no_marker_candidates[:NO_MARKER_CAP]
    candidates.extend(no_marker_candidates)

    if not coverage.get("sufficient"):
        notes.append(
            "正文扫描覆盖不足（" + "；".join(coverage.get("reasons") or []) + "），"
            "检测已按段落粒度保守处理：未覆盖段落不出提示"
        )

    return {
        "candidates": candidates,
        "skipped": skipped,
        "notes": notes,
        "no_marker_truncated": truncated,
    }


def _dangling_candidate(*, document_id: int, paragraph: dict, items: list[dict]) -> dict:
    text = paragraph["text"]
    codes = [item["resolve_status"] for item in items]
    kinds = sorted(set(codes))
    reason_code = kinds[0] if len(kinds) == 1 else None
    numbers = sorted({int(item["ref_number"]) for item in items})
    locations = [
        {
            "paragraph_index": int(item["paragraph_index"]),
            "char_start": item.get("char_start"),
            "char_end": item.get("char_end"),
            "ref_number": int(item["ref_number"]),
            "reason_code": item["resolve_status"],
            "raw_token": item.get("raw_token"),
        }
        for item in items
    ]
    snapshots = [
        {
            "reference_id": None,
            "seq_no": number,
            "title": None,
            "document_id": document_id,
            "location": {
                "paragraph_index": int(items[0]["paragraph_index"]),
                "char_start": items[0].get("char_start"),
                "char_end": items[0].get("char_end"),
            },
        }
        for number in numbers
    ]
    detail_text = "、".join(
        f"{int(item['ref_number'])}（{DANGLING_REASON_LABELS.get(item['resolve_status'], item['resolve_status'])}）"
        for item in items
    )
    return {
        "signal_type": SIGNAL_DANGLING,
        "finding_type": FINDING_TYPE_STRUCTURE,
        "reason_code": reason_code,
        "paragraph_index": int(paragraph["index"]),
        "char_start": items[0].get("char_start"),
        "char_end": items[0].get("char_end"),
        "quote": text,
        "locations": locations,
        "ref_snapshots": snapshots,
        # 编号未能映射到有效参考文献 ⇒ 快照不完整（PDR 15.3 不得编造 reference_id）。
        "snapshot_incomplete": 1,
        "section_title": paragraph.get("section_title"),
        "trigger_reason": (
            f"正文引用编号 {detail_text} 不属于当前文档有效编号集合；"
            "仅表示机械映射结果，不代表引用内容虚假或学术不端"
        ),
        "persist": True,
        "blocked_reason": None,
    }


def _verify_paragraph_evidence(paragraph: dict | None) -> str | None:
    """原文证据校验：段落存在、有文本、且已纳入正文内容。返回不合格原因或 ``None``。"""

    if paragraph is None:
        return "paragraph_missing"
    if not (paragraph.get("text") or "").strip():
        return "evidence_missing"
    if not paragraph.get("included_in_content"):
        return "evidence_not_stored"
    return None


# ---------------------------------------------------------------- 读取快照


def _load_snapshot(
    *, project_id: int | None, document_id: int | None, db_path: Path | str | None
) -> dict:
    def _read(conn: sqlite3.Connection) -> dict:
        if document_id is not None:
            document = document_repo.fetch_document(conn, document_id)
        else:
            document = document_repo.fetch_current_document(conn, project_id)
        if document is None:
            return {"document": None}
        para_map = _load_json(document.get("para_map_json"))
        coverage = _load_json(document.get("scan_coverage_json"))
        detail = sync_service.compute_citation_detail(conn, document)
        active_rows = reference_repo.system_entries(conn, document["id"])
        return {
            "document": document,
            "para_map": para_map,
            "coverage": coverage,
            "detail": detail,
            "active_rows": active_rows,
        }

    return db.read_transaction(_read, db_path=db_path)


def _load_json(value: str | None):
    if value is None:
        return None
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return None


# ---------------------------------------------------------------- 对外入口


def detect_for_project(project_id: int, *, db_path: Path | str | None = None) -> dict:
    """检测项目当前文档并持久化 Finding；返回检测摘要。"""

    snapshot = _load_snapshot(project_id=project_id, document_id=None, db_path=db_path)
    if snapshot.get("document") is None:
        raise DetectionError("该项目尚未上传 DOCX，无法执行检测")
    return _run_detection(snapshot, db_path=db_path)


def detect_for_document(document_id: int, *, db_path: Path | str | None = None) -> dict:
    """检测指定文档版本（不要求是当前版本），用于跨版本独立验证与历史补检。"""

    snapshot = _load_snapshot(project_id=None, document_id=document_id, db_path=db_path)
    if snapshot.get("document") is None:
        raise DetectionError(f"文档不存在：{document_id}")
    return _run_detection(snapshot, db_path=db_path)


def _empty_result(document: dict | None) -> dict:
    return {
        "document_id": document["id"] if document else None,
        "project_id": document["project_id"] if document else None,
        "parse_status": document["parse_status"] if document else None,
        "skipped_reason": None,
        "detected": {SIGNAL_DANGLING: 0, SIGNAL_UNCITED: 0, SIGNAL_NO_MARKER: 0},
        "created": 0,
        "created_by_signal": {SIGNAL_DANGLING: 0, SIGNAL_UNCITED: 0, SIGNAL_NO_MARKER: 0},
        "existing": 0,
        "errors": [],
        "skipped": [],
        "notes": [],
        "candidates": [],
        "no_marker_truncated": False,
    }


def _run_detection(snapshot: dict, *, db_path: Path | str | None) -> dict:
    document = snapshot["document"]
    result = _empty_result(document)

    # 系统问题（解析失败/未完成/部分解析）一律不生成学术问题 Finding。
    if document["parse_status"] != "success":
        result["skipped_reason"] = f"parse_status_{document['parse_status']}"
        result["notes"].append(
            f"文档解析状态为 {document['parse_status']}，覆盖不足，本次不生成任何学术问题提示"
        )
        return result

    para_map = snapshot.get("para_map")
    coverage = snapshot.get("coverage")
    if not isinstance(para_map, list) or not isinstance(coverage, dict):
        result["skipped_reason"] = "metadata_unavailable"
        result["notes"].append("缺少段落映射或覆盖声明，无法检测")
        return result

    built = build_candidates(
        document=document,
        detail=snapshot["detail"],
        para_map=para_map,
        active_rows=snapshot["active_rows"],
    )
    result["skipped"] = built["skipped"]
    result["notes"].extend(built["notes"])
    result["no_marker_truncated"] = built["no_marker_truncated"]
    result["candidates"] = built["candidates"]

    for candidate in built["candidates"]:
        signal = candidate["signal_type"]
        result["detected"][signal] += 1
        if not candidate["persist"]:
            result["skipped"].append(
                {
                    "signal_type": signal,
                    "reason": candidate["blocked_reason"],
                    "count": 1,
                    "message": "已识别但未持久化（待核实）",
                }
            )
            continue
        try:
            outcome = finding_service.create_finding(
                project_id=document["project_id"],
                document_id=document["id"],
                finding_type=candidate["finding_type"],
                signal_type=signal,
                reason_code=candidate["reason_code"],
                section_title=candidate["section_title"],
                paragraph_index=candidate["paragraph_index"],
                char_start=candidate["char_start"],
                char_end=candidate["char_end"],
                quote=candidate["quote"],
                trigger_reason=candidate["trigger_reason"],
                detection_source="rule_baseline",
                locations=candidate["locations"],
                ref_snapshots=candidate["ref_snapshots"],
                snapshot_incomplete=bool(candidate["snapshot_incomplete"]),
                dedup_identity=candidate.get("dedup_identity"),
                db_path=db_path,
            )
        except Exception as exc:  # noqa: BLE001 - 单条失败不得中断整次检测
            result["errors"].append(
                {
                    "signal_type": signal,
                    "paragraph_index": candidate["paragraph_index"],
                    "error": f"{type(exc).__name__}: {exc}",
                }
            )
            continue
        if outcome["created"]:
            result["created"] += 1
            result["created_by_signal"][signal] += 1
        else:
            result["existing"] += 1

    return result
