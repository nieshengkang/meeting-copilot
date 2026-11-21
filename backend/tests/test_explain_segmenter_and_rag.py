"""M4 unit & domain service tests: SemanticSegmenter (5 triggers + filters), RAG Explainer (anti-hallucination + verbosity), OpenAICompatLLMProvider (/chat/completions), 2-way concurrency & >3 pending auto-merge, and timeout fallback retry."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from app.core.errors import AppError, ErrorCode
from app.core.secrets import InMemorySecretStore
from app.domain.explain.explainer import (
    ExplainKBHit,
    ExplainKBSearchResult,
    NO_KB_CONTENT_EMPTY_MSG,
    NO_KB_CONTENT_NO_HIT_MSG,
    build_rolling_context,
    stream_generate_explanation,
)
from app.domain.explain.segmenter import (
    ExplainSettingsConfig,
    SegmentDraft,
    SemanticSegmenter,
    UtteranceInput,
    is_greeting_only,
    is_trivial_or_greeting,
    normalize_for_segment,
)
from app.domain.explain.service import ExplainService
from app.providers.base import ConnectivityResult, LLMProvider
from app.providers.mock import MockLLMProvider
from app.providers.openai_compat import OpenAICompatLLMProvider
from app.providers.registry import ProviderRegistry
from app.storage.database import Database
from app.storage.explain_repo import ExplainRepository, SegmentRecord
from app.storage.meeting_repo import MeetingRepository
from app.storage.settings_repo import SettingsRepository, default_settings_dict


def _make_utt(
    utt_id: str,
    text: str,
    *,
    meeting_id: str = "mtg_unit",
    channel: str = "loopback",
    speaker_id: str = "spk_other",
    speaker_name: str = "他人",
    speaker_color: str = "#2563eb",
    start_ms: int = 0,
    end_ms: int = 1000,
) -> UtteranceInput:
    return UtteranceInput(
        utterance_id=utt_id,
        meeting_id=meeting_id,
        channel=channel,
        speaker_id=speaker_id,
        speaker_name=speaker_name,
        speaker_color=speaker_color,
        text=text,
        start_ms=start_ms,
        end_ms=end_ms,
    )


# ---------------------------------------------------------------------------
# AC-2: SemanticSegmenter Filtering & 5 Trigger Conditions
# ---------------------------------------------------------------------------


def test_normalize_and_greeting_trivial_filtering() -> None:
    assert normalize_for_segment(" 好的，收到！能听到吗？ ") == "好的收到能听到吗"
    for phrase in ("好的", "收到", "嗯嗯", "能听到吗", "看得到屏幕吗", "下一页", "没问题", "大家好", "喂喂"):
        assert is_greeting_only(phrase) is True
        assert is_trivial_or_greeting(phrase) is True

    # Combined greetings (> 15 chars raw, but purely greetings) must still be recognized as greeting
    assert is_greeting_only("大家好，能听到吗？看得到屏幕吗？好的收到，没问题，下一页！") is True
    assert is_trivial_or_greeting("大家好，能听到吗？看得到屏幕吗？好的收到，没问题，下一页！") is True

    # Short non-greeting (< 15 normalized chars) is trivial
    assert is_trivial_or_greeting("积分规则要改一下。") is True

    # Real requirement sentence (>= 15 normalized chars) is NOT trivial
    real_sentence = "这次积分过期改成滚动12个月，和V2的自然年清零不一样。"
    assert len(normalize_for_segment(real_sentence)) >= 15
    assert is_trivial_or_greeting(real_sentence) is False


def test_segmenter_filters_greetings_and_short_fragments_until_explain_now() -> None:
    seg = SemanticSegmenter()
    cfg = ExplainSettingsConfig()

    # 1. Pure greeting -> ignored by auto-buffer
    assert seg.ingest(_make_utt("u1", "好的，收到，能听到吗？", start_ms=0, end_ms=800), cfg) == []
    assert seg.flush_on_stop("mtg_unit", settings=cfg) is None

    # Manual explain_now immediately segments the greeting!
    manual_greeting = seg.explain_now("mtg_unit")
    assert manual_greeting is not None
    assert manual_greeting.utterance_ids == ["u1"]
    assert manual_greeting.trigger_reason == "explain_now"
    assert "能听到吗" in manual_greeting.raw_text

    # 2. Short fragment (< 15 chars) -> buffered in case speaker continues, but dropped on auto-pause flush
    assert seg.ingest(_make_utt("u2", "积分要改一下", start_ms=1000, end_ms=1500), cfg) == []
    assert seg.flush_if_paused("mtg_unit", now_ms=5000, settings=cfg) is None

    # Manual explain_now still segments u2!
    manual_short = seg.explain_now("mtg_unit")
    assert manual_short is not None
    assert manual_short.utterance_ids == ["u2"]
    assert manual_short.raw_text == "积分要改一下"


def test_segmenter_mic_channel_ignored_by_default_and_enabled_by_explain_self() -> None:
    seg = SemanticSegmenter()
    long_mic_text = "我觉得退款扣减积分应该优先扣减最早过期的那一笔积分批次。"

    # Default explain_self=False -> mic ignored by auto-segmentation
    cfg_default = ExplainSettingsConfig(explain_self=False)
    assert (
        seg.ingest(
            _make_utt(
                "u_mic_1",
                long_mic_text,
                channel="mic",
                speaker_id="spk_self",
                speaker_name="我",
                start_ms=0,
                end_ms=1500,
            ),
            cfg_default,
        )
        == []
    )
    assert seg.has_pending_buffer("mtg_unit") is False
    assert seg.flush_on_stop("mtg_unit", settings=cfg_default) is None

    # Manual explain_now still works on mic utterance even when explain_self=False
    draft_manual = seg.explain_now("mtg_unit")
    assert draft_manual is not None
    assert draft_manual.utterance_ids == ["u_mic_1"]
    assert draft_manual.speaker_id == "spk_self"

    # When explain_self=True -> mic enters auto-buffer and flushes normally
    cfg_self = ExplainSettingsConfig(explain_self=True)
    assert (
        seg.ingest(
            _make_utt(
                "u_mic_2",
                long_mic_text,
                channel="mic",
                speaker_id="spk_self",
                speaker_name="我",
                start_ms=2000,
                end_ms=3500,
            ),
            cfg_self,
        )
        == []
    )
    assert seg.has_pending_buffer("mtg_unit") is True
    flushed = seg.flush_on_stop("mtg_unit", settings=cfg_self)
    assert flushed is not None
    assert flushed.utterance_ids == ["u_mic_2"]
    assert flushed.trigger_reason == "flush"


def test_segmenter_five_trigger_conditions() -> None:
    cfg = ExplainSettingsConfig(pause_seconds=2.0, max_chars=150, max_seconds=45)

    # 1. Pause trigger (gap >= 2000ms between utterances)
    seg_pause = SemanticSegmenter()
    u1 = _make_utt("u1", "这次积分过期规则改成滚动十二个月有效期，不再按自然年清零。", start_ms=0, end_ms=1500)
    u2 = _make_utt("u2", "同时在积分过期前三十天需要给用户发送站内信和短信提醒通知。", start_ms=3600, end_ms=5000)
    assert seg_pause.ingest(u1, cfg) == []
    out_pause = seg_pause.ingest(u2, cfg)
    assert len(out_pause) == 1
    assert out_pause[0].utterance_ids == ["u1"]
    assert out_pause[0].trigger_reason == "pause"

    # 2. Max chars trigger (accumulated chars >= 150)
    seg_chars = SemanticSegmenter()
    part1 = "围绕会员等级与积分中心重构方案，我们需要把原有的单表流水拆分为批次明细表与变动账单表，支持高并发扣减。"  # 51 chars
    part2 = "每笔订单发放的积分都要记录独立的生效时间与到期时间戳，当发生部分退款时按照先进先出原则逆向回滚对应批次。"  # 52 chars
    part3 = "此外管理后台还需要提供手工调账与批量延期审批接口，所有调账操作必须写入审计日志并触发风控阈值告警通知。"  # 51 chars
    assert seg_chars.ingest(_make_utt("c1", part1, start_ms=0, end_ms=1000), cfg) == []
    assert seg_chars.ingest(_make_utt("c2", part2, start_ms=1200, end_ms=2200), cfg) == []
    out_chars = seg_chars.ingest(_make_utt("c3", part3, start_ms=2400, end_ms=3400), cfg)
    assert len(out_chars) == 1
    assert out_chars[0].utterance_ids == ["c1", "c2", "c3"]
    assert out_chars[0].trigger_reason == "max_chars"
    assert len(out_chars[0].raw_text) >= 150

    # 3. Speaker switch trigger (speaker changes AND current buffer >= 30 chars)
    seg_spk = SemanticSegmenter()
    # 3a: Buffer < 30 chars (18 chars) when speaker switches -> does NOT split yet
    short_a = _make_utt("s1", "关于这个接口的超时时间设置问题，", speaker_id="spk_a", start_ms=0, end_ms=1000)
    short_b = _make_utt("s2", "我建议默认设置成五秒钟并且支持动态配置调整。", speaker_id="spk_b", start_ms=1200, end_ms=2200)
    assert seg_spk.ingest(short_a, cfg) == []
    assert seg_spk.ingest(short_b, cfg) == []  # buffer was 16 chars (< 30), so no split on s2 arrival
    # Now buffer has s1 + s2 (>= 30 chars); when speaker switches back to spk_a, it splits!
    next_a = _make_utt("s3", "同意，那我们在配置中心加上这个超时毫秒数字段。", speaker_id="spk_a", start_ms=2500, end_ms=3500)
    out_spk = seg_spk.ingest(next_a, cfg)
    assert len(out_spk) == 1
    assert out_spk[0].utterance_ids == ["s1", "s2"]
    assert out_spk[0].trigger_reason == "speaker_switch"

    # 4. Max seconds trigger (last_end_ms - first_start_ms >= 45000ms)
    seg_dur = SemanticSegmenter()
    d1 = _make_utt("d1", "第一阶段我们先完成历史订单积分批次的数据清洗脚本验证。", start_ms=1000, end_ms=15000)
    d2 = _make_utt("d2", "第二阶段再灰度切换线上扣减流量到新的批次明细服务。", start_ms=16000, end_ms=46500)
    assert seg_dur.ingest(d1, cfg) == []
    out_dur = seg_dur.ingest(d2, cfg)
    assert len(out_dur) == 1
    assert out_dur[0].utterance_ids == ["d1", "d2"]
    assert out_dur[0].trigger_reason == "max_seconds"


# ---------------------------------------------------------------------------
# AC-3 & AC-4: Anti-Hallucination, Citations, Verbosity & Rolling Context
# ---------------------------------------------------------------------------


def test_explainer_anti_hallucination_empty_kb_vs_zero_hit_vs_citations() -> None:
    provider = MockLLMProvider(model="mock-gpt")

    async def _run() -> None:
        # 1. Empty KB (no enabled documents) -> mandatory guidance message + citations=[]
        deltas_empty: list[tuple[str, str, bool]] = []

        async def _collect_empty(sec: str, delta: str, is_mock: bool) -> None:
            deltas_empty.append((sec, delta, is_mock))

        res_empty = await stream_generate_explanation(
            raw_text="这次积分过期改成滚动12个月，和V2的自然年清零不一样。",
            speaker_name="他人",
            meeting_title="积分评审",
            prior_segments=[],
            kb_result=ExplainKBSearchResult(hits=[], kb_empty=True),
            verbosity="standard",
            llm_provider=provider,
            on_delta=_collect_empty,
        )
        assert res_empty.is_mock is True
        assert res_empty.citations == []
        assert NO_KB_CONTENT_EMPTY_MSG in res_empty.sections.relation
        assert NO_KB_CONTENT_NO_HIT_MSG in res_empty.sections.relation
        assert all(is_mock is True for _, _, is_mock in deltas_empty)

        # 2. Non-empty KB with 0 hits -> mandatory "知识库中未找到相关内容" + citations=[]
        res_no_hit = await stream_generate_explanation(
            raw_text="今天下午测试环境数据库做主从切换演练。",
            speaker_name="他人",
            meeting_title="运维例会",
            prior_segments=[],
            kb_result=ExplainKBSearchResult(hits=[], kb_empty=False),
            verbosity="standard",
            llm_provider=provider,
        )
        assert res_no_hit.citations == []
        assert NO_KB_CONTENT_NO_HIT_MSG in res_no_hit.sections.relation

        # 3. With KB hits -> structured citations[] and [#1] reference in relation
        hit = ExplainKBHit(
            chunk_id="chk_001",
            doc_id="doc_001",
            kb_id="default",
            doc_name="01-PRD-积分体系-V2.0.md",
            version="V2.0",
            heading_path="积分体系 V2 › 3. 规则 › 3.2 过期策略",
            content="V2 规定所有积分按自然年每年 12 月 31 日 24:00 统一清零。",
            score=0.0325,
        )
        res_hit = await stream_generate_explanation(
            raw_text="这次积分过期改成滚动12个月，和V2的自然年清零不一样。",
            speaker_name="产品-张三",
            meeting_title="会员积分 V3 评审",
            prior_segments=[],
            kb_result=ExplainKBSearchResult(hits=[hit], kb_empty=False),
            verbosity="standard",
            llm_provider=provider,
        )
        assert len(res_hit.citations) == 1
        c0 = res_hit.citations[0]
        assert c0.citation_index == 1
        assert c0.chunk_id == "chk_001"
        assert c0.doc_id == "doc_001"
        assert c0.kb_id == "default"
        assert c0.doc_name == "01-PRD-积分体系-V2.0.md"
        assert c0.version == "V2.0"
        assert c0.heading_path == "积分体系 V2 › 3. 规则 › 3.2 过期策略"
        assert "自然年" in c0.snippet
        assert c0.score == pytest.approx(0.0325)
        assert "[#1]" in res_hit.sections.relation
        assert "01-PRD-积分体系-V2.0.md" in res_hit.sections.relation

    asyncio.run(_run())


def test_explainer_verbosity_concise_prunes_logic_and_relation() -> None:
    provider = MockLLMProvider()

    async def _run() -> None:
        deltas: list[tuple[str, str]] = []

        async def _on_delta(sec: str, delta: str, _is_mock: bool) -> None:
            deltas.append((sec, delta))

        res = await stream_generate_explanation(
            raw_text="这次积分过期改成滚动12个月，和V2的自然年清零不一样。",
            speaker_name="他人",
            meeting_title="积分评审",
            prior_segments=[],
            kb_result=ExplainKBSearchResult(hits=[], kb_empty=True),
            verbosity="concise",
            llm_provider=provider,
            on_delta=_on_delta,
        )
        assert res.verbosity == "concise"
        assert res.sections.talk != ""
        assert res.sections.questions != ""
        assert res.sections.logic == ""
        assert res.sections.relation == ""

        # Only `talk` and `questions` delta events may be emitted in concise mode
        emitted_sections = {sec for sec, _ in deltas}
        assert emitted_sections == {"talk", "questions"}
        assert "".join(d for s, d in deltas if s == "talk") == res.sections.talk
        assert "".join(d for s, d in deltas if s == "questions") == res.sections.questions
        assert "### 🗣 他在说什么" in res.content_md
        assert "### ❓ 你可以问" in res.content_md
        assert "### 🧩 业务逻辑" not in res.content_md
        assert "### 📚 和以往需求的关系" not in res.content_md

    asyncio.run(_run())


def test_rolling_context_bounds_within_600_chars() -> None:
    prior = [
        SegmentRecord(
            segment_id=f"seg_{i}",
            meeting_id="mtg_1",
            seq_num=i,
            speaker_id="spk_other",
            speaker_name="他人",
            speaker_color="#2563eb",
            start_ms=i * 1000,
            end_ms=(i + 1) * 1000,
            raw_text=f"第{i}段历史发言内容：" + ("核心业务规则与数据库状态流转设计细节。" * 6),
            utterance_ids=[f"u_{i}"],
            is_merged=False,
            status="done",
            created_at="2026-11-21T00:00:00Z",
        )
        for i in range(1, 8)
    ]
    ctx = build_rolling_context(prior, max_chars=600)
    assert 0 < len(ctx) <= 600
    assert "第7段历史发言内容" in ctx


# ---------------------------------------------------------------------------
# AC-3: OpenAICompatLLMProvider /chat/completions SSE & JSON, Loopback & Ollama
# ---------------------------------------------------------------------------


def test_openai_compat_llm_provider_sse_and_json_and_ollama_empty_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Set fake env proxy to verify loopback 127.0.0.1 sets trust_env=False and bypasses proxy
    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:9")
    monkeypatch.setenv("HTTPS_PROXY", "http://127.0.0.1:9")

    captured_requests: list[httpx.Request] = []

    async def _handler(request: httpx.Request) -> httpx.Response:
        captured_requests.append(request)
        body = json.loads(request.content.decode("utf-8"))
        if body.get("model") == "sse-model":
            sse_payload = (
                'data: {"choices":[{"delta":{"content":"{\\"talk\\":\\"大白话解读\\","}}]}\n\n'
                'data: {"choices":[{"delta":{"content":"\\"logic\\":\\"逻辑点\\",\\"relation\\":\\"编造引用\\",\\"questions\\":\\"问题1\\"}"}}]}\n\n'
                "data: [DONE]\n\n"
            )
            return httpx.Response(
                200,
                headers={"Content-Type": "text/event-stream"},
                content=sse_payload.encode("utf-8"),
            )
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "content": "### 🗣 他在说什么\nOllama解读\n### 🧩 业务逻辑\n本地逻辑\n### 📚 和以往需求的关系\n无\n### ❓ 你可以问\n问题A"
                        }
                    }
                ]
            },
        )

    transport = httpx.MockTransport(_handler)

    async def _run() -> None:
        # 1. Non-ollama without api_key -> 400 PROVIDER_NOT_CONFIGURED
        no_key_provider = OpenAICompatLLMProvider(
            provider="openai",
            base_url="https://api.openai.com/v1",
            model="gpt-4o-mini",
            api_key="",
            transport=transport,
        )
        with pytest.raises(AppError) as exc_info:
            await no_key_provider.complete_chat([{"role": "user", "content": "hi"}])
        assert exc_info.value.code == ErrorCode.PROVIDER_NOT_CONFIGURED

        # 2. SSE streaming on 127.0.0.1 + anti-hallucination override when KB has 0 hits
        sse_provider = OpenAICompatLLMProvider(
            provider="openai",
            base_url="http://127.0.0.1:11434/v1",
            model="sse-model",
            api_key="sk-test-123",
            transport=transport,
        )
        assert sse_provider.is_mock is False
        assert sse_provider.model_name == "sse-model"

        gen = await stream_generate_explanation(
            raw_text="测试真实SSE解析与反幻觉拦截",
            speaker_name="他人",
            meeting_title="架构评审",
            prior_segments=[],
            kb_result=ExplainKBSearchResult(hits=[], kb_empty=False),
            verbosity="standard",
            llm_provider=sse_provider,
        )
        assert gen.is_mock is False
        assert gen.sections.talk == "大白话解读"
        assert gen.sections.logic == "逻辑点"
        # Anti-hallucination guard MUST replace fabricated "编造引用" with mandatory no-hit message!
        assert NO_KB_CONTENT_NO_HIT_MSG in gen.sections.relation
        assert gen.citations == []

        # 3. Ollama with empty api_key + Markdown section parsing
        ollama_provider = OpenAICompatLLMProvider(
            provider="ollama",
            base_url="http://localhost:11434/v1",
            model="qwen2.5:7b",
            api_key=None,
            transport=transport,
        )
        gen_ollama = await stream_generate_explanation(
            raw_text="测试Ollama无密钥与Markdown四块解析",
            speaker_name="他人",
            meeting_title="本地模型评审",
            prior_segments=[],
            kb_result=ExplainKBSearchResult(hits=[], kb_empty=True),
            verbosity="standard",
            llm_provider=ollama_provider,
        )
        assert gen_ollama.sections.talk == "Ollama解读"
        assert gen_ollama.sections.logic == "本地逻辑"
        assert NO_KB_CONTENT_EMPTY_MSG in gen_ollama.sections.relation
        assert "authorization" not in captured_requests[-1].headers

    asyncio.run(_run())


# ---------------------------------------------------------------------------
# AC-5: Concurrency Limit (Max 2) & Backpressure Merge (> 3 Pending -> is_merged=True)
# ---------------------------------------------------------------------------


class _GatedMockLLMProvider(MockLLMProvider):
    """Test LLM provider that tracks active concurrency and blocks on an asyncio.Event gate."""

    def __init__(self, gate: asyncio.Event) -> None:
        super().__init__(model="gated-mock")
        self._gate = gate
        self.current_active = 0
        self.max_observed_active = 0
        self.started_event = asyncio.Event()
        self._started_count = 0

    async def stream_chat(
        self,
        messages: list[dict[str, str]],
        *,
        timeout_ms: int = 15000,
        temperature: float = 0.2,
    ) -> AsyncIterator[str]:
        self.current_active += 1
        self.max_observed_active = max(self.max_observed_active, self.current_active)
        self._started_count += 1
        if self._started_count >= 2:
            self.started_event.set()
        try:
            await self._gate.wait()
            yield "ok"
        finally:
            self.current_active -= 1


def test_concurrency_limit_2_and_backpressure_merge_over_3_pending(tmp_path: Path) -> None:
    db = Database(tmp_path / "backpressure.db")
    db.initialize()
    settings_repo = SettingsRepository(db)
    meeting_repo = MeetingRepository(db)
    explain_repo = ExplainRepository(db)
    secret_store = InMemorySecretStore()
    registry = ProviderRegistry()

    meeting_repo.create_meeting(
        meeting_id="mtg_bp",
        title="背压合并测试",
        kb_ids=[],
        source_mode="mock",
    )

    async def _run() -> None:
        gate = asyncio.Event()
        gated_provider = _GatedMockLLMProvider(gate)
        registry.resolve_llm = lambda *args, **kwargs: gated_provider  # type: ignore[method-assign]

        emitted: list[tuple[str, dict[str, Any]]] = []

        async def _sink(event_type: str, payload: dict[str, Any]) -> None:
            emitted.append((event_type, payload))

        service = ExplainService(
            explain_repo=explain_repo,
            meeting_repo=meeting_repo,
            settings_repo=settings_repo,
            secret_store=secret_store,
            provider_registry=registry,
            event_sink=_sink,
            max_concurrent_explains=2,
            backpressure_merge_threshold=3,
            enable_pause_timer=False,
        )

        def _draft(idx: int) -> SegmentDraft:
            return SegmentDraft(
                meeting_id="mtg_bp",
                speaker_id="spk_other",
                speaker_name="他人",
                speaker_color="#2563eb",
                start_ms=idx * 1000,
                end_ms=(idx + 1) * 1000,
                raw_text=f"第{idx}段足够长的会议需求评审发言内容，用于测试并发背压合并。",
                utterance_ids=[f"utt_{idx}"],
                trigger_reason="pause",
            )

        # 1. Enqueue first 2 segments -> occupy the 2 active streaming slots
        await service.enqueue_segment_draft(_draft(1))
        await service.enqueue_segment_draft(_draft(2))
        await asyncio.wait_for(gated_provider.started_event.wait(), timeout=2.0)
        assert gated_provider.current_active == 2

        # 2. Enqueue 4 more segments while slots 1 & 2 are busy (pending queue reaches 4 > 3)
        await service.enqueue_segment_draft(_draft(3))
        await service.enqueue_segment_draft(_draft(4))
        await service.enqueue_segment_draft(_draft(5))
        merged_seg = await service.enqueue_segment_draft(_draft(6))

        assert merged_seg.is_merged is True
        assert merged_seg.utterance_ids == ["utt_3", "utt_4", "utt_5", "utt_6"]
        for idx in (3, 4, 5, 6):
            assert f"第{idx}段足够长的会议需求评审发言内容" in merged_seg.raw_text

        # Release the gate and wait for all workers to finish
        gate.set()
        await service.wait_for_meeting_tasks("mtg_bp", timeout_s=5.0)

        # Max observed concurrency must never exceed 2!
        assert gated_provider.max_observed_active == 2

        # Persisted segments: 2 normal + 1 merged = 3 total segments, all status="done"
        persisted = explain_repo.list_segments("mtg_bp")
        assert len(persisted) == 3
        assert [s.is_merged for s in persisted] == [False, False, True]
        assert all(s.status == "done" for s in persisted)
        assert persisted[2].utterance_ids == ["utt_3", "utt_4", "utt_5", "utt_6"]

        created_events = [p for t, p in emitted if t == "segment.created"]
        assert len(created_events) == 3
        assert [p["is_merged"] for p in created_events] == [False, False, True]

    asyncio.run(_run())


# ---------------------------------------------------------------------------
# AC-5: Single-Segment Timeout -> Fallback Profile Retry (`used_fallback=True`) & Failed State
# ---------------------------------------------------------------------------


class _SlowTimeoutLLMProvider(LLMProvider):
    def __init__(self, delay_s: float = 1.0) -> None:
        self._delay_s = delay_s

    @property
    def provider_name(self) -> str:
        return "slow"

    @property
    def model_name(self) -> str:
        return "slow-model"

    @property
    def is_mock(self) -> bool:
        return False

    async def test_connectivity(self, timeout_ms: int = 5000) -> ConnectivityResult:
        return ConnectivityResult(
            target="llm",
            provider="slow",
            ok=True,
            latency_ms=1,
            message="ok",
            is_mock=False,
        )

    async def stream_chat(
        self,
        messages: list[dict[str, str]],
        *,
        timeout_ms: int = 15000,
        temperature: float = 0.2,
    ) -> AsyncIterator[str]:
        await asyncio.sleep(self._delay_s)
        yield "too-late"


def test_explain_timeout_switches_to_fallback_profile_and_fails_when_no_fallback(
    tmp_path: Path,
) -> None:
    db = Database(tmp_path / "timeout_fallback.db")
    db.initialize()
    settings_repo = SettingsRepository(db)
    meeting_repo = MeetingRepository(db)
    explain_repo = ExplainRepository(db)
    secret_store = InMemorySecretStore()
    registry = ProviderRegistry()

    meeting_repo.create_meeting(
        meeting_id="mtg_tf",
        title="超时降级测试",
        kb_ids=[],
        source_mode="mock",
    )

    slow_primary = _SlowTimeoutLLMProvider(delay_s=0.5)
    fast_fallback = MockLLMProvider(model="backup-mock-gpt")

    def _custom_resolve_llm(
        settings: dict[str, Any],
        secrets: InMemorySecretStore,
        profile_id: str | None = None,
    ) -> LLMProvider:
        target = profile_id or settings.get("llm", {}).get("primary_profile_id")
        if target == "primary-slow":
            return slow_primary
        if target == "fallback-fast":
            return fast_fallback
        return slow_primary

    registry.resolve_llm = _custom_resolve_llm  # type: ignore[method-assign]

    async def _run() -> None:
        emitted: list[tuple[str, dict[str, Any]]] = []

        async def _sink(event_type: str, payload: dict[str, Any]) -> None:
            emitted.append((event_type, payload))

        service = ExplainService(
            explain_repo=explain_repo,
            meeting_repo=meeting_repo,
            settings_repo=settings_repo,
            secret_store=secret_store,
            provider_registry=registry,
            event_sink=_sink,
            explain_timeout_ms=80,
            enable_pause_timer=False,
        )

        # Case 1: fallback_profile_id configured -> retries with fallback and sets used_fallback=True
        cfg_with_fb = default_settings_dict()
        cfg_with_fb["llm"] = {
            "primary_profile_id": "primary-slow",
            "fallback_profile_id": "fallback-fast",
            "profiles": [
                {"id": "primary-slow", "name": "Slow", "provider": "openai", "base_url": "", "model": "slow"},
                {"id": "fallback-fast", "name": "Fast", "provider": "mock", "base_url": "", "model": "backup-mock-gpt"},
            ],
        }
        settings_repo.save_settings(cfg_with_fb)

        seg1 = await service.enqueue_segment_draft(
            SegmentDraft(
                meeting_id="mtg_tf",
                speaker_id="spk_other",
                speaker_name="他人",
                speaker_color="#2563eb",
                start_ms=0,
                end_ms=2000,
                raw_text="当主模型响应超时的时候，系统应当自动切换到备用模型重试并标记used_fallback。",
                utterance_ids=["utt_tf_1"],
                trigger_reason="pause",
            )
        )
        await service.wait_for_meeting_tasks("mtg_tf", timeout_s=5.0)

        loaded1 = explain_repo.get_segment(seg1.segment_id)
        assert loaded1 is not None
        assert loaded1.status == "done"
        assert loaded1.explanation is not None
        assert loaded1.explanation.used_fallback is True
        assert loaded1.explanation.model == "backup-mock-gpt"
        assert loaded1.explanation.is_mock is True

        done_events = [p for t, p in emitted if t == "explain.done" and p["segment_id"] == seg1.segment_id]
        assert len(done_events) == 1
        assert done_events[0]["used_fallback"] is True

        # Case 2: fallback_profile_id is None -> marks segment failed and emits WS error(EXPLAIN_TIMEOUT)
        cfg_no_fb = default_settings_dict()
        cfg_no_fb["llm"] = {
            "primary_profile_id": "primary-slow",
            "fallback_profile_id": None,
            "profiles": [
                {"id": "primary-slow", "name": "Slow", "provider": "openai", "base_url": "", "model": "slow"},
            ],
        }
        settings_repo.save_settings(cfg_no_fb)

        seg2 = await service.enqueue_segment_draft(
            SegmentDraft(
                meeting_id="mtg_tf",
                speaker_id="spk_other",
                speaker_name="他人",
                speaker_color="#2563eb",
                start_ms=3000,
                end_ms=5000,
                raw_text="当没有配置备用模型且主模型超时的时候，该段落必须标记为failed并推送错误事件。",
                utterance_ids=["utt_tf_2"],
                trigger_reason="pause",
            )
        )
        await service.wait_for_meeting_tasks("mtg_tf", timeout_s=5.0)

        loaded2 = explain_repo.get_segment(seg2.segment_id)
        assert loaded2 is not None
        assert loaded2.status == "failed"
        assert loaded2.explanation is not None
        assert loaded2.explanation.error_message is not None

        err_events = [
            p
            for t, p in emitted
            if t == "error" and p.get("segment_id") == seg2.segment_id
        ]
        assert len(err_events) == 1
        assert err_events[0]["code"] == "EXPLAIN_TIMEOUT"

    asyncio.run(_run())
