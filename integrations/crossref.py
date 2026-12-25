"""Crossref 元数据查询（PDR 5.4）。只负责把响应转成统一的候选记录。"""

from __future__ import annotations

from typing import Any, Callable

from integrations import http_json
from integrations.http_json import IntegrationError

NAME = "Crossref"


def _pick_year(item: dict) -> int | None:
    for key in ("published-print", "published-online", "issued", "created"):
        parts = (item.get(key) or {}).get("date-parts") or []
        if parts and parts[0] and isinstance(parts[0][0], int):
            return int(parts[0][0])
    return None


def _normalize_item(item: dict) -> dict:
    authors = []
    for author in item.get("author") or []:
        family = (author.get("family") or "").strip()
        given = (author.get("given") or "").strip()
        if family:
            authors.append(f"{family} {given}".strip())
        elif author.get("name"):
            authors.append(str(author["name"]).strip())
    titles = item.get("title") or []
    containers = item.get("container-title") or []
    doi = (item.get("DOI") or "").strip().lower() or None
    return {
        "source": NAME,
        "title": (titles[0] if titles else None),
        "authors": authors,
        "year": _pick_year(item),
        "venue": (containers[0] if containers else None),
        "doi": doi,
        "url": (f"https://doi.org/{doi}" if doi else item.get("URL")),
        "type": item.get("type"),
    }


class CrossrefClient:
    name = NAME

    def __init__(self, transport: Callable[..., tuple[dict, int, int]] | None = None) -> None:
        self._transport = transport or http_json.get_json
        self.last_http_status: int | None = None
        self.last_latency_ms: int | None = None

    def lookup(self, query: dict) -> list[dict]:
        """按 DOI 或题录查询，返回候选列表；无结果返回空列表。"""

        self.last_http_status = None
        self.last_latency_ms = None
        if query.get("doi"):
            url = http_json.crossref_doi_url(query["doi"])
        elif query.get("title"):
            url = http_json.crossref_search_url(query["title"], query.get("author"))
        else:
            raise IntegrationError("insufficient_information", "缺少 DOI 与标题，无法查询 Crossref")

        payload, status, latency = self._transport(url)
        self.last_http_status = status
        self.last_latency_ms = latency
        if status == 404:
            return []
        if status != 200:
            raise IntegrationError(
                "invalid_response",
                f"Crossref 返回 HTTP {status}",
                http_status=status,
                latency_ms=latency,
            )

        if "message" not in payload:
            raise IntegrationError(
                "invalid_response", "Crossref 响应缺少 message 字段", latency_ms=latency
            )

        message = payload["message"]
        items: list[Any]
        if isinstance(message.get("items"), list):
            items = message["items"]
        elif message.get("DOI"):
            items = [message]
        else:
            items = []
        return [_normalize_item(item) for item in items if isinstance(item, dict)]
