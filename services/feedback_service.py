"""外部反馈收集（0.1 试用期）。

反馈不写入业务数据库（不改动 2302 结构），以追加式 JSONL 落盘到
``config.FEEDBACK_DIR/feedback.jsonl``，一行一条，便于后续人工汇总。
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from pathlib import Path

import config

FEEDBACK_FILENAME = "feedback.jsonl"
FEEDBACK_CATEGORIES = (
    "解析问题",
    "检查结果疑问",
    "页面体验",
    "功能建议",
    "其他",
)
MAX_CONTENT_LENGTH = 2000
MIN_CONTENT_LENGTH = 5
MAX_CONTACT_LENGTH = 200


class FeedbackError(ValueError):
    """反馈内容不符合要求。"""


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def submit_feedback(
    category: str,
    content: str,
    *,
    contact: str = "",
    page: str = "",
    project_id: int | None = None,
    document_id: int | None = None,
    feedback_dir: Path | str | None = None,
) -> dict:
    """校验并追加一条反馈；返回落盘记录（含反馈编号）。"""

    config.assert_mutation_allowed("提交反馈")
    if category not in FEEDBACK_CATEGORIES:
        raise FeedbackError(f"反馈类型必须是：{'、'.join(FEEDBACK_CATEGORIES)}")

    text = (content or "").strip()
    if len(text) < MIN_CONTENT_LENGTH:
        raise FeedbackError(f"反馈内容至少需要 {MIN_CONTENT_LENGTH} 个字符")
    if len(text) > MAX_CONTENT_LENGTH:
        raise FeedbackError(f"反馈内容不能超过 {MAX_CONTENT_LENGTH} 个字符")

    contact_text = (contact or "").strip()
    if len(contact_text) > MAX_CONTACT_LENGTH:
        raise FeedbackError(f"联系方式不能超过 {MAX_CONTACT_LENGTH} 个字符")

    record = {
        "feedback_id": uuid.uuid4().hex,
        "created_at": _utc_now(),
        "category": category,
        "content": text,
        "contact": contact_text or None,
        "page": page or None,
        "project_id": project_id,
        "document_id": document_id,
    }

    directory = Path(feedback_dir) if feedback_dir is not None else config.FEEDBACK_DIR
    config.assert_storage_path_allowed(directory, "反馈写入")
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / FEEDBACK_FILENAME
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, ensure_ascii=False) + "\n")
    return record


def feedback_path(feedback_dir: Path | str | None = None) -> Path:
    directory = Path(feedback_dir) if feedback_dir is not None else config.FEEDBACK_DIR
    return directory / FEEDBACK_FILENAME
