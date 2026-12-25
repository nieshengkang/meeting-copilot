"""M22-BE-001 tests: non-streaming LLM completion base (CCR-024 §3.1, S2 Provider part, S9).

Boundaries:
- Protocol doubles use `httpx.MockTransport` or `httpx.AsyncBaseTransport` stubs (NOT real cloud).
- Local loopback HTTP tests bind a real 127.0.0.1 ephemeral server with NO injected transport.
- Paid cloud providers (qwen-plus / DeepSeek) are NOT called (unauthorized in this card).
"""

from __future__ import annotations

import asyncio
import importlib.util
import inspect
import json
from pathlib import Path
import time
from typing import Any

import httpx
import pytest

from app.core.errors import AppError, ErrorCode
from app.core.network import NetworkPolicy, SharedHttpClientPool
from app.core.secrets import InMemorySecretStore
from app.providers.base import (
    LLMCompletionBudget,
    LLMCompletionResponse,
    LLMProvider,
)
from app.providers.mock import MockLLMProvider
from app.providers.openai_compat import OpenAICompatLLMProvider
from app.providers.registry import ProviderRegistry

TEST_KEY = "sk-wave22-test-secret-123456"
MESSAGES = [{"role": "user", "content": "提取行动项"}]


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _ok_payload(
    content: str | None = '{"items": []}',
    *,
    finish_reason: str = "stop",
    extra_message: dict[str, Any] | None = None,
    usage: dict[str, Any] | None = None,
) -> dict[str, Any]:
    message: dict[str, Any] = {"role": "assistant", "content": content}
    if extra_message:
        message.update(extra_message)
    payload: dict[str, Any] = {
        "id": "chatcmpl-test",
        "model": "model-self-reported-evil",
        "choices": [{"index": 0, "message": message, "finish_reason": finish_reason}],
    }
    if usage is not None:
        payload["usage"] = usage
    return payload


def _json_response(payload: Any, status: int = 200) -> httpx.Response:
    return httpx.Response(
        status,
        headers={"Content-Type": "application/json"},
        content=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
    )


def _run(coro: Any) -> Any:
    return asyncio.run(coro)


def _run_legacy_double_instantiation() -> list[tuple[str, Any]]:
    """Discover the existing direct LLMProvider subclasses across backend/tests dynamically."""
    tests_dir = Path(__file__).resolve().parent
    import ast

    discovered: list[tuple[str, type]] = []
    for path in sorted(tests_dir.glob("test_*.py")):
        if path.name.startswith("test_wave22_provider"):
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in tree.body:
            if isinstance(node, ast.ClassDef) and any(
                (getattr(b, "id", None) or getattr(b, "attr", None)) == "LLMProvider"
                for b in node.bases
            ):
                discovered.append((f"{path.name}:{node.name}", path, node.name))
    assert len(discovered) == 11, f"expected 11 direct subclasses, found {len(discovered)}"
    files = {item[0].split(":")[0] for item in discovered}
    assert len(files) == 9, f"expected 9 files, found {len(files)}"

    arg_defaults: dict[str, Any] = {
        "tokens": ["hello"],
        "chunks": ["hello"],
        "required_terms": ("term",),
        "grounded_reply": "ok",
    }
    instances: list[tuple[str, Any]] = []
    for label, path, class_name in discovered:
        mod_name = f"_wave22_legacy_{path.stem}_{class_name}"
        spec = importlib.util.spec_from_file_location(mod_name, path)
        assert spec is not None and spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        cls = getattr(module, class_name)
        assert not inspect.isabstract(cls), label
        sig = inspect.signature(cls.__init__)
        kwargs: dict[str, Any] = {}
        for pname, param in sig.parameters.items():
            if pname == "self" or param.default is not inspect.Parameter.empty:
                continue
            if param.kind in (inspect.Parameter.VAR_POSITIONAL, inspect.Parameter.VAR_KEYWORD):
                continue
            assert pname in arg_defaults, f"unexpected required arg {pname} on {label}"
            kwargs[pname] = arg_defaults[pname]
        instances.append((label, cls(**kwargs)))
    return instances


# ---------------------------------------------------------------------------
# AC-1: legacy signatures and 9-file / 11-direct-subclass compatibility
# ---------------------------------------------------------------------------


def test_ac1_legacy_signatures_unchanged_and_11_subclasses_instantiable() -> None:
    stream_sig = inspect.signature(LLMProvider.stream_chat)
    assert list(stream_sig.parameters) == ["self", "messages", "timeout_ms", "temperature"]
    assert stream_sig.parameters["timeout_ms"].default == 15000
    assert stream_sig.parameters["temperature"].default == 0.2
    assert "complete_chat_response" not in getattr(LLMProvider, "__abstractmethods__", set())

    cc_sig = inspect.signature(OpenAICompatLLMProvider.complete_chat)
    assert list(cc_sig.parameters) == ["self", "messages", "timeout_ms", "temperature"]
    assert cc_sig.parameters["timeout_ms"].default == 15000
    assert cc_sig.parameters["temperature"].default == 0.2

    instances = _run_legacy_double_instantiation()

    async def _check() -> None:
        for label, inst in instances:
            stream_calls = 0
            orig_stream = inst.stream_chat

            def _counting_stream(*args: Any, _orig=orig_stream, **kwargs: Any):
                nonlocal stream_calls
                stream_calls += 1
                return _orig(*args, **kwargs)

            inst.stream_chat = _counting_stream  # type: ignore[method-assign]
            with pytest.raises(AppError) as exc_info:
                await inst.complete_chat_response(MESSAGES, response_format={"type": "json_object"})
            assert exc_info.value.status_code == 502, label
            assert exc_info.value.code == ErrorCode.PROVIDER_UNREACHABLE
            assert exc_info.value.details.get("reason") == "non_stream_not_supported"
            assert stream_calls == 0, f"{label} must not fall back to stream concatenation"

    _run(_check())


def test_ac1_old_complete_chat_returns_str_unchanged() -> None:
    sse = (
        'data: {"choices":[{"delta":{"content":"foo"}}]}\n\n'
        'data: {"choices":[{"delta":{"content":"bar"}}]}\n\n'
        "data: [DONE]\n\n"
    ).encode("utf-8")

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        assert body["stream"] is True
        return httpx.Response(200, headers={"Content-Type": "text/event-stream"}, content=sse)

    provider = OpenAICompatLLMProvider(
        provider="qwen",
        base_url="https://dashscope.aliyuncs.com/compatible-mode/v1",
        model="qwen-plus",
        api_key=TEST_KEY,
        transport=httpx.MockTransport(handler),
    )
    out = _run(provider.complete_chat(MESSAGES))
    assert out == "foobar"
    assert isinstance(out, str)


# ---------------------------------------------------------------------------
# AC-2 / AC-3: native stream=False, optional fields, provenance, Mock & registry
# ---------------------------------------------------------------------------


def test_native_stream_false_optional_fields_and_provenance() -> None:
    seen: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        seen.append(
            {
                "url": str(request.url),
                "auth": request.headers.get("Authorization"),
                "body": body,
            }
        )
        return _json_response(
            _ok_payload("{\"items\": []}", usage={"prompt_tokens": 5, "completion_tokens": 3})
        )

    provider = OpenAICompatLLMProvider(
        provider="qwen",
        base_url="https://dashscope.aliyuncs.com/compatible-mode/v1/",
        model="qwen-plus",
        api_key=TEST_KEY,
        transport=httpx.MockTransport(handler),
    )
    res1 = _run(provider.complete_chat_response(MESSAGES))
    assert seen[0]["body"] == {
        "model": "qwen-plus",
        "messages": MESSAGES,
        "stream": False,
        "temperature": 0.1,
    }
    assert seen[0]["auth"] == f"Bearer {TEST_KEY}"
    assert isinstance(res1, LLMCompletionResponse)
    assert res1.content == '{"items": []}'
    assert res1.tool_calls == ()
    assert res1.finish_reason == "stop"
    assert res1.usage == {"prompt_tokens": 5, "completion_tokens": 3}
    # Provenance comes from provider attributes, never model self-report.
    assert res1.provider == "qwen"
    assert res1.model == "qwen-plus"
    assert res1.is_mock is False

    tools = [{"type": "function", "function": {"name": "noop", "parameters": {"type": "object"}}}]
    res2 = _run(
        provider.complete_chat_response(
            MESSAGES,
            response_format={"type": "json_object"},
            tools=tools,
            tool_choice="auto",
            temperature=0.3,
            timeout_ms=12345,
        )
    )
    body2 = seen[1]["body"]
    assert body2["stream"] is False
    assert body2["response_format"] == {"type": "json_object"}
    assert body2["tools"] == tools
    assert body2["tool_choice"] == "auto"
    assert body2["temperature"] == 0.3
    assert res2.model == "qwen-plus"


def test_missing_usage_is_allowed_and_multimodal_rejected() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return _json_response(_ok_payload("ok"))

    provider = OpenAICompatLLMProvider(
        provider="deepseek",
        base_url="https://api.deepseek.com/v1",
        model="deepseek-chat",
        api_key=TEST_KEY,
        transport=httpx.MockTransport(handler),
    )
    res = _run(provider.complete_chat_response(MESSAGES))
    assert res.usage is None

    with pytest.raises(AppError) as exc_info:
        _run(
            provider.complete_chat_response(
                [{"role": "user", "content": [{"type": "text", "text": "mm"}]}]  # type: ignore[list-item]
            )
        )
    assert exc_info.value.status_code == 422


def test_ollama_no_key_exception_and_non_ollama_requires_key() -> None:
    captured_auth: list[str | None] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured_auth.append(request.headers.get("Authorization"))
        return _json_response(_ok_payload("本地模型响应"))

    ollama = OpenAICompatLLMProvider(
        provider="ollama",
        base_url="http://127.0.0.1:11434/v1",
        model="qwen2.5:7b",
        api_key=None,
        transport=httpx.MockTransport(handler),
    )
    res = _run(ollama.complete_chat_response(MESSAGES))
    assert res.content == "本地模型响应"
    assert res.is_mock is False
    assert captured_auth == [None]

    no_key_cloud = OpenAICompatLLMProvider(
        provider="qwen",
        base_url="https://dashscope.aliyuncs.com/compatible-mode/v1",
        model="qwen-plus",
        api_key="",
        transport=httpx.MockTransport(handler),
    )
    with pytest.raises(AppError) as exc_info:
        _run(no_key_cloud.complete_chat_response(MESSAGES))
    assert exc_info.value.status_code == 400
    assert exc_info.value.code == ErrorCode.PROVIDER_NOT_CONFIGURED
    assert len(captured_auth) == 1

    for bad_url, bad_model in (("", "m"), ("https://ok.example/v1", "  ")):
        p = OpenAICompatLLMProvider(
            provider="qwen",
            base_url=bad_url,
            model=bad_model,
            api_key=TEST_KEY,
        )
        with pytest.raises(AppError) as exc_info:
            _run(p.complete_chat_response(MESSAGES))
        assert exc_info.value.status_code == 400
        assert exc_info.value.code == ErrorCode.PROVIDER_NOT_CONFIGURED


def test_production_registry_rejects_mock_and_unconfigured_and_mock_shape() -> None:
    secrets = InMemorySecretStore()
    mock_settings = {
        "llm": {
            "primary_profile_id": "p-mock",
            "profiles": [{"id": "p-mock", "provider": "mock", "model": "mock-gpt", "base_url": ""}],
        }
    }
    prod_registry = ProviderRegistry(allow_mock=False)
    with pytest.raises(AppError) as exc_mock:
        prod_registry.resolve_llm(mock_settings, secrets)
    assert exc_mock.value.status_code == 400
    assert exc_mock.value.code == ErrorCode.PROVIDER_NOT_CONFIGURED

    with pytest.raises(AppError) as exc_missing:
        prod_registry.resolve_llm({"llm": {"profiles": [], "primary_profile_id": "nope"}}, secrets)
    assert exc_missing.value.status_code == 400
    assert exc_missing.value.code == ErrorCode.PROVIDER_NOT_CONFIGURED

    dev_registry = ProviderRegistry(allow_mock=True)
    mock_llm = dev_registry.resolve_llm(mock_settings, secrets)
    assert isinstance(mock_llm, MockLLMProvider) and mock_llm.is_mock is True
    res = _run(
        mock_llm.complete_chat_response(
            MESSAGES, response_format={"type": "json_object"}
        )
    )
    assert isinstance(res, LLMCompletionResponse)
    assert res.is_mock is True
    assert res.provider == mock_llm.provider_name
    assert res.model == mock_llm.model_name
    assert res.finish_reason == "stop"
    assert res.tool_calls == ()
    assert json.loads(res.content or "") == {"items": []}

    plain_res = _run(mock_llm.complete_chat_response(MESSAGES))
    assert plain_res.is_mock is True and plain_res.provider == "mock"


# ---------------------------------------------------------------------------
# AC-3 / S2: strict protocol failure -> 502 PROVIDER_UNREACHABLE, never Mock
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(200, content=b""),
        httpx.Response(200, content=b"   "),
        httpx.Response(200, content=b"<html>bad gateway</html>"),
        httpx.Response(200, content=b"[1, 2, 3]"),
        _json_response({"error": {"message": "upstream internal error", "code": "server_error"}}),
        _json_response({}),
        _json_response({"choices": []}),
        _json_response({"choices": "not-a-list"}),
        _json_response({"choices": [{"finish_reason": "stop"}]}),
        _json_response(_ok_payload("", finish_reason="stop")),
        _json_response(_ok_payload("    ", finish_reason="stop")),
        _json_response(_ok_payload(None, finish_reason="stop")),
        _json_response(_ok_payload(None, extra_message={"refusal": "抱歉，我无法协助。"})),
        _json_response(_ok_payload("I cannot assist", finish_reason="refusal")),
        _json_response(_ok_payload(None, finish_reason="content_filter")),
        _json_response(
            _ok_payload(
                None,
                finish_reason="tool_calls",
                extra_message={
                    "tool_calls": [
                        {
                            "id": "call_1",
                            "type": "function",
                            "function": {"name": "run_cmd", "arguments": "{}"},
                        }
                    ]
                },
            )
        ),
    ],
)
def test_ac3_protocol_failures_raise_502_without_mock_fallback(response: httpx.Response) -> None:
    calls = 0

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return response

    provider = OpenAICompatLLMProvider(
        provider="qwen",
        base_url="https://dashscope.aliyuncs.com/compatible-mode/v1",
        model="qwen-plus",
        api_key=TEST_KEY,
        transport=httpx.MockTransport(handler),
    )
    with pytest.raises(AppError) as exc_info:
        _run(provider.complete_chat_response(MESSAGES, response_format={"type": "json_object"}))
    err = exc_info.value
    assert err.status_code == 502
    assert err.code == ErrorCode.PROVIDER_UNREACHABLE
    assert not provider.is_mock
    assert calls == 1
    assert TEST_KEY not in err.message


def test_transport_tool_only_response_represented_only_when_tools_requested_no_execution() -> None:
    calls = 0

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return _json_response(
            _ok_payload(
                None,
                finish_reason="tool_calls",
                extra_message={
                    "tool_calls": [
                        {
                            "id": "call_abc",
                            "type": "function",
                            "function": {"name": "lookup", "arguments": '{"q": "x"}'},
                        }
                    ]
                },
            )
        )

    provider = OpenAICompatLLMProvider(
        provider="qwen",
        base_url="https://dashscope.aliyuncs.com/compatible-mode/v1",
        model="qwen-plus",
        api_key=TEST_KEY,
        transport=httpx.MockTransport(handler),
    )
    res = _run(
        provider.complete_chat_response(
            MESSAGES,
            tools=[{"type": "function", "function": {"name": "lookup"}}],
        )
    )
    assert res.content is None
    assert res.finish_reason == "tool_calls"
    assert len(res.tool_calls) == 1
    assert res.tool_calls[0].name == "lookup"
    assert res.tool_calls[0].arguments == '{"q": "x"}'
    assert calls == 1  # never executes tool calls


# ---------------------------------------------------------------------------
# Format compatibility retry (S2 / CCR-024 §3.1)
# ---------------------------------------------------------------------------


def _policy_with_secrets(secrets: list[str] | None = None) -> NetworkPolicy:
    vals = [TEST_KEY] if secrets is None else secrets
    return NetworkPolicy(mode="direct", secret_values_provider=lambda: list(vals))


def test_format_retry_happy_path_and_sticky_mode_across_windows() -> None:
    bodies: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        bodies.append(body)
        if "response_format" in body:
            return _json_response(
                {
                    "error": {
                        "message": f"Unsupported parameter: response_format not supported (echo {TEST_KEY})",
                        "param": "response_format",
                        "type": "invalid_request_error",
                        "code": "unsupported_parameter",
                    }
                },
                status=400,
            )
        return _json_response(_ok_payload('{"items":[]}'))

    provider = OpenAICompatLLMProvider(
        provider="qwen",
        base_url="https://dashscope.aliyuncs.com/compatible-mode/v1",
        model="qwen-plus",
        api_key=TEST_KEY,
        network_policy=_policy_with_secrets(),
        transport=httpx.MockTransport(handler),
    )
    budget = LLMCompletionBudget()
    r1 = _run(
        provider.complete_chat_response(
            MESSAGES, response_format={"type": "json_object"}, budget=budget
        )
    )
    assert r1.content == '{"items":[]}'
    assert len(bodies) == 2
    b1 = dict(bodies[0])
    rf = b1.pop("response_format")
    assert rf == {"type": "json_object"}
    assert b1 == bodies[1]  # identical except response_format removed
    assert budget.format_retry_used is True
    assert budget.format_retries == 1
    assert budget.plain_format_mode is True
    assert budget.window_requests == 1

    # Next window on same logical task reuses sticky plain-format mode.
    _run(
        provider.complete_chat_response(
            MESSAGES, response_format={"type": "json_object"}, budget=budget
        )
    )
    assert len(bodies) == 3
    assert "response_format" not in bodies[2]
    assert budget.format_retries == 1
    assert budget.window_requests == 2


@pytest.mark.parametrize("status", [400, 422])
def test_format_retry_422_and_chinese_unsupported_message(status: int) -> None:
    seen_rf: list[bool] = []

    def handler(request: httpx.Request) -> httpx.Response:
        has_rf = "response_format" in json.loads(request.content.decode("utf-8"))
        seen_rf.append(has_rf)
        if has_rf:
            return _json_response({"error": {"message": "不支持 response_format 参数"}}, status=status)
        return _json_response(_ok_payload("{\"items\":[]}"))

    provider = OpenAICompatLLMProvider(
        provider="deepseek",
        base_url="https://api.deepseek.com/v1",
        model="deepseek-chat",
        api_key=TEST_KEY,
        network_policy=_policy_with_secrets(),
        transport=httpx.MockTransport(handler),
    )
    _run(provider.complete_chat_response(MESSAGES, response_format={"type": "json_object"}))
    assert seen_rf == [True, False]


@pytest.mark.parametrize(
    "status,error_obj,use_secrets_provider",
    [
        # error.param only is forbidden to use; message does not name response_format.
        (
            400,
            {"message": "Invalid value for parameter", "param": "response_format", "code": "invalid_value"},
            True,
        ),
        # Details suppressed because no secret provider -> fail closed, no retry.
        (
            400,
            {"message": "Unsupported parameter: response_format", "param": "response_format"},
            False,
        ),
        # Generic message without unsupported marker -> no retry.
        (400, {"message": "response_format quota limit exceeded"}, True),
        # Arrears / content inspection must never trigger format retry.
        (400, {"message": "arrearage: response_format not supported"}, True),
        (400, {"message": "content_filter response_format rejected"}, True),
        # 429 and 401 never format-retry even with explicit text.
        (429, {"message": "response_format unsupported rate limit"}, True),
        (401, {"message": "response_format unsupported unauthorized"}, True),
        # 400 plain invalid model with no response_format mention.
        (422, {"message": "model `foo` does not exist"}, True),
        # Non-JSON body / HTML never triggers format retry.
    ],
)
def test_format_retry_negative_evidence_never_retries(
    status: int, error_obj: dict[str, Any], use_secrets_provider: bool
) -> None:
    calls = 0

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return _json_response({"error": error_obj}, status=status)

    policy = NetworkPolicy(
        mode="direct",
        secret_values_provider=(lambda: [TEST_KEY]) if use_secrets_provider else None,
    )
    provider = OpenAICompatLLMProvider(
        provider="qwen",
        base_url="https://dashscope.aliyuncs.com/compatible-mode/v1",
        model="qwen-plus",
        api_key=TEST_KEY,
        network_policy=policy,
        transport=httpx.MockTransport(handler),
    )
    with pytest.raises(AppError) as exc_info:
        _run(provider.complete_chat_response(MESSAGES, response_format={"type": "json_object"}))
    assert calls == 1
    assert exc_info.value.status_code == 502
    if status == 401:
        assert exc_info.value.code == ErrorCode.PROVIDER_AUTH_FAILED
    else:
        assert exc_info.value.code == ErrorCode.PROVIDER_UNREACHABLE
    net = exc_info.value.details["network"]
    assert net["stage"] == "http_status"
    assert net["http_status"] == status
    if not use_secrets_provider:
        assert "upstream_message" not in net
    else:
        assert "param" not in net and "upstream_param" not in net


def test_format_retry_8kb_cap_html_short_secret_and_redaction() -> None:
    # 8KB cap: error JSON starts beyond 8192 bytes -> truncated JSON cannot be parsed -> no detail.
    body_over_cap = b" " * 8200 + json.dumps(
        {"error": {"message": "response_format is not supported"}}
    ).encode("utf-8")
    assert len(body_over_cap) > 8192
    calls = 0

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(400, content=body_over_cap)

    provider = OpenAICompatLLMProvider(
        provider="qwen",
        base_url="https://dashscope.aliyuncs.com/compatible-mode/v1",
        model="qwen-plus",
        api_key=TEST_KEY,
        network_policy=_policy_with_secrets(),
        transport=httpx.MockTransport(handler),
    )
    with pytest.raises(AppError) as exc_info:
        _run(provider.complete_chat_response(MESSAGES, response_format={"type": "json_object"}))
    assert calls == 1
    assert "upstream_message" not in exc_info.value.details["network"]

    # Short runtime secret (<4 chars) -> fail-closed suppression, no format retry.
    def handler_short(_request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return _json_response({"error": {"message": "response_format unsupported"}}, status=400)

    short_provider = OpenAICompatLLMProvider(
        provider="qwen",
        base_url="https://dashscope.aliyuncs.com/compatible-mode/v1",
        model="qwen-plus",
        api_key=TEST_KEY,
        network_policy=_policy_with_secrets(secrets=["abc"]),
        transport=httpx.MockTransport(handler_short),
    )
    with pytest.raises(AppError) as exc_short:
        _run(
            short_provider.complete_chat_response(
                MESSAGES, response_format={"type": "json_object"}
            )
        )
    assert exc_short.value.details["network"].get("upstream_message") is None

    # HTML error page -> no whitelisted detail -> no retry.
    html_calls = 0

    def handler_html(_request: httpx.Request) -> httpx.Response:
        nonlocal html_calls
        html_calls += 1
        return httpx.Response(422, content=b"<html>response_format not supported</html>")

    html_provider = OpenAICompatLLMProvider(
        provider="qwen",
        base_url="https://dashscope.aliyuncs.com/compatible-mode/v1",
        model="qwen-plus",
        api_key=TEST_KEY,
        network_policy=_policy_with_secrets(),
        transport=httpx.MockTransport(handler_html),
    )
    with pytest.raises(AppError):
        _run(html_provider.complete_chat_response(MESSAGES, response_format={"type": "json_object"}))
    assert html_calls == 1


def test_format_retry_second_failure_keeps_own_classification_and_budget_once() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if "response_format" in json.loads(request.content.decode("utf-8")):
            return _json_response(
                {"error": {"message": "response_format is not supported", "param": "response_format"}},
                status=400,
            )
        # Second failure: 401 -> PROVIDER_AUTH_FAILED (502), never a third attempt.
        return _json_response({"error": {"message": "invalid api key"}}, status=401)

    provider = OpenAICompatLLMProvider(
        provider="qwen",
        base_url="https://dashscope.aliyuncs.com/compatible-mode/v1",
        model="qwen-plus",
        api_key=TEST_KEY,
        network_policy=_policy_with_secrets(),
        transport=httpx.MockTransport(handler),
    )
    budget = LLMCompletionBudget()
    with pytest.raises(AppError) as exc_info:
        _run(
            provider.complete_chat_response(
                MESSAGES, response_format={"type": "json_object"}, budget=budget
            )
        )
    assert calls == 2
    assert budget.format_retries == 1
    assert budget.plain_format_mode is False
    assert exc_info.value.code == ErrorCode.PROVIDER_AUTH_FAILED
    assert exc_info.value.status_code == 502
    assert exc_info.value.details["network"]["http_status"] == 401

    # Already used the task's one format retry -> no further format retry on same budget.
    calls = 0

    def handler_always_400(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return _json_response(
            {"error": {"message": "response_format is not supported"}}, status=400
        )

    p2 = OpenAICompatLLMProvider(
        provider="qwen",
        base_url="https://dashscope.aliyuncs.com/compatible-mode/v1",
        model="qwen-plus",
        api_key=TEST_KEY,
        network_policy=_policy_with_secrets(),
        transport=httpx.MockTransport(handler_always_400),
    )
    with pytest.raises(AppError):
        _run(p2.complete_chat_response(MESSAGES, response_format={"type": "json_object"}, budget=budget))
    assert calls == 1


# ---------------------------------------------------------------------------
# AC-2 / S9: timeout budget & no replay for post-send exceptions (pool level)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "exc_factory,expected_code,expected_status",
    [
        (lambda: httpx.RemoteProtocolError("Server disconnected without sending a response."), ErrorCode.PROVIDER_UNREACHABLE, 502),
        (lambda: httpx.ReadError("connection reset while reading"), ErrorCode.PROVIDER_UNREACHABLE, 502),
        (lambda: httpx.WriteError("broken pipe while writing"), ErrorCode.PROVIDER_UNREACHABLE, 502),
        (lambda: httpx.ReadTimeout("timed out reading response"), ErrorCode.PROVIDER_TIMEOUT, 504),
        (lambda: httpx.WriteTimeout("timed out writing request"), ErrorCode.PROVIDER_TIMEOUT, 504),
    ],
)
def test_post_send_exceptions_evict_pool_and_never_replay_even_in_auto_proxy_mode(
    exc_factory: Any, expected_code: ErrorCode, expected_status: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    """In auto+proxy mode post-send errors must NOT replay on direct OR fall back to proxy."""
    post_calls: list[str] = []
    discarded: list[str] = []
    proxy_attempts: list[NetworkPolicy] = []

    class _FailClient:
        is_closed = False

        async def post(self, *_args: Any, **_kwargs: Any) -> httpx.Response:
            post_calls.append("post")
            raise exc_factory()

        async def aclose(self) -> None:
            self.is_closed = True

    async def _fake_get_client(
        self: SharedHttpClientPool, _policy: NetworkPolicy, attempt: Any, *, timeout_sec: float
    ) -> Any:
        if attempt.kind == "proxy":
            proxy_attempts.append(_policy)
        return _FailClient()

    async def _fake_discard(self: SharedHttpClientPool, _policy: NetworkPolicy, attempt: Any) -> None:
        discarded.append(attempt.label)

    monkeypatch.setattr(SharedHttpClientPool, "get_client", _fake_get_client)
    monkeypatch.setattr(SharedHttpClientPool, "discard_client", _fake_discard)

    pool = SharedHttpClientPool()
    policy = NetworkPolicy(
        mode="auto",
        system_proxy_state="proxy",
        system_proxy_url="http://127.0.0.1:7890",
        http_client_pool=pool,
        secret_values_provider=lambda: [TEST_KEY],
    )
    provider = OpenAICompatLLMProvider(
        provider="qwen",
        base_url="https://api.non-loopback-llm.example.com/v1",
        model="qwen-plus",
        api_key=TEST_KEY,
        network_policy=policy,
    )
    budget = LLMCompletionBudget()
    with pytest.raises(AppError) as exc_info:
        _run(provider.complete_chat_response(MESSAGES, budget=budget))
    assert exc_info.value.code == expected_code
    assert exc_info.value.status_code == expected_status
    assert len(post_calls) == 1  # ZERO replay!
    assert proxy_attempts == []  # NEVER proxy fallback after send-phase error
    assert discarded == ["direct"]  # bad pooled connection evicted once
    assert budget.pool_discards == 1
    assert budget.connect_attempts == 1


@pytest.mark.parametrize(
    "exc_factory,expected_code,expected_status",
    [
        (lambda: httpx.ConnectError("connection refused"), ErrorCode.PROVIDER_UNREACHABLE, 502),
        (lambda: httpx.ConnectTimeout("connect timed out"), ErrorCode.PROVIDER_TIMEOUT, 504),
        (lambda: httpx.PoolTimeout("pool acquire timed out"), ErrorCode.PROVIDER_TIMEOUT, 504),
    ],
)
def test_pre_connect_errors_allow_auto_proxy_fallback_and_direct_no_proxy(
    exc_factory: Any, expected_code: ErrorCode, expected_status: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[str] = []
    discards: list[str] = []

    class _Client:
        def __init__(self, kind: str) -> None:
            self.kind = kind
            self.is_closed = False

        async def post(self, *_args: Any, **_kwargs: Any) -> httpx.Response:
            calls.append(self.kind)
            if self.kind == "direct":
                raise exc_factory()
            return _json_response(_ok_payload("via-proxy"))

        async def aclose(self) -> None:
            self.is_closed = True

    async def _fake_get_client(
        self: SharedHttpClientPool, _policy: NetworkPolicy, attempt: Any, *, timeout_sec: float
    ) -> Any:
        return _Client(attempt.kind)

    async def _fake_discard(self: SharedHttpClientPool, _policy: NetworkPolicy, attempt: Any) -> None:
        discards.append(attempt.label)

    monkeypatch.setattr(SharedHttpClientPool, "get_client", _fake_get_client)
    monkeypatch.setattr(SharedHttpClientPool, "discard_client", _fake_discard)

    pool = SharedHttpClientPool()
    auto_policy = NetworkPolicy(
        mode="auto",
        system_proxy_state="proxy",
        system_proxy_url="http://127.0.0.1:7890",
        http_client_pool=pool,
        secret_values_provider=lambda: [TEST_KEY],
    )
    p_auto = OpenAICompatLLMProvider(
        provider="qwen",
        base_url="https://api.non-loopback-llm.example.com/v1",
        model="qwen-plus",
        api_key=TEST_KEY,
        network_policy=auto_policy,
    )
    res = _run(p_auto.complete_chat_response(MESSAGES))
    assert res.content == "via-proxy"
    assert calls == ["direct", "proxy"]
    assert discards == ["direct"]

    # Direct mode has no proxy fallback: fails immediately with the mapped code.
    calls.clear()
    direct_policy = NetworkPolicy(mode="direct", http_client_pool=SharedHttpClientPool())
    p_direct = OpenAICompatLLMProvider(
        provider="qwen",
        base_url="https://api.non-loopback-llm.example.com/v1",
        model="qwen-plus",
        api_key=TEST_KEY,
        network_policy=direct_policy,
    )
    with pytest.raises(AppError) as exc_info:
        _run(p_direct.complete_chat_response(MESSAGES))
    assert exc_info.value.code == expected_code
    assert exc_info.value.status_code == expected_status
    assert calls == ["direct"]


def test_single_request_timeout_capped_at_60_and_remaining_budget(monkeypatch: pytest.MonkeyPatch) -> None:
    timeouts_seen: list[httpx.Timeout] = []
    orig_post = httpx.AsyncClient.post

    async def _spy_post(self: httpx.AsyncClient, *args: Any, **kwargs: Any) -> httpx.Response:
        timeouts_seen.append(kwargs["timeout"])
        return _json_response(_ok_payload("ok"))

    monkeypatch.setattr(httpx.AsyncClient, "post", _spy_post)

    async def _go() -> None:
        pool = SharedHttpClientPool()
        policy = NetworkPolicy(mode="direct", http_client_pool=pool)
        p = OpenAICompatLLMProvider(
            provider="qwen",
            base_url="https://llm.example.com/v1",
            model="qwen-plus",
            api_key=TEST_KEY,
            network_policy=policy,
        )
        try:
            # Large budget + large timeout_ms -> capped at 60s.
            await p.complete_chat_response(MESSAGES, timeout_ms=120000)
            assert timeouts_seen[-1].connect == pytest.approx(60.0, abs=0.05)
            assert timeouts_seen[-1].read == pytest.approx(60.0, abs=0.05)
            # Remaining budget smaller than 60 -> per-request timeout equals remaining.
            budget = LLMCompletionBudget(total_budget_s=2.5)
            await p.complete_chat_response(MESSAGES, timeout_ms=120000, budget=budget)
            assert 1.5 < timeouts_seen[-1].read < 2.5
            # [H-2] Pre-connect timer is strictly shorter than wall-clock/read cap so ConnectTimeout surfaces first.
            assert timeouts_seen[-1].connect < timeouts_seen[-1].read
            assert timeouts_seen[-1].connect == pytest.approx(timeouts_seen[-1].read - 0.05, abs=0.005)
        finally:
            await pool.aclose()

    _run(_go())


def test_total_budget_exhausted_before_send_raises_504_with_zero_http_requests(monkeypatch: pytest.MonkeyPatch) -> None:
    sent = 0

    async def _spy_post(self: httpx.AsyncClient, *args: Any, **kwargs: Any) -> httpx.Response:
        nonlocal sent
        sent += 1
        return _json_response(_ok_payload("should-not-happen"))

    monkeypatch.setattr(httpx.AsyncClient, "post", _spy_post)

    async def _go() -> None:
        pool = SharedHttpClientPool()
        policy = NetworkPolicy(mode="direct", http_client_pool=pool)
        p = OpenAICompatLLMProvider(
            provider="qwen",
            base_url="https://llm.example.com/v1",
            model="qwen-plus",
            api_key=TEST_KEY,
            network_policy=policy,
        )
        budget = LLMCompletionBudget(total_budget_s=0.03)
        time.sleep(0.06)
        try:
            with pytest.raises(AppError) as exc_info:
                await p.complete_chat_response(MESSAGES, budget=budget)
            assert exc_info.value.status_code == 504
            assert exc_info.value.code == ErrorCode.PROVIDER_TIMEOUT
            assert exc_info.value.details["network"]["stage"] == "total_budget"
            assert sent == 0
        finally:
            await pool.aclose()

    _run(_go())


# ---------------------------------------------------------------------------
# AC-2: real local loopback HTTP server (NO injected transport) - keep-alive & no stale replay
# ---------------------------------------------------------------------------


async def _serve_loopback(handler: Any) -> tuple[asyncio.AbstractServer, str, list[int], list[dict[str, Any]]]:
    accepted_ports: list[int] = []
    records: list[dict[str, Any]] = []

    async def _on_client(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        peer = writer.get_extra_info("peername")
        client_port = peer[1] if isinstance(peer, tuple) else -1
        accepted_ports.append(client_port)
        try:
            while True:
                try:
                    raw_head = await reader.readuntil(b"\r\n\r\n")
                except (asyncio.IncompleteReadError, asyncio.LimitOverrunError):
                    break
                lines = raw_head.decode("latin-1").split("\r\n")
                path = lines[0].split(" ")[1] if len(lines[0].split(" ")) > 1 else "/"
                headers = {}
                for line in lines[1:]:
                    if ":" in line:
                        k, v = line.split(":", 1)
                        headers[k.strip().lower()] = v.strip()
                clen = int(headers.get("content-length", "0"))
                body_bytes = await reader.readexactly(clen) if clen else b""
                body_json = json.loads(body_bytes.decode("utf-8")) if body_bytes else None
                records.append(
                    {"client_port": client_port, "path": path, "body": body_json}
                )
                action = await handler(len(records), body_json)
                if action is None:
                    # Abrupt close without HTTP response (simulates stale/broken socket).
                    writer.close()
                    await writer.wait_closed()
                    return
                status, payload = action
                if isinstance(payload, (dict, list)):
                    content = json.dumps(payload).encode("utf-8")
                    ctype = "application/json"
                else:
                    content = bytes(payload)
                    ctype = "application/octet-stream"
                reason = "OK" if status == 200 else "Bad Request"
                resp_head = (
                    f"HTTP/1.1 {status} {reason}\r\n"
                    f"Content-Type: {ctype}\r\n"
                    f"Content-Length: {len(content)}\r\n"
                    f"Connection: keep-alive\r\n\r\n"
                ).encode("latin-1")
                writer.write(resp_head + content)
                await writer.drain()
        finally:
            if not writer.is_closing():
                writer.close()
                try:
                    await writer.wait_closed()
                except Exception:
                    pass

    server = await asyncio.start_server(_on_client, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1] if server.sockets else 0
    return server, f"http://127.0.0.1:{port}/v1", accepted_ports, records


def test_loopback_real_http_connection_reuse_and_remote_disconnect_zero_replay() -> None:
    drop_next = False

    async def _go() -> None:
        nonlocal drop_next

        async def _handler(index: int, body: dict[str, Any]):
            if drop_next:
                return None  # close TCP without response -> RemoteProtocolError
            return 200, _ok_payload('{"items":[{"n":1}]}')

        server, base_url, accepted_ports, records = await _serve_loopback(_handler)
        pool = SharedHttpClientPool()
        policy = NetworkPolicy(
            mode="direct",
            http_client_pool=pool,
            secret_values_provider=lambda: [TEST_KEY],
        )
        # Explicitly NO transport injected (self._transport is None).
        provider = OpenAICompatLLMProvider(
            provider="qwen",
            base_url=base_url,
            model="qwen-plus",
            api_key=TEST_KEY,
            network_policy=policy,
        )
        assert provider._transport is None
        try:
            # 1. Connection reuse across 3 sequential windows on real HTTP/1.1 keep-alive.
            for _ in range(3):
                res = await provider.complete_chat_response(
                    MESSAGES, response_format={"type": "json_object"}
                )
                assert res.is_mock is False
            assert len(records) == 3
            assert all(r["body"]["stream"] is False for r in records)
            assert len(accepted_ports) == 1, f"expected 1 accepted TCP socket, got {accepted_ports}"
            assert len({r["client_port"] for r in records}) == 1, (
                f"expected one reused TCP client port, got {[r['client_port'] for r in records]}"
            )
            assert pool.cached_count() == 1

            # 2. Server drops socket without response -> RemoteProtocolError, ZERO replay!
            drop_next = True
            records_before = len(records)
            with pytest.raises(AppError) as exc_info:
                await provider.complete_chat_response(MESSAGES)
            assert exc_info.value.code == ErrorCode.PROVIDER_UNREACHABLE
            assert exc_info.value.status_code == 502
            # Give any hypothetical stray replay a moment to arrive, then assert none did.
            await asyncio.sleep(0.05)
            assert len(records) == records_before + 1, "RemoteProtocolError must never be replayed"
            assert pool.cached_count() == 0, "bad pooled connection must be discarded"

            # 3. Next independent call establishes a fresh connection and succeeds.
            drop_next = False
            res_after = await provider.complete_chat_response(MESSAGES)
            assert res_after.content is not None
            assert pool.cached_count() == 1
        finally:
            await pool.aclose()
            server.close()
            await server.wait_closed()

    _run(_go())


def test_loopback_real_http_format_retry_and_401_mapping() -> None:
    async def _go() -> None:
        async def _handler(_index: int, body: dict[str, Any]):
            if body.get("response_format") is not None:
                return 400, {
                    "error": {
                        "message": "Invalid parameter: response_format is not supported on this endpoint",
                        "param": "response_format",
                    }
                }
            return 200, _ok_payload('{"items":[]}')

        server, base_url, _ports, records = await _serve_loopback(_handler)
        pool = SharedHttpClientPool()
        policy = NetworkPolicy(
            mode="direct",
            http_client_pool=pool,
            secret_values_provider=lambda: [TEST_KEY],
        )
        provider = OpenAICompatLLMProvider(
            provider="ollama-local",
            base_url=base_url,
            model="local-json",
            api_key=TEST_KEY,
            network_policy=policy,
        )
        try:
            res = await provider.complete_chat_response(
                MESSAGES, response_format={"type": "json_object"}
            )
            assert res.content == '{"items":[]}'
            assert len(records) == 2
            assert records[0]["client_port"] == records[1]["client_port"]  # HTTP error keeps healthy conn
        finally:
            await pool.aclose()
            server.close()
            await server.wait_closed()

    _run(_go())


def test_loopback_real_http_timeout_is_504_and_loopback_bypasses_custom_proxy() -> None:
    async def _go() -> None:
        async def _handler(index: int, _body: dict[str, Any]):
            if index == 1:
                await asyncio.sleep(0.4)
            return 200, _ok_payload('{"items":[]}')

        server, base_url, _ports, records = await _serve_loopback(_handler)
        pool = SharedHttpClientPool()
        # Custom proxy configured to an unreachable port, but loopback must bypass it (proxy isolation).
        policy = NetworkPolicy(
            mode="custom",
            proxy_url="http://127.0.0.1:1",
            http_client_pool=pool,
            secret_values_provider=lambda: [TEST_KEY],
        )
        provider = OpenAICompatLLMProvider(
            provider="qwen",
            base_url=base_url,
            model="qwen-plus",
            api_key=TEST_KEY,
            network_policy=policy,
        )
        try:
            # Request 1: server sleeps 0.4s while per-request timeout is 0.12s -> TimeoutError / ReadTimeout 504, 1 send.
            with pytest.raises(AppError) as exc_info:
                await provider.complete_chat_response(MESSAGES, timeout_ms=120)
            assert exc_info.value.status_code == 504
            assert exc_info.value.code == ErrorCode.PROVIDER_TIMEOUT
            assert exc_info.value.details["network"]["stage"] == "timeout"
            assert exc_info.value.details["network"]["proxy_used"] is False
            await asyncio.sleep(0.05)
            assert len(records) == 1  # zero replay on real socket timeout
            assert pool.cached_count() == 0

            # Request 2: fast response bypasses broken custom proxy via loopback direct rule.
            res = await provider.complete_chat_response(MESSAGES)
            assert res.content is not None
        finally:
            await pool.aclose()
            server.close()
            await server.wait_closed()

    _run(_go())


def test_monotonic_budget_cuts_off_trickling_body_over_loopback() -> None:
    """Even if upstream trickles bytes continuously (never idle-timeout), total budget bounds send."""

    async def _go() -> None:
        server: asyncio.AbstractServer | None = None

        async def _on_client(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
            try:
                head = await reader.readuntil(b"\r\n\r\n")
                headers = head.decode("latin-1").split("\r\n")
                clen = 0
                for line in headers:
                    if line.lower().startswith("content-length:"):
                        clen = int(line.split(":", 1)[1].strip())
                if clen:
                    await reader.readexactly(clen)
                payload = b'{"choices":[{"message":{"role":"assistant","content":"' + b"x" * 400
                writer.write(
                    (
                        f"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n"
                        f"Content-Length: 5000\r\nConnection: close\r\n\r\n"
                    ).encode("latin-1")
                    + payload
                )
                await writer.drain()
                for _ in range(40):
                    writer.write(b"x")
                    await writer.drain()
                    await asyncio.sleep(0.03)
            except Exception:
                pass
            finally:
                writer.close()

        server = await asyncio.start_server(_on_client, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1] if server.sockets else 0
        pool = SharedHttpClientPool()
        policy = NetworkPolicy(
            mode="direct", http_client_pool=pool, secret_values_provider=lambda: [TEST_KEY]
        )
        provider = OpenAICompatLLMProvider(
            provider="qwen",
            base_url=f"http://127.0.0.1:{port}/v1",
            model="qwen-plus",
            api_key=TEST_KEY,
            network_policy=policy,
        )
        budget = LLMCompletionBudget(total_budget_s=0.25)
        start = time.monotonic()
        try:
            with pytest.raises(AppError) as exc_info:
                await provider.complete_chat_response(MESSAGES, budget=budget)
            elapsed = time.monotonic() - start
            assert exc_info.value.status_code == 504
            assert exc_info.value.code == ErrorCode.PROVIDER_TIMEOUT
            # Note: on Windows ProactorEventLoop, cancelled socket cleanup can lag the deadline;
            # contract guarantees are 504 + single send (no retry) + pool eviction.
            assert elapsed < 10.0
            assert budget.connect_attempts == 1
            assert budget.pool_discards == 1
        finally:
            await pool.aclose()
            server.close()
            await server.wait_closed()

    _run(_go())


# ---------------------------------------------------------------------------
# Round-2 Review Rework Regressions (H-1, H-2, M-1, M-2, L-1, L-2)
# ---------------------------------------------------------------------------


def test_h1_proxy_timeout_maps_to_502_network_proxy_failed() -> None:
    """Hanging custom proxy timeout must return 502 NETWORK_PROXY_FAILED, never 504 PROVIDER_TIMEOUT."""

    async def _go() -> None:
        connections = 0

        async def _hang_proxy(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
            nonlocal connections
            connections += 1
            try:
                await reader.read(4096)
                await asyncio.sleep(1.0)
            except Exception:
                pass
            finally:
                writer.close()

        proxy_server = await asyncio.start_server(_hang_proxy, "127.0.0.1", 0)
        proxy_port = proxy_server.sockets[0].getsockname()[1] if proxy_server.sockets else 0
        pool = SharedHttpClientPool()
        policy = NetworkPolicy(
            mode="custom",
            proxy_url=f"http://127.0.0.1:{proxy_port}",
            http_client_pool=pool,
            secret_values_provider=lambda: [TEST_KEY],
        )
        provider = OpenAICompatLLMProvider(
            provider="qwen",
            base_url="https://api.non-loopback-llm.example.com/v1",
            model="qwen-plus",
            api_key=TEST_KEY,
            network_policy=policy,
        )
        budget = LLMCompletionBudget()
        try:
            with pytest.raises(AppError) as exc_info:
                await provider.complete_chat_response(MESSAGES, timeout_ms=100, budget=budget)
            err = exc_info.value
            assert err.status_code == 502
            assert err.code == ErrorCode.NETWORK_PROXY_FAILED
            assert err.details["network"]["proxy_used"] is True
            assert err.details["network"]["stage"] == "timeout"
            assert "0ms" not in err.message
            assert connections == 1  # zero replay
            assert budget.connect_attempts == 1
            assert budget.pool_discards == 1
        finally:
            await pool.aclose()
            proxy_server.close()
            await proxy_server.wait_closed()

    _run(_go())


def test_h2_delayed_connect_timeout_surfaces_before_wait_for_and_falls_back_to_proxy(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """When connect hangs past httpx connect timeout (< wait_for cap), ConnectTimeout triggers auto proxy fallback."""
    attempts_seen: list[str] = []

    class _DelayedConnectClient:
        def __init__(self, is_proxy: bool) -> None:
            self._is_proxy = is_proxy

        async def post(self, _url: str, *, headers: Any, timeout: Any, json: Any) -> httpx.Response:
            _ = (headers, json)
            attempts_seen.append("proxy" if self._is_proxy else "direct")
            if not self._is_proxy:
                # Honor the connect timeout passed by complete_chat_response (strictly < wait_for).
                assert isinstance(timeout, httpx.Timeout)
                assert timeout.connect is not None and timeout.read is not None
                assert timeout.connect < timeout.read
                await asyncio.sleep(timeout.connect)
                raise httpx.ConnectTimeout("simulated delayed TCP connect timeout")
            return httpx.Response(200, json=_ok_payload('{"items":[]}'))

    async def _fake_get_client(self: SharedHttpClientPool, policy: NetworkPolicy, attempt: Any, *, timeout_sec: float) -> Any:
        _ = (self, policy, timeout_sec)
        return _DelayedConnectClient(is_proxy=(attempt.kind == "proxy"))

    async def _fake_discard(self: SharedHttpClientPool, policy: NetworkPolicy, attempt: Any) -> None:
        _ = (self, policy, attempt)

    monkeypatch.setattr(SharedHttpClientPool, "get_client", _fake_get_client)
    monkeypatch.setattr(SharedHttpClientPool, "discard_client", _fake_discard)

    pool = SharedHttpClientPool()
    policy = NetworkPolicy(
        mode="auto",
        system_proxy_state="proxy",
        system_proxy_url="http://127.0.0.1:7890",
        http_client_pool=pool,
        secret_values_provider=lambda: [TEST_KEY],
    )
    provider = OpenAICompatLLMProvider(
        provider="qwen",
        base_url="https://api.non-loopback-llm.example.com/v1",
        model="qwen-plus",
        api_key=TEST_KEY,
        network_policy=policy,
    )
    budget = LLMCompletionBudget()
    res = _run(provider.complete_chat_response(MESSAGES, timeout_ms=200, budget=budget))
    assert res.content == '{"items":[]}'
    assert attempts_seen == ["direct", "proxy"]
    assert budget.connect_attempts == 2
    assert budget.pool_discards == 1


def _make_provider(transport: httpx.AsyncBaseTransport) -> OpenAICompatLLMProvider:
    policy = NetworkPolicy(
        mode="direct",
        secret_values_provider=lambda: [TEST_KEY],
    )
    return OpenAICompatLLMProvider(
        provider="qwen",
        base_url="https://api.non-loopback-llm.example.com/v1",
        model="qwen-plus",
        api_key=TEST_KEY,
        network_policy=policy,
        transport=transport,
    )


def test_m1_dashscope_missing_json_word_400_does_not_trigger_format_retry() -> None:
    """Generic 'Invalid parameter' with response_format mention must NOT trigger format retry."""
    calls = 0

    def _handler(_request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(
            400,
            json={
                "error": {
                    "code": "InvalidParameter",
                    "message": (
                        "Invalid parameter: messages must contain the word 'json' in some form, "
                        "to use response_format of type json_object."
                    ),
                }
            },
        )

    provider = _make_provider(httpx.MockTransport(_handler))
    budget = LLMCompletionBudget()
    with pytest.raises(AppError) as exc_info:
        _run(
            provider.complete_chat_response(
                MESSAGES,
                response_format={"type": "json_object"},
                budget=budget,
            )
        )
    assert exc_info.value.status_code == 502
    assert calls == 1
    assert budget.format_retries == 0
    assert budget.plain_format_mode is False


@pytest.mark.parametrize(
    "raw_usage,expected",
    [
        ({"prompt_tokens": 12, "completion_tokens": 8, "total_tokens": 20}, {"prompt_tokens": 12, "completion_tokens": 8, "total_tokens": 20}),
        ({"prompt_tokens": True, "completion_tokens": False, "total_tokens": 5}, {"total_tokens": 5}),
        ({"prompt_tokens": -1, "completion_tokens": "10", "total_tokens": 3.5}, None),
        ({"prompt_tokens": True, "extra": {"nested": 1}}, None),
        ("not-a-dict", None),
        (None, None),
    ],
)
def test_m2_usage_sanitization_drops_invalid_token_values(
    raw_usage: Any, expected: dict[str, int] | None
) -> None:
    def _handler(_request: httpx.Request) -> httpx.Response:
        payload = _ok_payload('{"items":[]}')
        payload["usage"] = raw_usage
        return httpx.Response(200, json=payload)

    provider = _make_provider(httpx.MockTransport(_handler))
    res = _run(provider.complete_chat_response(MESSAGES))
    assert res.usage == expected


@pytest.mark.parametrize(
    "finish_reason,refusal",
    [
        ("CONTENT_FILTER", None),
        ("REFUSAL", None),
        ("stop", True),
        ("stop", {"reason": "policy"}),
    ],
)
def test_l1_case_insensitive_finish_reason_and_non_string_refusal_rejected(
    finish_reason: str, refusal: Any
) -> None:
    def _handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "index": 0,
                        "finish_reason": finish_reason,
                        "message": {"role": "assistant", "content": '{"items":[]}', "refusal": refusal},
                    }
                ]
            },
        )

    provider = _make_provider(httpx.MockTransport(_handler))
    with pytest.raises(AppError) as exc_info:
        _run(provider.complete_chat_response(MESSAGES))
    assert exc_info.value.status_code == 502
    assert exc_info.value.code == ErrorCode.PROVIDER_UNREACHABLE
    assert exc_info.value.details.get("reason") == "provider_refusal"


def test_l2_pool_discards_connect_attempts_and_mock_parity() -> None:
    # 1. Custom transport (no real pool) must NOT increment pool_discards.
    def _boom(_request: httpx.Request) -> httpx.Response:
        raise httpx.RemoteProtocolError("drop")

    provider = _make_provider(httpx.MockTransport(_boom))
    budget = LLMCompletionBudget()
    with pytest.raises(AppError):
        _run(provider.complete_chat_response(MESSAGES, budget=budget))
    assert budget.connect_attempts == 1
    assert budget.pool_discards == 0

    # 2. Invalid proxy configuration failing in acquire_async_client must NOT increment connect_attempts.
    bad_policy = NetworkPolicy(
        mode="custom",
        proxy_url="",
        secret_values_provider=lambda: [TEST_KEY],
    )
    bad_provider = OpenAICompatLLMProvider(
        provider="qwen",
        base_url="https://api.non-loopback-llm.example.com/v1",
        model="qwen-plus",
        api_key=TEST_KEY,
        network_policy=bad_policy,
    )
    bad_budget = LLMCompletionBudget()
    with pytest.raises(AppError) as bad_exc:
        _run(bad_provider.complete_chat_response(MESSAGES, budget=bad_budget))
    assert bad_exc.value.status_code in (400, 502)
    assert bad_budget.connect_attempts == 0
    assert bad_budget.pool_discards == 0

    # 3. MockLLMProvider parity: multimodal array -> 422; exhausted budget -> 504.
    mock = MockLLMProvider()
    with pytest.raises(AppError) as mm_exc:
        _run(
            mock.complete_chat_response(
                [{"role": "user", "content": [{"type": "text", "text": "hi"}]}]
            )
        )
    assert mm_exc.value.status_code == 422
    assert mm_exc.value.code == ErrorCode.VALIDATION_ERROR

    expired_budget = LLMCompletionBudget(total_budget_s=0.0)
    with pytest.raises(AppError) as exp_exc:
        _run(mock.complete_chat_response(MESSAGES, budget=expired_budget))
    assert exp_exc.value.status_code == 504
    assert exp_exc.value.code == ErrorCode.PROVIDER_TIMEOUT
    assert expired_budget.window_requests == 0
