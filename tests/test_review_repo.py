"""reviews 数据层（0.4 Phase 2A）：写入、查询、关联校验、幂等、append-only、事务原子性。"""

from __future__ import annotations

import sqlite3

import pytest

from repositories import review_repo
from services import review_service

MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def _make_finding(conn, *, status: str = "open") -> dict:
    project_id = conn.execute(
        "INSERT INTO projects(title, is_demo) VALUES ('复核测试', 1)"
    ).lastrowid
    document_id = conn.execute(
        """INSERT INTO documents(project_id, original_filename, stored_key, mime_type,
                                 file_ext, file_size, sha256, parse_status, content_text)
           VALUES (?, 'a.docx', ?, ?, 'docx', 10, ?, 'success', '正文')""",
        (project_id, f"k-{project_id}", MIME, f"sha-{project_id}"),
    ).lastrowid
    finding_id = conn.execute(
        """INSERT INTO findings(project_id, document_id, finding_type, signal_type,
                                paragraph_index, quote, trigger_reason, detection_source,
                                quote_hash, status)
           VALUES (?, ?, 'citation_structure', 'dangling_citation', 1, '原文', '规则', 'rule_baseline', ?, ?)""",
        (project_id, document_id, f"qh-{project_id}", status),
    ).lastrowid
    return {
        "project_id": project_id,
        "document_id": document_id,
        "finding_id": finding_id,
    }


def _status(conn, finding_id: int) -> str:
    return conn.execute("SELECT status FROM findings WHERE id = ?", (finding_id,)).fetchone()[0]


def _count(conn, finding_id: int) -> int:
    return conn.execute(
        "SELECT COUNT(*) FROM reviews WHERE finding_id = ?", (finding_id,)
    ).fetchone()[0]


# ---------------------------------------------------------------- 写入 / 查询


def test_insert_and_fetch_review(conn):
    data = _make_finding(conn)
    review_id = review_repo.insert_review(
        conn,
        project_id=data["project_id"],
        finding_id=data["finding_id"],
        role="student",
        action_type="student_submission",
        round_no=1,
        statement="已核对原文",
    )
    row = review_repo.fetch_review(conn, review_id)
    assert row["role"] == "student"
    assert row["action_type"] == "student_submission"
    assert row["conclusion"] is None
    assert row["in_response_to_review_id"] is None
    assert row["created_at"] == row["updated_at"]


def test_queries_by_finding_document_project(conn):
    data = _make_finding(conn)
    review_repo.insert_review(
        conn,
        project_id=data["project_id"],
        finding_id=data["finding_id"],
        role="student",
        action_type="student_submission",
        round_no=1,
        statement="说明",
    )
    assert len(review_repo.list_by_finding(conn, data["finding_id"])) == 1
    assert len(review_repo.list_by_document(conn, data["document_id"])) == 1
    assert len(review_repo.list_by_project(conn, data["project_id"])) == 1
    assert review_repo.list_by_document(conn, data["document_id"] + 999) == []


def test_reviews_are_append_only_at_db_level(conn):
    data = _make_finding(conn)
    review_id = review_repo.insert_review(
        conn,
        project_id=data["project_id"],
        finding_id=data["finding_id"],
        role="student",
        action_type="student_submission",
        round_no=1,
        statement="说明",
    )
    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        conn.execute("UPDATE reviews SET statement = 'x' WHERE id = ?", (review_id,))
    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        conn.execute("DELETE FROM reviews WHERE id = ?", (review_id,))
    assert review_repo.fetch_review(conn, review_id)["statement"] == "说明"


def test_review_repo_exposes_no_update_or_delete_api():
    """数据层不提供改删接口：append-only 由接口面与数据库触发器双重保证。"""

    forbidden = {"update_review", "delete_review", "upsert_review", "replace_review"}
    assert not (forbidden & set(dir(review_repo)))


# ---------------------------------------------------------------- 关联校验


def _student_event(conn, data, round_no: int = 1) -> int:
    return review_repo.insert_review(
        conn,
        project_id=data["project_id"],
        finding_id=data["finding_id"],
        role="student",
        action_type="student_submission",
        round_no=round_no,
        statement=f"第 {round_no} 次说明",
    )


def test_validate_target_accepts_same_finding_student_submission(conn):
    data = _make_finding(conn)
    review_id = _student_event(conn, data)
    target = review_repo.validate_response_target(
        conn,
        project_id=data["project_id"],
        finding_id=data["finding_id"],
        target_review_id=review_id,
    )
    assert target["id"] == review_id
    assert target["round_no"] == 1


def test_validate_target_rejects_missing(conn):
    data = _make_finding(conn)
    with pytest.raises(review_repo.ReviewLinkError, match="不存在"):
        review_repo.validate_response_target(
            conn,
            project_id=data["project_id"],
            finding_id=data["finding_id"],
            target_review_id=999999,
        )


def test_validate_target_rejects_cross_finding(conn):
    data = _make_finding(conn)
    other = _make_finding(conn)
    # 同 project 下另一个 finding 的学生回应
    other_review = review_repo.insert_review(
        conn,
        project_id=other["project_id"],
        finding_id=other["finding_id"],
        role="student",
        action_type="student_submission",
        round_no=1,
        statement="别的 finding",
    )
    with pytest.raises(review_repo.ReviewLinkError, match="不一致"):
        review_repo.validate_response_target(
            conn,
            project_id=data["project_id"],
            finding_id=data["finding_id"],
            target_review_id=other_review,
        )


def test_validate_target_rejects_cross_project(conn):
    """跨项目错连：review 行的 project_id 与其 finding 所属 project 不一致时必须拒绝。"""

    data = _make_finding(conn)
    other = _make_finding(conn)  # 另一个 project
    # 直接写入一条 project_id 与 finding 归属不一致的回应（FK 允许，语义非法）
    cross_review = review_repo.insert_review(
        conn,
        project_id=other["project_id"],
        finding_id=data["finding_id"],
        role="student",
        action_type="student_submission",
        round_no=1,
        statement="跨项目说明",
    )
    with pytest.raises(review_repo.ReviewLinkError, match="project"):
        review_repo.validate_response_target(
            conn,
            project_id=data["project_id"],
            finding_id=data["finding_id"],
            target_review_id=cross_review,
        )


def test_validate_target_rejects_teacher_decision(conn):
    """非法链：教师结论不得被再次引用为「回应对象」。"""

    data = _make_finding(conn)
    teacher_id = review_repo.insert_review(
        conn,
        project_id=data["project_id"],
        finding_id=data["finding_id"],
        role="teacher",
        action_type="teacher_decision",
        round_no=1,
        conclusion="need_more",
        reason="需补充",
    )
    with pytest.raises(review_repo.ReviewLinkError, match="学生回应"):
        review_repo.validate_response_target(
            conn,
            project_id=data["project_id"],
            finding_id=data["finding_id"],
            target_review_id=teacher_id,
        )


# ---------------------------------------------------------------- 学生提交：投影与幂等


def test_append_student_submission_moves_projection(conn, db_path):
    data = _make_finding(conn)
    result = review_service.append_student_submission(
        finding_id=data["finding_id"], statement="我核对过原文", db_path=db_path
    )
    assert result["created"] is True
    assert result["finding_status"] == "student_submitted"
    assert _status(conn, data["finding_id"]) == "student_submitted"
    assert result["review"]["round_no"] == 1
    assert result["review"]["conclusion"] is None


def test_append_student_submission_idempotent(conn, db_path):
    data = _make_finding(conn)
    first = review_service.append_student_submission(
        finding_id=data["finding_id"], statement="同一份说明", db_path=db_path
    )
    second = review_service.append_student_submission(
        finding_id=data["finding_id"], statement="同一份说明", db_path=db_path
    )
    assert first["created"] is True
    assert second["created"] is False
    assert first["review"]["id"] == second["review"]["id"]
    assert _count(conn, data["finding_id"]) == 1


def test_append_student_submission_rejects_empty_statement(conn, db_path):
    data = _make_finding(conn)
    with pytest.raises(review_service.ReviewError, match="不能为空"):
        review_service.append_student_submission(
            finding_id=data["finding_id"], statement="   ", db_path=db_path
        )
    assert _status(conn, data["finding_id"]) == "open"


def test_append_student_submission_rejects_closed_finding(conn, db_path):
    data = _make_finding(conn, status="closed_confirmed")
    with pytest.raises(review_service.ReviewStateError):
        review_service.append_student_submission(
            finding_id=data["finding_id"], statement="再说一次", db_path=db_path
        )
    assert _count(conn, data["finding_id"]) == 0
    assert _status(conn, data["finding_id"]) == "closed_confirmed"


def test_append_student_submission_rejects_missing_finding(db_path):
    with pytest.raises(review_service.ReviewNotFoundError):
        review_service.append_student_submission(
            finding_id=999999, statement="说明", db_path=db_path
        )


# ---------------------------------------------------------------- 教师复核：三值映射


@pytest.mark.parametrize(
    "conclusion,expected_status",
    [("cleared", "closed_cleared"), ("confirmed", "closed_confirmed"), ("need_more", "awaiting_supplement")],
)
def test_append_teacher_decision_maps_status(conn, db_path, conclusion, expected_status):
    data = _make_finding(conn)
    submission = review_service.append_student_submission(
        finding_id=data["finding_id"], statement="说明", db_path=db_path
    )
    result = review_service.append_teacher_decision(
        finding_id=data["finding_id"],
        conclusion=conclusion,
        reason="教师理由" if conclusion != "need_more" else "请补充材料",
        in_response_to_review_id=submission["review"]["id"],
        db_path=db_path,
    )
    assert result["created"] is True
    assert result["finding_status"] == expected_status
    assert _status(conn, data["finding_id"]) == expected_status
    assert result["review"]["round_no"] == submission["review"]["round_no"]


def test_append_teacher_decision_requires_reason_for_cleared(conn, db_path):
    data = _make_finding(conn)
    submission = review_service.append_student_submission(
        finding_id=data["finding_id"], statement="说明", db_path=db_path
    )
    with pytest.raises(review_service.ReviewError, match="必须填写理由"):
        review_service.append_teacher_decision(
            finding_id=data["finding_id"],
            conclusion="cleared",
            reason="  ",
            in_response_to_review_id=submission["review"]["id"],
            db_path=db_path,
        )
    assert _status(conn, data["finding_id"]) == "student_submitted"


def test_append_teacher_decision_rejects_non_student_submitted(conn, db_path):
    data = _make_finding(conn)  # status=open
    # 直接写入学生回应但不动投影（模拟投影滞后），使状态前置校验成为唯一拒绝原因
    review_id = _student_event(conn, data)
    with pytest.raises(review_service.ReviewStateError, match="不允许教师提交结论"):
        review_service.append_teacher_decision(
            finding_id=data["finding_id"],
            conclusion="need_more",
            reason="补充",
            in_response_to_review_id=review_id,
            db_path=db_path,
        )
    assert _status(conn, data["finding_id"]) == "open"
    assert _count(conn, data["finding_id"]) == 1


def test_append_teacher_decision_rejects_cross_finding_target(conn, db_path):
    data = _make_finding(conn)
    other = _make_finding(conn)
    submission = review_service.append_student_submission(
        finding_id=data["finding_id"], statement="说明", db_path=db_path
    )
    other_submission = review_repo.insert_review(
        conn,
        project_id=other["project_id"],
        finding_id=other["finding_id"],
        role="student",
        action_type="student_submission",
        round_no=1,
        statement="别处说明",
    )
    with pytest.raises(review_repo.ReviewLinkError):
        review_service.append_teacher_decision(
            finding_id=data["finding_id"],
            conclusion="confirmed",
            reason="理由充分",
            in_response_to_review_id=other_submission,
            db_path=db_path,
        )
    assert _status(conn, data["finding_id"]) == "student_submitted"
    assert review_repo.fetch_review(conn, submission["review"]["id"]) is not None


# ---------------------------------------------------------------- 完整往返：补材料后再次复核


def test_full_round_trip_preserves_history(conn, db_path):
    data = _make_finding(conn)
    fid = data["finding_id"]

    first = review_service.append_student_submission(
        finding_id=fid, statement="回应 A", db_path=db_path
    )
    review_service.append_teacher_decision(
        finding_id=fid,
        conclusion="need_more",
        reason="请补充原文页码",
        in_response_to_review_id=first["review"]["id"],
        db_path=db_path,
    )
    assert _status(conn, fid) == "awaiting_supplement"

    second = review_service.append_student_submission(
        finding_id=fid, statement="回应 B（补页码）", db_path=db_path
    )
    assert second["review"]["round_no"] == 2

    review_service.append_teacher_decision(
        finding_id=fid,
        conclusion="cleared",
        reason="已补充完整",
        in_response_to_review_id=second["review"]["id"],
        db_path=db_path,
    )
    assert _status(conn, fid) == "closed_cleared"

    events = review_repo.list_by_finding(conn, fid)
    assert [e["action_type"] for e in events] == [
        "student_submission",
        "teacher_decision",
        "student_submission",
        "teacher_decision",
    ]
    assert [e["round_no"] for e in events] == [1, 1, 2, 2]
    assert events[1]["in_response_to_review_id"] == events[0]["id"]
    assert events[3]["in_response_to_review_id"] == events[2]["id"]
    assert events[0]["statement"] == "回应 A", "历史回应不得被覆盖"


# ---------------------------------------------------------------- 冲突与事务原子性


def test_round_conflict_raises_and_keeps_history(conn, db_path):
    """同 finding 同轮次已有教师结论时，再写不同内容 → 明确冲突，不覆盖。"""

    data = _make_finding(conn)
    fid = data["finding_id"]
    submission = review_service.append_student_submission(
        finding_id=fid, statement="说明", db_path=db_path
    )
    # 直接写入既有的 round 1 教师结论，但把投影留在 student_submitted（模拟投影滞后）
    review_repo.insert_review(
        conn,
        project_id=data["project_id"],
        finding_id=fid,
        role="teacher",
        action_type="teacher_decision",
        round_no=1,
        conclusion="need_more",
        reason="已有结论",
        in_response_to_review_id=submission["review"]["id"],
    )
    with pytest.raises(review_service.ReviewConflictError):
        review_service.append_teacher_decision(
            finding_id=fid,
            conclusion="cleared",
            reason="另一个结论",
            in_response_to_review_id=submission["review"]["id"],
            db_path=db_path,
        )
    assert _status(conn, fid) == "student_submitted", "冲突时投影不得变化"
    assert _count(conn, fid) == 2, "冲突时不得新增事件"


def test_rollback_when_projection_update_fails(conn, db_path, monkeypatch):
    """事件写入成功但投影失败 → 整体回滚，不留半提交。"""

    data = _make_finding(conn)
    monkeypatch.setattr(review_repo, "update_finding_status", lambda *a, **k: 0)
    with pytest.raises(review_service.ReviewStateError, match="投影更新失败"):
        review_service.append_student_submission(
            finding_id=data["finding_id"], statement="说明", db_path=db_path
        )
    assert _count(conn, data["finding_id"]) == 0
    assert _status(conn, data["finding_id"]) == "open"
