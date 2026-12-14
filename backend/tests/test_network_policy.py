"""NetworkPolicy direct-first, proxy selection, and error classification tests."""

from __future__ import annotations

import asyncio
import json
import logging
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


def _policy_with_secrets(*values: str) -> NetworkPolicy:
    """Policy with an injected runtime-secret provider (pass-through requires one)."""
    return NetworkPolicy.from_settings(
        _settings("direct"),
        secret_values_provider=lambda: list(values),
    )


def _llm_error(policy: NetworkPolicy, handler) -> AppError:
    llm = _provider(policy, httpx.MockTransport(handler))
    with pytest.raises(AppError) as exc:
        asyncio.run(llm.complete_chat([{"role": "user", "content": "hi"}], timeout_ms=2000))
    return exc.value


def test_http_400_surfaces_redacted_upstream_error_for_llm_and_embedding() -> None:
    policy = _policy_with_secrets("sk-test-key")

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

    llm_error = _llm_error(policy, _llm_handler)
    llm_network = llm_error.details["network"]
    assert llm_error.code == ErrorCode.PROVIDER_UNREACHABLE
    # The user-visible message stays the fixed base text; upstream detail lives in details only.
    assert llm_error.message == "LLM 服务商返回异常状态 HTTP 400"
    assert "Arrearage" not in llm_error.message
    assert llm_network["upstream_code"] == "Arrearage"
    assert "sk-secret1234567890" not in llm_network["upstream_message"]
    assert "***" in llm_network["upstream_message"]
    assert "欠费" in llm_network["advice"]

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
    emb_network = emb_exc.value.details["network"]
    assert emb_exc.value.code == ErrorCode.PROVIDER_UNREACHABLE
    assert emb_exc.value.message == "Embedding 服务商返回异常状态 HTTP 400"
    assert emb_network["upstream_code"] == "AllocationQuota.FreeTierOnly"
    assert "免费额度" in emb_network["advice"]


def test_non_json_html_non_scalar_and_string_error_bodies_yield_no_upstream_detail() -> None:
    policy = _policy_with_secrets("sk-test-key")

    def _html_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(400, text="<!DOCTYPE html><html><body>gateway error</body></html>")

    html_error = _llm_error(policy, _html_handler)
    assert html_error.message == "LLM 服务商返回异常状态 HTTP 400"
    assert "upstream_code" not in html_error.details["network"]
    assert "upstream_message" not in html_error.details["network"]
    assert html_error.details["network"]["http_status"] == 400

    def _nested_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(400, json={"error": {"code": 4001, "message": {"nested": "x"}}})

    nested_error = _llm_error(policy, _nested_handler)
    assert nested_error.details["network"]["upstream_code"] == "4001"
    assert "upstream_message" not in nested_error.details["network"]

    def _string_error_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(400, json={"error": "plain string error"})

    string_error = _llm_error(policy, _string_error_handler)
    assert "upstream_code" not in string_error.details["network"]
    assert "upstream_message" not in string_error.details["network"]

    def _array_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(400, json=[{"error": {"code": "X"}}])

    array_error = _llm_error(policy, _array_handler)
    assert "upstream_code" not in array_error.details["network"]
    assert "upstream_message" not in array_error.details["network"]


def test_whitelist_reads_top_level_error_code_and_error_message() -> None:
    policy = _policy_with_secrets("sk-test-key")

    def _handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(400, json={"error_code": "E42", "error_message": "boom"})

    network = _llm_error(policy, _handler).details["network"]
    assert network["upstream_code"] == "E42"
    assert network["upstream_message"] == "boom"

    def _detail_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(400, json={"code": "C7", "detail": "detail text"})

    detail_network = _llm_error(policy, _detail_handler).details["network"]
    assert detail_network["upstream_code"] == "C7"
    assert detail_network["upstream_message"] == "detail text"


def test_dynamic_advice_is_limited_to_client_status_codes() -> None:
    policy = _policy_with_secrets("sk-test-key")

    def _server_error_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            500,
            json={"error": {"code": "Arrearage", "message": "account is in arrears"}},
        )

    network = _llm_error(policy, _server_error_handler).details["network"]
    assert network["upstream_code"] == "Arrearage"
    assert network["advice"] == ADVICE_BY_CODE[ErrorCode.PROVIDER_UNREACHABLE]
    assert "欠费" not in network["advice"]

    def _proxy_auth_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(407, json={"error": {"code": "Arrearage", "message": "x"}})

    proxy_error = _llm_error(policy, _proxy_auth_handler)
    assert proxy_error.code == ErrorCode.NETWORK_PROXY_FAILED
    assert proxy_error.details["network"]["advice"] == ADVICE_BY_CODE[ErrorCode.NETWORK_PROXY_FAILED]


def test_runtime_secret_values_are_redacted_from_upstream_detail() -> None:
    policy = _policy_with_secrets("tok-abc123456789")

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

    error = _llm_error(policy, _handler)
    network = error.details["network"]
    assert error.code == ErrorCode.PROVIDER_AUTH_FAILED
    assert error.message == "LLM 服务商拒绝凭据（HTTP 403）"
    assert "tok-abc123456789" not in network["upstream_message"]
    assert "sk-secret1234567890" not in network["upstream_message"]
    assert "***" in network["upstream_message"]


def test_missing_failing_or_short_secret_provider_fails_closed() -> None:
    def _handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            400,
            json={"error": {"code": "Arrearage", "message": "account is in arrears"}},
        )

    def _boom() -> list[str]:
        raise RuntimeError("secret store unavailable")

    policies = [
        NetworkPolicy.from_settings(_settings("direct")),
        NetworkPolicy.from_settings(_settings("direct"), secret_values_provider=_boom),
        _policy_with_secrets("abc"),
    ]
    for policy in policies:
        error = _llm_error(policy, _handler)
        network = error.details["network"]
        assert "upstream_code" not in network
        assert "upstream_message" not in network
        assert "欠费" not in network["advice"]


def test_oversized_json_body_yield_no_upstream_detail() -> None:
    policy = _policy_with_secrets("sk-test-key")
    body = json.dumps(
        {"error": {"code": "Arrearage", "message": "x" * (MAX_UPSTREAM_ERROR_BODY_BYTES * 2)}}
    )

    def _handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            400,
            content=body.encode("utf-8"),
            headers={"content-type": "application/json"},
        )

    network = _llm_error(policy, _handler).details["network"]
    assert "upstream_code" not in network
    assert "upstream_message" not in network


def test_upstream_fields_are_length_capped_and_control_characters_folded() -> None:
    policy = _policy_with_secrets("sk-test-key")

    def _handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            400,
            json={"error": {"code": "A\nB\tC" + "x" * 200, "message": "m" * 500}},
        )

    network = _llm_error(policy, _handler).details["network"]
    code = network["upstream_code"]
    message = network["upstream_message"]
    assert "\n" not in code and "\t" not in code
    assert len(code) <= 80 and code.endswith("...")
    assert len(message) <= 240 and message.endswith("...")


def test_upstream_message_never_reaches_logs_or_downstream_log_sites(
    caplog: pytest.LogCaptureFixture,
) -> None:
    policy = _policy_with_secrets("sk-test-key")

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

    with caplog.at_level(logging.WARNING):
        error = _llm_error(policy, _handler)
        # Mirrors the downstream pattern used by the explain / KB services: `logger.warning("… %s", exc)`.
        logging.getLogger("app.domain.kb.service").warning("KB search failed: %s", error)

    logged = "\n".join(record.getMessage() for record in caplog.records)
    assert "provider_http_status_error" in logged
    assert "DataInspectionFailed" in logged
    assert "客户手机号" not in logged
    assert "13800000000" not in logged
    # `str(exc)` is exactly what downstream `%s` logging renders.
    assert "客户手机号" not in str(error)
    assert "13800000000" not in str(error)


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
            httpx.Response(400, content=("汉" * (MAX_UPSTREAM_ERROR_BODY_BYTES * 2)).encode("utf-8"))
        )
    )
    assert buffered is not None
    assert len(buffered.encode("utf-8")) <= MAX_UPSTREAM_ERROR_BODY_BYTES

    invalid = asyncio.run(
        _read_error_body(httpx.Response(400, content=b'{"error": {"code": "X", "message": "\xff\xfe"}}'))
    )
    assert invalid is not None
    assert "X" in invalid


def test_runtime_secret_with_internal_whitespace_is_redacted_before_folding() -> None:
    policy = _policy_with_secrets("ab  cd")

    def _handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            400,
            json={
                "error": {
                    "code": "InvalidRequest",
                    "message": "proxy password ab  cd rejected",
                }
            },
        )

    network = _llm_error(policy, _handler).details["network"]
    assert "ab  cd" not in network["upstream_message"]
    assert "ab cd" not in network["upstream_message"]
    assert "***" in network["upstream_message"]


def test_runtime_secret_with_different_whitespace_in_echo_is_redacted() -> None:
    policy = _policy_with_secrets("ab  cd")

    def _handler(request: httpx.Request) -> httpx.Response:
        # The provider echoes the secret with a different amount of whitespace.
        return httpx.Response(
            400,
            json={"error": {"code": "InvalidRequest", "message": "password ab   cd rejected"}},
        )

    network = _llm_error(policy, _handler).details["network"]
    assert "ab   cd" not in network["upstream_message"]
    assert "ab cd" not in network["upstream_message"]
    assert "***" in network["upstream_message"]


def test_upstream_code_is_redacted_in_details_and_logs(
    caplog: pytest.LogCaptureFixture,
) -> None:
    policy = _policy_with_secrets("tok-abc123456789")

    def _handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(400, json={"error": {"code": "key-tok-abc123456789", "message": "x"}})

    with caplog.at_level(logging.WARNING, logger="app.core.network"):
        error = _llm_error(policy, _handler)

    network = error.details["network"]
    assert "tok-abc123456789" not in network["upstream_code"]
    assert "***" in network["upstream_code"]
    logged = "\n".join(record.getMessage() for record in caplog.records)
    assert "tok-abc123456789" not in logged
    assert "upstream_detail=extracted" in logged


def test_suppressed_pass_through_is_logged_without_content(
    caplog: pytest.LogCaptureFixture,
) -> None:
    policy = NetworkPolicy.from_settings(_settings("direct"))

    def _handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            400,
            json={"error": {"code": "Arrearage", "message": "客户手机号13800000000"}},
        )

    with caplog.at_level(logging.WARNING, logger="app.core.network"):
        error = _llm_error(policy, _handler)

    assert "upstream_code" not in error.details["network"]
    logged = "\n".join(record.getMessage() for record in caplog.records)
    assert "upstream_detail=suppressed" in logged
    assert "13800000000" not in logged


def test_empty_or_non_string_secret_provider_allows_pass_through() -> None:
    def _handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(400, json={"error": {"code": "Arrearage", "message": "in arrears"}})

    empty_policy = NetworkPolicy.from_settings(
        _settings("direct"),
        secret_values_provider=lambda: [],
    )
    empty_network = _llm_error(empty_policy, _handler).details["network"]
    assert empty_network["upstream_code"] == "Arrearage"

    mixed_policy = NetworkPolicy.from_settings(
        _settings("direct"),
        secret_values_provider=lambda: [None, 123, "tok-abc123456789"],  # type: ignore[list-item]
    )
    mixed_network = _llm_error(mixed_policy, _handler).details["network"]
    assert mixed_network["upstream_code"] == "Arrearage"


def test_429_and_403_keyword_advice() -> None:
    policy = _policy_with_secrets("sk-test-key")

    def _rate_limit_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            429,
            json={"error": {"code": "RateLimit", "message": "too many requests"}},
        )

    rate_network = _llm_error(policy, _rate_limit_handler).details["network"]
    assert "429" in rate_network["advice"]

    def _arrears_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            403,
            json={"error": {"code": "Arrearage", "message": "account is in arrears"}},
        )

    arrears_error = _llm_error(policy, _arrears_handler)
    assert arrears_error.code == ErrorCode.PROVIDER_AUTH_FAILED
    assert "欠费" in arrears_error.details["network"]["advice"]


def test_missing_response_text_keeps_base_message_and_field_whitelist() -> None:
    policy = _policy_with_secrets("sk-test-key")
    attempt = policy.iter_attempts("https://dashscope.aliyuncs.com/compatible-mode/v1/models")[0]
    error = policy.map_http_status(400, target_label="LLM", attempt=attempt, response_text=None)
    assert error.message == "LLM 服务商返回异常状态 HTTP 400"
    assert set(error.details["network"]) == {
        "mode",
        "attempt",
        "proxy_used",
        "proxy_source",
        "stage",
        "http_status",
        "advice",
    }

    def _handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(400, json={"error": {"code": "Arrearage", "message": "in arrears"}})

    extracted = _llm_error(policy, _handler).details["network"]
    assert set(extracted) == {
        "mode",
        "attempt",
        "proxy_used",
        "proxy_source",
        "stage",
        "http_status",
        "advice",
        "upstream_code",
        "upstream_message",
    }
