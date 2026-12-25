"""复核闭环测试（0.4 Phase 2C）：状态流转、事件关联、投影校验、多轮历史。"""

from __future__ import annotations

import pytest

from services import attachment_service, review_flow_service, review_service


def _pdf() -> bytes:
    return b"%PDF-1.7\n%%EOF\n"


@pytest.fixture()
def attachments_dir(tmp_path, monkeypatch):
    directory = tmp_path / "attachments"
    directory.mkdir()
    import config

    monkeypatch.setattr(config, "ATTACHMENTS_DIR", directory)
    return directory


def _detail(finding_id, db_path):
    return review_flow_service.finding_detail(finding_id, db_path=db_path)


# ---------------------------------------------------------------- 状态流转


def test_first_submission_moves_to_student_submitted(conn, db_path, seed):
    ids = seed()
    outcome = review_service.append_student_submission(
        finding_id=ids["finding_id"], statement="数据来自公开数据集", db_path=db_path
    )
    assert outcome["created"] is True
    assert outcome["finding_status"] == "student_submitted"

    detail = _detail(ids["finding_id"], db_path)
    assert detail["finding"]["status"] == "student_submitted"
    assert detail["events"][0]["action_type"] == "student_submission"
    assert detail["events"][0]["round_no"] == 1
    assert detail["expected_status"] == "student_submitted"
    assert detail["pending_response"]["id"] == outcome["review"]["id"]


def test_explanation_and_attachments_persist_after_reload(conn, db_path, seed, attachments_dir):
    ids = seed()
    outcome = review_service.append_student_submission(
        finding_id=ids["finding_id"], statement="已补充实验记录", db_path=db_path
    )
    attachment_service.attach_to_review(
        review_id=outcome["review"]["id"],
        original_filename="记录.pdf",
        data=_pdf(),
        db_path=db_path,
    )

    detail = _detail(ids["finding_id"], db_path)
    submission = detail["student_submissions"][0]
    assert submission["statement"] == "已补充实验记录"
    assert [item["original_filename"] for item in submission["attachments"]] == ["记录.pdf"]
    assert attachment_service.read_bytes(submission["attachments"][0]["id"], db_path=db_path) == _pdf()


def test_teacher_cannot_decide_without_submission(conn, db_path, seed):
    ids = seed()
    with pytest.raises((review_service.ReviewError, ValueError)):
        review_service.append_teacher_decision(
            finding_id=ids["finding_id"],
            conclusion="cleared",
            reason="通过",
            in_response_to_review_id=0,
            db_path=db_path,
        )
    assert _detail(ids["finding_id"], db_path)["finding"]["status"] == "open"


@pytest.mark.parametrize(
    ("conclusion", "expected"),
    [
        ("cleared", "closed_cleared"),
        ("confirmed", "closed_confirmed"),
        ("need_more", "awaiting_supplement"),
    ],
)
def test_three_conclusions_map_to_states(conn, db_path, seed, conclusion, expected):
    ids = seed()
    submission = review_service.append_student_submission(
        finding_id=ids["finding_id"], statement="说明", db_path=db_path
    )
    outcome = review_service.append_teacher_decision(
        finding_id=ids["finding_id"],
        conclusion=conclusion,
        reason="教师意见",
        in_response_to_review_id=submission["review"]["id"],
        db_path=db_path,
    )
    assert outcome["finding_status"] == expected
    assert _detail(ids["finding_id"], db_path)["finding"]["status"] == expected


def test_decision_links_to_exact_student_response(conn, db_path, seed):
    ids = seed()
    first = review_service.append_student_submission(
        finding_id=ids["finding_id"], statement="第一次说明", db_path=db_path
    )
    review_service.append_teacher_decision(
        finding_id=ids["finding_id"],
        conclusion="need_more",
        reason="请补充数据来源",
        in_response_to_review_id=first["review"]["id"],
        db_path=db_path,
    )
    second = review_service.append_student_submission(
        finding_id=ids["finding_id"], statement="第二次说明", db_path=db_path
    )
    review_service.append_teacher_decision(
        finding_id=ids["finding_id"],
        conclusion="cleared",
        reason="已补充",
        in_response_to_review_id=second["review"]["id"],
        db_path=db_path,
    )

    detail = _detail(ids["finding_id"], db_path)
    decisions = detail["teacher_decisions"]
    assert [item["in_response_to_review_id"] for item in decisions] == [
        first["review"]["id"],
        second["review"]["id"],
    ]
    assert detail["finding"]["status"] == "closed_cleared"


def test_resubmit_after_need_more_keeps_history(conn, db_path, seed, attachments_dir):
    ids = seed()
    first = review_service.append_student_submission(
        finding_id=ids["finding_id"], statement="第一轮说明", db_path=db_path
    )
    review_service.append_teacher_decision(
        finding_id=ids["finding_id"],
        conclusion="need_more",
        reason="缺少出处",
        in_response_to_review_id=first["review"]["id"],
        db_path=db_path,
    )
    second = review_service.append_student_submission(
        finding_id=ids["finding_id"], statement="第二轮说明", db_path=db_path
    )
    attachment_service.attach_to_review(
        review_id=second["review"]["id"],
        original_filename="出处.pdf",
        data=_pdf(),
        db_path=db_path,
    )

    detail = _detail(ids["finding_id"], db_path)
    statements = [item["statement"] for item in detail["student_submissions"]]
    assert statements == ["第一轮说明", "第二轮说明"], "历史说明不得被覆盖"
    assert [item["round_no"] for item in detail["student_submissions"]] == [1, 2]
    assert len(detail["teacher_decisions"]) == 1
    assert detail["finding"]["status"] == "student_submitted"


def test_closed_finding_rejects_submission(conn, db_path, seed):
    ids = seed()
    submission = review_service.append_student_submission(
        finding_id=ids["finding_id"], statement="说明", db_path=db_path
    )
    review_service.append_teacher_decision(
        finding_id=ids["finding_id"],
        conclusion="confirmed",
        reason="问题成立",
        in_response_to_review_id=submission["review"]["id"],
        db_path=db_path,
    )
    with pytest.raises(review_service.ReviewStateError):
        review_service.append_student_submission(
            finding_id=ids["finding_id"], statement="再提交", db_path=db_path
        )
    assert _detail(ids["finding_id"], db_path)["finding"]["status"] == "closed_confirmed"


# ---------------------------------------------------------------- 幂等与冲突


def test_same_idempotency_key_does_not_duplicate(conn, db_path, seed):
    ids = seed()
    first = review_service.append_student_submission(
        finding_id=ids["finding_id"], statement="同一条说明", db_path=db_path
    )
    again = review_service.append_student_submission(
        finding_id=ids["finding_id"], statement="同一条说明", db_path=db_path
    )
    assert first["created"] is True
    assert again["created"] is False
    assert again["review"]["id"] == first["review"]["id"]
    assert len(_detail(ids["finding_id"], db_path)["events"]) == 1


def test_same_round_different_content_conflicts(conn, db_path, seed):
    ids = seed()
    review_service.append_student_submission(
        finding_id=ids["finding_id"], statement="第一版说明", db_path=db_path
    )
    conn.execute(
        "UPDATE findings SET status = 'awaiting_supplement' WHERE id = ?",
        (ids["finding_id"],),
    )
    with pytest.raises(review_service.ReviewConflictError):
        review_service.append_student_submission(
            finding_id=ids["finding_id"], statement="第二版说明", db_path=db_path
        )
    events = _detail(ids["finding_id"], db_path)["events"]
    assert [item["statement"] for item in events] == ["第一版说明"]


def test_teacher_cleared_requires_reason(conn, db_path, seed):
    ids = seed()
    submission = review_service.append_student_submission(
        finding_id=ids["finding_id"], statement="说明", db_path=db_path
    )
    with pytest.raises(review_service.ReviewError):
        review_service.append_teacher_decision(
            finding_id=ids["finding_id"],
            conclusion="cleared",
            reason="   ",
            in_response_to_review_id=submission["review"]["id"],
            db_path=db_path,
        )


def test_cross_finding_response_target_rejected(conn, db_path, seed):
    first = seed()
    second = seed()
    submission = review_service.append_student_submission(
        finding_id=first["finding_id"], statement="说明", db_path=db_path
    )
    review_service.append_student_submission(
        finding_id=second["finding_id"], statement="另一个说明", db_path=db_path
    )
    with pytest.raises(Exception):
        review_service.append_teacher_decision(
            finding_id=second["finding_id"],
            conclusion="cleared",
            reason="通过",
            in_response_to_review_id=submission["review"]["id"],
            db_path=db_path,
        )


# ---------------------------------------------------------------- 投影校验


def test_verify_projection_reports_without_repair(conn, db_path, seed):
    ids = seed()
    submission = review_service.append_student_submission(
        finding_id=ids["finding_id"], statement="说明", db_path=db_path
    )
    review_service.append_teacher_decision(
        finding_id=ids["finding_id"],
        conclusion="cleared",
        reason="通过",
        in_response_to_review_id=submission["review"]["id"],
        db_path=db_path,
    )
    conn.execute(
        "UPDATE findings SET status = 'student_submitted' WHERE id = ?",
        (ids["finding_id"],),
    )

    report = review_flow_service.verify_projection(ids["project_id"], db_path=db_path)
    assert report["repaired"] == 0
    assert len(report["mismatches"]) == 1
    mismatch = report["mismatches"][0]
    assert mismatch["stored_status"] == "student_submitted"
    assert mismatch["expected_status"] == "closed_cleared"

    stored = conn.execute(
        "SELECT status FROM findings WHERE id = ?", (ids["finding_id"],)
    ).fetchone()[0]
    assert stored == "student_submitted", "verify_projection 默认不得改数据"


def test_verify_projection_clean_after_normal_flow(conn, db_path, seed):
    ids = seed()
    submission = review_service.append_student_submission(
        finding_id=ids["finding_id"], statement="说明", db_path=db_path
    )
    report = review_flow_service.verify_projection(ids["project_id"], db_path=db_path)
    assert report["mismatches"] == []
    assert report["checked"] == 1
    assert submission["created"] is True


# ---------------------------------------------------------------- 多 Finding 不串线


def test_multiple_findings_do_not_crosswire(conn, db_path, seed):
    first = seed()
    second = seed()
    first_sub = review_service.append_student_submission(
        finding_id=first["finding_id"], statement="A 的说明", db_path=db_path
    )
    second_sub = review_service.append_student_submission(
        finding_id=second["finding_id"], statement="B 的说明", db_path=db_path
    )
    review_service.append_teacher_decision(
        finding_id=first["finding_id"],
        conclusion="cleared",
        reason="A 通过",
        in_response_to_review_id=first_sub["review"]["id"],
        db_path=db_path,
    )
    review_service.append_teacher_decision(
        finding_id=second["finding_id"],
        conclusion="confirmed",
        reason="B 成立",
        in_response_to_review_id=second_sub["review"]["id"],
        db_path=db_path,
    )

    first_detail = _detail(first["finding_id"], db_path)
    second_detail = _detail(second["finding_id"], db_path)
    assert [e["statement"] for e in first_detail["student_submissions"]] == ["A 的说明"]
    assert [e["statement"] for e in second_detail["student_submissions"]] == ["B 的说明"]
    assert first_detail["finding"]["status"] == "closed_cleared"
    assert second_detail["finding"]["status"] == "closed_confirmed"

    pending = review_flow_service.pending_findings(first["project_id"], db_path=db_path)
    assert pending == []


def test_pending_findings_only_student_submitted(conn, db_path, seed):
    ids = seed()
    assert review_flow_service.pending_findings(ids["project_id"], db_path=db_path) == []
    review_service.append_student_submission(
        finding_id=ids["finding_id"], statement="说明", db_path=db_path
    )
    pending = review_flow_service.pending_findings(ids["project_id"], db_path=db_path)
    assert [item["id"] for item in pending] == [ids["finding_id"]]


def test_location_label_used_for_detail(conn, db_path, seed):
    ids = seed()
    from services import finding_service

    detail = _detail(ids["finding_id"], db_path)
    assert detail["finding"]["paragraph_index"] == 3
    assert finding_service.location_label(detail["finding"]) == "第 3 段"
