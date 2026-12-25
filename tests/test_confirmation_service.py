"""D7 B 线：机器结论人工复核（PDR 11.x）。

覆盖：
- 理由 ≥10 字符（按字符）、合法结论值、expected_updated_at 不匹配零写入；
- 确认事件与投影在同一事务；重复提交同结论幂等；``none`` → NULL 映射；
- 只读投影校验只报告不改数据；修复只能追加新事件；
- B 线不改 ``match_status``、不新增成功记录、不让 G3 变通过；
- 报告并列三块；生成后再次确认，旧快照仍显示旧值。
"""

from __future__ import annotations

import hashlib
import json

import pytest

import config
from services import confirmation_service, report_service, verification_service

_DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"

COVERAGE = {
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

REASON = "逐条比对 DOI 与作者后确认匹配成立"


@pytest.fixture()
def reports_dir(tmp_path, monkeypatch):
    directory = tmp_path / "reports"
    monkeypatch.setattr(config, "REPORTS_DIR", directory)
    monkeypatch.setattr(config, "STORAGE_DIR", tmp_path / "storage")
    return directory


def _setup(conn, *, match_status: str | None = "matched") -> dict:
    pid = int(
        conn.execute("INSERT INTO projects(title, is_demo) VALUES ('确认测试项目', 1)").lastrowid
    )
    did = int(
        conn.execute(
            """INSERT INTO documents(project_id, original_filename, stored_key, mime_type,
                                     file_ext, file_size, sha256, parse_status, content_text,
                                     scan_coverage_json, citation_sync, reference_list_sync)
               VALUES (?, 'a.docx', ?, ?, 'docx', 10, ?, 'success', '正文', ?, 'synced', 'synced')""",
            (
                pid,
                f"key-{pid}",
                _DOCX_MIME,
                hashlib.sha256(f"doc-{pid}".encode()).hexdigest(),
                json.dumps(COVERAGE, ensure_ascii=False),
            ),
        ).lastrowid
    )
    rid = int(
        conn.execute(
            """INSERT INTO "references"(project_id, document_id, seq_no, raw_text, origin,
                                        match_status)
               VALUES (?, ?, 1, '[1] Zhang San. A Study. Journal, 2020. doi:10.1000/xyz123',
                       'auto', ?)""",
            (pid, did, match_status),
        ).lastrowid
    )
    return {"project_id": pid, "document_id": did, "reference_id": rid}


def _events(conn, reference_id: int) -> list[dict]:
    rows = conn.execute(
        """SELECT confirmed_status, previous_status, confirmed_by_role, confirmed_by_label,
                  actor_mode, reason, confirmed_at
             FROM reference_confirmations WHERE reference_id = ? ORDER BY id""",
        (reference_id,),
    ).fetchall()
    keys = (
        "confirmed_status",
        "previous_status",
        "confirmed_by_role",
        "confirmed_by_label",
        "actor_mode",
        "reason",
        "confirmed_at",
    )
    return [dict(zip(keys, row)) for row in rows]


def _projection(conn, reference_id: int) -> str:
    return conn.execute(
        'SELECT human_review_status FROM "references" WHERE id = ?', (reference_id,)
    ).fetchone()[0]


def test_reason_shorter_than_ten_chars_writes_nothing(conn, db_path):
    seeded = _setup(conn)
    with pytest.raises(confirmation_service.ConfirmationError) as excinfo:
        confirmation_service.confirm_reference(
            seeded["reference_id"],
            confirmed_status="matched",
            reason="太短",
            actor_label="演示-学生",
            db_path=db_path,
        )
    assert "至少 10 个字符" in str(excinfo.value)
    assert _events(conn, seeded["reference_id"]) == []
    assert _projection(conn, seeded["reference_id"]) == "none"


def test_reason_length_counts_characters_not_bytes(conn, db_path):
    seeded = _setup(conn)
    # 10 个中文字符 = 30 字节；按字节判会误通过/误拒绝，这里必须按字符通过。
    outcome = confirmation_service.confirm_reference(
        seeded["reference_id"],
        confirmed_status="needs_review",
        reason="一二三四五六七八九十",
        actor_label="演示-学生",
        db_path=db_path,
    )
    assert outcome["created"] is True


def test_confirmation_writes_event_and_projection_in_one_transaction(conn, db_path):
    seeded = _setup(conn)
    outcome = confirmation_service.confirm_reference(
        seeded["reference_id"],
        confirmed_status="matched",
        reason=REASON,
        actor_label="演示-学生",
        actor_role="student",
        db_path=db_path,
    )
    assert outcome["created"] is True
    events = _events(conn, seeded["reference_id"])
    assert len(events) == 1
    assert events[0]["confirmed_status"] == "matched"
    assert events[0]["previous_status"] is None  # none → NULL
    assert events[0]["confirmed_by_role"] == "student"
    assert _projection(conn, seeded["reference_id"]) == "matched"


def test_stale_updated_at_raises_with_zero_writes(conn, db_path):
    seeded = _setup(conn)
    with pytest.raises(confirmation_service.ConfirmationStaleError):
        confirmation_service.confirm_reference(
            seeded["reference_id"],
            confirmed_status="matched",
            reason=REASON,
            actor_label="演示-学生",
            expected_updated_at="1999-01-01T00:00:00.000Z",
            db_path=db_path,
        )
    assert _events(conn, seeded["reference_id"]) == []
    assert _projection(conn, seeded["reference_id"]) == "none"


def test_repeated_same_conclusion_is_idempotent(conn, db_path):
    seeded = _setup(conn)
    first = confirmation_service.confirm_reference(
        seeded["reference_id"],
        confirmed_status="matched",
        reason=REASON,
        actor_label="演示-学生",
        db_path=db_path,
    )
    second = confirmation_service.confirm_reference(
        seeded["reference_id"],
        confirmed_status="matched",
        reason=REASON,
        actor_label="演示-学生",
        db_path=db_path,
    )
    assert first["created"] is True
    assert second["created"] is False
    assert len(_events(conn, seeded["reference_id"])) == 1


def test_illegal_status_values_are_rejected(conn, db_path):
    seeded = _setup(conn)
    for status in ("not_found", "unverified", "none", "success"):
        with pytest.raises(confirmation_service.ConfirmationError):
            confirmation_service.confirm_reference(
                seeded["reference_id"],
                confirmed_status=status,
                reason=REASON,
                actor_label="演示-学生",
                db_path=db_path,
            )
    assert _events(conn, seeded["reference_id"]) == []


def test_not_found_reference_cannot_be_confirmed(conn, db_path):
    seeded = _setup(conn, match_status="not_found")
    with pytest.raises(confirmation_service.ConfirmationError) as excinfo:
        confirmation_service.confirm_reference(
            seeded["reference_id"],
            confirmed_status="needs_review",
            reason=REASON,
            actor_label="演示-学生",
            db_path=db_path,
        )
    assert "not_found" in str(excinfo.value)
    assert _events(conn, seeded["reference_id"]) == []


def test_teacher_and_student_roles_are_both_allowed(conn, db_path):
    seeded = _setup(conn)
    confirmation_service.confirm_reference(
        seeded["reference_id"],
        confirmed_status="matched",
        reason=REASON,
        actor_label="演示-学生",
        actor_role="student",
        db_path=db_path,
    )
    confirmation_service.confirm_reference(
        seeded["reference_id"],
        confirmed_status="inconsistent",
        reason="教师复核发现作者与外部记录不一致",
        actor_label="演示-教师",
        actor_role="teacher",
        db_path=db_path,
    )
    events = _events(conn, seeded["reference_id"])
    assert [item["confirmed_by_role"] for item in events] == ["student", "teacher"]
    assert events[1]["previous_status"] == "matched"


def test_projection_drift_is_reported_and_repaired_by_new_event(conn, db_path):
    seeded = _setup(conn)
    confirmation_service.confirm_reference(
        seeded["reference_id"],
        confirmed_status="matched",
        reason=REASON,
        actor_label="演示-学生",
        db_path=db_path,
    )
    # 模拟投影漂移（绕过服务层直接改投影，仅用于验证只读校验）
    conn.execute(
        'UPDATE "references" SET human_review_status = ? WHERE id = ?',
        ("needs_review", seeded["reference_id"]),
    )
    report = confirmation_service.projection_report(seeded["document_id"], db_path=db_path)
    assert report["checked"] == 1
    assert len(report["mismatches"]) == 1
    assert report["mismatches"][0]["stored_status"] == "needs_review"
    assert report["mismatches"][0]["expected_status"] == "matched"
    # 只报告不改数据
    assert _projection(conn, seeded["reference_id"]) == "needs_review"

    confirmation_service.repair_projection(
        seeded["reference_id"],
        reason="按最新确认事件重放以修复投影",
        actor_label="演示-学生",
        db_path=db_path,
    )
    assert _projection(conn, seeded["reference_id"]) == "matched"
    assert len(_events(conn, seeded["reference_id"])) == 2
    clean = confirmation_service.projection_report(seeded["document_id"], db_path=db_path)
    assert clean["mismatches"] == []


def test_repair_without_history_is_rejected(conn, db_path):
    seeded = _setup(conn)
    with pytest.raises(confirmation_service.ConfirmationError):
        confirmation_service.repair_projection(
            seeded["reference_id"],
            reason="没有历史事件时不得凭空修复",
            actor_label="演示-学生",
            db_path=db_path,
        )
    assert _events(conn, seeded["reference_id"]) == []


def test_b_line_does_not_change_match_status_or_records(conn, db_path):
    seeded = _setup(conn)
    before_status = conn.execute(
        'SELECT match_status FROM "references" WHERE id = ?', (seeded["reference_id"],)
    ).fetchone()[0]
    records_before = conn.execute("SELECT COUNT(*) FROM verification_records").fetchone()[0]
    confirmation_service.confirm_reference(
        seeded["reference_id"],
        confirmed_status="inconsistent",
        reason="人工判断与机器结论不同，但不得改写机器结果",
        actor_label="演示-教师",
        actor_role="teacher",
        db_path=db_path,
    )
    after_status = conn.execute(
        'SELECT match_status FROM "references" WHERE id = ?', (seeded["reference_id"],)
    ).fetchone()[0]
    assert after_status == before_status == "matched"
    assert conn.execute("SELECT COUNT(*) FROM verification_records").fetchone()[0] == records_before


def test_report_shows_three_blocks_and_old_snapshot_keeps_old_value(
    conn, db_path, reports_dir
):
    seeded = _setup(conn)
    first = report_service.generate_report(seeded["project_id"], db_path=db_path)
    html_before = (reports_dir / first["snapshot_path"]).read_text(encoding="utf-8")
    assert "机器匹配结果" in html_before
    assert "内容人工确认（A 线）" in html_before
    assert "机器结论人工复核（B 线，当前值）" in html_before
    assert "未经人工复核（none）" in html_before

    confirmation_service.confirm_reference(
        seeded["reference_id"],
        confirmed_status="matched",
        reason=REASON,
        actor_label="演示-学生",
        db_path=db_path,
    )
    second = report_service.generate_report(seeded["project_id"], db_path=db_path)
    html_after = (reports_dir / second["snapshot_path"]).read_text(encoding="utf-8")
    assert "人工复核：匹配成立（matched）" in html_after
    # 旧快照不被改写
    assert (reports_dir / first["snapshot_path"]).read_text(encoding="utf-8") == html_before
    ref_state = json.loads(
        conn.execute(
            "SELECT ref_state_json FROM report_snapshots WHERE id = ?", (second["snapshot_id"],)
        ).fetchone()[0]
    )
    reference = ref_state["references"][0]
    assert reference["human_review_status"] == "matched"
    assert len(reference["human_review_events"]) == 1
    assert reference["human_review_events"][0]["confirmed_by_label"] == "演示-学生"


def test_b_line_does_not_make_g3_pass(conn, db_path, reports_dir):
    seeded = _setup(conn, match_status="unverified")
    confirmation_service.confirm_reference(
        seeded["reference_id"],
        confirmed_status="matched",
        reason="人工认为匹配成立，但机器仍未核验",
        actor_label="演示-学生",
        db_path=db_path,
    )
    result = report_service.generate_report(seeded["project_id"], db_path=db_path)
    gate = {item["gate"]: item for item in result["gate"]["items"]}
    assert gate["G3"]["passed"] is False
    assert result["report_status"] == "draft"
