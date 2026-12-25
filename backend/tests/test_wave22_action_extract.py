"""Wave 22 M22-BE-002 extraction, evidence verification, single-flight, and billing tests (S2, S3, S4, S11)."""

from __future__ import annotations

import asyncio
import json
import uuid
from collections.abc import AsyncIterator, Mapping, Sequence
from pathlib import Path
from typing import Any

import pytest

from app.core.errors import AppError, ErrorCode
from app.core.secrets import InMemorySecretStore
from app.domain.v1enh.action_items import (
    ACTION_ITEMS_MAX_WINDOWS,
    build_extraction_windows,
    parse_action_items_json_v1,
    verify_window_candidate,
)
from app.domain.v1enh.service import V1EnhService
from app.providers.base import ConnectivityResult, LLMCompletionBudget, LLMCompletionResponse, LLMProvider
from app.providers.registry import ProviderRegistry
from app.storage.database import Database
from app.storage.explain_repo import ExplainRepository
from app.storage.kb_repo import KBRepository
from app.storage.meeting_repo import MeetingRepository, UtteranceView
from app.storage.settings_repo import SettingsRepository
from app.storage.v1enh_repo import V1EnhRepository


class _StubLLM:
    def __init__(self, handler: Any, *, model: str = "qwen-plus", provider: str = "dashscope", is_mock: bool = False) -> None:
        self._handler = handler
        self._model = model
        self._provider = provider
        self._is_mock = is_mock
        self.calls = 0

    @property
    def provider_name(self) -> str:
        return self._provider

    @property
    def model_name(self) -> str:
        return self._model

    @property
    def is_mock(self) -> bool:
        return self._is_mock

    async def test_connectivity(self, timeout_ms: int = 5000) -> ConnectivityResult:
        _ = timeout_ms
        return ConnectivityResult(ok=True, latency_ms=1, message="ok")

    async def stream_chat(
        self, messages: list[dict[str, str]], *, timeout_ms: int = 15000, temperature: float = 0.2
    ) -> AsyncIterator[str]:
        _ = (messages, timeout_ms, temperature)
        yield ""

    async def complete_chat_response(
        self,
        messages: Sequence[Mapping[str, Any]],
        *,
        response_format: dict[str, Any] | None = None,
        tools: list[dict[str, Any]] | None = None,
        tool_choice: str | dict[str, Any] | None = None,
        timeout_ms: int = 60000,
        temperature: float = 0.1,
        budget: LLMCompletionBudget | None = None,
    ) -> LLMCompletionResponse:
        _ = (response_format, tools, tool_choice, timeout_ms, temperature, budget)
        self.calls += 1
        return await self._handler(self.calls, messages)


class _StubRegistry(ProviderRegistry):
    def __init__(self, llm: LLMProvider) -> None:
        super().__init__(allow_mock=True)
        self._llm = llm

    def resolve_llm(self, _settings: Any, _secrets: Any, profile_id: str | None = None) -> LLMProvider:
        _ = profile_id
        return self._llm


def _build_env(tmp_path: Path, handler: Any, *, owner_instance_id: str = "inst_main"):
    db = Database(tmp_path / "extract.db")
    db.initialize()
    mrepo = MeetingRepository(db)
    vrepo = V1EnhRepository(db)
    llm = _StubLLM(handler)
    service = V1EnhService(
        v1enh_repo=vrepo,
        meeting_repo=mrepo,
        explain_repo=ExplainRepository(db),
        kb_repo=KBRepository(db),
        settings_repo=SettingsRepository(db),
        secret_store=InMemorySecretStore(),
        provider_registry=_StubRegistry(llm),
        owner_instance_id=owner_instance_id,
    )
    mrepo.create_meeting(meeting_id="mtg_e", title="行动项提取会", source_mode="live", status="ended")
    spk = mrepo.create_speaker(speaker_id="spk_e1", name="张三", role="other", color="#2563eb", meeting_id="mtg_e", is_persistent=False)
    mrepo.create_utterance(
        utterance_id="utt_e1",
        meeting_id="mtg_e",
        speaker_id=spk.id,
        channel="loopback",
        text="张三本周五前完成接口联调测试",
        start_ms=1000,
        end_ms=4000,
    )
    return db, mrepo, vrepo, service, llm, spk


def _ok_items_json(items: list[dict[str, Any]]) -> str:
    return json.dumps({"items": items}, ensure_ascii=False)


def test_s2_strict_json_v1_rejects_bad_shapes_and_20_window_cap() -> None:
    # Reject finish_reason != stop even when JSON is valid.
    with pytest.raises(AppError) as exc:
        parse_action_items_json_v1('{"items":[]}', finish_reason="length")
    assert exc.value.status_code == 502

    # Reject fences, duplicate keys, NaN, extra root key, extra item key, blank title.
    bad_cases = [
        '```json\n{"items":[]}\n```',
        '{"items":[],"items":[]}',
        '{"items":[],"extra":1}',
        '{"items":NaN}',
        'prefix {"items":[]}',
        _ok_items_json([{"event": "task", "title": "   ", "source_ref": None, "task_span": "x", "owner_ref": None, "due_text": "", "priority": "low"}]),
        _ok_items_json([{"event": "task", "title": "t", "source_ref": None, "task_span": "x", "owner_ref": None, "due_text": "", "priority": "low", "extra": 1}]),
    ]
    for raw in bad_cases:
        with pytest.raises(AppError) as bad:
            parse_action_items_json_v1(raw, finish_reason="stop")
        assert bad.value.status_code == 502, raw

    # Exceeding 20 windows returns 422 VALIDATION_ERROR.
    huge_utts = [
        UtteranceView(
            utterance_id=f"u{i}",
            meeting_id="m",
            speaker_id="s1",
            speaker_name="A",
            speaker_color="#000",
            channel="loopback",
            text="内容" * 2000,
            start_ms=i * 1000,
            end_ms=i * 1000 + 500,
            created_at="2026-12-25T00:00:00Z",
        )
        for i in range(ACTION_ITEMS_MAX_WINDOWS + 2)
    ]
    with pytest.raises(AppError) as cap_exc:
        build_extraction_windows(huge_utts)
    assert cap_exc.value.status_code == 422
    assert cap_exc.value.code == ErrorCode.VALIDATION_ERROR


def test_s3_task_span_ambiguity_and_negation_downgrade() -> None:
    utt = UtteranceView(
        utterance_id="u_dup",
        meeting_id="m",
        speaker_id="s1",
        speaker_name="张三",
        speaker_color="#000",
        channel="loopback",
        text="张三先做发布，然后李四再做发布",
        start_ms=2000,
        end_ms=5000,
        created_at="2026-12-25T00:00:00Z",
    )
    win = build_extraction_windows([utt])[0]
    raw_dup = parse_action_items_json_v1(
        _ok_items_json(
            [
                {
                    "event": "task",
                    "title": "发布版本",
                    "source_ref": "u1",
                    "task_span": "做发布",  # appears TWICE!
                    "owner_ref": "s1",
                    "due_text": "",
                    "priority": "high",
                }
            ]
        ),
        finish_reason="stop",
    )[0]
    ver = verify_window_candidate(raw_dup, win)
    assert ver.evidence_status == "unverified"
    assert ver.source_utterance_id is None
    assert ver.source_start_ms is None
    assert ver.evidence_quote == ""


def test_s3_s4_s11_extract_single_flight_rename_stale_input_and_billing(tmp_path: Path) -> None:
    gate = asyncio.Event()
    started = asyncio.Event()

    async def _handler(_call: int, _msgs: Any) -> LLMCompletionResponse:
        started.set()
        await gate.wait()
        return LLMCompletionResponse(
            content=_ok_items_json(
                [
                    {
                        "event": "task",
                        "title": "完成接口联调测试",
                        "source_ref": "u1",
                        "task_span": "完成接口联调测试",
                        "owner_ref": "s1",
                        "due_text": "本周五前",
                        "priority": "high",
                    }
                ]
            ),
            tool_calls=(),
            finish_reason="stop",
            usage={"prompt_tokens": 120, "completion_tokens": 40, "total_tokens": 160},
            provider="dashscope",
            model="qwen-plus",
            is_mock=False,
        )

    _db, mrepo, vrepo, service, llm, spk = _build_env(tmp_path, _handler)
    rev = vrepo.get_meeting_action_revision("mtg_e") or 0

    async def _go() -> None:
        # 1. Two concurrent same-process requests share ONE run_id & ONE LLM call!
        t1 = asyncio.create_task(
            service.extract_action_items("mtg_e", request_id=str(uuid.uuid4()), expected_revision=rev)
        )
        await started.wait()
        t2 = asyncio.create_task(
            service.extract_action_items("mtg_e", request_id=str(uuid.uuid4()), expected_revision=rev)
        )
        await asyncio.sleep(0.05)
        gate.set()
        r1, r2 = await asyncio.gather(t1, t2)
        assert llm.calls == 1
        assert r1.outcome == "updated"
        assert r2.outcome == "updated"
        assert len(r1.items) == 1
        assert r1.items[0].evidence_status == "verified"
        assert r1.items[0].id.startswith("act_") and len(r1.items[0].id) == 36
        # Single usage_records entry for the shared run_id.
        usage = vrepo.get_meeting_usage_summary("mtg_e")
        assert usage.llm_input_tokens == 120
        assert usage.llm_output_tokens == 40

        # 2. User edits title (PATCH) -> deterministic unverified downgrade WITHOUT LLM!
        edited = service.update_action_item(
            r1.items[0].id,
            expected_revision=r1.action_revision,
            fields={"title": "人工改写后的联调任务"},
        )
        assert edited.evidence_status == "unverified"
        assert edited.edited_by_user is True
        assert edited.source_utterance_id == "utt_e1"
        assert llm.calls == 1

        # 3. Empty result does NOT clear existing items!
        async def _empty_handler(_c: int, _m: Any) -> LLMCompletionResponse:
            return LLMCompletionResponse(
                content='{"items":[]}',
                tool_calls=(),
                finish_reason="stop",
                usage={"prompt_tokens": 50, "completion_tokens": 5, "total_tokens": 55},
                provider="dashscope",
                model="qwen-plus",
                is_mock=False,
            )

        llm._handler = _empty_handler
        empty_res = await service.extract_action_items(
            "mtg_e",
            request_id=str(uuid.uuid4()),
            expected_revision=edited.action_revision,
        )
        assert empty_res.outcome == "empty"
        assert len(empty_res.items) == 1
        assert empty_res.items[0].title == "人工改写后的联调任务"

        # 4. rename_speaker during in-flight extract triggers 409 stale_input!
        started.clear()
        gate.clear()
        llm._handler = _handler
        t3 = asyncio.create_task(
            service.extract_action_items(
                "mtg_e",
                request_id=str(uuid.uuid4()),
                expected_revision=empty_res.action_revision,
            )
        )
        await started.wait()
        mrepo.rename_speaker(spk.id, "张三改名")
        gate.set()
        with pytest.raises(AppError) as stale_exc:
            await t3
        assert stale_exc.value.status_code == 409
        assert stale_exc.value.code == ErrorCode.ACTION_ITEM_CONFLICT
        assert stale_exc.value.details["reason"] == "stale_input"

    asyncio.run(_go())


def test_s4_delete_suppression_prevents_resurrection(tmp_path: Path) -> None:
    async def _handler(_call: int, _msgs: Any) -> LLMCompletionResponse:
        return LLMCompletionResponse(
            content=_ok_items_json(
                [
                    {
                        "event": "task",
                        "title": "完成接口联调测试",
                        "source_ref": "u1",
                        "task_span": "完成接口联调测试",
                        "owner_ref": "s1",
                        "due_text": "本周五前",
                        "priority": "medium",
                    }
                ]
            ),
            tool_calls=(),
            finish_reason="stop",
            usage={"prompt_tokens": 30, "completion_tokens": 20},
            provider="dashscope",
            model="qwen-plus",
            is_mock=False,
        )

    _db, _mrepo, vrepo, service, _llm, _spk = _build_env(tmp_path, _handler)
    rev = vrepo.get_meeting_action_revision("mtg_e") or 0

    async def _go() -> None:
        r1 = await service.extract_action_items("mtg_e", request_id=str(uuid.uuid4()), expected_revision=rev)
        assert len(r1.items) == 1
        _del_id, new_rev = service.delete_action_item(r1.items[0].id, expected_revision=r1.action_revision)
        assert vrepo.list_meeting_action_items("mtg_e")[1] == []

        # Re-extract with default keep_edited MUST NOT resurrect deleted item.
        r2 = await service.extract_action_items("mtg_e", request_id=str(uuid.uuid4()), expected_revision=new_rev)
        assert r2.outcome == "unchanged"
        assert r2.items == []

    asyncio.run(_go())
