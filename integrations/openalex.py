"""OpenAlex 元数据查询（PDR 5.4）。只负责把响应转成统一的候选记录。"""

from __future__ import annotations

from typing import Callable

from integrations import http_json
from integrations.http_json import IntegrationError

NAME = "OpenAlex"


def _normalize_item(item: dict) -> dict:
    authors = []
    for authorship in item.get("authorships") or []:
        name = ((authorship.get("author") or {}).get("display_name") or "").strip()
        if name:
            authors.append(name)
    doi = (item.get("doi") or "").strip()
    if doi.lower().startswith("https://doi.org/"):
        doi = doi[len("https://doi.org/") :]
    primary = item.get("primary_location") or {}
    source = primary.get("source") or {}
    return {
        "source": NAME,
        "title": item.get("title") or item.get("display_name"),
        "authors": authors,
        "year": item.get("publication_year"),
        "venue": source.get("display_name"),
        "doi": doi.lower() or None,
        "url": item.get("doi") or item.get("id"),
        "type": item.get("type"),
    }


class OpenAlexClient:
    name = NAME

    def __init__(self, transport: Callable[..., tuple[dict, int, int]] | None = None) -> None:
        self._transport = transport or http_json.get_json
        self.last_http_status: int | None = None
        self.last_latency_ms: int | None = None

    def lookup(self, query: dict) -> list[dict]:
        self.last_http_status = None
        self.last_latency_ms = None
        if query.get("doi"):
            url = http_json.openalex_doi_url(query["doi"])
        elif query.get("title"):
            url = http_json.openalex_search_url(query["title"])
        else:
            raise IntegrationError(
                "insufficient_information", "缺少 DOI 与标题，无法查询 OpenAlex"
            )

        payload, status, latency = self._transport(url)
        self.last_http_status = status
        self.last_latency_ms = latency
        if status == 404:
            return []
        if status != 200:
            raise IntegrationError(
                "invalid_response",
                f"OpenAlex 返回 HTTP {status}",
                http_status=status,
                latency_ms=latency,
            )

        if isinstance(payload.get("results"), list):
            items = payload["results"]
        elif payload.get("id"):
            items = [payload]
        else:
            raise IntegrationError(
                "invalid_response", "OpenAlex 响应结构异常", latency_ms=latency
            )
        return [_normalize_item(item) for item in items if isinstance(item, dict)]
