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


def test_rework_h1_h2_m3_m4_m5_tool_calls_cancel_owner_grounding_and_reconcile(tmp_path: Path) -> None:
    """Covers H-1 (tool_calls rejection), H-2 (CancelledError billing+state),
    M-3 (ungrounded owner downgrade), M-4 (unverified reassign/cancel conflict),
    and M-5 (request_digest includes input_digest + profile/base_url)."""
    from app.domain.v1enh.action_items import (
        VerifiedCandidate,
        reconcile_candidates,
    )
    from app.providers.base import LLMToolCall

    # H-1: non-empty tool_calls with finish_reason="stop" and empty items MUST fail 502.
    with pytest.raises(AppError) as ei_tc:
        parse_action_items_json_v1(
            '{"items": []}',
            finish_reason="stop",
            tool_calls=(LLMToolCall(id="tc_1", name="evil", arguments="{}"),),
        )
    assert ei_tc.value.status_code == 502
    assert ei_tc.value.details.get("reason") == "unexpected_tool_calls"

    # M-3: owner_ref pointing to a different speaker in the same window whose name is NOT in text => downgrade & clear.
    utts = [
        UtteranceView(
            utterance_id="u1", meeting_id="m", speaker_id="s1", speaker_name="甲",
            speaker_color="#000", channel="loopback", text="我明天提交报告", start_ms=0, end_ms=1000,
            created_at="2026-12-25T00:00:00Z",
        ),
        UtteranceView(
            utterance_id="u2", meeting_id="m", speaker_id="s2", speaker_name="乙",
            speaker_color="#111", channel="loopback", text="好的收到", start_ms=1000, end_ms=2000,
            created_at="2026-12-25T00:00:01Z",
        ),
    ]
    win = build_extraction_windows(utts)[0]
    raw_bad_owner = parse_action_items_json_v1(
        _ok_items_json([{
            "event": "task", "title": "提交报告", "source_ref": "u1",
            "task_span": "提交报告", "owner_ref": "s2", "due_text": "明天", "priority": "medium",
        }]),
        finish_reason="stop",
    )[0]
    v_bad = verify_window_candidate(raw_bad_owner, win)
    assert v_bad.owner_speaker_id is None
    assert v_bad.owner_name == ""
    assert v_bad.evidence_status == "unverified"

    # M-4: unverified reassign targeting an existing verified task MUST raise 409 evidence_conflict.
    base_task = VerifiedCandidate(
        event="task", title="上线配置", owner_speaker_id="s1", owner_name="甲",
        due_text="明天", priority="high", source_utterance_id="u1", source_start_ms=0,
        evidence_quote="上线配置", evidence_status="verified", identity_key="k1",
        abs_start_ms=0, order_key=(0, 0, "u1"),
    )
    bad_reassign = VerifiedCandidate(
        event="reassign", title="上线配置", owner_speaker_id=None, owner_name="",
        due_text="", priority="medium", source_utterance_id=None, source_start_ms=None,
        evidence_quote="", evidence_status="unverified", identity_key="k_r",
        abs_start_ms=100, order_key=(100, 0, "u2"),
    )
    with pytest.raises(AppError) as ei_r:
        reconcile_candidates([base_task, bad_reassign])
    assert ei_r.value.status_code == 409 and ei_r.value.details.get("reason") == "evidence_conflict"

    bad_unlinked_cancel = VerifiedCandidate(
        event="cancel", title="无关任务", owner_speaker_id=None, owner_name="",
        due_text="", priority="medium", source_utterance_id=None, source_start_ms=None,
        evidence_quote="", evidence_status="unverified", identity_key="k_c",
        abs_start_ms=200, order_key=(200, 0, "u2"),
    )
    with pytest.raises(AppError) as ei_c:
        reconcile_candidates([base_task, bad_unlinked_cancel])
    assert ei_c.value.status_code == 409 and ei_c.value.details.get("reason") == "evidence_conflict"

    # H-2: Direct cancellation of leader task after window 1 settles known usage & marks state='unknown'.
    big_utts = [
        UtteranceView(
            utterance_id=f"ub{i}", meeting_id="mtg_e", speaker_id="spk_e1", speaker_name="张三",
            speaker_color="#2563eb", channel="loopback",
            text=f"张三处理事项{i} " + ("背景" * 1600), start_ms=i * 1000, end_ms=i * 1000 + 500,
            created_at="2026-12-25T00:00:00Z",
        )
        for i in range(3)
    ]
    win2_started = asyncio.Event()
    gate = asyncio.Event()

    async def _cancel_handler(call: int, _msgs: Any) -> LLMCompletionResponse:
        if call == 1:
            return LLMCompletionResponse(
                content=_ok_items_json([]), tool_calls=(), finish_reason="stop",
                usage={"prompt_tokens": 55, "completion_tokens": 11},
                provider="dashscope", model="qwen-plus", is_mock=False,
            )
        win2_started.set()
        await gate.wait()
        raise AssertionError("should have been cancelled")

    db, mrepo, vrepo, service, _llm, spk = _build_env(tmp_path, _cancel_handler)
    for u in big_utts:
        mrepo.create_utterance(
            utterance_id=u.utterance_id, meeting_id="mtg_e", speaker_id=spk.id,
            channel="loopback", text=u.text, start_ms=u.start_ms, end_ms=u.end_ms,
        )

    async def _test_cancel() -> None:
        m_row = mrepo.get_meeting("mtg_e")
        assert m_row is not None
        wins = build_extraction_windows(mrepo.list_utterances("mtg_e"))
        assert len(wins) >= 2
        from app.domain.v1enh.action_items import compute_input_snapshot_digest
        snap = compute_input_snapshot_digest(m_row, mrepo.list_utterances("mtg_e"))
        req_id = str(uuid.uuid4())
        adm = vrepo.register_extract_leader_or_joiner(
            meeting_id="mtg_e", request_id=req_id, request_digest="dig_cancel",
            expected_revision=m_row.action_revision, run_id="run_cancel_1",
            owner_instance_id="inst_main", lease_ttl_ms=30_000,
        )
        assert adm.role == "leader"
        leader_task = asyncio.create_task(
            service._run_extract_leader(
                meeting_id="mtg_e", run_id="run_cancel_1",
                expected_revision=m_row.action_revision, expected_input_digest=snap,
                replace_mode="keep_edited", windows=wins, llm_provider=_llm,
            )
        )
        await asyncio.wait_for(win2_started.wait(), timeout=2.0)
        leader_task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await leader_task
        with db.connection() as conn:
            st = conn.execute(
                "SELECT state FROM action_item_requests WHERE request_id = ?", (req_id,)
            ).fetchone()
            assert st is not None and str(st["state"]) == "unknown"
            usg = conn.execute(
                "SELECT input_tokens, output_tokens FROM usage_records WHERE id = ?",
                ("usg_run_cancel_1",),
            ).fetchone()
            assert usg is not None and int(usg["input_tokens"]) == 55 and int(usg["output_tokens"]) == 11

    asyncio.run(_test_cancel())

    # M-5: Real end-to-end request_digest sensitivity (input_digest, primary_profile_id, base_url + normalization).
    async def _test_m5() -> None:
        srepo = SettingsRepository(db)
        base_settings = srepo.get_settings()

        def _set_profile(profile_id: str, base_url: str) -> None:
            st = json.loads(json.dumps(base_settings))
            st["llm"]["primary_profile_id"] = profile_id
            st["llm"]["profiles"] = [
                {
                    "id": profile_id,
                    "name": "P",
                    "provider": "dashscope",
                    "base_url": base_url,
                    "model": "qwen-plus",
                }
            ]
            srepo.save_settings(st)

        started = asyncio.Event()
        release = asyncio.Event()

        async def _blocking_handler(_call: int, _msgs: Any) -> LLMCompletionResponse:
            started.set()
            await release.wait()
            return LLMCompletionResponse(
                content=_ok_items_json([]), tool_calls=(), finish_reason="stop",
                usage={"prompt_tokens": 10, "completion_tokens": 5},
                provider="dashscope", model="qwen-plus", is_mock=False,
            )

        _llm._handler = _blocking_handler
        _set_profile("prof_a", "https://example.com/v1")
        m_row = mrepo.get_meeting("mtg_e")
        assert m_row is not None
        req_leader = str(uuid.uuid4())
        leader = asyncio.create_task(
            service.extract_action_items(
                "mtg_e", request_id=req_leader, expected_revision=m_row.action_revision,
            )
        )
        await asyncio.wait_for(started.wait(), timeout=2.0)

        with db.connection() as conn:
            d_base = str(conn.execute(
                "SELECT request_digest FROM action_item_requests WHERE request_id = ?", (req_leader,)
            ).fetchone()["request_digest"])

        # (a) Equivalent base_url (uppercase + trailing slash) produces IDENTICAL digest and joins cleanly.
        _set_profile("prof_a", "HTTPS://EXAMPLE.COM/v1/")
        req_norm_join = str(uuid.uuid4())
        norm_join = asyncio.create_task(
            service.extract_action_items(
                "mtg_e", request_id=req_norm_join, expected_revision=m_row.action_revision,
            )
        )
        await asyncio.sleep(0.05)
        with db.connection() as conn:
            row_j = conn.execute(
                "SELECT state, request_digest FROM action_item_requests WHERE request_id = ?",
                (req_norm_join,),
            ).fetchone()
            assert row_j is not None
            assert str(row_j["state"]) == "joined"
            assert str(row_j["request_digest"]) == d_base

        # (b) Different base_url => 409 inflight_conflict.
        _set_profile("prof_a", "https://other.example.com/v1")
        with pytest.raises(AppError) as ei_url:
            await service.extract_action_items(
                "mtg_e", request_id=str(uuid.uuid4()), expected_revision=m_row.action_revision,
            )
        assert ei_url.value.status_code == 409 and ei_url.value.details.get("reason") == "inflight_conflict"

        # (c) Different primary_profile_id => 409 inflight_conflict.
        _set_profile("prof_b", "https://example.com/v1")
        with pytest.raises(AppError) as ei_prof:
            await service.extract_action_items(
                "mtg_e", request_id=str(uuid.uuid4()), expected_revision=m_row.action_revision,
            )
        assert ei_prof.value.status_code == 409 and ei_prof.value.details.get("reason") == "inflight_conflict"

        # (d) Mutated input_digest (speaker rename) => 409 inflight_conflict.
        _set_profile("prof_a", "https://example.com/v1")
        mrepo.rename_speaker(spk.id, "张三新名")
        with pytest.raises(AppError) as ei_inp:
            await service.extract_action_items(
                "mtg_e", request_id=str(uuid.uuid4()), expected_revision=m_row.action_revision,
            )
        assert ei_inp.value.status_code == 409 and ei_inp.value.details.get("reason") == "inflight_conflict"

        release.set()
        # Leader finishes; stale_input expected because speaker was renamed mid-flight.
        with pytest.raises(AppError) as ei_stale:
            await leader
        assert ei_stale.value.status_code == 409 and ei_stale.value.details.get("reason") == "stale_input"
        with pytest.raises(AppError) as ei_join_stale:
            await norm_join
        assert ei_join_stale.value.status_code == 409 and ei_join_stale.value.details.get("reason") == "stale_input"

    asyncio.run(_test_m5())

    # H-1 end-to-end via service.extract_action_items + L-6 joiner cleanup & delete_meeting cancel.
    async def _test_h1_and_l6() -> None:
        m_row = mrepo.get_meeting("mtg_e")
        assert m_row is not None

        async def _tool_call_handler(_call: int, _msgs: Any) -> LLMCompletionResponse:
            return LLMCompletionResponse(
                content=_ok_items_json([]),
                tool_calls=(LLMToolCall(id="tc_e2e", name="bad", arguments="{}"),),
                finish_reason="stop",
                usage={"prompt_tokens": 9, "completion_tokens": 3},
                provider="dashscope", model="qwen-plus", is_mock=False,
            )

        _llm._handler = _tool_call_handler
        with pytest.raises(AppError) as ei_h1:
            await service.extract_action_items(
                "mtg_e", request_id=str(uuid.uuid4()), expected_revision=m_row.action_revision,
            )
        assert ei_h1.value.status_code == 502 and ei_h1.value.details.get("reason") == "unexpected_tool_calls"

        # L-6a: Joiner that passes DB admission when in-memory task is missing closes its 'joined' row to 'failed'.
        srepo = SettingsRepository(db)
        st = srepo.get_settings()
        st["llm"]["primary_profile_id"] = "prof_a"
        st["llm"]["profiles"] = [
            {"id": "prof_a", "name": "P", "provider": "dashscope", "base_url": "https://example.com/v1", "model": "qwen-plus"}
        ]
        srepo.save_settings(st)
        from app.domain.v1enh.action_items import compute_input_snapshot_digest, compute_request_digest
        snap_now = compute_input_snapshot_digest(m_row, mrepo.list_utterances("mtg_e"))
        dig_now = compute_request_digest(
            {
                "op": "extract",
                "meeting_id": "mtg_e",
                "expected_revision": int(m_row.action_revision),
                "input_digest": snap_now,
                "replace_mode": "keep_edited",
                "confirm_replace": False,
                "primary_profile_id": "prof_a",
                "base_url": "https://example.com/v1",
                "provider": "dashscope",
                "model": "qwen-plus",
                "is_mock": False,
            }
        )
        vrepo.register_extract_leader_or_joiner(
            meeting_id="mtg_e", request_id=str(uuid.uuid4()), request_digest=dig_now,
            expected_revision=m_row.action_revision, run_id="run_orphan_ldr",
            owner_instance_id="inst_main", lease_ttl_ms=30_000,
        )
        req_join_fail = str(uuid.uuid4())
        with pytest.raises(AppError) as ei_j:
            await service.extract_action_items(
                "mtg_e", request_id=req_join_fail, expected_revision=m_row.action_revision,
            )
        assert ei_j.value.status_code == 409 and ei_j.value.details.get("reason") == "inflight_conflict"
        with db.connection() as conn:
            jrow = conn.execute(
                "SELECT state FROM action_item_requests WHERE request_id = ?", (req_join_fail,)
            ).fetchone()
            assert jrow is not None and str(jrow["state"]) == "failed"
        vrepo.finalize_extract_terminal(meeting_id="mtg_e", run_id="run_orphan_ldr", state="failed")

        # L-6b: delete_meeting cancels running leader task and leaves zero usage_records for deleted meeting.
        started2 = asyncio.Event()
        never = asyncio.Event()

        async def _hang(_call: int, _msgs: Any) -> LLMCompletionResponse:
            started2.set()
            await never.wait()
            raise AssertionError("unreachable")

        _llm._handler = _hang
        ldr2 = asyncio.create_task(
            service.extract_action_items(
                "mtg_e", request_id=str(uuid.uuid4()), expected_revision=m_row.action_revision,
            )
        )
        await asyncio.wait_for(started2.wait(), timeout=2.0)
        service.delete_meeting("mtg_e")
        with pytest.raises(asyncio.CancelledError):
            await ldr2
        with db.connection() as conn:
            assert conn.execute("SELECT COUNT(*) FROM usage_records WHERE meeting_id = 'mtg_e'").fetchone()[0] == 0

    asyncio.run(_test_h1_and_l6())


def test_v1141_def01_real_llm_null_and_blank_ref_normalization() -> None:
    """DEF-01 (v1.14.1): accept null due_text / blank source_ref & owner_ref from real LLMs."""
    raw_ok = _ok_items_json(
        [
            {
                "event": "task",
                "title": "补全接口文档",
                "source_ref": "",
                "task_span": "把信用V2.3接口文档补全一下",
                "owner_ref": "   ",
                "due_text": None,
                "priority": "medium",
            },
            {
                "event": "task",
                "title": "提交评审文档",
                "source_ref": " U1 ",
                "task_span": "本周五前提交",
                "owner_ref": " S1 ",
                "due_text": " 本周五前 ",
                "priority": "high",
            },
        ]
    )
    parsed = parse_action_items_json_v1(raw_ok, finish_reason="stop")
    assert len(parsed) == 2
    assert parsed[0].source_ref is None
    assert parsed[0].owner_ref is None
    assert parsed[0].due_text == ""
    assert parsed[1].source_ref == "U1"
    assert parsed[1].owner_ref == "S1"
    assert parsed[1].due_text == "本周五前"

    # Still strictly reject non-string/non-null types and overlong values with 502.
    invalid_items = [
        {"event": "task", "title": "t", "source_ref": None, "task_span": "x", "owner_ref": None, "due_text": 123, "priority": "low"},
        {"event": "task", "title": "t", "source_ref": None, "task_span": "x", "owner_ref": None, "due_text": [], "priority": "low"},
        {"event": "task", "title": "t", "source_ref": None, "task_span": "x", "owner_ref": None, "due_text": "x" * 121, "priority": "low"},
        {"event": "task", "title": "t", "source_ref": 42, "task_span": "x", "owner_ref": None, "due_text": "", "priority": "low"},
        {"event": "task", "title": "t", "source_ref": None, "task_span": "x", "owner_ref": True, "due_text": "", "priority": "low"},
    ]
    for bad_item in invalid_items:
        with pytest.raises(AppError) as bad:
            parse_action_items_json_v1(_ok_items_json([bad_item]), finish_reason="stop")
        assert bad.value.status_code == 502, bad_item


def test_v1141_def02_snapshot_digest_matches_with_orphaned_speaker_row(tmp_path: Path) -> None:
    """DEF-02 (v1.14.1): orphaned speaker_id utterance must not cause 409 stale_input."""
    from app.domain.v1enh.action_items import (
        compute_input_snapshot_digest,
        compute_input_snapshot_digest_from_conn,
    )

    async def _llm_handler(_call: int, _msgs: Any) -> LLMCompletionResponse:
        return LLMCompletionResponse(
            content=_ok_items_json(
                [
                    {
                        "event": "task",
                        "title": "完成接口联调测试",
                        "source_ref": "u1",
                        "task_span": "完成接口联调测试",
                        "owner_ref": "s1",
                        "due_text": None,
                        "priority": "high",
                    }
                ]
            ),
            finish_reason="stop",
            usage={"prompt_tokens": 10, "completion_tokens": 10},
        )

    import sqlite3

    db, mrepo, _vrepo, service, _llm, _spk = _build_env(tmp_path, _llm_handler)
    raw_conn = sqlite3.connect(str(tmp_path / "extract.db"))
    try:
        raw_conn.execute("PRAGMA foreign_keys=OFF;")
        raw_conn.execute(
            """
            INSERT INTO utterances (id, meeting_id, speaker_id, channel, text, start_ms, end_ms, created_at, speaker_confidence)
            VALUES ('utt_orphan', 'mtg_e', 'spk_missing_orphan', 'mic', '孤立说话人句子', 5000, 6000, '2026-12-25T10:00:05Z', 1.0)
            """
        )
        raw_conn.commit()
    finally:
        raw_conn.close()
    with db.connection() as conn:
        conn_digest = compute_input_snapshot_digest_from_conn(conn, "mtg_e")

    m_row = mrepo.get_meeting("mtg_e")
    assert m_row is not None
    mem_digest = compute_input_snapshot_digest(m_row, mrepo.list_utterances("mtg_e"))
    assert mem_digest == conn_digest

    res = asyncio.run(
        service.extract_action_items(
            "mtg_e",
            request_id=str(uuid.uuid4()),
            expected_revision=0,
            replace_mode="keep_edited",
        )
    )
    assert res.outcome == "updated"
    assert res.extracted_count == 1
    assert res.items[0].due_text == ""

