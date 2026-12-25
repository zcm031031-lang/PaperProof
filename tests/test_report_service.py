"""证据报告快照测试（Phase 3，ADR-024 / PDR 8.11、12.5、12.6）。

覆盖：
- 两条等式：``report_snapshots.sha256`` = HTML 文件字节摘要；
  ``document_version`` = ``documents.sha256``（64 位十六进制内容标识，非版本号）。
- 门禁 G1–G7 正反例。
- 单读事务 + 事件水位（水位之后的回应/附件不进入快照）。
- 文件与记录一致性：写失败、登记失败、目标已存在、历史不可变。
- 历史读取四类异常：有记录无文件 / 哈希不符 / 路径非法 / 有文件无记录（含不可读）。
- 转义、超长不截断、自包含（无外部请求）。
"""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from pathlib import Path

import pytest

import config
from database import db
from repositories import reference_repo, report_repo
from services import (
    attachment_service,
    confirmation_service,
    report_service,
    review_service,
    sync_service,
    verification_service,
)
from ui import view_models

DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


# ---------------------------------------------------------------- 夹具与构造


@pytest.fixture()
def reports_dir(tmp_path: Path, monkeypatch) -> Path:
    directory = tmp_path / "reports"
    monkeypatch.setattr(config, "REPORTS_DIR", directory)
    return directory


@pytest.fixture()
def attachments_dir(tmp_path: Path, monkeypatch) -> Path:
    directory = tmp_path / "attachments"
    directory.mkdir()
    monkeypatch.setattr(config, "ATTACHMENTS_DIR", directory)
    return directory


def _coverage(**overrides) -> dict:
    """合法覆盖声明（七项齐全，G1 档 A）；测试按需覆盖单个键。"""

    payload = {
        "declared": True,
        "section_coverage_sufficient": True,
        "content_truncated": False,
        "reference_section_detected": True,
        "paragraph_count": 10,
        "scanned_paragraphs": 10,
        "issues": [],
        "global_uncovered": [],
        "section_affecting_unsupported": [],
    }
    payload.update(overrides)
    return payload


def _project(
    conn,
    *,
    sha256: str | None = None,
    parse_status: str = "success",
    coverage: dict | None = None,
    citation_sync: str = "synced",
    reference_list_sync: str = "synced",
) -> tuple[int, int]:
    pid = int(
        conn.execute(
            "INSERT INTO projects(title, is_demo) VALUES ('报告测试项目', 1)"
        ).lastrowid
    )
    coverage_json = json.dumps(
        coverage if coverage is not None else _coverage(), ensure_ascii=False
    )
    did = int(
        conn.execute(
            """INSERT INTO documents(project_id, original_filename, stored_key, mime_type,
                                     file_ext, file_size, sha256, parse_status, content_text,
                                     scan_coverage_json, citation_sync, reference_list_sync)
               VALUES (?, '论文.docx', ?, ?, 'docx', 128, ?, ?, '正文', ?, ?, ?)""",
            (
                pid,
                f"key-{pid}",
                DOCX_MIME,
                sha256 or hashlib.sha256(f"doc-{pid}".encode()).hexdigest(),
                parse_status,
                coverage_json,
                citation_sync,
                reference_list_sync,
            ),
        ).lastrowid
    )
    return pid, did


def _reference(
    conn,
    pid: int,
    did: int,
    *,
    seq_no: int = 1,
    match_status: str = "matched",
    doi: str | None = None,
    raw_text: str | None = None,
) -> int:
    verified = match_status != "unverified"
    # 默认给可查询的 DOI，使 ``build_query`` 能形成当前内容的查询标识（G2 可判定）。
    doi = doi if doi is not None else f"10.1000/pp.{seq_no}"
    return int(
        conn.execute(
            """INSERT INTO "references"(project_id, document_id, seq_no, raw_text, origin,
                                         match_status, title, doi, source_name, source_type, query_time)
               VALUES (?, ?, ?, ?, 'auto', ?, ?, ?, ?, ?, ?)""",
            (
                pid,
                did,
                seq_no,
                raw_text or f"[{seq_no}] 张三. 测试文献. 2020",
                match_status,
                f"测试文献 {seq_no}",
                doi,
                "Crossref" if verified else None,
                "live_api" if verified else None,
                "2026-12-20T00:00:00.000Z" if verified else None,
            ),
        ).lastrowid
    )


def _verification(
    conn,
    ref_id: int,
    *,
    source_name: str = "Crossref",
    query_status: str = "success",
    match_status: str = "matched",
    query_hash: str | None = None,
    batch_id: int | None = None,
) -> int:
    """写入与当前文献内容一致的查询记录（query_hash 用服务层纯函数计算）。"""

    reference = reference_repo.fetch_reference(conn, ref_id)
    query = verification_service.build_query(reference)
    qhash = query_hash or verification_service.query_hash(query, source_name, reference)
    kind = {"doi": "doi_lookup", "bibliographic": "title_search"}.get(
        query.get("kind") or "", "title_search"
    )
    return int(
        conn.execute(
            """INSERT INTO verification_records(reference_id, batch_id, source_type, source_name,
                                                 query_kind, query_status, match_status,
                                                 query_hash, query_value, query_time, http_status,
                                                 candidates_json)
               VALUES (?, ?, 'live_api', ?, ?, ?, ?, ?, ?, '2026-12-20T00:00:00.000Z', 200, '[]')""",
            (
                ref_id,
                batch_id,
                source_name,
                kind,
                query_status,
                match_status,
                qhash,
                str(query.get("value") or ""),
            ),
        ).lastrowid
    )


def _active_reference_count(conn, did: int) -> int:
    return int(
        conn.execute(
            'SELECT COUNT(*) FROM "references" WHERE document_id = ? AND deleted_at IS NULL',
            (did,),
        ).fetchone()[0]
    )


def _batch(
    conn,
    pid: int,
    did: int,
    *,
    is_current: int = 1,
    batch_status: str = "completed",
    failed_refs: int = 0,
    unresolved_failures: int = 0,
    total_refs: int | None = None,
    done_refs: int | None = None,
) -> int:
    total = _active_reference_count(conn, did) if total_refs is None else total_refs
    done = (total if batch_status == "completed" else 0) if done_refs is None else done_refs
    return int(
        conn.execute(
            """INSERT INTO verification_batches(project_id, document_id, batch_status,
                                                 total_refs, done_refs, failed_refs,
                                                 unresolved_failures, is_current)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (pid, did, batch_status, total, done, failed_refs, unresolved_failures, is_current),
        ).lastrowid
    )


def _finding(
    conn,
    pid: int,
    did: int,
    *,
    status: str = "closed_cleared",
    quote: str = "正文证据片段",
    index: int = 3,
) -> int:
    return int(
        conn.execute(
            """INSERT INTO findings(project_id, document_id, finding_type, signal_type,
                                    section_title, paragraph_index, quote, trigger_reason,
                                    detection_source, status, quote_hash)
               VALUES (?, ?, 'citation_structure', 'dangling_citation', '引言', ?, ?,
                       '编号不在有效集合', 'rule_baseline', ?, ?)""",
            (pid, did, index, quote, status, f"qh-{pid}-{index}"),
        ).lastrowid
    )


def _close_finding(db_path, finding_id: int, *, statement: str = "已补充来源") -> dict:
    submission = review_service.append_student_submission(
        finding_id=finding_id, statement=statement, db_path=db_path
    )
    return review_service.append_teacher_decision(
        finding_id=finding_id,
        conclusion="cleared",
        reason="说明充分，予以通过",
        in_response_to_review_id=submission["review"]["id"],
        db_path=db_path,
    )


@pytest.fixture()
def ready(conn, db_path, reports_dir):
    """满足 G1–G7 的项目：1 条文献、1 条已关闭 Finding、1 个附件、当前批次无失败。"""

    pid, did = _project(conn)
    ref_id = _reference(conn, pid, did, doi="10.1000/xyz.2020.001")
    batch_id = _batch(conn, pid, did)
    _verification(conn, ref_id, match_status="matched", batch_id=batch_id)
    finding_id = _finding(conn, pid, did, status="open")
    _close_finding(db_path, finding_id)
    review_id = int(
        conn.execute(
            "SELECT id FROM reviews WHERE finding_id = ? AND action_type = 'student_submission'",
            (finding_id,),
        ).fetchone()[0]
    )
    attachment_service.attach_to_review(
        review_id=review_id,
        original_filename="证据.png",
        data=b"\x89PNG\r\n\x1a\n" + b"\x00" * 32,
        db_path=db_path,
    )
    return {
        "project_id": pid,
        "document_id": did,
        "reference_id": ref_id,
        "finding_id": finding_id,
        "batch_id": batch_id,
        "review_id": review_id,
    }


def _row(db_path, sql: str, params: tuple = ()):
    conn = db.connect(db_path)
    try:
        return conn.execute(sql, params).fetchone()
    finally:
        conn.close()


def _generate(data: dict, db_path, **kwargs) -> dict:
    return report_service.generate_report(data["project_id"], db_path=db_path, **kwargs)


# ---------------------------------------------------------------- 快照两条等式


def test_generate_persists_snapshot_row_and_file(ready, db_path, reports_dir):
    result = _generate(ready, db_path)

    row = _row(
        db_path,
        """SELECT snapshot_path, sha256, document_version, report_status, generated_at,
                  review_event_watermark, ref_state_json, citation_sync_snapshot,
                  reference_list_sync_snapshot, verification_batch_id, document_id
           FROM report_snapshots WHERE id = ?""",
        (result["snapshot_id"],),
    )
    assert row is not None
    snapshot_path, sha256, document_version, status, generated_at, watermark, ref_state, cs, rls, batch_id, document_id = row

    # 等式一：数据库 sha256 == 整个 HTML 文件字节摘要
    path = reports_dir / snapshot_path
    assert path.is_file()
    file_sha = hashlib.sha256(path.read_bytes()).hexdigest()
    assert sha256 == file_sha == result["sha256"]

    # 等式二：document_version == documents.sha256（64 位十六进制，绝不是 v1/v2）
    document_sha = _row(db_path, "SELECT sha256 FROM documents WHERE id = ?", (document_id,))[0]
    assert document_version == document_sha
    assert re.fullmatch(r"[0-9a-f]{64}", document_version)
    assert document_version not in {"v1", "v2"}

    assert status == "final" == result["report_status"]
    assert generated_at == result["generated_at"]
    assert report_service._DOCUMENT_SHA256.match(document_version)
    assert document_id == ready["document_id"]
    assert batch_id == ready["batch_id"]
    assert cs == "synced" and rls == "synced"
    assert json.loads(ref_state)["citation_sync"] == "synced"
    assert json.loads(ref_state)["references"][0]["reference_id"] == ready["reference_id"]
    assert watermark == _row(db_path, "SELECT MAX(id) FROM reviews")[0]


def test_snapshot_path_is_relative_and_inside_reports_dir(ready, db_path, reports_dir):
    result = _generate(ready, db_path)
    relative = result["snapshot_path"]
    assert re.fullmatch(rf"{ready['project_id']}/[0-9a-f]{{32}}\.html", relative)
    assert Path(relative).is_absolute() is False
    assert (reports_dir / relative).resolve().parent == (reports_dir / str(ready["project_id"])).resolve()


def test_each_generation_adds_new_snapshot_without_overwriting(ready, db_path, reports_dir):
    first = _generate(ready, db_path)
    first_bytes = (reports_dir / first["snapshot_path"]).read_bytes()
    second = _generate(ready, db_path)

    assert first["snapshot_id"] != second["snapshot_id"]
    assert first["snapshot_path"] != second["snapshot_path"]
    assert (reports_dir / first["snapshot_path"]).read_bytes() == first_bytes
    assert _row(db_path, "SELECT COUNT(*) FROM report_snapshots")[0] == 2


def test_html_embeds_ref_state_watermark_generated_at_and_batch(ready, db_path, reports_dir):
    result = _generate(ready, db_path)
    html = (reports_dir / result["snapshot_path"]).read_text(encoding="utf-8")

    ref_state = _row(
        db_path, "SELECT ref_state_json FROM report_snapshots WHERE id = ?", (result["snapshot_id"],)
    )[0]
    embedded = re.search(
        r'<script type="application/json" id="pp-ref-state">(.*?)</script>', html, re.S
    )
    assert embedded is not None
    assert json.loads(embedded.group(1)) == json.loads(ref_state)

    meta = re.search(
        r'<script type="application/json" id="pp-report-meta">(.*?)</script>', html, re.S
    )
    assert meta is not None
    parsed = json.loads(meta.group(1))
    assert parsed["review_event_watermark"] == result["review_event_watermark"]
    assert parsed["generated_at"] == result["generated_at"]
    assert parsed["verification_batch_id"] == ready["batch_id"]
    assert parsed["report_status"] == "final"


def test_html_is_self_contained(ready, db_path, reports_dir):
    result = _generate(ready, db_path)
    html = (reports_dir / result["snapshot_path"]).read_text(encoding="utf-8")
    assert "http://" not in html
    assert "https://" not in html
    assert "<link" not in html
    assert 'src=' not in html
    assert "fetch(" not in html


# ---------------------------------------------------------------- 门禁 G1–G7


def _gate_codes(result: dict) -> dict[str, dict]:
    return {item["gate"]: item for item in result["gate"]["items"]}


def test_gate_all_pass_yields_final(ready, db_path):
    result = _generate(ready, db_path)
    items = _gate_codes(result)
    assert set(items) == {"G1", "G2", "G3", "G4", "G5", "G6", "G7"}
    assert all(item["passed"] for item in items.values())
    assert result["report_status"] == "final"


def test_g1_fails_when_parse_failed(conn, db_path, reports_dir):
    pid, did = _project(conn, parse_status="failed", coverage={"declared": False})
    ref_id = _reference(conn, pid, did)
    _verification(conn, ref_id)
    result = _generate({"project_id": pid}, db_path)
    assert _gate_codes(result)["G1"]["passed"] is False
    assert result["report_status"] == "draft"
    assert "G1" in result["gate"]["blocking"]
    # 草稿同样必须持久化（PDR 12.5：draft 与 final 均新增独立快照）
    assert _row(
        db_path,
        "SELECT report_status FROM report_snapshots WHERE id = ?",
        (result["snapshot_id"],),
    )[0] == "draft"


def test_g2_fails_when_reference_has_no_success_record(conn, db_path, reports_dir):
    pid, did = _project(conn)
    _reference(conn, pid, did, seq_no=1)
    _reference(conn, pid, did, seq_no=2)
    result = _generate({"project_id": pid}, db_path)
    g2 = _gate_codes(result)["G2"]
    assert g2["passed"] is False
    assert "0 条" in g2["detail"] or "已取得当前内容成功查询 0 条" in g2["detail"]
    assert result["report_status"] == "draft"


def test_g3_fails_on_unverified_reference(conn, db_path, reports_dir):
    pid, did = _project(conn)
    ref_id = _reference(conn, pid, did, match_status="unverified")
    # 查询成功但聚合结论仍未确定：G2 通过、G3 不通过
    _verification(conn, ref_id, match_status="needs_review")
    result = _generate({"project_id": pid}, db_path)
    items = _gate_codes(result)
    assert items["G2"]["passed"] is True
    assert items["G3"]["passed"] is False
    assert result["report_status"] == "draft"


def test_g4_fails_on_open_finding(conn, db_path, reports_dir):
    pid, did = _project(conn)
    ref_id = _reference(conn, pid, did)
    _verification(conn, ref_id)
    _finding(conn, pid, did, status="open")
    result = _generate({"project_id": pid}, db_path)
    assert _gate_codes(result)["G4"]["passed"] is False
    assert result["report_status"] == "draft"


def test_g4_zero_findings_passes_but_is_not_reviewed(conn, db_path, reports_dir):
    pid, did = _project(conn)
    ref_id = _reference(conn, pid, did)
    _verification(conn, ref_id)
    result = _generate({"project_id": pid}, db_path)
    items = _gate_codes(result)
    assert items["G4"]["passed"] is True
    assert "zero_findings" in items["G4"]["detail"]
    assert any("不代表教师已逐项复核" in note for note in result["gate"]["notes"])

    html = (reports_dir / result["snapshot_path"]).read_text(encoding="utf-8")
    assert "不代表教师已逐项复核" in html
    assert "本次未生成任何审查提示" in html


def test_g5_fails_on_awaiting_supplement(conn, db_path, reports_dir):
    pid, did = _project(conn)
    ref_id = _reference(conn, pid, did)
    _verification(conn, ref_id)
    _finding(conn, pid, did, status="awaiting_supplement")
    result = _generate({"project_id": pid}, db_path)
    assert _gate_codes(result)["G5"]["passed"] is False
    assert result["report_status"] == "draft"


def test_g6_fails_on_current_batch_unresolved_failures(conn, db_path, reports_dir):
    # 批次状态门控收紧后，partial 会在状态门控即被阻断；本用例要验证的是
    # “未解决失败”这道既有判定仍然生效，因此使用 completed 批次到达该检查。
    pid, did = _project(conn)
    ref_id = _reference(conn, pid, did)
    batch_id = _batch(
        conn, pid, did, batch_status="completed", done_refs=0, failed_refs=1, unresolved_failures=1
    )
    _verification(conn, ref_id, query_status="error", match_status=None, batch_id=batch_id)
    result = _generate({"project_id": pid}, db_path)
    g6 = _gate_codes(result)["G6"]
    assert g6["passed"] is False
    assert "unresolved_failures=1" in g6["detail"]
    assert "未解决失败 1 条" in g6["detail"]
    assert result["report_status"] == "draft"


def test_g6_ignores_historical_batch_failures(conn, db_path, reports_dir):
    pid, did = _project(conn)
    ref_id = _reference(conn, pid, did)
    _batch(
        conn,
        pid,
        did,
        is_current=0,
        batch_status="failed",
        total_refs=3,
        done_refs=0,
        failed_refs=3,
        unresolved_failures=3,
    )
    current = _batch(conn, pid, did, is_current=1, batch_status="completed")
    _verification(conn, ref_id, batch_id=current)
    result = _generate({"project_id": pid}, db_path)
    assert _gate_codes(result)["G6"]["passed"] is True
    assert result["report_status"] == "final"
    assert result["verification_batch_id"] == current


def test_g7_always_written_into_snapshot(ready, db_path):
    result = _generate(ready, db_path)
    assert _gate_codes(result)["G7"]["passed"] is True
    assert result["review_event_watermark"] == _row(
        db_path,
        "SELECT review_event_watermark FROM report_snapshots WHERE id = ?",
        (result["snapshot_id"],),
    )[0]


# ---------------------------------------------------------------- 语义边界


def test_not_found_is_success_and_not_reported_as_missing_literature(conn, db_path, reports_dir):
    pid, did = _project(conn)
    ref_id = _reference(conn, pid, did, match_status="not_found")
    batch_id = _batch(conn, pid, did)
    _verification(conn, ref_id, match_status="not_found", batch_id=batch_id)
    result = _generate({"project_id": pid}, db_path)

    assert result["report_status"] == "final", result["gate"]
    html = (reports_dir / result["snapshot_path"]).read_text(encoding="utf-8")
    assert "未找到记录" in html
    assert "不等于文献不存在" in html
    assert "该文献不存在" not in html
    assert any("not_found" in note for note in result["gate"]["notes"])


def test_needs_review_is_not_presented_as_matched(conn, db_path, reports_dir):
    pid, did = _project(conn)
    ref_id = _reference(conn, pid, did, match_status="needs_review")
    batch_id = _batch(conn, pid, did)
    _verification(conn, ref_id, match_status="needs_review", batch_id=batch_id)
    result = _generate({"project_id": pid}, db_path)

    html = (reports_dir / result["snapshot_path"]).read_text(encoding="utf-8")
    assert "仅候选记录" in html
    assert any("needs_review" in note for note in result["gate"]["notes"])
    assert result["report_status"] == "final"


# ---------------------------------------------------------------- 一致性 / 无嵌套


def test_generate_uses_one_read_transaction_and_one_write(ready, db_path, monkeypatch):
    calls: list[Path] = []
    original = db.connect

    def _counting_connect(path=None, **kwargs):
        calls.append(Path(path) if path is not None else Path(config.DB_PATH))
        return original(path, **kwargs)

    monkeypatch.setattr(db, "connect", _counting_connect)
    _generate(ready, db_path)
    assert len(calls) == 2, calls  # 1 个读事务 + 1 个写事务


def test_generate_does_not_nest_other_service_transactions(ready, db_path, monkeypatch):
    def _boom(*args, **kwargs):
        raise AssertionError("报告取数不得嵌套调用会自行开事务的服务函数")

    monkeypatch.setattr(attachment_service, "list_for_reviews", _boom)
    monkeypatch.setattr(verification_service, "verification_states", _boom)
    monkeypatch.setattr(sync_service, "get_sync_snapshot", _boom)

    result = _generate(ready, db_path)
    assert result["snapshot_id"] > 0


def test_watermark_excludes_later_events(ready, db_path, reports_dir, conn):
    result = _generate(ready, db_path)
    snapshot_before = (reports_dir / result["snapshot_path"]).read_bytes()
    watermark_before = result["review_event_watermark"]

    # 新增一段回应（Finding 已关闭，改用另一条 open Finding 验证水位过滤）
    other = _finding(conn, ready["project_id"], ready["document_id"], status="open", index=9)
    review_service.append_student_submission(
        finding_id=other, statement="水位之后的新增说明", db_path=db_path
    )

    reread = report_service.read_snapshot(result["snapshot_id"], db_path=db_path)
    assert reread["status"] == report_service.SNAPSHOT_STATUS_OK
    assert reread["content"] == snapshot_before
    assert "水位之后的新增说明" not in reread["content"].decode("utf-8")
    assert _row(
        db_path,
        "SELECT review_event_watermark FROM report_snapshots WHERE id = ?",
        (result["snapshot_id"],),
    )[0] == watermark_before

    data = report_service.collect_report_data(ready["project_id"], db_path=db_path)
    assert data["watermark"] > watermark_before


def test_collect_report_data_is_read_only(ready, db_path):
    before = _row(db_path, "SELECT COUNT(*) FROM report_snapshots")[0]
    report_service.collect_report_data(ready["project_id"], db_path=db_path)
    report_service.preview_report(ready["project_id"], db_path=db_path)
    assert _row(db_path, "SELECT COUNT(*) FROM report_snapshots")[0] == before


# ---------------------------------------------------------------- 写入失败


def test_insert_failure_removes_file_and_reports_diagnosable_error(
    ready, db_path, reports_dir, monkeypatch
):
    def _fail(conn, **kwargs):
        raise sqlite3.IntegrityError("UNIQUE constraint failed: report_snapshots.snapshot_path")

    monkeypatch.setattr(report_repo, "insert_snapshot", _fail)

    with pytest.raises(report_service.ReportError) as excinfo:
        _generate(ready, db_path)

    message = str(excinfo.value)
    assert "报告快照登记失败" in message
    assert ".html" in message
    assert list(reports_dir.rglob("*.html")) == []
    assert list(reports_dir.rglob("*.tmp")) == []
    assert _row(db_path, "SELECT COUNT(*) FROM report_snapshots")[0] == 0


def test_existing_target_is_never_overwritten(ready, db_path, reports_dir, monkeypatch):
    monkeypatch.setattr(report_service, "_snapshot_key", lambda: "a" * 32)
    first = _generate(ready, db_path)
    original_bytes = (reports_dir / first["snapshot_path"]).read_bytes()

    with pytest.raises(report_service.ReportError) as excinfo:
        _generate(ready, db_path)
    assert "目标已存在" in str(excinfo.value)
    assert (reports_dir / first["snapshot_path"]).read_bytes() == original_bytes
    assert _row(db_path, "SELECT COUNT(*) FROM report_snapshots")[0] == 1
    assert list(reports_dir.rglob("*.tmp")) == []


def test_write_failure_is_explicit(ready, db_path, reports_dir, monkeypatch):
    def _fail(path, payload):
        raise OSError("磁盘空间不足")

    monkeypatch.setattr(report_service, "_write_tmp", _fail)
    with pytest.raises(report_service.ReportError) as excinfo:
        _generate(ready, db_path)
    assert "报告文件写入失败" in str(excinfo.value)
    assert list(reports_dir.rglob("*.html")) == []
    assert _row(db_path, "SELECT COUNT(*) FROM report_snapshots")[0] == 0


def test_incomplete_write_is_rejected(ready, db_path, reports_dir, monkeypatch):
    def _short(path, payload):
        with open(path, "wb") as handle:
            handle.write(payload[:8])

    monkeypatch.setattr(report_service, "_write_tmp", _short)
    with pytest.raises(report_service.ReportError) as excinfo:
        _generate(ready, db_path)
    # 写入不完整现在由「生成后回读校验」在发布前拦下（更早失败，语义相同：拒绝发布）
    message = str(excinfo.value)
    assert "回读校验不通过" in message or "写入不完整" in message
    assert list(reports_dir.rglob("*.html")) == []
    assert list(reports_dir.rglob("*.tmp")) == []


def test_invalid_document_sha256_is_rejected(conn, db_path, reports_dir):
    pid, did = _project(conn, sha256="sha-1")
    _reference(conn, pid, did)
    with pytest.raises(report_service.ReportError) as excinfo:
        report_service.generate_report(pid, db_path=db_path)
    assert "64 位十六进制" in str(excinfo.value)
    assert _row(db_path, "SELECT COUNT(*) FROM report_snapshots")[0] == 0


def test_project_without_document_cannot_generate(conn, db_path, reports_dir):
    pid = int(conn.execute("INSERT INTO projects(title) VALUES ('空项目')").lastrowid)
    with pytest.raises(report_service.ReportError):
        report_service.generate_report(pid, db_path=db_path)


def test_unknown_project_raises_not_found(db_path, reports_dir):
    with pytest.raises(report_service.ReportNotFoundError):
        report_service.generate_report(9999, db_path=db_path)


# ---------------------------------------------------------------- 历史读取


def _insert_raw_snapshot(conn, pid: int, did: int, *, snapshot_path: str, sha256: str = "0" * 64) -> int:
    return int(
        conn.execute(
            """INSERT INTO report_snapshots(project_id, document_id, report_status, generated_at,
                                            snapshot_path, sha256, document_version,
                                            review_event_watermark, ref_state_json,
                                            citation_sync_snapshot, reference_list_sync_snapshot)
               VALUES (?, ?, 'draft', '2026-12-20T00:00:00.000Z', ?, ?, ?, 0, '{}',
                       'unknown', 'unknown')""",
            (pid, did, snapshot_path, sha256, "0" * 64),
        ).lastrowid
    )


def test_read_snapshot_ok_returns_original_bytes(ready, db_path, reports_dir):
    result = _generate(ready, db_path)
    reread = report_service.read_snapshot(result["snapshot_id"], db_path=db_path)
    assert reread["status"] == report_service.SNAPSHOT_STATUS_OK
    assert reread["content"] == (reports_dir / result["snapshot_path"]).read_bytes()
    assert reread["sha256"] == result["sha256"]
    assert reread["snapshot"]["document_version"] == result["document_version"]


def test_read_snapshot_missing_file_is_reported_and_not_rebuilt(ready, db_path, reports_dir):
    result = _generate(ready, db_path)
    path = reports_dir / result["snapshot_path"]
    path.unlink()

    reread = report_service.read_snapshot(result["snapshot_id"], db_path=db_path)
    assert reread["status"] == report_service.SNAPSHOT_STATUS_FILE_MISSING
    assert reread["content"] is None
    assert "快照异常，非原报告" in reread["message"]
    assert not path.exists()
    assert _row(db_path, "SELECT COUNT(*) FROM report_snapshots")[0] == 1


def test_read_snapshot_hash_mismatch_is_reported(ready, db_path, reports_dir):
    result = _generate(ready, db_path)
    path = reports_dir / result["snapshot_path"]
    path.write_bytes(path.read_bytes() + b"tampered")

    reread = report_service.read_snapshot(result["snapshot_id"], db_path=db_path)
    assert reread["status"] == report_service.SNAPSHOT_STATUS_HASH_MISMATCH
    assert reread["content"] is None
    assert "快照异常，非原报告" in reread["message"]


@pytest.mark.parametrize(
    "snapshot_path",
    ["../escape.html", "1/../../escape.html", "C:/temp/escape.html", "1/not-a-hex.html", "0/" + "a" * 32 + ".html"],
)
def test_read_snapshot_rejects_invalid_paths(conn, db_path, reports_dir, snapshot_path, ready):
    snapshot_id = _insert_raw_snapshot(
        conn, ready["project_id"], ready["document_id"], snapshot_path=snapshot_path
    )
    reread = report_service.read_snapshot(snapshot_id, db_path=db_path)
    assert reread["status"] == report_service.SNAPSHOT_STATUS_INVALID_PATH
    assert "快照异常" in reread["message"]


def test_read_snapshot_unreadable_file(ready, db_path, reports_dir):
    result = _generate(ready, db_path)
    path = reports_dir / result["snapshot_path"]
    path.unlink()
    path.mkdir()

    reread = report_service.read_snapshot(result["snapshot_id"], db_path=db_path)
    assert reread["status"] == report_service.SNAPSHOT_STATUS_UNREADABLE
    assert reread["content"] is None


def test_audit_reports_orphan_files(ready, db_path, reports_dir):
    _generate(ready, db_path)
    stray = reports_dir / str(ready["project_id"]) / ("b" * 32 + ".html")
    stray.parent.mkdir(parents=True, exist_ok=True)
    stray.write_text("<html></html>", encoding="utf-8")

    audit = report_service.audit_snapshots(ready["project_id"], db_path=db_path)
    assert stray.relative_to(reports_dir.resolve()).as_posix() in audit["orphan_files"]
    assert any(
        issue["kind"] == report_service.SNAPSHOT_STATUS_ORPHAN_FILE
        for issue in audit["issues"]
    )


def test_audit_orphan_scan_is_scoped_to_project(ready, conn, db_path, reports_dir):
    """按项目审计时，其他项目的正常快照不得被误判为“有文件无记录”。"""

    _generate(ready, db_path)
    other_project_id, _ = _project(conn)
    assert other_project_id != ready["project_id"]

    audit = report_service.audit_snapshots(other_project_id, db_path=db_path)
    assert audit["orphan_files"] == []
    assert not any(
        issue["kind"] == report_service.SNAPSHOT_STATUS_ORPHAN_FILE
        for issue in audit["issues"]
    )

    scoped = report_service.audit_snapshots(ready["project_id"], db_path=db_path)
    assert scoped["orphan_files"] == []
    assert scoped["snapshots"][0]["status"] == report_service.SNAPSHOT_STATUS_OK


def test_audit_reports_missing_and_mismatched(ready, db_path, reports_dir):
    first = _generate(ready, db_path)
    second = _generate(ready, db_path)
    (reports_dir / first["snapshot_path"]).unlink()
    target = reports_dir / second["snapshot_path"]
    target.write_bytes(target.read_bytes() + b"x")

    audit = report_service.audit_snapshots(ready["project_id"], db_path=db_path)
    kinds = {issue["kind"] for issue in audit["issues"]}
    assert report_service.SNAPSHOT_STATUS_FILE_MISSING in kinds
    assert report_service.SNAPSHOT_STATUS_HASH_MISMATCH in kinds


def test_read_snapshot_rejects_symlink_escape(conn, db_path, reports_dir, ready, tmp_path):
    outside = tmp_path / "outside.html"
    outside.write_text("<html>外部</html>", encoding="utf-8")
    link = reports_dir / str(ready["project_id"]) / ("c" * 32 + ".html")
    link.parent.mkdir(parents=True, exist_ok=True)
    try:
        link.symlink_to(outside)
    except (OSError, NotImplementedError):
        pytest.skip("当前环境无法创建符号链接")

    sha = hashlib.sha256(outside.read_bytes()).hexdigest()
    snapshot_id = _insert_raw_snapshot(
        conn,
        ready["project_id"],
        ready["document_id"],
        snapshot_path=f"{ready['project_id']}/{'c' * 32}.html",
        sha256=sha,
    )
    reread = report_service.read_snapshot(snapshot_id, db_path=db_path)
    assert reread["status"] == report_service.SNAPSHOT_STATUS_INVALID_PATH


# ---------------------------------------------------------------- 转义与超长


def test_user_content_is_escaped(conn, db_path, reports_dir):
    pid, did = _project(conn)
    ref_id = _reference(conn, pid, did)
    _verification(conn, ref_id)
    finding_id = _finding(
        conn,
        pid,
        did,
        status="open",
        quote='<script>alert("quote")</script>&"\'',
    )
    review_service.append_student_submission(
        finding_id=finding_id,
        statement='回应 <img src=x onerror=alert(1)> "双引号" \'单引号\' & 结束',
        db_path=db_path,
    )
    result = _generate({"project_id": pid}, db_path)
    html = (reports_dir / result["snapshot_path"]).read_text(encoding="utf-8")

    assert '<script>alert("quote")' not in html
    assert "&lt;script&gt;alert(&quot;quote&quot;)&lt;/script&gt;" in html
    assert "<img src=x" not in html
    assert "&lt;img src=x onerror=alert(1)&gt;" in html
    assert "&amp;" in html
    # JSON 块内的内容不得提前闭合 <script>
    assert html.count("</script>") == 2


def test_long_content_is_kept_and_warned(conn, db_path, reports_dir):
    pid, did = _project(conn)
    ref_id = _reference(conn, pid, did)
    _verification(conn, ref_id)
    finding_id = _finding(conn, pid, did, status="open")
    long_statement = "说" * (report_service.MAX_INLINE_TEXT + 500)
    review_service.append_student_submission(
        finding_id=finding_id, statement=long_statement, db_path=db_path
    )
    result = _generate({"project_id": pid}, db_path)
    html = (reports_dir / result["snapshot_path"]).read_text(encoding="utf-8")

    assert long_statement in html
    assert "已完整保留，未截断" in html
    assert any("学生说明" in warning for warning in result["warnings"])
    assert any(str(len(long_statement)) in warning for warning in result["warnings"])


def test_snapshot_rows_are_append_only(ready, db_path):
    result = _generate(ready, db_path)
    conn = db.connect(db_path)
    try:
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "UPDATE report_snapshots SET sha256 = 'tampered' WHERE id = ?",
                (result["snapshot_id"],),
            )
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "DELETE FROM report_snapshots WHERE id = ?", (result["snapshot_id"],)
            )
    finally:
        conn.close()
    assert _row(db_path, "SELECT COUNT(*) FROM report_snapshots")[0] == 1


def test_preview_matches_generated_status(ready, db_path):
    preview = report_service.preview_report(ready["project_id"], db_path=db_path)
    result = _generate(ready, db_path)
    assert preview["gate"]["status"] == result["report_status"]
    assert preview["counts"]["findings"] == 1
    assert preview["counts"]["attachments"] == 1


# ---------------------------------------------------------------- G1 保守判定


def test_g1_pending_is_not_passed(conn, db_path, reports_dir):
    pid, _ = _project(conn, parse_status="pending")
    result = _generate({"project_id": pid}, db_path)
    g1 = _gate_codes(result)["G1"]
    assert g1["passed"] is False
    assert "pending" in g1["detail"]
    assert result["report_status"] == "draft"


def test_g1_missing_coverage_is_not_passed(conn, db_path, reports_dir):
    pid, did = _project(conn)
    conn.execute("UPDATE documents SET scan_coverage_json = NULL WHERE id = ?", (did,))
    result = _generate({"project_id": pid}, db_path)
    g1 = _gate_codes(result)["G1"]
    assert g1["passed"] is False
    assert "缺少覆盖声明" in g1["detail"]


def test_g1_unparsable_coverage_is_not_passed(conn, db_path, reports_dir):
    pid, _ = _project(conn, coverage={})
    result = _generate({"project_id": pid}, db_path)
    g1 = _gate_codes(result)["G1"]
    assert g1["passed"] is False
    assert "无法确认覆盖范围" in g1["detail"] or "不可解析" in g1["detail"]


def test_g1_declared_false_is_not_passed(conn, db_path, reports_dir):
    pid, _ = _project(conn, coverage=_coverage(declared=False))
    result = _generate({"project_id": pid}, db_path)
    g1 = _gate_codes(result)["G1"]
    assert g1["passed"] is False
    assert "coverage_declared_not_true" in g1["detail"]
    assert "档 C" in g1["detail"]


def test_g1_second_path_is_disclosed_as_unimplemented(ready, db_path, reports_dir):
    result = _generate(ready, db_path)
    assert report_service.G1_SECOND_PATH_NOTE in result["gate"]["notes"]
    html = (reports_dir / result["snapshot_path"]).read_text(encoding="utf-8")
    assert "学生已确认处理解析问题" in html
    assert "未实现" in html


# ---------------------------------------------------------------- G2–G6 边界与组合


def test_g2_zero_references_does_not_pass_vacuously(conn, db_path, reports_dir):
    """零有效参考文献不得空集通过（旧预期“空集真空通过”已废弃）。

    旧行为为何错误：旧实现只用“没有缺失条目”判定 G2，零文献时缺失列表为空，
    于是空集被当作覆盖完整，导致零核验被表述为核验通过。按修订后的 PDR 12.6
    G2（零有效文献不得空集通过），必须返回不通过并给出 zero_references 原因码。
    """

    pid, _ = _project(conn)
    result = _generate({"project_id": pid}, db_path)
    g2 = _gate_codes(result)["G2"]
    assert g2["passed"] is False
    assert "有效参考文献 0 条" in g2["detail"]
    assert "zero_references" in g2["detail"]
    assert result["report_status"] == "draft"
    assert "G2" in result["gate"]["blocking"]


def test_g2_partial_coverage_lists_missing_reference(conn, db_path, reports_dir):
    pid, did = _project(conn)
    first = _reference(conn, pid, did, seq_no=1)
    _reference(conn, pid, did, seq_no=2)
    _verification(conn, first)
    result = _generate({"project_id": pid}, db_path)
    g2 = _gate_codes(result)["G2"]
    assert g2["passed"] is False
    assert "#2" in g2["detail"]
    assert "#1" not in g2["detail"]


def test_g2_stale_query_hash_does_not_count(conn, db_path, reports_dir):
    pid, did = _project(conn)
    ref_id = _reference(conn, pid, did)
    _verification(conn, ref_id, query_hash="stale-hash-from-old-content")
    result = _generate({"project_id": pid}, db_path)
    g2 = _gate_codes(result)["G2"]
    assert g2["passed"] is False
    assert "已取得当前内容成功查询 0 条" in g2["detail"]


def test_g6_no_current_batch_blocks(conn, db_path, reports_dir):
    """旧口径（无批次即通过）已废弃：无当前批次时 G6 不通过，只能出草稿。"""

    pid, did = _project(conn)
    ref_id = _reference(conn, pid, did)
    _verification(conn, ref_id)
    result = _generate({"project_id": pid}, db_path)
    g6 = _gate_codes(result)["G6"]
    assert g6["passed"] is False
    assert "没有当前核验批次" in g6["detail"]
    assert "no_current_batch" in g6["detail"]
    assert "phase1_batch_status_gating_only" in g6["detail"]
    assert result["report_status"] == "draft"
    assert result["gate"]["blocking"] == ["G6"]
    assert _row(
        db_path,
        "SELECT report_status FROM report_snapshots WHERE id = ?",
        (result["snapshot_id"],),
    )[0] == "draft"


def test_g6_batch_failed_status_with_full_coverage_passes(conn, db_path, reports_dir):
    """T-OLD-01：预期已修改为“failed 批次即使覆盖完整也必须阻断”，测试保留不删除。

    旧行为为何错误：旧实现只把 batch_status 写入 detail、不参与判定，并用
    “任意历史成功 + 覆盖计数”推断 unresolved_failures=0，使 failed 批次在覆盖
    计数完整时被当成完整成功批次。这违反“只有 completed 批次才能作为完整成功
    批次”的要求：failed 批次可能来自中途异常、零尝试或状态落定失败，计数完整
    不能证明运行完整，且旧计数只是可能漂移的派生副本，因此必须由 G6 阻断。
    """

    pid, did = _project(conn)
    ref_id = _reference(conn, pid, did)
    batch_id = _batch(
        conn, pid, did, batch_status="failed", done_refs=1, failed_refs=0, unresolved_failures=0
    )
    _verification(conn, ref_id, batch_id=batch_id)
    result = _generate({"project_id": pid}, db_path)

    g6 = _gate_codes(result)["G6"]
    # 反面断言：只改 detail 文案而不改 passed、或仍按计数完整放行，都会在此失败。
    assert g6["passed"] is False
    assert "batch_status=failed" in g6["detail"]
    assert "batch_failed" in g6["detail"]
    assert "phase1_batch_status_gating_only" in g6["detail"]
    assert "unresolved=0" not in g6["detail"]
    assert result["gate"]["passed"] is False
    assert result["gate"]["blocking"] == ["G6"]
    assert result["report_status"] == "draft"
    assert _row(
        db_path,
        "SELECT report_status FROM report_snapshots WHERE id = ?",
        (result["snapshot_id"],),
    )[0] == "draft"

    html = (reports_dir / result["snapshot_path"]).read_text(encoding="utf-8")
    meta = _embedded_json(html, "pp-report-meta")
    snapshot_gate = {item["gate"]: item for item in meta["gate"]["items"]}
    assert snapshot_gate["G6"]["passed"] is False
    assert "batch_failed" in snapshot_gate["G6"]["detail"]
    assert meta["report_status"] == "draft"
    assert all(item["passed"] for code, item in snapshot_gate.items() if code != "G6")


@pytest.mark.parametrize(
    ("batch_status", "reason_code"),
    [
        ("failed", "batch_failed"),
        ("running", "batch_running"),
        ("pending", "batch_pending"),
        ("interrupted", "batch_interrupted"),
        ("partial", "batch_partial"),
    ],
)
def test_g6_batch_status_gate_blocks_non_completed_status(
    conn, db_path, reports_dir, batch_status, reason_code
):
    """BS-02～BS-06：非 completed 状态即使覆盖计数完整也必须阻断。"""

    pid, did = _project(conn)
    ref_id = _reference(conn, pid, did)
    batch_id = _batch(
        conn,
        pid,
        did,
        batch_status=batch_status,
        done_refs=1,
        failed_refs=0,
        unresolved_failures=0,
    )
    _verification(conn, ref_id, batch_id=batch_id)
    result = _generate({"project_id": pid}, db_path)
    g6 = _gate_codes(result)["G6"]

    # 反面断言：若只改 detail 文字而 passed 仍为 True，或只信“覆盖完整”，均会失败。
    assert g6["passed"] is False
    assert result["gate"]["passed"] is False
    assert result["gate"]["blocking"] == ["G6"]
    assert result["report_status"] == "draft"
    assert f"batch_status={batch_status}" in g6["detail"]
    assert reason_code in g6["detail"]
    assert "phase1_batch_status_gating_only" in g6["detail"]
    assert "覆盖集合完整，无未解决失败" not in g6["detail"]
    if batch_status == "partial":
        assert "本轮 partial 不允许放行" in g6["detail"]
    assert _row(
        db_path,
        "SELECT report_status FROM report_snapshots WHERE id = ?",
        (result["snapshot_id"],),
    )[0] == "draft"


def test_g6_completed_batch_with_full_coverage_passes_with_phase1_disclosure(
    conn, db_path, reports_dir
):
    """BS-01：completed 且覆盖完整、计数一致才可能通过；detail 必须披露仅第一阶段门控。"""

    pid, did = _project(conn)
    first = _reference(conn, pid, did, seq_no=1)
    second = _reference(conn, pid, did, seq_no=2)
    batch_id = _batch(conn, pid, did, batch_status="completed")
    _verification(conn, first, batch_id=batch_id)
    _verification(conn, second, batch_id=batch_id)
    result = _generate({"project_id": pid}, db_path)
    g6 = _gate_codes(result)["G6"]

    # 反面断言：若门控写成“一律拒绝”，这里的 passed/final 断言会失败。
    assert g6["passed"] is True
    assert result["gate"]["passed"] is True
    assert result["report_status"] == "final"
    assert "batch_status=completed" in g6["detail"]
    assert "覆盖集合完整，无未解决失败" in g6["detail"]
    assert "phase1_batch_status_gating_only" in g6["detail"]
    assert "未完成内容级证据资格验证" in g6["detail"]


def test_g6_multiple_current_batches_blocks_even_if_completed(conn, db_path, reports_dir):
    """BS-08：同一文档多条 is_current=1（即使都是 completed 且各自有成功记录）必须阻断。"""

    pid, did = _project(conn)
    ref_id = _reference(conn, pid, did)
    first = _batch(conn, pid, did, is_current=1, batch_status="completed")
    second = _batch(conn, pid, did, is_current=1, batch_status="completed")
    _verification(conn, ref_id, batch_id=first)
    _verification(conn, ref_id, batch_id=second)
    result = _generate({"project_id": pid}, db_path)
    g6 = _gate_codes(result)["G6"]

    assert g6["passed"] is False
    assert result["gate"]["blocking"] == ["G6"]
    assert result["report_status"] == "draft"
    assert "multiple_current_batches" in g6["detail"]
    assert "2 条" in g6["detail"]
    assert "phase1_batch_status_gating_only" in g6["detail"]


def test_g6_batch_project_mismatch_blocks_even_if_completed_and_full(
    conn, db_path, reports_dir
):
    """BS-09：批次 project_id 与文档项目不一致必须阻断（即使 completed 且覆盖完整）。"""

    pid, did = _project(conn)
    other_pid = int(
        conn.execute("INSERT INTO projects(title, is_demo) VALUES ('其他项目', 1)").lastrowid
    )
    ref_id = _reference(conn, pid, did)
    batch_id = _batch(
        conn, other_pid, did, is_current=1, batch_status="completed", done_refs=1
    )
    _verification(conn, ref_id, batch_id=batch_id)
    result = _generate({"project_id": pid}, db_path)
    g6 = _gate_codes(result)["G6"]

    # 反面断言：若只检查 completed 与计数/覆盖而忽略项目归属，该构造会被放行。
    assert g6["passed"] is False
    assert result["gate"]["blocking"] == ["G6"]
    assert result["report_status"] == "draft"
    assert "project_mismatch" in g6["detail"]
    assert "项目归属" in g6["detail"]
    assert "phase1_batch_status_gating_only" in g6["detail"]


@pytest.mark.parametrize("bad_status", ["weird_status", ""])
def test_g6_unknown_batch_status_blocks_fail_closed(
    conn, db_path, reports_dir, bad_status
):
    """BS-10：绕过 CHECK 的未知/非法状态必须 fail-closed 阻断。"""

    pid, did = _project(conn)
    ref_id = _reference(conn, pid, did)
    conn.execute("PRAGMA ignore_check_constraints = ON")
    try:
        batch_id = _batch(conn, pid, did, batch_status=bad_status, done_refs=1)
    finally:
        conn.execute("PRAGMA ignore_check_constraints = OFF")
    _verification(conn, ref_id, batch_id=batch_id)
    result = _generate({"project_id": pid}, db_path)
    g6 = _gate_codes(result)["G6"]

    # 反面断言：若只枚举 failed/running/pending/interrupted/partial，未知值会漏过并放行。
    assert g6["passed"] is False
    assert result["gate"]["blocking"] == ["G6"]
    assert result["report_status"] == "draft"
    assert "batch_status_unknown" in g6["detail"]
    assert "phase1_batch_status_gating_only" in g6["detail"]


def test_g6_missing_batch_status_blocks_fail_closed(conn, db_path, reports_dir):
    """BS-10：批次状态缺失（None）同样按未知状态 fail-closed 阻断。"""

    pid, did = _project(conn)
    ref_id = _reference(conn, pid, did)
    batch_id = _batch(conn, pid, did, batch_status="completed", done_refs=1)
    _verification(conn, ref_id, batch_id=batch_id)
    data = report_service.collect_report_data(pid, db_path=db_path)
    data["current_batches"][0]["batch_status"] = None
    gate = report_service.evaluate_gate(data)
    g6 = {item["gate"]: item for item in gate["items"]}["G6"]

    assert g6["passed"] is False
    assert gate["status"] == "draft"
    assert "G6" in gate["blocking"]
    assert "batch_status_unknown" in g6["detail"]
    assert "phase1_batch_status_gating_only" in g6["detail"]


def test_g6_completed_batch_still_blocks_missing_coverage(conn, db_path, reports_dir):
    """门控只加在既有判定之前：completed 批次仍须通过覆盖缺失检查。"""

    pid, did = _project(conn)
    first = _reference(conn, pid, did, seq_no=1)
    _reference(conn, pid, did, seq_no=2)
    batch_id = _batch(conn, pid, did, batch_status="completed", done_refs=1)
    _verification(conn, first, batch_id=batch_id)
    result = _generate({"project_id": pid}, db_path)
    g6 = _gate_codes(result)["G6"]

    assert g6["passed"] is False
    assert "batch_status=completed" in g6["detail"]
    assert "#2" in g6["detail"]
    assert result["report_status"] == "draft"


def test_g7_zero_watermark_is_recorded(conn, db_path, reports_dir):
    pid, did = _project(conn)
    ref_id = _reference(conn, pid, did)
    _verification(conn, ref_id)
    result = _generate({"project_id": pid}, db_path)
    assert result["review_event_watermark"] == 0
    assert _gate_codes(result)["G7"]["passed"] is True
    assert _row(
        db_path,
        "SELECT review_event_watermark FROM report_snapshots WHERE id = ?",
        (result["snapshot_id"],),
    )[0] == 0


def test_multiple_gate_failures_are_all_listed(conn, db_path, reports_dir):
    pid, did = _project(conn, parse_status="pending")
    ref_id = _reference(conn, pid, did)
    _verification(conn, ref_id)
    _finding(conn, pid, did, status="open")
    _batch(conn, pid, did, batch_status="partial", failed_refs=1, unresolved_failures=1)
    result = _generate({"project_id": pid}, db_path)
    assert result["report_status"] == "draft"
    assert result["gate"]["blocking"] == ["G1", "G4", "G6"]
    assert _row(
        db_path,
        "SELECT report_status FROM report_snapshots WHERE id = ?",
        (result["snapshot_id"],),
    )[0] == "draft"


def test_gate_and_snapshot_share_the_same_view(conn, db_path, reports_dir):
    pid, did = _project(conn)
    ref_id = _reference(conn, pid, did)
    batch_id = _batch(conn, pid, did)
    _verification(conn, ref_id, batch_id=batch_id)
    finding_id = _finding(conn, pid, did, status="open")

    result = _generate({"project_id": pid}, db_path)
    assert result["report_status"] == "draft"

    # 事后关闭 Finding：预览变终版，但既有快照仍是草稿，且不重算
    _close_finding(db_path, finding_id)
    assert report_service.preview_report(pid, db_path=db_path)["gate"]["status"] == "final"
    assert _row(
        db_path,
        "SELECT report_status FROM report_snapshots WHERE id = ?",
        (result["snapshot_id"],),
    )[0] == "draft"
    reread = report_service.read_snapshot(result["snapshot_id"], db_path=db_path)
    assert "草稿（draft）" in reread["content"].decode("utf-8")
    assert "终版（final）" not in reread["content"].decode("utf-8")


# ---------------------------------------------------------------- 覆盖缺口披露


def test_coverage_gaps_are_disclosed(conn, db_path, reports_dir):
    """档 B：有缺口但已枚举 → 允许终版，同时必须履行五条展示义务。"""

    pid, did = _project(
        conn,
        parse_status="partial",
        coverage=_coverage(
            content_truncated=True,
            section_coverage_sufficient=False,
            section_affecting_unsupported=["段落 12 含文本框"],
            global_uncovered=["文本框 2 处"],
            issues=[{"code": "textbox", "message": "文本框内容未覆盖"}],
            scanned_paragraphs=8,
        ),
    )
    ref_id = _reference(conn, pid, did)
    batch_id = _batch(conn, pid, did)
    _verification(conn, ref_id, batch_id=batch_id)
    result = _generate({"project_id": pid}, db_path)

    html = (reports_dir / result["snapshot_path"]).read_text(encoding="utf-8")
    assert "已被截断" in html
    assert "章节覆盖不足" in html
    assert "未覆盖区域：文本框 2 处" in html
    assert "段落 12 含文本框" in html
    assert "文本框内容未覆盖" in html
    # 五条展示义务：首部警示 + 摘要标 limited_coverage + 档位写入门禁 detail
    assert report_service.LIMITED_COVERAGE_BANNER in html
    assert "limited_coverage" in html
    assert "档 B" in _gate_codes(result)["G1"]["detail"]
    assert result["report_status"] == "final"


def test_band_b_zero_findings_notes_missing_hints(conn, db_path, reports_dir):
    """档 B + 零 Finding：必须写明“零条提示不等于已复核且未覆盖区域提示可能缺失”。"""

    pid, did = _project(
        conn,
        coverage=_coverage(
            section_coverage_sufficient=False,
            section_affecting_unsupported=["段落 3 含 OMML 公式"],
        ),
    )
    ref_id = _reference(conn, pid, did)
    batch_id = _batch(conn, pid, did)
    _verification(conn, ref_id, batch_id=batch_id)
    result = _generate({"project_id": pid}, db_path)
    html = (reports_dir / result["snapshot_path"]).read_text(encoding="utf-8")
    assert "零条提示不等于已复核" in html
    assert "未覆盖区域的提示可能缺失" in html


def test_band_c_coverage_is_draft_only(conn, db_path, reports_dir):
    """档 C：缺口未枚举 → 一律草稿。"""

    pid, did = _project(
        conn,
        coverage=_coverage(content_truncated=True, section_coverage_sufficient=False),
    )
    ref_id = _reference(conn, pid, did)
    batch_id = _batch(conn, pid, did)
    _verification(conn, ref_id, batch_id=batch_id)
    result = _generate({"project_id": pid}, db_path)
    g1 = _gate_codes(result)["G1"]
    assert g1["passed"] is False
    assert "coverage_truncation_not_disclosed" in g1["detail"]
    assert result["report_status"] == "draft"


def test_forbidden_full_text_claims_are_rejected(ready, db_path, reports_dir):
    """渲染后自检：正文出现被禁止的覆盖类表述时拒绝发布。"""

    original = report_service._render_document
    try:
        report_service._render_document = lambda document: "<p>全文已扫描</p>"
        with pytest.raises(report_service.ReportError) as excinfo:
            _generate(ready, db_path)
    finally:
        report_service._render_document = original
    assert "被禁止的覆盖类表述" in str(excinfo.value)
    assert list(reports_dir.rglob("*.html")) == []


# ---------------------------------------------------------------- 第一层读路径诚实化


def test_g7_readback_failure_forces_draft(ready, db_path, reports_dir, monkeypatch):
    """G7 不再是字面 True：回读校验发现差异即不通过，报告只能出草稿。"""

    def _fail(path, *, data, gate):
        return False, "生成后回读校验不通过：模拟差异"

    monkeypatch.setattr(report_service, "_readback_check", _fail)
    result = _generate(ready, db_path)
    g7 = _gate_codes(result)["G7"]
    assert g7["passed"] is False
    assert "模拟差异" in g7["detail"]
    assert result["report_status"] == "draft"
    assert "G7" in result["gate"]["blocking"]
    assert _row(
        db_path,
        "SELECT report_status FROM report_snapshots WHERE id = ?",
        (result["snapshot_id"],),
    )[0] == "draft"


def test_g7_readback_detail_records_real_comparison(ready, db_path):
    result = _generate(ready, db_path)
    g7 = _gate_codes(result)["G7"]
    assert g7["passed"] is True
    assert "生成后回读校验通过" in g7["detail"]
    assert result["document_version"] in g7["detail"]
    assert f"review_event_watermark={result['review_event_watermark']}" in g7["detail"]


def test_snapshot_embeds_g1_verdict_and_batch_facts(ready, db_path):
    result = _generate(ready, db_path)
    ref_state = json.loads(
        _row(
            db_path,
            "SELECT ref_state_json FROM report_snapshots WHERE id = ?",
            (result["snapshot_id"],),
        )[0]
    )
    assert ref_state["g1_verdict"]["band"] == "A"
    assert ref_state["g1_verdict"]["passed"] is True
    assert ref_state["g1_reason_codes"] == []
    coverage_flags = ref_state["g1_verdict"]["coverage"]
    assert coverage_flags["declared"] is True
    assert coverage_flags["section_coverage_sufficient"] is True
    assert coverage_flags["content_truncated"] is False
    assert coverage_flags["reference_section_detected"] is True
    batch = ref_state["verification_batch"]
    assert batch["id"] == ready["batch_id"]
    assert batch["document_id"] == ready["document_id"]
    assert batch["batch_status"] == "completed"
    assert (batch["total_refs"], batch["done_refs"], batch["failed_refs"], batch["unresolved_failures"]) == (1, 1, 0, 0)
    reference = ref_state["references"][0]
    assert reference["query_hash"]
    assert reference["in_batch"] is True


def _set_edited_fields(conn, ref_id: int, payload: dict) -> None:
    conn.execute(
        'UPDATE "references" SET edited_fields = ? WHERE id = ?',
        (json.dumps(payload, ensure_ascii=False), ref_id),
    )


def test_content_confirmation_labels_come_from_edited_fields(conn, db_path, reports_dir):
    """报告“人工确认”列读真实数据源（edited_fields.fingerprint），并区分四种状态。"""

    pid, did = _project(conn)
    ref_id = _reference(conn, pid, did)
    batch_id = _batch(conn, pid, did)
    _verification(conn, ref_id, batch_id=batch_id)
    row = reference_repo.fetch_reference(conn, ref_id)
    from services import reference_edit_service

    current = reference_edit_service.fingerprint(row)
    _set_edited_fields(conn, ref_id, {"fields": [], "confirmed": {"at": "2026-12-20T00:00:00.000Z", "role": "student", "fingerprint": current}})
    result = _generate({"project_id": pid}, db_path)
    html = (reports_dir / result["snapshot_path"]).read_text(encoding="utf-8")
    assert "已确认（当前内容）" in html

    conn.execute('UPDATE "references" SET title = ? WHERE id = ?', ("新的标题", ref_id))
    second = _generate({"project_id": pid}, db_path)
    html2 = (reports_dir / second["snapshot_path"]).read_text(encoding="utf-8")
    assert "已确认（内容已变更）" in html2

    _set_edited_fields(conn, ref_id, {"fields": [], "confirmed": {"at": "2026-12-20T00:00:00.000Z"}})
    third = _generate({"project_id": pid}, db_path)
    html3 = (reports_dir / third["snapshot_path"]).read_text(encoding="utf-8")
    assert "旧确认痕迹、无法校验" in html3

    conn.execute(
        'UPDATE "references" SET edited_fields = ? WHERE id = ?', ("{not-json", ref_id)
    )
    fourth = _generate({"project_id": pid}, db_path)
    html4 = (reports_dir / fourth["snapshot_path"]).read_text(encoding="utf-8")
    assert "确认历史损坏" in html4
    assert fourth["snapshot_id"] > 0


def test_audit_marks_snapshot_of_other_document_version(conn, db_path, reports_dir, ready):
    snapshot_id = _insert_raw_snapshot(
        conn,
        ready["project_id"],
        ready["document_id"],
        snapshot_path=f"{ready['project_id']}/{'d' * 32}.html",
    )
    audit = report_service.audit_snapshots(ready["project_id"], db_path=db_path)
    record = next(item for item in audit["snapshots"] if item["id"] == snapshot_id)
    assert record["belongs_to_current_version"] is False
    assert record["current_conclusion"] is False
    assert "该快照不属于当前文档版本" in record["version_message"]
    assert any(
        issue["kind"] == report_service.SNAPSHOT_STATUS_NOT_CURRENT_VERSION
        for issue in audit["issues"]
    )


def test_report_scope_excludes_previous_document_version(conn, db_path, reports_dir, ready):
    """旧版本回应仍可见于库中，但不进入当前版本的报告。"""

    old_document_id = ready["document_id"]
    old_finding = _finding(conn, ready["project_id"], old_document_id, status="open", index=7)
    review_service.append_student_submission(
        finding_id=old_finding, statement="旧版本专属说明ABC", db_path=db_path
    )
    conn.execute(
        "UPDATE documents SET is_current = 0 WHERE id = ?", (old_document_id,)
    )
    new_document_id = int(
        conn.execute(
            """INSERT INTO documents(project_id, original_filename, stored_key, mime_type,
                                     file_ext, file_size, sha256, parse_status, content_text,
                                     scan_coverage_json, citation_sync, reference_list_sync)
               VALUES (?, 'v2.docx', ?, ?, 'docx', 128, ?, 'success', '正文', ?, 'synced', 'synced')""",
            (
                ready["project_id"],
                f"key-v2-{ready['project_id']}",
                DOCX_MIME,
                hashlib.sha256(f"doc-v2-{ready['project_id']}".encode()).hexdigest(),
                json.dumps(_coverage(), ensure_ascii=False),
            ),
        ).lastrowid
    )
    new_ref = _reference(conn, ready["project_id"], new_document_id, seq_no=1)
    new_batch = _batch(conn, ready["project_id"], new_document_id)
    _verification(conn, new_ref, batch_id=new_batch)

    result = _generate({"project_id": ready["project_id"]}, db_path)
    html = (reports_dir / result["snapshot_path"]).read_text(encoding="utf-8")
    assert "旧版本专属说明ABC" not in html
    # 数据未被删除，只是不进入当前报告作用域
    assert _row(db_path, "SELECT COUNT(*) FROM reviews WHERE finding_id = ?", (old_finding,))[0] == 1


# ---------------------------------------------------------------- 大体积 / 多长文本


def test_large_report_roundtrip_without_truncation(conn, db_path, reports_dir):
    pid, did = _project(conn)
    ref_id = _reference(conn, pid, did)
    _verification(conn, ref_id)

    long_texts: list[str] = []
    for index in range(3):
        quote = f"quote-{index}:" + "引" * 6000
        long_texts.append(quote)
        finding_id = _finding(conn, pid, did, status="open", quote=quote, index=index)
        submission = None
        for round_no in range(2):
            statement = f"说明{index}-{round_no}：" + "述" * 5000
            long_texts.append(statement)
            submission = review_service.append_student_submission(
                finding_id=finding_id, statement=statement, db_path=db_path
            )
            attachment_service.attach_to_review(
                review_id=submission["review"]["id"],
                original_filename=f"证据-{index}-{round_no}.png",
                data=b"\x89PNG\r\n\x1a\n" + bytes([index, round_no]) * 16,
                db_path=db_path,
            )
            reason = f"意见{index}-{round_no}：" + "核" * 4500
            long_texts.append(reason)
            review_service.append_teacher_decision(
                finding_id=finding_id,
                conclusion="need_more",
                reason=reason,
                in_response_to_review_id=submission["review"]["id"],
                db_path=db_path,
            )

    result = _generate({"project_id": pid}, db_path)
    content = result["content"]
    assert len(content) > 60000
    html = content.decode("utf-8")
    for text in long_texts:
        assert text in html

    # 生成 → 保存 → 重读 → SHA-256 一致 → 历史列表正常 → 下载字节一致
    path = reports_dir / result["snapshot_path"]
    assert hashlib.sha256(path.read_bytes()).hexdigest() == result["sha256"]
    reread = report_service.read_snapshot(result["snapshot_id"], db_path=db_path)
    assert reread["status"] == report_service.SNAPSHOT_STATUS_OK
    assert reread["content"] == path.read_bytes() == content
    audit = report_service.audit_snapshots(pid, db_path=db_path)
    assert audit["issues"] == []
    assert audit["snapshots"][0]["status"] == report_service.SNAPSHOT_STATUS_OK

    # 告警必须覆盖每一个超长字段，且都声明未截断
    warnings = result["warnings"]
    assert len(warnings) == len(long_texts)
    assert all("已完整保留，未截断" in item for item in warnings)

    # 生成后追加长文本不改变既有快照字节
    review_service.append_student_submission(
        finding_id=finding_id, statement="新增：" + "补" * 5000, db_path=db_path
    )
    again = report_service.read_snapshot(result["snapshot_id"], db_path=db_path)
    assert again["content"] == content
    assert "新增：" not in again["content"].decode("utf-8")


# ---------------------------------------------------------------- Phase 5 状态语义与披露


def _embedded_json(html: str, element_id: str) -> dict:
    match = re.search(
        rf'<script type="application/json" id="{element_id}">(.*?)</script>', html, re.S
    )
    assert match is not None, element_id
    return json.loads(match.group(1))


def _rewrite_embedded_json(html: str, element_id: str, mutate) -> str:
    pattern = re.compile(
        rf'(<script type="application/json" id="{element_id}">)(.*?)(</script>)', re.S
    )
    match = pattern.search(html)
    assert match is not None, element_id
    payload = json.loads(match.group(2))
    mutate(payload)
    replacement = (
        json.dumps(payload, ensure_ascii=False, sort_keys=True)
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("&", "\\u0026")
    )
    return html[: match.start(2)] + replacement + html[match.end(2) :]


def test_final_meaning_is_explicit_and_not_an_approval(ready, db_path, reports_dir):
    """防“终版=都没问题/审核通过”的误读：终版含义必须写出且无审核结论措辞。"""

    result = _generate(ready, db_path)
    assert result["report_status"] == "final"
    html = (reports_dir / result["snapshot_path"]).read_text(encoding="utf-8")

    assert report_service.REPORT_FINAL_MEANING_TEXT in html
    assert "G1–G7" in html
    assert "不等于全部文献已确认匹配" in html
    assert "不等于没有遗留事项" in html
    assert "不等于学校或任何机构的审核结论" in html
    assert "审核通过" not in html
    assert "检查合格" not in html

    meta = _embedded_json(html, "pp-report-meta")
    assert meta["status_dimensions"]["report_generation"]["status"] == "final"
    assert (
        meta["status_dimensions"]["report_generation"]["meaning"]
        == report_service.REPORT_FINAL_MEANING_TEXT
    )


def test_final_report_summarizes_non_matched_statuses_with_reasons(
    conn, db_path, reports_dir
):
    """防“终版摘要里非 matched 状态消失”：计数、编号与原因都要在终版中可见。"""

    pid, did = _project(conn)
    _reference(conn, pid, did, seq_no=1, match_status="matched")
    _reference(conn, pid, did, seq_no=2, match_status="needs_review")
    _reference(conn, pid, did, seq_no=3, match_status="needs_review")
    inconsistent_id = _reference(conn, pid, did, seq_no=4, match_status="inconsistent")
    conn.execute(
        'UPDATE "references" SET diff_json = ? WHERE id = ?',
        (
            json.dumps(
                {
                    "conflicts": [
                        {"field": "title", "local": "本地标题 A", "external": "外部标题 B"}
                    ]
                },
                ensure_ascii=False,
            ),
            inconsistent_id,
        ),
    )
    _reference(conn, pid, did, seq_no=5, match_status="not_found")
    batch_id = _batch(conn, pid, did)
    for reference_id, status in conn.execute(
        'SELECT id, match_status FROM "references" WHERE document_id = ? ORDER BY seq_no',
        (did,),
    ).fetchall():
        _verification(conn, reference_id, match_status=status, batch_id=batch_id)

    result = _generate({"project_id": pid}, db_path)
    assert result["report_status"] == "final", result["gate"]
    html = (reports_dir / result["snapshot_path"]).read_text(encoding="utf-8")

    assert (
        "matched 1 条；not_found 1 条；inconsistent 1 条；"
        "needs_review 2 条；unverified 0 条"
    ) in html
    assert "存在文献核验遗留：" in html
    assert "非 matched 4 条" in html
    assert "仅候选记录，证据不足，未作为匹配成功" in html
    assert "与外部记录冲突字段：title（本地=本地标题 A，外部=外部标题 B）" in html
    assert "测试文献 2" in html and "测试文献 3" in html and "测试文献 4" in html

    meta = _embedded_json(html, "pp-report-meta")
    summary = meta["verification_summary"]
    assert summary["matched_count"] == 1
    assert summary["not_found_count"] == 1
    assert summary["inconsistent_count"] == 1
    assert summary["needs_review_count"] == 2
    assert summary["unverified_count"] == 0
    assert summary["non_matched_count"] == 4
    assert summary["legacy_count"] == 4
    assert [item["seq_no"] for item in summary["legacy_items"]] == [2, 3, 4, 5]


def test_unclosed_findings_and_reference_legacy_are_separate_blocks(
    conn, db_path, reports_dir
):
    """防“两块遗留混成一个未解决项”：Finding 与文献核验遗留必须各自成块、各自计数。"""

    pid, did = _project(conn)
    ref_id = _reference(conn, pid, did, match_status="needs_review")
    batch_id = _batch(conn, pid, did)
    _verification(conn, ref_id, match_status="needs_review", batch_id=batch_id)
    _finding(conn, pid, did, status="open")

    result = _generate({"project_id": pid}, db_path)
    html = (reports_dir / result["snapshot_path"]).read_text(encoding="utf-8")

    assert "遗留事项一：未关闭的审查提示（审查流程遗留，共 1 条）" in html
    assert "遗留事项二：文献核验遗留（非 matched / 未核验 / 缓存回退，共 1 条）" in html
    assert "文献核验遗留合计 1 条" in html
    assert "这些与未关闭 Finding 分开统计" in html

    meta = _embedded_json(html, "pp-report-meta")
    assert meta["workflow_summary"]["unresolved_findings"] == 1
    assert meta["verification_summary"]["legacy_count"] == 1
    assert meta["verification_summary"]["needs_review_count"] == 1


def test_zero_findings_wording_is_not_reassurance(conn, db_path, reports_dir):
    """防“零 Finding 被写成论文没有问题”：必须说明不等于已复核、不等于文献正确。"""

    pid, did = _project(conn)
    ref_id = _reference(conn, pid, did)
    batch_id = _batch(conn, pid, did)
    _verification(conn, ref_id, batch_id=batch_id)

    result = _generate({"project_id": pid}, db_path)
    html = (reports_dir / result["snapshot_path"]).read_text(encoding="utf-8")

    assert report_service.ZERO_FINDINGS_TEXT in html
    assert "本次未产生提示，不等于已复核，也不等于文献正确" in html
    assert "论文没有问题" not in html
    assert "未发现问题" not in html
    meta = _embedded_json(html, "pp-report-meta")
    assert meta["workflow_summary"]["zero_findings"] is True


def test_teacher_single_finding_decision_is_not_whole_paper_approval(ready, db_path, reports_dir):
    """防“教师确认单条 Finding 被读成论文整体通过”：只表述该条已清除/已确认。"""

    result = _generate(ready, db_path)
    html = (reports_dir / result["snapshot_path"]).read_text(encoding="utf-8")
    assert "已关闭（该条已清除，教师确认）" in html
    assert "该条已清除（教师确认，仅针对该条 Finding）" in html
    assert "已关闭（予以通过）" not in html
    assert report_service.TEACHER_FINDING_SCOPE_TEXT in html
    assert "不代表论文整体通过" in html


def test_teacher_confirmed_finding_uses_single_item_wording(conn, db_path, reports_dir):
    pid, did = _project(conn)
    ref_id = _reference(conn, pid, did)
    batch_id = _batch(conn, pid, did)
    _verification(conn, ref_id, batch_id=batch_id)
    finding_id = _finding(conn, pid, did, status="open")
    submission = review_service.append_student_submission(
        finding_id=finding_id, statement="已补充材料", db_path=db_path
    )
    review_service.append_teacher_decision(
        finding_id=finding_id,
        conclusion="confirmed",
        reason="核实后该条成立",
        in_response_to_review_id=submission["review"]["id"],
        db_path=db_path,
    )

    result = _generate({"project_id": pid}, db_path)
    assert result["report_status"] == "final"
    html = (reports_dir / result["snapshot_path"]).read_text(encoding="utf-8")
    assert "已关闭（该条问题成立，教师确认）" in html
    assert "该条问题成立（教师确认，仅针对该条 Finding）" in html
    assert "已关闭（问题成立）" not in html


def test_b_line_no_fingerprint_disclosure_present_in_report(ready, db_path, reports_dir):
    """防“B 线不记内容指纹只写在模块文档里”：报告正文与内嵌 JSON 都要披露。"""

    result = _generate(ready, db_path)
    html = (reports_dir / result["snapshot_path"]).read_text(encoding="utf-8")
    assert confirmation_service.NO_FINGERPRINT_DISCLOSURE in html
    assert "本期 B 线人工复核事件不含内容指纹" in html
    assert "无法判断其针对的是哪一版书目文字" in html
    assert "系统不回填、不推断" in html
    meta = _embedded_json(html, "pp-report-meta")
    ref_state = _embedded_json(html, "pp-ref-state")
    assert meta["b_line_no_fingerprint_disclosure"] == confirmation_service.NO_FINGERPRINT_DISCLOSURE
    assert ref_state["b_line_no_fingerprint_disclosure"] == confirmation_service.NO_FINGERPRINT_DISCLOSURE


def test_zero_reference_document_discloses_no_verification(conn, db_path, reports_dir):
    """防零文献文档显示覆盖完整/全部已核验：必须写有效参考文献 0 条，未执行任何核验。"""

    pid, did = _project(conn)
    _batch(conn, pid, did)

    result = _generate({"project_id": pid}, db_path)
    html = (reports_dir / result["snapshot_path"]).read_text(encoding="utf-8")
    assert report_service.ZERO_REFERENCES_TEXT in html
    assert "有效参考文献 0 条，未执行任何核验" in html
    assert "覆盖完整" not in html
    assert "全部已核验" not in html
    meta = _embedded_json(html, "pp-report-meta")
    assert meta["verification_summary"]["zero_references"] is True
    assert meta["verification_summary"]["matched_count"] == 0


# ---------------------------------------------------------------- 零有效参考文献阻断（BS-12 / ZR-01 / G2G6-04）


def test_zr01_true_zero_references_blocks_g2_and_g6_with_disclosure(
    conn, db_path, reports_dir
):
    """真实零文献（parse_status=success 且覆盖充分）即使批次 completed 也必须阻断。"""

    pid, did = _project(conn)
    _batch(conn, pid, did, batch_status="completed", total_refs=0, done_refs=0)
    result = _generate({"project_id": pid}, db_path)
    gates = _gate_codes(result)

    for code in ("G2", "G6"):
        assert gates[code]["passed"] is False
        assert "有效参考文献 0 条，未执行任何核验" in gates[code]["detail"]
        assert "zero_references" in gates[code]["detail"]
        assert "zero_references_parse_failed" not in gates[code]["detail"]
        assert "zero_references_coverage_incomplete" not in gates[code]["detail"]
    assert "phase1_batch_status_gating_only" in gates["G6"]["detail"]
    assert result["report_status"] == "draft"
    assert {"G2", "G6"} <= set(result["gate"]["blocking"])

    html = (reports_dir / result["snapshot_path"]).read_text(encoding="utf-8")
    assert "有效参考文献 0 条，未执行任何核验" in html
    assert "确认文献条目为 0 条" in html
    for forbidden in ("核验通过", "覆盖完整", "无需核验"):
        assert forbidden not in html
    meta = _embedded_json(html, "pp-report-meta")
    assert meta["verification_summary"]["zero_references"] is True
    assert (
        meta["verification_summary"]["zero_references_reason_code"] == "zero_references"
    )
    assert meta["report_status"] == "draft"


@pytest.mark.parametrize("parse_status", ["failed", "pending"])
def test_zr01_zero_references_parse_failure_is_not_true_zero(
    conn, db_path, reports_dir, parse_status
):
    """解析失败时文献列表不可信：必须用独立原因码，不得表述为“该文档没有参考文献”。"""

    pid, did = _project(conn, parse_status=parse_status)
    _batch(conn, pid, did, batch_status="completed", total_refs=0, done_refs=0)
    result = _generate({"project_id": pid}, db_path)
    gates = _gate_codes(result)

    for code in ("G2", "G6"):
        assert gates[code]["passed"] is False
        assert "有效参考文献 0 条，未执行任何核验" in gates[code]["detail"]
        assert "zero_references_parse_failed" in gates[code]["detail"]
        assert "文献列表不可信" in gates[code]["detail"]
        assert "该文档没有参考文献" not in gates[code]["detail"]
        assert "确认文献条目为 0 条" not in gates[code]["detail"]
    assert result["report_status"] == "draft"

    html = (reports_dir / result["snapshot_path"]).read_text(encoding="utf-8")
    assert "有效参考文献 0 条，未执行任何核验" in html
    assert "文献列表不可信" in html
    assert "该文档没有参考文献" not in html
    assert "确认文献条目为 0 条" not in html
    meta = _embedded_json(html, "pp-report-meta")
    assert (
        meta["verification_summary"]["zero_references_reason_code"]
        == "zero_references_parse_failed"
    )


@pytest.mark.parametrize(
    ("parse_status", "coverage_overrides"),
    [
        ("partial", {}),
        (
            "success",
            {
                "content_truncated": True,
                "section_coverage_sufficient": False,
                "section_affecting_unsupported": ["正文被截断，可能未覆盖参考文献区域"],
            },
        ),
        ("success", {"reference_section_detected": False}),
    ],
)
def test_zr01_zero_references_incomplete_coverage_is_not_true_zero(
    conn, db_path, reports_dir, parse_status, coverage_overrides
):
    """解析覆盖不完整时文献列表可能缺失：必须用独立原因码与独立文案。"""

    pid, did = _project(
        conn, parse_status=parse_status, coverage=_coverage(**coverage_overrides)
    )
    _batch(conn, pid, did, batch_status="completed", total_refs=0, done_refs=0)
    result = _generate({"project_id": pid}, db_path)
    gates = _gate_codes(result)

    for code in ("G2", "G6"):
        assert gates[code]["passed"] is False
        assert "有效参考文献 0 条，未执行任何核验" in gates[code]["detail"]
        assert "zero_references_coverage_incomplete" in gates[code]["detail"]
        assert "覆盖不完整" in gates[code]["detail"]
        assert "文献列表可能缺失" in gates[code]["detail"]
        assert "该文档没有参考文献" not in gates[code]["detail"]
        assert "确认文献条目为 0 条" not in gates[code]["detail"]
    assert result["report_status"] == "draft"

    html = (reports_dir / result["snapshot_path"]).read_text(encoding="utf-8")
    assert "有效参考文献 0 条，未执行任何核验" in html
    assert "文献列表可能缺失" in html
    assert "该文档没有参考文献" not in html
    assert "确认文献条目为 0 条" not in html
    meta = _embedded_json(html, "pp-report-meta")
    assert (
        meta["verification_summary"]["zero_references_reason_code"]
        == "zero_references_coverage_incomplete"
    )


def test_zr01_zero_references_without_batch_still_reports_zero_reason(
    conn, db_path, reports_dir
):
    """ZR-01：批次不存在时零文献仍须给出 zero_references，而不是仅报无批次。"""

    pid, _ = _project(conn)
    result = _generate({"project_id": pid}, db_path)
    gates = _gate_codes(result)
    for code in ("G2", "G6"):
        assert gates[code]["passed"] is False
        assert "zero_references" in gates[code]["detail"]
        assert "有效参考文献 0 条，未执行任何核验" in gates[code]["detail"]
    assert "no_current_batch" not in gates["G6"]["detail"]
    assert result["report_status"] == "draft"


def test_partial_parse_with_references_is_not_affected_by_zero_rule(
    conn, db_path, reports_dir
):
    """有文献但解析 partial 时仍走既有 G1/G3 路径，不得被零文献规则误伤。"""

    pid, did = _project(
        conn,
        parse_status="partial",
        coverage=_coverage(
            content_truncated=True,
            section_coverage_sufficient=False,
            section_affecting_unsupported=["正文被截断，可能未覆盖参考文献区域"],
        ),
    )
    ref_id = _reference(conn, pid, did)
    batch_id = _batch(conn, pid, did)
    _verification(conn, ref_id, batch_id=batch_id)
    result = _generate({"project_id": pid}, db_path)
    gates = _gate_codes(result)

    assert gates["G1"]["passed"] is True
    assert gates["G2"]["passed"] is True
    assert gates["G6"]["passed"] is True
    assert "zero_references" not in gates["G2"]["detail"]
    assert "zero_references" not in gates["G6"]["detail"]
    assert result["report_status"] == "final"


def test_g7_readback_covers_new_semantic_keys(ready, db_path, reports_dir):
    """防“新增 JSON 键未被回读校验覆盖”：篡改任一新增键都必须让 G7 不通过。"""

    result = _generate(ready, db_path)
    path = reports_dir / result["snapshot_path"]
    data = report_service.collect_report_data(ready["project_id"], db_path=db_path)
    gate = report_service.evaluate_gate(data)
    data["g1"] = gate["g1"]

    ok, detail = report_service._readback_check(path, data=data, gate=gate)
    assert ok is True, detail
    assert "状态维度" in detail and "B 线无指纹披露" in detail

    original = path.read_text(encoding="utf-8")
    mutations = [
        (
            "pp-report-meta",
            lambda payload: payload["verification_summary"].__setitem__("matched_count", 999),
            "pp-report-meta.verification_summary",
        ),
        (
            "pp-report-meta",
            lambda payload: payload["workflow_summary"].__setitem__("unresolved_findings", 99),
            "pp-report-meta.workflow_summary",
        ),
        (
            "pp-report-meta",
            lambda payload: payload["status_dimensions"]["report_generation"].__setitem__(
                "status", "draft"
            ),
            "pp-report-meta.status_dimensions",
        ),
        (
            "pp-report-meta",
            lambda payload: payload.__setitem__("b_line_no_fingerprint_disclosure", "被篡改"),
            "pp-report-meta.b_line_no_fingerprint_disclosure",
        ),
        (
            "pp-ref-state",
            lambda payload: payload["verification_summary"].__setitem__("matched_count", 999),
            "pp-ref-state.verification_summary",
        ),
        (
            "pp-ref-state",
            lambda payload: payload["workflow_summary"].__setitem__("unresolved_findings", 99),
            "pp-ref-state.workflow_summary",
        ),
        (
            "pp-ref-state",
            lambda payload: payload["status_dimensions"]["report_generation"].__setitem__(
                "status", "draft"
            ),
            "pp-ref-state.status_dimensions",
        ),
        (
            "pp-ref-state",
            lambda payload: payload.__setitem__("b_line_no_fingerprint_disclosure", "被篡改"),
            "pp-ref-state.b_line_no_fingerprint_disclosure",
        ),
    ]
    for index, (element_id, mutate, expected) in enumerate(mutations):
        tampered = _rewrite_embedded_json(original, element_id, mutate)
        target = reports_dir / f"tampered-{index}.html"
        target.write_text(tampered, encoding="utf-8")
        ok, detail = report_service._readback_check(target, data=data, gate=gate)
        assert ok is False, expected
        assert expected in detail


def test_preview_exposes_three_status_dimensions(ready, db_path):
    preview = report_service.preview_report(ready["project_id"], db_path=db_path)
    assert preview["verification_summary"]["matched_count"] == 1
    assert preview["workflow_summary"]["total_findings"] == 1
    rows = view_models.report_status_dimension_rows(
        preview["gate"]["status"],
        preview["verification_summary"],
        preview["workflow_summary"],
    )
    assert [row["维度"] for row in rows] == [
        "1. 报告生成状态",
        "2. 文献核验状态",
        "3. 审查流程状态",
    ]
    assert view_models.REPORT_FINAL_MEANING == report_service.REPORT_FINAL_MEANING_TEXT
    assert view_models.REPORT_DRAFT_MEANING == report_service.REPORT_DRAFT_MEANING_TEXT
    assert view_models.ZERO_FINDINGS_NOTICE == report_service.ZERO_FINDINGS_TEXT
    assert view_models.ZERO_REFERENCES_NOTICE == report_service.ZERO_REFERENCES_TEXT
    assert view_models.verification_summary_text(
        preview["verification_summary"]
    ) == report_service._verification_counts_text(preview["verification_summary"])


def test_historical_snapshot_content_is_preserved_and_old_format_readable(
    conn, db_path, reports_dir, ready
):
    """历史快照保持原样可读：新生成不改旧文件，不含新增键的旧快照仍可读取。"""

    first = _generate(ready, db_path)
    first_path = reports_dir / first["snapshot_path"]
    first_bytes = first_path.read_bytes()

    legacy_html = "<!DOCTYPE html><html><body>旧版快照（不含新增状态键）</body></html>"
    legacy_bytes = legacy_html.encode("utf-8")
    legacy_rel = f"{ready['project_id']}/{'e' * 32}.html"
    legacy_path = reports_dir / legacy_rel
    legacy_path.write_bytes(legacy_bytes)
    document_sha = _row(
        db_path, "SELECT sha256 FROM documents WHERE id = ?", (ready["document_id"],)
    )[0]
    legacy_id = int(
        conn.execute(
            """INSERT INTO report_snapshots(project_id, document_id, report_status, generated_at,
                                            snapshot_path, sha256, document_version,
                                            review_event_watermark, ref_state_json,
                                            citation_sync_snapshot, reference_list_sync_snapshot)
               VALUES (?, ?, 'final', '2026-12-20T00:00:00.000Z', ?, ?, ?, 0, '{}',
                       'synced', 'synced')""",
            (
                ready["project_id"],
                ready["document_id"],
                legacy_rel,
                hashlib.sha256(legacy_bytes).hexdigest(),
                document_sha,
            ),
        ).lastrowid
    )

    _generate(ready, db_path)
    assert first_path.read_bytes() == first_bytes
    assert legacy_path.read_bytes() == legacy_bytes

    reread_first = report_service.read_snapshot(first["snapshot_id"], db_path=db_path)
    assert reread_first["status"] == report_service.SNAPSHOT_STATUS_OK
    assert reread_first["content"] == first_bytes

    reread_legacy = report_service.read_snapshot(legacy_id, db_path=db_path)
    assert reread_legacy["status"] == report_service.SNAPSHOT_STATUS_OK
    assert reread_legacy["content"] == legacy_bytes
    assert "旧版快照（不含新增状态键）" in reread_legacy["content"].decode("utf-8")
