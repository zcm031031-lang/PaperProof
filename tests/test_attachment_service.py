"""附件服务测试（0.4 Phase 2C）：校验、落盘、关联、路径安全、孤立文件清理。"""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

import pytest

import config
from services import attachment_service, review_service


def _png() -> bytes:
    return b"\x89PNG\r\n\x1a\n" + b"\x00" * 32


def _pdf() -> bytes:
    return b"%PDF-1.7\n1 0 obj\n<<>>\nendobj\ntrailer\n%%EOF\n"


def _zip_with(folder: str) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr(f"{folder}document.xml", "<x/>")
    return buffer.getvalue()


@pytest.fixture()
def attachments_dir(tmp_path: Path, monkeypatch) -> Path:
    directory = tmp_path / "attachments"
    directory.mkdir()
    monkeypatch.setattr(config, "ATTACHMENTS_DIR", directory)
    return directory


def _files(directory: Path) -> list[Path]:
    return [path for path in directory.rglob("*") if path.is_file()]


def _seed_submission(seed, db_path) -> dict[str, int]:
    ids = seed(with_finding=True)
    outcome = review_service.append_student_submission(
        finding_id=ids["finding_id"], statement="已补充数据来源", db_path=db_path
    )
    return {**ids, "review_id": outcome["review"]["id"]}


# ---------------------------------------------------------------- 校验


@pytest.mark.parametrize(
    ("name", "payload"),
    [
        ("a.pdf", _pdf()),
        ("a.png", _png()),
        ("a.docx", _zip_with("word/")),
        ("a.xlsx", _zip_with("xl/")),
        ("a.csv", b"a,b\n1,2\n"),
        ("a.JPG", b"\xff\xd8\xff" + b"\x00" * 16),
    ],
)
def test_validate_accepts_allowed_types(name, payload):
    meta = attachment_service.validate_attachment(name, payload)
    assert meta["file_ext"] == Path(name).suffix.lstrip(".").lower()
    assert meta["file_size"] == len(payload)
    assert len(meta["sha256"]) == 64
    assert meta["mime_type"]


def test_validate_rejects_unsupported_extension():
    with pytest.raises(attachment_service.AttachmentError):
        attachment_service.validate_attachment("run.exe", b"MZ\x90\x00")


def test_validate_rejects_magic_mismatch():
    with pytest.raises(attachment_service.AttachmentError):
        attachment_service.validate_attachment("fake.pdf", _png())


def test_validate_rejects_oversized(monkeypatch):
    monkeypatch.setattr(config, "MAX_ATTACHMENT_BYTES", 10)
    with pytest.raises(attachment_service.AttachmentError):
        attachment_service.validate_attachment("a.pdf", _pdf())


def test_validate_rejects_empty():
    with pytest.raises(attachment_service.AttachmentError):
        attachment_service.validate_attachment("a.pdf", b"")


def test_docx_requires_word_container():
    with pytest.raises(attachment_service.AttachmentError):
        attachment_service.validate_attachment("a.docx", _zip_with("xl/"))


# ---------------------------------------------------------------- 关联与读写


def test_attach_links_to_specific_review(conn, db_path, attachments_dir, seed):
    ids = _seed_submission(seed, db_path)
    record = attachment_service.attach_to_review(
        review_id=ids["review_id"],
        original_filename="数据.csv",
        data=b"col\n1\n",
        db_path=db_path,
    )
    assert record["review_id"] == ids["review_id"]
    assert record["finding_id"] == ids["finding_id"]
    assert record["project_id"] == ids["project_id"]
    assert record["original_filename"] == "数据.csv"
    assert record["uploaded_by_role"] == "student"
    assert attachment_service.read_bytes(record["id"], db_path=db_path) == b"col\n1\n"


def test_attach_rejects_teacher_decision_as_target(conn, db_path, attachments_dir, seed):
    ids = _seed_submission(seed, db_path)
    decision = review_service.append_teacher_decision(
        finding_id=ids["finding_id"],
        conclusion="need_more",
        reason="请补充",
        in_response_to_review_id=ids["review_id"],
        db_path=db_path,
    )
    with pytest.raises(attachment_service.AttachmentError):
        attachment_service.attach_to_review(
            review_id=decision["review"]["id"],
            original_filename="a.pdf",
            data=_pdf(),
            db_path=db_path,
        )


def test_attach_rejects_missing_review(conn, db_path, attachments_dir):
    with pytest.raises(attachment_service.AttachmentNotFoundError):
        attachment_service.attach_to_review(
            review_id=999999,
            original_filename="a.pdf",
            data=_pdf(),
            db_path=db_path,
        )


def test_list_groups_by_review(conn, db_path, attachments_dir, seed):
    ids = _seed_submission(seed, db_path)
    first = attachment_service.attach_to_review(
        review_id=ids["review_id"], original_filename="a.pdf", data=_pdf(), db_path=db_path
    )
    second = attachment_service.attach_to_review(
        review_id=ids["review_id"], original_filename="b.png", data=_png(), db_path=db_path
    )
    grouped = attachment_service.list_for_reviews([ids["review_id"]], db_path=db_path)
    assert [item["id"] for item in grouped[ids["review_id"]]] == [first["id"], second["id"]]


# ---------------------------------------------------------------- 安全


def test_storage_key_traversal_rejected():
    for key in ("../escape.png", "..\\escape.png", "abc.png", "/etc/passwd"):
        with pytest.raises(attachment_service.AttachmentError):
            attachment_service._storage_path(1, key)


def test_read_bytes_rejects_tampered_key(conn, db_path, attachments_dir, seed):
    ids = _seed_submission(seed, db_path)
    record = attachment_service.attach_to_review(
        review_id=ids["review_id"], original_filename="a.pdf", data=_pdf(), db_path=db_path
    )
    conn.execute(
        "UPDATE attachments SET stored_key = ? WHERE id = ?",
        ("../outside.pdf", record["id"]),
    )
    with pytest.raises(attachment_service.AttachmentError):
        attachment_service.read_bytes(record["id"], db_path=db_path)


def test_read_bytes_missing_file(conn, db_path, attachments_dir, seed):
    ids = _seed_submission(seed, db_path)
    record = attachment_service.attach_to_review(
        review_id=ids["review_id"], original_filename="a.pdf", data=_pdf(), db_path=db_path
    )
    for path in _files(attachments_dir):
        path.unlink()
    with pytest.raises(attachment_service.AttachmentNotFoundError):
        attachment_service.read_bytes(record["id"], db_path=db_path)


# ---------------------------------------------------------------- 失败与清理


def test_db_failure_removes_only_new_file(conn, db_path, attachments_dir, seed, monkeypatch):
    ids = _seed_submission(seed, db_path)
    kept = attachment_service.attach_to_review(
        review_id=ids["review_id"], original_filename="keep.pdf", data=_pdf(), db_path=db_path
    )
    before = {path.name for path in _files(attachments_dir)}

    def _boom(*_args, **_kwargs):
        raise RuntimeError("模拟数据库写入失败")

    monkeypatch.setattr(attachment_service.db, "write_transaction", _boom)
    with pytest.raises(RuntimeError):
        attachment_service.attach_to_review(
            review_id=ids["review_id"],
            original_filename="lost.pdf",
            data=_pdf(),
            db_path=db_path,
        )

    after = {path.name for path in _files(attachments_dir)}
    assert after == before, "本次失败的文件必须清理"
    assert kept["stored_key"] in after, "历史附件不得被删除"
    assert attachment_service.read_bytes(kept["id"], db_path=db_path) == _pdf()


def test_original_filename_is_metadata_only(conn, db_path, attachments_dir, seed):
    ids = _seed_submission(seed, db_path)
    record = attachment_service.attach_to_review(
        review_id=ids["review_id"],
        original_filename="../../恶意 名称.pdf",
        data=_pdf(),
        db_path=db_path,
    )
    stored = Path(record["stored_key"])
    assert stored.name == record["stored_key"]
    assert "/" not in record["stored_key"] and ".." not in record["stored_key"]
    assert record["original_filename"] == "../../恶意 名称.pdf"
    path = attachments_dir / str(ids["project_id"]) / record["stored_key"]
    assert path.is_file()
