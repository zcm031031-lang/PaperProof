"""证据报告页面 AppTest（Phase 3）：门禁展示、生成快照、下载按钮、失败提示。"""

from __future__ import annotations

from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

import config
from database import db
from services import finding_service, paper_service, project_service, report_service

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
    monkeypatch.setattr(config, "REPORTS_DIR", tmp_path / "reports")
    monkeypatch.setattr(config, "ATTACHMENTS_DIR", tmp_path / "attachments")
    (tmp_path / "attachments").mkdir()

    project_id = project_service.create_project("报告页面演示")
    paper_service.ingest_docx(
        project_id, "a.docx", make_docx([("1 引言", "Heading 1"), ("正文段落。", None)])
    )
    document_id = paper_service.get_current_document_id(project_id)
    return {"project_id": project_id, "document_id": document_id}


def _open_report_page(page: str = "证据报告") -> AppTest:
    at = AppTest.from_file(APP_FILE, default_timeout=30).run()
    assert not at.exception, at.exception
    nav = next(radio for radio in at.radio if "证据报告" in radio.options)
    nav.set_value(page).run()
    assert not at.exception, at.exception
    return at


def _click_generate(at: AppTest) -> AppTest:
    button = next(item for item in at.button if item.label == "生成证据报告快照")
    button.click().run()
    assert not at.exception, at.exception
    return at


def _dataframe_text(at: AppTest) -> str:
    parts: list[str] = []
    for element in at.dataframe:
        value = element.value
        parts.append(value.to_string() if hasattr(value, "to_string") else str(value))
    return "\n".join(parts)


def test_report_page_renders_gate(prepared):
    at = _open_report_page()
    text = _page_text(at)
    assert "证据报告" in text
    assert "报告门禁（PDR 12.6）" in text
    assert "自包含" in text
    table = _dataframe_text(at)
    for code in ("G1", "G2", "G3", "G4", "G5", "G6", "G7"):
        assert code in table
    assert "通过" in table


def test_report_page_generates_snapshot_and_download(prepared, db_path):
    at = _click_generate(_open_report_page())

    text = _page_text(at)
    assert "已生成快照 #" in text
    labels = {button.label for button in at.get("download_button")}
    assert "下载报告快照（HTML）" in labels
    assert "下载该历史快照（HTML）" in labels

    def _read(conn):
        return conn.execute(
            """SELECT id, snapshot_path, report_status, document_version, sha256
               FROM report_snapshots ORDER BY id DESC LIMIT 1"""
        ).fetchone()

    row = db.read_transaction(_read, db_path=db_path)
    assert row is not None
    snapshot_id, snapshot_path, report_status, document_version, sha256 = row
    path = Path(config.REPORTS_DIR) / snapshot_path
    assert path.is_file()
    assert report_status in {"draft", "final"}
    assert len(document_version) == 64
    assert sha256 == report_service.read_snapshot(snapshot_id, db_path=db_path)["sha256"]


def test_report_page_history_lists_verified_snapshot(prepared, db_path):
    _click_generate(_open_report_page())

    at = _open_report_page()
    text = _page_text(at)
    table = _dataframe_text(at)
    assert "历史快照（只读）" in text
    assert "正常（文件与记录一致）" in table
    assert "未通过文件校验" not in text
    assert "下载该历史快照（HTML）" in {button.label for button in at.get("download_button")}


def _break_snapshot(conn, reports_dir: Path, kind: str) -> int:
    """按类型破坏最新快照的**文件**（不修改不可变记录）。"""

    snapshot_id, snapshot_path = conn.execute(
        "SELECT id, snapshot_path FROM report_snapshots ORDER BY id DESC LIMIT 1"
    ).fetchone()
    path = reports_dir / snapshot_path
    if kind == "file_missing":
        path.unlink()
    elif kind == "hash_mismatch":
        path.write_bytes(path.read_bytes() + b"tampered")
    elif kind == "unreadable":
        path.unlink()
        path.mkdir()
    else:  # pragma: no cover - 防御性
        raise AssertionError(kind)
    return snapshot_id


@pytest.mark.parametrize(
    ("kind", "label"),
    [
        ("file_missing", "有记录无文件"),
        ("hash_mismatch", "哈希不符"),
        ("unreadable", "文件不可读"),
    ],
)
def test_report_page_history_reports_file_anomalies(prepared, db_path, kind, label):
    _click_generate(_open_report_page())

    conn = db.connect(db_path)
    try:
        _break_snapshot(conn, Path(config.REPORTS_DIR), kind)
    finally:
        conn.close()

    at = _open_report_page()
    text = _page_text(at)
    table = _dataframe_text(at)
    assert label in table
    assert "快照异常，非原报告" in text
    assert "下载该历史快照（HTML）" not in {
        button.label for button in at.get("download_button")
    }
    assert "当前没有通过校验的快照可供打开或下载" in text


def test_report_page_history_reports_invalid_path(prepared, db_path):
    _click_generate(_open_report_page())

    # 历史记录不可改：路径非法只能以追加一条记录的方式构造
    conn = db.connect(db_path)
    try:
        conn.execute(
            """INSERT INTO report_snapshots(project_id, document_id, report_status, generated_at,
                                            snapshot_path, sha256, document_version,
                                            review_event_watermark, ref_state_json,
                                            citation_sync_snapshot, reference_list_sync_snapshot)
               VALUES (?, ?, 'draft', '2026-12-20T00:00:00.000Z', '1/../escape.html', ?, ?, 0,
                       '{}', 'unknown', 'unknown')""",
            (
                prepared["project_id"],
                prepared["document_id"],
                "0" * 64,
                "0" * 64,
            ),
        )
    finally:
        conn.close()

    at = _open_report_page()
    text = _page_text(at)
    assert "路径非法" in _dataframe_text(at)
    assert "快照异常，非原报告" in text
    # 正常快照仍可下载；非法记录不提供入口
    assert "下载该历史快照（HTML）" in {
        button.label for button in at.get("download_button")
    }


def test_report_page_history_orphan_file_is_warned(prepared, db_path):
    _click_generate(_open_report_page())
    stray = Path(config.REPORTS_DIR) / str(prepared["project_id"]) / ("d" * 32 + ".html")
    stray.parent.mkdir(parents=True, exist_ok=True)
    stray.write_text("<html></html>", encoding="utf-8")

    at = _open_report_page()
    assert "有文件无记录" in _page_text(at)


def test_report_page_shows_draft_when_gate_blocked(prepared):
    finding_service.create_finding(
        project_id=prepared["project_id"],
        document_id=prepared["document_id"],
        finding_type="evidence_gap",
        signal_type="no_citation_marker",
        paragraph_index=1,
        quote="正文段落。",
        trigger_reason="该段未检测到引用标记（系统识别结果）",
    )
    at = _open_report_page()
    text = _page_text(at)
    assert "草稿" in text
    assert "G4" in text
    assert "不通过" in _dataframe_text(at)


def test_report_page_separates_status_dimensions_and_discloses_b_line(prepared):
    at = _open_report_page()
    text = _page_text(at)
    table = _dataframe_text(at)
    assert "状态维度（三者互不等价）" in text
    assert "1. 报告生成状态" in table
    assert "2. 文献核验状态" in table
    assert "3. 审查流程状态" in table
    assert "有效参考文献 0 条，未执行任何核验" in text
    assert "本期 B 线人工复核事件不含内容指纹" in text
    assert "无法判断其针对的是哪一版书目文字" in text
    assert "系统不回填、不推断" in text
    assert "不得被当作审核结论" in text


def test_reference_edit_page_shows_b_line_no_fingerprint_disclosure(prepared, conn):
    conn.execute(
        """INSERT INTO "references"(project_id, document_id, seq_no, raw_text, origin)
           VALUES (?, ?, 1, '[1] 测试文献', 'auto')""",
        (prepared["project_id"], prepared["document_id"]),
    )
    at = _open_report_page("文献编辑与核验")
    text = _page_text(at)
    assert "机器结论人工复核（D7 B 线）" in text
    assert "本期 B 线人工复核事件不含内容指纹" in text
    assert "无法判断其针对的是哪一版书目文字" in text
    assert "系统不回填、不推断" in text
