"""Detection（0.4 Phase 2B）：三种规则正反例、证据校验、幂等、跨版本、解析状态、集成。

所有用例使用隔离临时库与构造的解析产物（``para_map`` / ``scan_coverage``）；
其中一个用例走**真实 DOCX → 解析 → 检测 → finding_service** 的完整链路。
"""

from __future__ import annotations

import json

import pytest
from docx import Document
import io

from parsers import docx_parser
from services import detection_service, finding_service

MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


# ---------------------------------------------------------------- 构造工具


def _para(
    index: int,
    text: str,
    *,
    section_title: str | None = None,
    is_heading: bool = False,
    included: bool = True,
    has_math: bool = False,
) -> dict:
    return {
        "index": index,
        "text": text,
        "char_start": None,
        "char_end": None,
        "style": "Heading 1" if is_heading else None,
        "is_heading": is_heading,
        "heading_level": 1 if is_heading else None,
        "section_title": section_title,
        "has_textbox": False,
        "has_math": has_math,
        "has_footnote": False,
        "has_superscript_number": False,
        "superscript_tokens": [],
        "included_in_content": included,
        "source": "paragraph",
    }


def _coverage(para_map: list[dict]) -> dict:
    return {
        "declared": True,
        "paragraph_count": len(para_map),
        "scanned_paragraphs": sum(1 for p in para_map if p["included_in_content"]),
        "content_truncated": False,
        "unsupported": {},
        "table_blocks": [],
        "global_uncovered": [],
        "section_affecting_unsupported": [],
        "section_coverage_sufficient": True,
        "reference_section_detected": False,
        "reference_section_range": None,
        "issues": [],
    }


def _content_text(para_map: list[dict]) -> str:
    return "\n".join(p["text"] for p in para_map if p["included_in_content"])


def _project(conn, title: str = "检测项目") -> int:
    return conn.execute(
        "INSERT INTO projects(title, is_demo) VALUES (?, 1)", (title,)
    ).lastrowid


def _document(
    conn,
    project_id: int,
    *,
    para_map: list[dict],
    coverage: dict | None = None,
    parse_status: str = "success",
    stored_key: str | None = None,
    promote: bool = True,
) -> int:
    if promote:
        conn.execute(
            """UPDATE documents SET is_current = 0
               WHERE project_id = ? AND role = 'main' AND is_current = 1""",
            (project_id,),
        )
    return conn.execute(
        """INSERT INTO documents(project_id, original_filename, stored_key, mime_type,
                                 file_ext, file_size, sha256, parse_status, content_text,
                                 para_map_json, scan_coverage_json)
           VALUES (?, 'a.docx', ?, ?, 'docx', 10, ?, ?, ?, ?, ?)""",
        (
            project_id,
            stored_key or f"key-{project_id}-{len(para_map)}-{parse_status}",
            MIME,
            f"sha-{stored_key or project_id}-{len(para_map)}",
            parse_status,
            _content_text(para_map),
            json.dumps(para_map, ensure_ascii=False),
            json.dumps(coverage or _coverage(para_map), ensure_ascii=False),
        ),
    ).lastrowid


def _refs(conn, project_id: int, document_id: int, texts: list[str]) -> list[int]:
    ids = []
    for seq, text in enumerate(texts, start=1):
        ids.append(
            conn.execute(
                """INSERT INTO "references"(project_id, document_id, seq_no, raw_text, origin)
                   VALUES (?, ?, ?, ?, 'auto')""",
                (project_id, document_id, seq, text),
            ).lastrowid
        )
    return ids


def _findings(conn, document_id: int, signal_type: str | None = None) -> list[dict]:
    conn.row_factory = None
    sql = "SELECT * FROM findings WHERE document_id = ?"
    params: list = [document_id]
    if signal_type:
        sql += " AND signal_type = ?"
        params.append(signal_type)
    sql += " ORDER BY id"
    rows = conn.execute(sql, tuple(params)).fetchall()
    columns = [d[0] for d in conn.execute("SELECT * FROM findings LIMIT 1").description]
    return [dict(zip(columns, row)) for row in rows]


LONG_CN = (
    "本研究通过对比实验系统验证了所提方法在准确率、召回率、稳定性与运行效率等多个维度上的有效性，"
    "实验结果表明该方法在全部公开数据集上均优于现有基线方法，并且在参数扰动与不同随机种子下保持一致，"
    "说明其具备较好的泛化能力、鲁棒性与工程可用性，可为后续研究提供可靠参考依据。"
)

NO_KEYWORD_CN = (
    "本研究对数据采集流程做了完整记录，并对各个环节的执行情况进行了详细整理、核对与归档保存，"
    "同时对参与人员进行了统一培训，对设备状态进行了定期巡检，对记录格式进行了统一规范，"
    "对历史资料进行了重新扫描与分类编号，相关工作在多个场景中重复执行并留存了过程材料。"
)


def _result_section_paragraph(index: int, section_title: str, text: str) -> dict:
    return _para(index, text, section_title=section_title)


# ---------------------------------------------------------------- 规则一：dangling_citation


def test_dangling_positive_creates_finding(conn, db_path):
    pid = _project(conn)
    para_map = [
        _para(0, "1 引言", section_title="引言", is_heading=True),
        _para(1, "[7] 该方法在实验中表现稳定。", section_title="引言"),
    ]
    did = _document(conn, pid, para_map=para_map)
    _refs(conn, pid, did, ["[1] A", "[2] B", "[3] C"])

    result = detection_service.detect_for_project(pid, db_path=db_path)
    assert result["created_by_signal"]["dangling_citation"] == 1
    assert result["detected"]["dangling_citation"] == 1
    assert result["skipped_reason"] is None

    finding = _findings(conn, did)[0]
    assert finding["signal_type"] == "dangling_citation"
    assert finding["finding_type"] == "citation_structure"
    assert finding["reason_code"] == "out_of_range"
    assert finding["paragraph_index"] == 1
    assert finding["quote"] == "[7] 该方法在实验中表现稳定。"
    assert finding["status"] == "open"
    assert finding["detection_source"] == "rule_baseline"
    assert finding["snapshot_incomplete"] == 1

    locations = json.loads(finding["locations_json"])
    assert locations[0]["ref_number"] == 7
    assert locations[0]["reason_code"] == "out_of_range"
    snapshots = json.loads(finding["ref_snapshots_json"])
    assert snapshots[0]["seq_no"] == 7
    assert snapshots[0]["reference_id"] is None, "不得编造 reference_id"


def test_dangling_negative_when_number_is_valid(conn, db_path):
    pid = _project(conn)
    para_map = [_para(0, "[2] 有效引用。", section_title="引言")]
    did = _document(conn, pid, para_map=para_map)
    _refs(conn, pid, did, ["[1] A", "[2] B", "[3] C"])

    result = detection_service.detect_for_project(pid, db_path=db_path)
    assert result["created_by_signal"]["dangling_citation"] == 0
    assert _findings(conn, did, "dangling_citation") == []


def test_dangling_negative_year_like(conn, db_path):
    pid = _project(conn)
    para_map = [_para(0, "[2020] 这不是引用。", section_title="引言")]
    did = _document(conn, pid, para_map=para_map)
    _refs(conn, pid, did, ["[1] A"])

    result = detection_service.detect_for_project(pid, db_path=db_path)
    assert result["created_by_signal"]["dangling_citation"] == 0
    assert _findings(conn, did, "dangling_citation") == []


def test_dangling_negative_toc_line(conn, db_path):
    pid = _project(conn)
    para_map = [_para(0, "参考文献 ........ 12", section_title="目录")]
    did = _document(conn, pid, para_map=para_map)
    _refs(conn, pid, did, ["[1] A"])

    assert (
        detection_service.detect_for_project(pid, db_path=db_path)["created_by_signal"][
            "dangling_citation"
        ]
        == 0
    )
    assert _findings(conn, did, "dangling_citation") == []


def test_dangling_negative_reference_section_excluded(conn, db_path):
    pid = _project(conn)
    para_map = [
        _para(0, "参考文献", section_title="参考文献", is_heading=True),
        _para(1, "[9] 张三. 论文. 2020.", section_title="参考文献"),
    ]
    did = _document(conn, pid, para_map=para_map)
    _refs(conn, pid, did, ["[1] A"])

    assert (
        detection_service.detect_for_project(pid, db_path=db_path)["created_by_signal"][
            "dangling_citation"
        ]
        == 0
    )
    assert _findings(conn, did, "dangling_citation") == []


def test_dangling_merges_multiple_numbers_in_one_paragraph(conn, db_path):
    pid = _project(conn)
    para_map = [_para(0, "[5] 与 [8] 均不存在。", section_title="引言")]
    did = _document(conn, pid, para_map=para_map)
    _refs(conn, pid, did, ["[1] A", "[2] B"])

    result = detection_service.detect_for_project(pid, db_path=db_path)
    assert result["created_by_signal"]["dangling_citation"] == 1, (
        "同段多条仍应合并为一条 finding（保留全部位置）"
    )
    finding = _findings(conn, did)[0]
    locations = json.loads(finding["locations_json"])
    assert sorted(item["ref_number"] for item in locations) == [5, 8]
    assert finding["reason_code"] == "out_of_range"


def test_dangling_skipped_when_evidence_not_in_content(conn, db_path):
    pid = _project(conn)
    para_map = [_para(0, "[7] 段落未纳入正文内容。", section_title="引言", included=False)]
    did = _document(conn, pid, para_map=para_map)
    _refs(conn, pid, did, ["[1] A"])

    result = detection_service.detect_for_project(pid, db_path=db_path)
    assert result["created_by_signal"]["dangling_citation"] == 0
    assert any(item["reason"] == "evidence_not_stored" for item in result["skipped"])
    assert _findings(conn, did, "dangling_citation") == []


def test_dangling_skipped_when_numbering_unreliable():
    """编号不可靠时不生成提示：直接验证候选构建的跳过分支（不依赖不可构造的库状态）。"""

    document = {"id": 1, "project_id": 1, "parse_status": "success"}
    detail = {
        "dangling": [
            {"paragraph_index": 1, "char_start": 0, "char_end": 3, "ref_number": 9, "resolve_status": "out_of_range"}
        ],
        "numbering": {"valid": False, "issues": [{"code": "numbering_duplicate"}], "active_count": 2},
        "coverage": {"sufficient": True, "reasons": []},
        "uncited_assessments": [],
        "occurrences": [],
    }
    para_map = [_para(0, "占位", section_title="引言"), _para(1, "[9] 正文", section_title="引言")]
    built = detection_service.build_candidates(
        document=document, detail=detail, para_map=para_map, active_rows=[]
    )
    assert built["candidates"] == []
    assert built["skipped"][0]["reason"] == "numbering_unreliable"


# ---------------------------------------------------------------- 规则二：no_citation_marker


def test_no_marker_positive(conn, db_path):
    pid = _project(conn)
    para_map = [
        _para(0, "结果与分析", section_title="结果与分析", is_heading=True),
        _result_section_paragraph(1, "结果与分析", LONG_CN),
    ]
    did = _document(conn, pid, para_map=para_map)
    _refs(conn, pid, did, ["[1] A"])

    result = detection_service.detect_for_project(pid, db_path=db_path)
    assert result["created_by_signal"]["no_citation_marker"] == 1
    finding = _findings(conn, did, "no_citation_marker")[0]
    assert finding["signal_type"] == "no_citation_marker"
    assert finding["finding_type"] == "evidence_gap"
    assert finding["quote"] == LONG_CN
    assert finding["section_title"] == "结果与分析"
    assert finding["ref_snapshots_json"] == "[]"
    assert "不代表该段实际缺乏研究依据" in finding["trigger_reason"]


def test_no_marker_negative_with_figure_clue(conn, db_path):
    pid = _project(conn)
    para_map = [
        _para(0, "结果与分析", section_title="结果与分析", is_heading=True),
        _result_section_paragraph(1, "结果与分析", LONG_CN + "该结论见图3所示。"),
    ]
    did = _document(conn, pid, para_map=para_map)
    _refs(conn, pid, did, ["[1] A"])

    result = detection_service.detect_for_project(pid, db_path=db_path)
    assert result["created_by_signal"]["no_citation_marker"] == 0
    assert _findings(conn, did, "no_citation_marker") == []


def test_no_marker_negative_with_valid_citation(conn, db_path):
    pid = _project(conn)
    para_map = [
        _para(0, "结果与分析", section_title="结果与分析", is_heading=True),
        _result_section_paragraph(1, "结果与分析", LONG_CN + "这与已有研究一致[1]。"),
    ]
    did = _document(conn, pid, para_map=para_map)
    _refs(conn, pid, did, ["[1] A"])

    result = detection_service.detect_for_project(pid, db_path=db_path)
    assert result["created_by_signal"]["no_citation_marker"] == 0
    assert _findings(conn, did, "no_citation_marker") == []


def test_no_marker_negative_outside_result_sections(conn, db_path):
    pid = _project(conn)
    para_map = [
        _para(0, "文献综述", section_title="文献综述", is_heading=True),
        _result_section_paragraph(1, "文献综述", LONG_CN),
    ]
    did = _document(conn, pid, para_map=para_map)
    _refs(conn, pid, did, ["[1] A"])

    result = detection_service.detect_for_project(pid, db_path=db_path)
    assert result["created_by_signal"]["no_citation_marker"] == 0
    assert _findings(conn, did, "no_citation_marker") == []


def test_no_marker_negative_short_paragraph(conn, db_path):
    pid = _project(conn)
    para_map = [_result_section_paragraph(0, "结论", "结果表明该方法有效。")]
    did = _document(conn, pid, para_map=para_map)
    _refs(conn, pid, did, ["[1] A"])

    result = detection_service.detect_for_project(pid, db_path=db_path)
    assert result["created_by_signal"]["no_citation_marker"] == 0
    assert _findings(conn, did, "no_citation_marker") == []


def test_no_marker_negative_heading_paragraph(conn, db_path):
    pid = _project(conn)
    para_map = [_para(0, LONG_CN, section_title="结论", is_heading=True)]
    did = _document(conn, pid, para_map=para_map)

    assert detection_service.detect_for_project(pid, db_path=db_path)["created"] == 0
    assert _findings(conn, did) == []


def test_no_marker_negative_without_conclusion_keyword(conn, db_path):
    pid = _project(conn)
    para_map = [_result_section_paragraph(0, "讨论", NO_KEYWORD_CN)]
    did = _document(conn, pid, para_map=para_map)
    _refs(conn, pid, did, ["[1] A"])

    result = detection_service.detect_for_project(pid, db_path=db_path)
    assert result["created_by_signal"]["no_citation_marker"] == 0
    assert _findings(conn, did, "no_citation_marker") == []


def test_no_marker_caps_at_twenty(conn, db_path):
    pid = _project(conn)
    para_map = [
        _result_section_paragraph(index, "结论", f"{LONG_CN}（第{index}段）")
        for index in range(25)
    ]
    did = _document(conn, pid, para_map=para_map)
    _refs(conn, pid, did, ["[1] A"])

    result = detection_service.detect_for_project(pid, db_path=db_path)
    assert result["created_by_signal"]["no_citation_marker"] == 20
    assert result["detected"]["no_citation_marker"] == 20
    assert result["no_marker_truncated"] is True
    assert any("上限 20" in note for note in result["notes"])
    assert len(_findings(conn, did, "no_citation_marker")) == 20


def test_no_marker_matches_numbered_section_heading(conn, db_path):
    pid = _project(conn)
    para_map = [_result_section_paragraph(0, "4.1 实验结果与分析", LONG_CN)]
    did = _document(conn, pid, para_map=para_map)
    _refs(conn, pid, did, ["[1] A"])

    result = detection_service.detect_for_project(pid, db_path=db_path)
    assert result["created_by_signal"]["no_citation_marker"] == 1
    assert len(_findings(conn, did, "no_citation_marker")) == 1


# ---------------------------------------------------------------- 规则三：uncited_reference


def test_uncited_persists_with_no_paragraph_index(conn, db_path):
    pid = _project(conn)
    para_map = [_para(0, "[1] 只引用了第一条。", section_title="引言")]
    did = _document(conn, pid, para_map=para_map)
    _refs(conn, pid, did, ["[1] A", "[2] B 未被引用"])

    result = detection_service.detect_for_project(pid, db_path=db_path)
    assert result["created_by_signal"]["uncited_reference"] == 1
    assert result["created"] == 1

    finding = _findings(conn, did, "uncited_reference")[0]
    assert finding["paragraph_index"] == -1, "无正文段落定位用 -1 哨兵"
    assert finding["char_start"] is None and finding["char_end"] is None
    assert finding["quote"] == "[2] B 未被引用", "quote 必须是条目真实原文"
    assert finding["finding_type"] == "evidence_gap"
    assert finding["ref_snapshots_json"] == "[]", "不得编造正文引用快照"
    assert finding["snapshot_incomplete"] == 0
    assert "不代表该文献未被使用" in finding["trigger_reason"]
    assert "学术不端" in finding["trigger_reason"]

    locations = json.loads(finding["locations_json"])
    assert len(locations) == 1
    assert locations[0]["reference_id"] == 2
    assert locations[0]["seq_no"] == 2
    assert locations[0]["document_id"] == did


def test_uncited_same_text_different_references_are_independent(conn, db_path):
    pid = _project(conn)
    para_map = [_para(0, "[1] 只引用了第一条。", section_title="引言")]
    did = _document(conn, pid, para_map=para_map)
    same_text = "[X] 完全相同的条目原文"
    _refs(conn, pid, did, ["[1] A", same_text, same_text])

    result = detection_service.detect_for_project(pid, db_path=db_path)
    assert result["created_by_signal"]["uncited_reference"] == 2

    findings = _findings(conn, did, "uncited_reference")
    assert len(findings) == 2, "不同 reference_id 必须各一条，不得因原文相同被合并"
    reference_ids = {json.loads(f["locations_json"])[0]["reference_id"] for f in findings}
    assert len(reference_ids) == 2
    assert len({f["quote_hash"] for f in findings}) == 2


def test_uncited_same_reference_repeat_is_idempotent(conn, db_path):
    pid = _project(conn)
    para_map = [_para(0, "[1] 只引用了第一条。", section_title="引言")]
    did = _document(conn, pid, para_map=para_map)
    _refs(conn, pid, did, ["[1] A", "[2] B 未被引用"])

    first = detection_service.detect_for_project(pid, db_path=db_path)
    second = detection_service.detect_for_project(pid, db_path=db_path)
    assert first["created_by_signal"]["uncited_reference"] == 1
    assert second["created_by_signal"]["uncited_reference"] == 0
    assert second["existing"] >= 1
    assert len(_findings(conn, did, "uncited_reference")) == 1


def test_uncited_independent_across_document_versions(conn, db_path):
    pid = _project(conn)
    para_map = [_para(0, "[1] 只引用了第一条。", section_title="引言")]
    v1 = _document(conn, pid, para_map=para_map, stored_key="u1")
    v2 = _document(conn, pid, para_map=para_map, stored_key="u2")
    _refs(conn, pid, v1, ["[1] A", "[2] B"])
    _refs(conn, pid, v2, ["[1] A", "[2] B"])

    assert (
        detection_service.detect_for_document(v1, db_path=db_path)["created_by_signal"][
            "uncited_reference"
        ]
        == 1
    )
    assert (
        detection_service.detect_for_document(v2, db_path=db_path)["created_by_signal"][
            "uncited_reference"
        ]
        == 1
    )
    assert len(_findings(conn, v1, "uncited_reference")) == 1
    assert len(_findings(conn, v2, "uncited_reference")) == 1


def test_uncited_stable_after_renumber(conn, db_path):
    """重排改变 seq_no，但 reference_id 稳定 ⇒ 不重复生成，且历史不被覆盖。"""

    from services import reference_service

    pid = _project(conn)
    para_map = [_para(0, "[1] 只引用了第一条。", section_title="引言")]
    did = _document(conn, pid, para_map=para_map)
    _refs(conn, pid, did, ["[1] A", "[2] B 未被引用"])

    first = detection_service.detect_for_project(pid, db_path=db_path)
    assert first["created_by_signal"]["uncited_reference"] == 1
    original = _findings(conn, did, "uncited_reference")[0]

    reference_service.renumber(
        did, trigger="manual_reorder", actor_role="student", db_path=db_path
    )
    second = detection_service.detect_for_project(pid, db_path=db_path)
    assert second["created_by_signal"]["uncited_reference"] == 0
    assert len(_findings(conn, did, "uncited_reference")) == 1
    kept = _findings(conn, did, "uncited_reference")[0]
    assert kept["id"] == original["id"]
    assert kept["quote"] == original["quote"]


def test_uncited_not_generated_for_soft_deleted_reference(conn, db_path):
    from services import reference_service

    pid = _project(conn)
    para_map = [_para(0, "[1] 只引用了第一条。", section_title="引言")]
    did = _document(conn, pid, para_map=para_map)
    ref_ids = _refs(conn, pid, did, ["[1] A", "[2] B 未被引用"])
    reference_service.delete_reference(did, ref_ids[1], "student", db_path=db_path)

    result = detection_service.detect_for_project(pid, db_path=db_path)
    assert result["created_by_signal"]["uncited_reference"] == 0
    assert _findings(conn, did, "uncited_reference") == []


def test_uncited_quote_traceable_to_reference_row(conn, db_path):
    pid = _project(conn)
    para_map = [_para(0, "[1] 只引用了第一条。", section_title="引言")]
    did = _document(conn, pid, para_map=para_map)
    _refs(conn, pid, did, ["[1] A", "[2] 可回查的条目原文"])

    detection_service.detect_for_project(pid, db_path=db_path)
    finding = _findings(conn, did, "uncited_reference")[0]
    row = conn.execute(
        'SELECT raw_text FROM "references" WHERE id = ?',
        (json.loads(finding["locations_json"])[0]["reference_id"],),
    ).fetchone()
    assert finding["quote"] == row[0]


def test_uncited_skipped_when_citation_extraction_uncertain(conn, db_path):
    """引用标记解析不确定（如 ``[1-``）属提取失败，不得判为「未引用」。"""

    pid = _project(conn)
    para_map = [_para(0, "[1- 引用不完整。", section_title="引言")]
    did = _document(conn, pid, para_map=para_map)
    _refs(conn, pid, did, ["[1] A", "[2] B"])

    result = detection_service.detect_for_project(pid, db_path=db_path)
    assert result["created_by_signal"]["uncited_reference"] == 0
    assert _findings(conn, did, "uncited_reference") == []


def test_uncited_not_generated_when_parse_failed(conn, db_path):
    pid = _project(conn)
    para_map = [_para(0, "[1] 只引用了第一条。", section_title="引言")]
    did = _document(conn, pid, para_map=para_map, parse_status="failed")
    _refs(conn, pid, did, ["[1] A", "[2] B"])

    result = detection_service.detect_for_project(pid, db_path=db_path)
    assert result["created"] == 0
    assert _findings(conn, did) == []


def test_explanation_link_gap_is_reported(conn, db_path):
    """PDR 5.6「学生已说明用途」排除条件尚未接通，必须显式披露。"""

    pid = _project(conn)
    para_map = [_para(0, "[1] 只引用了第一条。", section_title="引言")]
    did = _document(conn, pid, para_map=para_map)
    _refs(conn, pid, did, ["[1] A", "[2] B 未被引用"])

    result = detection_service.detect_for_project(pid, db_path=db_path)
    assert any("说明链路" in note for note in result["notes"])
    finding = _findings(conn, did, "uncited_reference")[0]
    assert "用途说明链路尚未接通" in finding["trigger_reason"]


def test_no_finding_uses_negative_index_except_uncited(conn, db_path):
    pid = _project(conn)
    para_map = [
        _para(0, "[1] 有效引用。", section_title="引言"),
        _result_section_paragraph(1, "结果与分析", LONG_CN),
    ]
    did = _document(conn, pid, para_map=para_map)
    _refs(conn, pid, did, ["[1] A", "[2] B 未被引用"])

    detection_service.detect_for_project(pid, db_path=db_path)
    negative = [f for f in _findings(conn, did) if f["paragraph_index"] < 0]
    assert negative, "应至少有一条无段落定位的 Finding"
    assert {f["signal_type"] for f in negative} == {"uncited_reference"}


def test_location_label_renders_reference_entry():
    assert finding_service.location_label({"paragraph_index": -1}) == "参考文献条目"
    assert finding_service.location_label({"paragraph_index": 3}) == "第 3 段"


def test_create_finding_rejects_negative_index_for_other_signals(conn, db_path):
    pid = _project(conn)
    did = _document(conn, pid, para_map=[_para(0, "正文", section_title="引言")])

    with pytest.raises(finding_service.FindingError):
        finding_service.create_finding(
            project_id=pid,
            document_id=did,
            finding_type="citation_structure",
            signal_type="dangling_citation",
            paragraph_index=-1,
            quote="正文",
            trigger_reason="测试",
            db_path=db_path,
        )


# ---------------------------------------------------------------- 幂等 / 跨版本 / 解析状态


def test_detection_is_idempotent(conn, db_path):
    pid = _project(conn)
    para_map = [
        _para(0, "[1] 有效引用。", section_title="引言"),
        _result_section_paragraph(1, "结果与分析", LONG_CN),
    ]
    did = _document(conn, pid, para_map=para_map)
    _refs(conn, pid, did, ["[1] A", "[2] B 未被引用"])

    first = detection_service.detect_for_project(pid, db_path=db_path)
    second = detection_service.detect_for_project(pid, db_path=db_path)
    assert first["created_by_signal"] == {
        "dangling_citation": 0,
        "uncited_reference": 1,
        "no_citation_marker": 1,
    }
    assert second["created"] == 0
    assert second["existing"] == 2
    assert len(_findings(conn, did)) == 2


def test_detection_independent_across_document_versions(conn, db_path):
    pid = _project(conn)
    para_map = [_para(0, "[7] 同一段文本。", section_title="引言")]
    v1 = _document(conn, pid, para_map=para_map, stored_key="v1")
    v2 = _document(conn, pid, para_map=para_map, stored_key="v2")
    _refs(conn, pid, v1, ["[1] A"])
    _refs(conn, pid, v2, ["[1] A"])

    assert detection_service.detect_for_document(v1, db_path=db_path)["created"] == 1
    assert detection_service.detect_for_document(v2, db_path=db_path)["created"] == 1
    assert len(_findings(conn, v1)) == 1
    assert len(_findings(conn, v2)) == 1
    assert len(_findings(conn, v1, "dangling_citation")) == 1
    assert len(_findings(conn, v2, "dangling_citation")) == 1
    # 存在悬空引用时正文映射不完整 ⇒ 不得断言「未引用」（PDR 5.6 保守口径）
    assert _findings(conn, v1, "uncited_reference") == []


@pytest.mark.parametrize("status", ["failed", "partial", "pending"])
def test_no_findings_when_parse_not_success(conn, db_path, status):
    pid = _project(conn)
    para_map = [_para(0, "[7] 悬空引用。", section_title="引言")]
    did = _document(conn, pid, para_map=para_map, parse_status=status)
    _refs(conn, pid, did, ["[1] A"])

    result = detection_service.detect_for_project(pid, db_path=db_path)
    assert result["created"] == 0
    assert result["skipped_reason"] == f"parse_status_{status}"
    assert _findings(conn, did) == []


def test_recovery_after_partial_parse(conn, db_path):
    pid = _project(conn)
    para_map = [_para(0, "[7] 悬空引用。", section_title="引言")]
    did = _document(conn, pid, para_map=para_map, parse_status="partial")
    _refs(conn, pid, did, ["[1] A"])

    assert detection_service.detect_for_project(pid, db_path=db_path)["created"] == 0

    conn.execute("UPDATE documents SET parse_status = 'success' WHERE id = ?", (did,))
    assert detection_service.detect_for_project(pid, db_path=db_path)["created"] == 1
    assert len(_findings(conn, did)) == 1


def test_skipped_when_metadata_missing(conn, db_path):
    pid = _project(conn)
    did = _document(conn, pid, para_map=[], parse_status="success")
    conn.execute(
        "UPDATE documents SET para_map_json = NULL, scan_coverage_json = NULL WHERE id = ?",
        (did,),
    )

    result = detection_service.detect_for_project(pid, db_path=db_path)
    assert result["skipped_reason"] == "metadata_unavailable"
    assert _findings(conn, did) == []


def test_detect_for_project_without_document_raises(db_path):
    with pytest.raises(detection_service.DetectionError):
        detection_service.detect_for_project(999999, db_path=db_path)


# ---------------------------------------------------------------- 集成：真实 DOCX


def test_real_docx_end_to_end(conn, db_path, make_docx):
    pid = _project(conn)
    data = make_docx(
        [
            ("1 引言", "Heading 1"),
            ("[7] 该方法在实验中表现稳定。", None),
            ("结果与分析", "Heading 1"),
            (LONG_CN, None),
        ]
    )
    parsed = docx_parser.parse_docx_bytes(data)
    assert parsed["ok"] is True

    did = _document(
        conn,
        pid,
        para_map=parsed["para_map"],
        coverage=parsed["scan_coverage"],
    )
    _refs(conn, pid, did, ["[1] A", "[2] B"])

    result = detection_service.detect_for_project(pid, db_path=db_path)
    assert result["created_by_signal"] == {
        "dangling_citation": 1,
        "uncited_reference": 0,
        "no_citation_marker": 1,
    }
    signals = {f["signal_type"] for f in _findings(conn, did)}
    assert signals == {"dangling_citation", "no_citation_marker"}


def test_failed_document_after_real_parse_reports_no_findings(conn, db_path):
    """解析失败文档不得产生任何学术问题 Finding（系统问题不伪装成学生问题）。"""

    pid = _project(conn)
    parsed = docx_parser.parse_docx_bytes(b"not a docx")
    assert parsed["ok"] is False

    did = conn.execute(
        """INSERT INTO documents(project_id, original_filename, stored_key, mime_type,
                                 file_ext, file_size, sha256, parse_status, parse_message)
           VALUES (?, 'bad.docx', 'bad-key', ?, 'docx', 10, 'bad-sha', 'failed', ?)""",
        (pid, MIME, parsed["error"]),
    ).lastrowid
    _refs(conn, pid, did, ["[1] A"])

    result = detection_service.detect_for_project(pid, db_path=db_path)
    assert result["created"] == 0
    assert result["skipped_reason"] == "parse_status_failed"
    assert _findings(conn, did) == []


# ---------------------------------------------------------------- 异常隔离


def test_single_candidate_failure_does_not_block_others(conn, db_path, monkeypatch):
    pid = _project(conn)
    para_map = [
        _para(0, "[7] 悬空引用。", section_title="引言"),
        _result_section_paragraph(1, "结论", LONG_CN),
    ]
    did = _document(conn, pid, para_map=para_map)
    _refs(conn, pid, did, ["[1] A"])

    original = finding_service.create_finding

    def _flaky(**kwargs):
        if kwargs["signal_type"] == "no_citation_marker":
            raise RuntimeError("模拟单条失败")
        return original(**kwargs)

    monkeypatch.setattr(finding_service, "create_finding", _flaky)
    result = detection_service.detect_for_project(pid, db_path=db_path)
    assert result["created"] == 1
    assert len(result["errors"]) == 1
    assert result["errors"][0]["signal_type"] == "no_citation_marker"

    monkeypatch.setattr(finding_service, "create_finding", original)
    again = detection_service.detect_for_project(pid, db_path=db_path)
    assert again["created"] == 1, "重跑补齐剩余候选"
    assert again["existing"] == 1
    assert len(_findings(conn, did)) == 2


def test_detection_does_not_write_when_nothing_matches(conn, db_path):
    pid = _project(conn)
    para_map = [_para(0, "[1] 一切正常的段落。", section_title="引言")]
    did = _document(conn, pid, para_map=para_map)
    _refs(conn, pid, did, ["[1] A"])

    result = detection_service.detect_for_project(pid, db_path=db_path)
    assert result["created"] == 0
    assert _findings(conn, did) == []
