"""页面级 AppTest（PDR 6.3/10.6；TEST_PLAN 6.5）：两种状态并列、诊断与数据库一致。"""

from __future__ import annotations

import json
from pathlib import Path

from streamlit.testing.v1 import AppTest

import config
from database import db
from services import paper_service, project_service, reference_service, sync_service
from ui import view_models

PROJECT_ROOT = Path(__file__).resolve().parents[1]
APP_FILE = str(PROJECT_ROOT / "app.py")


def _page_text(at: AppTest) -> str:
    parts: list[str] = []
    for name in (
        "title",
        "header",
        "subheader",
        "markdown",
        "caption",
        "text",
        "info",
        "warning",
        "success",
        "error",
        "code",
    ):
        for element in getattr(at, name, []):
            value = getattr(element, "value", "")
            if value:
                parts.append(str(value))
    return "\n".join(parts)


def _dataframe_text(at: AppTest) -> str:
    parts: list[str] = []
    for element in at.dataframe:
        value = element.value
        parts.append(value.to_string() if hasattr(value, "to_string") else str(value))
    return "\n".join(parts)


def _run_sync_page(db_path, monkeypatch) -> AppTest:
    monkeypatch.setattr(config, "DB_PATH", db_path)
    at = AppTest.from_file(APP_FILE, default_timeout=30).run()
    assert not at.exception, at.exception
    nav = next(radio for radio in at.radio if "检查结果" in radio.options)
    nav.set_value("检查结果").run()
    assert not at.exception, at.exception
    return at


def _db_status(db_path, project_id: int) -> dict:
    def _read(conn):
        row = conn.execute(
            """SELECT citation_sync, reference_list_sync,
                      citation_sync_detail_json, reference_list_sync_detail_json
               FROM documents
               WHERE project_id = ? AND role = 'main' AND is_current = 1""",
            (project_id,),
        ).fetchone()
        return {
            "citation_sync": row[0],
            "reference_list_sync": row[1],
            "citation_detail": json.loads(row[2]) if row[2] else None,
            "reference_detail": json.loads(row[3]) if row[3] else None,
        }

    return db.read_transaction(_read, db_path=db_path)


def _ingest(db_path, make_docx, paragraphs, **kwargs) -> int:
    project_id = project_service.create_project("页面引用测试", db_path=db_path)
    paper_service.ingest_docx(
        project_id, "a.docx", make_docx(paragraphs, **kwargs), db_path=db_path
    )
    return project_id


def test_page_shows_both_states_separately_with_citation_details(
    db_path, upload_dir, make_docx, monkeypatch
):
    project_id = _ingest(
        db_path,
        make_docx,
        [
            ("论文", None),
            ("正文引用 [1]。", None),
            ("参考文献", "Heading 1"),
            ("[1] 张三. 论文 A. 2020.", None),
        ],
    )
    status = _db_status(db_path, project_id)
    assert status["citation_sync"] == "synced"
    assert status["reference_list_sync"] == "synced"

    at = _run_sync_page(db_path, monkeypatch)
    text = _page_text(at)

    assert "正文引用一致性（citation_sync）" in text
    assert "参考文献章节一致性（reference_list_sync）" in text
    assert view_models.status_display(status["citation_sync"])["title"] in text
    assert view_models.status_display(status["reference_list_sync"])["title"] in text
    assert "引用出现 1 次，涉及 1 篇不同文献" in text
    assert "在已扫描范围与支持格式内，未发现未被引用的有效文献" in text
    assert "说明功能尚未接入" in text
    assert "已说明" not in text
    assert "不判断引用是否支持观点" in text
    assert "文献内容错误" not in text


def test_page_shows_reference_unknown_reason_independently(
    db_path, upload_dir, make_docx, monkeypatch
):
    project_id = _ingest(
        db_path,
        make_docx,
        [("论文", None), ("引用文献", "Heading 1"), ("[1] 张三. 论文 A.", None)],
    )
    status = _db_status(db_path, project_id)
    assert status["reference_list_sync"] == "unknown"
    assert status["citation_sync"] == "not_synced"

    at = _run_sync_page(db_path, monkeypatch)
    text = _page_text(at)

    assert "原因：未识别到参考文献章节" in text
    assert "未识别到参考文献章节，因此该状态只能是 unknown。" in text
    assert "参考文献章节与系统列表可能不一致" in text
    assert "正文引用与当前参考文献列表可能不一致" in text
    assert "文献内容错误" not in text


def test_page_shows_dangling_citation_positions(db_path, upload_dir, make_docx, monkeypatch):
    project_id = _ingest(
        db_path,
        make_docx,
        [
            ("论文", None),
            ("见 [3]。", None),
            ("参考文献", "Heading 1"),
            ("[1] 张三. 论文 A.", None),
        ],
    )
    status = _db_status(db_path, project_id)
    assert status["citation_sync"] == "not_synced"

    at = _run_sync_page(db_path, monkeypatch)
    text = _page_text(at)

    assert "无法映射的正文引用" in text
    dataframe_text = _dataframe_text(at)
    assert "[3]" in dataframe_text
    assert "编号超出系统有效范围" in dataframe_text
    assert view_models.status_display(status["citation_sync"])["title"] in text
    assert "文献内容错误" not in text


def test_page_shows_citation_coverage_unknown_reason(
    db_path, upload_dir, make_docx, monkeypatch
):
    project_id = _ingest(
        db_path,
        make_docx,
        [
            ("论文", None),
            ("正文 [1]。", None),
            ("参考文献", "Heading 1"),
            ("[1] 张三. 论文 A.", None),
            ("[2] 李四. 论文 B.", None),
        ],
        textbox_at=1,
    )
    status = _db_status(db_path, project_id)
    assert status["citation_sync"] == "unknown"
    assert status["reference_list_sync"] == "synced"

    at = _run_sync_page(db_path, monkeypatch)
    text = _page_text(at)

    assert "原因：正文引用扫描覆盖不足，可能漏提引用" in text
    assert "影响正文引用检查" in text
    assert "覆盖不足，无法断言" in text
    assert "按方案 C 仅列入候选，不写入 findings 表" in text
    assert "正文引用与当前参考文献列表可能不一致" in text
    assert "文献内容错误" not in text


def test_page_distinguishes_no_citation_found_from_confirmed_absence(
    db_path, upload_dir, make_docx, monkeypatch
):
    project_id = _ingest(
        db_path,
        make_docx,
        [
            ("论文", None),
            ("本文没有方括号引用。", None),
            ("参考文献", "Heading 1"),
            ("[1] 张三. 论文 A.", None),
        ],
    )
    status = _db_status(db_path, project_id)
    assert status["citation_sync"] == "synced"

    at = _run_sync_page(db_path, monkeypatch)
    text = _page_text(at)

    assert "未检测到可识别的方括号或上标数字引用" in text
    assert "不代表论文没有引用" in text
    assert "无法确认是否未被引用（未检测到可识别引用）" in text
    assert "可能为作者—年份或其他不受支持的格式" in text
    assert "未被正文引用的系统文献（独立诊断）" not in text
    assert "文献内容错误" not in text


def test_page_shows_unsupported_format_candidates(
    db_path, upload_dir, make_docx, monkeypatch
):
    project_id = _ingest(
        db_path,
        make_docx,
        [
            ("论文", None),
            ("数字引用 [1]，另见（张三，2020）。", None),
            ("参考文献", "Heading 1"),
            ("[1] 甲", None),
            ("[2] 乙", None),
        ],
    )
    status = _db_status(db_path, project_id)
    assert status["citation_sync"] == "synced"
    assert status["citation_detail"]["uncited_status"] == "unsupported_citation_formats"

    at = _run_sync_page(db_path, monkeypatch)
    text = _page_text(at)

    assert "存在未支持引用格式" in text
    assert "作者—年份、上标等未支持引用格式" in text
    assert "仅列入候选，不写入 findings 表" in text
    assert "文献内容错误" not in text


def test_page_shows_no_valid_references_message(db_path, upload_dir, make_docx, monkeypatch):
    _ingest(
        db_path,
        make_docx,
        [
            ("论文", None),
            ("正文没有方括号引用。", None),
            ("参考文献", "Heading 1"),
        ],
    )

    at = _run_sync_page(db_path, monkeypatch)
    text = _page_text(at)

    assert "无有效参考文献，无法评估" in text


def _document_id(db_path, project_id: int) -> int:
    paper = paper_service.get_project_paper(project_id, db_path=db_path)
    return paper["document"]["id"]


def _invalidate_references(db_path, document_id: int, seq_nos: list[int]) -> None:
    """模拟导入/历史数据中的无效条目（空文本），再按真实服务重算诊断。"""

    def _run(conn):
        for seq_no in seq_nos:
            conn.execute(
                """UPDATE "references"
                   SET raw_text = '', confirmed_text = NULL
                   WHERE document_id = ? AND seq_no = ?""",
                (document_id, seq_no),
            )
        sync_service.recompute_citation_sync(conn, document_id)

    db.write_transaction(_run, db_path=db_path)


def _finding_count(db_path, project_id: int) -> int:
    def _read(conn):
        return conn.execute(
            "SELECT COUNT(*) FROM findings WHERE project_id = ?", (project_id,)
        ).fetchone()[0]

    return db.read_transaction(_read, db_path=db_path)


def test_page_all_invalid_references_show_insufficient_information(
    db_path, upload_dir, make_docx, monkeypatch
):
    project_id = _ingest(
        db_path,
        make_docx,
        [
            ("论文", None),
            ("正文引用 [1]。", None),
            ("参考文献", "Heading 1"),
            ("[1] 甲", None),
            ("[2] 乙", None),
        ],
    )
    _invalidate_references(db_path, _document_id(db_path, project_id), [1, 2])

    detail = _db_status(db_path, project_id)["citation_detail"]
    summary = detail["uncited_summary"]
    assert summary["total"] == 2
    assert summary["invalid"] == 2
    assert summary["confirmed"] == 0
    assert detail["uncited_status"] == "insufficient_information"
    assert detail["uncited_reason"] == "all_invalid_references"
    assert detail["review_adequate"] is False
    assert detail["uncited_conclusive"] is False

    at = _run_sync_page(db_path, monkeypatch)
    text = _page_text(at)

    assert "参考文献条目均无效，无法评估。" in text
    assert "已确认未被正文引用" not in text
    assert "未发现未被引用的有效文献" not in text
    assert "已说明" not in text
    assert "文献内容错误" not in text
    assert _finding_count(db_path, project_id) == 0


def test_page_cited_and_invalid_keeps_cited_fact_and_review_inadequate(
    db_path, upload_dir, make_docx, monkeypatch
):
    project_id = _ingest(
        db_path,
        make_docx,
        [
            ("论文", None),
            ("正文引用 [1]。", None),
            ("参考文献", "Heading 1"),
            ("[1] 甲", None),
            ("[2] 乙", None),
        ],
    )
    _invalidate_references(db_path, _document_id(db_path, project_id), [2])

    status = _db_status(db_path, project_id)
    detail = status["citation_detail"]
    summary = detail["uncited_summary"]
    by_seq = {item["seq_no"]: item for item in detail["uncited_assessments"]}
    assert by_seq[1]["conclusion"] == "cited"
    assert by_seq[2]["conclusion"] == "invalid_reference"
    assert detail["uncited_summary"]["cited"] == 1
    assert detail["uncited_summary"]["invalid"] == 1
    assert detail["uncited_summary"]["confirmed"] == 0
    assert detail["uncited_status"] == "insufficient_information"
    # 现状：cited 被排除后 conclusions 仅剩 invalid，_uncited_reason 返回
    # all_invalid_references（即使仍有 cited 事实）。本轮不改判定/汇总语义，
    # 按真实输出断言，并在汇报中列为待决策项。
    assert detail["uncited_reason"] == "all_invalid_references"
    assert detail["review_adequate"] is False
    assert status["citation_sync"] == "synced"

    at = _run_sync_page(db_path, monkeypatch)
    text = _page_text(at)
    dataframe_text = _dataframe_text(at)

    assert "当前信息不足，无法形成完整的未引用判定。" in text
    assert "无效参考文献（未参与判定）" in text
    expected_counts = (
        f"机器确认 {summary['confirmed']} 条；候选 {summary['candidate']} 条；"
        f"已引用 {summary['cited']} 条；无效 {summary['invalid']} 条。"
    )
    assert expected_counts in text
    assert "参考文献条目无效，无法评估" in dataframe_text
    assert "确定未被正文引用" not in dataframe_text
    assert "已说明" not in text
    assert _finding_count(db_path, project_id) == 0


def test_page_confirmed_and_invalid_show_both_layers_separately(
    db_path, upload_dir, make_docx, monkeypatch
):
    project_id = _ingest(
        db_path,
        make_docx,
        [
            ("论文", None),
            ("正文引用 [1]。", None),
            ("参考文献", "Heading 1"),
            ("[1] 甲", None),
            ("[2] 乙", None),
            ("[3] 丙", None),
        ],
    )
    _invalidate_references(db_path, _document_id(db_path, project_id), [3])

    detail = _db_status(db_path, project_id)["citation_detail"]
    summary = detail["uncited_summary"]
    assert summary["cited"] == 1
    assert summary["confirmed"] == 1
    assert summary["candidate"] == 0
    assert summary["invalid"] == 1
    assert detail["uncited_status"] == "confirmed"
    assert detail["review_adequate"] is False
    assert "invalid_reference_present" in detail["review_reasons"]

    at = _run_sync_page(db_path, monkeypatch)
    text = _page_text(at)
    dataframe_text = _dataframe_text(at)

    assert "已确认未被正文引用（独立诊断）" in text
    assert "待确认候选（不构成结论）" in text
    assert "无待确认候选。" in text
    assert "无效参考文献（未参与判定）" in text
    expected_counts = (
        f"机器确认 {summary['confirmed']} 条；候选 {summary['candidate']} 条；"
        f"已引用 {summary['cited']} 条；无效 {summary['invalid']} 条。"
    )
    assert expected_counts in text
    assert "确定未被正文引用" in dataframe_text
    assert "是（仅资格，未生成 Finding）" in dataframe_text
    assert "参考文献条目无效，无法评估" in dataframe_text
    assert "已说明" not in text
    assert _finding_count(db_path, project_id) == 0


def test_page_candidate_counts_match_service_without_formal_finding(
    db_path, upload_dir, make_docx, monkeypatch
):
    project_id = _ingest(
        db_path,
        make_docx,
        [
            ("论文", None),
            ("数字引用 [1]，另见（张三，2020）。", None),
            ("参考文献", "Heading 1"),
            ("[1] 甲", None),
            ("[2] 乙", None),
        ],
    )

    detail = _db_status(db_path, project_id)["citation_detail"]
    summary = detail["uncited_summary"]
    assert summary["cited"] == 1
    assert summary["confirmed"] == 0
    assert summary["candidate"] == 1
    assert detail["uncited_status"] == "unsupported_citation_formats"

    at = _run_sync_page(db_path, monkeypatch)
    text = _page_text(at)
    dataframe_text = _dataframe_text(at)

    assert "可能未被正文引用的系统文献（存在未支持引用格式）" in text
    expected_counts = (
        f"机器确认 {summary['confirmed']} 条；候选 {summary['candidate']} 条；"
        f"已引用 {summary['cited']} 条；无效 {summary['invalid']} 条。"
    )
    assert expected_counts in text
    assert "存在未支持引用格式，候选" in dataframe_text
    assert "否（不生成）" in dataframe_text
    assert "仅列入候选，不写入 findings 表" in text
    assert "已说明" not in text
    assert _finding_count(db_path, project_id) == 0


def test_page_confirmed_counts_match_service_and_are_not_formal_findings(
    db_path, upload_dir, make_docx, monkeypatch
):
    project_id = _ingest(
        db_path,
        make_docx,
        [
            ("论文", None),
            ("只引用 [1]。", None),
            ("参考文献", "Heading 1"),
            ("[1] 甲", None),
            ("[2] 乙", None),
        ],
    )

    detail = _db_status(db_path, project_id)["citation_detail"]
    summary = detail["uncited_summary"]
    assert summary["cited"] == 1
    assert summary["confirmed"] == 1
    assert summary["candidate"] == 0
    assert detail["uncited_status"] == "confirmed"

    confirmed_item = next(
        item
        for item in detail["uncited_assessments"]
        if item["conclusion"] == "confirmed_uncited"
    )
    assert confirmed_item["reference_id"]
    assert confirmed_item["seq_no"] == 2
    assert confirmed_item["text"] == "[2] 乙"
    assert confirmed_item["finding_eligible"] is True
    assert confirmed_item["dimensions"] == {
        "body_coverage": "sufficient",
        "syntax_coverage": "sufficient",
        "numbering": "reliable",
        "mapping": "complete",
        "unsupported_format_count": 0,
        "explained": False,
    }

    at = _run_sync_page(db_path, monkeypatch)
    text = _page_text(at)
    dataframe_text = _dataframe_text(at)

    assert "已确认未被正文引用（独立诊断）" in text
    expected_counts = (
        f"机器确认 {summary['confirmed']} 条；候选 {summary['candidate']} 条；"
        f"已引用 {summary['cited']} 条；无效 {summary['invalid']} 条。"
    )
    assert expected_counts in text
    assert "确定未被正文引用" in dataframe_text
    assert "是（仅资格，未生成 Finding）" in dataframe_text
    assert "已说明" not in text
    assert _finding_count(db_path, project_id) == 0


def test_page_shows_stale_diagnostic_not_coverage_insufficient(
    db_path, upload_dir, make_docx, monkeypatch
):
    project_id = _ingest(
        db_path,
        make_docx,
        [
            ("论文", None),
            ("正文 [1]。", None),
            ("参考文献", "Heading 1"),
            ("[1] 张三. 论文 A.", None),
            ("[2] 李四. 论文 B.", None),
        ],
    )
    paper = paper_service.get_project_paper(project_id, db_path=db_path)
    references = paper["references"]
    reference_service.reorder_references(
        paper["document"]["id"],
        [references[1]["id"], references[0]["id"]],
        "student",
        db_path=db_path,
    )

    status = _db_status(db_path, project_id)
    assert status["citation_sync"] == "not_synced"
    assert status["citation_detail"]["stale"] is True

    at = _run_sync_page(db_path, monkeypatch)
    text = _page_text(at)

    assert "失效前摘要（仅供参考）" in text
    assert "诊断已过期" in text
    assert "覆盖不足，无法断言" not in text
    assert "文献内容错误" not in text
