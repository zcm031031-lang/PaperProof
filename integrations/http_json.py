"""文献元数据核验的外部接口封装（PDR 5.4 / 5.5）。

设计要点：
- 只用标准库 ``urllib``，不引入新的网络依赖；
- 统一节流（全局最小间隔）、有限重试（指数退避）、超时；
- 失败一律转成 ``IntegrationError``，不向上抛裸异常，避免阻断上传/解析/检查；
- 不在此模块内访问数据库。
"""

from __future__ import annotations

import json
import socket
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

import config


class IntegrationError(RuntimeError):
    """外部接口失败（网络/超时/限流/响应异常）。"""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        http_status: int | None = None,
        retryable: bool = False,
        latency_ms: int | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.http_status = http_status
        self.retryable = retryable
        self.latency_ms = latency_ms


_THROTTLE_LOCK = threading.Lock()
_LAST_REQUEST_AT = 0.0


def _throttle(min_interval: float) -> None:
    global _LAST_REQUEST_AT
    with _THROTTLE_LOCK:
        now = time.monotonic()
        wait = min_interval - (now - _LAST_REQUEST_AT)
        if wait > 0:
            time.sleep(wait)
        _LAST_REQUEST_AT = time.monotonic()


def get_json(
    url: str,
    *,
    timeout_s: float | None = None,
    max_attempts: int | None = None,
    min_interval_s: float | None = None,
) -> tuple[dict, int, int]:
    """GET 一个 JSON 接口，返回 ``(payload, http_status, latency_ms)``。

    重试仅针对超时、连接错误与 429/5xx；其他 4xx 直接失败并保留状态码。
    """

    timeout = timeout_s if timeout_s is not None else config.VERIFY_READ_TIMEOUT_S
    attempts = max_attempts if max_attempts is not None else config.VERIFY_MAX_ATTEMPTS
    interval = (
        min_interval_s if min_interval_s is not None else config.VERIFY_MIN_INTERVAL_S
    )

    last_error: IntegrationError | None = None
    for attempt in range(1, max(1, attempts) + 1):
        _throttle(interval)
        started = time.monotonic()
        request = urllib.request.Request(
            url,
            headers={
                "User-Agent": config.VERIFY_USER_AGENT,
                "Accept": "application/json",
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                body = response.read()
                latency_ms = int((time.monotonic() - started) * 1000)
                status = int(getattr(response, "status", 200))
        except urllib.error.HTTPError as exc:
            latency_ms = int((time.monotonic() - started) * 1000)
            if exc.code == 429:
                last_error = IntegrationError(
                    "rate_limited",
                    "外部接口限流（HTTP 429）",
                    http_status=429,
                    retryable=True,
                    latency_ms=latency_ms,
                )
            elif 500 <= exc.code < 600:
                last_error = IntegrationError(
                    "server_error",
                    f"外部接口服务异常（HTTP {exc.code}）",
                    http_status=exc.code,
                    retryable=True,
                    latency_ms=latency_ms,
                )
            elif exc.code == 404:
                return {"status": "not_found"}, 404, latency_ms
            else:
                last_error = IntegrationError(
                    "http_error",
                    f"外部接口返回 HTTP {exc.code}",
                    http_status=exc.code,
                    latency_ms=latency_ms,
                )
        except (socket.timeout, TimeoutError):
            latency_ms = int((time.monotonic() - started) * 1000)
            last_error = IntegrationError(
                "timeout", "外部接口请求超时", retryable=True, latency_ms=latency_ms
            )
        except urllib.error.URLError as exc:
            latency_ms = int((time.monotonic() - started) * 1000)
            reason = getattr(exc, "reason", exc)
            if isinstance(reason, (socket.timeout, TimeoutError)):
                last_error = IntegrationError(
                    "timeout", "外部接口请求超时", retryable=True, latency_ms=latency_ms
                )
            else:
                last_error = IntegrationError(
                    "network_error",
                    f"网络不可用或连接失败：{reason}",
                    retryable=True,
                    latency_ms=latency_ms,
                )
        else:
            try:
                payload = json.loads(body.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                raise IntegrationError(
                    "invalid_response",
                    "外部接口返回的不是合法 JSON",
                    http_status=status,
                    latency_ms=latency_ms,
                ) from None
            return payload, status, latency_ms

        if not last_error.retryable or attempt >= attempts:
            break
        time.sleep(min(config.VERIFY_BACKOFF_BASE_S * (2 ** (attempt - 1)), config.VERIFY_BACKOFF_MAX_S))

    raise last_error or IntegrationError("error", "外部接口调用失败")


def crossref_doi_url(doi: str) -> str:
    return "https://api.crossref.org/works/" + urllib.parse.quote(doi, safe="/")


def crossref_search_url(title: str, author: str | None = None) -> str:
    params = {"query.bibliographic": title, "rows": "5"}
    if author:
        params["query.author"] = author
    return "https://api.crossref.org/works?" + urllib.parse.urlencode(params)


def openalex_doi_url(doi: str) -> str:
    return "https://api.openalex.org/works/https://doi.org/" + urllib.parse.quote(doi, safe="/")


def openalex_search_url(title: str) -> str:
    params = {"search": title, "per-page": "5"}
    return "https://api.openalex.org/works?" + urllib.parse.urlencode(params)
