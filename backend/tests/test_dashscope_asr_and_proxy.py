"""Unit tests for DashScope real-time ASR provider, SOCKS proxy fallback, and DashScope embedding batch size."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import httpx
import pytest

from app.core.errors import AppError, ErrorCode
from app.core.network import NetworkPolicy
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
        words: list[dict[str, Any]] | None = None,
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
                                **({"words": words} if words is not None else {}),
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


def test_dashscope_words_and_meeting_timeline_offset_mapping() -> None:
    async def _run() -> None:
        fake_ws = _FakeDashScopeWS()

        async def _connector(url: str, headers: dict[str, str], timeout: float) -> Any:
            return fake_ws

        events: list[ASRTranscriptEvent] = []

        async def _on_transcript(evt: ASRTranscriptEvent) -> None:
            events.append(evt)

        provider = DashScopeASRProvider(
            api_key="sk-stream-key",
            model="paraformer-realtime-v2",
            ws_connector=_connector,
        )
        session = provider.create_session(
            channel="loopback",
            on_transcript=_on_transcript,
        )
        await session.start()
        run_task = json.loads(fake_ws.sent[0])
        params = run_task["payload"]["parameters"]
        assert params["semantic_punctuation_enabled"] is False
        assert params["punctuation_prediction_enabled"] is True
        assert params["max_sentence_silence"] == 500

        # The meeting timeline already advanced 4s before this ASR task's first byte.
        await session.send_frame(b"\x01\x02" * 160, timeline_ms=4000)
        await fake_ws.push_sentence(
            text="先确认口径。",
            sentence_end=True,
            begin_time=100,
            end_time=900,
            words=[
                {"text": "先", "begin_time": 100, "end_time": 300, "punctuation": ""},
                {"text": "确认", "begin_time": 300, "end_time": 600, "punctuation": ""},
                {"text": "口径", "begin_time": 600, "end_time": 900, "punctuation": "。"},
            ],
        )
        await asyncio.sleep(0.05)
        await session.stop()

        assert len(events) == 1
        evt = events[0]
        assert evt.start_ms == 4100
        assert evt.end_ms == 4900
        assert [(w.text, w.start_ms, w.end_ms, w.punctuation) for w in evt.words] == [
            ("先", 4100, 4300, ""),
            ("确认", 4300, 4600, ""),
            ("口径", 4600, 4900, "。"),
        ]

    asyncio.run(_run())


def test_dashscope_reconnect_reanchors_timeline_to_replayed_buffer() -> None:
    async def _run() -> None:
        first_ws = _FakeDashScopeWS()
        second_ws = _FakeDashScopeWS()
        sockets = [first_ws, second_ws]

        async def _connector(url: str, headers: dict[str, str], timeout: float) -> Any:
            _ = url, headers, timeout
            return sockets.pop(0)

        events: list[ASRTranscriptEvent] = []

        async def _on_transcript(evt: ASRTranscriptEvent) -> None:
            events.append(evt)

        provider = DashScopeASRProvider(
            api_key="sk-stream-key",
            ws_connector=_connector,
        )
        session = provider.create_session(
            channel="loopback",
            on_transcript=_on_transcript,
        )
        await session.start()
        await session.send_frame(b"\x01\x02" * 160, timeline_ms=4000)
        assert session._task_base_timeline_ms == 4000

        # Simulate a dropped task: the next task starts at the first replayed frame (5.04s).
        session._task_base_timeline_ms = None
        session._ring_buffer.push(b"\x03\x04" * 160, 5040)
        await session._connect_once()
        assert session._task_base_timeline_ms == 5040

        await second_ws.push_sentence(
            text="重连后的句子。",
            sentence_end=True,
            begin_time=0,
            end_time=500,
        )
        await asyncio.sleep(0.05)
        await session.stop()

        assert len(events) == 1
        assert events[0].start_ms == 5040
        assert events[0].end_ms == 5540

    asyncio.run(_run())


def test_openai_compat_direct_policy_and_dashscope_embedding_batch_size() -> None:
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

        llm = OpenAICompatLLMProvider(
            provider="qwen",
            base_url="https://dashscope.aliyuncs.com/compatible-mode/v1",
            model="qwen-plus",
            api_key="sk-test-123",
            network_policy=NetworkPolicy(mode="direct"),
            transport=transport,
        )
        probe = await llm.test_connectivity()
        assert probe.ok is True
        assert probe.is_mock is False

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
            network_policy=NetworkPolicy(mode="direct"),
            transport=transport,
        )
        result = await embed.embed_texts([f"chunk-{i}" for i in range(25)])
        assert len(result.vectors) == 25
        assert result.dim == 3
        assert batch_sizes_seen == [10, 10, 5]

    asyncio.run(_run())


def test_dashscope_ws_uses_explicit_custom_proxy_without_env_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:1")
    monkeypatch.setenv("HTTPS_PROXY", "http://127.0.0.1:1")
    monkeypatch.setenv("ALL_PROXY", "http://127.0.0.1:1")

    async def _run() -> None:
        fake_ws = _FakeDashScopeWS()
        seen_proxy: list[str | None] = []

        async def _connector(
            url: str,
            headers: dict[str, str],
            timeout: float,
            proxy_url: str | None,
        ) -> Any:
            _ = url, headers, timeout
            seen_proxy.append(proxy_url)
            return fake_ws

        policy = NetworkPolicy(
            mode="custom",
            proxy_url="http://127.0.0.1:7890",
            proxy_username="proxy-user",
            proxy_password="proxy-pass",
        )
        provider = DashScopeASRProvider(
            api_key="sk-valid-key",
            network_policy=policy,
            ws_connector=_connector,
        )
        result = await provider.test_connectivity(timeout_ms=3000)
        assert result.ok is True
        assert seen_proxy == ["http://proxy-user:proxy-pass@127.0.0.1:7890"]

    asyncio.run(_run())


def test_dashscope_ws_does_not_retry_auth_failures_but_retries_network_failures() -> None:
    async def _run() -> None:
        calls: list[str | None] = []

        class _Fake401Error(Exception):
            status_code = 401

        async def _auth_connector(
            url: str,
            headers: dict[str, str],
            timeout: float,
            proxy_url: str | None,
        ) -> Any:
            _ = url, headers, timeout
            calls.append(proxy_url)
            raise _Fake401Error("HTTP 401")

        auth_policy = NetworkPolicy(
            mode="auto",
            system_proxy_state="proxy",
            system_proxy_url="http://127.0.0.1:7890",
        )
        auth_provider = DashScopeASRProvider(
            api_key="sk-bad",
            network_policy=auth_policy,
            ws_connector=_auth_connector,
        )
        with pytest.raises(AppError) as auth_exc:
            await auth_provider.test_connectivity(timeout_ms=1000)
        assert auth_exc.value.code == ErrorCode.PROVIDER_AUTH_FAILED
        assert calls == [None]

        calls.clear()
        fake_ws = _FakeDashScopeWS()

        async def _network_then_ok_connector(
            url: str,
            headers: dict[str, str],
            timeout: float,
            proxy_url: str | None,
        ) -> Any:
            _ = url, headers, timeout
            calls.append(proxy_url)
            if len(calls) == 1:
                raise OSError("getaddrinfo failed")
            return fake_ws

        retry_provider = DashScopeASRProvider(
            api_key="sk-good",
            network_policy=auth_policy,
            ws_connector=_network_then_ok_connector,
        )
        result = await retry_provider.test_connectivity(timeout_ms=1000)
        assert result.ok is True
        assert calls == [None, "http://127.0.0.1:7890"]

    asyncio.run(_run())


def test_dashscope_ws_missing_socks_dependency_is_proxy_failure_not_unreachable() -> None:
    async def _run() -> None:
        async def _connector(
            url: str,
            headers: dict[str, str],
            timeout: float,
            proxy_url: str | None,
        ) -> Any:
            _ = url, headers, timeout, proxy_url
            raise ImportError("Using SOCKS proxy, but the 'python-socks' package is not installed.")

        provider = DashScopeASRProvider(
            api_key="sk-test",
            network_policy=NetworkPolicy(
                mode="custom",
                proxy_url="socks5://127.0.0.1:1080",
            ),
            ws_connector=_connector,
        )
        with pytest.raises(AppError) as exc:
            await provider.test_connectivity(timeout_ms=1000)
        assert exc.value.code == ErrorCode.NETWORK_PROXY_FAILED
        assert exc.value.details["network"]["stage"] == "config"

    asyncio.run(_run())
