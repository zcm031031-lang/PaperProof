"""外部接口传输层（``integrations/http_json``）的失败分类与重试测试。

全部使用 mock：不发起真实网络请求。覆盖 429 / 5xx / 超时 / 连接失败 / 404 / 4xx /
非法 JSON，并校验重试只发生在可重试错误上，重试次数与退避受 config 控制。
"""

from __future__ import annotations

import io
import json
import socket
import urllib.error

import pytest

import config
from integrations import http_json
from integrations.http_json import IntegrationError

URL = "https://api.crossref.org/works/10.1000/test"


class _Response:
    def __init__(self, payload: bytes, status: int = 200) -> None:
        self._buffer = io.BytesIO(payload)
        self.status = status

    def read(self) -> bytes:
        return self._buffer.read()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


@pytest.fixture()
def sleeps(monkeypatch) -> list[float]:
    recorded: list[float] = []
    monkeypatch.setattr(http_json.time, "sleep", lambda seconds: recorded.append(seconds))
    return recorded


def _http_error(code: int) -> urllib.error.HTTPError:
    return urllib.error.HTTPError(URL, code, "error", {}, io.BytesIO(b""))


def test_success_returns_payload_status_and_latency(monkeypatch, sleeps):
    calls: list[str] = []

    def _fake(request, timeout=None):
        calls.append(request.full_url)
        return _Response(b'{"ok": true}', 200)

    monkeypatch.setattr(http_json.urllib.request, "urlopen", _fake)
    payload, status, latency = http_json.get_json(URL, max_attempts=3, min_interval_s=0)
    assert payload == {"ok": True}
    assert status == 200
    assert isinstance(latency, int) and latency >= 0
    assert calls == [URL]
    assert sleeps == []


def test_rate_limited_is_retried_then_succeeds(monkeypatch, sleeps):
    attempts = {"n": 0}

    def _fake(request, timeout=None):
        attempts["n"] += 1
        if attempts["n"] < 3:
            raise _http_error(429)
        return _Response(b'{"ok": true}', 200)

    monkeypatch.setattr(http_json.urllib.request, "urlopen", _fake)
    payload, status, _latency = http_json.get_json(URL, max_attempts=3, min_interval_s=0)
    assert payload == {"ok": True}
    assert status == 200
    assert attempts["n"] == 3
    assert len(sleeps) == 2


def test_rate_limited_exhausts_attempts(monkeypatch, sleeps):
    attempts = {"n": 0}

    def _fake(request, timeout=None):
        attempts["n"] += 1
        raise _http_error(429)

    monkeypatch.setattr(http_json.urllib.request, "urlopen", _fake)
    with pytest.raises(IntegrationError) as excinfo:
        http_json.get_json(URL, max_attempts=3, min_interval_s=0)
    error = excinfo.value
    assert error.code == "rate_limited"
    assert error.http_status == 429
    assert error.retryable is True
    assert attempts["n"] == config.VERIFY_MAX_ATTEMPTS
    assert len(sleeps) == config.VERIFY_MAX_ATTEMPTS - 1
    # 退避指数增长且受上限约束
    assert sleeps == sorted(sleeps)
    assert max(sleeps) <= config.VERIFY_BACKOFF_MAX_S


def test_server_error_is_retried_and_classified(monkeypatch, sleeps):
    attempts = {"n": 0}

    def _fake(request, timeout=None):
        attempts["n"] += 1
        raise _http_error(503)

    monkeypatch.setattr(http_json.urllib.request, "urlopen", _fake)
    with pytest.raises(IntegrationError) as excinfo:
        http_json.get_json(URL, max_attempts=2, min_interval_s=0)
    assert excinfo.value.code == "server_error"
    assert excinfo.value.http_status == 503
    assert attempts["n"] == 2


def test_timeout_is_retried_and_classified(monkeypatch, sleeps):
    attempts = {"n": 0}

    def _fake(request, timeout=None):
        attempts["n"] += 1
        raise socket.timeout("timed out")

    monkeypatch.setattr(http_json.urllib.request, "urlopen", _fake)
    with pytest.raises(IntegrationError) as excinfo:
        http_json.get_json(URL, max_attempts=3, min_interval_s=0)
    assert excinfo.value.code == "timeout"
    assert excinfo.value.http_status is None
    assert attempts["n"] == 3


def test_connection_error_is_network_error(monkeypatch, sleeps):
    def _fake(request, timeout=None):
        raise urllib.error.URLError(ConnectionRefusedError("refused"))

    monkeypatch.setattr(http_json.urllib.request, "urlopen", _fake)
    with pytest.raises(IntegrationError) as excinfo:
        http_json.get_json(URL, max_attempts=2, min_interval_s=0)
    assert excinfo.value.code == "network_error"
    assert excinfo.value.retryable is True


def test_404_returns_not_found_without_retry(monkeypatch, sleeps):
    attempts = {"n": 0}

    def _fake(request, timeout=None):
        attempts["n"] += 1
        raise _http_error(404)

    monkeypatch.setattr(http_json.urllib.request, "urlopen", _fake)
    payload, status, latency = http_json.get_json(URL, max_attempts=3, min_interval_s=0)
    assert payload == {"status": "not_found"}
    assert status == 404
    assert isinstance(latency, int) and latency >= 0
    assert attempts["n"] == 1
    assert sleeps == []


def test_other_4xx_is_http_error_without_retry(monkeypatch, sleeps):
    attempts = {"n": 0}

    def _fake(request, timeout=None):
        attempts["n"] += 1
        raise _http_error(400)

    monkeypatch.setattr(http_json.urllib.request, "urlopen", _fake)
    with pytest.raises(IntegrationError) as excinfo:
        http_json.get_json(URL, max_attempts=3, min_interval_s=0)
    assert excinfo.value.code == "http_error"
    assert excinfo.value.http_status == 400
    assert excinfo.value.retryable is False
    assert isinstance(excinfo.value.latency_ms, int) and excinfo.value.latency_ms >= 0
    assert attempts["n"] == 1


def test_invalid_json_is_invalid_response(monkeypatch, sleeps):
    def _fake(request, timeout=None):
        return _Response(b"not-json", 200)

    monkeypatch.setattr(http_json.urllib.request, "urlopen", _fake)
    with pytest.raises(IntegrationError) as excinfo:
        http_json.get_json(URL, max_attempts=3, min_interval_s=0)
    assert excinfo.value.code == "invalid_response"
    assert excinfo.value.http_status == 200


def test_clients_expose_last_status_and_latency_including_404():
    from integrations.crossref import CrossrefClient
    from integrations.openalex import OpenAlexClient

    for client_cls in (CrossrefClient, OpenAlexClient):
        transport_404 = lambda url: ({"status": "not_found"}, 404, 17)
        client = client_cls(transport=transport_404)
        assert client.lookup({"doi": "10.1000/test"}) == []
        assert client.last_http_status == 404
        assert client.last_latency_ms == 17

    crossref_ok = CrossrefClient(
        transport=lambda url: (
            {
                "message": {
                    "DOI": "10.1000/test",
                    "title": ["T"],
                    "author": [{"family": "Zhang", "given": "San"}],
                    "issued": {"date-parts": [[2020]]},
                    "container-title": ["J"],
                }
            },
            200,
            23,
        )
    )
    assert len(crossref_ok.lookup({"doi": "10.1000/test"})) == 1
    assert crossref_ok.last_http_status == 200
    assert crossref_ok.last_latency_ms == 23

    openalex_ok = OpenAlexClient(
        transport=lambda url: (
            {
                "results": [
                    {
                        "id": "https://openalex.org/W1",
                        "title": "T",
                        "publication_year": 2020,
                        "doi": "https://doi.org/10.1000/test",
                        "authorships": [{"author": {"display_name": "Zhang San"}}],
                    }
                ]
            },
            200,
            29,
        )
    )
    assert len(openalex_ok.lookup({"doi": "10.1000/test"})) == 1
    assert openalex_ok.last_http_status == 200
    assert openalex_ok.last_latency_ms == 29


def test_error_classification_never_uses_not_found(monkeypatch, sleeps):
    """失败不得被写成 not_found：只有真实 404 才返回 not_found。"""

    def _fake(request, timeout=None):
        raise _http_error(500)

    monkeypatch.setattr(http_json.urllib.request, "urlopen", _fake)
    with pytest.raises(IntegrationError) as excinfo:
        http_json.get_json(URL, max_attempts=1, min_interval_s=0)
    assert excinfo.value.code != "not_found"
    assert "not_found" not in json.dumps({"code": excinfo.value.code})
