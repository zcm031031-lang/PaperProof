"""论文上传与解析服务（PDR 5.1、8.4）。

硬性约束：
1. 文件哈希、DOCX 解析、文件落盘一律在数据库写事务**之外**完成。
2. 进入 ``BEGIN IMMEDIATE`` 后重新校验项目与当前文档版本；版本已变化则中止写入，
   不得用过期解析结果覆盖新版本。
3. 解析失败与覆盖不足必须写入 ``parse_status`` / ``parse_message`` / ``scan_coverage_json``，
   并在页面显式提示，不得静默通过。
4. 新版本必须新建 ``documents`` 行，两种同步状态均从 ``unknown`` 开始，不继承旧版本。
5. 首次自动提取的编号使用 ``reason='initial'`` 的追加式审计；
   此处只创建连续编号，不触发 ``renumber_guard``。
"""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import datetime, timezone
from pathlib import Path

import config
from database import db
from parsers import docx_parser
from parsers.bibliography import extract_bibliographic_fields
from repositories import document_repo, reference_repo
from services import sync_service

DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


class PaperError(RuntimeError):
    """上传/解析业务错误基类。"""


class ProjectNotFoundError(LookupError):
    """项目不存在。"""


class UnsupportedFileError(PaperError):
    """扩展名或大小不符合上传限制。"""


class StaleDocumentVersionError(PaperError):
    """写事务内发现当前文档版本已变化。"""


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def ingest_docx(
    project_id: int,
    original_filename: str,
    data: bytes,
    *,
    actor_role: str = "student",
    role: str = "main",
    db_path: Path | str | None = None,
) -> dict:
    """解析并保存一份 DOCX；解析失败也会留下 ``parse_status='failed'`` 的显式记录。"""

    config.assert_mutation_allowed("上传论文")
    if actor_role not in {"student", "teacher"}:
        raise ValueError("actor_role 必须是 student 或 teacher")
    if role not in {"main", "supplement"}:
        raise ValueError("role 必须是 main 或 supplement")

    filename = (original_filename or "").strip()
    extension = Path(filename).suffix.lower()
    if extension not in config.ALLOWED_UPLOAD_EXTENSIONS:
        raise UnsupportedFileError(
            f"仅支持 DOCX 文件，收到扩展名：{extension or '（无扩展名）'}"
        )
    if not data:
        raise UnsupportedFileError("上传文件为空")
    if len(data) > config.MAX_UPLOAD_BYTES:
        raise UnsupportedFileError(
            f"文件超过大小上限 {config.MAX_UPLOAD_BYTES} 字节：实际 {len(data)} 字节"
        )

    # 外部 I/O（哈希、解析、落盘）必须发生在写事务之外。
    db.assert_no_external_io("DOCX 上传与解析")
    base_current = get_current_document_id(project_id, db_path=db_path)

    sha256 = hashlib.sha256(data).hexdigest()
    parsed = docx_parser.parse_docx_bytes(data)

    stored_key = uuid.uuid4().hex
    stored_path = _store_upload(project_id, stored_key, extension, data)

    parse_status, parse_message = _parse_status(parsed)
    metadata = _metadata_json(parsed, parse_status)
    # 书目字段的保守抽取（PDR 5.2）：仅作为“自动推断”，未识别时留空。
    entry_fields = [
        extract_bibliographic_fields(entry.get("raw_text"))
        for entry in parsed.get("entries") or []
    ]

    def _run(conn):
        project_exists = conn.execute(
            "SELECT 1 FROM projects WHERE id = ?", (project_id,)
        ).fetchone()
        if project_exists is None:
            raise ProjectNotFoundError(f"项目不存在：{project_id}")

        current = document_repo.fetch_current_document(conn, project_id)
        current_id = current["id"] if current else None
        if current_id != base_current:
            raise StaleDocumentVersionError(
                "解析期间当前文档版本已变化，已中止保存；请重新解析最新版本"
            )

        # 只有主文档才参与“当前主文档”切换；补充材料不得降级现有主文档。
        if role == "main":
            document_repo.demote_current_main(conn, project_id)
        document_id = document_repo.insert_document(
            conn,
            project_id=project_id,
            original_filename=filename,
            stored_key=stored_key,
            mime_type=DOCX_MIME,
            file_ext=extension.lstrip("."),
            file_size=len(data),
            sha256=sha256,
            parse_status=parse_status,
            parse_message=parse_message,
            content_text=metadata["content_text"],
            outline_json=metadata["outline_json"],
            para_map_json=metadata["para_map_json"],
            title_extracted=metadata["title_extracted"],
            abstract_extracted=metadata["abstract_extracted"],
            scan_coverage_json=metadata["scan_coverage_json"],
            role=role,
        )

        operation_id = str(uuid.uuid4())
        changed_at = _utc_now()
        created = 0
        for entry in parsed.get("entries", []):
            fields = entry_fields[created] if created < len(entry_fields) else {}
            reference_id = reference_repo.insert_reference(
                conn,
                project_id=project_id,
                document_id=document_id,
                seq_no=created + 1,
                raw_text=entry["raw_text"],
                origin="auto",
                confirmed_text=entry["raw_text"],
                title=fields.get("title"),
                authors=fields.get("authors"),
                venue=fields.get("venue"),
                year=fields.get("year"),
                doi=entry.get("doi") or fields.get("doi"),
            )
            conn.execute(
                """INSERT INTO reference_number_changes(
                       operation_id, document_id, reference_id, old_seq, new_seq,
                       reason, actor_role, changed_at)
                   VALUES (?, ?, ?, NULL, ?, 'initial', ?, ?)""",
                (operation_id, document_id, reference_id, created + 1, actor_role, changed_at),
            )
            created += 1

        detail = sync_service.recompute_reference_list_sync(
            conn, document_id, checked_at=changed_at
        )
        citation_detail = sync_service.recompute_citation_sync(
            conn, document_id, checked_at=changed_at
        )

        citation_sync = conn.execute(
            "SELECT citation_sync FROM documents WHERE id = ?", (document_id,)
        ).fetchone()[0]

        return {
            "project_id": project_id,
            "document_id": document_id,
            "stored_key": stored_key,
            "parse_status": parse_status,
            "parse_message": parse_message,
            "reference_count": created,
            "operation_id": operation_id,
            "section": parsed.get("reference_section"),
            "coverage": parsed.get("scan_coverage"),
            "citation_sync": citation_sync,
            "citation_detail": citation_detail,
            "reference_list_sync": detail["status"],
            "reference_list_sync_reason": detail["reason_code"],
            "sync_detail": detail,
        }

    try:
        return db.write_transaction(_run, db_path=db_path)
    except BaseException:
        stored_path.unlink(missing_ok=True)
        raise


def get_current_document_id(
    project_id: int, *, db_path: Path | str | None = None
) -> int | None:
    def _read(conn):
        document = document_repo.fetch_current_document(conn, project_id)
        return document["id"] if document else None

    return db.read_transaction(_read, db_path=db_path)


def get_project_paper(project_id: int, *, db_path: Path | str | None = None) -> dict:
    """页面只读快照：当前文档、全部参考文献、两种同步状态与差异清单。"""

    def _read(conn):
        project = conn.execute(
            "SELECT id, title FROM projects WHERE id = ?", (project_id,)
        ).fetchone()
        if project is None:
            raise ProjectNotFoundError(f"项目不存在：{project_id}")
        document = document_repo.fetch_current_document(conn, project_id)
        documents = document_repo.list_documents(conn, project_id)
        if document is None:
            return {
                "project_id": project_id,
                "project_title": project[1],
                "document": None,
                "documents": documents,
                "references": [],
                "deleted_references": [],
                "detail": None,
                "coverage": None,
                "outline": None,
            }
        references = reference_repo.fetch_all(conn, document["id"])
        active = [row for row in references if row["deleted_at"] is None]
        deleted = [row for row in references if row["deleted_at"] is not None]
        detail = _load_json(document.get("reference_list_sync_detail_json"))
        citation_detail = _load_json(document.get("citation_sync_detail_json"))
        coverage = _load_json(document.get("scan_coverage_json"))
        outline = _load_json(document.get("outline_json"))
        return {
            "project_id": project_id,
            "project_title": project[1],
            "document": document,
            "documents": documents,
            "references": active,
            "deleted_references": deleted,
            "detail": detail,
            "citation_detail": citation_detail,
            "coverage": coverage,
            "outline": outline,
        }

    return db.read_transaction(_read, db_path=db_path)


# ---------------------------------------------------------------- 内部


def _store_upload(project_id: int, stored_key: str, extension: str, data: bytes) -> Path:
    directory = config.UPLOADS_DIR / str(project_id)
    config.assert_storage_path_allowed(directory, "上传文件写入")
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{stored_key}{extension}"
    path.write_bytes(data)
    return path


def _parse_status(parsed: dict) -> tuple[str, str | None]:
    if not parsed.get("ok"):
        return "failed", parsed.get("error") or "DOCX 解析失败（未提供原因）"

    coverage = parsed.get("scan_coverage") or {}
    issues = [issue["message"] for issue in coverage.get("issues", [])]
    if parsed.get("reference_section") is None:
        reason = "未识别到参考文献章节；已保留全文与段落映射，但参考文献列表不可自动核对"
        return "partial", "；".join([reason, *issues])
    if not coverage.get("section_coverage_sufficient"):
        reason = "参考文献章节解析覆盖不足，自动提取结果仅为候选，需人工确认"
        return "partial", "；".join([reason, *issues])
    return "success", None


def _metadata_json(parsed: dict, parse_status: str) -> dict:
    if parse_status == "failed":
        return {
            "content_text": None,
            "outline_json": None,
            "para_map_json": None,
            "title_extracted": None,
            "abstract_extracted": None,
            "scan_coverage_json": json.dumps(
                {
                    "declared": False,
                    "issues": [
                        {
                            "code": "parse_failed",
                            "message": parsed.get("error") or "DOCX 解析失败",
                        }
                    ],
                },
                ensure_ascii=False,
            ),
        }

    return {
        "content_text": parsed.get("content_text"),
        "outline_json": json.dumps(parsed.get("outline", []), ensure_ascii=False),
        "para_map_json": json.dumps(parsed.get("para_map", []), ensure_ascii=False),
        "title_extracted": parsed.get("title_extracted"),
        "abstract_extracted": parsed.get("abstract_extracted"),
        "scan_coverage_json": json.dumps(
            parsed.get("scan_coverage", {}), ensure_ascii=False
        ),
    }


def _load_json(value):
    if value is None:
        return None
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return None
