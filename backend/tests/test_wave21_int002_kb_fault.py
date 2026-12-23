"""M21-INT-002 (Wave 21) — 区分知识库故障与正常无结果（解释 & 追问全分支）。

覆盖：
- AC-1：空库与正常无命中维持契约文案；需重建/超时/不可达/存储错误均报显式故障，严禁伪装为「知识库中未找到相关内容」。
- AC-2：解释和追问均覆盖各分支；故障时不调用 LLM 生成历史结论、不复用上一段证据；恢复后重试只更新目标段。
- AC-3：日志及 WS 错误提示不含密钥、内部 URL 与原文；旧客户端可忽略新增可选字段 source / kb_fault_kind。
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest

from app.core.errors import AppError, ErrorCode
from app.core.secrets import InMemorySecretStore
from app.domain.explain.explainer import (
    ExplainKBHit,
    ExplainKBSearchResult,
    NO_KB_CONTENT_EMPTY_MSG,
    NO_KB_CONTENT_NO_HIT_MSG,
)
from app.domain.explain.segmenter import SegmentDraft
from app.domain.explain.service import ExplainService
from app.providers.base import ConnectivityResult, LLMProvider
from app.providers.registry import ProviderRegistry
from app.storage.database import Database
from app.storage.explain_repo import ExplainRepository
from app.storage.meeting_repo import MeetingRepository
from app.storage.settings_repo import SettingsRepository


class _CountingStubLLM(LLMProvider):
    def __init__(self) -> None:
        self.calls = 0

    @property
    def provider_name(self) -> str:
        return "stub-llm"

    @property
    def model_name(self) -> str:
        return "stub-model"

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
        yield (
            "<<<TALK>>>这是业务解释。"
            "<<<LOGIC>>>- 要点"
            "<<<RELATION>>>用户签收后 7 天内可申请无条件退款 [#1]。"
            "<<<QUESTIONS>>>1. 需要确认什么？"
        )


def _hit() -> ExplainKBHit:
    return ExplainKBHit(
        chunk_id="chk_ok",
        doc_id="doc_ok",
        kb_id="kb_default",
        doc_name="退款规则.md",
        version="V1.0",
        heading_path="退款规则 › 3.1",
        content="用户签收后 7 天内可申请无条件退款。",
        score=0.92,
    )


def _make_service(
    tmp_path: Path,
    name: str,
    kb_search_fn: Any,
    llm_provider: LLMProvider | None = None,
) -> tuple[ExplainService, dict[str, Any]]:
    db = Database(tmp_path / name)
    db.initialize()
    settings_repo = SettingsRepository(db)
    meeting_repo = MeetingRepository(db)
    explain_repo = ExplainRepository(db)
    secret_store = InMemorySecretStore()
    registry = ProviderRegistry()
    if llm_provider is not None:
        registry.resolve_llm = lambda *args, **kwargs: llm_provider  # type: ignore[method-assign]
    emitted: list[tuple[str, dict[str, Any]]] = []

    async def _sink(event_type: str, payload: dict[str, Any]) -> None:
        emitted.append((event_type, payload))

    service = ExplainService(
        explain_repo=explain_repo,
        meeting_repo=meeting_repo,
        settings_repo=settings_repo,
        secret_store=secret_store,
        provider_registry=registry,
        kb_search_fn=kb_search_fn,
        event_sink=_sink,
        enable_pause_timer=False,
    )
    meeting_repo.create_meeting(
        meeting_id="mtg_int002",
        title="知识库故障区分评审",
        kb_ids=[],
        source_mode="mock",
    )
    return service, {
        "explain_repo": explain_repo,
        "emitted": emitted,
    }


def _draft(utt_id: str, text: str = "用户签收后 7 天内可申请无条件退款。") -> SegmentDraft:
    return SegmentDraft(
        meeting_id="mtg_int002",
        speaker_id="spk_other",
        speaker_name="他人",
        speaker_color="#2563eb",
        start_ms=0,
        end_ms=2000,
        raw_text=text,
        utterance_ids=[utt_id],
        trigger_reason="pause",
    )


@pytest.mark.parametrize(
    ("exc", "expected_code", "expected_kind", "expected_snippet"),
    [
        (
            AppError(
                ErrorCode.KB_REINDEX_REQUIRED,
                409,
                "secret-token-sk-abc http://internal.svc/vec",
            ),
            "KB_REINDEX_REQUIRED",
            "reindex_required",
            "重建索引",
        ),
        (
            asyncio.TimeoutError("http://internal-embed:9000 sk-secret-123"),
            "PROVIDER_TIMEOUT",
            "timeout",
            "超时",
        ),
        (
            AppError(
                ErrorCode.PROVIDER_UNREACHABLE,
                502,
                "http://internal-host/api key=sk-leak-999",
            ),
            "PROVIDER_UNREACHABLE",
            "unreachable",
            "不可达",
        ),
        (
            RuntimeError("sqlite disk error sk-secret-xyz /secret/path 原始会议内容"),
            "INTERNAL_ERROR",
            "storage_error",
            "异常",
        ),
    ],
)
def test_explain_kb_fault_is_not_disguised_as_no_hit_and_redacts_secrets(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
    exc: Exception,
    expected_code: str,
    expected_kind: str,
    expected_snippet: str,
) -> None:
    llm = _CountingStubLLM()

    async def _kb_search(*_args: Any) -> ExplainKBSearchResult:
        raise exc

    service, ctx = _make_service(tmp_path, f"explain_{expected_kind}.db", _kb_search, llm)

    async def _go() -> Any:
        seg = await service.enqueue_segment_draft(_draft("utt_1"))
        await service.wait_for_meeting_tasks("mtg_int002", timeout_s=5.0)
        return seg

    with caplog.at_level(logging.WARNING):
        seg = asyncio.run(_go())

    assert llm.calls == 0
    errors = [p for t, p in ctx["emitted"] if t == "error"]
    assert len(errors) == 1
    err = errors[0]
    assert err["code"] == expected_code
    assert err["source"] == "kb_search"
    assert err["kb_fault_kind"] == expected_kind
    assert err["segment_id"] == seg.segment_id
    assert err["meeting_id"] == "mtg_int002"
    assert expected_snippet in err["message"]
    assert NO_KB_CONTENT_NO_HIT_MSG not in err["message"]

    for leaked in ("sk-abc", "sk-secret", "sk-leak", "internal.svc", "internal-embed", "internal-host", "原始会议内容"):
        assert leaked not in err["message"]
        assert leaked not in caplog.text

    loaded = ctx["explain_repo"].get_segment(seg.segment_id)
    assert loaded is not None
    assert loaded.status == "failed"
    assert loaded.explanation is not None
    assert loaded.explanation.citations == []
    assert NO_KB_CONTENT_NO_HIT_MSG not in loaded.explanation.relation_md
    assert expected_snippet in (loaded.explanation.error_message or "")
    assert [p for t, p in ctx["emitted"] if t == "explain.done"] == []


@pytest.mark.parametrize(
    ("exc", "expected_code", "expected_kind", "expected_snippet"),
    [
        (AppError(ErrorCode.KB_REINDEX_REQUIRED, 409, "dim mismatch"), "KB_REINDEX_REQUIRED", "reindex_required", "重建索引"),
        (TimeoutError("embed timeout"), "PROVIDER_TIMEOUT", "timeout", "超时"),
        (ConnectionError("refused http://internal:8000"), "PROVIDER_UNREACHABLE", "unreachable", "不可达"),
        (RuntimeError("lancedb read error sk-xyz"), "INTERNAL_ERROR", "storage_error", "异常"),
    ],
)
def test_ask_kb_fault_fails_explicitly_without_calling_llm(
    tmp_path: Path,
    exc: Exception,
    expected_code: str,
    expected_kind: str,
    expected_snippet: str,
) -> None:
    llm = _CountingStubLLM()

    async def _kb_search(*_args: Any) -> ExplainKBSearchResult:
        raise exc

    service, ctx = _make_service(tmp_path, f"ask_{expected_kind}.db", _kb_search, llm)

    async def _go() -> Any:
        qa = await service.ask_question("mtg_int002", question="退款几天？")
        await service.wait_all_tasks(timeout_s=5.0)
        return qa

    qa = asyncio.run(_go())
    assert llm.calls == 0
    errors = [p for t, p in ctx["emitted"] if t == "error"]
    assert len(errors) == 1
    assert errors[0]["code"] == expected_code
    assert errors[0]["source"] == "kb_search"
    assert errors[0]["kb_fault_kind"] == expected_kind
    assert errors[0]["ask_id"] == qa.ask_id
    assert expected_snippet in errors[0]["message"]
    assert [p for t, p in ctx["emitted"] if t == "ask.done"] == []

    qas = service.list_meeting_qas("mtg_int002")
    assert len(qas) == 1
    assert qas[0].status == "failed"
    assert expected_snippet in (qas[0].error_message or "")
    assert NO_KB_CONTENT_NO_HIT_MSG not in (qas[0].answer_md or "")


def test_empty_kb_and_normal_no_hit_still_emit_contract_mandated_text(tmp_path: Path) -> None:
    for label, kb_empty, expected_msg in [
        ("empty", True, NO_KB_CONTENT_EMPTY_MSG),
        ("no_hit", False, NO_KB_CONTENT_NO_HIT_MSG),
    ]:

        async def _kb_search(*_args: Any, _empty: bool = kb_empty) -> ExplainKBSearchResult:
            return ExplainKBSearchResult(hits=[], kb_empty=_empty)

        service, ctx = _make_service(tmp_path, f"normal_{label}.db", _kb_search)

        async def _go() -> Any:
            seg = await service.enqueue_segment_draft(_draft(f"utt_{label}"))
            await service.wait_for_meeting_tasks("mtg_int002", timeout_s=5.0)
            return seg

        asyncio.run(_go())
        dones = [p for t, p in ctx["emitted"] if t == "explain.done"]
        assert len(dones) == 1
        assert dones[0]["sections"]["relation"] == expected_msg
        assert dones[0]["citations"] == []
        assert [p for t, p in ctx["emitted"] if t == "error"] == []


def test_recovery_retry_updates_only_target_segment_and_keeps_other_segment_untouched(
    tmp_path: Path,
) -> None:
    state = {"fail_next": False}
    llm = _CountingStubLLM()

    async def _kb_search(*_args: Any) -> ExplainKBSearchResult:
        if state["fail_next"]:
            raise AppError(ErrorCode.KB_REINDEX_REQUIRED, 409, "dim mismatch")
        return ExplainKBSearchResult(hits=[_hit()], kb_empty=False)

    service, ctx = _make_service(tmp_path, "recovery.db", _kb_search, llm)

    async def _go() -> tuple[Any, Any]:
        seg1 = await service.enqueue_segment_draft(_draft("utt_1", "第一段正常命中。"))
        await service.wait_for_meeting_tasks("mtg_int002", timeout_s=5.0)
        state["fail_next"] = True
        seg2 = await service.enqueue_segment_draft(_draft("utt_2", "第二段遇知识库故障。"))
        await service.wait_for_meeting_tasks("mtg_int002", timeout_s=5.0)
        return seg1, seg2

    seg1, seg2 = asyncio.run(_go())
    s1_before = ctx["explain_repo"].get_segment(seg1.segment_id)
    s2_failed = ctx["explain_repo"].get_segment(seg2.segment_id)
    assert s1_before.status == "done" and len(s1_before.explanation.citations) == 1
    assert s2_failed.status == "failed" and s2_failed.explanation.citations == []

    # Recover and retry ONLY seg2 (must share a single event loop so the spawned task completes)
    state["fail_next"] = False

    async def _retry() -> None:
        await service.regenerate_segment(seg2.segment_id)
        await service.wait_for_meeting_tasks("mtg_int002", timeout_s=5.0)

    asyncio.run(_retry())

    s1_after = ctx["explain_repo"].get_segment(seg1.segment_id)
    s2_after = ctx["explain_repo"].get_segment(seg2.segment_id)
    assert s1_after.explanation.content_md == s1_before.explanation.content_md
    assert s1_after.explanation.updated_at == s1_before.explanation.updated_at
    assert s2_after.status == "done"
    assert len(s2_after.explanation.citations) == 1
