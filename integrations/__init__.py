"""外部元数据源注册表（PDR 5.4）。"""

from __future__ import annotations

from integrations.crossref import CrossrefClient
from integrations.http_json import IntegrationError
from integrations.openalex import OpenAlexClient

SOURCES = ("Crossref", "OpenAlex")


def build_client(source_name: str):
    if source_name == "Crossref":
        return CrossrefClient()
    if source_name == "OpenAlex":
        return OpenAlexClient()
    raise IntegrationError("unknown_source", f"不支持的核验来源：{source_name}")
