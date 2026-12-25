"""核验批次机制（PDR 12.2 / 12.4）：生命周期、归属、覆盖集合与计数重算。

覆盖：
- ``running → completed | partial | failed``；残留 ``running`` 归一为 ``interrupted``
  （不得翻转 ``completed``）；
- 新一轮开始只降旧批次 ``is_current``，字段不改写；
- 计数按记录实时重算，行内计数与重算值不一致时 G6 不通过；
- 失败记录如实落在 ``query_status``（timeout/rate_limited/invalid_response），
  不写 ``not_found``、不回写 ``references.match_status``；
- 报告生成绝不创建批次。
"""

from __future__ import annotations

import hashlib
import json
import sqlite3

import pytest

import config
from integrations.http_json import IntegrationError
from repositories import reference_repo, verification_repo
from services import (
    batch_service,
    reference_edit_service,
    reference_service,
    report_service,
    verification_service,
)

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

CANDIDATE = {
    "source": "Crossref",
    "title": "A Study of Citation Checking",
    "authors": ["Zhang San"],
    "year": 2020,
    "venue": "Journal of Testing",
    "doi": "10.1000/xyz123",
    "url": "https://doi.org/10.1000/xyz123",
    "type": "journal-article",
}


class FakeClient:
    def __init__(self, candidates=None, error: Exception | None = None):
        self.candidates = list(candidates or [])
        self.error = error
        self.calls: list[dict] = []

    def lookup(self, query: dict) -> list[dict]:
        self.calls.append(dict(query))
        if self.error is not None:
            raise self.error
        return [dict(item) for item in self.candidates]


@pytest.fixture()
def reports_dir(tmp_path, monkeypatch):
    directory = tmp_path / "reports"
    monkeypatch.setattr(config, "REPORTS_DIR", directory)
    monkeypatch.setattr(config, "STORAGE_DIR", tmp_path / "storage")
    return directory


def _setup(conn, *, reference_count: int = 1) -> dict:
    """临时库内的项目 / 文档（合法 sha256）/ 可查询文献。"""

    pid = int(
        conn.execute("INSERT INTO projects(title, is_demo) VALUES ('批次测试项目', 1)").lastrowid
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
    reference_ids = []
    for index in range(reference_count):
        doi = "10.1000/xyz123" if index == 0 else f"10.1000/second{index}"
        reference_ids.append(
            int(
                conn.execute(
                    """INSERT INTO "references"(project_id, document_id, seq_no, raw_text, origin)
                       VALUES (?, ?, ?, ?, 'auto')""",
                    (
                        pid,
                        did,
                        index + 1,
                        f"[{index + 1}] Zhang San. A Study of Citation Checking. "
                        f"Journal of Testing, 2020. doi:{doi}",
                    ),
                ).lastrowid
            )
        )
    return {
        "project_id": pid,
        "document_id": did,
        "reference_id": reference_ids[0],
        "reference_ids": reference_ids,
    }


def _count(conn, sql: str, params=()) -> int:
    return int(conn.execute(sql, params).fetchone()[0])


def _batch_row(conn, batch_id: int) -> dict:
    return verification_repo.fetch_batch(conn, batch_id)


def test_start_batch_creates_current_running_batch(conn, db_path):
    seeded = _setup(conn)
    batch = batch_service.start_batch(seeded["project_id"], db_path=db_path)
    assert batch["batch_status"] == "running"
    assert batch["is_current"] == 1
    assert batch["document_id"] == seeded["document_id"]
    assert batch["total_refs"] == 1
    assert batch["done_refs"] == 0


def test_new_round_demotes_old_batch_without_rewriting_fields(conn, db_path):
    seeded = _setup(conn)
    first = batch_service.start_batch(seeded["project_id"], db_path=db_path)
    finished = batch_service.finish_batch(first["id"], db_path=db_path)
    assert finished["batch_status"] == "failed"  # 没有任何记录

    snapshot_before = _batch_row(conn, first["id"])
    second = batch_service.start_batch(seeded["project_id"], db_path=db_path)
    assert second["id"] != first["id"]

    after = _batch_row(conn, first["id"])
    assert after["is_current"] == 0
    for field in (
        "batch_status",
        "total_refs",
        "done_refs",
        "failed_refs",
        "unresolved_failures",
        "started_at",
        "completed_at",
    ):
        assert after[field] == snapshot_before[field], field
    assert _count(conn, "SELECT COUNT(*) FROM verification_batches WHERE is_current = 1") == 1


def test_start_normalizes_leftover_running_but_not_completed(conn, db_path):
    seeded = _setup(conn)
    leftover = batch_service.start_batch(seeded["project_id"], db_path=db_path)
    conn.execute(
        "UPDATE verification_batches SET is_current = 0 WHERE id = ?", (leftover["id"],)
    )
    completed = int(
        conn.execute(
            """INSERT INTO verification_batches(project_id, document_id, batch_status,
                                                 total_refs, done_refs, failed_refs,
                                                 unresolved_failures, is_current)
               VALUES (?, ?, 'completed', 1, 1, 0, 0, 1)""",
            (seeded["project_id"], seeded["document_id"]),
        ).lastrowid
    )
    batch_service.start_batch(seeded["project_id"], db_path=db_path)
    assert _batch_row(conn, leftover["id"])["batch_status"] == "interrupted"
    assert _batch_row(conn, completed)["batch_status"] == "completed"


def test_ensure_current_batch_reuses_then_opens(conn, db_path):
    seeded = _setup(conn)
    opened = batch_service.ensure_current_batch(
        seeded["project_id"], seeded["document_id"], db_path=db_path
    )
    reused = batch_service.ensure_current_batch(
        seeded["project_id"], seeded["document_id"], db_path=db_path
    )
    assert reused["id"] == opened["id"]
    batch_service.finish_batch(opened["id"], db_path=db_path)
    fresh = batch_service.ensure_current_batch(
        seeded["project_id"], seeded["document_id"], db_path=db_path
    )
    assert fresh["id"] != opened["id"]
    assert _batch_row(conn, opened["id"])["batch_status"] == "failed"


def test_finish_batch_reports_partial_and_completed(conn, db_path):
    seeded = _setup(conn, reference_count=2)
    batch = batch_service.start_batch(seeded["project_id"], db_path=db_path)
    verification_service.verify_reference(
        seeded["reference_id"],
        client=FakeClient([CANDIDATE]),
        batch_id=batch["id"],
        db_path=db_path,
    )
    partial = batch_service.finish_batch(batch["id"], db_path=db_path)
    assert partial["batch_status"] == "partial"
    assert partial["counts"]["done_refs"] == 1
    assert partial["counts"]["total_refs"] == 2

    verification_service.verify_reference(
        seeded["reference_ids"][1],
        client=FakeClient([CANDIDATE]),
        batch_id=batch["id"],
        db_path=db_path,
    )
    completed = batch_service.finish_batch(batch["id"], db_path=db_path)
    assert completed["batch_status"] == "completed"
    assert completed["counts"]["unresolved_failures"] == 0


def test_failure_record_keeps_query_status_and_does_not_touch_match_status(conn, db_path):
    seeded = _setup(conn)
    batch = batch_service.start_batch(seeded["project_id"], db_path=db_path)
    conn.execute(
        'UPDATE "references" SET match_status = ? WHERE id = ?',
        ("matched", seeded["reference_id"]),
    )
    result = verification_service.verify_reference(
        seeded["reference_id"],
        client=FakeClient(error=IntegrationError("timeout", "超时")),
        batch_id=batch["id"],
        db_path=db_path,
    )
    assert result["query_status"] == "timeout"
    rows = conn.execute(
        "SELECT query_status, match_status FROM verification_records WHERE reference_id = ?",
        (seeded["reference_id"],),
    ).fetchall()
    assert [row[0] for row in rows] == ["timeout"]
    assert rows[0][1] is None
    assert reference_repo.fetch_reference(conn, seeded["reference_id"])["match_status"] == "matched"
    counts = batch_service.recompute_counts(conn, _batch_row(conn, batch["id"]))
    assert counts["unresolved_failures"] == 1
    assert counts["done_refs"] == 0


def test_rate_limited_and_invalid_response_are_distinguished(conn, db_path):
    seeded = _setup(conn)
    batch = batch_service.start_batch(seeded["project_id"], db_path=db_path)
    verification_service.verify_reference(
        seeded["reference_id"],
        client=FakeClient(error=IntegrationError("rate_limited", "限流")),
        batch_id=batch["id"],
        db_path=db_path,
    )
    verification_service.verify_reference(
        seeded["reference_id"],
        client=FakeClient(error=IntegrationError("invalid_response", "结构异常")),
        batch_id=batch["id"],
        db_path=db_path,
    )
    statuses = [
        row[0]
        for row in conn.execute(
            "SELECT query_status FROM verification_records WHERE reference_id = ? ORDER BY id",
            (seeded["reference_id"],),
        ).fetchall()
    ]
    assert statuses == ["rate_limited", "invalid_response"]


def test_verify_reference_opens_batch_lazily(conn, db_path):
    seeded = _setup(conn)
    result = verification_service.verify_reference(
        seeded["reference_id"], client=FakeClient([CANDIDATE]), db_path=db_path
    )
    assert result["batch_id"] is not None
    batch = _batch_row(conn, result["batch_id"])
    assert batch["batch_status"] == "running"
    assert batch["document_id"] == seeded["document_id"]
    assert (batch["total_refs"], batch["done_refs"]) == (1, 1)


def test_report_generation_never_creates_batch(conn, db_path, reports_dir):
    seeded = _setup(conn)
    before = _count(conn, "SELECT COUNT(*) FROM verification_batches")
    result = report_service.generate_report(seeded["project_id"], db_path=db_path)
    after = _count(conn, "SELECT COUNT(*) FROM verification_batches")
    assert before == after == 0
    gate = {item["gate"]: item for item in result["gate"]["items"]}
    assert gate["G6"]["passed"] is False
    assert result["report_status"] == "draft"
    assert result["verification_batch_id"] is None


def test_g6_fails_when_stored_counts_drift(conn, db_path, reports_dir):
    seeded = _setup(conn)
    batch = batch_service.start_batch(seeded["project_id"], db_path=db_path)
    verification_service.verify_reference(
        seeded["reference_id"],
        client=FakeClient([CANDIDATE]),
        batch_id=batch["id"],
        db_path=db_path,
    )
    # 批次状态门控收紧后，running 会在状态门控即被阻断；本用例验证的是
    # “行内计数与重算值不一致”的既有判定，因此把批次落定为 completed 以到达该检查。
    conn.execute(
        "UPDATE verification_batches SET batch_status = 'completed', done_refs = 0 WHERE id = ?",
        (batch["id"],),
    )
    result = report_service.generate_report(seeded["project_id"], db_path=db_path)
    gate = {item["gate"]: item for item in result["gate"]["items"]}
    assert gate["G6"]["passed"] is False
    assert "行内计数与重算值不一致" in gate["G6"]["detail"]
    assert "batch_counts_drift" in gate["G6"]["detail"]
    assert "done_refs 存储=0 重算=1" in gate["G6"]["detail"]
    assert result["report_status"] == "draft"


def test_g6_fails_on_duplicate_current_batches(conn, db_path, reports_dir):
    seeded = _setup(conn)
    batch_service.start_batch(seeded["project_id"], db_path=db_path)
    conn.execute(
        """INSERT INTO verification_batches(project_id, document_id, batch_status,
                                             total_refs, done_refs, failed_refs,
                                             unresolved_failures, is_current)
           VALUES (?, ?, 'completed', 1, 1, 0, 0, 1)""",
        (seeded["project_id"], seeded["document_id"]),
    )
    result = report_service.generate_report(seeded["project_id"], db_path=db_path)
    gate = {item["gate"]: item for item in result["gate"]["items"]}
    assert gate["G6"]["passed"] is False
    assert "批次数据完整性异常" in gate["G6"]["detail"]


def test_batch_counts_are_embedded_in_snapshot(conn, db_path, reports_dir):
    seeded = _setup(conn)
    batch = batch_service.start_batch(seeded["project_id"], db_path=db_path)
    verification_service.verify_reference(
        seeded["reference_id"],
        client=FakeClient([CANDIDATE]),
        batch_id=batch["id"],
        db_path=db_path,
    )
    result = report_service.generate_report(seeded["project_id"], db_path=db_path)
    payload = json.loads(
        conn.execute(
            "SELECT ref_state_json FROM report_snapshots WHERE id = ?",
            (result["snapshot_id"],),
        ).fetchone()[0]
    )
    assert payload["verification_batch"]["id"] == batch["id"]
    assert payload["verification_batch"]["document_id"] == seeded["document_id"]
    assert payload["batch_counts"] == {
        "total_refs": 1,
        "done_refs": 1,
        "failed_refs": 0,
        "unresolved_failures": 0,
    }
    assert all(item["in_batch"] for item in payload["references"])
    assert all(item["query_hash"] for item in payload["references"])
    assert payload["g1_verdict"]["band"] == "A"


# ---------------------------------------------------------------- 批次计数同事务刷新（CNT-01～04、06）


def _completed_batch(conn, db_path, seeded: dict) -> int:
    """开启并完成当前批次（对全部**有效**文献执行一次成功核验）。"""

    active_ids = [
        int(row[0])
        for row in conn.execute(
            """SELECT id FROM "references"
               WHERE document_id = ? AND deleted_at IS NULL ORDER BY seq_no, id""",
            (seeded["document_id"],),
        ).fetchall()
    ]
    batch = batch_service.start_batch(seeded["project_id"], db_path=db_path)
    for reference_id in active_ids:
        verification_service.verify_reference(
            reference_id,
            client=FakeClient([CANDIDATE]),
            batch_id=batch["id"],
            db_path=db_path,
        )
    finished = batch_service.finish_batch(batch["id"], db_path=db_path)
    assert finished["batch_status"] == "completed"
    return int(batch["id"])


def _stored_counts(conn, batch_id: int) -> dict:
    row = _batch_row(conn, batch_id)
    return {
        key: int(row[key])
        for key in ("total_refs", "done_refs", "failed_refs", "unresolved_failures")
    }


def _g6_detail(conn, db_path, project_id: int) -> tuple[bool, str]:
    data = report_service.collect_report_data(project_id, db_path=db_path)
    gate = report_service.evaluate_gate(data)
    g6 = {item["gate"]: item for item in gate["items"]}["G6"]
    return g6["passed"], g6["detail"]


def test_cnt01_edit_reference_refreshes_current_batch_counts_in_same_tx(conn, db_path):
    seeded = _setup(conn)
    batch_id = _completed_batch(conn, db_path, seeded)
    assert _stored_counts(conn, batch_id) == {
        "total_refs": 1,
        "done_refs": 1,
        "failed_refs": 0,
        "unresolved_failures": 0,
    }

    reference_edit_service.save_reference_fields(
        seeded["document_id"],
        seeded["reference_id"],
        title="改写后的标题",
        db_path=db_path,
    )

    # 内容变化后旧成功不再覆盖：计数已与业务变更在同一事务内刷新。
    assert _stored_counts(conn, batch_id) == {
        "total_refs": 1,
        "done_refs": 0,
        "failed_refs": 0,
        "unresolved_failures": 0,
    }
    recomputed = batch_service.recompute_counts(conn, _batch_row(conn, batch_id))
    assert {
        key: recomputed[key]
        for key in ("total_refs", "done_refs", "failed_refs", "unresolved_failures")
    } == _stored_counts(conn, batch_id)
    passed, detail = _g6_detail(conn, db_path, seeded["project_id"])
    assert passed is False
    assert "coverage_set_mismatch" in detail
    assert "#1" in detail
    assert "batch_counts_drift" not in detail

    # 直接注入计数漂移仍须 fail-closed 阻断（计数只是派生副本）。
    conn.execute(
        "UPDATE verification_batches SET done_refs = 1 WHERE id = ?", (batch_id,)
    )
    passed, detail = _g6_detail(conn, db_path, seeded["project_id"])
    assert passed is False
    assert "batch_counts_drift" in detail


def test_cnt02_append_reference_refreshes_counts_and_requires_new_coverage(conn, db_path):
    seeded = _setup(conn)
    batch_id = _completed_batch(conn, db_path, seeded)

    appended = reference_service.append_reference(
        seeded["document_id"],
        {"raw_text": "[2] Li Si. Another Study. 2021. doi:10.1000/second1"},
        "student",
        db_path=db_path,
    )

    assert _stored_counts(conn, batch_id) == {
        "total_refs": 2,
        "done_refs": 1,
        "failed_refs": 0,
        "unresolved_failures": 0,
    }
    passed, detail = _g6_detail(conn, db_path, seeded["project_id"])
    assert passed is False
    assert "#2" in detail
    assert "coverage_set_mismatch" in detail
    assert "batch_counts_drift" not in detail
    assert appended["seq_no"] == 2


def test_cnt03_soft_delete_refreshes_counts_and_drops_deleted_from_coverage(conn, db_path):
    seeded = _setup(conn, reference_count=2)
    batch_id = _completed_batch(conn, db_path, seeded)
    assert _stored_counts(conn, batch_id)["done_refs"] == 2

    reference_service.delete_reference(
        seeded["document_id"], seeded["reference_ids"][1], "student", db_path=db_path
    )

    assert _stored_counts(conn, batch_id) == {
        "total_refs": 1,
        "done_refs": 1,
        "failed_refs": 0,
        "unresolved_failures": 0,
    }
    passed, detail = _g6_detail(conn, db_path, seeded["project_id"])
    assert passed is True, detail

    # 注入未刷新漂移：存储计数仍显示 2 条时 G6 必须 fail-closed。
    conn.execute(
        "UPDATE verification_batches SET total_refs = 2 WHERE id = ?", (batch_id,)
    )
    passed, detail = _g6_detail(conn, db_path, seeded["project_id"])
    assert passed is False
    assert "batch_counts_drift" in detail


def test_cnt04_restore_reference_refreshes_counts_and_requires_coverage(conn, db_path):
    seeded = _setup(conn, reference_count=2)
    conn.execute(
        'UPDATE "references" SET deleted_at = ? WHERE id = ?',
        ("2026-01-01T00:00:00.000Z", seeded["reference_ids"][1]),
    )
    batch_id = _completed_batch(conn, db_path, seeded)
    assert _stored_counts(conn, batch_id) == {
        "total_refs": 1,
        "done_refs": 1,
        "failed_refs": 0,
        "unresolved_failures": 0,
    }

    restored = reference_service.restore_reference(
        seeded["document_id"], seeded["reference_ids"][1], "student", db_path=db_path
    )

    assert restored["seq_no"] == 2
    assert _stored_counts(conn, batch_id) == {
        "total_refs": 2,
        "done_refs": 1,
        "failed_refs": 0,
        "unresolved_failures": 0,
    }
    passed, detail = _g6_detail(conn, db_path, seeded["project_id"])
    assert passed is False
    assert "#2" in detail
    assert "coverage_set_mismatch" in detail
    assert "batch_counts_drift" not in detail


def _prepare_failure_case(conn, db_path, case: str) -> dict:
    if case == "restore":
        seeded = _setup(conn, reference_count=2)
        conn.execute(
            'UPDATE "references" SET deleted_at = ? WHERE id = ?',
            ("2026-01-01T00:00:00.000Z", seeded["reference_ids"][1]),
        )
        seeded["target_id"] = seeded["reference_ids"][1]
        seeded["batch_id"] = _completed_batch(conn, db_path, seeded)
        return seeded
    if case == "delete":
        seeded = _setup(conn, reference_count=2)
        seeded["target_id"] = seeded["reference_ids"][1]
        seeded["batch_id"] = _completed_batch(conn, db_path, seeded)
        return seeded
    seeded = _setup(conn)
    seeded["target_id"] = seeded["reference_id"]
    seeded["batch_id"] = _completed_batch(conn, db_path, seeded)
    return seeded


@pytest.mark.parametrize("case", ["edit", "confirm", "append", "delete", "restore"])
def test_cnt06_refresh_failure_rolls_back_business_change_and_counts(
    conn, db_path, case
):
    """在计数刷新处注入数据库异常：业务变更与计数必须一起回滚，无半提交状态。"""

    seeded = _prepare_failure_case(conn, db_path, case)
    batch_id = seeded["batch_id"]
    counts_before = _stored_counts(conn, batch_id)
    refs_before = {
        int(row[0]): (row[1], row[2], row[3])
        for row in conn.execute(
            'SELECT id, title, deleted_at, edited_fields FROM "references" WHERE document_id = ?',
            (seeded["document_id"],),
        ).fetchall()
    }
    changes_before = int(
        conn.execute(
            "SELECT COUNT(*) FROM reference_number_changes WHERE document_id = ?",
            (seeded["document_id"],),
        ).fetchone()[0]
    )
    conn.execute(
        """CREATE TRIGGER test_abort_batch_refresh
           BEFORE UPDATE ON verification_batches
           BEGIN SELECT RAISE(ABORT, 'injected refresh failure'); END"""
    )
    try:
        with pytest.raises(sqlite3.IntegrityError, match="injected refresh failure"):
            if case == "edit":
                reference_edit_service.save_reference_fields(
                    seeded["document_id"],
                    seeded["target_id"],
                    title="不应提交的标题",
                    db_path=db_path,
                )
            elif case == "confirm":
                reference_edit_service.confirm_reference_content(
                    seeded["document_id"],
                    seeded["target_id"],
                    actor_role="student",
                    db_path=db_path,
                )
            elif case == "append":
                reference_service.append_reference(
                    seeded["document_id"],
                    {"raw_text": "[2] 不应追加的文献. 2021."},
                    "student",
                    db_path=db_path,
                )
            elif case == "delete":
                reference_service.delete_reference(
                    seeded["document_id"],
                    seeded["target_id"],
                    "student",
                    db_path=db_path,
                )
            else:
                reference_service.restore_reference(
                    seeded["document_id"],
                    seeded["target_id"],
                    "student",
                    db_path=db_path,
                )
    finally:
        conn.execute("DROP TRIGGER test_abort_batch_refresh")

    refs_after = {
        int(row[0]): (row[1], row[2], row[3])
        for row in conn.execute(
            'SELECT id, title, deleted_at, edited_fields FROM "references" WHERE document_id = ?',
            (seeded["document_id"],),
        ).fetchall()
    }
    assert refs_after == refs_before
    assert _stored_counts(conn, batch_id) == counts_before
    assert int(
        conn.execute(
            "SELECT COUNT(*) FROM reference_number_changes WHERE document_id = ?",
            (seeded["document_id"],),
        ).fetchone()[0]
    ) == changes_before
    assert int(
        conn.execute(
            "SELECT COUNT(*) FROM renumber_guard WHERE document_id = ?",
            (seeded["document_id"],),
        ).fetchone()[0]
    ) == 0
    recomputed = batch_service.recompute_counts(conn, _batch_row(conn, batch_id))
    assert {
        key: recomputed[key]
        for key in ("total_refs", "done_refs", "failed_refs", "unresolved_failures")
    } == counts_before


def test_historical_batch_counts_are_not_rewritten_by_reference_writes(conn, db_path):
    seeded = _setup(conn, reference_count=3)
    historical_id = int(
        conn.execute(
            """INSERT INTO verification_batches(project_id, document_id, batch_status,
                                                 total_refs, done_refs, failed_refs,
                                                 unresolved_failures, is_current)
               VALUES (?, ?, 'failed', 99, 88, 7, 6, 0)""",
            (seeded["project_id"], seeded["document_id"]),
        ).lastrowid
    )
    current_id = int(
        conn.execute(
            """INSERT INTO verification_batches(project_id, document_id, batch_status,
                                                 total_refs, done_refs, failed_refs,
                                                 unresolved_failures, is_current)
               VALUES (?, ?, 'completed', 3, 3, 0, 0, 1)""",
            (seeded["project_id"], seeded["document_id"]),
        ).lastrowid
    )
    for reference_id in seeded["reference_ids"]:
        verification_service.verify_reference(
            reference_id,
            client=FakeClient([CANDIDATE]),
            batch_id=current_id,
            db_path=db_path,
        )
    assert _stored_counts(conn, current_id)["done_refs"] == 3
    historical_before = _batch_row(conn, historical_id)

    reference_edit_service.save_reference_fields(
        seeded["document_id"], seeded["reference_ids"][0], title="编辑标题", db_path=db_path
    )
    assert _batch_row(conn, historical_id) == historical_before

    appended = reference_service.append_reference(
        seeded["document_id"],
        {"raw_text": "[4] 新增文献. 2022."},
        "student",
        db_path=db_path,
    )
    assert _batch_row(conn, historical_id) == historical_before

    reference_service.delete_reference(
        seeded["document_id"], appended["reference_id"], "student", db_path=db_path
    )
    assert _batch_row(conn, historical_id) == historical_before

    reference_service.restore_reference(
        seeded["document_id"], appended["reference_id"], "student", db_path=db_path
    )
    assert _batch_row(conn, historical_id) == historical_before
    assert historical_before["total_refs"] == 99
    assert historical_before["batch_status"] == "failed"


def test_reorder_refreshes_current_batch_counts_in_same_tx(conn, db_path):
    seeded = _setup(conn, reference_count=2)
    batch_id = _completed_batch(conn, db_path, seeded)
    conn.execute(
        "UPDATE verification_batches SET total_refs = 9, done_refs = 0 WHERE id = ?",
        (batch_id,),
    )

    reference_service.reorder_references(
        seeded["document_id"],
        [seeded["reference_ids"][1], seeded["reference_ids"][0]],
        "student",
        db_path=db_path,
    )

    assert _stored_counts(conn, batch_id) == {
        "total_refs": 2,
        "done_refs": 2,
        "failed_refs": 0,
        "unresolved_failures": 0,
    }
    passed, detail = _g6_detail(conn, db_path, seeded["project_id"])
    assert passed is True, detail
