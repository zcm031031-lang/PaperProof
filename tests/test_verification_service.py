"""Crossref / OpenAlex 元数据核验（PDR 5.4 / 5.5）。

覆盖：
- 匹配成功 / 仅候选 / 未找到 / 查询失败 / 信息不足 / 冲突 六类状态可区分；
- 禁止仅凭标题相似判成功，冲突字段必须展示且不覆盖本地数据；
- 外部失败不阻断、不改动既有结论；
- 缓存命中标注为非实时查询；编辑后旧记录/旧缓存不再代表当前内容；
- 不启用任何“预置演示数据”回退。
"""

from __future__ import annotations

import json
import sqlite3

import pytest

import config
from integrations.http_json import IntegrationError
from repositories import verification_repo
from services import reference_edit_service, sync_service, verification_service

RAW = "[1] Zhang San. A Study of Citation Checking. Journal of Testing, 2020. doi:10.1000/xyz123"
#: 不含 DOI / 年份的原文，用于只依赖书目字段的用例。
RAW_BARE = "[1] A Study of Citation Checking"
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
    """假客户端：不触网，可注入异常。"""

    def __init__(self, candidates=None, error: Exception | None = None):
        self.candidates = list(candidates or [])
        self.error = error
        self.calls: list[dict] = []

    def lookup(self, query: dict) -> list[dict]:
        self.calls.append(dict(query))
        if self.error is not None:
            raise self.error
        return [dict(item) for item in self.candidates]


class _StatusLatencyClient(FakeClient):
    """模拟真实客户端：lookup() 后暴露 last_http_status / last_latency_ms。"""

    def __init__(self, candidates=None, *, status: int = 200, latency_ms: int = 0, error=None):
        super().__init__(candidates, error)
        self.last_http_status = status
        self.last_latency_ms = latency_ms


def _set_fields(conn, reference_id: int, **fields) -> None:
    assignments = ", ".join(f"{name} = ?" for name in fields)
    conn.execute(
        f'UPDATE "references" SET {assignments} WHERE id = ?',
        (*fields.values(), reference_id),
    )
    conn.commit()


def candidate_like(base: dict, **overrides) -> dict:
    item = dict(base)
    item.update(overrides)
    return item


def _records(conn, reference_id: int) -> list[tuple]:
    return conn.execute(
        """SELECT source_name, source_type, query_kind, query_status, match_status,
                  candidates_json, error_code, http_status, latency_ms
             FROM "verification_records" WHERE reference_id = ? ORDER BY id""",
        (reference_id,),
    ).fetchall()


def _reference(conn, reference_id: int) -> dict:
    row = conn.execute(
        """SELECT match_status, confidence, source_name, source_type, query_time,
                  diff_json, title, authors, year, doi, raw_text
             FROM "references" WHERE id = ?""",
        (reference_id,),
    ).fetchone()
    keys = (
        "match_status", "confidence", "source_name", "source_type", "query_time",
        "diff_json", "title", "authors", "year", "doi", "raw_text",
    )
    return dict(zip(keys, row))


@pytest.fixture()
def prepared(conn, seed):
    """一条信息完整的文献（DOI + 标题 + 作者 + 年份）。"""

    ids = seed()
    _set_fields(
        conn,
        ids["reference_id"],
        raw_text=RAW,
        title="A Study of Citation Checking",
        authors="Zhang San",
        venue="Journal of Testing",
        year=2020,
        doi="10.1000/xyz123",
    )
    return ids


def test_doi_match_persists_live_result(conn, prepared, db_path):
    client = FakeClient([CANDIDATE])
    result = verification_service.verify_reference(
        prepared["reference_id"], source_name="Crossref", client=client, db_path=db_path
    )

    assert client.calls[0]["kind"] == "doi"
    assert client.calls[0]["value"] == "10.1000/xyz123"
    assert result["status"] == "matched"
    assert result["status_label"] == "匹配成功"
    assert result["source_type"] == "live_api"
    assert result["cached"] is False
    assert result["query_time"]

    stored = _reference(conn, prepared["reference_id"])
    assert stored["match_status"] == "matched"
    assert stored["source_name"] == "Crossref"
    assert stored["source_type"] == "live_api"
    assert stored["confidence"] == pytest.approx(0.95)
    payload = json.loads(stored["diff_json"])
    assert payload["conflicts"] == []
    assert payload["candidate"]["doi"] == "10.1000/xyz123"

    records = _records(conn, prepared["reference_id"])
    assert len(records) == 1
    assert records[0][:5] == ("Crossref", "live_api", "doi_lookup", "success", "matched")
    assert len(json.loads(records[0][5])) == 1


def test_title_and_year_match_without_doi(conn, prepared, db_path):
    _set_fields(conn, prepared["reference_id"], raw_text=RAW_BARE, doi=None)
    client = FakeClient([{**CANDIDATE, "source": "OpenAlex", "doi": None}])
    result = verification_service.verify_reference(
        prepared["reference_id"], source_name="OpenAlex", client=client, db_path=db_path
    )

    assert client.calls[0]["kind"] == "bibliographic"
    assert result["status"] == "matched"
    assert result["confidence"] == pytest.approx(0.9)
    records = _records(conn, prepared["reference_id"])
    assert records[0][:4] == ("OpenAlex", "live_api", "title_search", "success")


def test_title_only_exact_without_support_is_candidate(conn, prepared, db_path):
    # 只有标题一致，没有年份/作者佐证 -> 只能是候选，不能判成功。
    _set_fields(
        conn,
        prepared["reference_id"],
        raw_text=RAW_BARE,
        doi=None,
        authors=None,
        year=None,
    )
    client = FakeClient([{**CANDIDATE, "doi": None}])
    result = verification_service.verify_reference(
        prepared["reference_id"], client=client, db_path=db_path
    )

    assert result["status"] == "needs_review"
    assert result["status_label"] == "仅候选记录"
    stored = _reference(conn, prepared["reference_id"])
    assert stored["match_status"] == "needs_review"
    assert stored["match_status"] != "matched"


def test_similar_title_with_same_year_stays_candidate(conn, prepared, db_path):
    _set_fields(conn, prepared["reference_id"], raw_text=RAW_BARE, doi=None)
    client = FakeClient(
        [{**CANDIDATE, "title": "A Study of Citation Checking Xy", "doi": None}]
    )
    result = verification_service.verify_reference(
        prepared["reference_id"], client=client, db_path=db_path
    )

    assert result["status"] == "needs_review"
    assert result["confidence"] == pytest.approx(0.5)


def test_year_conflict_is_reported_without_overwriting(conn, prepared, db_path):
    # 年份冲突保留冲突信息并交人工复核；不得因此把整篇判成“与外部记录冲突”。
    client = FakeClient([{**CANDIDATE, "year": 2018, "doi": None}])
    _set_fields(conn, prepared["reference_id"], raw_text=RAW_BARE, doi=None)
    result = verification_service.verify_reference(
        prepared["reference_id"], client=client, db_path=db_path
    )

    assert result["status"] == "needs_review"
    assert result["status_label"] == "仅候选记录"
    assert result["conflicts"] == [
        {"field": "年份", "local": "2020", "external": "2018"}
    ]
    stored = _reference(conn, prepared["reference_id"])
    # 本地数据不被外部记录静默覆盖。
    assert stored["year"] == 2020
    assert stored["raw_text"] == RAW_BARE
    assert stored["match_status"] == "needs_review"
    assert json.loads(stored["diff_json"])["conflicts"][0]["field"] == "年份"


def test_author_conflict_is_inconsistent(conn, prepared, db_path):
    _set_fields(conn, prepared["reference_id"], raw_text=RAW_BARE, doi=None)
    client = FakeClient([{**CANDIDATE, "authors": ["Li Si"], "doi": None}])
    result = verification_service.verify_reference(
        prepared["reference_id"], client=client, db_path=db_path
    )

    assert result["status"] == "inconsistent"
    assert result["conflicts"][0]["field"] == "作者"
    assert "Li Si" in result["conflicts"][0]["external"]


def test_different_doi_is_needs_review(conn, prepared, db_path):
    # PDR 12.1-7：双方 DOI 均存在且不同 → needs_review。
    # 原断言为 inconsistent，与冻结条款冲突，故按规范修正（不是放宽）。
    client = FakeClient(
        [{**CANDIDATE, "doi": "10.1000/other999", "title": "Another Title"}]
    )
    result = verification_service.verify_reference(
        prepared["reference_id"], client=client, db_path=db_path
    )

    assert result["status"] == "needs_review"
    assert result["conflicts"][0]["field"] == "DOI"
    stored = _reference(conn, prepared["reference_id"])
    # 服务层结论、数据库记录与展示状态一致。
    assert stored["match_status"] == "needs_review"
    assert json.loads(stored["diff_json"])["conflicts"][0]["local"] == "10.1000/xyz123"


def test_no_candidate_is_not_found_not_absence(conn, prepared, db_path):
    result = verification_service.verify_reference(
        prepared["reference_id"], client=FakeClient([]), db_path=db_path
    )

    assert result["status"] == "not_found"
    assert result["status_label"] == "未找到记录"
    assert "不存在" not in result["status_label"]
    stored = _reference(conn, prepared["reference_id"])
    assert stored["match_status"] == "not_found"
    assert stored["title"] == "A Study of Citation Checking"


def test_404_persists_http_status_404_and_not_found(conn, prepared, db_path):
    """真实 404 应落库 http_status=404，同时保持成功查询语义的 not_found。"""

    client = _StatusLatencyClient([], status=404, latency_ms=18)
    result = verification_service.verify_reference(
        prepared["reference_id"], client=client, db_path=db_path
    )

    assert result["status"] == "not_found"
    assert result["source_type"] == "live_api"
    record = _records(conn, prepared["reference_id"])[0]
    assert record[3] == "success"
    assert record[4] == "not_found"
    assert record[7] == 404
    assert record[8] == 18
    assert _reference(conn, prepared["reference_id"])["match_status"] == "not_found"


def test_live_success_persists_positive_latency_and_status(conn, prepared, db_path):
    client = _StatusLatencyClient([CANDIDATE], status=200, latency_ms=321)
    result = verification_service.verify_reference(
        prepared["reference_id"], client=client, db_path=db_path
    )

    assert result["status"] == "matched"
    record = _records(conn, prepared["reference_id"])[0]
    assert record[3] == "success"
    assert record[4] == "matched"
    assert record[7] == 200
    assert isinstance(record[8], int) and record[8] > 0
    assert record[8] == 321


def test_fake_client_without_status_attributes_keeps_fallback(conn, prepared, db_path):
    """无新属性的旧 FakeClient 行为不退化：http_status 回落 200，latency_ms 为 None。"""

    client = FakeClient([CANDIDATE])
    assert not hasattr(client, "last_http_status")
    assert not hasattr(client, "last_latency_ms")
    result = verification_service.verify_reference(
        prepared["reference_id"], client=client, db_path=db_path
    )

    assert result["status"] == "matched"
    record = _records(conn, prepared["reference_id"])[0]
    assert record[3] == "success"
    assert record[4] == "matched"
    assert record[7] == 200
    assert record[8] is None


def test_failure_record_keeps_http_status_and_latency(conn, prepared, db_path):
    client = FakeClient(
        error=IntegrationError(
            "http_error", "外部接口返回 HTTP 400", http_status=400, latency_ms=37
        )
    )
    result = verification_service.verify_reference(
        prepared["reference_id"], client=client, db_path=db_path
    )

    assert result["status"] == "query_failed"
    assert result["http_status"] == 400
    record = _records(conn, prepared["reference_id"])[0]
    assert record[3] == "error"
    assert record[4] is None
    assert record[7] == 400
    assert record[8] == 37


def test_network_failure_records_error_and_keeps_conclusion(
    conn, prepared, db_path, monkeypatch
):
    verification_service.verify_reference(
        prepared["reference_id"], client=FakeClient([CANDIDATE]), db_path=db_path
    )
    monkeypatch.setattr(config, "VERIFY_CACHE_TTL_S", 0)
    failing = FakeClient(
        error=IntegrationError("timeout", "外部接口请求超时", retryable=True)
    )
    result = verification_service.verify_reference(
        prepared["reference_id"], client=failing, db_path=db_path
    )

    assert failing.calls, "应真实发起查询（缓存已按 TTL=0 失效）"
    assert result["status"] == "query_failed"
    assert result["status_label"] == "查询失败"
    assert result["error_code"] == "timeout"
    assert result["applied"] is None
    # 失败不覆盖已有结论，也不删除历史成功记录。
    stored = _reference(conn, prepared["reference_id"])
    assert stored["match_status"] == "matched"
    records = _records(conn, prepared["reference_id"])
    # query_status 如实区分失败原因（timeout 不再被压平成 error）；match_status 保持原结论。
    assert [row[3] for row in records] == ["success", "timeout"]
    assert records[1][6] == "timeout"

    states = verification_service.verification_states(
        prepared["document_id"], db_path=db_path
    )
    state = states[prepared["reference_id"]]
    assert state["latest_failure"]["error_code"] == "timeout"
    assert state["status"] == "matched"


def test_cache_hit_is_marked_as_local_cache(conn, prepared, db_path):
    verification_service.verify_reference(
        prepared["reference_id"], client=FakeClient([CANDIDATE]), db_path=db_path
    )
    # 实时接口失败后才回退缓存（PDR 5.5：实时优先，缓存兜底）。
    result = verification_service.verify_reference(
        prepared["reference_id"],
        client=FakeClient(error=IntegrationError("network_error", "断网")),
        db_path=db_path,
    )

    assert result["cached"] is True
    assert result["status"] == "matched"
    assert result["source_type"] == "local_cache"
    assert result["fallback_reason"] == "断网"
    assert "非本次实时查询" in verification_service.SOURCE_TYPE_LABELS["local_cache"]
    records = _records(conn, prepared["reference_id"])
    assert [row[1] for row in records] == ["live_api", "live_api", "local_cache"]
    assert [row[3] for row in records] == ["success", "error", "success"]
    assert records[2][4] == "matched"
    # 缓存回退不是本次实时请求：latency_ms 不写 0，保持 NULL。
    assert records[2][8] is None


def test_live_api_is_preferred_over_cache(conn, prepared, db_path):
    first = verification_service.verify_reference(
        prepared["reference_id"],
        client=FakeClient([CANDIDATE]),
        db_path=db_path,
    )
    assert first["source_type"] == "live_api"

    # 缓存窗口内再次核验：必须重新请求实时接口，而不是复用旧候选。
    fresh = [{**CANDIDATE, "title": "Deep learning (live refresh)"}]
    second = verification_service.verify_reference(
        prepared["reference_id"], client=FakeClient(fresh), db_path=db_path
    )
    assert second["source_type"] == "live_api"
    assert second["cached"] is False
    assert second["candidates"][0]["title"] == "Deep learning (live refresh)"
    records = _records(conn, prepared["reference_id"])
    assert [row[1] for row in records] == ["live_api", "live_api"]


def test_edit_invalidates_old_records_and_cache(conn, prepared, db_path):
    verification_service.verify_reference(
        prepared["reference_id"], client=FakeClient([CANDIDATE]), db_path=db_path
    )
    reference_edit_service.save_reference_fields(
        prepared["document_id"],
        prepared["reference_id"],
        title="A Completely Different Title",
        db_path=db_path,
    )
    assert _reference(conn, prepared["reference_id"])["match_status"] == "unverified"

    states = verification_service.verification_states(
        prepared["document_id"], db_path=db_path
    )
    state = states[prepared["reference_id"]]
    assert state["status"] == "unverified"
    assert state["latest_success"] is None
    assert all(record["is_current"] is False for record in state["records"])

    # 编辑后即使内容仍命中缓存窗口，也不得复用旧结果冒充当前结论。
    failing = FakeClient(error=IntegrationError("network_error", "断网"))
    result = verification_service.verify_reference(
        prepared["reference_id"], client=failing, db_path=db_path
    )
    assert failing.calls, "旧缓存不得被复用"
    assert result["status"] == "query_failed"


def test_insufficient_information_skips_query(conn, seed, db_path):
    ids = seed()
    _set_fields(conn, ids["reference_id"], raw_text="[1] 张三")
    client = FakeClient([CANDIDATE])
    result = verification_service.verify_reference(
        ids["reference_id"], client=client, db_path=db_path
    )

    assert result["status"] == "insufficient_information"
    assert result["status_label"] == "信息不足"
    assert result["applied"] is None
    assert client.calls == []
    assert _records(conn, ids["reference_id"]) == []
    assert _reference(conn, ids["reference_id"])["match_status"] == "unverified"


def test_cross_source_conflict_is_needs_review(conn, prepared, db_path):
    # PDR 12.1-9：Crossref 与 OpenAlex 结论冲突 → needs_review，不得静默取“最优”。
    verification_service.verify_reference(
        prepared["reference_id"], source_name="Crossref",
        client=FakeClient([CANDIDATE]), db_path=db_path,
    )
    result = verification_service.verify_reference(
        prepared["reference_id"], source_name="OpenAlex",
        client=FakeClient([]), db_path=db_path,
    )

    assert result["status"] == "needs_review"
    assert result["source_conflict"] == [
        {"source": "Crossref", "status": "matched"},
        {"source": "OpenAlex", "status": "not_found"},
    ]
    stored = _reference(conn, prepared["reference_id"])
    assert stored["match_status"] == "needs_review"
    payload = json.loads(stored["diff_json"])
    assert payload["source_conflict"]
    records = _records(conn, prepared["reference_id"])
    assert [row[0] for row in records] == ["Crossref", "OpenAlex"]
    assert [row[4] for row in records] == ["matched", "not_found"]


def test_missing_authors_cannot_be_matched(conn, prepared, db_path):
    # PDR 12.1-4：作者缺失不能判 matched。
    _set_fields(conn, prepared["reference_id"], raw_text=RAW_BARE, doi=None, authors=None)
    result = verification_service.verify_reference(
        prepared["reference_id"],
        client=FakeClient([candidate_like(CANDIDATE, authors=[], doi=None)]),
        db_path=db_path,
    )
    assert result["status"] == "needs_review"
    assert result["status"] != "matched"


def test_missing_year_cannot_be_matched(conn, prepared, db_path):
    # PDR 12.1-5：年份缺失不能判 matched。
    _set_fields(conn, prepared["reference_id"], raw_text=RAW_BARE, doi=None, year=None)
    result = verification_service.verify_reference(
        prepared["reference_id"],
        client=FakeClient([candidate_like(CANDIDATE, doi=None)]),
        db_path=db_path,
    )
    assert result["status"] == "needs_review"


def test_same_doi_but_year_conflict_is_needs_review(conn, prepared, db_path):
    # PDR 12.1-6 / 12.1-9：DOI 相同不代表其他字段必然正确；年份冲突保留信息并交人工复核。
    # 原断言为 inconsistent，属实现与冻结条款不符，故修正预期（不是放宽）。
    result = verification_service.verify_reference(
        prepared["reference_id"],
        client=FakeClient([candidate_like(CANDIDATE, year=1999)]),
        db_path=db_path,
    )
    assert result["status"] == "needs_review"
    assert result["conflicts"][0]["field"] == "年份"
    stored = _reference(conn, prepared["reference_id"])
    assert stored["match_status"] == "needs_review"


def test_different_doi_with_similar_title_is_needs_review(conn, prepared, db_path):
    # PDR 12.1-7：DOI 不同但标题/作者高度相似 → needs_review。
    result = verification_service.verify_reference(
        prepared["reference_id"],
        client=FakeClient(
            [
                candidate_like(
                    CANDIDATE,
                    title="A Study of Citation Checkin",
                    doi="10.1000/other999",
                )
            ]
        ),
        db_path=db_path,
    )
    assert result["status"] == "needs_review"
    assert any(item["field"] == "DOI" for item in result["conflicts"])


def test_ambiguous_candidates_are_needs_review(conn, prepared, db_path):
    # PDR 12.1-8：多候选结论不一致 → needs_review。
    _set_fields(conn, prepared["reference_id"], raw_text=RAW_BARE, doi=None)
    result = verification_service.verify_reference(
        prepared["reference_id"],
        client=FakeClient(
            [
                candidate_like(CANDIDATE, doi=None),
                candidate_like(CANDIDATE, doi=None, authors=["Li Si"]),
            ]
        ),
        db_path=db_path,
    )
    assert result["status"] == "needs_review"


def test_status_semantics_and_no_demo_fallback(conn, prepared, db_path):
    labels = verification_service.STATUS_LABELS
    assert labels["matched"] == "匹配成功"
    assert labels["not_found"] == "未找到记录"
    assert labels["query_failed"] == "查询失败"
    assert labels["insufficient_information"] == "信息不足"
    assert labels["unverified"] == "待核验"
    assert len(set(labels.values())) == len(labels)
    assert "不存在" not in labels["not_found"]
    assert "支持" not in labels["matched"]

    assert verification_service.SOURCE_TYPES == ("live_api", "local_cache", "demo_data")
    assert "预置演示数据" in verification_service.SOURCE_TYPE_LABELS["demo_data"]

    result = verification_service.verify_reference(
        prepared["reference_id"], client=FakeClient([CANDIDATE]), db_path=db_path
    )
    assert result["source_type"] in ("live_api", "local_cache")


def test_verification_disabled_raises(conn, prepared, db_path, monkeypatch):
    monkeypatch.setattr(config, "VERIFY_ENABLED", False)
    with pytest.raises(verification_service.VerificationError):
        verification_service.verify_reference(
            prepared["reference_id"], client=FakeClient([CANDIDATE]), db_path=db_path
        )


def test_missing_reference_raises(db_path):
    with pytest.raises(verification_service.VerificationError):
        verification_service.verify_reference(9999, client=FakeClient([]), db_path=db_path)


# ---------------------------------------------------------------- DOI 判定（12.1-7）

def test_doi_conflict_is_not_offset_by_strong_authors(conn, prepared, db_path):
    # PDR 12.1-7：DOI 不同即使标题精确、作者强匹配，仍只能 needs_review。
    result = verification_service.verify_reference(
        prepared["reference_id"],
        client=FakeClient([candidate_like(CANDIDATE, doi="10.1000/other999")]),
        db_path=db_path,
    )
    assert result["status"] == "needs_review"
    assert result["status_label"] == "仅候选记录"
    assert any(item["field"] == "DOI" for item in result["conflicts"])
    stored = _reference(conn, prepared["reference_id"])
    assert stored["match_status"] == "needs_review"
    # 本地 DOI 不被静默覆盖。
    assert stored["doi"] == "10.1000/xyz123"


def test_doi_equal_with_disjoint_authors_is_inconsistent(conn, prepared, db_path):
    # PDR 12.1-3/12.1-6：DOI 相同但作者明确不同 → 作者冲突不能被抵消。
    result = verification_service.verify_reference(
        prepared["reference_id"],
        client=FakeClient([candidate_like(CANDIDATE, authors=["Li Si"])]),
        db_path=db_path,
    )
    assert result["status"] == "inconsistent"
    assert result["conflicts"][0]["field"] == "作者"
    assert _reference(conn, prepared["reference_id"])["match_status"] == "inconsistent"


def test_doi_equal_with_missing_authors_is_needs_review(conn, prepared, db_path):
    # PDR 12.1-4：作者缺失不得 matched，即使 DOI 相同。
    _set_fields(conn, prepared["reference_id"], authors=None)
    result = verification_service.verify_reference(
        prepared["reference_id"],
        client=FakeClient([candidate_like(CANDIDATE, authors=[])]),
        db_path=db_path,
    )
    assert result["status"] == "needs_review"
    assert result["status"] != "matched"
    assert _reference(conn, prepared["reference_id"])["match_status"] == "needs_review"


def test_weak_author_overlap_is_registered_risk_pending_adr019(conn, prepared, db_path):
    """登记性用例：仅姓氏重合目前仍被当作作者交集。

    ADR-019 草案要求“姓氏相同只能算 weak，不得作为 matched 的正面证据”，
    但该 ADR **尚未批准**，本轮不得修改生产规则。此用例固定当前行为，
    待 ADR-019 获批实施后，预期必须改为 needs_review。
    """

    _set_fields(conn, prepared["reference_id"], raw_text=RAW_BARE, doi=None, authors="Zhang San")
    result = verification_service.verify_reference(
        prepared["reference_id"],
        client=FakeClient([candidate_like(CANDIDATE, authors=["Zhang Wei"], doi=None)]),
        db_path=db_path,
    )
    # 当前实现：姓氏片段命中 → 视为作者交集 → matched（已知风险，非规范要求）。
    assert result["status"] == "matched"


# ---------------------------------------------------------------- 编辑后自动核验

def test_save_and_reverify_runs_single_source_after_commit(conn, prepared, db_path):
    client = FakeClient([CANDIDATE])
    outcome = reference_edit_service.save_and_reverify(
        prepared["document_id"],
        prepared["reference_id"],
        title="A Study of Citation Checking",
        authors="Zhang San",
        year=2020,
        doi="10.1000/xyz123",
        venue="Journal of Testing (Revised)",
        client=client,
        db_path=db_path,
    )

    assert outcome["verification_error"] is None
    verification = outcome["verification"]
    assert verification["status"] == "matched"
    assert verification["applied"] is True
    assert len(client.calls) == 1  # 同一次保存只触发一次
    stored = _reference(conn, prepared["reference_id"])
    assert stored["match_status"] == "matched"
    assert stored["raw_text"] == RAW
    assert stored["title"] == "A Study of Citation Checking"


def test_save_and_reverify_keeps_edit_when_network_fails(conn, prepared, db_path):
    client = FakeClient(error=IntegrationError("timeout", "请求超时", retryable=True))
    outcome = reference_edit_service.save_and_reverify(
        prepared["document_id"],
        prepared["reference_id"],
        title="A Study of Citation Checking Revised",
        client=client,
        db_path=db_path,
    )

    assert outcome["verification_error"] is None
    assert outcome["verification"]["status"] == "query_failed"
    stored = _reference(conn, prepared["reference_id"])
    # 编辑已保存；核验失败不改变编辑结果，也不伪造成功。
    assert stored["title"] == "A Study of Citation Checking Revised"
    assert stored["match_status"] == "unverified"
    assert stored["query_time"] is None
    records = _records(conn, prepared["reference_id"])
    # 失败原因如实落在 query_status（timeout），不被写成 not_found 或压平成 error。
    assert [row[3] for row in records] == ["timeout"]


def test_save_and_reverify_skips_verification_when_save_fails(conn, prepared, db_path):
    client = FakeClient([CANDIDATE])
    with pytest.raises(reference_edit_service.ReferenceEditError):
        reference_edit_service.save_and_reverify(
            prepared["document_id"],
            prepared["reference_id"],
            year=9999,
            client=client,
            db_path=db_path,
        )
    assert client.calls == []
    assert _reference(conn, prepared["reference_id"])["year"] == 2020


def test_save_and_reverify_skips_verification_on_stale_lock(conn, prepared, db_path):
    client = FakeClient([CANDIDATE])
    with pytest.raises(reference_edit_service.ReferenceStateStaleError):
        reference_edit_service.save_and_reverify(
            prepared["document_id"],
            prepared["reference_id"],
            title="Changed",
            client=client,
            expected_updated_at="1999-01-01T00:00:00.000Z",
            db_path=db_path,
        )
    assert client.calls == []
    assert _reference(conn, prepared["reference_id"])["title"] == "A Study of Citation Checking"


def test_save_and_reverify_insufficient_information_stays_unverified(conn, seed, db_path):
    ids = seed()
    outcome = reference_edit_service.save_and_reverify(
        ids["document_id"],
        ids["reference_id"],
        title="短标题",
        doi=None,
        client=FakeClient([CANDIDATE]),
        db_path=db_path,
    )
    assert outcome["verification"]["status"] == "insufficient_information"
    stored = _reference(conn, ids["reference_id"])
    assert stored["match_status"] == "unverified"
    assert _records(conn, ids["reference_id"]) == []


class _EditingDuringLookupClient(FakeClient):
    """模拟“核验请求在途时用户又保存了一次”。"""

    def __init__(self, candidates, *, document_id, reference_id, db_path):
        super().__init__(candidates)
        self.document_id = document_id
        self.reference_id = reference_id
        self.db_path = db_path

    def lookup(self, query):
        reference_edit_service.save_reference_fields(
            self.document_id,
            self.reference_id,
            title="Changed During Verification",
            db_path=self.db_path,
        )
        return super().lookup(query)


class _InterruptingClient(FakeClient):
    """模拟核验过程中断（KeyboardInterrupt 不应被吞掉）。"""

    def lookup(self, query):
        raise KeyboardInterrupt()


def test_interrupted_verification_keeps_edit_and_stays_unverified(conn, prepared, db_path):
    client = _InterruptingClient([CANDIDATE])
    with pytest.raises(KeyboardInterrupt):
        reference_edit_service.save_and_reverify(
            prepared["document_id"],
            prepared["reference_id"],
            title="A Study of Citation Checking Revised",
            authors="Zhang San",
            year=2020,
            doi="10.1000/xyz123",
            venue="Journal of Testing",
            client=client,
            db_path=db_path,
        )
    stored = _reference(conn, prepared["reference_id"])
    # 编辑已提交；中断不产生虚假结论。
    assert stored["title"] == "A Study of Citation Checking Revised"
    assert stored["match_status"] == "unverified"
    assert stored["query_time"] is None
    assert _records(conn, prepared["reference_id"]) == []


def test_late_verification_result_is_discarded(conn, prepared, db_path):
    # 迟到响应：核验发起后内容被编辑，旧结果不得写入当前状态。
    client = _EditingDuringLookupClient(
        [CANDIDATE],
        document_id=prepared["document_id"],
        reference_id=prepared["reference_id"],
        db_path=db_path,
    )
    outcome = reference_edit_service.save_and_reverify(
        prepared["document_id"],
        prepared["reference_id"],
        title="First Change",
        client=client,
        db_path=db_path,
    )

    verification = outcome["verification"]
    assert verification["applied"] is False
    assert verification["status"] is None
    assert "未写入" in verification["status_label"]
    stored = _reference(conn, prepared["reference_id"])
    assert stored["match_status"] == "unverified"
    assert stored["title"] == "Changed During Verification"
    assert stored["query_time"] is None


# ---------------------------------------------------------------- 自动重跑失败场景（P0 补测）


def test_transaction_failure_skips_verification_and_preserves_previous_state(
    conn, prepared, db_path, monkeypatch
):
    """事务内失败：必须回滚、不发起核验、不破坏已有有效结论。"""

    verification_service.verify_reference(
        prepared["reference_id"], client=FakeClient([CANDIDATE]), db_path=db_path
    )
    before = _reference(conn, prepared["reference_id"])
    assert before["match_status"] == "matched"

    def _boom(*args, **kwargs):
        raise RuntimeError("sync failure")

    monkeypatch.setattr(sync_service, "recompute_reference_list_sync", _boom)
    client = FakeClient([CANDIDATE])

    with pytest.raises(RuntimeError, match="sync failure"):
        reference_edit_service.save_and_reverify(
            prepared["document_id"],
            prepared["reference_id"],
            title="Should Be Rolled Back",
            client=client,
            db_path=db_path,
        )

    assert client.calls == []
    after = _reference(conn, prepared["reference_id"])
    assert after == before


def test_verification_persist_failure_keeps_unverified_and_reports(
    conn, prepared, db_path, monkeypatch
):
    """HTTP 成功但结果写库失败：不得出现假成功，须保留可读错误。"""

    def _boom(*args, **kwargs):
        raise sqlite3.OperationalError("disk I/O error")

    monkeypatch.setattr(verification_repo, "insert_record", _boom)
    outcome = reference_edit_service.save_and_reverify(
        prepared["document_id"],
        prepared["reference_id"],
        title="Persist Failure",
        client=FakeClient([CANDIDATE]),
        db_path=db_path,
    )

    assert outcome["verification"] is None
    assert "disk I/O error" in (outcome["verification_error"] or "")
    stored = _reference(conn, prepared["reference_id"])
    assert stored["title"] == "Persist Failure"  # 编辑本身已提交
    assert stored["match_status"] == "unverified"
    assert stored["query_time"] is None
    assert _records(conn, prepared["reference_id"]) == []


def test_save_and_reverify_uses_cache_only_after_live_failure(conn, prepared, db_path):
    """缓存回退：实时失败才回退，来源与时间可追溯，不冒充实时。"""

    first = reference_edit_service.save_and_reverify(
        prepared["document_id"],
        prepared["reference_id"],
        venue="Journal A",
        client=FakeClient([CANDIDATE]),
        db_path=db_path,
    )
    assert first["verification"]["status"] == "matched"
    assert first["verification"]["source_type"] == "live_api"
    original_query_time = first["verification"]["query_time"]

    second = reference_edit_service.save_and_reverify(
        prepared["document_id"],
        prepared["reference_id"],
        venue="Journal B",
        client=FakeClient(error=IntegrationError("network_error", "断网")),
        db_path=db_path,
    )
    fallback = second["verification"]
    assert fallback["cached"] is True
    assert fallback["source_type"] == "local_cache"
    assert fallback["query_time"] == original_query_time
    assert fallback["fallback_reason"] == "断网"
    assert fallback["status"] == "matched"

    stored = _reference(conn, prepared["reference_id"])
    stored_venue = conn.execute(
        'SELECT venue FROM "references" WHERE id = ?', (prepared["reference_id"],)
    ).fetchone()[0]
    assert stored_venue == "Journal B"
    assert stored["source_type"] == "local_cache"
    assert stored["query_time"] == original_query_time
    records = _records(conn, prepared["reference_id"])
    assert [row[1] for row in records] == ["live_api", "live_api", "local_cache"]
    assert [row[3] for row in records] == ["success", "error", "success"]
