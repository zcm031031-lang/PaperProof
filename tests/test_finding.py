"""Finding 生成 / 身份 / 幂等 / 版本独立（0.4 Phase 1）。"""

from __future__ import annotations

import pytest

from services import finding_service

DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def _new_project(conn) -> int:
    return conn.execute("INSERT INTO projects(title, is_demo) VALUES ('测试', 1)").lastrowid


def _new_document(conn, project_id: int, stored_key: str) -> int:
    # 模拟「新文档版本」：先将旧主文档降级，再插入新主文档（is_current 默认 1）。
    conn.execute(
        """UPDATE documents SET is_current = 0
           WHERE project_id = ? AND role = 'main' AND is_current = 1""",
        (project_id,),
    )
    return conn.execute(
        """INSERT INTO documents(project_id, original_filename, stored_key, mime_type,
                                 file_ext, file_size, sha256, parse_status, content_text)
           VALUES (?, 'a.docx', ?, ?, 'docx', 10, ?, 'success', '正文')""",
        (project_id, stored_key, DOCX_MIME, f"sha-{stored_key}"),
    ).lastrowid


def _create(project_id: int, document_id: int, db_path, **overrides) -> dict:
    args = dict(
        project_id=project_id,
        document_id=document_id,
        finding_type="citation_structure",
        signal_type="dangling_citation",
        paragraph_index=3,
        quote="原文证据",
        trigger_reason="编号不在有效集合",
    )
    args.update(overrides)
    return finding_service.create_finding(db_path=db_path, **args)


# ---------------------------------------------------------------- 单元：quote 归一化与 hash


def test_normalize_quote_collapses_whitespace_and_linebreaks():
    assert finding_service.normalize_quote("a\r\n b\t c") == "a b c"
    assert finding_service.normalize_quote("  leading and trailing  ") == "leading and trailing"


def test_quote_hash_is_deterministic_and_stable():
    h1 = finding_service.compute_quote_hash("a  b")
    h2 = finding_service.compute_quote_hash("a b")
    h3 = finding_service.compute_quote_hash("a\tb")
    assert h1 == h2 == h3
    assert h1.startswith("sha256:")


def test_quote_hash_is_case_sensitive():
    assert finding_service.compute_quote_hash("Abc") != finding_service.compute_quote_hash("abc")


# ---------------------------------------------------------------- 生成 / 幂等 / 版本独立


def test_create_finding_returns_new(conn, db_path):
    pid = _new_project(conn)
    did = _new_document(conn, pid, "k1")
    result = _create(pid, did, db_path)
    assert result["created"] is True
    assert result["finding"]["status"] == "open"
    assert result["finding"]["quote_hash"] == finding_service.compute_quote_hash("原文证据")
    assert conn.execute("SELECT COUNT(*) FROM findings").fetchone()[0] == 1


def test_create_finding_idempotent_same_version(conn, db_path):
    pid = _new_project(conn)
    did = _new_document(conn, pid, "k1")
    first = _create(pid, did, db_path)
    second = _create(pid, did, db_path)
    assert first["created"] is True
    assert second["created"] is False
    assert first["finding"]["id"] == second["finding"]["id"]
    assert conn.execute("SELECT COUNT(*) FROM findings").fetchone()[0] == 1


def test_create_finding_cross_document_independent(conn, db_path):
    pid = _new_project(conn)
    doc1 = _new_document(conn, pid, "k1")
    doc2 = _new_document(conn, pid, "k2")
    r1 = _create(pid, doc1, db_path)
    r2 = _create(pid, doc2, db_path)
    assert r1["created"] is True and r2["created"] is True
    assert r1["finding"]["id"] != r2["finding"]["id"]
    count = conn.execute(
        "SELECT COUNT(*) FROM findings WHERE project_id = ?", (pid,)
    ).fetchone()[0]
    assert count == 2


def test_list_findings_filtered_by_document(conn, db_path):
    pid = _new_project(conn)
    doc1 = _new_document(conn, pid, "k1")
    doc2 = _new_document(conn, pid, "k2")
    _create(pid, doc1, db_path)
    _create(pid, doc2, db_path)
    assert len(finding_service.list_findings(pid, doc1, db_path=db_path)) == 1
    assert len(finding_service.list_findings(pid, db_path=db_path)) == 2


def test_get_finding_returns_none_for_missing(db_path):
    assert finding_service.get_finding(999999, db_path=db_path) is None


# ---------------------------------------------------------------- 校验与边界


def test_create_finding_rejects_project_mismatch(conn, db_path):
    pid = _new_project(conn)
    other = _new_project(conn)
    did = _new_document(conn, pid, "k1")
    with pytest.raises(finding_service.ProjectMismatchError):
        _create(other, did, db_path)


def test_create_finding_rejects_invalid_enums(conn, db_path):
    pid = _new_project(conn)
    did = _new_document(conn, pid, "k1")
    with pytest.raises(finding_service.FindingError):
        _create(pid, did, db_path, signal_type="bogus")
    with pytest.raises(finding_service.FindingError):
        _create(pid, did, db_path, finding_type="bogus")
    with pytest.raises(finding_service.FindingError):
        _create(pid, did, db_path, detection_source="bogus")


def test_create_finding_rejects_empty_quote(conn, db_path):
    pid = _new_project(conn)
    did = _new_document(conn, pid, "k1")
    with pytest.raises(finding_service.FindingError):
        _create(pid, did, db_path, quote="   ")


def test_create_finding_rejects_missing_document(db_path):
    with pytest.raises(finding_service.DocumentNotFoundError):
        finding_service.create_finding(
            db_path=db_path,
            project_id=1,
            document_id=999999,
            finding_type="citation_structure",
            signal_type="dangling_citation",
            paragraph_index=1,
            quote="q",
            trigger_reason="t",
        )
