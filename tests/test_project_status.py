"""G1：项目级状态聚合（PDR 13.6）与 projects 不落库状态列的回归测试。"""

from __future__ import annotations

import pytest

from database import db
from services import project_service

FACT_NAMES = {
    "awaiting_student",
    "awaiting_teacher",
    "teacher_review_completed",
    "zero_findings",
    "report_generated",
}


def _add_finding(conn, project_id: int, document_id: int, *, status: str, index: int) -> int:
    return conn.execute(
        """INSERT INTO findings(project_id, document_id, finding_type, signal_type,
                                paragraph_index, quote, trigger_reason, detection_source,
                                quote_hash, status)
           VALUES (?, ?, 'citation_structure', 'dangling_citation', ?, '片段',
                   '测试构造', 'rule_baseline', ?, ?)""",
        (project_id, document_id, index, f"qh-{project_id}-{index}", status),
    ).lastrowid


def _add_report(conn, data, *, report_status: str, path: str) -> int:
    return conn.execute(
        """INSERT INTO report_snapshots(project_id, document_id, report_status, generated_at,
                                        snapshot_path, sha256, document_version,
                                        review_event_watermark, ref_state_json,
                                        citation_sync_snapshot, reference_list_sync_snapshot)
           VALUES (?, ?, ?, '2026-12-13T00:00:00.000Z', ?, 'abc', 'v1', 1,
                   '[]', 'unknown', 'unknown')""",
        (data["project_id"], data["document_id"], report_status, path),
    ).lastrowid


# ---------------------------------------------------------------- 结构：不落库状态

def test_projects_has_no_status_column(conn):
    columns = [row[1] for row in conn.execute("PRAGMA table_info(projects)")]
    assert "status" not in columns, columns


def test_projects_schema_and_index_do_not_reference_status(conn):
    sql_rows = [
        row[0]
        for row in conn.execute(
            "SELECT sql FROM sqlite_master WHERE tbl_name = 'projects' AND sql IS NOT NULL"
        )
    ]
    assert sql_rows
    assert all("status" not in sql for sql in sql_rows), sql_rows


def test_is_demo_index_is_used_by_query_plan(conn):
    for index in range(50):
        conn.execute(
            "INSERT INTO projects(title, is_demo) VALUES (?, ?)",
            (f"p-{index}", 1 if index % 10 == 0 else 0),
        )
    plan = [
        row[3]
        for row in conn.execute(
            "EXPLAIN QUERY PLAN SELECT id FROM projects WHERE is_demo = 1"
        )
    ]
    assert any("idx_projects_demo" in detail for detail in plan), plan


# ---------------------------------------------------------------- 五事实

def test_zero_findings_is_not_reviewed(conn, seed, db_path):
    data = seed(with_finding=False)
    status = project_service.get_project_status(data["project_id"], db_path=db_path)
    assert set(status["facts"]) == FACT_NAMES
    assert status["facts"]["zero_findings"] is True
    assert status["facts"]["teacher_review_completed"] is False
    assert status["facts"]["awaiting_student"] is False
    assert status["facts"]["awaiting_teacher"] is False
    assert status["finding_counts"]["total"] == 0


def test_open_finding_awaits_student(conn, seed, db_path):
    data = seed()
    status = project_service.get_project_status(data["project_id"], db_path=db_path)
    assert status["facts"]["awaiting_student"] is True
    assert status["facts"]["awaiting_teacher"] is False
    assert status["facts"]["teacher_review_completed"] is False
    assert status["finding_counts"]["open"] == 1


def test_awaiting_supplement_still_awaits_student(conn, seed, db_path):
    data = seed()
    conn.execute("UPDATE findings SET status = 'awaiting_supplement' WHERE id = ?", (data["finding_id"],))
    status = project_service.get_project_status(data["project_id"], db_path=db_path)
    assert status["facts"]["awaiting_student"] is True
    assert status["facts"]["awaiting_teacher"] is False


def test_student_submitted_awaits_teacher(conn, seed, db_path):
    data = seed()
    conn.execute("UPDATE findings SET status = 'student_submitted' WHERE id = ?", (data["finding_id"],))
    status = project_service.get_project_status(data["project_id"], db_path=db_path)
    assert status["facts"]["awaiting_teacher"] is True
    assert status["facts"]["awaiting_student"] is False
    assert status["facts"]["teacher_review_completed"] is False


def test_all_closed_means_teacher_review_completed(conn, seed, db_path):
    data = seed()
    _add_finding(conn, data["project_id"], data["document_id"], status="closed_cleared", index=4)
    conn.execute(
        "UPDATE findings SET status = 'closed_confirmed' WHERE id = ?", (data["finding_id"],)
    )
    status = project_service.get_project_status(data["project_id"], db_path=db_path)
    assert status["facts"]["teacher_review_completed"] is True
    assert status["facts"]["awaiting_student"] is False
    assert status["facts"]["awaiting_teacher"] is False


def test_mixed_states_are_reported_concurrently(conn, seed, db_path):
    data = seed()
    _add_finding(conn, data["project_id"], data["document_id"], status="student_submitted", index=4)
    _add_finding(conn, data["project_id"], data["document_id"], status="closed_confirmed", index=5)
    status = project_service.get_project_status(data["project_id"], db_path=db_path)
    assert status["facts"]["awaiting_student"] is True
    assert status["facts"]["awaiting_teacher"] is True
    assert status["facts"]["teacher_review_completed"] is False
    assert status["facts"]["zero_findings"] is False
    assert status["finding_counts"] == {
        "total": 3,
        "open": 1,
        "awaiting_supplement": 0,
        "student_submitted": 1,
        "closed_cleared": 0,
        "closed_confirmed": 1,
    }


def test_draft_report_is_not_report_generated(conn, seed, db_path):
    data = seed()
    _add_report(conn, data, report_status="draft", path="reports/draft.html")
    status = project_service.get_project_status(data["project_id"], db_path=db_path)
    assert status["facts"]["report_generated"] is False
    assert status["final_report_count"] == 0


def test_final_report_marks_report_generated(conn, seed, db_path):
    data = seed()
    _add_report(conn, data, report_status="final", path="reports/final.html")
    status = project_service.get_project_status(data["project_id"], db_path=db_path)
    assert status["facts"]["report_generated"] is True
    assert status["final_report_count"] == 1


def test_zero_findings_and_report_generated_can_coexist(conn, seed, db_path):
    data = seed(with_finding=False)
    _add_report(conn, data, report_status="final", path="reports/final-zero.html")
    status = project_service.get_project_status(data["project_id"], db_path=db_path)
    assert status["facts"]["zero_findings"] is True
    assert status["facts"]["report_generated"] is True
    assert status["facts"]["teacher_review_completed"] is False


def test_status_is_scoped_to_project(conn, seed, db_path):
    first = seed()
    second = seed(seq_no=2)
    conn.execute("UPDATE findings SET status = 'closed_confirmed' WHERE id = ?", (second["finding_id"],))

    first_status = project_service.get_project_status(first["project_id"], db_path=db_path)
    second_status = project_service.get_project_status(second["project_id"], db_path=db_path)
    assert first_status["facts"]["awaiting_student"] is True
    assert first_status["facts"]["teacher_review_completed"] is False
    assert second_status["facts"]["teacher_review_completed"] is True


def test_unknown_project_raises(conn, db_path):
    with pytest.raises(project_service.ProjectNotFoundError):
        project_service.get_project_status(9999, db_path=db_path)


def test_invalid_project_id_rejected(db_path):
    with pytest.raises(ValueError):
        project_service.get_project_status(True, db_path=db_path)  # type: ignore[arg-type]


def test_no_stored_project_status_is_written(conn, seed, db_path):
    """聚合读取不得在 projects 上写入任何状态列或新列。"""

    data = seed()
    before = [row[1] for row in conn.execute("PRAGMA table_info(projects)")]
    project_service.get_project_status(data["project_id"], db_path=db_path)
    after = [row[1] for row in conn.execute("PRAGMA table_info(projects)")]
    assert before == after
    assert db.read_schema_version(conn) >= 2300
