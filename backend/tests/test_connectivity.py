"""AC-5 tests: Provider abstractions, Mock Anti-Fake contract, and OpenAI/Tencent probes."""

from __future__ import annotations

from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.providers.openai_compat import OpenAICompatLLMProvider
from app.storage.settings_repo import default_settings_dict


@pytest.mark.parametrize("target", ["asr", "llm", "embedding"])
def test_mock_connectivity_returns_is_mock_true_and_simulated_notice(
    client: TestClient,
    auth_headers: dict[str, str],
    target: str,
) -> None:
    resp = client.post(
        "/api/v1/connectivity/test",
        headers=auth_headers,
        json={"target": target, "timeout_ms": 3000},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["target"] == target
    assert body["provider"] == "mock"
    assert body["ok"] is True
    assert body["is_mock"] is True
    assert body["latency_ms"] >= 0
    assert "mock" in body["message"].lower()
    assert "not real" in body["message"].lower() or "simulated" in body["message"].lower()


def test_real_openai_compat_llm_and_embedding_missing_config_returns_400(
    client: TestClient,
    auth_headers: dict[str, str],
) -> None:
    settings = default_settings_dict()
    settings["llm"]["profiles"].append(
        {
            "id": "real-llm",
            "name": "Real LLM",
            "provider": "openai",
            "base_url": "https://api.example.test/v1",
            "model": "gpt-4o-mini",
        }
    )
    settings["llm"]["primary_profile_id"] = "real-llm"
    settings["embedding"] = {
        "provider": "openai",
        "base_url": "https://api.example.test/v1",
        "model": "text-embedding-3-small",
    }
    settings["asr"] = {
        "provider": "tencent",
        "engine": "16k_zh",
        "hotwords_enabled": False,
    }
    assert client.put("/api/v1/settings", headers=auth_headers, json=settings).status_code == 200

    # Without runtime secrets, all 3 real providers must fail with 400 PROVIDER_NOT_CONFIGURED
    for target in ("asr", "llm", "embedding"):
        resp = client.post(
            "/api/v1/connectivity/test",
            headers=auth_headers,
            json={"target": target, "timeout_ms": 2000},
        )
        assert resp.status_code == 400
        assert resp.json()["error"]["code"] == "PROVIDER_NOT_CONFIGURED"

    # Unknown profile_id also returns 400 PROVIDER_NOT_CONFIGURED
    resp = client.post(
        "/api/v1/connectivity/test",
        headers=auth_headers,
        json={"target": "llm", "profile_id": "does-not-exist"},
    )
    assert resp.status_code == 400
    assert resp.json()["error"]["code"] == "PROVIDER_NOT_CONFIGURED"


def test_real_openai_compat_llm_and_embedding_probe_success(
    app_factory: Callable[..., FastAPI],
    auth_headers: dict[str, str],
) -> None:
    seen_requests: list[tuple[str, str, str | None]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_requests.append(
            (request.method, str(request.url), request.headers.get("Authorization"))
        )
        return httpx.Response(200, json={"data": [{"id": "gpt-4o-mini"}]})

    app = app_factory(http_transport=httpx.MockTransport(handler))
    with TestClient(app) as client:
        settings = default_settings_dict()
        settings["llm"]["profiles"].append(
            {
                "id": "real-llm",
                "name": "Real LLM",
                "provider": "openai",
                "base_url": "https://api.example.test/v1/",
                "model": "gpt-4o-mini",
            }
        )
        settings["llm"]["primary_profile_id"] = "real-llm"
        settings["embedding"] = {
            "provider": "openai",
            "base_url": "https://embed.example.test/v1",
            "model": "text-embedding-3-small",
        }
        settings["asr"] = {
            "provider": "tencent",
            "engine": "16k_zh",
            "hotwords_enabled": False,
        }
        assert client.put("/api/v1/settings", headers=auth_headers, json=settings).status_code == 200
        assert (
            client.put(
                "/api/v1/runtime/secrets",
                headers=auth_headers,
                json={
                    "asr": {"secret_id": "sid-1", "secret_key": "skey-1"},
                    "llm_keys": {"real-llm": "sk-llm-real-token"},
                    "embedding_api_key": "sk-embed-real-token",
                },
            ).status_code
            == 200
        )

        llm_resp = client.post(
            "/api/v1/connectivity/test",
            headers=auth_headers,
            json={"target": "llm", "profile_id": "real-llm", "timeout_ms": 3000},
        )
        assert llm_resp.status_code == 200
        llm_body = llm_resp.json()
        assert llm_body["ok"] is True
        assert llm_body["is_mock"] is False
        assert llm_body["provider"] == "openai"

        embed_resp = client.post(
            "/api/v1/connectivity/test",
            headers=auth_headers,
            json={"target": "embedding", "timeout_ms": 3000},
        )
        assert embed_resp.status_code == 200
        embed_body = embed_resp.json()
        assert embed_body["ok"] is True
        assert embed_body["is_mock"] is False
        assert embed_body["provider"] == "openai"

        asr_resp = client.post(
            "/api/v1/connectivity/test",
            headers=auth_headers,
            json={"target": "asr", "timeout_ms": 3000},
        )
        assert asr_resp.status_code == 200
        asr_body = asr_resp.json()
        assert asr_body["ok"] is True
        assert asr_body["is_mock"] is False
        assert asr_body["provider"] == "tencent"

    assert ("GET", "https://api.example.test/v1/models", "Bearer sk-llm-real-token") in seen_requests
    assert (
        "GET",
        "https://embed.example.test/v1/models",
        "Bearer sk-embed-real-token",
    ) in seen_requests


@pytest.mark.parametrize(
    ("outcome", "expected_status", "expected_code"),
    [
        ("auth_401", 502, "PROVIDER_AUTH_FAILED"),
        ("timeout", 504, "PROVIDER_TIMEOUT"),
        ("connect_error", 502, "PROVIDER_UNREACHABLE"),
        ("server_503", 502, "PROVIDER_UNREACHABLE"),
    ],
)
def test_real_provider_error_mapping(
    app_factory: Callable[..., FastAPI],
    auth_headers: dict[str, str],
    outcome: str,
    expected_status: int,
    expected_code: str,
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if outcome == "auth_401":
            return httpx.Response(401, json={"error": "invalid api key"})
        if outcome == "timeout":
            raise httpx.ReadTimeout("timed out", request=request)
        if outcome == "connect_error":
            raise httpx.ConnectError("connection refused", request=request)
        return httpx.Response(503, text="service unavailable")

    secret_key = "sk-must-not-leak-in-error-response-999"
    app = app_factory(http_transport=httpx.MockTransport(handler))
    with TestClient(app) as client:
        settings = default_settings_dict()
        settings["llm"]["profiles"].append(
            {
                "id": "real-llm",
                "name": "Real LLM",
                "provider": "openai",
                "base_url": "https://api.example.test/v1",
                "model": "gpt-4o-mini",
            }
        )
        settings["llm"]["primary_profile_id"] = "real-llm"
        assert client.put("/api/v1/settings", headers=auth_headers, json=settings).status_code == 200
        assert (
            client.put(
                "/api/v1/runtime/secrets",
                headers=auth_headers,
                json={"llm_keys": {"real-llm": secret_key}},
            ).status_code
            == 200
        )

        resp = client.post(
            "/api/v1/connectivity/test",
            headers=auth_headers,
            json={"target": "llm", "timeout_ms": 1500},
        )
        assert resp.status_code == expected_status
        assert resp.json()["error"]["code"] == expected_code
        assert secret_key not in resp.text


def test_connectivity_validation_error_422(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    resp = client.post(
        "/api/v1/connectivity/test",
        headers=auth_headers,
        json={"target": "unknown", "timeout_ms": 10},
    )
    assert resp.status_code == 422
    assert resp.json()["error"]["code"] == "VALIDATION_ERROR"


def test_ollama_provider_allows_empty_api_key_without_authorization_header(
    app_factory: Callable[..., FastAPI],
    auth_headers: dict[str, str],
) -> None:
    captured_headers: list[dict[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured_headers.append(dict(request.headers))
        return httpx.Response(200, json={"data": [{"id": "qwen2.5:7b"}]})

    app = app_factory(http_transport=httpx.MockTransport(handler))
    with TestClient(app) as client:
        settings = default_settings_dict()
        settings["llm"]["profiles"].append(
            {
                "id": "local-ollama",
                "name": "Local Ollama",
                "provider": "ollama",
                "base_url": "http://127.0.0.1:11434/v1",
                "model": "qwen2.5:7b",
            }
        )
        settings["llm"]["primary_profile_id"] = "local-ollama"
        settings["embedding"] = {
            "provider": "ollama",
            "base_url": "http://localhost:11434/v1",
            "model": "nomic-embed-text",
        }
        assert client.put("/api/v1/settings", headers=auth_headers, json=settings).status_code == 200

        # No runtime secrets synced at all: Ollama must still succeed without Authorization header
        llm_resp = client.post(
            "/api/v1/connectivity/test",
            headers=auth_headers,
            json={"target": "llm", "profile_id": "local-ollama", "timeout_ms": 3000},
        )
        assert llm_resp.status_code == 200
        assert llm_resp.json()["ok"] is True
        assert llm_resp.json()["is_mock"] is False
        assert llm_resp.json()["provider"] == "ollama"

        embed_resp = client.post(
            "/api/v1/connectivity/test",
            headers=auth_headers,
            json={"target": "embedding", "timeout_ms": 3000},
        )
        assert embed_resp.status_code == 200
        assert embed_resp.json()["ok"] is True
        assert embed_resp.json()["is_mock"] is False
        assert embed_resp.json()["provider"] == "ollama"

    assert len(captured_headers) == 2
    for hdrs in captured_headers:
        assert "authorization" not in {k.lower() for k in hdrs}


def test_loopback_provider_bypasses_env_proxy(monkeypatch: pytest.MonkeyPatch) -> None:
    import asyncio

    seen_auth: list[str | None] = []

    class _Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            seen_auth.append(self.headers.get("Authorization"))
            body = b'{"data":[{"id":"qwen2.5:7b"}]}'
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args: object) -> None:  # noqa: A002
            return

    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    port = server.server_address[1]
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()

    # Poison proxy env vars: if trust_env were True, loopback requests would fail via dead proxy
    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:1")
    monkeypatch.setenv("HTTPS_PROXY", "http://127.0.0.1:1")
    monkeypatch.delenv("NO_PROXY", raising=False)
    monkeypatch.delenv("no_proxy", raising=False)

    try:
        provider = OpenAICompatLLMProvider(
            provider="ollama",
            base_url=f"http://127.0.0.1:{port}/v1",
            model="qwen2.5:7b",
            api_key=None,
        )
        result = asyncio.run(provider.test_connectivity(timeout_ms=3000))
        assert result.ok is True
        assert result.is_mock is False
        assert result.provider == "ollama"
        assert seen_auth == [None]
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_network_diagnostics_reports_dns_tcp_https_and_ws_stages_without_secrets(
    app_factory: Callable[..., FastAPI],
    auth_headers: dict[str, str],
) -> None:
    secret_key = "sk-diagnostic-must-not-leak-123456"

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"data": [{"id": "qwen-plus"}]})

    app = app_factory(http_transport=httpx.MockTransport(handler))
    with TestClient(app) as client:
        settings = default_settings_dict()
        settings["llm"]["profiles"].append(
            {
                "id": "diag-llm",
                "name": "Diagnostic LLM",
                "provider": "qwen",
                "base_url": "https://127.0.0.1:1/v1",
                "model": "qwen-plus",
            }
        )
        settings["llm"]["primary_profile_id"] = "diag-llm"
        assert client.put("/api/v1/settings", headers=auth_headers, json=settings).status_code == 200
        assert (
            client.put(
                "/api/v1/runtime/secrets",
                headers=auth_headers,
                json={"llm_keys": {"diag-llm": secret_key}},
            ).status_code
            == 200
        )

        resp = client.post(
            "/api/v1/network/diagnose",
            headers=auth_headers,
            json={"timeout_ms": 1000},
        )
        assert resp.status_code == 200
        body = resp.json()
        check_ids = {item["id"] for item in body["checks"]}
        assert {"llm_dns", "llm_tcp", "llm_https"}.issubset(check_ids)
        llm_https = next(item for item in body["checks"] if item["id"] == "llm_https")
        assert llm_https["status"] == "ok"
        assert body["ok"] is True
        assert secret_key not in resp.text


def test_network_diagnostics_mock_providers_are_explicitly_skipped(
    client: TestClient,
    auth_headers: dict[str, str],
) -> None:
    resp = client.post(
        "/api/v1/network/diagnose",
        headers=auth_headers,
        json={"timeout_ms": 500},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["mode"] == "auto"
    llm_checks = [item for item in body["checks"] if item["service"] == "llm"]
    assert llm_checks
    assert all(item["status"] == "skipped" for item in llm_checks)


def test_system_mode_without_resolved_proxy_returns_network_proxy_failed(
    app_factory: Callable[..., FastAPI],
    auth_headers: dict[str, str],
) -> None:
    app = app_factory()
    with TestClient(app) as client:
        settings = default_settings_dict()
        settings["network"]["mode"] = "system"
        settings["llm"]["profiles"].append(
            {
                "id": "system-proxy-llm",
                "name": "System Proxy LLM",
                "provider": "qwen",
                "base_url": "https://api.example.test/v1",
                "model": "qwen-plus",
            }
        )
        settings["llm"]["primary_profile_id"] = "system-proxy-llm"
        assert client.put("/api/v1/settings", headers=auth_headers, json=settings).status_code == 200
        assert (
            client.put(
                "/api/v1/runtime/secrets",
                headers=auth_headers,
                json={"llm_keys": {"system-proxy-llm": "sk-test-key"}},
            ).status_code
            == 200
        )
        resp = client.post(
            "/api/v1/connectivity/test",
            headers=auth_headers,
            json={"target": "llm", "timeout_ms": 1000},
        )
        assert resp.status_code == 502
        assert resp.json()["error"]["code"] == "NETWORK_PROXY_FAILED"


@pytest.mark.parametrize(
    ("settings_mode", "factory", "expected_code"),
    [
        (
            "direct",
            lambda request: httpx.ConnectError("getaddrinfo failed", request=request),
            "NETWORK_DNS_FAILED",
        ),
        (
            "custom",
            lambda request: httpx.ProxyError("proxy refused", request=request),
            "NETWORK_PROXY_FAILED",
        ),
    ],
)
def test_network_error_codes_are_not_collapsed_to_provider_unreachable(
    app_factory: Callable[..., FastAPI],
    auth_headers: dict[str, str],
    settings_mode: str,
    factory: Callable[[httpx.Request], Exception],
    expected_code: str,
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise factory(request)

    app = app_factory(http_transport=httpx.MockTransport(handler))
    with TestClient(app) as client:
        settings = default_settings_dict()
        settings["network"]["mode"] = settings_mode
        settings["network"]["proxy_url"] = "http://127.0.0.1:7890"
        settings["llm"]["profiles"].append(
            {
                "id": "mapped-llm",
                "name": "Mapped LLM",
                "provider": "qwen",
                "base_url": "https://api.example.test/v1",
                "model": "qwen-plus",
            }
        )
        settings["llm"]["primary_profile_id"] = "mapped-llm"
        assert client.put("/api/v1/settings", headers=auth_headers, json=settings).status_code == 200
        assert (
            client.put(
                "/api/v1/runtime/secrets",
                headers=auth_headers,
                json={"llm_keys": {"mapped-llm": "sk-test-key"}},
            ).status_code
            == 200
        )
        resp = client.post(
            "/api/v1/connectivity/test",
            headers=auth_headers,
            json={"target": "llm", "timeout_ms": 1000},
        )
        assert resp.status_code == 502
        assert resp.json()["error"]["code"] == expected_code
        assert resp.json()["error"]["details"]["network"]["advice"]
