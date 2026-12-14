"""NetworkPolicy direct-first, proxy selection, and error classification tests."""

from __future__ import annotations

import asyncio
import ssl
from typing import Any

import httpx
import pytest

from app.core.errors import AppError, ErrorCode
from app.core.network import ADVICE_BY_CODE, MAX_UPSTREAM_ERROR_BODY_BYTES, NetworkPolicy
from app.providers.openai_compat import (
    OpenAICompatEmbeddingProvider,
    OpenAICompatLLMProvider,
    _read_error_body,
)


def _settings(mode: str = "auto") -> dict[str, Any]:
    return {
        "network": {
            "mode": mode,
            "proxy_url": "http://127.0.0.1:7890",
            "proxy_username": "proxy-user",
            "no_proxy": "localhost,127.0.0.1,.internal.test",
        }
    }


def _provider(
    policy: NetworkPolicy,
    transport: httpx.AsyncBaseTransport,
) -> OpenAICompatLLMProvider:
    return OpenAICompatLLMProvider(
        provider="qwen",
        base_url="https://dashscope.aliyuncs.com/compatible-mode/v1",
        model="qwen-plus",
        api_key="sk-test-key",
        network_policy=policy,
        transport=transport,
    )


def test_network_policy_uses_explicit_proxy_and_never_trust_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HTTPS_PROXY", "http://127.0.0.1:1")
    monkeypatch.setenv("ALL_PROXY", "http://127.0.0.1:1")
    captured: list[dict[str, Any]] = []
    real_client = httpx.AsyncClient

    def _capture_client(*args: Any, **kwargs: Any) -> httpx.AsyncClient:
        captured.append(dict(kwargs))
        return real_client(*args, **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", _capture_client)
    policy = NetworkPolicy.from_settings(
        _settings("auto"),
        proxy_password="proxy-pass",
        system_proxy_state="proxy",
        system_proxy_url="http://127.0.0.1:7890",
    )
    attempts = policy.iter_attempts("https://dashscope.aliyuncs.com/compatible-mode/v1/models")
    assert [attempt.kind for attempt in attempts] == ["direct", "proxy"]
    assert policy.websocket_proxy_url(attempts[1]) == "http://127.0.0.1:7890"
    custom_policy = NetworkPolicy.from_settings(
        _settings("custom"),
        proxy_password="proxy-pass",
    )
    custom_attempt = custom_policy.iter_attempts(
        "https://dashscope.aliyuncs.com/compatible-mode/v1/models"
    )[0]
    assert (
        custom_policy.websocket_proxy_url(custom_attempt)
        == "http://proxy-user:proxy-pass@127.0.0.1:7890"
    )

    async def _run() -> None:
        async with policy.async_client(attempts[0], timeout_sec=1):
            pass
        async with policy.async_client(attempts[1], timeout_sec=1):
            pass

    asyncio.run(_run())
    assert captured[0]["trust_env"] is False
    assert captured[0]["proxy"] is None
    assert captured[1]["trust_env"] is False
    assert captured[1]["proxy"] is not None


def test_auto_direct_first_then_system_proxy_only_for_network_failure() -> None:
    calls: list[str] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        if len(calls) == 1:
            raise httpx.ConnectError("connection refused", request=request)
        return httpx.Response(200, json={"data": [{"id": "qwen-plus"}]})

    policy = NetworkPolicy.from_settings(
        _settings("auto"),
        system_proxy_state="proxy",
        system_proxy_url="http://127.0.0.1:7890",
    )
    provider = _provider(policy, httpx.MockTransport(_handler))
    result = asyncio.run(provider.test_connectivity(timeout_ms=2000))
    assert result.ok is True
    assert len(calls) == 2


@pytest.mark.parametrize(
    ("status", "expected_code"),
    [
        (401, ErrorCode.PROVIDER_AUTH_FAILED),
        (403, ErrorCode.PROVIDER_AUTH_FAILED),
        (503, ErrorCode.PROVIDER_UNREACHABLE),
    ],
)
def test_auto_does_not_retry_http_status_responses(
    status: int,
    expected_code: ErrorCode,
) -> None:
    calls: list[str] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        return httpx.Response(status, json={"error": "upstream"})

    policy = NetworkPolicy.from_settings(
        _settings("auto"),
        system_proxy_state="proxy",
        system_proxy_url="http://127.0.0.1:7890",
    )
    provider = _provider(policy, httpx.MockTransport(_handler))
    with pytest.raises(AppError) as exc:
        asyncio.run(provider.test_connectivity(timeout_ms=2000))
    assert exc.value.code == expected_code
    assert len(calls) == 1


def test_auto_does_not_retry_timeout() -> None:
    calls: list[str] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        raise httpx.ReadTimeout("timed out", request=request)

    policy = NetworkPolicy.from_settings(
        _settings("auto"),
        system_proxy_state="proxy",
        system_proxy_url="http://127.0.0.1:7890",
    )
    provider = _provider(policy, httpx.MockTransport(_handler))
    with pytest.raises(AppError) as exc:
        asyncio.run(provider.test_connectivity(timeout_ms=500))
    assert exc.value.code == ErrorCode.PROVIDER_TIMEOUT
    assert len(calls) == 1


def test_custom_proxy_timeout_is_reported_as_proxy_failure() -> None:
    def _handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("proxy timed out", request=request)

    policy = NetworkPolicy.from_settings(_settings("custom"))
    provider = _provider(policy, httpx.MockTransport(_handler))
    with pytest.raises(AppError) as exc:
        asyncio.run(provider.test_connectivity(timeout_ms=500))
    assert exc.value.code == ErrorCode.NETWORK_PROXY_FAILED
    assert exc.value.details["network"]["stage"] == "timeout"


def test_dns_tls_and_proxy_error_mapping() -> None:
    async def _raise(exc_factory: Any) -> AppError:
        policy = NetworkPolicy.from_settings(_settings("direct"))
        attempt = policy.iter_attempts("https://example.test/v1/models")[0]

        def _handler(request: httpx.Request) -> httpx.Response:
            raise exc_factory(request)

        provider = _provider(policy, httpx.MockTransport(_handler))
        with pytest.raises(AppError) as captured:
            await provider.test_connectivity(timeout_ms=500)
        return captured.value

    dns_error = asyncio.run(
        _raise(lambda request: httpx.ConnectError("getaddrinfo failed", request=request))
    )
    assert dns_error.code == ErrorCode.NETWORK_DNS_FAILED
    assert dns_error.details["network"]["stage"] == "dns"

    def _tls_exc(request: httpx.Request) -> Exception:
        outer = httpx.ConnectError("TLS handshake failed", request=request)
        outer.__cause__ = ssl.SSLError("certificate verify failed")
        return outer

    tls_error = asyncio.run(_raise(_tls_exc))
    assert tls_error.code == ErrorCode.NETWORK_TLS_FAILED

    def _proxy_exc(request: httpx.Request) -> Exception:
        return httpx.ProxyError("proxy connection refused", request=request)

    proxy_policy = NetworkPolicy.from_settings(_settings("custom"))

    async def _run_proxy() -> AppError:
        attempt = proxy_policy.iter_attempts("https://example.test/v1/models")[0]
        assert attempt.kind == "proxy"

        def _handler(request: httpx.Request) -> httpx.Response:
            raise _proxy_exc(request)

        provider = _provider(proxy_policy, httpx.MockTransport(_handler))
        with pytest.raises(AppError) as captured:
            await provider.test_connectivity(timeout_ms=500)
        return captured.value

    proxy_error = asyncio.run(_run_proxy())
    assert proxy_error.code == ErrorCode.NETWORK_PROXY_FAILED


def test_system_mode_unavailable_and_custom_mode_missing_url_are_proxy_errors() -> None:
    system_policy = NetworkPolicy.from_settings(_settings("system"), system_proxy_state="unavailable")
    with pytest.raises(AppError) as system_exc:
        system_policy.iter_attempts("https://example.test/v1/models")
    assert system_exc.value.code == ErrorCode.NETWORK_PROXY_FAILED

    custom_settings = _settings("custom")
    custom_settings["network"]["proxy_url"] = ""
    custom_policy = NetworkPolicy.from_settings(custom_settings)
    with pytest.raises(AppError) as custom_exc:
        custom_policy.iter_attempts("https://example.test/v1/models")
    assert custom_exc.value.code == ErrorCode.NETWORK_PROXY_FAILED


def test_loopback_and_no_proxy_bypass_always_use_direct() -> None:
    policy = NetworkPolicy.from_settings(_settings("custom"))
    assert policy.iter_attempts("http://127.0.0.1:11434/v1/models")[0].kind == "direct"
    assert policy.iter_attempts("http://localhost:11434/v1/models")[0].kind == "direct"
    assert policy.iter_attempts("https://api.internal.test/v1/models")[0].kind == "direct"


def test_proxy_url_with_embedded_credentials_is_rejected() -> None:
    with pytest.raises(AppError) as exc:
        NetworkPolicy.from_settings(
            {
                "network": {
                    "mode": "custom",
                    "proxy_url": "http://user:password@127.0.0.1:7890",
                    "proxy_username": "",
                    "no_proxy": "",
                }
            }
        )
    assert exc.value.code == ErrorCode.NETWORK_PROXY_FAILED


def test_http_400_surfaces_redacted_upstream_error_for_llm_and_embedding() -> None:
    policy = NetworkPolicy.from_settings(_settings("direct"))

    def _llm_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            400,
            json={
                "error": {
                    "code": "Arrearage",
                    "message": "Access denied for key sk-secret1234567890, account is in arrears.",
                }
            },
        )

    llm = _provider(policy, httpx.MockTransport(_llm_handler))
    with pytest.raises(AppError) as llm_exc:
        asyncio.run(llm.complete_chat([{"role": "user", "content": "hi"}], timeout_ms=2000))
    assert llm_exc.value.code == ErrorCode.PROVIDER_UNREACHABLE
    assert "Arrearage" in llm_exc.value.message
    assert "sk-secret1234567890" not in llm_exc.value.message
    assert llm_exc.value.details["network"]["upstream_code"] == "Arrearage"
    assert "欠费" in llm_exc.value.details["network"]["advice"]

    def _embed_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            400,
            json={
                "error": {
                    "code": "AllocationQuota.FreeTierOnly",
                    "message": "The free tier of text-embedding-v4 has been exhausted.",
                }
            },
        )

    embedder = OpenAICompatEmbeddingProvider(
        provider="qwen",
        base_url="https://dashscope.aliyuncs.com/compatible-mode/v1",
        model="text-embedding-v4",
        api_key="sk-test-key",
        network_policy=policy,
        transport=httpx.MockTransport(_embed_handler),
    )
    with pytest.raises(AppError) as emb_exc:
        asyncio.run(embedder.embed_texts(["hello"], timeout_ms=2000))
    assert emb_exc.value.code == ErrorCode.PROVIDER_UNREACHABLE
    assert "AllocationQuota.FreeTierOnly" in emb_exc.value.message
    assert "免费额度" in emb_exc.value.details["network"]["advice"]


def test_non_json_and_non_scalar_error_bodies_yield_no_upstream_detail() -> None:
    policy = NetworkPolicy.from_settings(_settings("direct"))

    def _html_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(400, text="<!DOCTYPE html><html><body>gateway error</body></html>")

    llm = _provider(policy, httpx.MockTransport(_html_handler))
    with pytest.raises(AppError) as html_exc:
        asyncio.run(llm.complete_chat([{"role": "user", "content": "hi"}], timeout_ms=2000))
    network = html_exc.value.details["network"]
    assert html_exc.value.message == "LLM 服务商返回异常状态 HTTP 400"
    assert "upstream_code" not in network
    assert "upstream_message" not in network
    assert network["http_status"] == 400

    def _nested_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(400, json={"error": {"code": 4001, "message": {"nested": "x"}}})

    llm_nested = _provider(policy, httpx.MockTransport(_nested_handler))
    with pytest.raises(AppError) as nested_exc:
        asyncio.run(llm_nested.complete_chat([{"role": "user", "content": "hi"}], timeout_ms=2000))
    nested_network = nested_exc.value.details["network"]
    assert nested_network["upstream_code"] == "4001"
    assert "upstream_message" not in nested_network


def test_dynamic_advice_is_limited_to_client_status_codes() -> None:
    policy = NetworkPolicy.from_settings(_settings("direct"))

    def _server_error_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            500,
            json={"error": {"code": "Arrearage", "message": "account is in arrears"}},
        )

    llm = _provider(policy, httpx.MockTransport(_server_error_handler))
    with pytest.raises(AppError) as exc:
        asyncio.run(llm.complete_chat([{"role": "user", "content": "hi"}], timeout_ms=2000))
    network = exc.value.details["network"]
    assert network["upstream_code"] == "Arrearage"
    assert network["advice"] == ADVICE_BY_CODE[ErrorCode.PROVIDER_UNREACHABLE]
    assert "欠费" not in network["advice"]


def test_runtime_secret_values_are_redacted_from_upstream_detail() -> None:
    policy = NetworkPolicy.from_settings(
        _settings("direct"),
        secret_values_provider=lambda: ["tok-abc123456789"],
    )

    def _handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            403,
            json={
                "error": {
                    "code": "InvalidApiKey",
                    "message": "key tok-abc123456789 and sk-secret1234567890 are rejected",
                }
            },
        )

    llm = _provider(policy, httpx.MockTransport(_handler))
    with pytest.raises(AppError) as exc:
        asyncio.run(llm.complete_chat([{"role": "user", "content": "hi"}], timeout_ms=2000))
    network = exc.value.details["network"]
    assert exc.value.code == ErrorCode.PROVIDER_AUTH_FAILED
    assert "tok-abc123456789" not in exc.value.message
    assert "sk-secret1234567890" not in exc.value.message
    assert "tok-abc123456789" not in network["upstream_message"]
    assert "sk-secret1234567890" not in network["upstream_message"]
    assert "***" in network["upstream_message"]


def test_upstream_message_is_not_written_to_logs(caplog: pytest.LogCaptureFixture) -> None:
    policy = NetworkPolicy.from_settings(_settings("direct"))

    def _handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            400,
            json={
                "error": {
                    "code": "DataInspectionFailed",
                    "message": "输入文本包含敏感片段：客户手机号13800000000",
                }
            },
        )

    llm = _provider(policy, httpx.MockTransport(_handler))
    with caplog.at_level("WARNING", logger="app.core.network"):
        with pytest.raises(AppError):
            asyncio.run(llm.complete_chat([{"role": "user", "content": "hi"}], timeout_ms=2000))

    logged = "\n".join(record.getMessage() for record in caplog.records)
    assert "provider_http_status_error" in logged
    assert "DataInspectionFailed" in logged
    # The provider may echo the offending input; log files are exported in the diagnostics bundle.
    assert "客户手机号" not in logged
    assert "13800000000" not in logged


def test_error_body_read_is_capped_for_streaming_and_buffered_responses() -> None:
    async def _chunks():
        for _ in range(32):
            yield b"x" * 1024

    streamed = asyncio.run(
        _read_error_body(httpx.Response(400, content=_chunks()), streaming=True)
    )
    assert streamed is not None
    assert len(streamed.encode("utf-8")) <= MAX_UPSTREAM_ERROR_BODY_BYTES

    buffered = asyncio.run(
        _read_error_body(
            httpx.Response(400, content=b"y" * (MAX_UPSTREAM_ERROR_BODY_BYTES * 3))
        )
    )
    assert buffered is not None
    assert len(buffered) <= MAX_UPSTREAM_ERROR_BODY_BYTES
