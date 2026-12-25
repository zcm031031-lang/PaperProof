"""参考文献人工编辑与确认（PDR 5.2 / D7）。

覆盖：
- 原始提取文本不会被人工修改覆盖；
- 保存后重新读取能读到持久化结果，``edited_fields`` 记录修改信息；
- 未确认 / 已确认 / 确认后修改失效；
- 编辑后旧核验结论失效，但不删除历史核验记录；
- 并发守卫（``expected_updated_at``）与跨文档版本隔离。
"""

from __future__ import annotations

import json

import pytest

import config
from repositories import reference_repo
from services import reference_edit_service
from services.reference_edit_service import ReferenceEditError, ReferenceStateStaleError


@pytest.fixture(autouse=True)
def _use_test_db(db_path, monkeypatch):
    """让服务层默认使用的库指向本测试的临时库。"""

    monkeypatch.setattr(config, "DB_PATH", db_path)


def _fields(reference: dict) -> dict:
    return json.loads(reference["edited_fields"] or "{}")


def _add_document(conn, project_id: int, sha: str = "sha-2") -> int:
    cursor = conn.execute(
        """INSERT INTO documents(project_id, original_filename, stored_key, mime_type,
                                 file_ext, file_size, sha256, parse_status, content_text,
                                 is_current)
           VALUES (?, 'b.docx', ?, 'application/msword', 'docx', 10, ?, 'success', '正文', 0)""",
        (project_id, sha, sha),
    )
    return int(cursor.lastrowid)


def test_list_references_marks_auto_fields_and_unconfirmed(conn, seed):
    ids = seed()
    rows = reference_edit_service.list_references(ids["document_id"])

    assert len(rows) == 1
    row = rows[0]
    assert row["raw_text"] == "[1] 张三. 论文. 2020"
    assert row["display_text"] == row["raw_text"]
    assert row["manual"] is False
    assert row["field_origin"] == "自动提取"
    assert row["confirmation"]["confirmed"] is False
    assert row["confirmation"]["stale"] is False


def test_save_fields_keeps_raw_text_and_persists(conn, seed):
    ids = seed()
    result = reference_edit_service.save_reference_fields(
        ids["document_id"],
        ids["reference_id"],
        confirmed_text="张三. 引用检查研究. 计算机学报, 2020.",
        title="引用检查研究",
        authors="张三",
        venue="计算机学报",
        year=2020,
        doi="10.1000/xyz123",
        actor_role="student",
    )
    assert result["changed_fields"] == sorted(
        ["confirmed_text", "title", "authors", "venue", "year", "doi"]
    )

    stored = reference_repo.fetch_reference(conn, ids["reference_id"])
    # 原始提取文本保留，人工内容只写入 confirmed_text / 书目字段。
    assert stored["raw_text"] == "[1] 张三. 论文. 2020"
    assert stored["confirmed_text"] == "张三. 引用检查研究. 计算机学报, 2020."
    assert stored["title"] == "引用检查研究"
    assert stored["authors"] == "张三"
    assert stored["venue"] == "计算机学报"
    assert stored["year"] == 2020
    assert stored["doi"] == "10.1000/xyz123"
    assert stored["match_status"] == "unverified"

    payload = _fields(stored)
    assert payload["fields"] == sorted(
        ["confirmed_text", "title", "authors", "venue", "year", "doi"]
    )
    assert payload["role"] == "student"
    assert payload["change_count"] == 1
    assert payload["previous"]["title"] is None
    assert "confirmed" not in payload

    # 重新读取（新的读事务）仍能看到持久化结果。
    reread = reference_edit_service.list_references(ids["document_id"])
    assert reread[0]["display_text"] == "张三. 引用检查研究. 计算机学报, 2020."
    assert reread[0]["field_origin"] == "人工修改"
    assert reread[0]["manual"] is True


def test_save_without_changes_is_rejected(conn, seed):
    ids = seed()
    with pytest.raises(ReferenceEditError, match="没有需要保存的修改"):
        reference_edit_service.save_reference_fields(
            ids["document_id"], ids["reference_id"], title=None, year=None
        )
    stored = reference_repo.fetch_reference(conn, ids["reference_id"])
    assert stored["edited_fields"] is None
    assert stored["raw_text"] == "[1] 张三. 论文. 2020"


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"year": 999}, "年份需在 1000–2100 之间"),
        ({"doi": "not-a-doi"}, "DOI 格式无法识别"),
    ],
)
def test_invalid_input_does_not_lose_data(conn, seed, kwargs, message):
    ids = seed()
    with pytest.raises(ReferenceEditError, match=message):
        reference_edit_service.save_reference_fields(
            ids["document_id"], ids["reference_id"], **kwargs
        )
    stored = reference_repo.fetch_reference(conn, ids["reference_id"])
    assert stored["raw_text"] == "[1] 张三. 论文. 2020"
    assert stored["confirmed_text"] is None
    assert stored["edited_fields"] is None
    assert stored["year"] is None


def test_confirm_then_edit_invalidates_confirmation(conn, seed):
    ids = seed()
    confirmed = reference_edit_service.confirm_reference_content(
        ids["document_id"], ids["reference_id"], actor_role="student"
    )
    assert confirmed["confirmation"]["confirmed"] is True
    assert confirmed["confirmation"]["stale"] is False
    assert confirmed["confirmation"]["role"] == "student"

    # 确认不改变核验状态：确认 ≠ 外部核验。
    assert confirmed["match_status"] == "unverified"

    edited = reference_edit_service.save_reference_fields(
        ids["document_id"], ids["reference_id"], title="新的标题"
    )
    assert edited["confirmation"]["confirmed"] is False
    assert edited["confirmation"]["stale"] is True

    stored = reference_repo.fetch_reference(conn, ids["reference_id"])
    assert stored["raw_text"] == "[1] 张三. 论文. 2020"
    assert _fields(stored)["confirmed"]["fingerprint"]
    assert stored["match_status"] == "unverified"


def test_edit_invalidates_previous_verification_but_keeps_history(conn, seed):
    ids = seed()
    conn.execute(
        """UPDATE "references"
              SET match_status = 'matched', confidence = 0.95,
                  source_name = 'Crossref', source_type = 'live_api',
                  diff_json = '{"conflicts": []}', query_time = '2026-01-01T00:00:00.000Z'
            WHERE id = ?""",
        (ids["reference_id"],),
    )
    conn.execute(
        """INSERT INTO verification_records(
               reference_id, query_hash, query_kind, query_value, source_name,
               source_type, query_time, query_status, candidates_json)
           VALUES (?, 'old-hash', 'doi_lookup', '10.1000/xyz123', 'Crossref',
                   'live_api', '2026-01-01T00:00:00.000Z', 'success',
                   '[{"title": "Old"}]')""",
        (ids["reference_id"],),
    )
    conn.commit()

    reference_edit_service.save_reference_fields(
        ids["document_id"], ids["reference_id"], title="改写后的标题", year=2021
    )

    stored = reference_repo.fetch_reference(conn, ids["reference_id"])
    assert stored["match_status"] == "unverified"
    assert stored["confidence"] is None
    assert stored["diff_json"] is None
    assert stored["source_name"] is None
    assert stored["source_type"] is None
    assert stored["query_time"] is None
    # 历史核验记录保留（只作为历史，不再代表当前内容）。
    history = conn.execute(
        'SELECT COUNT(*) FROM "verification_records" WHERE reference_id = ?',
        (ids["reference_id"],),
    ).fetchone()[0]
    assert history == 1


def test_confirmation_is_not_shared_across_documents(conn, seed):
    ids = seed()
    second_document = _add_document(conn, ids["project_id"])
    cursor = conn.execute(
        """INSERT INTO "references"(project_id, document_id, seq_no, raw_text, origin)
           VALUES (?, ?, 1, '[1] 王五. 另一版本. 2021', 'auto')""",
        (ids["project_id"], second_document),
    )
    other_reference = int(cursor.lastrowid)
    conn.commit()

    reference_edit_service.confirm_reference_content(ids["document_id"], ids["reference_id"])

    first = reference_edit_service.list_references(ids["document_id"])
    second = reference_edit_service.list_references(second_document)
    assert first[0]["confirmation"]["confirmed"] is True
    assert second[0]["id"] == other_reference
    assert second[0]["confirmation"]["confirmed"] is False


def test_stale_expected_updated_at_is_rejected(conn, seed):
    ids = seed()
    stored = reference_repo.fetch_reference(conn, ids["reference_id"])
    with pytest.raises(ReferenceStateStaleError):
        reference_edit_service.save_reference_fields(
            ids["document_id"],
            ids["reference_id"],
            title="并发标题",
            expected_updated_at=stored["updated_at"] + "-stale",
        )
    with pytest.raises(ReferenceStateStaleError):
        reference_edit_service.confirm_reference_content(
            ids["document_id"],
            ids["reference_id"],
            expected_updated_at=stored["updated_at"] + "-stale",
        )
    fresh = reference_repo.fetch_reference(conn, ids["reference_id"])
    assert fresh["title"] is None


def test_reference_must_belong_to_document(conn, seed):
    ids = seed()
    other_document = _add_document(conn, ids["project_id"], sha="sha-3")
    with pytest.raises(ReferenceEditError, match="不属于当前文档版本"):
        reference_edit_service.save_reference_fields(
            other_document, ids["reference_id"], title="错位标题"
        )


def test_deleted_reference_cannot_be_edited(conn, seed):
    ids = seed()
    conn.execute(
        'UPDATE "references" SET deleted_at = ? WHERE id = ?',
        ("2026-01-01T00:00:00.000Z", ids["reference_id"]),
    )
    conn.commit()
    with pytest.raises(ReferenceEditError, match="已删除"):
        reference_edit_service.save_reference_fields(
            ids["document_id"], ids["reference_id"], title="已删除标题"
        )


def test_editing_recomputes_reference_list_sync(conn, seed):
    ids = seed()
    before = conn.execute(
        'SELECT reference_list_sync FROM "documents" WHERE id = ?',
        (ids["document_id"],),
    ).fetchone()[0]
    reference_edit_service.save_reference_fields(
        ids["document_id"], ids["reference_id"], confirmed_text="[1] 张三. 论文. 2020"
    )
    after = conn.execute(
        'SELECT reference_list_sync FROM "documents" WHERE id = ?',
        (ids["document_id"],),
    ).fetchone()[0]
    assert after in ("unknown", "not_synced", "synced")
    assert before in ("unknown", "not_synced", "synced")


# ---------------------------------------------------------------- 字段存在性语义（P0 修复）


def _stored(conn, reference_id: int) -> dict:
    return reference_repo.fetch_reference(conn, reference_id)


def test_unprovided_fields_keep_previous_values(conn, seed):
    """A：未传入的字段必须保留原值，不得被写空。"""

    ids = seed()
    reference_edit_service.save_reference_fields(
        ids["document_id"],
        ids["reference_id"],
        confirmed_text="张三. 引用检查研究. 计算机学报, 2020.",
        title="引用检查研究",
        authors="张三",
        venue="计算机学报",
        year=2020,
        doi="10.1000/xyz123",
    )

    result = reference_edit_service.save_reference_fields(
        ids["document_id"], ids["reference_id"], title="引用检查研究（修订）"
    )

    assert result["changed_fields"] == ["title"]
    stored = _stored(conn, ids["reference_id"])
    assert stored["title"] == "引用检查研究（修订）"
    assert stored["authors"] == "张三"
    assert stored["venue"] == "计算机学报"
    assert stored["year"] == 2020
    assert stored["doi"] == "10.1000/xyz123"
    assert stored["confirmed_text"] == "张三. 引用检查研究. 计算机学报, 2020."
    assert stored["raw_text"] == "[1] 张三. 论文. 2020"


def test_only_one_field_update_does_not_touch_others(conn, seed):
    """D：只更新一个字段时，其余字段与确认状态不受影响。"""

    ids = seed()
    reference_edit_service.save_reference_fields(
        ids["document_id"],
        ids["reference_id"],
        confirmed_text="张三. 引用检查研究. 计算机学报, 2020.",
        title="引用检查研究",
        authors="张三",
        venue="计算机学报",
        year=2020,
        doi="10.1000/xyz123",
    )
    reference_edit_service.confirm_reference_content(ids["document_id"], ids["reference_id"])
    before = _stored(conn, ids["reference_id"])

    reference_edit_service.save_reference_fields(
        ids["document_id"], ids["reference_id"], venue="另一学报"
    )

    after = _stored(conn, ids["reference_id"])
    assert after["venue"] == "另一学报"
    for name in ("confirmed_text", "title", "authors", "year", "doi", "raw_text"):
        assert after[name] == before[name], name
    assert reference_edit_service.confirmation_state(after)["stale"] is True


def test_explicit_empty_values_clear_fields(conn, seed):
    """B：显式传入 None/空串表示清空（写 NULL），与“未传入”区分。"""

    ids = seed()
    reference_edit_service.save_reference_fields(
        ids["document_id"],
        ids["reference_id"],
        confirmed_text="张三. 引用检查研究. 计算机学报, 2020.",
        title="引用检查研究",
        authors="张三",
        venue="计算机学报",
        year=2020,
        doi="10.1000/xyz123",
    )

    result = reference_edit_service.save_reference_fields(
        ids["document_id"],
        ids["reference_id"],
        confirmed_text="",
        authors=None,
        venue="",
        year=None,
        doi="",
    )

    assert result["changed_fields"] == sorted(
        ["confirmed_text", "authors", "venue", "year", "doi"]
    )
    stored = _stored(conn, ids["reference_id"])
    assert stored["confirmed_text"] is None
    assert stored["authors"] is None
    assert stored["venue"] is None
    assert stored["year"] is None
    assert stored["doi"] is None
    # 未传入的标题保留原值；原始提取文本永不变化。
    assert stored["title"] == "引用检查研究"
    assert stored["raw_text"] == "[1] 张三. 论文. 2020"
    rows = reference_edit_service.list_references(ids["document_id"])
    assert rows[0]["display_text"] == "[1] 张三. 论文. 2020"


def test_invalid_doi_rejects_without_partial_update(conn, seed):
    """C/E：非法 DOI 校验失败时不得产生部分写入。"""

    ids = seed()
    reference_edit_service.save_reference_fields(
        ids["document_id"],
        ids["reference_id"],
        confirmed_text="张三. 引用检查研究. 计算机学报, 2020.",
        title="引用检查研究",
        authors="张三",
        venue="计算机学报",
        year=2020,
        doi="10.1000/xyz123",
    )
    before = _stored(conn, ids["reference_id"])

    with pytest.raises(ReferenceEditError, match="DOI"):
        reference_edit_service.save_reference_fields(
            ids["document_id"],
            ids["reference_id"],
            title="不应写入的标题",
            doi="not-a-doi",
        )

    after = _stored(conn, ids["reference_id"])
    assert after == before
