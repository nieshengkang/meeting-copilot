"""M21-BE-001（Wave 21）模型空响应与模板隔离 — 回归测试。

覆盖：
- AC-1：空白 / 仅 [DONE] / 错误帧 / 断流 / 缺段 分别走 HTTP 流桩，不得回退到 Mock 模板；
  简洁档只校验 talk+questions。无证据时系统指定 relation 文案仍可使用。
- AC-2：首模型空响应失败后，已有备用配置按现有 attempt 契约重试，旧增量不混入终稿；
  无备用或均失败显式失败、可重试、不覆盖上一份成功结果或人工纪要。
- AC-3：真实路径（正常 + 异常）不得调用 Mock 内容生成方法；显式 Mock 的 is_mock 来源标记不变。
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import httpx
import pytest

from app.core.errors import AppError, ErrorCode
from app.core.secrets import InMemorySecretStore
from app.domain.explain.asker import stream_generate_ask_answer
from app.domain.explain.explainer import (
    ExplainKBHit,
    ExplainKBSearchResult,
    stream_generate_explanation,
)
from app.domain.explain.segmenter import SegmentDraft
from app.domain.explain.service import ExplainService
from app.domain.v1enh.glossary import extract_terms_rule_based, extract_terms_with_llm
from app.domain.v1enh.service import V1EnhService
from app.domain.v1enh.summary import SUMMARY_SECTION_HEADINGS, generate_meeting_summary
from app.providers.base import ConnectivityResult, LLMProvider
from app.providers.mock import MockLLMProvider
from app.providers.openai_compat import OpenAICompatLLMProvider
from app.providers.registry import ProviderRegistry
from app.storage.database import Database
from app.storage.explain_repo import ExplainRepository
from app.storage.kb_repo import KBRepository, SearchCandidateChunk
from app.storage.meeting_repo import MeetingRecord, MeetingRepository, UtteranceView
from app.storage.settings_repo import SettingsRepository, default_settings_dict
from app.storage.v1enh_repo import V1EnhRepository


# ---------------------------------------------------------------------------
# HTTP SSE helpers
# ---------------------------------------------------------------------------


def _sse_bytes(chunks: list[str], *, done: bool = True) -> bytes:
    parts = [
        "data: "
        + json.dumps({"choices": [{"delta": {"content": chunk}}]}, ensure_ascii=False)
        + "\n\n"
        for chunk in chunks
    ]
    if done:
        parts.append("data: [DONE]\n\n")
    return "".join(parts).encode("utf-8")


def _http_llm_provider(body: bytes, *, model: str = "stub-gpt") -> OpenAICompatLLMProvider:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            headers={"Content-Type": "text/event-stream"},
            content=body,
        )

    return OpenAICompatLLMProvider(
        provider="openai",
        base_url="http://127.0.0.1:11434/v1",
        model=model,
        api_key="sk-test-wave21",
        transport=httpx.MockTransport(handler),
    )


_VALID_MARKED = (
    "<<<TALK>>>积分有效期从自然年清零改为滚动十二个月。"
    "<<<LOGIC>>>- 每笔积分单独记录获得时间与过期时间"
    "<<<RELATION>>>知识库中未找到相关内容"
    "<<<QUESTIONS>>>1. 存量积分如何迁移？"
)

_VALID_SUMMARY_MD = "\n".join(
    [
        "# 会议纪要：空响应隔离测试",
        "",
        "## 1. 会议信息",
        "- 主题：空响应隔离测试",
        "",
        "## 2. 议题列表",
        "- 积分过期规则",
        "",
        "## 3. 核心结论",
        "- 改为滚动 12 个月",
        "",
        "## 4. 需求变更点",
        "- 无历史出处",
        "",
        "## 5. 待确认问题",
        "- 无",
        "",
        "## 6. Action Items",
        "- 无",
        "",
        "## 7. 风险与依赖",
        "- 无",
    ]
)


def _assert_app_error(exc: pytest.ExceptionInfo[AppError]) -> None:
    assert exc.value.code == ErrorCode.PROVIDER_UNREACHABLE
    assert exc.value.status_code == 502


# ---------------------------------------------------------------------------
# AC-1: HTTP stream cases — explanation
# ---------------------------------------------------------------------------


def _explanation_case_payload(case_id: str) -> bytes:
    if case_id == "empty_body":
        return b""
    if case_id == "done_only":
        return b"data: [DONE]\n\n"
    if case_id == "whitespace":
        return _sse_bytes(["  \n\t "])
    if case_id == "error_frame":
        return b'data: {"error": {"message": "quota exceeded", "type": "insufficient_quota"}}\n\n'
    if case_id == "broken_stream":
        return _sse_bytes(["<<<TALK>>>断流前的片段", "<<<LOGIC>>>断流前的逻辑"], done=False)
    if case_id == "missing_section":
        return _sse_bytes(
            ["<<<TALK>>>只有说话块", "<<<RELATION>>>知识库中未找到相关内容", "<<<QUESTIONS>>>只有问题块"]
        )
    if case_id == "unparseable_text":
        return _sse_bytes(["这里是一段完全没有区块标记的普通文本"])
    raise AssertionError(case_id)


@pytest.mark.parametrize(
    "case_id",
    [
        "empty_body",
        "done_only",
        "whitespace",
        "error_frame",
        "broken_stream",
        "missing_section",
        "unparseable_text",
    ],
)
def test_explanation_http_stream_invalid_output_never_falls_back_to_template(
    case_id: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """AC-1: every invalid stream shape must raise explicitly (no Mock template, no success)."""
    mock_calls: list[str] = []

    def _forbidden_builder(*args: Any, **kwargs: Any) -> dict[str, str]:
        mock_calls.append("build_explain_sections")
        raise AssertionError("MockLLMProvider.build_explain_sections called on real path")

    monkeypatch.setattr(MockLLMProvider, "build_explain_sections", staticmethod(_forbidden_builder))

    async def _run() -> None:
        with pytest.raises(AppError) as exc_info:
            await stream_generate_explanation(
                raw_text="这次积分过期改成滚动12个月，和V2的自然年清零不一样。",
                speaker_name="他人",
                meeting_title="积分评审",
                prior_segments=[],
                kb_result=ExplainKBSearchResult(hits=[], kb_empty=False),
                verbosity="standard",
                llm_provider=_http_llm_provider(_explanation_case_payload(case_id)),
            )
        _assert_app_error(exc_info)

    asyncio.run(_run())
    assert mock_calls == []


def test_explanation_concise_validates_only_talk_and_questions() -> None:
    """AC-1: concise profile requires only talk/questions; missing logic/relation is not a fault."""
    body = _sse_bytes(["<<<TALK>>>简洁大白话<<<QUESTIONS>>>1. 存量怎么办？"])
    provider = _http_llm_provider(body)

    async def _run() -> None:
        res = await stream_generate_explanation(
            raw_text="这次积分过期改成滚动12个月，和V2的自然年清零不一样。",
            speaker_name="他人",
            meeting_title="积分评审",
            prior_segments=[],
            kb_result=ExplainKBSearchResult(hits=[], kb_empty=False),
            verbosity="concise",
            llm_provider=provider,
        )
        assert res.sections.talk == "简洁大白话"
        assert res.sections.questions == "1. 存量怎么办？"
        assert res.sections.logic == ""
        assert res.sections.relation == ""
        assert res.is_mock is False

    asyncio.run(_run())


def test_explanation_no_evidence_system_relation_text_still_allowed() -> None:
    """AC-1: with zero citations the system-designated no-hit text may replace a missing relation."""
    body = _sse_bytes(["<<<TALK>>>大白话<<<LOGIC>>>逻辑<<<QUESTIONS>>>问题"])
    provider = _http_llm_provider(body)

    async def _run() -> None:
        res = await stream_generate_explanation(
            raw_text="这次积分过期改成滚动12个月。",
            speaker_name="他人",
            meeting_title="积分评审",
            prior_segments=[],
            kb_result=ExplainKBSearchResult(hits=[], kb_empty=False),
            verbosity="standard",
            llm_provider=provider,
        )
        assert "知识库中未找到相关内容" in res.sections.relation
        assert res.citations == []

    asyncio.run(_run())


def test_explanation_missing_required_section_with_citation_raises() -> None:
    """AC-1 缺段: with a real citation, a missing relation block cannot silently borrow template text."""
    hit = ExplainKBHit(
        chunk_id="chk_w21",
        doc_id="doc_w21",
        kb_id="default",
        doc_name="01-PRD-积分体系-V2.0.md",
        version="V2.0",
        heading_path="积分体系 V2 › 3. 规则 › 3.2 过期策略",
        content="V2 规定所有积分按自然年每年 12 月 31 日 24:00 统一清零。",
        score=0.03,
    )
    body = _sse_bytes(
        [
            "<<<TALK>>>大白话",
            "<<<LOGIC>>>逻辑",
            "<<<QUESTIONS>>>1. 存量积分怎么迁移？",
        ]
    )

    async def _run() -> None:
        with pytest.raises(AppError) as exc_info:
            await stream_generate_explanation(
                raw_text="这次积分过期改成滚动12个月。",
                speaker_name="他人",
                meeting_title="积分评审",
                prior_segments=[],
                kb_result=ExplainKBSearchResult(hits=[hit], kb_empty=False),
                verbosity="standard",
                llm_provider=_http_llm_provider(body),
            )
        _assert_app_error(exc_info)

    asyncio.run(_run())


# ---------------------------------------------------------------------------
# AC-1: HTTP stream cases — ask & summary
# ---------------------------------------------------------------------------


def _ask_with_evidence() -> ExplainKBSearchResult:
    # Wave 23: an empty KB short-circuits locally and cannot exercise provider isolation.
    return ExplainKBSearchResult(hits=[ExplainKBHit(
        chunk_id="chk_ask", doc_id="doc_ask", kb_id="default",
        doc_name="积分.md", version="V2.0", heading_path="过期策略",
        content="积分按自然年清零。", score=0.95,
    )])


@pytest.mark.parametrize(
    "body",
    [
        b"",
        b"data: [DONE]\n\n",
        _sse_bytes([" \n\t "]),
        b'data: {"error": {"message": "upstream exploded"}}\n\n',
    ],
    ids=["empty_body", "done_only", "whitespace", "error_frame"],
)
def test_ask_http_stream_empty_never_falls_back_to_mock_answer(
    body: bytes,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def _forbidden_builder(*args: Any, **kwargs: Any) -> str:
        raise AssertionError("MockLLMProvider.build_ask_answer called on real path")

    monkeypatch.setattr(MockLLMProvider, "build_ask_answer", staticmethod(_forbidden_builder))

    async def _run() -> None:
        with pytest.raises(AppError) as exc_info:
            await stream_generate_ask_answer(
                question="老逻辑是什么？",
                selected_text=None,
                segment_text=None,
                meeting_title="积分评审",
                prior_segments=[],
                kb_result=_ask_with_evidence(),
                llm_provider=_http_llm_provider(body),
            )
        _assert_app_error(exc_info)

    asyncio.run(_run())


def _summary_meeting() -> MeetingRecord:
    return MeetingRecord(
        id="mtg_w21_sum",
        title="空响应隔离测试",
        kb_ids=[],
        status="ended",
        source_mode="replay",
        started_at="2026-12-22T00:00:00Z",
        ended_at="2026-12-22T00:01:00Z",
        duration_s=60,
        created_at="2026-12-22T00:00:00Z",
    )


def _summary_utterances() -> list[UtteranceView]:
    return [
        UtteranceView(
            utterance_id="utt_w21_1",
            meeting_id="mtg_w21_sum",
            speaker_id="spk_other",
            speaker_name="他人",
            speaker_color="#2563eb",
            channel="loopback",
            text="这次积分过期改成滚动12个月，和V2的自然年清零不一样。",
            start_ms=0,
            end_ms=1500,
            created_at="2026-12-22T00:00:01Z",
        )
    ]


@pytest.mark.parametrize(
    "body",
    [
        b"",
        b"data: [DONE]\n\n",
        _sse_bytes([" \n\t "]),
        b'data: {"error": {"message": "upstream exploded"}}\n\n',
        _sse_bytes(["## 1. 会议信息\n- 只有一块"]),
    ],
    ids=["empty_body", "done_only", "whitespace", "error_frame", "missing_sections"],
)
def test_summary_http_stream_empty_never_falls_back_to_mock_template(
    body: bytes,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import app.domain.v1enh.summary as summary_module

    def _forbidden(*args: Any, **kwargs: Any) -> str:
        raise AssertionError("_build_mock_summary called on real path")

    monkeypatch.setattr(summary_module, "_build_mock_summary", _forbidden)

    async def _run() -> None:
        with pytest.raises(AppError) as exc_info:
            await generate_meeting_summary(
                meeting=_summary_meeting(),
                utterances=_summary_utterances(),
                segments=[],
                qas=[],
                llm_provider=_http_llm_provider(body),
                map_reduce_threshold=6000,
            )
        _assert_app_error(exc_info)

    asyncio.run(_run())


def test_summary_map_stage_empty_response_raises_before_reduce() -> None:
    """AC-1 逐段校验 Map：a blank Map stage must fail, not fabricate a stage summary."""
    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        return httpx.Response(
            200,
            headers={"Content-Type": "text/event-stream"},
            content=b"data: [DONE]\n\n",
        )

    provider = OpenAICompatLLMProvider(
        provider="openai",
        base_url="http://127.0.0.1:11434/v1",
        model="stub-gpt",
        api_key="sk-test-wave21",
        transport=httpx.MockTransport(handler),
    )
    long_utterance = UtteranceView(
        utterance_id="utt_w21_long",
        meeting_id="mtg_w21_sum",
        speaker_id="spk_other",
        speaker_name="他人",
        speaker_color="#2563eb",
        channel="loopback",
        text="积分规则讨论" * 80,
        start_ms=0,
        end_ms=3000,
        created_at="2026-12-22T00:00:01Z",
    )

    async def _run() -> None:
        with pytest.raises(AppError) as exc_info:
            await generate_meeting_summary(
                meeting=_summary_meeting(),
                utterances=[long_utterance],
                segments=[],
                qas=[],
                llm_provider=provider,
                map_reduce_threshold=100,
            )
        _assert_app_error(exc_info)
        assert "map" in exc_info.value.message.lower()

    asyncio.run(_run())
    assert calls == [1]


# ---------------------------------------------------------------------------
# AC-3: real success path / Mock source markers
# ---------------------------------------------------------------------------


def test_http_stub_valid_real_outputs_succeed_without_any_mock_builder(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import app.domain.v1enh.summary as summary_module

    def _forbidden_explain(*args: Any, **kwargs: Any) -> dict[str, str]:
        raise AssertionError("build_explain_sections called")

    def _forbidden_ask(*args: Any, **kwargs: Any) -> str:
        raise AssertionError("build_ask_answer called")

    def _forbidden_summary(*args: Any, **kwargs: Any) -> str:
        raise AssertionError("_build_mock_summary called")

    monkeypatch.setattr(MockLLMProvider, "build_explain_sections", staticmethod(_forbidden_explain))
    monkeypatch.setattr(MockLLMProvider, "build_ask_answer", staticmethod(_forbidden_ask))
    monkeypatch.setattr(summary_module, "_build_mock_summary", _forbidden_summary)

    async def _run() -> None:
        exp = await stream_generate_explanation(
            raw_text="这次积分过期改成滚动12个月。",
            speaker_name="他人",
            meeting_title="积分评审",
            prior_segments=[],
            kb_result=ExplainKBSearchResult(hits=[], kb_empty=False),
            verbosity="standard",
            llm_provider=_http_llm_provider(_sse_bytes([_VALID_MARKED])),
        )
        assert exp.is_mock is False
        assert exp.sections.talk == "积分有效期从自然年清零改为滚动十二个月。"
        assert exp.sections.logic == "- 每笔积分单独记录获得时间与过期时间"
        assert exp.sections.questions == "1. 存量积分如何迁移？"

        ask = await stream_generate_ask_answer(
            question="老逻辑是什么？",
            selected_text=None,
            segment_text=None,
            meeting_title="积分评审",
            prior_segments=[],
            kb_result=_ask_with_evidence(),
            llm_provider=_http_llm_provider(_sse_bytes(["积分按自然年清零 [#1]。"])),
        )
        assert ask.is_mock is False
        assert ask.answer_md == "积分按自然年清零 [#1]。"

        summary = await generate_meeting_summary(
            meeting=_summary_meeting(),
            utterances=_summary_utterances(),
            segments=[],
            qas=[],
            llm_provider=_http_llm_provider(_sse_bytes([_VALID_SUMMARY_MD])),
            map_reduce_threshold=6000,
        )
        assert summary.is_mock is False
        for heading in SUMMARY_SECTION_HEADINGS:
            assert heading in summary.content_md
        assert "暂无补充内容" not in summary.content_md

    asyncio.run(_run())


def test_explicit_mock_source_markers_unchanged() -> None:
    """AC-3: explicit Mock path still reports is_mock=True (no regression of source markers)."""
    mock_provider = MockLLMProvider()

    async def _run() -> None:
        exp = await stream_generate_explanation(
            raw_text="这次积分过期改成滚动12个月。",
            speaker_name="他人",
            meeting_title="积分评审",
            prior_segments=[],
            kb_result=ExplainKBSearchResult(hits=[], kb_empty=False),
            verbosity="standard",
            llm_provider=mock_provider,
        )
        assert exp.is_mock is True
        assert exp.sections.talk

        ask = await stream_generate_ask_answer(
            question="老逻辑是什么？",
            selected_text=None,
            segment_text=None,
            meeting_title="积分评审",
            prior_segments=[],
            kb_result=_ask_with_evidence(),
            llm_provider=mock_provider,
        )
        assert ask.is_mock is True

        summary = await generate_meeting_summary(
            meeting=_summary_meeting(),
            utterances=_summary_utterances(),
            segments=[],
            qas=[],
            llm_provider=mock_provider,
        )
        assert summary.is_mock is True

    asyncio.run(_run())


# ---------------------------------------------------------------------------
# Service-level persistence & event-order tests
# ---------------------------------------------------------------------------


class _ScriptedLLMProvider(LLMProvider):
    """Tiny non-mock stream double: yields configured tokens, counts calls."""

    def __init__(self, tokens: list[str], *, model: str = "scripted-model") -> None:
        self._tokens = list(tokens)
        self._model = model
        self.calls = 0

    @property
    def provider_name(self) -> str:
        return "scripted"

    @property
    def model_name(self) -> str:
        return self._model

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
        self.calls += 1
        for token in self._tokens:
            yield token


def _make_explain_service(tmp_path: Path, name: str) -> tuple[ExplainService, dict[str, Any]]:
    db = Database(tmp_path / name)
    db.initialize()
    settings_repo = SettingsRepository(db)
    meeting_repo = MeetingRepository(db)
    explain_repo = ExplainRepository(db)
    secret_store = InMemorySecretStore()
    registry = ProviderRegistry()
    emitted: list[tuple[str, dict[str, Any]]] = []
    usage_calls: list[dict[str, Any]] = []

    async def _sink(event_type: str, payload: dict[str, Any]) -> None:
        emitted.append((event_type, payload))

    def _usage_recorder(**kwargs: Any) -> None:
        usage_calls.append(kwargs)

    service = ExplainService(
        explain_repo=explain_repo,
        meeting_repo=meeting_repo,
        settings_repo=settings_repo,
        secret_store=secret_store,
        provider_registry=registry,
        event_sink=_sink,
        usage_recorder=_usage_recorder,
        enable_pause_timer=False,
    )
    return service, {
        "settings_repo": settings_repo,
        "meeting_repo": meeting_repo,
        "explain_repo": explain_repo,
        "registry": registry,
        "emitted": emitted,
        "usage_calls": usage_calls,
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


def _configure_profiles(settings_repo: SettingsRepository, *, fallback: bool) -> None:
    cfg = default_settings_dict()
    cfg["llm"] = {
        "primary_profile_id": "p_primary",
        "fallback_profile_id": "p_fallback" if fallback else None,
        "profiles": [
            {
                "id": "p_primary",
                "name": "Primary",
                "provider": "openai",
                "base_url": "http://127.0.0.1:1/v1",
                "model": "primary-model",
            },
            {
                "id": "p_fallback",
                "name": "Fallback",
                "provider": "openai",
                "base_url": "http://127.0.0.1:1/v1",
                "model": "fallback-model",
            },
        ],
    }
    settings_repo.save_settings(cfg)


def test_explain_service_empty_response_is_failed_no_done_and_retryable(tmp_path: Path) -> None:
    """AC-1 + AC-2 service persistence: empty stream -> failed record + error event, no done."""
    service, ctx = _make_explain_service(tmp_path, "w21_empty_service.db")
    ctx["meeting_repo"].create_meeting(
        meeting_id="mtg_w21_empty", title="空响应", kb_ids=[], source_mode="mock"
    )
    empty_provider = _ScriptedLLMProvider([])
    ctx["registry"].resolve_llm = lambda *args, **kwargs: empty_provider  # type: ignore[method-assign]

    async def _run() -> None:
        seg = await service.enqueue_segment_draft(_draft_for("mtg_w21_empty", "utt_w21_empty"))
        await service.wait_for_meeting_tasks("mtg_w21_empty", timeout_s=10.0)

        loaded = ctx["explain_repo"].get_segment(seg.segment_id)
        assert loaded is not None and loaded.status == "failed"
        assert loaded.explanation is not None
        assert loaded.explanation.error_message is not None
        assert "empty" in loaded.explanation.error_message.lower()
        assert loaded.explanation.content_md == ""
        assert all(
            getattr(loaded.explanation, field) == ""
            for field in ("talk_md", "logic_md", "relation_md", "questions_md")
        )

        event_types = [t for t, _ in ctx["emitted"]]
        assert "explain.done" not in event_types
        errors = [p for t, p in ctx["emitted"] if t == "error"]
        assert len(errors) == 1
        assert errors[0]["segment_id"] == seg.segment_id
        assert errors[0]["code"] == ErrorCode.PROVIDER_UNREACHABLE.value
        assert [t for t, _ in ctx["emitted"]].index("segment.created") < event_types.index("error")
        assert ctx["usage_calls"] == []

        # AC-2: a failed first attempt is retryable via regenerate once a working provider is back.
        ctx["registry"].resolve_llm = lambda *args, **kwargs: _ScriptedLLMProvider([_VALID_MARKED])  # type: ignore[method-assign]
        await service.regenerate_segment(seg.segment_id)
        await service.wait_for_meeting_tasks("mtg_w21_empty", timeout_s=10.0)
        loaded2 = ctx["explain_repo"].get_segment(seg.segment_id)
        assert loaded2 is not None and loaded2.status == "done"
        assert loaded2.explanation is not None and loaded2.explanation.content_md
        assert len(ctx["usage_calls"]) == 1
        assert ctx["usage_calls"][0]["is_mock"] is False

    asyncio.run(_run())


def test_explain_service_fallback_after_empty_primary_no_old_delta_mixing(tmp_path: Path) -> None:
    """AC-2: empty primary failure -> configured fallback retry (attempt 2) -> final has no old delta."""
    service, ctx = _make_explain_service(tmp_path, "w21_fallback_service.db")
    ctx["meeting_repo"].create_meeting(
        meeting_id="mtg_w21_fb", title="备用重试", kb_ids=[], source_mode="mock"
    )
    _configure_profiles(ctx["settings_repo"], fallback=True)
    primary = _ScriptedLLMProvider(["<<<TALK>>>旧增量不该进终稿", "<<<LOGIC>>>旧逻辑"])
    fallback = _ScriptedLLMProvider([_VALID_MARKED], model="fallback-model")

    def _resolve(settings: Any, secrets: Any, profile_id: str | None = None) -> LLMProvider:
        return primary if profile_id == "p_primary" else fallback

    ctx["registry"].resolve_llm = _resolve  # type: ignore[method-assign]

    async def _run() -> None:
        seg = await service.enqueue_segment_draft(_draft_for("mtg_w21_fb", "utt_w21_fb"))
        await service.wait_for_meeting_tasks("mtg_w21_fb", timeout_s=10.0)

        loaded = ctx["explain_repo"].get_segment(seg.segment_id)
        assert loaded is not None and loaded.status == "done"
        assert loaded.explanation is not None
        assert loaded.explanation.used_fallback is True
        assert loaded.explanation.model == "fallback-model"
        assert "旧增量不该进终稿" not in loaded.explanation.content_md
        assert loaded.explanation.talk_md == "积分有效期从自然年清零改为滚动十二个月。"

        deltas = [p for t, p in ctx["emitted"] if t == "explain.delta"]
        dones = [p for t, p in ctx["emitted"] if t == "explain.done"]
        assert len(dones) == 1
        assert dones[0]["attempt"] == 2
        assert dones[0]["used_fallback"] is True
        assert any(d["attempt"] == 1 for d in deltas)
        assert any(d["attempt"] == 2 for d in deltas)
        assert [d["attempt"] for d in deltas] == sorted(d["attempt"] for d in deltas)
        # T1 meters both the consumed incomplete primary and the successful fallback, once each.
        assert [item["model"] for item in ctx["usage_calls"]] == ["scripted-model", "fallback-model"]
        assert all(not item["is_mock"] and item["output_tokens"] > 0 for item in ctx["usage_calls"])

    asyncio.run(_run())
    assert primary.calls == 1
    assert fallback.calls == 1


def test_explain_regenerate_empty_keeps_previous_success(tmp_path: Path) -> None:
    """AC-2: failed regenerate must not overwrite the previously persisted success."""
    service, ctx = _make_explain_service(tmp_path, "w21_prev_success.db")
    ctx["meeting_repo"].create_meeting(
        meeting_id="mtg_w21_prev", title="保留上一版", kb_ids=[], source_mode="mock"
    )
    good = _ScriptedLLMProvider([_VALID_MARKED])
    ctx["registry"].resolve_llm = lambda *args, **kwargs: good  # type: ignore[method-assign]

    async def _run() -> None:
        seg = await service.enqueue_segment_draft(_draft_for("mtg_w21_prev", "utt_w21_prev"))
        await service.wait_for_meeting_tasks("mtg_w21_prev", timeout_s=10.0)
        before = ctx["explain_repo"].get_segment(seg.segment_id)
        assert before is not None and before.status == "done" and before.explanation is not None

        ctx["registry"].resolve_llm = lambda *args, **kwargs: _ScriptedLLMProvider([])  # type: ignore[method-assign]
        await service.regenerate_segment(seg.segment_id)
        await service.wait_for_meeting_tasks("mtg_w21_prev", timeout_s=10.0)
        after = ctx["explain_repo"].get_segment(seg.segment_id)
        assert after is not None and after.status == "done" and after.explanation is not None
        assert after.explanation.content_md == before.explanation.content_md
        assert after.explanation.talk_md == before.explanation.talk_md
        assert after.explanation.logic_md == before.explanation.logic_md
        assert after.explanation.relation_md == before.explanation.relation_md
        assert after.explanation.questions_md == before.explanation.questions_md
        assert after.explanation.model == before.explanation.model

        errors = [p for t, p in ctx["emitted"] if t == "error" and p.get("segment_id") == seg.segment_id]
        assert len(errors) == 1
        assert errors[0]["code"] == ErrorCode.PROVIDER_UNREACHABLE.value

    asyncio.run(_run())


# ---------------------------------------------------------------------------
# AC-2: summary persistence guards (previous success / manual edit)
# ---------------------------------------------------------------------------


def _make_v1enh_service(tmp_path: Path, name: str) -> tuple[V1EnhService, dict[str, Any]]:
    db = Database(tmp_path / name)
    db.initialize()
    settings_repo = SettingsRepository(db)
    meeting_repo = MeetingRepository(db)
    explain_repo = ExplainRepository(db)
    kb_repo = KBRepository(db)
    v1enh_repo = V1EnhRepository(db)
    secret_store = InMemorySecretStore()
    registry = ProviderRegistry()
    service = V1EnhService(
        v1enh_repo=v1enh_repo,
        meeting_repo=meeting_repo,
        explain_repo=explain_repo,
        kb_repo=kb_repo,
        settings_repo=settings_repo,
        secret_store=secret_store,
        provider_registry=registry,
    )
    return service, {
        "meeting_repo": meeting_repo,
        "registry": registry,
    }


def test_summary_empty_regenerate_does_not_overwrite_previous_or_manual(tmp_path: Path) -> None:
    """AC-2: a failed summary generation leaves the previous summary / manual edit untouched."""
    service, ctx = _make_v1enh_service(tmp_path, "w21_summary_guard.db")
    ctx["meeting_repo"].create_meeting(
        meeting_id="mtg_w21_sum",
        title="空响应隔离测试",
        kb_ids=[],
        source_mode="replay",
        status="ended",
    )
    good = _ScriptedLLMProvider([_VALID_SUMMARY_MD])
    ctx["registry"].resolve_llm = lambda *args, **kwargs: good  # type: ignore[method-assign]

    async def _run() -> None:
        first = await service.generate_summary("mtg_w21_sum")
        assert first.is_mock is False
        first_content = first.content_md

        # A failed force_regenerate must not replace the previous successful summary.
        ctx["registry"].resolve_llm = lambda *args, **kwargs: _ScriptedLLMProvider([])  # type: ignore[method-assign]
        with pytest.raises(AppError) as exc_info:
            await service.generate_summary(
                "mtg_w21_sum",
                force_regenerate=True,
                expected_revision=first.revision,
                confirm_overwrite=True,
            )
        _assert_app_error(exc_info)
        assert service.get_summary("mtg_w21_sum").content_md == first_content

        # A manual edit is likewise preserved by a later failed regenerate.
        manual = "人工纪要：这一份是人工确认稿。\n"
        edited = service.update_summary(
            "mtg_w21_sum", content_md=manual, expected_revision=first.revision
        )
        with pytest.raises(AppError):
            await service.generate_summary(
                "mtg_w21_sum",
                force_regenerate=True,
                expected_revision=edited.revision,
                confirm_overwrite=True,
            )
        assert service.get_summary("mtg_w21_sum").content_md == manual

        # Still retryable: once a real source returns a valid seven-section summary it saves.
        ctx["registry"].resolve_llm = lambda *args, **kwargs: _ScriptedLLMProvider([_VALID_SUMMARY_MD])  # type: ignore[method-assign]
        retried = await service.generate_summary(
            "mtg_w21_sum",
            force_regenerate=True,
            expected_revision=edited.revision,
            confirm_overwrite=True,
        )
        assert retried.is_mock is False
        assert all(h in retried.content_md for h in SUMMARY_SECTION_HEADINGS)

    asyncio.run(_run())


# ---------------------------------------------------------------------------
# AC-3: glossary rule-based source marker / no silent fallback
# ---------------------------------------------------------------------------


def _glossary_chunk() -> SearchCandidateChunk:
    return SearchCandidateChunk(
        chunk_id="chk_w21_gl",
        doc_id="doc_w21_gl",
        kb_id="default",
        doc_name="会员积分PRD.md",
        version="v2",
        heading_path="3. 规则",
        content="**积分冻结期**：退款审核期间积分不可使用。",
        chunk_index=0,
        char_count=24,
    )


def test_glossary_llm_empty_response_raises_instead_of_rule_based_fallback() -> None:
    """AC-3: real LLM glossary extraction must not silently reuse the rule-based template."""

    async def _run() -> None:
        with pytest.raises(AppError) as exc_info:
            await extract_terms_with_llm(
                [_glossary_chunk()],
                _http_llm_provider(b"data: [DONE]\n\n"),
            )
        _assert_app_error(exc_info)

    asyncio.run(_run())


def test_glossary_rule_based_extractor_still_works_for_mock_path() -> None:
    """Do not remove the existing deterministic rule-based extraction capability."""
    candidates = extract_terms_rule_based([_glossary_chunk()])
    assert len(candidates) >= 1
    assert candidates[0].term == "积分冻结期"
    assert candidates[0].source_chunk_id == "chk_w21_gl"


def test_glossary_llm_valid_json_does_not_fall_back_to_rule_based(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import app.domain.v1enh.glossary as glossary_module

    def _forbidden(*args: Any, **kwargs: Any) -> list[Any]:
        raise AssertionError("extract_terms_rule_based called on real LLM success path")

    monkeypatch.setattr(glossary_module, "extract_terms_rule_based", _forbidden)
    payload = json.dumps(
        [{"term": "积分冻结期", "definition": "退款审核期间积分不可使用", "chunk_id": "chk_w21_gl"}],
        ensure_ascii=False,
    )

    async def _run() -> None:
        candidates, in_tok, out_tok = await extract_terms_with_llm(
            [_glossary_chunk()],
            _http_llm_provider(_sse_bytes([payload])),
        )
        assert len(candidates) == 1
        assert candidates[0].term == "积分冻结期"
        assert candidates[0].source_chunk_id == "chk_w21_gl"
        assert candidates[0].source_doc_name == "会员积分PRD.md"
        assert in_tok > 0 and out_tok > 0

    asyncio.run(_run())
