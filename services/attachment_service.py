"""补充附件服务（0.4 Phase 2C，PDR 5.7）。

硬性约束：
1. 附件必须挂到**具体学生回应事件**（``attachments.review_id``），不是只挂 Finding；
   因此只允许向 ``action_type='student_submission'`` 的事件追加附件。
2. 文件哈希与落盘在数据库写事务**之外**完成（与 ``paper_service`` 一致）；
   DB 写入失败时只清理**本次**写入的孤立文件，绝不删除历史附件。
3. 存储键由服务端生成（uuid + 扩展名），原始文件名只作展示；落盘与读取都做
   目录归属与字符集校验，防路径穿越。
4. SHA-256 只作完整性辅助，**不**代表文件真实、作者身份或研究过程真实。
5. 不解析附件内容（PDF 只做魔数与元数据），不做病毒扫描。
"""

from __future__ import annotations

import hashlib
import io
import re
import sqlite3
import uuid
import zipfile
from pathlib import Path

import config
from database import db

#: 扩展名 → 规范 MIME（保存进 ``attachments.mime_type``）。
MIME_BY_EXT = {
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".csv": "text/csv",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
}

#: 存储键格式：32 位十六进制 + 小写扩展名。任何不符合的键一律拒绝读取。
_STORED_KEY = re.compile(r"^[0-9a-f]{32}\.[a-z0-9]{1,5}$")
_ZIP_MAGIC = b"PK\x03\x04"

#: ``attachments`` 的列顺序（连接未设置 row_factory，读取后需显式映射）。
_ATTACHMENT_COLUMNS = (
    "id",
    "project_id",
    "finding_id",
    "review_id",
    "original_filename",
    "stored_key",
    "mime_type",
    "file_ext",
    "file_size",
    "sha256",
    "uploaded_by_role",
    "created_at",
    "updated_at",
)
_SELECT_COLUMNS = ", ".join(_ATTACHMENT_COLUMNS)


def _row_to_dict(row) -> dict | None:
    if row is None:
        return None
    if isinstance(row, sqlite3.Row):
        return dict(row)
    return dict(zip(_ATTACHMENT_COLUMNS, row))


class AttachmentError(ValueError):
    """附件校验/关联错误（可直接展示给用户）。"""


class AttachmentNotFoundError(AttachmentError):
    """附件记录或磁盘文件不存在。"""


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _looks_like_json_or_text(data: bytes) -> bool:
    if b"\x00" in data:
        return False
    for encoding in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            data.decode(encoding)
        except UnicodeDecodeError:
            continue
        return True
    return False


def _zip_contains(data: bytes, prefix: str) -> bool:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            return any(name.startswith(prefix) for name in archive.namelist())
    except Exception:  # noqa: BLE001 - 损坏的容器按不匹配处理
        return False


def _magic_matches(extension: str, data: bytes) -> bool:
    """按扩展名校验实际文件类型（魔数/容器），不只信扩展名。"""

    head = data[:16]
    if extension == ".pdf":
        return data[:5] == b"%PDF-"
    if extension == ".png":
        return head.startswith(b"\x89PNG\r\n\x1a\n")
    if extension in {".jpg", ".jpeg"}:
        return head.startswith(b"\xff\xd8\xff")
    if extension == ".docx":
        return data[:4] == _ZIP_MAGIC and _zip_contains(data, "word/")
    if extension == ".xlsx":
        return data[:4] == _ZIP_MAGIC and _zip_contains(data, "xl/")
    if extension == ".csv":
        return _looks_like_json_or_text(data)
    return False


def validate_attachment(original_filename: str, data: bytes) -> dict:
    """纯校验：扩展名、大小、实际文件类型；返回待落库的元数据。"""

    filename = (original_filename or "").strip()
    if not filename:
        raise AttachmentError("附件缺少文件名")
    extension = Path(filename).suffix.lower()
    if extension not in config.ALLOWED_ATTACHMENT_EXTENSIONS:
        raise AttachmentError(
            f"不支持的附件类型：{extension or '（无扩展名）'}；"
            f"允许：{'、'.join(config.ALLOWED_ATTACHMENT_EXTENSIONS)}"
        )
    if not data:
        raise AttachmentError("附件内容为空")
    if len(data) > config.MAX_ATTACHMENT_BYTES:
        raise AttachmentError(
            f"附件超过大小上限 {config.MAX_ATTACHMENT_BYTES} 字节：实际 {len(data)} 字节"
        )
    if not _magic_matches(extension, data):
        raise AttachmentError(
            f"文件实际类型与扩展名 {extension} 不匹配，已拒绝上传"
        )
    return {
        "original_filename": filename,
        "file_ext": extension.lstrip("."),
        "mime_type": MIME_BY_EXT[extension],
        "file_size": len(data),
        "sha256": _sha256(data),
    }


def _project_dir(project_id: int) -> Path:
    directory = config.ATTACHMENTS_DIR / str(int(project_id))
    config.assert_storage_path_allowed(directory, "附件目录创建")
    directory.mkdir(parents=True, exist_ok=True)
    return directory


def _storage_path(project_id: int, stored_key: str) -> Path:
    """受控路径解析：键格式校验 + 解析后必须仍在附件根目录内。"""

    if not _STORED_KEY.match(stored_key or ""):
        raise AttachmentError(f"非法的存储键：{stored_key!r}")
    root = config.ATTACHMENTS_DIR.resolve()
    path = (config.ATTACHMENTS_DIR / str(int(project_id)) / stored_key).resolve()
    if root not in path.parents:
        raise AttachmentError("附件路径越界，已拒绝读取")
    config.assert_storage_path_allowed(path, "附件读写")
    return path


def attach_to_review(
    *,
    review_id: int,
    original_filename: str,
    data: bytes,
    uploaded_by_role: str = "student",
    db_path: Path | str | None = None,
) -> dict:
    """把附件挂到指定的学生回应事件；失败时清理本次落盘文件并抛出可读错误。"""

    config.assert_mutation_allowed("上传附件")
    if uploaded_by_role not in {"student", "teacher"}:
        raise AttachmentError("uploaded_by_role 必须是 student 或 teacher")
    meta = validate_attachment(original_filename, data)

    def _read(conn: sqlite3.Connection) -> dict:
        row = conn.execute(
            "SELECT project_id, finding_id, action_type FROM reviews WHERE id = ?",
            (review_id,),
        ).fetchone()
        if row is None:
            raise AttachmentNotFoundError(f"回应事件不存在：review_id={review_id}")
        if row[2] != "student_submission":
            raise AttachmentError("附件只能挂到学生回应事件（student_submission）")
        return {"project_id": row[0], "finding_id": row[1]}

    target = db.read_transaction(_read, db_path=db_path)

    # 外部 I/O（写文件）在写事务之外完成。
    db.assert_no_external_io("附件上传")
    stored_key = f"{uuid.uuid4().hex}.{meta['file_ext']}"
    path = _storage_path(target["project_id"], stored_key)
    _project_dir(target["project_id"])
    path.write_bytes(data)

    def _write(conn: sqlite3.Connection) -> dict:
        # 事务内复核归属：期间 review 被删除/改写时不得产生悬空附件。
        row = conn.execute(
            "SELECT project_id, finding_id, action_type FROM reviews WHERE id = ?",
            (review_id,),
        ).fetchone()
        if row is None or row[2] != "student_submission":
            raise AttachmentError("回应事件已不可用，附件未保存")
        cursor = conn.execute(
            """INSERT INTO attachments(
                   project_id, finding_id, review_id, original_filename, stored_key,
                   mime_type, file_ext, file_size, sha256, uploaded_by_role)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                row[0],
                row[1],
                review_id,
                meta["original_filename"],
                stored_key,
                meta["mime_type"],
                meta["file_ext"],
                meta["file_size"],
                meta["sha256"],
                uploaded_by_role,
            ),
        )
        attachment_id = int(cursor.lastrowid)
        return _row_to_dict(
            conn.execute(
                f"SELECT {_SELECT_COLUMNS} FROM attachments WHERE id = ?",
                (attachment_id,),
            ).fetchone()
        )

    try:
        return db.write_transaction(_write, db_path=db_path)
    except BaseException:
        # 只清理本次写入的文件；历史附件一律不动。
        path.unlink(missing_ok=True)
        raise


def list_for_reviews(review_ids: list[int], *, db_path: Path | str | None = None) -> dict[int, list[dict]]:
    """按 review_id 分组返回附件（页面展示用）。"""

    if not review_ids:
        return {}

    def _read(conn: sqlite3.Connection) -> dict[int, list[dict]]:
        placeholders = ",".join("?" for _ in review_ids)
        rows = conn.execute(
            f"""SELECT {_SELECT_COLUMNS} FROM attachments
                WHERE review_id IN ({placeholders})
                ORDER BY id""",
            tuple(int(item) for item in review_ids),
        ).fetchall()
        grouped: dict[int, list[dict]] = {}
        for row in rows:
            item = _row_to_dict(row)
            grouped.setdefault(int(item["review_id"]), []).append(item)
        return grouped

    return db.read_transaction(_read, db_path=db_path)


def fetch_attachment(attachment_id: int, *, db_path: Path | str | None = None) -> dict | None:
    def _read(conn: sqlite3.Connection) -> dict | None:
        row = conn.execute(
            f"SELECT {_SELECT_COLUMNS} FROM attachments WHERE id = ?",
            (attachment_id,),
        ).fetchone()
        return _row_to_dict(row)

    return db.read_transaction(_read, db_path=db_path)


def read_bytes(attachment_id: int, *, db_path: Path | str | None = None) -> bytes:
    """受控读取：先查元数据，再按受控路径读取，防路径穿越。"""

    record = fetch_attachment(attachment_id, db_path=db_path)
    if record is None:
        raise AttachmentNotFoundError(f"附件不存在：{attachment_id}")
    path = _storage_path(record["project_id"], record["stored_key"])
    if not path.is_file():
        raise AttachmentNotFoundError("附件文件缺失（元数据仍保留）")
    return path.read_bytes()
