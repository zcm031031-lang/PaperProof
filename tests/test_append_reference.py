"""末尾追加快路径（PDR 9.2 / TEST_PLAN 6-1～6-5、SY3、SY4）测试。"""

from __future__ import annotations

import json

import pytest

from services import paper_service, project_service, reference_service


def _setup(db_path, upload_dir, make_docx, entries):
    project_id = project_service.create_project("追加测试论文", db_path=db_path)
    paragraphs = [("追加测试论文", None), ("参考文献", "Heading 1")]
    paragraphs.extend((entry, None) for entry in entries)
    result = paper_service.ingest_docx(
        project_id, "论文.docx", make_docx(paragraphs), db_path=db_path
    )
    return project_id, result


def _sync_row(conn, document_id):
    return conn.execute(
        """SELECT citation_sync, citation_sync_operation_id, reference_list_sync,
                  reference_list_sync_checked_at, reference_list_sync_detail_json,
                  updated_at
           FROM documents WHERE id = ?""",
        (document_id,),
    ).fetchone()


def test_append_assigns_max_plus_one_and_keeps_existing_numbers(
    db_path, upload_dir, make_docx, conn
):
    _, ingest = _setup(
        db_path, upload_dir, make_docx, ["[1] 张三. 论文 A. 2020.", "[2] 李四. 论文 B. 2021."]
    )
    document_id = ingest["document_id"]
    conn.execute(
        "UPDATE documents SET citation_sync = 'synced' WHERE id = ?", (document_id,)
    )
    before_map = dict(
        conn.execute(
            'SELECT id, seq_no FROM "references" WHERE document_id = ? AND deleted_at IS NULL',
            (document_id,),
        ).fetchall()
    )
    before_sync = _sync_row(conn, document_id)

    result = reference_service.append_reference(
        document_id,
        {"raw_text": "王五. 论文 C. 2022."},
        "student",
        db_path=db_path,
        expected_document_updated_at=before_sync[5],
        expected_seq_map=before_map,
    )

    assert result["seq_no"] == 3
    after_map = dict(
        conn.execute(
            'SELECT id, seq_no FROM "references" WHERE document_id = ? AND deleted_at IS NULL',
            (document_id,),
        ).fetchall()
    )
    assert {key: after_map[key] for key in before_map} == before_map
    assert after_map[result["reference_id"]] == 3

    audit = conn.execute(
        """SELECT old_seq, new_seq, reason, actor_role FROM reference_number_changes
           WHERE reference_id = ?""",
        (result["reference_id"],),
    ).fetchall()
    assert audit == [(None, 3, "append", "student")]

    after_sync = _sync_row(conn, document_id)
    assert after_sync[0] == "synced"  # citation_sync 保持原值
    assert after_sync[1] == before_sync[1]
    assert after_sync[2] == "not_synced"  # DOCX 章节没有新增条目
    detail = json.loads(after_sync[4])
    assert detail["category_counts"]["system_only"] == 1
    assert any(item["category"] == "system_only" for item in detail["differences"])

    assert conn.execute(
        "SELECT COUNT(*) FROM renumber_guard WHERE document_id = ?", (document_id,)
    ).fetchone()[0] == 0


def test_two_sequential_appends_get_m_plus_one_and_m_plus_two(
    db_path, upload_dir, make_docx, conn
):
    _, ingest = _setup(db_path, upload_dir, make_docx, ["[1] 张三. 论文 A. 2020."])
    document_id = ingest["document_id"]

    first = reference_service.append_reference(
        document_id, {"raw_text": "李四. 论文 B."}, "student", db_path=db_path
    )
    second = reference_service.append_reference(
        document_id, {"raw_text": "王五. 论文 C."}, "student", db_path=db_path
    )

    assert (first["seq_no"], second["seq_no"]) == (2, 3)
    assert conn.execute(
        """SELECT COUNT(*), MAX(seq_no), COUNT(DISTINCT seq_no) FROM "references"
           WHERE document_id = ? AND deleted_at IS NULL""",
        (document_id,),
    ).fetchone() == (3, 3, 3)


def test_append_rejects_non_contiguous_existing_numbers(
    db_path, upload_dir, make_docx, conn
):
    _, ingest = _setup(
        db_path, upload_dir, make_docx, ["[1] 张三. 论文 A.", "[2] 李四. 论文 B."]
    )
    document_id = ingest["document_id"]
    conn.execute(
        'UPDATE "references" SET seq_no = 7 WHERE document_id = ? AND seq_no = 2',
        (document_id,),
    )
    before_count = conn.execute(
        'SELECT COUNT(*) FROM "references" WHERE document_id = ?', (document_id,)
    ).fetchone()[0]

    with pytest.raises(reference_service.ReferenceListRequiresRepair):
        reference_service.append_reference(
            document_id, {"raw_text": "王五. 论文 C."}, "student", db_path=db_path
        )

    assert conn.execute(
        'SELECT COUNT(*) FROM "references" WHERE document_id = ?', (document_id,)
    ).fetchone()[0] == before_count
    assert conn.execute(
        "SELECT COUNT(*) FROM reference_number_changes WHERE reason = 'append'"
    ).fetchone()[0] == 0


def test_append_aborts_on_stale_seq_map(db_path, upload_dir, make_docx, conn):
    _, ingest = _setup(
        db_path, upload_dir, make_docx, ["[1] 张三. 论文 A.", "[2] 李四. 论文 B."]
    )
    document_id = ingest["document_id"]
    stale_map = {
        row[0]: row[1]
        for row in conn.execute(
            'SELECT id, seq_no FROM "references" WHERE document_id = ?', (document_id,)
        )
    }
    stale_map[next(iter(stale_map))] = 99

    with pytest.raises(reference_service.StaleReferenceStateError):
        reference_service.append_reference(
            document_id,
            {"raw_text": "王五. 论文 C."},
            "student",
            db_path=db_path,
            expected_seq_map=stale_map,
        )

    assert conn.execute(
        'SELECT COUNT(*) FROM "references" WHERE document_id = ?', (document_id,)
    ).fetchone()[0] == 2


def test_append_aborts_on_stale_document_version(db_path, upload_dir, make_docx, conn):
    _, ingest = _setup(db_path, upload_dir, make_docx, ["[1] 张三. 论文 A."])
    document_id = ingest["document_id"]

    with pytest.raises(reference_service.StaleReferenceStateError):
        reference_service.append_reference(
            document_id,
            {"raw_text": "李四. 论文 B."},
            "student",
            db_path=db_path,
            expected_document_updated_at="1999-01-01T00:00:00.000Z",
        )

    assert conn.execute(
        'SELECT COUNT(*) FROM "references" WHERE document_id = ?', (document_id,)
    ).fetchone()[0] == 1


def test_append_rejects_when_guard_residue_exists(
    db_path, upload_dir, make_docx, conn
):
    _, ingest = _setup(db_path, upload_dir, make_docx, ["[1] 张三. 论文 A."])
    document_id = ingest["document_id"]
    conn.execute(
        "INSERT INTO renumber_guard(document_id, operation_id, token) VALUES (?, 'stale', ?)",
        (document_id, "g" * 32),
    )

    with pytest.raises(reference_service.RenumberGuardConflict):
        reference_service.append_reference(
            document_id, {"raw_text": "李四. 论文 B."}, "student", db_path=db_path
        )

    assert conn.execute(
        "SELECT COUNT(*) FROM renumber_guard WHERE document_id = ?", (document_id,)
    ).fetchone()[0] == 1
    assert conn.execute(
        'SELECT COUNT(*) FROM "references" WHERE document_id = ?', (document_id,)
    ).fetchone()[0] == 1


def test_append_into_empty_list_starts_at_one(db_path, upload_dir, make_docx, conn):
    project_id = project_service.create_project("空列表论文", db_path=db_path)
    ingest = paper_service.ingest_docx(
        project_id,
        "无章节.docx",
        make_docx([("标题", None), ("正文", None)]),
        db_path=db_path,
    )
    assert ingest["reference_list_sync"] == "unknown"

    before_citation = conn.execute(
        "SELECT citation_sync FROM documents WHERE id = ?", (ingest["document_id"],)
    ).fetchone()[0]

    result = reference_service.append_reference(
        ingest["document_id"], {"raw_text": "张三. 论文 A."}, "student", db_path=db_path
    )

    assert result["seq_no"] == 1
    assert result["reference_list_sync"] == "unknown"
    after_citation = conn.execute(
        "SELECT citation_sync FROM documents WHERE id = ?", (ingest["document_id"],)
    ).fetchone()[0]
    assert after_citation == before_citation == "synced"
    detail = json.loads(
        conn.execute(
            "SELECT citation_sync_detail_json FROM documents WHERE id = ?",
            (ingest["document_id"],),
        ).fetchone()[0]
    )
    assert detail["reason_code"] == "status_preserved_after_append"
