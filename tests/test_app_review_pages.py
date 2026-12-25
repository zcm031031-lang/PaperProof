"""学生端 / 教师端页面 AppTest（0.4 Phase 2C）：页面可渲染、状态区分、待复核门槛。"""

from __future__ import annotations

from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

import config
from services import finding_service, paper_service, project_service, review_service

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


@pytest.fixture()
def prepared(db_path, tmp_path, monkeypatch, make_docx):
    monkeypatch.setattr(config, "DB_PATH", db_path)
    monkeypatch.setattr(config, "STORAGE_DIR", tmp_path)
    attachments = tmp_path / "attachments"
    attachments.mkdir()
    monkeypatch.setattr(config, "ATTACHMENTS_DIR", attachments)

    project_id = project_service.create_project("闭环演示")
    data = make_docx([("1 引言", "Heading 1"), ("正文段落。", None)])
    paper_service.ingest_docx(project_id, "a.docx", data)
    document_id = paper_service.get_current_document_id(project_id)
    finding = finding_service.create_finding(
        project_id=project_id,
        document_id=document_id,
        finding_type="evidence_gap",
        signal_type="no_citation_marker",
        paragraph_index=1,
        quote="正文段落。",
        trigger_reason="该段未检测到引用标记（系统识别结果）",
    )["finding"]
    return {"project_id": project_id, "document_id": document_id, "finding": finding}


def _open_page(page: str) -> AppTest:
    at = AppTest.from_file(APP_FILE, default_timeout=30).run()
    assert not at.exception, at.exception
    nav = next(radio for radio in at.radio if "检查结果" in radio.options)
    nav.set_value(page).run()
    assert not at.exception, at.exception
    return at


def test_student_page_lists_findings(prepared):
    at = _open_page("待核验问题（学生）")
    text = _page_text(at)
    assert "待核验问题（学生）" in text
    assert "问题清单" in text
    assert "系统提示只反映当前识别情况" in text
    assert "演示模式" in text


def test_student_page_shows_reference_entry_location(prepared):
    # 追加一条无段落定位的 Finding，验证展示文案不出现「第 -1 段」
    finding_service.create_finding(
        project_id=prepared["project_id"],
        document_id=prepared["document_id"],
        finding_type="evidence_gap",
        signal_type="uncited_reference",
        paragraph_index=-1,
        quote="[2] 未被引用的条目",
        trigger_reason="参考文献条目未被正文引用（机械比对）",
        dedup_identity="reference_id:2",
    )
    at = _open_page("待核验问题（学生）")
    text = _page_text(at)
    assert "参考文献条目" in text
    assert "第 -1 段" not in text


def test_teacher_page_blocks_before_submission(prepared):
    at = _open_page("教师复核")
    text = _page_text(at)
    assert "教师复核" in text
    assert "当前没有待复核的问题" in text
    assert "学生提交说明后才会出现在这里" in text


def test_teacher_page_lists_after_submission(prepared, db_path):
    review_service.append_student_submission(
        finding_id=prepared["finding"]["id"],
        statement="已补充实验记录，见附件",
        db_path=db_path,
    )
    at = _open_page("教师复核")
    text = _page_text(at)
    assert "待复核清单" in text
    assert "提交复核结论" in text
    assert "已补充实验记录" in text
    assert "第 1 轮学生说明" in text
    assert "两种一致性" in text


def test_student_page_shows_waiting_after_submission(prepared, db_path):
    review_service.append_student_submission(
        finding_id=prepared["finding"]["id"],
        statement="已补充",
        db_path=db_path,
    )
    at = _open_page("待核验问题（学生）")
    text = _page_text(at)
    assert "等待教师复核" in text


def test_teacher_page_shows_conclusion_after_decision(prepared, db_path):
    submission = review_service.append_student_submission(
        finding_id=prepared["finding"]["id"], statement="说明", db_path=db_path
    )
    review_service.append_teacher_decision(
        finding_id=prepared["finding"]["id"],
        conclusion="need_more",
        reason="请补充数据来源",
        in_response_to_review_id=submission["review"]["id"],
        db_path=db_path,
    )
    at = _open_page("教师复核")
    text = _page_text(at)
    assert "当前没有待复核的问题" in text, "已复核后不应继续出现在待复核清单"

    student = _open_page("待核验问题（学生）")
    student_text = _page_text(student)
    assert "教师要求补充说明" in student_text or "需要补充说明" in student_text
    assert "仅针对该条 Finding" in student_text


def test_teacher_conclusion_scope_notice_after_cleared(prepared, db_path):
    submission = review_service.append_student_submission(
        finding_id=prepared["finding"]["id"], statement="说明", db_path=db_path
    )
    review_service.append_teacher_decision(
        finding_id=prepared["finding"]["id"],
        conclusion="cleared",
        reason="该条已说明清楚",
        in_response_to_review_id=submission["review"]["id"],
        db_path=db_path,
    )
    student = _open_page("待核验问题（学生）")
    text = _page_text(student)
    assert "该条已清除（教师确认，仅针对该条 Finding）" in text
    assert "不代表论文整体通过" in text
    assert "已关闭（予以通过）" not in text
