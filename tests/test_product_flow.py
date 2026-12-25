"""产品端到端页面测试（PaperProof 0.1）。

覆盖核心用户流程：上传 DOCX → 解析 → 查看解析结果 → 执行检查 → 查看诊断 → 提交反馈；
同时覆盖异常文件、解析失败、数据库结构落后与反馈落盘。
所有测试使用临时库与临时目录，不连接真实库 data/paperproof.db。
"""

from __future__ import annotations

import io
import json
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

import config
from database import db
from integrations.http_json import IntegrationError
from services import (
    feedback_service,
    paper_service,
    project_service,
    reference_edit_service,
    sync_service,
    verification_service,
)

PROJECT_ROOT = Path(__file__).resolve().parents[1]
APP_FILE = str(PROJECT_ROOT / "app.py")
DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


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
        "metric",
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


def _goto(at: AppTest, page: str) -> AppTest:
    radio = next(radio for radio in at.radio if page in radio.options)
    return radio.set_value(page).run()


def _click(at: AppTest, label: str) -> AppTest:
    button = next(button for button in at.button if button.label == label)
    return button.click().run()


def _make_paper_docx() -> bytes:
    """构造含参考文献章节、可映射引用与一条越界引用的 DOCX。"""

    from docx import Document

    document = Document()
    document.add_paragraph("基于规则方法的论文引用一致性检查研究")
    document.add_paragraph("摘要：本文研究引用编号与参考文献列表的一致性检查方法。")
    document.add_paragraph("一、引言", style="Heading 1")
    document.add_paragraph("已有研究表明[1]，引用检查可以自动化[2]，但仍有争议[4]。")
    document.add_paragraph("二、方法", style="Heading 1")
    document.add_paragraph("我们采用规则方法，参见[1,2]。")
    document.add_paragraph("参考文献", style="Heading 1")
    document.add_paragraph("[1] 张三. 引用检查研究. 计算机学报, 2020.")
    document.add_paragraph("[2] 李四. 学术写作规范. 北京: 高等教育出版社, 2019.")
    document.add_paragraph("[3] 王五. 未被引用的文献. 图书馆论坛, 2021.")
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


@pytest.fixture()
def feedback_dir(tmp_path: Path, monkeypatch) -> Path:
    directory = tmp_path / "feedback"
    monkeypatch.setattr(config, "STORAGE_DIR", tmp_path)
    monkeypatch.setattr(config, "FEEDBACK_DIR", directory)
    return directory


def _ingest(db_path: Path, data: bytes, *, title: str = "页面流程论文") -> int:
    project_id = project_service.create_project(title, db_path=db_path)
    paper_service.ingest_docx(project_id, "paper.docx", data, db_path=db_path)
    return project_id


# ---------------------------------------------------------------- 端到端


def test_full_flow_upload_parse_check_result_feedback(
    db_path, upload_dir, feedback_dir, monkeypatch
):
    monkeypatch.setattr(config, "DB_PATH", db_path)
    project_id = project_service.create_project("端到端论文", db_path=db_path)

    at = AppTest.from_file(APP_FILE, default_timeout=60).run()
    assert not at.exception, at.exception

    at = _click(at, "开始上传论文")
    assert not at.exception, at.exception
    assert "上传新版本 DOCX" in _page_text(at)
    at.file_uploader(key="docx_uploader").set_value(("paper.docx", _make_paper_docx(), DOCX_MIME))
    at = at.run()
    assert not at.exception, at.exception
    at = _click(at, "解析并保存")
    assert not at.exception, at.exception

    paper = paper_service.get_project_paper(project_id)
    assert paper["document"] is not None
    assert paper["document"]["parse_status"] == "success"
    assert len(paper["references"]) == 3
    assert paper["document"]["citation_sync"] == "not_synced"

    at = _goto(at, "解析结果")
    text = _page_text(at)
    dataframe_text = _dataframe_text(at)
    assert "参考文献列表（3 条，自动提取）" in text
    assert "待核验" in dataframe_text
    assert "正文引用提取" in text
    assert "编号超出系统有效范围" in dataframe_text
    assert "无法映射的引用" in [metric.label for metric in at.metric]

    at = _goto(at, "检查结果")
    text = _page_text(at)
    dataframe_text = _dataframe_text(at)
    assert "正文引用一致性（citation_sync）" in text
    assert "参考文献章节一致性（reference_list_sync）" in text
    assert "无法映射的正文引用" in text
    assert "[4]" in dataframe_text
    assert "诊断依据与覆盖范围" in text
    assert "检查限制" in text or "只覆盖解析器可读取的区域" in text

    at = _goto(at, "反馈")
    at.text_area[0].set_value("参考文献章节识别正常，但希望支持作者—年份引用格式。")
    at = _click(at, "提交反馈")
    assert not at.exception, at.exception
    assert "反馈已提交" in _page_text(at)

    lines = (feedback_dir / feedback_service.FEEDBACK_FILENAME).read_text(
        encoding="utf-8"
    ).splitlines()
    assert len(lines) == 1
    record = json.loads(lines[0])
    assert record["category"] == "解析问题" or record["category"] in feedback_service.FEEDBACK_CATEGORIES
    assert record["project_id"] == project_id
    assert record["document_id"] is not None


def test_superscript_citation_reaches_product_result(
    db_path, upload_dir, monkeypatch
):
    """端到端：含上标引用的 DOCX 经上传、解析、检查后出现在检查结果页。"""

    monkeypatch.setattr(config, "DB_PATH", db_path)
    docx_bytes = _make_superscript_docx()
    project_id = _ingest(db_path, docx_bytes, title="上标流程论文")

    paper = paper_service.get_project_paper(project_id)
    assert paper["document"]["parse_status"] == "success"
    assert paper["document"]["citation_sync"] == "synced"

    at = AppTest.from_file(APP_FILE, default_timeout=60).run()
    at = _goto(at, "解析结果")
    assert not at.exception, at.exception
    assert "正文引用提取" in _page_text(at)
    parse_dataframes = _dataframe_text(at)
    assert "上标数字" in parse_dataframes
    assert "1" in parse_dataframes and "2" in parse_dataframes

    at = _click(at, "去执行引用一致性检查")
    at = _click(at, "执行检查")
    assert not at.exception, at.exception
    assert "检查完成" in _page_text(at)

    at = _goto(at, "检查结果")
    text = _page_text(at)
    assert "一致（机械检查）（synced）" in text
    assert "上标数字引用 1 次" in text
    assert "确定未被正文引用" in _dataframe_text(at)


def _make_superscript_docx() -> bytes:
    """正文用上标数字引用 [2]，参考文献 3 条（第 3 条未被引用）。"""

    from docx import Document

    document = Document()
    document.add_paragraph("上标引用流程研究")
    document.add_paragraph("一、引言", style="Heading 1")
    paragraph = document.add_paragraph("已有研究表明[1]，另有结论")
    superscript = paragraph.add_run("2")
    superscript.font.superscript = True
    paragraph.add_run("。")
    document.add_paragraph("参考文献", style="Heading 1")
    document.add_paragraph("[1] 张三. 引用检查研究. 2020.")
    document.add_paragraph("[2] 李四. 学术写作规范. 2019.")
    document.add_paragraph("[3] 王五. 未被引用的文献. 2021.")
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def test_check_page_button_recomputes_status(db_path, upload_dir, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", db_path)
    project_id = _ingest(db_path, _make_paper_docx())

    def _reset(conn):
        conn.execute(
            """UPDATE documents SET citation_sync = 'unknown',
                      citation_sync_detail_json = NULL, citation_sync_checked_at = NULL
               WHERE project_id = ?""",
            (project_id,),
        )

    db.write_transaction(_reset, db_path=db_path)

    at = AppTest.from_file(APP_FILE, default_timeout=60).run()
    at = _goto(at, "引用一致性检查")
    assert not at.exception, at.exception
    assert any(button.label == "执行检查" for button in at.button)
    assert "当前状态" in _page_text(at)

    at = _click(at, "执行检查")
    assert not at.exception, at.exception
    assert "检查完成" in _page_text(at)

    paper = paper_service.get_project_paper(project_id)
    assert paper["document"]["citation_sync"] == "not_synced"
    assert paper["document"]["citation_sync_detail_json"] is not None


# ---------------------------------------------------------------- 文献编辑与核验


class _FakeMetadataClient:
    """假的外部元数据客户端：页面测试不触网。"""

    def __init__(self, candidates: list[dict]):
        self.candidates = candidates
        self.calls: list[dict] = []

    def lookup(self, query: dict) -> list[dict]:
        self.calls.append(dict(query))
        return [dict(item) for item in self.candidates]


def _input(at: AppTest, label: str):
    return next(item for item in at.text_input if item.label == label)


def test_reference_edit_confirm_and_verify_page_flow(db_path, upload_dir, monkeypatch):
    """端到端：上传→解析→编辑保存→确认→执行核验→结果展示与库内一致。"""

    monkeypatch.setattr(config, "DB_PATH", db_path)
    project_id = _ingest(db_path, _make_paper_docx())
    paper = paper_service.get_project_paper(project_id)
    document_id = paper["document"]["id"]
    target = paper["references"][0]
    original_raw = target["raw_text"]

    fake = _FakeMetadataClient(
        [
            {
                "source": "Crossref",
                "title": "A Study of Citation Checking",
                "authors": ["Zhang San"],
                "year": 2020,
                "venue": "Journal of Testing",
                "doi": "10.1000/xyz123",
                "url": "https://doi.org/10.1000/xyz123",
                "type": "journal-article",
            }
        ]
    )
    monkeypatch.setattr(verification_service, "_build_client", lambda name: fake)

    at = AppTest.from_file(APP_FILE, default_timeout=60).run()
    at = _goto(at, "文献编辑与核验")
    assert not at.exception, at.exception
    text = _page_text(at)
    assert "文献编辑与核验" in text
    assert original_raw in _dataframe_text(at)
    assert "该条尚未确认。" in text
    assert "核验状态：信息不足" in text

    _input(at, "标题").set_value("A Study of Citation Checking")
    _input(at, "作者").set_value("Zhang San")
    _input(at, "年份").set_value("2020")
    _input(at, "期刊/出版").set_value("Journal of Testing")
    _input(at, "DOI").set_value("10.1000/xyz123")
    at = _click(at, "保存修改")
    assert not at.exception, at.exception
    assert "已保存（修改字段：" in _page_text(at)

    rows = reference_edit_service.list_references(document_id, db_path=db_path)
    stored = next(row for row in rows if row["id"] == target["id"])
    assert stored["raw_text"] == original_raw
    assert stored["title"] == "A Study of Citation Checking"
    assert stored["year"] == 2020
    assert stored["doi"] == "10.1000/xyz123"
    assert stored["field_origin"] == "人工修改"
    assert stored["confirmation"]["confirmed"] is False

    at = _click(at, "确认当前书目信息")
    assert not at.exception, at.exception
    assert "已确认当前书目信息" in _page_text(at)
    rows = reference_edit_service.list_references(document_id, db_path=db_path)
    stored = next(row for row in rows if row["id"] == target["id"])
    assert stored["confirmation"]["confirmed"] is True
    assert stored["raw_text"] == original_raw

    at = _click(at, "执行核验")
    assert not at.exception, at.exception
    assert fake.calls and fake.calls[0]["kind"] == "doi"
    text = _page_text(at)
    assert "核验完成：匹配成功" in text
    assert "核验状态：匹配成功" in text
    assert "来源：Crossref" in text
    assert "方式：实时接口" in text

    rows = reference_edit_service.list_references(document_id, db_path=db_path)
    stored = next(row for row in rows if row["id"] == target["id"])
    assert stored["match_status"] == "matched"
    assert stored["source_name"] == "Crossref"
    assert stored["source_type"] == "live_api"
    assert stored["raw_text"] == original_raw


def test_reference_edit_page_rejects_invalid_year(db_path, upload_dir, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", db_path)
    project_id = _ingest(db_path, _make_paper_docx())
    before = paper_service.get_project_paper(project_id)["references"][0]

    at = AppTest.from_file(APP_FILE, default_timeout=60).run()
    at = _goto(at, "文献编辑与核验")
    _input(at, "年份").set_value("20x0")
    at = _click(at, "保存修改")
    assert not at.exception, at.exception
    assert "年份必须是整数" in _page_text(at)

    after = paper_service.get_project_paper(project_id)["references"][0]
    assert after["year"] == before["year"]
    assert after["title"] == before["title"]
    assert after["raw_text"] == before["raw_text"]
    assert after["updated_at"] == before["updated_at"]


# ---------------------------------------------------------------- 页面状态文案（P0-2）


def _set_first_reference_fields(
    db_path: Path, document_id: int, reference_id: int, *, doi: str | None
) -> None:
    """把首条文献补全为可核验状态（标题/作者/年份 + 指定 DOI）。"""

    reference_edit_service.save_reference_fields(
        document_id,
        reference_id,
        confirmed_text="Zhang San. A Study of Citation Checking. Journal of Testing, 2020.",
        title="A Study of Citation Checking",
        authors="Zhang San",
        venue="Journal of Testing",
        year=2020,
        doi=doi,
        db_path=db_path,
    )


def _goto_edit_page_and_select_first(at: AppTest, project_id: int) -> AppTest:
    at = _goto(at, "文献编辑与核验")
    assert not at.exception, at.exception
    # 默认已选中列表首条，无需改 selectbox。
    return at


def test_reference_edit_page_needs_review_is_not_shown_as_done(
    db_path, upload_dir, monkeypatch
):
    """needs_review：页面显示“仅候选记录”，不得显示“匹配成功”或“已处理”。"""

    monkeypatch.setattr(config, "DB_PATH", db_path)
    project_id = _ingest(db_path, _make_paper_docx())
    paper = paper_service.get_project_paper(project_id)
    document_id = paper["document"]["id"]
    target = paper["references"][0]
    _set_first_reference_fields(
        db_path, document_id, target["id"], doi="10.1000/xyz123"
    )

    # 外部返回 DOI 不同的记录 → needs_review（12.1-7）。
    fake = _FakeMetadataClient(
        [{**_CANDIDATE_BASE, "doi": "10.1000/different999"}]
    )
    monkeypatch.setattr(verification_service, "_build_client", lambda name: fake)

    at = AppTest.from_file(APP_FILE, default_timeout=60).run()
    at = _goto_edit_page_and_select_first(at, project_id)
    at = _click(at, "执行核验")
    assert not at.exception, at.exception

    text = _page_text(at)
    assert "仅候选记录" in text
    assert "核验状态：仅候选记录" in text
    assert "核验状态：匹配成功" not in text
    assert "已处理" not in text

    stored = paper_service.get_project_paper(project_id)["references"][0]
    assert stored["match_status"] == "needs_review"


def test_reference_edit_page_query_failed_is_not_not_found(
    db_path, upload_dir, monkeypatch
):
    """核验失败（网络超时）不得显示成“未找到记录”或“文献不存在”。"""

    monkeypatch.setattr(config, "DB_PATH", db_path)
    project_id = _ingest(db_path, _make_paper_docx())
    paper = paper_service.get_project_paper(project_id)
    document_id = paper["document"]["id"]
    target = paper["references"][0]
    _set_first_reference_fields(
        db_path, document_id, target["id"], doi="10.1000/xyz123"
    )

    class _FailingClient(_FakeMetadataClient):
        def lookup(self, query):
            self.calls.append(dict(query))
            raise IntegrationError("timeout", "外部接口请求超时", retryable=True)

    monkeypatch.setattr(verification_service, "_build_client", lambda name: _FailingClient([]))

    at = AppTest.from_file(APP_FILE, default_timeout=60).run()
    at = _goto_edit_page_and_select_first(at, project_id)
    at = _click(at, "执行核验")
    assert not at.exception, at.exception

    text = _page_text(at)
    assert "查询失败" in text
    assert "核验状态：查询失败" in text
    assert "核验状态：未找到记录" not in text
    assert "核验状态：匹配成功" not in text

    stored = paper_service.get_project_paper(project_id)["references"][0]
    assert stored["match_status"] == "unverified"  # 失败不改既有结论


def test_reference_edit_page_insufficient_information_is_not_failure(
    db_path, upload_dir, monkeypatch
):
    """信息不足：表达“无法判断”，不等同核验失败，也不等同文献不存在。"""

    monkeypatch.setattr(config, "DB_PATH", db_path)
    project_id = _ingest(db_path, _make_paper_docx())
    paper = paper_service.get_project_paper(project_id)
    target = paper["references"][0]
    # 不补全字段：标题过短且无 DOI → 信息不足，不应发起查询。

    tracked = _FakeMetadataClient([])
    monkeypatch.setattr(verification_service, "_build_client", lambda name: tracked)

    at = AppTest.from_file(APP_FILE, default_timeout=60).run()
    at = _goto_edit_page_and_select_first(at, project_id)
    at = _click(at, "执行核验")
    assert not at.exception, at.exception

    text = _page_text(at)
    assert "信息不足" in text
    assert "核验状态：信息不足" in text
    assert "核验状态：查询失败" not in text
    assert "核验状态：未找到记录" not in text
    assert tracked.calls == []  # 信息不足不应发起任何查询

    stored = paper_service.get_project_paper(project_id)["references"][0]
    assert stored["match_status"] == "unverified"


def test_reference_edit_page_stale_requires_refresh_and_confirm(
    db_path, upload_dir, monkeypatch
):
    """stale：确认后再修改，页面必须提示数据已变化、要求重新确认。"""

    monkeypatch.setattr(config, "DB_PATH", db_path)
    project_id = _ingest(db_path, _make_paper_docx())
    paper = paper_service.get_project_paper(project_id)
    document_id = paper["document"]["id"]
    target = paper["references"][0]

    _set_first_reference_fields(
        db_path, document_id, target["id"], doi="10.1000/xyz123"
    )
    reference_edit_service.confirm_reference_content(
        document_id, target["id"], db_path=db_path
    )
    # 确认后再次修改标题 → 确认失效。
    reference_edit_service.save_reference_fields(
        document_id, target["id"], title="A Study of Citation Checking (revised)",
        db_path=db_path,
    )

    at = AppTest.from_file(APP_FILE, default_timeout=60).run()
    at = _goto_edit_page_and_select_first(at, project_id)
    assert not at.exception, at.exception
    text = _page_text(at)
    assert "确认已过期" in text
    assert "重新确认" in text

    rows = reference_edit_service.list_references(document_id, db_path=db_path)
    stored = next(row for row in rows if row["id"] == target["id"])
    assert stored["confirmation"]["stale"] is True
    assert stored["confirmation"]["confirmed"] is False


_CANDIDATE_BASE = {
    "source": "Crossref",
    "title": "A Study of Citation Checking",
    "authors": ["Zhang San"],
    "year": 2020,
    "venue": "Journal of Testing",
    "doi": "10.1000/xyz123",
    "url": "https://doi.org/10.1000/xyz123",
    "type": "journal-article",
}


# ---------------------------------------------------------------- 异常与边界


def test_upload_rejects_unsupported_extension(db_path, upload_dir):
    project_id = project_service.create_project("异常文件", db_path=db_path)
    with pytest.raises(paper_service.UnsupportedFileError):
        paper_service.ingest_docx(project_id, "paper.txt", b"hello", db_path=db_path)


def test_failed_parse_is_persisted_and_shown(db_path, upload_dir, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", db_path)
    project_id = project_service.create_project("解析失败", db_path=db_path)
    result = paper_service.ingest_docx(project_id, "broken.docx", b"not a docx", db_path=db_path)
    assert result["parse_status"] == "failed"
    assert result["reference_count"] == 0

    paper = paper_service.get_project_paper(project_id)
    assert paper["document"]["parse_status"] == "failed"
    assert paper["document"]["parse_message"]
    assert paper["document"]["citation_sync"] == "unknown"
    assert paper["document"]["reference_list_sync"] == "unknown"

    at = AppTest.from_file(APP_FILE, default_timeout=60).run()
    at = _goto(at, "解析结果")
    text = _page_text(at)
    assert not at.exception, at.exception
    assert "解析失败" in text
    assert "未提取到参考文献条目" in text


def test_project_without_document_shows_guidance(db_path, upload_dir, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", db_path)
    project_service.create_project("空项目", db_path=db_path)

    at = AppTest.from_file(APP_FILE, default_timeout=60).run()
    at = _goto(at, "解析结果")
    assert not at.exception, at.exception
    assert "该项目尚未上传 DOCX" in _page_text(at)

    with pytest.raises(LookupError):
        sync_service.run_document_checks(1, db_path=db_path)


def test_probe_database_detects_outdated_schema(tmp_path, monkeypatch):
    legacy = tmp_path / "legacy_2301.db"
    conn = db.connect(legacy)
    try:
        db.apply_schema(conn)
        conn.execute("ALTER TABLE documents DROP COLUMN citation_sync_detail_json")
        conn.execute("ALTER TABLE documents DROP COLUMN citation_sync_checked_at")
        conn.execute("PRAGMA user_version = 2301")
    finally:
        conn.close()

    info = db.probe_database(legacy)
    assert info["exists"] is True
    assert info["user_version"] == 2301
    assert info["ready"] is False
    assert set(info["missing_columns"]) == set(db.REQUIRED_DOCUMENT_COLUMNS)

    monkeypatch.setattr(config, "DB_PATH", legacy)
    at = AppTest.from_file(APP_FILE, default_timeout=60).run()
    assert not at.exception, at.exception
    assert "暂时无法启动" in _page_text(at)


def test_feedback_validation_and_append(feedback_dir):
    with pytest.raises(feedback_service.FeedbackError):
        feedback_service.submit_feedback("不存在的类型", "内容足够长")
    with pytest.raises(feedback_service.FeedbackError):
        feedback_service.submit_feedback("页面体验", "短")
    with pytest.raises(feedback_service.FeedbackError):
        feedback_service.submit_feedback("页面体验", "内容" * 2000)

    first = feedback_service.submit_feedback("页面体验", "上传页说明清楚。", contact="a@b.com")
    second = feedback_service.submit_feedback("功能建议", "希望支持作者—年份引用。")
    assert first["feedback_id"] != second["feedback_id"]

    path = feedback_service.feedback_path()
    lines = path.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 2
    assert json.loads(lines[0])["contact"] == "a@b.com"
    assert "作者—年份" in json.loads(lines[1])["content"]


def test_feedback_rejects_content_too_long(feedback_dir):
    with pytest.raises(feedback_service.FeedbackError):
        feedback_service.submit_feedback("其他", "长" * (feedback_service.MAX_CONTENT_LENGTH + 1))
    assert not feedback_service.feedback_path().exists()
