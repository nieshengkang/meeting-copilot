"""Unit tests for DashScope real-time ASR provider, SOCKS proxy fallback, and DashScope embedding batch size."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import httpx
import pytest

from app.core.errors import AppError, ErrorCode
from app.core.secrets import InMemorySecretStore
from app.providers.base import ASRTranscriptEvent
from app.providers.dashscope_asr import (
    DEFAULT_DASHSCOPE_ASR_MODEL,
    DashScopeASRProvider,
    normalize_dashscope_asr_model,
)
from app.providers.openai_compat import (
    DASHSCOPE_EMBEDDING_BATCH_SIZE,
    OpenAICompatEmbeddingProvider,
    OpenAICompatLLMProvider,
    _resolve_embedding_batch_size,
)
from app.providers.registry import ProviderRegistry


class _FakeDashScopeWS:
    """In-memory fake WebSocket mimicking DashScope duplex inference protocol."""

    def __init__(self, *, fail_on_run_task: tuple[str, str] | None = None) -> None:
        self.sent: list[Any] = []
        self._incoming: asyncio.Queue[str | None] = asyncio.Queue()
        self.closed = False
        self._fail_on_run_task = fail_on_run_task
        self.task_id: str | None = None

    async def send(self, data: Any) -> None:
        self.sent.append(data)
        if isinstance(data, str):
            msg = json.loads(data)
            header = msg.get("header", {})
            action = header.get("action")
            task_id = header.get("task_id", "")
            if action == "run-task":
                self.task_id = task_id
                if self._fail_on_run_task is not None:
                    code, err_msg = self._fail_on_run_task
                    await self._incoming.put(
                        json.dumps(
                            {
                                "header": {
                                    "task_id": task_id,
                                    "event": "task-failed",
                                    "error_code": code,
                                    "error_message": err_msg,
                                },
                                "payload": {},
                            }
                        )
                    )
                else:
                    await self._incoming.put(
                        json.dumps(
                            {
                                "header": {"task_id": task_id, "event": "task-started"},
                                "payload": {},
                            }
                        )
                    )
            elif action == "finish-task":
                await self._incoming.put(
                    json.dumps(
                        {
                            "header": {"task_id": task_id, "event": "task-finished"},
                            "payload": {},
                        }
                    )
                )

    async def push_sentence(
        self,
        *,
        text: str,
        sentence_end: bool,
        begin_time: int,
        end_time: int,
    ) -> None:
        await self._incoming.put(
            json.dumps(
                {
                    "header": {"task_id": self.task_id or "t1", "event": "result-generated"},
                    "payload": {
                        "output": {
                            "sentence": {
                                "text": text,
                                "sentence_end": sentence_end,
                                "begin_time": begin_time,
                                "end_time": end_time,
                            }
                        }
                    },
                }
            )
        )

    async def recv(self) -> str | None:
        return await self._incoming.get()

    async def close(self) -> None:
        self.closed = True
        await self._incoming.put(None)


def test_normalize_dashscope_model_and_registry_routing() -> None:
    assert normalize_dashscope_asr_model("") == DEFAULT_DASHSCOPE_ASR_MODEL
    assert normalize_dashscope_asr_model("16k_zh") == DEFAULT_DASHSCOPE_ASR_MODEL
    assert normalize_dashscope_asr_model("bigmodel") == DEFAULT_DASHSCOPE_ASR_MODEL
    assert normalize_dashscope_asr_model("fun-asr-realtime") == "fun-asr-realtime"

    secrets = InMemorySecretStore()
    secrets.sync(
        update_asr=True,
        asr_secret_id="__dashscope_api_key__",
        asr_secret_key="sk-dashscope-secret-999",
    )
    assert secrets.has_asr_credentials() is True
    assert "__dashscope_api_key__" not in secrets.iter_secret_values()
    assert "sk-dashscope-secret-999" in secrets.iter_secret_values()

    registry = ProviderRegistry()
    provider = registry.resolve_asr(
        {"asr": {"provider": "dashscope", "engine": "16k_zh", "hotwords_enabled": True}},
        secrets,
    )
    assert isinstance(provider, DashScopeASRProvider)
    assert provider.is_mock is False


def test_dashscope_asr_connectivity_success_and_auth_failures() -> None:
    async def _run() -> None:
        # 1. Missing API key -> 400 PROVIDER_NOT_CONFIGURED
        p_missing = DashScopeASRProvider(api_key=None)
        with pytest.raises(AppError) as exc_missing:
            await p_missing.test_connectivity()
        assert exc_missing.value.code == ErrorCode.PROVIDER_NOT_CONFIGURED

        # 2. Successful run-task -> task-started -> finish-task
        fake_ws = _FakeDashScopeWS()
        seen_headers: dict[str, str] = {}

        async def _connector(url: str, headers: dict[str, str], timeout: float) -> Any:
            seen_headers.update(headers)
            return fake_ws

        p_ok = DashScopeASRProvider(
            api_key="sk-valid-key",
            model="paraformer-realtime-v2",
            ws_connector=_connector,
        )
        res = await p_ok.test_connectivity(timeout_ms=3000)
        assert res.ok is True
        assert res.is_mock is False
        assert res.provider == "dashscope"
        assert seen_headers["Authorization"] == "bearer sk-valid-key"
        assert fake_ws.closed is True
        assert len(fake_ws.sent) == 2
        assert json.loads(fake_ws.sent[0])["header"]["action"] == "run-task"
        assert json.loads(fake_ws.sent[1])["header"]["action"] == "finish-task"

        # 3. HTTP 401 rejected during WS handshake -> PROVIDER_AUTH_FAILED
        class _Fake401Error(Exception):
            status_code = 401

        async def _reject_401(url: str, headers: dict[str, str], timeout: float) -> Any:
            raise _Fake401Error("HTTP 401")

        p_401 = DashScopeASRProvider(api_key="sk-bad", ws_connector=_reject_401)
        with pytest.raises(AppError) as exc_401:
            await p_401.test_connectivity()
        assert exc_401.value.code == ErrorCode.PROVIDER_AUTH_FAILED

        # 4. Server emits task-failed InvalidApiKey -> PROVIDER_AUTH_FAILED
        fake_fail_ws = _FakeDashScopeWS(fail_on_run_task=("InvalidApiKey", "API key invalid"))

        async def _fail_connector(url: str, headers: dict[str, str], timeout: float) -> Any:
            return fake_fail_ws

        p_fail = DashScopeASRProvider(api_key="sk-bad", ws_connector=_fail_connector)
        with pytest.raises(AppError) as exc_fail:
            await p_fail.test_connectivity()
        assert exc_fail.value.code == ErrorCode.PROVIDER_AUTH_FAILED

    asyncio.run(_run())


def test_dashscope_asr_streaming_session_partial_final_and_finish() -> None:
    async def _run() -> None:
        fake_ws = _FakeDashScopeWS()

        async def _connector(url: str, headers: dict[str, str], timeout: float) -> Any:
            return fake_ws

        events: list[ASRTranscriptEvent] = []
        statuses: list[tuple[str, str]] = []

        async def _on_transcript(evt: ASRTranscriptEvent) -> None:
            events.append(evt)

        async def _on_status(ch: str, st: str) -> None:
            statuses.append((ch, st))

        provider = DashScopeASRProvider(
            api_key="sk-stream-key",
            model="paraformer-realtime-v2",
            hotwords_enabled=True,
            ws_connector=_connector,
        )
        session = provider.create_session(
            channel="loopback",
            on_transcript=_on_transcript,
            on_status=_on_status,
            hotwords=["滚动12个月"],
        )
        await session.start()
        assert session.status == "connected"
        assert session.hotwords == ["滚动12个月"]

        await session.send_frame(b"\x01\x02" * 160)
        await fake_ws.push_sentence(
            text="我们核对一下滚动",
            sentence_end=False,
            begin_time=100,
            end_time=900,
        )
        await fake_ws.push_sentence(
            text="我们核对一下滚动12个月口径",
            sentence_end=True,
            begin_time=100,
            end_time=1800,
        )
        await asyncio.sleep(0.05)
        await session.stop()

        assert len(events) == 2
        assert events[0].is_final is False
        assert events[0].text == "我们核对一下滚动"
        assert events[1].is_final is True
        assert events[1].start_ms == 100
        assert events[1].end_ms == 1800
        assert events[1].is_mock is False
        assert any(isinstance(x, bytes) for x in fake_ws.sent)
        assert any(isinstance(x, str) and '"finish-task"' in x for x in fake_ws.sent)
        assert ("loopback", "closed") in statuses

    asyncio.run(_run())


def test_openai_compat_socks_fallback_and_dashscope_embedding_batch_size(monkeypatch: pytest.MonkeyPatch) -> None:
    assert _resolve_embedding_batch_size("qwen", "https://dashscope.aliyuncs.com/compatible-mode/v1") == DASHSCOPE_EMBEDDING_BATCH_SIZE
    assert _resolve_embedding_batch_size("openai", "https://api.openai.com/v1") == 64

    async def _run() -> None:
        batch_sizes_seen: list[int] = []

        def _handler(request: httpx.Request) -> httpx.Response:
            if request.url.path.endswith("/models"):
                return httpx.Response(200, json={"data": [{"id": "qwen-plus"}]})
            body = json.loads(request.content.decode("utf-8"))
            items = body["input"]
            batch_sizes_seen.append(len(items))
            return httpx.Response(
                200,
                json={"data": [{"index": i, "embedding": [0.1, 0.2, 0.3]} for i in range(len(items))]},
            )

        transport = httpx.MockTransport(_handler)

        # Simulate ImportError on trust_env=True (missing socksio) -> falls back to trust_env=False cleanly
        real_async_client = httpx.AsyncClient
        calls: list[bool] = []

        def _flaky_client(*args: Any, **kwargs: Any) -> httpx.AsyncClient:
            trust_env = bool(kwargs.get("trust_env", True))
            calls.append(trust_env)
            if trust_env:
                raise ImportError("Using SOCKS proxy, but the 'socksio' package is not installed.")
            return real_async_client(*args, **kwargs)

        monkeypatch.setattr(httpx, "AsyncClient", _flaky_client)

        llm = OpenAICompatLLMProvider(
            provider="qwen",
            base_url="https://dashscope.aliyuncs.com/compatible-mode/v1",
            model="qwen-plus",
            api_key="sk-test-123",
            transport=transport,
        )
        probe = await llm.test_connectivity()
        assert probe.ok is True
        assert probe.is_mock is False
        assert calls == [True, False]

        # Non-ASCII key returns structured 400 PROVIDER_AUTH_FAILED instead of 500
        llm_bad_key = OpenAICompatLLMProvider(
            provider="qwen",
            base_url="https://dashscope.aliyuncs.com/compatible-mode/v1",
            model="qwen-plus",
            api_key="sk-中文非法字符",
            transport=transport,
        )
        with pytest.raises(AppError) as exc_bad:
            await llm_bad_key.test_connectivity()
        assert exc_bad.value.code == ErrorCode.PROVIDER_AUTH_FAILED

        # DashScope embedding slices 25 texts into batches of [10, 10, 5]
        embed = OpenAICompatEmbeddingProvider(
            provider="qwen",
            base_url="https://dashscope.aliyuncs.com/compatible-mode/v1",
            model="text-embedding-v4",
            api_key="sk-test-123",
            transport=transport,
        )
        result = await embed.embed_texts([f"chunk-{i}" for i in range(25)])
        assert len(result.vectors) == 25
        assert result.dim == 3
        assert batch_sizes_seen == [10, 10, 5]

    asyncio.run(_run())
