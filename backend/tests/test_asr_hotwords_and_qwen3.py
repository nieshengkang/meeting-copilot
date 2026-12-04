"""Unit tests for 3-tier dynamic hotword aggregation (zero KB body leakage), DashScope Qwen3/speech-biasing, and Tencent inline hotwords (M12-BE-002)."""

from __future__ import annotations

import asyncio
import base64
import json
from typing import Any

import httpx
import pytest

from app.core.errors import AppError, ErrorCode
from app.core.secrets import InMemorySecretStore
from app.domain.realtime.service import RealtimeService
from app.domain.v1enh.service import V1EnhService
from app.providers.base import ASRTranscriptEvent
from app.providers.dashscope_asr import (
    DEFAULT_DASHSCOPE_REALTIME_WS_URL,
    DashScopeASRProvider,
    clear_dashscope_vocabulary_cache,
)
from app.providers.mock import MockAudioCaptureProvider
from app.providers.registry import ProviderRegistry
from app.providers.tencent_asr import (
    TencentRealtimeASRSession,
    build_tencent_asr_ws_url,
    format_tencent_hotword_list,
)
from app.storage.database import Database
from app.storage.explain_repo import ExplainRepository
from app.storage.kb_repo import KBRepository
from app.storage.meeting_repo import MeetingRepository
from app.storage.settings_repo import SettingsRepository, default_settings_dict
from app.storage.v1enh_repo import V1EnhRepository


class _FakeTextWS:
    def __init__(self, incoming: list[str] | None = None) -> None:
        self.sent: list[Any] = []
        self._queue: asyncio.Queue[str | None] = asyncio.Queue()
        for msg in incoming or []:
            self._queue.put_nowait(msg)
        self.closed = False

    def push(self, obj: dict[str, Any] | str | None) -> None:
        if obj is None or isinstance(obj, str):
            self._queue.put_nowait(obj)
        else:
            self._queue.put_nowait(json.dumps(obj, ensure_ascii=False))

    async def send(self, data: Any) -> None:
        self.sent.append(data)

    async def recv(self) -> str | None:
        return await self._queue.get()

    async def close(self) -> None:
        self.closed = True
        self._queue.put_nowait(None)


def test_three_tier_hotwords_aggregation_strictly_excludes_kb_body(tmp_path) -> None:
    db = Database(tmp_path / "hotwords.db")
    db.initialize()
    kb_repo = KBRepository(db)
    meeting_repo = MeetingRepository(db)
    explain_repo = ExplainRepository(db)
    settings_repo = SettingsRepository(db)
    v1enh_repo = V1EnhRepository(db)
    secrets = InMemorySecretStore()
    registry = ProviderRegistry()

    kb_repo.create_kb(
        kb_id="kb_pay",
        name="结算中心知识库",
        description="支付与清结算",
        embedding_provider="mock",
        embedding_model="mock-embed",
        embedding_dim=64,
    )
    secret_body_token = "TOPSECRET_BODY_SENTENCE_NEVER_SEND_9981"
    kb_repo.save_document_with_chunks(
        doc_id="doc_1",
        kb_id="kb_pay",
        filename="跨境清结算网关设计文档_v2.1.pdf",
        version="v2.1",
        file_ext=".pdf",
        file_size=4096,
        file_path=str(tmp_path / "doc_1.pdf"),
        content_md=f"# 1.2 轧差清算引擎（第 3 页）\n{secret_body_token} 内部绝密段落正文。",
        status="ready",
        error_message="",
        enabled=True,
        chunks=[
            (
                "chk_1",
                0,
                "1.2 轧差清算引擎（第 3 页） › Webhook回调幂等",
                f"{secret_body_token} 内部绝密段落正文，含敏感价格策略。",
                60,
            )
        ],
    )

    service = V1EnhService(
        v1enh_repo=v1enh_repo,
        meeting_repo=meeting_repo,
        explain_repo=explain_repo,
        kb_repo=kb_repo,
        settings_repo=settings_repo,
        secret_store=secrets,
        provider_registry=registry,
    )
    service.create_kb_term("kb_pay", term="T+1日终对账", definition="次日对账机制")

    hotwords = service.get_active_hotwords_for_asr(
        kb_ids=["kb_pay"],
        meeting_title="PayGateway多币种路由需求评审",
    )

    assert hotwords[0] == "T+1日终对账"
    assert any("PayGateway" in w for w in hotwords)
    assert any("跨境清结算网关" in w for w in hotwords)
    assert "轧差清算引擎" in hotwords
    assert "Webhook回调幂等" in hotwords
    assert not any("第 3 页" in w or "第3页" in w for w in hotwords)
    joined = " | ".join(hotwords)
    assert secret_body_token not in joined
    assert "内部绝密段落正文" not in joined
    assert "敏感价格策略" not in joined
    assert len(hotwords) <= 100


def test_realtime_service_respects_hotwords_enabled_toggle(tmp_path) -> None:
    async def _run() -> None:
        db = Database(tmp_path / "rt_hw.db")
        db.initialize()
        meeting_repo = MeetingRepository(db)
        settings_repo = SettingsRepository(db)
        secrets = InMemorySecretStore()
        registry = ProviderRegistry()

        provider_calls: list[tuple[Any, Any]] = []

        def fake_hw_provider(kb_ids, meeting_title=None):
            provider_calls.append((kb_ids, meeting_title))
            return ["核心术语A", "SchemaV6"]

        rt = RealtimeService(
            meeting_repo=meeting_repo,
            settings_repo=settings_repo,
            secret_store=secrets,
            provider_registry=registry,
            audio_provider=MockAudioCaptureProvider(),
            runtime_profile="development",
            hotwords_provider=fake_hw_provider,
        )

        cfg = default_settings_dict()
        cfg["asr"]["hotwords_enabled"] = False
        settings_repo.save_settings(cfg)
        await rt.handle_control(action="start", meeting_title="订单重构评审", source_mode="mock")
        assert rt.active_hotwords == []
        assert len(provider_calls) == 0
        await rt.handle_control(action="stop")

        cfg["asr"]["hotwords_enabled"] = True
        settings_repo.save_settings(cfg)
        await rt.handle_control(action="start", meeting_title="订单重构评审", source_mode="mock")
        assert rt.active_hotwords == ["核心术语A", "SchemaV6"]
        assert len(provider_calls) >= 1
        assert provider_calls[0][1] == "订单重构评审"
        await rt.handle_control(action="stop")

    asyncio.run(_run())


def test_dashscope_paraformer_speech_biasing_cache_and_graceful_fallback() -> None:
    async def _run() -> None:
        clear_dashscope_vocabulary_cache()
        http_calls = 0

        def mock_handler(request: httpx.Request) -> httpx.Response:
            nonlocal http_calls
            http_calls += 1
            body = json.loads(request.content.decode("utf-8"))
            assert body["model"] == "speech-biasing"
            assert body["input"]["action"] == "create_vocabulary"
            assert body["input"]["target_model"] == "fun-asr-realtime"
            words = [item["text"] for item in body["input"]["vocabulary"]]
            assert words == ["LanceDB", "反幻觉铁律"]
            return httpx.Response(200, json={"output": {"vocabulary_id": "vocab-mc-888"}})

        transport = httpx.MockTransport(mock_handler)
        ws_list: list[_FakeTextWS] = []

        async def ws_conn(url: str, headers: dict[str, str], open_timeout: float, proxy_url: str | None = None):
            ws = _FakeTextWS([json.dumps({"header": {"event": "task-started"}})])
            ws_list.append(ws)
            return ws

        provider = DashScopeASRProvider(
            model="fun-asr-realtime",
            hotwords_enabled=True,
            api_key="sk-test-dash",
            ws_connector=ws_conn,
            http_transport=transport,
        )

        async def noop_transcript(_evt: ASRTranscriptEvent) -> None:
            return None

        s1 = provider.create_session(
            channel="loopback",
            on_transcript=noop_transcript,
            hotwords=["LanceDB", "反幻觉铁律"],
        )
        await s1.start()
        run_task_1 = json.loads(ws_list[0].sent[0])
        assert run_task_1["payload"]["parameters"]["vocabulary_id"] == "vocab-mc-888"
        assert http_calls == 1
        await s1.stop()

        s2 = provider.create_session(
            channel="mic",
            on_transcript=noop_transcript,
            hotwords=["LanceDB", "反幻觉铁律"],
        )
        await s2.start()
        run_task_2 = json.loads(ws_list[1].sent[0])
        assert run_task_2["payload"]["parameters"]["vocabulary_id"] == "vocab-mc-888"
        assert http_calls == 1
        await s2.stop()

        clear_dashscope_vocabulary_cache()
        fail_transport = httpx.MockTransport(lambda req: httpx.Response(429, json={"message": "rate limit"}))
        resilient_provider = DashScopeASRProvider(
            model="paraformer-realtime-v2",
            hotwords_enabled=True,
            api_key="sk-test-dash",
            ws_connector=ws_conn,
            http_transport=fail_transport,
        )
        s3 = resilient_provider.create_session(
            channel="loopback",
            on_transcript=noop_transcript,
            hotwords=["降级不阻断"],
        )
        await s3.start()
        run_task_3 = json.loads(ws_list[2].sent[0])
        assert "vocabulary_id" not in run_task_3["payload"]["parameters"]
        await s3.stop()

    asyncio.run(_run())


def test_dashscope_qwen3_realtime_session_hotwords_and_timestamps() -> None:
    async def _run() -> None:
        events: list[ASRTranscriptEvent] = []
        captured_urls: list[str] = []
        fake_ws = _FakeTextWS([json.dumps({"type": "session.updated"})])

        async def ws_conn(url: str, headers: dict[str, str], open_timeout: float, proxy_url: str | None = None):
            captured_urls.append(url)
            assert headers["Authorization"] == "Bearer sk-qwen-key"
            return fake_ws

        provider = DashScopeASRProvider(
            model="qwen3-asr-flash-realtime",
            hotwords_enabled=True,
            api_key="sk-qwen-key",
            ws_connector=ws_conn,
            max_sentence_silence_ms=600,
        )
        conn_res = await provider.test_connectivity(timeout_ms=3000)
        assert conn_res.ok is True
        assert captured_urls[0] == DEFAULT_DASHSCOPE_REALTIME_WS_URL

        stream_ws = _FakeTextWS([json.dumps({"type": "session.created"})])

        async def stream_conn(url: str, headers: dict[str, str], open_timeout: float, proxy_url: str | None = None):
            return stream_ws

        stream_provider = DashScopeASRProvider(
            model="qwen3-asr-flash-realtime",
            hotwords_enabled=True,
            api_key="sk-qwen-key",
            ws_connector=stream_conn,
            max_sentence_silence_ms=600,
        )

        async def on_transcript(evt: ASRTranscriptEvent) -> None:
            events.append(evt)

        session = stream_provider.create_session(
            channel="loopback",
            on_transcript=on_transcript,
            hotwords=["Qwen3", "声纹聚类"],
        )
        await session.start()
        session_update = json.loads(stream_ws.sent[0])
        assert session_update["type"] == "session.update"
        assert session_update["session"]["turn_detection"]["silence_duration_ms"] == 600
        assert session_update["session"]["input_audio_transcription"]["corpus"]["text"] == "Qwen3 声纹聚类"

        pcm = b"\x02\x00" * 640
        await session.send_frame(pcm, timeline_ms=2000)
        append_msg = json.loads(stream_ws.sent[1])
        assert append_msg["type"] == "input_audio_buffer.append"
        assert base64.b64decode(append_msg["audio"]) == pcm

        stream_ws.push(
            {
                "type": "conversation.item.input_audio_transcription.text",
                "text": "正在测试",
                "stash": "Qwen3流式",
            }
        )
        stream_ws.push(
            {
                "type": "conversation.item.input_audio_transcription.completed",
                "transcript": "正在测试Qwen3流式声纹聚类。",
                "begin_time": 100,
                "end_time": 920,
                "words": [
                    {"text": "正在测试", "begin_time": 100, "end_time": 400},
                    {"text": "Qwen3流式声纹聚类", "begin_time": 400, "end_time": 920, "punctuation": "。"},
                ],
            }
        )
        await asyncio.sleep(0.05)

        assert len(events) == 2
        assert events[0].is_final is False
        assert events[0].text == "正在测试Qwen3流式"
        assert events[1].is_final is True
        assert events[1].start_ms == 2100
        assert events[1].end_ms == 2920
        assert len(events[1].words) == 2
        assert events[1].words[1].start_ms == 2400

        await session.stop()
        assert any(
            isinstance(m, str) and json.loads(m).get("type") == "input_audio_buffer.commit"
            for m in stream_ws.sent
        )

        err_ws = _FakeTextWS(
            [json.dumps({"type": "error", "error": {"code": "invalid_api_key", "message": "Invalid API-key"}})]
        )
        bad_qwen = DashScopeASRProvider(
            model="qwen3-asr-flash-realtime",
            api_key="sk-bad",
            ws_connector=lambda *_a, **_kw: asyncio.sleep(0, result=err_ws),
        )
        with pytest.raises(AppError) as auth_exc:
            await bad_qwen.test_connectivity()
        assert auth_exc.value.code == ErrorCode.PROVIDER_AUTH_FAILED

    asyncio.run(_run())


def test_tencent_inline_hotword_list_signed_and_sent() -> None:
    async def _run() -> None:
        formatted = format_tencent_hotword_list(["RAG检索", "A|B,C", "超长超过十个字的热词条目会被安全跳过", "RAG检索"])
        assert formatted == "RAG检索|10,A B C|10"

        signed = build_tencent_asr_ws_url(
            app_id="13000000",
            secret_id="AKIDtest",
            secret_key="SKtest",
            engine_model_type="16k_zh_large",
            timestamp=1700000000,
            expired=1700086400,
            nonce=12345,
            voice_id="vid001",
            hotwords=["声纹分离", "OAuth2"],
        )
        assert signed.params["hotword_list"] == "声纹分离|10,OAuth2|10"
        assert "hotword_list=" in signed.canonical_string

        seen_urls: list[str] = []
        fake_ws = _FakeTextWS([])

        async def ws_conn(url: str, proxy_url: str | None = None):
            seen_urls.append(url)
            return fake_ws

        session = TencentRealtimeASRSession(
            channel="loopback",
            app_id="13000000",
            secret_id="AKIDtest",
            secret_key="SKtest",
            on_transcript=lambda _e: asyncio.sleep(0),
            ws_connector=ws_conn,
            hotwords=["热词一", "热词二"],
        )
        await session.start()
        assert len(seen_urls) == 1
        assert "hotword_list=" in seen_urls[0]
        await session.stop()

    asyncio.run(_run())
