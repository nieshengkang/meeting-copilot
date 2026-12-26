"""M4 unit & domain service tests: SemanticSegmenter (5 triggers + filters), RAG Explainer (anti-hallucination + verbosity), OpenAICompatLLMProvider (/chat/completions), 2-way concurrency & >3 pending auto-merge, and timeout fallback retry."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Sequence
import json
from pathlib import Path
import time
from typing import Any

import httpx
import pytest

from app.core.errors import AppError, ErrorCode
from app.core.secrets import InMemorySecretStore
from app.domain.explain.asker import _build_ask_messages, stream_generate_ask_answer
from app.domain.explain.evidence import (
    _has_valid_ascii_or_digit_boundary,
    _parse_markdown_row_cells,
    build_prompt_kb_block,
    build_ui_snippet,
    extract_evidence_window,
    extract_query_terms,
)
from app.domain.explain.explainer import (
    ExplainKBHit,
    ExplainKBSearchResult,
    IncrementalSectionSplitter,
    NO_KB_CONTENT_EMPTY_MSG,
    NO_KB_CONTENT_NO_HIT_MSG,
    _build_explain_messages,
    build_citations,
    build_rolling_context,
    make_snippet,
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
from app.domain.explain.service import (
    DEFAULT_EXPLAIN_TIMEOUT_MS,
    DEFAULT_EXPLAIN_TOTAL_TIMEOUT_MS,
    ExplainService,
)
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

    # Default explain_self=False -> mic ignored by auto-segmentation when auto_explain=True
    cfg_default = ExplainSettingsConfig(auto_explain=True, explain_self=False)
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
    cfg_self = ExplainSettingsConfig(auto_explain=True, explain_self=True)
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
    cfg = ExplainSettingsConfig(auto_explain=True, pause_seconds=2.0, max_chars=150, max_seconds=45)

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

    # 3. Speaker switch trigger (speaker changes AND current buffer >= 90 chars)
    seg_spk = SemanticSegmenter()
    # 3a: A short two-turn Q&A stays in one segment even when the speaker changes.
    short_a = _make_utt(
        "s1",
        "关于这个接口的超时时间设置问题，我想确认一下线上默认值以及超时后的重试策略是否已经确定。",
        speaker_id="spk_a",
        start_ms=0,
        end_ms=1000,
    )
    short_b = _make_utt(
        "s2",
        "我建议默认设置成五秒钟并且支持动态配置调整，同时保留最近三次超时请求的链路追踪信息便于排查。",
        speaker_id="spk_b",
        start_ms=1200,
        end_ms=2200,
    )
    assert seg_spk.ingest(short_a, cfg) == []
    assert seg_spk.ingest(short_b, cfg) == []  # buffer < 90 chars, no split on s2 arrival
    # Now buffer has s1 + s2 (>= 90 chars); when speaker switches back to spk_a, it splits!
    next_a = _make_utt("s3", "同意，那我们在配置中心加上这个超时毫秒数字段。", speaker_id="spk_a", start_ms=2500, end_ms=3500)
    out_spk = seg_spk.ingest(next_a, cfg)
    assert len(out_spk) == 1
    assert out_spk[0].utterance_ids == ["s1", "s2"]
    assert out_spk[0].trigger_reason == "speaker_switch"
    assert out_spk[0].raw_text.startswith("[他人]：关于这个接口")
    assert "\n[他人]：" in out_spk[0].raw_text

    # 4. Max seconds trigger (last_end_ms - first_start_ms >= 45000ms)
    seg_dur = SemanticSegmenter()
    d1 = _make_utt("d1", "第一阶段我们先完成历史订单积分批次的数据清洗脚本验证。", start_ms=1000, end_ms=15000)
    d2 = _make_utt("d2", "第二阶段再灰度切换线上扣减流量到新的批次明细服务。", start_ms=16000, end_ms=46500)
    assert seg_dur.ingest(d1, cfg) == []
    out_dur = seg_dur.ingest(d2, cfg)
    assert len(out_dur) == 1
    assert out_dur[0].utterance_ids == ["d1", "d2"]
    assert out_dur[0].trigger_reason == "max_seconds"


def test_segmenter_multi_speaker_script_format_and_single_speaker_compat() -> None:
    cfg = ExplainSettingsConfig(
        auto_explain=True,
        pause_seconds=2.0,
        max_chars=150,
        max_seconds=45,
        speaker_switch_min_chars=90,
    )
    seg = SemanticSegmenter()
    a1 = _make_utt(
        "m1",
        "那你就说这个还是要加到特殊证券类别里。",
        speaker_id="spk_zhou",
        speaker_name="产品-周云",
        start_ms=0,
        end_ms=1200,
    )
    b1 = _make_utt(
        "m2",
        "这个就是说加到哪里？加到我们的表里是吧？",
        speaker_id="spk_other_2",
        speaker_name="他人 2",
        start_ms=1400,
        end_ms=2800,
    )
    a2 = _make_utt(
        "m3",
        "对，加呀，更新立案调查的时候这个就要更新了。",
        speaker_id="spk_zhou",
        speaker_name="产品-周云",
        start_ms=3000,
        end_ms=4600,
    )
    assert seg.ingest(a1, cfg) == []
    assert seg.ingest(b1, cfg) == []
    assert seg.ingest(a2, cfg) == []
    draft = seg.flush_on_stop("mtg_unit", settings=cfg)
    assert draft is not None
    assert draft.raw_text.splitlines() == [
        "[产品-周云]：那你就说这个还是要加到特殊证券类别里。",
        "[他人 2]：这个就是说加到哪里？加到我们的表里是吧？",
        "[产品-周云]：对，加呀，更新立案调查的时候这个就要更新了。",
    ]

    # Single-speaker segment remains plain concatenated text (no role prefixes).
    single = SemanticSegmenter()
    assert single.ingest(a1, cfg) == []
    single_draft = single.flush_on_stop("mtg_unit", settings=cfg)
    assert single_draft is not None
    assert single_draft.raw_text == "那你就说这个还是要加到特殊证券类别里。"


def test_segmenter_auto_explain_disabled_by_default_and_incremental_explain_now() -> None:
    cfg_default = ExplainSettingsConfig()
    assert cfg_default.auto_explain is False

    seg = SemanticSegmenter()
    u1 = _make_utt("n1", "这次积分过期规则改成滚动十二个月有效期，不再按自然年清零。", start_ms=0, end_ms=1500)
    u2 = _make_utt("n2", "同时在积分过期前三十天需要给用户发送站内信和短信提醒通知。", start_ms=5000, end_ms=7000, speaker_id="spk_b", speaker_name="研发-李四")
    u3 = _make_utt("n3", "第三条补充：退款场景下优先回滚最早过期的那一批积分明细。", start_ms=12000, end_ms=65000)

    # Even with pause >= 2s, speaker switch, max_chars and max_seconds exceeded -> zero auto drafts
    assert seg.ingest(u1, cfg_default) == []
    assert seg.ingest(u2, cfg_default) == []
    assert seg.ingest(u3, cfg_default) == []
    assert seg.flush_if_paused("mtg_unit", now_ms=100_000, settings=cfg_default) is None
    assert seg.flush_on_stop("mtg_unit", settings=cfg_default) is None

    # Manual explain_now explains ALL new utterances since the previous explanation (scripted multi-speaker)
    draft1 = seg.explain_now("mtg_unit")
    assert draft1 is not None
    assert draft1.utterance_ids == ["n1", "n2", "n3"]
    assert draft1.trigger_reason == "explain_now"
    assert "[他人]：" in draft1.raw_text
    assert "[研发-李四]：" in draft1.raw_text

    # No new utterances -> explain_now returns None (does NOT re-explain u3)
    assert seg.explain_now("mtg_unit") is None

    # New utterance arrives -> explain_now returns ONLY the new utterance
    u4 = _make_utt("n4", "好的，下周一我们再对齐灰度发布方案和监控告警阈值。", start_ms=66000, end_ms=68000)
    assert seg.ingest(u4, cfg_default) == []
    draft2 = seg.explain_now("mtg_unit")
    assert draft2 is not None
    assert draft2.utterance_ids == ["n4"]
    assert seg.explain_now("mtg_unit") is None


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


# ---------------------------------------------------------------------------
# RAG Evidence Extraction Regression Tests (Late-Chunk & Markdown Table Rules)
# ---------------------------------------------------------------------------


def _extract_kb_section_from_user_prompt(user_prompt: str) -> str:
    """Slice strictly the KB evidence section from a prompt so user question echoes cannot false-pass."""
    marker = "知识库检索结果：\n"
    if marker not in user_prompt:
        return ""
    after = user_prompt.split(marker, 1)[1]
    for end_marker in ("\n用户追问：", "\n当前发言原文："):
        if end_marker in after:
            return after.split(end_marker, 1)[0]
    return after


class _EvidenceCapturingLLMProvider(LLMProvider):
    """Stub LLM that captures exact messages and only answers when KB evidence contains required terms."""

    def __init__(
        self,
        *,
        required_terms: tuple[str, ...],
        grounded_reply: str,
        missing_reply: str = "知识库中未找到相关内容。",
    ) -> None:
        self._required_terms = required_terms
        self._grounded_reply = grounded_reply
        self._missing_reply = missing_reply
        self.captured_messages: list[list[dict[str, str]]] = []
        self.captured_temperatures: list[float] = []

    @property
    def provider_name(self) -> str:
        return "stub-cloud"

    @property
    def model_name(self) -> str:
        return "stub-qwen-plus"

    @property
    def is_mock(self) -> bool:
        return False

    async def test_connectivity(self, timeout_ms: int = 5000) -> ConnectivityResult:
        return ConnectivityResult(
            target="llm",
            provider=self.provider_name,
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
        self.captured_messages.append(messages)
        self.captured_temperatures.append(temperature)
        user_content = "\n".join(
            str(m.get("content", "")) for m in messages if m.get("role") == "user"
        )
        kb_section = _extract_kb_section_from_user_prompt(user_content)
        if self._required_terms and all(term in kb_section for term in self._required_terms):
            yield self._grounded_reply
        else:
            yield self._missing_reply


def test_ask_rag_evidence_preserves_late_chunk_rule_in_long_kv_table() -> None:
    """Reproduces the 1445-char KV table chunk where the 15:00 rule sits around offset ~730."""
    prefix_body = (
        "双融盯市表实时展示客户维持担保比例、总资产、总负债、融资合约与融券合约明细，"
        "数据源来自核心柜台与实时行情推送管道，支持按营业部、客户号、风险等级和预警区间筛选展示。"
        "当客户维持担保比例低于平仓线+10%时触发红色告警，低于平仓线+20%时触发黄色预警，"
        "系统同步记录预警日志并向证券金融部业务人员发送消息提醒，支持列表排序、导出及多维度汇总统计。"
        "界面顶部提供客户维度快速检索与批量刷新开关，默认每五秒自动拉取一次最新行情快照并重算浮动盈亏，"
        "所有盯市计算逻辑需与清算日终估值口径保持字段级对齐，便于风控复核与合规审计留痕。"
        "此外页面支持切换全量客户视图与重点关注客户池视图，并可按合约到期日、担保品市值和信用负债余额进行升序或降序排列。"
        "针对机构客户和高净值个人客户，支持自定义列显隐方案与多条件组合过滤器，过滤条件包括营业部机构树、"
        "客户风险评级、维持担保比例区间、是否存在逾期未偿还合约以及近五个交易日累计追保次数。"
        "列表每行点击后可在右侧抽屉查看逐笔融资融券合约流水、担保品折算率明细以及当日实时行情成交均价。"
        "同时支持按证券代码维度穿透查询单一标的的集中度风险指标，展示客户前五大持仓证券市值占比、流通股本占比以及停牌证券折算调整结果，"
        "业务人员可直接标记人工核查备注并将异常客户一键加入当日重点跟踪名单，系统自动关联客户经理及分支机构风控联络人以便协同处置。"
    )
    target_rule = (
        " - 用户可切换“盘中口径”和“盘后口径”查看实时估值或清算日终数据；"
        " - 每日默认在15:00之前（包含15:00）选择“盘中口径”，15:00之后选择“盘后口径”，"
        "口径切换后列表指标与顶部汇总卡片同步刷新。"
    )
    suffix_body = (
        " - 导出报表需附带当前口径标识、查询时间戳与操作员工号，单次导出上限十万条记录并支持异步任务下载中心查询进度；"
        " - 当行情网关异常中断超过三十秒时页面顶部弹出降级提示条并保留最近一次有效盯市快照，"
        "待行情恢复后自动重连并增量回补期间触发的告警状态变更记录与消息发送回执；"
        " - 所有口径切换与告警确认操作需写入统一操作审计表，保留客户端IP、用户ID、前后状态快照及耗时毫秒数以备监管抽检；"
        " - 历史盯市快照按自然日归档保存三年，支持按日期区间回溯比对不同交易日盘中与盘后维持担保比例波动曲线及追保处置闭环状态。"
    )
    kv_table_chunk = "\n".join(
        [
            "| 需求类型 | 业务需求 |",
            "| --- | --- |",
            "| 需求ID | REQ-2301 |",
            "| 用户场景 | 证券金融部日常盯市风险监控与盘中盘后估值切换 |",
            "| 用户对象 | 证券金融部业务人员、风控专员 |",
            "| 需求描述 | 融资融券盯市模块支持多维度实时监控 |",
            "| 业务规则 | 无 |",
            "| 输入/前置条件 | 已接入核心双融持仓与实时行情流 |",
            f"| 需求具体描述 | {prefix_body}{target_rule}{suffix_body} |",
            "| 输出/后置条件 | 盯市列表、汇总卡片及导出报表按所选口径展示 |",
            "| 异常处理 | 行情中断自动提示并保留最近有效快照 |",
            "| 非功能需求 | 查询响应时间不超过两秒，并发支持两百用户 |",
        ]
    )
    # Confirm fixture faithfully reproduces the real ~1445-char chunk and ~730 offset
    assert len(kv_table_chunk) > 1200
    assert kv_table_chunk.index("15:00") > 700

    noise_hits = [
        ExplainKBHit(
            chunk_id=f"chk_noise_{idx}",
            doc_id="doc_fdefef990c4f",
            kb_id="kb_cb3f12852a9b",
            doc_name="new信用业务综合管理平台V2.3.0版本需求说明书.docx",
            version="V2.3.0",
            heading_path=f"功能需求描述 › 其他辅助模块{idx}",
            content=f"辅助模块{idx}说明：" + ("该章节描述常规界面按钮权限、审批工作流与归档日志规范。" * 35),
            score=round(0.020 - idx * 0.002, 6),
        )
        for idx in range(2, 6)
    ]
    top_hit = ExplainKBHit(
        chunk_id="chk_29c6f19c1d72",
        doc_id="doc_fdefef990c4f",
        kb_id="kb_cb3f12852a9b",
        doc_name="new信用业务综合管理平台V2.3.0版本需求说明书.docx",
        version="V2.3.0",
        heading_path="功能需求描述 › 融资融券盯市模块",
        content=kv_table_chunk,
        score=0.032018,
    )

    question = "每日默认在15:00之前（包含15:00）选择‘盘中口径’，15:00之后选择‘盘后口径’这个你能找到嘛"
    stub_llm = _EvidenceCapturingLLMProvider(
        required_terms=("15:00", "盘中口径", "盘后口径"),
        grounded_reply="可以找到：每日默认在15:00之前（包含15:00）选择“盘中口径”，15:00之后选择“盘后口径”，口径切换后列表指标与顶部汇总卡片同步刷新 [#1]。",
    )

    async def _run() -> None:
        res = await stream_generate_ask_answer(
            question=question,
            selected_text=None,
            segment_text=None,
            meeting_title="信用业务V2.3评审",
            prior_segments=[],
            kb_result=ExplainKBSearchResult(hits=[top_hit, *noise_hits], kb_empty=False),
            llm_provider=stub_llm,
        )
        assert len(stub_llm.captured_messages) == 1
        user_prompt = stub_llm.captured_messages[0][1]["content"]
        kb_section = _extract_kb_section_from_user_prompt(user_prompt)

        # 1. LLM KB evidence block MUST receive the late-chunk rule and table key/header context
        assert "15:00" in kb_section
        assert "盘中口径" in kb_section
        assert "盘后口径" in kb_section
        assert "需求具体描述" in kb_section
        assert "| 需求类型 | 业务需求 |" in kb_section

        # 2. Prompt KB evidence MUST remain bounded (not dumping all 5 full chunks >5500 chars)
        assert len(kb_section) <= 3000

        # 3. Grounded answer & accurate citations
        assert "15:00" in res.answer_md
        assert "盘中口径" in res.answer_md
        assert "盘后口径" in res.answer_md
        assert "[#1]" in res.answer_md
        assert NO_KB_CONTENT_NO_HIT_MSG not in res.answer_md

        assert len(res.citations) == 5
        c0 = res.citations[0]
        assert c0.citation_index == 1
        assert c0.chunk_id == "chk_29c6f19c1d72"
        assert c0.heading_path == "功能需求描述 › 融资融券盯市模块"
        # UI snippet stays compact while surfacing the matched rule instead of table boilerplate
        assert len(c0.snippet) <= 220
        assert "15:00" in c0.snippet
        assert "盘中口径" in c0.snippet

    asyncio.run(_run())


def test_ask_and_explain_rag_evidence_preserves_late_rule_in_plain_prose_chunk() -> None:
    """Plain prose chunk (>1200 chars) with target rule after offset 700 must reach LLM in ask & explain."""
    intro_prose = "融资融券业务合规与日常运营背景说明，涵盖开户适当性审查、授信审批流程与日常账务核对规范。" * 18
    late_rule = (
        "特别风控条款：跨日强平触发后须在T+1日09:15前完成风控复核并冻结融资额度，"
        "若客户未在规定时点前补足担保物则自动转入强制平仓队列执行。"
    )
    tail_prose = "后续归档模块将按交易日自动生成稽核底稿并同步推送至合规档案库留存五年。" * 6
    prose_chunk = f"{intro_prose}\n{late_rule}\n{tail_prose}"
    assert prose_chunk.index("09:15") > 700

    hit = ExplainKBHit(
        chunk_id="chk_prose_late",
        doc_id="doc_prose",
        kb_id="kb_default",
        doc_name="风控强平规则V2.0.md",
        version="V2.0",
        heading_path="风控规则 › 跨日强平处理",
        content=prose_chunk,
        score=0.031,
    )

    async def _run() -> None:
        # 1. Ask path
        ask_llm = _EvidenceCapturingLLMProvider(
            required_terms=("09:15", "冻结融资额度"),
            grounded_reply=f"{late_rule[:-1]} [#1]。",
        )
        ask_res = await stream_generate_ask_answer(
            question="跨日强平触发后什么时候前必须完成风控复核并冻结融资额度？",
            selected_text=None,
            segment_text=None,
            meeting_title="风控评审",
            prior_segments=[],
            kb_result=ExplainKBSearchResult(hits=[hit], kb_empty=False),
            llm_provider=ask_llm,
        )
        ask_kb_section = _extract_kb_section_from_user_prompt(
            ask_llm.captured_messages[0][1]["content"]
        )
        assert "09:15" in ask_kb_section
        assert "冻结融资额度" in ask_kb_section
        assert "09:15" in ask_res.answer_md
        assert len(ask_res.citations[0].snippet) <= 220
        assert "09:15" in ask_res.citations[0].snippet

        # 2. Explain path
        explain_llm = _EvidenceCapturingLLMProvider(
            required_terms=("09:15", "冻结融资额度"),
            grounded_reply=json.dumps(
                {
                    "talk": "发言人在强调跨日强平后的次日复核时限要求。",
                    "logic": "触发跨日强平后需要按时完成风控复核并冻结额度。",
                    "relation": f"PRD 明确规定{late_rule[:-1]} [#1]。",
                    "questions": "09:15 节假日顺延规则是否需要明确？",
                },
                ensure_ascii=False,
            ),
        )
        exp_res = await stream_generate_explanation(
            raw_text="跨日强平触发后，风控复核和冻结融资额度的截止时点要严格执行。",
            speaker_name="风控-李四",
            meeting_title="风控评审",
            prior_segments=[],
            kb_result=ExplainKBSearchResult(hits=[hit], kb_empty=False),
            verbosity="standard",
            llm_provider=explain_llm,
        )
        exp_kb_section = _extract_kb_section_from_user_prompt(
            explain_llm.captured_messages[0][1]["content"]
        )
        assert "09:15" in exp_kb_section
        assert "冻结融资额度" in exp_kb_section
        assert "09:15" in exp_res.sections.relation
        assert "[#1]" in exp_res.sections.relation
        assert len(exp_res.citations[0].snippet) <= 220
        assert "09:15" in exp_res.citations[0].snippet

    asyncio.run(_run())


def test_ask_rag_evidence_preserves_header_and_matched_row_in_multirow_markdown_table() -> None:
    """Multi-row Markdown table (>1200 chars) must keep header + separator + matched row neighborhood."""
    rows = [
        "| 参数项 | 触发条件 | 处理动作 |",
        "| --- | --- | --- |",
    ]
    for idx in range(1, 22):
        rows.append(
            f"| 常规监控指标{idx:02d} | 指标数值连续三个交易日波动超过基准阈值{idx}% | 记录普通运行日志并纳入周报统计 |"
        )
    rows.append("| 维持担保预警 | 维持担保比例低于平仓线+15% | 触发橙色预警并推送短信通知风控值班人员 |")
    for idx in range(23, 28):
        rows.append(
            f"| 常规监控指标{idx:02d} | 指标数值连续三个交易日波动超过基准阈值{idx}% | 记录普通运行日志并纳入周报统计 |"
        )
    table_chunk = "\n".join(rows)
    assert len(table_chunk) > 1200
    assert table_chunk.index("橙色预警") > 850

    hit = ExplainKBHit(
        chunk_id="chk_table_multi",
        doc_id="doc_table",
        kb_id="kb_default",
        doc_name="风控阈值配置表V2.3.md",
        version="V2.3",
        heading_path="参数配置 › 预警阈值明细表",
        content=table_chunk,
        score=0.030,
    )
    stub_llm = _EvidenceCapturingLLMProvider(
        required_terms=("| 参数项 | 触发条件 | 处理动作 |", "平仓线+15%", "橙色预警"),
        grounded_reply="维持担保预警：当维持担保比例低于平仓线+15%时触发橙色预警并推送短信通知风控值班人员 [#1]。",
    )

    async def _run() -> None:
        res = await stream_generate_ask_answer(
            question="维持担保比例低于平仓线+15%会触发什么预警？",
            selected_text=None,
            segment_text=None,
            meeting_title="阈值评审",
            prior_segments=[],
            kb_result=ExplainKBSearchResult(hits=[hit], kb_empty=False),
            llm_provider=stub_llm,
        )
        kb_section = _extract_kb_section_from_user_prompt(
            stub_llm.captured_messages[0][1]["content"]
        )
        assert "| 参数项 | 触发条件 | 处理动作 |" in kb_section
        assert "| --- | --- | --- |" in kb_section
        assert "平仓线+15%" in kb_section
        assert "橙色预警" in kb_section
        assert "橙色预警" in res.answer_md
        assert len(res.citations[0].snippet) <= 220
        assert "橙色预警" in res.citations[0].snippet

    asyncio.run(_run())


def test_ask_rag_anti_hallucination_and_zero_overlap_fallback() -> None:
    """Anti-hallucination rule stays intact on 0 hits, and zero-overlap vector hit falls back gracefully."""

    async def _run() -> None:
        # 1. Non-empty KB with 0 hits -> local hint, no answer request
        no_hit_llm = _EvidenceCapturingLLMProvider(
            required_terms=("不可能命中的条款",),
            grounded_reply="should-not-happen",
            missing_reply="知识库中未找到相关内容。",
        )
        res_no_hit = await stream_generate_ask_answer(
            question="请问火星基地结算口径是什么？",
            selected_text=None,
            segment_text=None,
            meeting_title="业务评审",
            prior_segments=[],
            kb_result=ExplainKBSearchResult(hits=[], kb_empty=False),
            llm_provider=no_hit_llm,
        )
        assert res_no_hit.citations == []
        assert NO_KB_CONTENT_NO_HIT_MSG in res_no_hit.answer_md
        assert res_no_hit.provider == "local_rule" and res_no_hit.model == ""
        assert no_hit_llm.captured_messages == []

        # 1b. Empty KB on Ask path -> local empty-KB guidance, citations=[]
        empty_llm = _EvidenceCapturingLLMProvider(
            required_terms=("不可能命中的条款",),
            grounded_reply="should-not-happen",
            missing_reply=NO_KB_CONTENT_EMPTY_MSG,
        )
        res_empty = await stream_generate_ask_answer(
            question="请问默认平仓线是多少？",
            selected_text=None,
            segment_text=None,
            meeting_title="业务评审",
            prior_segments=[],
            kb_result=ExplainKBSearchResult(hits=[], kb_empty=True),
            llm_provider=empty_llm,
        )
        assert res_empty.citations == []
        assert res_empty.answer_md == NO_KB_CONTENT_EMPTY_MSG
        assert res_empty.provider == "local_rule" and res_empty.model == ""
        assert empty_llm.captured_messages == []

        # 2. Pure semantic hit (zero literal lexical overlap) -> graceful head fallback, non-empty evidence
        semantic_hit = ExplainKBHit(
            chunk_id="chk_sem",
            doc_id="doc_sem",
            kb_id="kb_default",
            doc_name="术语表.md",
            version="V1.0",
            heading_path="基础概念",
            content="客户信用账户担保品折算率由证券公司风控委员会按月度评估并动态下发至交易网关。" * 10,
            score=0.015,
        )
        sem_llm = _EvidenceCapturingLLMProvider(
            required_terms=("担保品折算率",),
            grounded_reply="客户信用账户担保品折算率由证券公司风控委员会按月度评估并动态下发至交易网关 [#1]。",
        )
        res_sem = await stream_generate_ask_answer(
            question="alpha beta gamma delta",
            selected_text=None,
            segment_text=None,
            meeting_title="概念对齐",
            prior_segments=[],
            kb_result=ExplainKBSearchResult(hits=[semantic_hit], kb_empty=False),
            llm_provider=sem_llm,
        )
        assert "反幻觉铁律" in sem_llm.captured_messages[0][0]["content"]
        assert len(res_sem.citations) == 1
        assert 0 < len(res_sem.citations[0].snippet) <= 220
        sem_kb = _extract_kb_section_from_user_prompt(
            sem_llm.captured_messages[0][1]["content"]
        )
        assert "担保品折算率" in sem_kb
        assert "[#1]" in res_sem.answer_md

    asyncio.run(_run())


def test_evidence_strict_length_caps_across_tight_and_standard_budgets() -> None:
    """Strict len(out) <= max_chars invariant holds across prose, 2-col KV, and 4-col tables."""
    kv_chunk = (
        "| 需求类型 | 业务需求 |\n"
        "| --- | --- |\n"
        "| 非常长的业务字段说明标签名称 | "
        + ("前置说明文本内容" * 30)
        + "每日默认在15:00之前选择盘中口径，15:00之后选择盘后口径。"
        + ("后置说明文本内容" * 30)
        + " |"
    )
    four_col_chunk = (
        "| 业务模块名称 | 触发条件描述 | 告警动作说明 | 责任团队 |\n"
        "| --- | --- | --- | --- |\n"
        "| 融资融券实时盯市监控模块 | "
        + ("监控前置指标描述" * 20)
        + "维持担保比例低于平仓线+15%时在15:00前触发橙色预警"
        + ("监控后置指标描述" * 20)
        + " | 自动推送短信与元信待办通知并记录审计日志 | 证券金融部风控组 |"
    )
    prose_chunk = ("前缀业务背景介绍" * 40) + "核心规则：15:00前选盘中口径。" + ("后缀归档说明" * 40)
    query = "15:00 盘中口径 平仓线+15% 橙色预警"

    for budget in (0, 2, 10, 20, 36, 50, 60, 70, 80, 100, 140, 200, 720):
        for chunk in (kv_chunk, four_col_chunk, prose_chunk):
            ev = extract_evidence_window(chunk, query=query, max_chars=budget)
            sn = build_ui_snippet(chunk, query=query, max_chars=budget)
            assert len(ev) <= budget, f"evidence exceeded {budget}: len={len(ev)}"
            assert len(sn) <= budget, f"snippet exceeded {budget}: len={len(sn)}"


def test_evidence_table_edge_cases_col0_multicol_pipes_and_mixed_prose() -> None:
    """Verify col-0 long match, 4-col column integrity, escaped pipes, multi-table, and mixed prose."""
    # 1. Column-0 ultra-long cell containing target rule must NOT be discarded by [:32]
    col0_long = (
        "| 详细规则描述 | 备注 |\n"
        "| --- | --- |\n"
        f"| {'前置字段介绍' * 40}每日15:00切换盘后口径{'后置说明' * 40} | 常规备注 |"
    )
    out_col0 = extract_evidence_window(col0_long, query="15:00 盘后口径", max_chars=220)
    assert len(out_col0) <= 220
    assert "15:00" in out_col0
    assert "盘后口径" in out_col0

    # 2. 4-column table row under tight budget must never emit a mismatched 2-col row under a 4-col header
    four_col = (
        "| 列一 | 列二 | 列三 | 列四 |\n"
        "| --- | --- | --- | --- |\n"
        f"| 值A | {'长正文' * 60}目标15:00盘中口径{'尾部' * 40} | 值C | 值D |"
    )
    out_4c = extract_evidence_window(four_col, query="15:00 盘中口径", max_chars=120)
    assert len(out_4c) <= 120
    assert "15:00" in out_4c
    if "| 列一 | 列二 | 列三 | 列四 |" in out_4c:
        data_line = out_4c.splitlines()[2]
        assert len(_parse_markdown_row_cells(data_line)) == 4

    # 3. Escaped pipe `\|` vs escaped backslash before pipe `\\|`
    assert _parse_markdown_row_cells(r"| a\|b | c\\|d |") == [r"a\|b", r"c\\", "d"]
    assert _parse_markdown_row_cells(r"key | val\|") == ["key", r"val\|"]

    # 4. Mixed leading prose + small trailing table with zero lexical overlap keeps leading prose!
    mixed = ("核心产品需求背景与业务目标说明文档正文段落。" * 30) + "\n\n| 版本 | 日期 |\n| --- | --- |\n| V1 | 2026 |"
    out_mixed = extract_evidence_window(mixed, query="xyzqwerty", max_chars=200)
    assert len(out_mixed) <= 200
    assert "核心产品需求背景" in out_mixed

    # 5. Multiple tables in one chunk picks the matching table
    multi_tbl = (
        "| 表一字段 | 说明 |\n| --- | --- |\n| 无关项 | 普通信息 |\n\n"
        "| 表二参数 | 规则 |\n| --- | --- |\n| 口径切换 | 15:00之前盘中口径，之后盘后口径 |"
    )
    out_multi = extract_evidence_window(multi_tbl, query="15:00 盘中口径", max_chars=140)
    assert len(out_multi) <= 140
    assert "| 表二参数 | 规则 |" in out_multi
    assert "15:00" in out_multi


def test_evidence_prompt_budget_alignment_and_non_empty_citations_guard() -> None:
    """build_prompt_kb_block enforces header-inclusive budget, [#1]..[#N] alignment, and never returns no_hit_msg."""
    hits = [
        ExplainKBHit(
            chunk_id=f"chk_{i}",
            doc_id="doc_1",
            kb_id="kb_1",
            doc_name="信用业务综合管理平台需求说明书V2.3.0.docx",
            version="V2.3.0",
            heading_path=f"功能需求描述 › 业务子模块{i}",
            content=f"模块{i}正文内容：" + ("详细描述盯市规则与风控阈值配置说明。" * 45),
            score=round(0.03 - i * 0.003, 6),
        )
        for i in range(1, 6)
    ]
    cites = build_citations(hits, query="风控阈值")

    # Normal budget & tight budget both keep strict total length <= budget AND all [#1]..[#5] aligned
    for budget in (1000, 2600):
        kb_block = build_prompt_kb_block(
            hits,
            cites,
            query="风控阈值",
            kb_empty=False,
            no_hit_msg=NO_KB_CONTENT_NO_HIT_MSG,
            empty_msg=NO_KB_CONTENT_EMPTY_MSG,
            total_budget_chars=budget,
        )
        assert len(kb_block) <= budget
        for idx in range(1, 6):
            assert f"[#{idx}]" in kb_block

    # Non-empty citations with whitespace-only hit content MUST NOT contradict citations with no_hit_msg
    blank_hit = ExplainKBHit(
        chunk_id="chk_blank",
        doc_id="doc_1",
        kb_id="kb_1",
        doc_name="空内容测试.md",
        version="V1.0",
        heading_path="章节",
        content="   \n\t  ",
        score=0.01,
    )
    blank_cites = build_citations([blank_hit], query="测试")
    blank_block = build_prompt_kb_block(
        [blank_hit],
        blank_cites,
        query="测试",
        kb_empty=False,
        no_hit_msg=NO_KB_CONTENT_NO_HIT_MSG,
        empty_msg=NO_KB_CONTENT_EMPTY_MSG,
        total_budget_chars=400,
    )
    assert "[#1]" in blank_block
    assert NO_KB_CONTENT_NO_HIT_MSG not in blank_block


def test_evidence_regex_pairing_stopwords_and_large_chunk_performance() -> None:
    """Paired quotes, clean alnum tokens, and bounded O(M log M) bigram fallback on 15KB chunks."""
    # 1. Paired quote extraction ignores English contraction & 1-char quoted strings
    terms_q1 = dict(extract_query_terms('don\'t use "A" or "盘中口径" in kafka.'))
    assert "盘中口径" in terms_q1
    assert "kafka" in terms_q1
    assert "kafka." not in terms_q1
    assert "in" not in terms_q1
    assert "or" not in terms_q1

    terms_q2 = dict(extract_query_terms('选择"A"或者"盘后口径"并检查T+1规则'))
    assert "盘后口径" in terms_q2
    assert "t+1" in terms_q2

    terms_q3 = dict(extract_query_terms("DON'T use '盘中口径' for 平仓线+15%"))
    assert "盘中口径" in terms_q3
    assert "平仓线" in terms_q3

    # 1b. Numeric boundary guard prevents "15%" matching inside "115%" or "15" inside "15:00"
    numeric_doc = (
        "核心规则：维保比例高于平仓线且等于预警阈值时按规则提示。"
        + ("无关过渡说明文档内容" * 30)
        + "默认盘中平仓线为115%，每日15:00切换口径。"
    )
    out_num = extract_evidence_window(numeric_doc, query="平仓线+15% 预警阈值", max_chars=120)
    assert "预警阈值" in out_num
    assert "115%" not in out_num

    # 2. 15KB chunk with 24 non-exact-matching CJK terms triggers bigram fallback without stalling event loop
    large_chunk = ("信用业务综合管理平台日常清算估值与担保比例核对风控流程说明文档。" * 480)
    assert len(large_chunk) > 14_000
    tricky_query = " ".join(f"清算估值核对异常条目{i:02d}" for i in range(24))
    t0 = time.perf_counter()
    out = extract_evidence_window(large_chunk, query=tricky_query, max_chars=720)
    elapsed_ms = (time.perf_counter() - t0) * 1000
    assert 0 < len(out) <= 720
    assert elapsed_ms < 250, f"extract_evidence_window took too long: {elapsed_ms:.1f}ms"


def test_backward_compatible_snippet_and_message_builders() -> None:
    """Legacy call signatures for make_snippet, build_citations, and _build_*_messages stay intact."""
    raw = "A" * 200
    assert len(make_snippet(raw)) == 163  # 160 + "..."
    hit = ExplainKBHit(
        chunk_id="chk_compat",
        doc_id="doc_compat",
        kb_id="kb_default",
        doc_name="兼容测试.md",
        version="V1.0",
        heading_path="章节1",
        content="普通测试内容",
        score=0.5,
    )
    cites = build_citations([hit])
    assert len(cites) == 1 and cites[0].snippet == "普通测试内容"

    exp_msgs = _build_explain_messages(
        raw_text="测试发言",
        speaker_name="他人",
        meeting_title="评审",
        rolling_context="",
        citations=cites,
        kb_empty=False,
        verbosity="standard",
    )
    assert "[#1] 兼容测试.md" in exp_msgs[1]["content"]

    ask_msgs = _build_ask_messages(
        question="测试提问",
        selected_text=None,
        segment_text=None,
        meeting_title="评审",
        rolling_context="",
        citations=cites,
        kb_empty=False,
    )
    assert "[#1] 兼容测试.md" in ask_msgs[1]["content"]


def _make_q5_q6_acceptance_hits() -> list[ExplainKBHit]:
    """Build realistic Top-5 hits mirroring real acceptance Q5/Q6 where #14 is Top-1 and #16 is #4."""
    chunk_14 = (
        "- 在融资融券盯市模块，实时抓取kafka双融盯市数据并展示。根据客户维持担保比例数值与当前生效平仓线比较，"
        "当维保比例低于平仓线+10%时，需整行标红告警；当维保比例低于平仓线+20%时，需整行标黄预警。"
        "用户可对触及平仓线的客户所在营业部负责人或业务人员发送元信消息，并可查看发送消息日志信息；\n"
        "- 在风险客户平仓线管理模块，可修改默认盘中/盘后的平仓线及预警带、告警带。"
    )
    chunk_1 = (
        "信用业务综合管理系统V2.3.0需求说明书\n\n"
        "| 版本记录 | 编写部门：金融科技部 |\n| --- | --- |\n"
        "| V2.3.0 | 新增融资融券盯市模块、平仓线管理模块、营业部人员信息管理模块、业务人员管理模块。 |"
    )
    chunk_17 = (
        "| 需求类型 | （√）新增 |\n| --- | --- |\n"
        "| 需求具体描述 | 默认平仓线管理 - 用户可对盘中平仓线（默认115%）、盘后平仓线（默认130%）、"
        "预警带（默认20%）、告警带（10%）进行修改，点击“保存默认平仓线”可保存最新修改结果。 |"
    )
    chunk_16 = "\n".join(
        [
            "| 需求类型 | （√）新增   （）修改 |",
            "| --- | --- |",
            "| 用户场景 | 实时监控双融客户维保比例、总资产等数据，并可发送元信消息 |",
            "| 业务规则 | 无 |",
            "| 输入/前置条件 | 无 |",
            (
                "| 需求具体描述 | 双融盯市表实时展示 - 表格结构：客户编码、客户姓名、内部机构编码、内部机构名称、"
                "总负债、维持担保比例、距离平仓线、生效平仓线、总资产 - 实时抓取kafka双融盯市数据并以维保比例升序排序展示，"
                "比较维保比例和当前客户生效平仓线并判断出不同告警或预警情况： "
                "【正常情况：维保比例应始终超过平仓线】 "
                "【告警整行标红：维保比例 ≤ 平仓线 + 告警区间（默认10%）】 "
                "【预警整行标黄：平仓线 + 告警区间（默认10%） ＜ 维保比例 ≤ 平仓线 + 预警区间（默认20%）】 "
                "距离平仓线 = 维保比例 − 生效平仓线； - 用户可通过“客户姓名”、“客户编码”、“内部机构名称”、“内部机构编码”条件查询，"
                "可切换“只看风险客户”筛选风险客户数据； - 点击“盯市数据导出”可导出盯市表内容； "
                "- 多选客户点击“持仓明细导出”，可批量导出已选客户持仓明细内容，每个客户持仓明细存为多个sheet页； "
                "- 用户可切换“盘中口径”和“盘后口径”，盘中口径对应盘中平仓线（默认115%），盘后口径对应盘后平仓线（默认130%）； "
                "- 每日默认在15:00之前（包含15:00）选择“盘中口径”，15:00之后选择“盘后口径” "
                "双融客户指标统计 页面展示5类统计数据： 盯市客户总数：盯市表内客户总数； "
                "告警客户：处于告警带客户数，维保比例小于等于平仓线 + 告警带区间； "
                "预警客户：处于预警带客户数，维保比例处于平仓线+告警带与平仓线+预警带之间； "
                "整体维保比例：盯市客户总资产 ÷ 盯市客户总负债 融资融券负债合计：盯市客户负债之和 "
                "盯市岗启用情况提示 - 若当前无启用盯市岗人员，在页面标红提示用户； "
                "客户详情查询 - 选择行内某客户点击“详情”可以跳转客户详情信息页查看客户详情，"
                "详情页面展示资金信息、持仓明细信息、负债明细信息（双融合约信息），其中持仓明细及合约信息可导出excel文件； "
                "发送通知及日志查询 - 选择行内某客户点击“发送通知”，弹窗展示客户盯市信息，系统会根据客户所属营业部查出营业部负责人及营业部业务人员，"
                "用户可编辑发送通知内容，可单选或多选负责人或业务人员发送通知，点击“确认发送”后，若发送成功行内将展示“发送成功”，"
                "若失败则行内展示为“发送失败”，无论发送是否成功都可继续点击重新发送通知；"
                "每半小时刷新一次已读状态，超过30天置为过期。 |"
            ),
            "| 输出/后置条件 | 实时监控双融客户维保比例、总资产等数据 |",
        ]
    )
    chunk_10 = "- 新增融资融券盯市模块，支持实时监控双融客户维保比例并标黄标红告警。"
    return [
        ExplainKBHit(
            chunk_id="chk_14",
            doc_id="doc_v230",
            kb_id="kb_v230",
            doc_name="new信用业务综合管理平台V2.3.0版本需求说明书.docx",
            version="V2.3.0",
            heading_path="四、功能需求概述 › 业务规则",
            content=chunk_14,
            score=0.032258,
        ),
        ExplainKBHit(
            chunk_id="chk_1",
            doc_id="doc_v230",
            kb_id="kb_v230",
            doc_name="new信用业务综合管理平台V2.3.0版本需求说明书.docx",
            version="V2.3.0",
            heading_path="",
            content=chunk_1,
            score=0.031746,
        ),
        ExplainKBHit(
            chunk_id="chk_17",
            doc_id="doc_v230",
            kb_id="kb_v230",
            doc_name="new信用业务综合管理平台V2.3.0版本需求说明书.docx",
            version="V2.3.0",
            heading_path="功能需求描述 › 融资融券平仓线管理模块",
            content=chunk_17,
            score=0.031545,
        ),
        ExplainKBHit(
            chunk_id="chk_16",
            doc_id="doc_v230",
            kb_id="kb_v230",
            doc_name="new信用业务综合管理平台V2.3.0版本需求说明书.docx",
            version="V2.3.0",
            heading_path="功能需求描述 › 融资融券盯市模块",
            content=chunk_16,
            score=0.031099,
        ),
        ExplainKBHit(
            chunk_id="chk_10",
            doc_id="doc_v230",
            kb_id="kb_v230",
            doc_name="new信用业务综合管理平台V2.3.0版本需求说明书.docx",
            version="V2.3.0",
            heading_path="四、功能需求概述 › 功能简述及功能目的",
            content=chunk_10,
            score=0.030536,
        ),
    ]


def test_ask_rag_q5_boundary_surplus_budget_symbol_anchoring_and_zero_temp() -> None:
    """Q5 regression: #4 detailed rule table reuses surplus budget to expose full interval formulas + temp=0.0."""
    hits = _make_q5_q6_acceptance_hits()
    question = "客户维保比例正好等于“平仓线+15%”时，应该是什么状态？"
    stub_llm = _EvidenceCapturingLLMProvider(
        required_terms=(
            "【告警整行标红：维保比例 ≤ 平仓线 + 告警区间（默认10%）】",
            "【预警整行标黄：平仓线 + 告警区间（默认10%） ＜ 维保比例 ≤ 平仓线 + 预警区间（默认20%）】",
        ),
        grounded_reply="【预警整行标黄：平仓线 + 告警区间（默认10%） ＜ 维保比例 ≤ 平仓线 + 预警区间（默认20%）】 [#4]。",
    )

    async def _run() -> None:
        res = await stream_generate_ask_answer(
            question=question,
            selected_text=None,
            segment_text=None,
            meeting_title="信用业务V2.3评审",
            prior_segments=[],
            kb_result=ExplainKBSearchResult(hits=hits, kb_empty=False),
            llm_provider=stub_llm,
        )
        assert stub_llm.captured_temperatures == [0.0]
        sys_prompt = stub_llm.captured_messages[0][0]["content"]
        kb_section = _extract_kb_section_from_user_prompt(
            stub_llm.captured_messages[0][1]["content"]
        )
        assert len(kb_section) <= 2700
        for idx in range(1, 6):
            assert f"[#{idx}]" in kb_section
        assert "【告警整行标红：维保比例 ≤ 平仓线 + 告警区间（默认10%）】" in kb_section
        assert (
            "【预警整行标黄：平仓线 + 告警区间（默认10%） ＜ 维保比例 ≤ 平仓线 + 预警区间（默认20%）】"
            in kb_section
        )
        assert "数值与区间边界核对" in sys_prompt
        assert "预警整行标黄" in res.answer_md and res.verified_indices == (4,)

    asyncio.run(_run())


def test_ask_rag_q6_conflict_disclosure_prompt_and_both_conflicting_rules_preserved() -> None:
    """Q6 regression: both conflicting boundary rules (< vs ≤) reach LLM + strict conflict-disclosure rule."""
    hits = _make_q5_q6_acceptance_hits()
    question = "客户维保比例正好等于“平仓线+10%”时，按文档应该标红还是标黄？"
    stub_llm = _EvidenceCapturingLLMProvider(
        required_terms=(
            "低于平仓线+10%",
            "维保比例 ≤ 平仓线 + 告警区间（默认10%）",
            "平仓线 + 告警区间（默认10%） ＜ 维保比例 ≤ 平仓线 + 预警区间（默认20%）",
        ),
        grounded_reply=(
            "根据客户维持担保比例数值与当前生效平仓线比较，当维保比例低于平仓线+10%时，需整行标红告警 [#1]。"
            "【告警整行标红：维保比例 ≤ 平仓线 + 告警区间（默认10%）】 [#4]。文档口径存在冲突，需人工确认。"
        ),
    )

    async def _run() -> None:
        res = await stream_generate_ask_answer(
            question=question,
            selected_text=None,
            segment_text=None,
            meeting_title="信用业务V2.3评审",
            prior_segments=[],
            kb_result=ExplainKBSearchResult(hits=hits, kb_empty=False),
            llm_provider=stub_llm,
        )
        assert stub_llm.captured_temperatures == [0.0]
        sys_prompt = stub_llm.captured_messages[0][0]["content"]
        kb_section = _extract_kb_section_from_user_prompt(
            stub_llm.captured_messages[0][1]["content"]
        )
        assert len(kb_section) <= 2700
        assert "低于平仓线+10%" in kb_section
        assert "维保比例 ≤ 平仓线 + 告警区间（默认10%）" in kb_section
        assert "平仓线 + 告警区间（默认10%） ＜ 维保比例 ≤ 平仓线 + 预警区间（默认20%）" in kb_section
        assert "反幻觉铁律" in sys_prompt
        assert "文档口径存在冲突，需人工确认" in sys_prompt
        assert "严禁自行消解" in sys_prompt
        assert "文档口径存在冲突，需人工确认" in res.answer_md
        assert res.verified_indices == (1, 4)

    asyncio.run(_run())


def test_evidence_tail_surplus_budget_does_not_expand_unrelated_zero_match_noise_hit() -> None:
    """Noise tail hits (zero match, single generic word, or HTML/arrow markup) stay capped at tail_max_chars."""
    hits = _make_q5_q6_acceptance_hits()

    # 1. Single generic query word ("文档") under full Q6 query MUST NOT expand noise chunk past 160 chars
    hits_generic = list(hits)
    hits_generic[3] = ExplainKBHit(
        chunk_id="chk_noise_generic_doc",
        doc_id="doc_v230",
        kb_id="kb_v230",
        doc_name="无关归档附录.docx",
        version="V2.3.0",
        heading_path="附录 › 签字审批",
        content="审核人签名与行政盖章归档留存流程说明文档。" * 40,
        score=0.01,
    )
    q6_full = "客户维保比例正好等于“平仓线+10%”时，按文档应该标红还是标黄？"
    cites_gen = build_citations(hits_generic, query=q6_full)
    kb_gen = build_prompt_kb_block(
        hits_generic,
        cites_gen,
        query=q6_full,
        kb_empty=False,
        no_hit_msg=NO_KB_CONTENT_NO_HIT_MSG,
        empty_msg=NO_KB_CONTENT_EMPTY_MSG,
        top_rich_count=3,
        rich_max_chars=720,
        tail_max_chars=160,
        total_budget_chars=2700,
    )
    line_4_gen = next(line for line in kb_gen.splitlines() if line.startswith("[#4]"))
    assert len(line_4_gen.split(": ", 1)[1]) <= 160

    # 2. HTML `<br>`, Markdown arrows `->`, and blockquotes `> ` under range query MUST NOT expand noise chunk
    hits_markup = list(hits)
    hits_markup[3] = ExplainKBHit(
        chunk_id="chk_noise_markup",
        doc_id="doc_v230",
        kb_id="kb_v230",
        doc_name="审批流转附录.docx",
        version="V2.3.0",
        heading_path="附录 › 流转图",
        content="草稿 -> 初审 -> 复核 -> 归档<br/>审批记录归档留存<br>" * 25,
        score=0.01,
    )
    range_q = "维保比例高于平仓线+10%且低于平仓线+20%时触发什么状态？"
    cites_mk = build_citations(hits_markup, query=range_q)
    kb_mk = build_prompt_kb_block(
        hits_markup,
        cites_mk,
        query=range_q,
        kb_empty=False,
        no_hit_msg=NO_KB_CONTENT_NO_HIT_MSG,
        empty_msg=NO_KB_CONTENT_EMPTY_MSG,
        top_rich_count=3,
        rich_max_chars=720,
        tail_max_chars=160,
        total_budget_chars=2700,
    )
    line_4_mk = next(line for line in kb_mk.splitlines() if line.startswith("[#4]"))
    assert len(line_4_mk.split(": ", 1)[1]) <= 160


def test_evidence_unquoted_compound_stems_negated_cues_and_boundary_guards() -> None:
    """Verify unquoted Q5/long query, negated comparison cues, and strict ASCII/numeric/markup boundaries."""
    # 1. Unquoted compound stem extracts clean '平仓线' (not greedy '例正好等于平仓线') and preserves Q5 formulas
    unquoted_q5 = "客户维保比例正好等于平仓线+15%时，应该是什么状态？"
    terms_uq = dict(extract_query_terms(unquoted_q5))
    assert "平仓线" in terms_uq
    assert "例正好等于平仓线" not in terms_uq
    assert "≤" in terms_uq

    hits = _make_q5_q6_acceptance_hits()
    cites_uq = build_citations(hits, query=unquoted_q5)
    kb_uq = build_prompt_kb_block(
        hits,
        cites_uq,
        query=unquoted_q5,
        kb_empty=False,
        no_hit_msg=NO_KB_CONTENT_NO_HIT_MSG,
        empty_msg=NO_KB_CONTENT_EMPTY_MSG,
        top_rich_count=3,
        rich_max_chars=720,
        tail_max_chars=160,
        tail_surplus_max_chars=480,
        total_budget_chars=2700,
    )
    assert "【告警整行标红：维保比例 ≤ 平仓线 + 告警区间（默认10%）】" in kb_uq
    assert (
        "【预警整行标黄：平仓线 + 告警区间（默认10%） ＜ 维保比例 ≤ 平仓线 + 预警区间（默认20%）】"
        in kb_uq
    )

    # 2. Long (~60-char) query does not evict `≤` alias via max_terms=24
    long_q5 = (
        "在融资融券实时盯市风险监控场景中，当普通个人客户的当前维持担保比例正好等于平仓线+15%时，"
        "系统列表行应当展示何种预警或告警颜色状态？"
    )
    terms_long = dict(extract_query_terms(long_q5))
    assert "≤" in terms_long
    assert "平仓线" in terms_long

    # 3. Negated comparison cues do not emit opposite strict inequalities
    terms_neg_ge = dict(extract_query_terms("维持担保比例不低于平仓线+10%"))
    assert "≥" in terms_neg_ge
    assert "<" not in terms_neg_ge
    assert "＜" not in terms_neg_ge

    terms_neg_le = dict(extract_query_terms("响应时间不超过3秒"))
    assert "≤" in terms_neg_le
    assert ">" not in terms_neg_le
    assert "＞" not in terms_neg_le

    # 4. Direct edge-case checks on _has_valid_ascii_or_digit_boundary
    assert _has_valid_ascii_or_digit_boundary("abc", 0, 0, "") is False
    assert _has_valid_ascii_or_digit_boundary("3.15%", 2, 5, "15%") is False
    assert _has_valid_ascii_or_digit_boundary("a15b", 1, 3, "15") is False
    assert _has_valid_ascii_or_digit_boundary("a15%", 1, 4, "15%") is False
    assert _has_valid_ascii_or_digit_boundary("t+1a", 0, 3, "t+1") is False
    assert _has_valid_ascii_or_digit_boundary("v2.3.0", 0, 4, "v2.3") is False
    assert _has_valid_ascii_or_digit_boundary("limit is 15.", 9, 11, "15") is True
    assert _has_valid_ascii_or_digit_boundary("在15:00之前", 1, 6, "15:00") is True
    assert _has_valid_ascii_or_digit_boundary("在15:00之前", 1, 3, "15") is False
    assert _has_valid_ascii_or_digit_boundary("<br>", 0, 1, "<") is False
    assert _has_valid_ascii_or_digit_boundary("<br>", 3, 4, ">") is False
    assert _has_valid_ascii_or_digit_boundary("a -> b", 3, 4, ">") is False
    assert _has_valid_ascii_or_digit_boundary("> quote", 0, 1, ">") is False
    assert _has_valid_ascii_or_digit_boundary("a < b", 2, 3, "<") is True
    assert _has_valid_ascii_or_digit_boundary("a > b", 2, 3, ">") is True


# ---------------------------------------------------------------------------
# M16-BE-001 (CCR-009): True streaming explain — incremental splitter, delta timing,
# authoritative `explain.done`, legacy fallbacks, idle timeout vs total duration cap
# ---------------------------------------------------------------------------


def _tokenize(text: str, size: int) -> list[str]:
    """Split text into fixed-size tokens so that markers are split across token boundaries."""
    return [text[idx : idx + size] for idx in range(0, len(text), size)]


class _TokenStreamLLMProvider(LLMProvider):
    """Non-mock LLM double yielding predefined tokens with a fixed inter-token delay."""

    def __init__(self, tokens: Sequence[str], *, interval_s: float = 0.0) -> None:
        self._tokens = list(tokens)
        self._interval_s = interval_s
        self.total_tokens = len(self._tokens)
        self.tokens_emitted = 0
        self.finished = False
        self.first_token_at: float | None = None
        self.finished_at: float | None = None

    @property
    def provider_name(self) -> str:
        return "token-stream"

    @property
    def model_name(self) -> str:
        return "token-stream-model"

    @property
    def is_mock(self) -> bool:
        return False

    async def test_connectivity(self, timeout_ms: int = 5000) -> ConnectivityResult:
        return ConnectivityResult(
            target="llm",
            provider=self.provider_name,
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
        for token in self._tokens:
            if self._interval_s > 0:
                await asyncio.sleep(self._interval_s)
            if self.first_token_at is None:
                self.first_token_at = time.perf_counter()
            self.tokens_emitted += 1
            yield token
        self.finished = True
        self.finished_at = time.perf_counter()


class _SilentLLMProvider(_TokenStreamLLMProvider):
    """LLM double that never yields a token (stalled upstream)."""

    async def stream_chat(
        self,
        messages: list[dict[str, str]],
        *,
        timeout_ms: int = 15000,
        temperature: float = 0.2,
    ) -> AsyncIterator[str]:
        await asyncio.sleep(5.0)
        yield "never"


class _CancellationSwallowingLLMProvider(_TokenStreamLLMProvider):
    """LLM double that ignores `CancelledError` and still completes.

    `asyncio.wait_for` returns the result of a coroutine that suppressed the cancellation
    instead of raising `TimeoutError` (CPython 3.11 and 3.13), so the total cap must also be
    enforced by an explicit elapsed-time check.
    """

    async def stream_chat(
        self,
        messages: list[dict[str, str]],
        *,
        timeout_ms: int = 15000,
        temperature: float = 0.2,
    ) -> AsyncIterator[str]:
        for token in self._tokens:
            try:
                await asyncio.sleep(self._interval_s)
            except asyncio.CancelledError:
                pass  # deliberately swallow the total-cap cancellation
            self.tokens_emitted += 1
            yield token
        self.finished = True
        self.finished_at = time.perf_counter()


def test_incremental_splitter_marker_boundaries_cross_token_and_preamble() -> None:
    splitter = IncrementalSectionSplitter()
    marked = (
        "好的，先说结论：\n"
        "<<<TALK>>>他在说积分有效期。\n"
        "<<<LOGIC>>>规则一\n"
        "<<<RELATION>>>对比 [#1]\n"
        "<<<QUESTIONS>>>问题？"
    )
    deltas: list[tuple[str, str]] = []
    for ch in marked:  # one character per token: every marker is split across tokens
        deltas.extend(splitter.feed(ch))
    deltas.extend(splitter.finish())

    assert splitter.mode == "marked"
    assert all("<<<" not in delta and ">>>" not in delta for _, delta in deltas)
    assert "好的，先说结论" not in "".join(delta for _, delta in deltas)

    order: list[str] = []
    joined: dict[str, str] = {}
    for key, delta in deltas:
        if key not in order:
            order.append(key)
        joined[key] = joined.get(key, "") + delta
    assert order == ["talk", "logic", "relation", "questions"]
    # Deltas never carry outer whitespace, so their concatenation equals the stripped section
    assert joined == {
        "talk": "他在说积分有效期。",
        "logic": "规则一",
        "relation": "对比 [#1]",
        "questions": "问题？",
    }
    # Raw section content keeps the whitespace that separated the markers
    assert splitter.sections["talk"] == "他在说积分有效期。\n"
    assert splitter.sections["logic"] == "规则一\n"
    assert splitter.sections["questions"] == "问题？"


def test_incremental_splitter_without_markers_keeps_raw_for_legacy_parse() -> None:
    short_json = '{"talk":"大白话"}'
    s1 = IncrementalSectionSplitter()
    for ch in short_json:
        assert s1.feed(ch) == []
    assert s1.mode == "detect"
    assert s1.raw_text == short_json
    assert s1.finish() == []

    long_text = "x" * 600
    s2 = IncrementalSectionSplitter()
    for idx in range(0, len(long_text), 50):
        assert s2.feed(long_text[idx : idx + 50]) == []
    assert s2.mode == "legacy"
    assert s2.raw_text == long_text

    # A short preamble followed by a marker still switches to marked mode
    s3 = IncrementalSectionSplitter()
    assert s3.feed("说明：") == []
    assert s3.feed("<<<TALK>>>正文") == [("talk", "正文")]
    assert s3.mode == "marked"


def test_incremental_splitter_holds_back_mixed_case_markers_split_across_tokens() -> None:
    """Regression (independent review H1): markers are case-insensitive, so the holdback must be too."""
    marked = "<<<Talk>>>甲<<<Logic>>>乙<<<Relation>>>丙<<<Questions>>>丁"
    expected = {"talk": "甲", "logic": "乙", "relation": "丙", "questions": "丁"}
    for step in (1, 3, 5):
        splitter = IncrementalSectionSplitter()
        emitted: list[tuple[str, str]] = []
        for idx in range(0, len(marked), step):
            emitted.extend(splitter.feed(marked[idx : idx + step]))
        emitted.extend(splitter.finish())

        assert splitter.mode == "marked", f"step={step}"
        assert {
            key: value.strip() for key, value in splitter.sections.items()
        } == expected, f"step={step}"
        assert "".join(delta for _, delta in emitted) == "甲乙丙丁", f"step={step}"
        assert all(
            "<<<" not in delta and ">>>" not in delta for _, delta in emitted
        ), f"step={step}"


def test_stream_explanation_marked_output_streams_deltas_and_done_is_authoritative() -> None:
    marked = (
        "好的，以下是解释：\n"
        "<<<TALK>>>\n积分有效期改为滚动十二个月。\n"
        "<<<LOGIC>>>\n- 每笔积分单独记录获得与过期时间\n"
        "<<<RELATION>>>\nV2 规定自然年清零 [#1]，本次为修改。\n"
        "<<<QUESTIONS>>>\n1. 存量积分怎么迁移？"
    )
    provider = _TokenStreamLLMProvider(_tokenize(marked, 6), interval_s=0.01)
    deltas: list[tuple[str, str, bool]] = []
    finished_flags: list[bool] = []

    async def _on_delta(section: str, delta: str, is_mock: bool) -> None:
        deltas.append((section, delta, is_mock))
        finished_flags.append(provider.finished)

    async def _run() -> None:
        res = await stream_generate_explanation(
            raw_text="这次积分过期改成滚动12个月，和V2的自然年清零不一样。",
            speaker_name="他人",
            meeting_title="积分评审",
            prior_segments=[],
            kb_result=ExplainKBSearchResult(hits=[], kb_empty=False),
            verbosity="standard",
            llm_provider=provider,
            on_delta=_on_delta,
        )
        assert res.is_mock is False
        assert res.citations == []
        # Every delta was pushed while the stream was still running
        assert finished_flags and all(flag is False for flag in finished_flags)

        order: list[str] = []
        joined: dict[str, str] = {}
        for section, delta, is_mock in deltas:
            assert is_mock is False
            if section not in order:
                order.append(section)
            joined[section] = joined.get(section, "") + delta
        assert order == ["talk", "logic", "relation", "questions"]
        for section in ("talk", "logic", "questions"):
            assert sum(1 for s, _, _ in deltas if s == section) >= 2
        # Zero citations: the model's raw relation text is never streamed; the authoritative
        # no-hit message is emitted once, in place (anti-hallucination iron rule, SSOT §4.3).
        assert [d for s, d, _ in deltas if s == "relation"] == [NO_KB_CONTENT_NO_HIT_MSG]

        # Provisional deltas carry the raw model text (preamble ignored, markers stripped)
        assert "好的，以下是解释" not in "".join(joined.values())
        assert "V2 规定自然年清零" not in "".join(joined.values())

        # Authoritative final sections (anti-hallucination relation)
        assert res.sections.talk == "积分有效期改为滚动十二个月。"
        assert res.sections.logic == "- 每笔积分单独记录获得与过期时间"
        assert res.sections.relation == NO_KB_CONTENT_NO_HIT_MSG
        assert res.sections.questions == "1. 存量积分怎么迁移？"

    asyncio.run(_run())


def test_stream_explanation_no_hit_relation_with_fabricated_tail_is_replaced_wholesale() -> None:
    """Regression (independent review, PR #99): with zero citations the final `relation` must be
    exactly the mandatory no-hit message, even if the model reply merely contains the phrase and
    appends a fabricated tail with a dangling `[#1]`."""
    marked = (
        "<<<TALK>>>积分有效期改为滚动十二个月。"
        "<<<LOGIC>>>- 每笔积分单独记录获得与过期时间"
        "<<<RELATION>>>知识库中未找到相关内容。不过据我记得 V2 PRD §3.2 规定自然年清零 [#1]。"
        "<<<QUESTIONS>>>1. 存量积分怎么迁移？"
    )
    provider = _TokenStreamLLMProvider(_tokenize(marked, 5), interval_s=0.0)
    deltas: list[tuple[str, str]] = []

    async def _on_delta(section: str, delta: str, _is_mock: bool) -> None:
        deltas.append((section, delta))

    async def _run() -> None:
        res = await stream_generate_explanation(
            raw_text="这次积分过期改成滚动12个月，和V2的自然年清零不一样。",
            speaker_name="他人",
            meeting_title="积分评审",
            prior_segments=[],
            kb_result=ExplainKBSearchResult(hits=[], kb_empty=False),
            verbosity="standard",
            llm_provider=provider,
            on_delta=_on_delta,
        )
        assert res.citations == []
        assert res.sections.relation == NO_KB_CONTENT_NO_HIT_MSG
        assert "V2 PRD" not in res.sections.relation
        assert "[#1]" not in res.sections.relation
        assert "".join(d for s, d in deltas if s == "relation") == NO_KB_CONTENT_NO_HIT_MSG

    asyncio.run(_run())


def test_stream_explanation_first_delta_arrives_within_500ms_of_first_token() -> None:
    marked = (
        "<<<TALK>>>积分有效期从每年底统一清零改成每笔积分满十二个月过期。"
        "<<<LOGIC>>>- 每笔积分单独记录获得时间与过期时间\n- 抵扣优先消耗最早过期的积分"
        "<<<RELATION>>>知识库中未找到相关内容"
        "<<<QUESTIONS>>>1. 存量积分如何迁移？"
    )
    provider = _TokenStreamLLMProvider(_tokenize(marked, 5), interval_s=0.03)

    async def _run() -> None:
        first_delta_at: float | None = None
        finished_at_first_delta: bool | None = None

        async def _on_delta(_section: str, _delta: str, _is_mock: bool) -> None:
            nonlocal first_delta_at, finished_at_first_delta
            if first_delta_at is None:
                first_delta_at = time.perf_counter()
                finished_at_first_delta = provider.finished

        await stream_generate_explanation(
            raw_text="这次积分过期改成滚动12个月，和V2的自然年清零不一样。",
            speaker_name="他人",
            meeting_title="积分评审",
            prior_segments=[],
            kb_result=ExplainKBSearchResult(hits=[], kb_empty=False),
            verbosity="standard",
            llm_provider=provider,
            on_delta=_on_delta,
        )
        assert provider.first_token_at is not None
        assert provider.finished_at is not None
        assert first_delta_at is not None
        assert finished_at_first_delta is False
        lag_ms = (first_delta_at - provider.first_token_at) * 1000.0
        assert 0.0 <= lag_ms <= 500.0, f"first delta lagged {lag_ms:.1f}ms behind first token"
        stream_ms = (provider.finished_at - provider.first_token_at) * 1000.0
        assert stream_ms > 500.0, (
            "stream must outlast the 500ms budget so a buffered implementation would fail"
        )

    asyncio.run(_run())


def test_stream_explanation_legacy_json_markdown_and_plain_outputs_still_parse() -> None:
    # M21-BE-001: complete legacy structured outputs (all required blocks present) still parse;
    # unmarked plain text can only fill `talk` and must now fail as a partial response.
    cases = [
        (
            '{"talk":"大白话","logic":"规则","relation":"编造引用","questions":"问题"}',
            {"talk": "大白话", "logic": "规则", "questions": "问题"},
        ),
        (
            "### 🗣 他在说什么\nOllama解读\n### 🧩 业务逻辑\n本地逻辑\n"
            "### 📚 和以往需求的关系\n无\n### ❓ 你可以问\n问题A",
            {"talk": "Ollama解读", "logic": "本地逻辑", "questions": "问题A"},
        ),
    ]

    async def _run() -> None:
        for raw, expected in cases:
            provider = _TokenStreamLLMProvider(_tokenize(raw, 7))
            deltas: list[tuple[str, str, bool]] = []

            async def _on_delta(section: str, delta: str, is_mock: bool) -> None:
                deltas.append((section, delta, is_mock))

            res = await stream_generate_explanation(
                raw_text="这次积分过期改成滚动12个月。",
                speaker_name="他人",
                meeting_title="积分评审",
                prior_segments=[],
                kb_result=ExplainKBSearchResult(hits=[], kb_empty=False),
                verbosity="standard",
                llm_provider=provider,
                on_delta=_on_delta,
            )
            for key, value in expected.items():
                assert getattr(res.sections, key) == value
            assert res.sections.relation == NO_KB_CONTENT_NO_HIT_MSG
            # Legacy output cannot be streamed: final sections are emitted in chunks and match `done`
            for key in ("talk", "logic", "relation", "questions"):
                joined = "".join(delta for section, delta, _ in deltas if section == key)
                assert joined == getattr(res.sections, key)

        plain_provider = _TokenStreamLLMProvider(
            _tokenize("就是直接把积分有效期改成滚动十二个月。", 7)
        )
        with pytest.raises(AppError) as exc_info:
            await stream_generate_explanation(
                raw_text="这次积分过期改成滚动12个月。",
                speaker_name="他人",
                meeting_title="积分评审",
                prior_segments=[],
                kb_result=ExplainKBSearchResult(hits=[], kb_empty=False),
                verbosity="standard",
                llm_provider=plain_provider,
            )
        assert exc_info.value.code == ErrorCode.PROVIDER_UNREACHABLE
        assert "parsed" in exc_info.value.message

    asyncio.run(_run())


def test_stream_explanation_missing_marker_uses_fallback_and_concise_filters_deltas() -> None:
    hit = ExplainKBHit(
        chunk_id="chk_stream",
        doc_id="doc_stream",
        kb_id="default",
        doc_name="01-PRD-积分体系-V2.0.md",
        version="V2.0",
        heading_path="积分体系 V2 › 3. 规则 › 3.2 过期策略",
        content="V2 规定所有积分按自然年每年 12 月 31 日 24:00 统一清零。",
        score=0.03,
    )

    async def _run() -> None:
        # 1. standard: RELATION marker missing -> required section missing -> explicit failure.
        # M21-BE-001: 不再用 Mock 模板补缺段。
        provider = _TokenStreamLLMProvider(
            _tokenize("<<<TALK>>>大白话\n<<<LOGIC>>>规则\n<<<QUESTIONS>>>问题", 5)
        )
        with pytest.raises(AppError) as exc_info:
            await stream_generate_explanation(
                raw_text="这次积分过期改成滚动12个月，和V2的自然年清零不一样。",
                speaker_name="他人",
                meeting_title="积分评审",
                prior_segments=[],
                kb_result=ExplainKBSearchResult(hits=[hit], kb_empty=False),
                verbosity="standard",
                llm_provider=provider,
            )
        assert exc_info.value.code == ErrorCode.PROVIDER_UNREACHABLE
        assert "relation" in exc_info.value.message

        # 2. concise: model emits all four markers, but only talk/questions deltas may be pushed
        provider2 = _TokenStreamLLMProvider(
            _tokenize(
                "<<<TALK>>>大白话\n<<<LOGIC>>>规则\n<<<RELATION>>>对比 [#1]\n<<<QUESTIONS>>>问题",
                5,
            )
        )
        deltas2: list[tuple[str, str]] = []

        async def _collect2(section: str, delta: str, _is_mock: bool) -> None:
            deltas2.append((section, delta))

        res2 = await stream_generate_explanation(
            raw_text="这次积分过期改成滚动12个月，和V2的自然年清零不一样。",
            speaker_name="他人",
            meeting_title="积分评审",
            prior_segments=[],
            kb_result=ExplainKBSearchResult(hits=[hit], kb_empty=False),
            verbosity="concise",
            llm_provider=provider2,
            on_delta=_collect2,
        )
        assert {section for section, _ in deltas2} == {"talk", "questions"}
        assert res2.sections.talk == "大白话"
        assert res2.sections.questions == "问题"
        assert res2.sections.logic == ""
        assert res2.sections.relation == ""

    asyncio.run(_run())


def test_stream_explanation_idle_timeout_raises_explain_timeout() -> None:
    provider = _SilentLLMProvider([])

    async def _run() -> None:
        started = time.perf_counter()
        with pytest.raises(AppError) as exc_info:
            await stream_generate_explanation(
                raw_text="这次积分过期改成滚动12个月。",
                speaker_name="他人",
                meeting_title="积分评审",
                prior_segments=[],
                kb_result=ExplainKBSearchResult(hits=[], kb_empty=False),
                verbosity="standard",
                llm_provider=provider,
                timeout_ms=120,
                idle_timeout_ms=120,
            )
        assert exc_info.value.code == ErrorCode.EXPLAIN_TIMEOUT
        assert (time.perf_counter() - started) < 2.0

    asyncio.run(_run())


def _make_explain_service(
    tmp_path: Path,
    db_name: str,
    **service_kwargs: Any,
) -> tuple[ExplainService, dict[str, Any]]:
    db = Database(tmp_path / db_name)
    db.initialize()
    settings_repo = SettingsRepository(db)
    meeting_repo = MeetingRepository(db)
    explain_repo = ExplainRepository(db)
    secret_store = InMemorySecretStore()
    registry = ProviderRegistry()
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
        enable_pause_timer=False,
        **service_kwargs,
    )
    return service, {
        "settings_repo": settings_repo,
        "meeting_repo": meeting_repo,
        "explain_repo": explain_repo,
        "registry": registry,
        "emitted": emitted,
    }


def _draft_for(meeting_id: str, utterance_id: str) -> SegmentDraft:
    return SegmentDraft(
        meeting_id=meeting_id,
        speaker_id="spk_other",
        speaker_name="他人",
        speaker_color="#2563eb",
        start_ms=0,
        end_ms=2000,
        raw_text="这次积分过期改成滚动12个月，和V2的自然年清零不一样。",
        utterance_ids=[utterance_id],
        trigger_reason="pause",
    )


_LONG_MARKED_OUTPUT = (
    "<<<TALK>>>"
    + ("积分有效期从自然年清零改为滚动十二个月。" * 4)
    + "<<<LOGIC>>>- 每笔积分单独记录获得时间与过期时间"
    + "<<<RELATION>>>知识库中未找到相关内容"
    + "<<<QUESTIONS>>>1. 存量积分如何迁移？"
)


def test_explain_idle_timeout_does_not_cut_continuous_token_stream(tmp_path: Path) -> None:
    service, ctx = _make_explain_service(
        tmp_path,
        "idle_stream.db",
        explain_timeout_ms=400,
        explain_total_timeout_ms=5000,
    )
    ctx["meeting_repo"].create_meeting(
        meeting_id="mtg_idle",
        title="空闲超时",
        kb_ids=[],
        source_mode="mock",
    )
    provider = _TokenStreamLLMProvider(_tokenize(_LONG_MARKED_OUTPUT, 4), interval_s=0.05)
    ctx["registry"].resolve_llm = lambda *args, **kwargs: provider  # type: ignore[method-assign]

    async def _run() -> None:
        seg = await service.enqueue_segment_draft(_draft_for("mtg_idle", "utt_idle"))
        await service.wait_for_meeting_tasks("mtg_idle", timeout_s=10.0)

        loaded = ctx["explain_repo"].get_segment(seg.segment_id)
        assert loaded is not None and loaded.status == "done"
        assert loaded.explanation is not None
        assert loaded.explanation.error_message is None
        # Stream ran ~2s: far beyond the 400ms idle window, so only an idle timeout can pass this
        assert loaded.explanation.latency_ms >= 1500

        deltas = [payload for event_type, payload in ctx["emitted"] if event_type == "explain.delta"]
        dones = [payload for event_type, payload in ctx["emitted"] if event_type == "explain.done"]
        assert len(deltas) >= 10
        assert len(dones) == 1
        event_types = [event_type for event_type, _ in ctx["emitted"]]
        assert event_types.index("explain.delta") < event_types.index("explain.done")

    asyncio.run(_run())


def test_explain_total_timeout_cap_triggers_fallback_profile(tmp_path: Path) -> None:
    service, ctx = _make_explain_service(
        tmp_path,
        "total_cap.db",
        explain_timeout_ms=5000,
        explain_total_timeout_ms=300,
    )
    ctx["meeting_repo"].create_meeting(
        meeting_id="mtg_total",
        title="总时长兜底",
        kb_ids=[],
        source_mode="mock",
    )
    slow_stream = _TokenStreamLLMProvider(_tokenize(_LONG_MARKED_OUTPUT, 4), interval_s=0.05)
    fast_fallback = MockLLMProvider(model="backup-mock-gpt")

    def _resolve(
        settings: dict[str, Any],
        secrets: InMemorySecretStore,
        profile_id: str | None = None,
    ) -> LLMProvider:
        return fast_fallback if profile_id == "fallback-fast" else slow_stream

    ctx["registry"].resolve_llm = _resolve  # type: ignore[method-assign]
    cfg = default_settings_dict()
    cfg["llm"] = {
        "primary_profile_id": "primary-stream",
        "fallback_profile_id": "fallback-fast",
        "profiles": [
            {
                "id": "primary-stream",
                "name": "Stream",
                "provider": "openai",
                "base_url": "",
                "model": "stream",
            },
            {
                "id": "fallback-fast",
                "name": "Fast",
                "provider": "mock",
                "base_url": "",
                "model": "backup-mock-gpt",
            },
        ],
    }
    ctx["settings_repo"].save_settings(cfg)

    async def _run() -> None:
        seg = await service.enqueue_segment_draft(_draft_for("mtg_total", "utt_total"))
        await service.wait_for_meeting_tasks("mtg_total", timeout_s=10.0)

        loaded = ctx["explain_repo"].get_segment(seg.segment_id)
        assert loaded is not None and loaded.status == "done"
        assert loaded.explanation is not None
        assert loaded.explanation.used_fallback is True
        assert loaded.explanation.model == "backup-mock-gpt"
        # The stream kept producing tokens (5000ms idle window never hit) but the 300ms total
        # cap fired. Whether the stream itself was cut short depends on where the cancellation
        # landed: an inner `wait_for(__anext__())` can swallow it and let the stream finish
        # (CPython 3.11), so only the outcome is asserted here. The deterministic
        # "swallowed cancellation" case is covered by
        # test_explain_total_timeout_cap_survives_cancellation_swallowing_provider.
        assert slow_stream.tokens_emitted <= slow_stream.total_tokens

    asyncio.run(_run())


def test_explain_total_timeout_cap_survives_cancellation_swallowing_provider(
    tmp_path: Path,
) -> None:
    """A provider that swallows the cancellation must not bypass the total cap."""
    service, ctx = _make_explain_service(
        tmp_path,
        "total_cap_swallow.db",
        explain_timeout_ms=5000,
        explain_total_timeout_ms=300,
    )
    ctx["meeting_repo"].create_meeting(
        meeting_id="mtg_swallow",
        title="吞掉取消",
        kb_ids=[],
        source_mode="mock",
    )
    stubborn = _CancellationSwallowingLLMProvider(
        _tokenize(_LONG_MARKED_OUTPUT, 4), interval_s=0.05
    )
    fast_fallback = MockLLMProvider(model="backup-mock-gpt")

    def _resolve(
        settings: dict[str, Any],
        secrets: InMemorySecretStore,
        profile_id: str | None = None,
    ) -> LLMProvider:
        return fast_fallback if profile_id == "fallback-fast" else stubborn

    ctx["registry"].resolve_llm = _resolve  # type: ignore[method-assign]
    cfg = default_settings_dict()
    cfg["llm"] = {
        "primary_profile_id": "primary-stream",
        "fallback_profile_id": "fallback-fast",
        "profiles": [
            {
                "id": "primary-stream",
                "name": "Stream",
                "provider": "openai",
                "base_url": "",
                "model": "stream",
            },
            {
                "id": "fallback-fast",
                "name": "Fast",
                "provider": "mock",
                "base_url": "",
                "model": "backup-mock-gpt",
            },
        ],
    }
    ctx["settings_repo"].save_settings(cfg)

    async def _run() -> None:
        seg = await service.enqueue_segment_draft(_draft_for("mtg_swallow", "utt_swallow"))
        await service.wait_for_meeting_tasks("mtg_swallow", timeout_s=10.0)

        loaded = ctx["explain_repo"].get_segment(seg.segment_id)
        assert loaded is not None and loaded.status == "done"
        assert loaded.explanation is not None
        assert loaded.explanation.used_fallback is True
        assert loaded.explanation.model == "backup-mock-gpt"

    asyncio.run(_run())


def test_explain_idle_timeout_without_fallback_marks_segment_failed(tmp_path: Path) -> None:
    service, ctx = _make_explain_service(
        tmp_path,
        "idle_failed.db",
        explain_timeout_ms=200,
        explain_total_timeout_ms=5000,
    )
    ctx["meeting_repo"].create_meeting(
        meeting_id="mtg_stall",
        title="无 token",
        kb_ids=[],
        source_mode="mock",
    )
    ctx["registry"].resolve_llm = lambda *args, **kwargs: _SilentLLMProvider([])  # type: ignore[method-assign]

    async def _run() -> None:
        started = time.perf_counter()
        seg = await service.enqueue_segment_draft(_draft_for("mtg_stall", "utt_stall"))
        await service.wait_for_meeting_tasks("mtg_stall", timeout_s=10.0)
        elapsed = time.perf_counter() - started

        loaded = ctx["explain_repo"].get_segment(seg.segment_id)
        assert loaded is not None and loaded.status == "failed"
        assert loaded.explanation is not None
        assert loaded.explanation.error_message is not None
        assert "idle: no token for 200ms" in loaded.explanation.error_message
        errors = [payload for event_type, payload in ctx["emitted"] if event_type == "error"]
        assert len(errors) == 1
        assert errors[0]["code"] == "EXPLAIN_TIMEOUT"
        assert elapsed < 2.0

    asyncio.run(_run())


def test_explain_default_timeouts_and_20s_continuous_stream_is_not_cut(tmp_path: Path) -> None:
    assert DEFAULT_EXPLAIN_TIMEOUT_MS == 15_000
    assert DEFAULT_EXPLAIN_TOTAL_TIMEOUT_MS == 60_000
    service, ctx = _make_explain_service(tmp_path, "ac4_20s.db")
    assert service.explain_timeout_ms == 15_000
    assert service.explain_total_timeout_ms == 60_000
    ctx["meeting_repo"].create_meeting(
        meeting_id="mtg_ac4",
        title="AC-4",
        kb_ids=[],
        source_mode="mock",
    )
    # 200 tokens x 100ms = 20s of continuous output: exceeds the old 15s total wall-clock timeout
    provider = _TokenStreamLLMProvider(
        ["<<<TALK>>>"]
        + ["积分"] * 196
        + ["<<<LOGIC>>>规则", "<<<RELATION>>>知识库中未找到相关内容", "<<<QUESTIONS>>>问题"],
        interval_s=0.1,
    )
    ctx["registry"].resolve_llm = lambda *args, **kwargs: provider  # type: ignore[method-assign]

    async def _run() -> None:
        seg = await service.enqueue_segment_draft(_draft_for("mtg_ac4", "utt_ac4"))
        await service.wait_for_meeting_tasks("mtg_ac4", timeout_s=40.0)

        loaded = ctx["explain_repo"].get_segment(seg.segment_id)
        assert loaded is not None and loaded.status == "done"
        assert loaded.explanation is not None
        assert loaded.explanation.error_message is None
        assert provider.tokens_emitted == provider.total_tokens
        assert loaded.explanation.latency_ms >= 19_000

    asyncio.run(_run())
