"""B02 / M06. Exercise service lifetimes with a temporary database and synthetic streams."""

from __future__ import annotations

import asyncio
import json
from unittest.mock import Mock

import pytest

from app.core.errors import AppError, ErrorCode
from app.domain.explain.explainer import ExplainKBHit, ExplainKBSearchResult
from app.storage.meeting_repo import UtteranceView

from . import test_wave23_protocol_regressions as protocol
from .test_wave23_summary_evidence import _doc


_RULE = "普通会员退款期限为7天。"
_ANSWER = "普通会员退款期限为7天[#1]。"
_EXPLANATION = f"<<<TALK>>>讨论。<<<LOGIC>>>规则。<<<RELATION>>>{_ANSWER}<<<QUESTIONS>>>确认？"
_HIT = ExplainKBHit("chunk", "doc", "default", "规则.md", "v1", "退款", _RULE, 1.0)


def _meeting(state, mid="m", *, ended=True):
    state.meeting_repo.create_meeting(
        meeting_id=mid, title="合成主题", kb_ids=["default"], source_mode="live",
    )
    if ended:
        state.meeting_repo.update_meeting_status(mid, status="ended", ended_at="2026-12-26T12:00:00Z")


def _segment(state, idx, mid="m", raw="合成限定内容"):
    return state.explain_repo.create_segment(
        segment_id=f"s{idx}", meeting_id=mid, speaker_id="other", speaker_name="甲",
        speaker_color="#123456", start_ms=idx * 10, end_ms=idx * 10 + 5, raw_text=raw,
        utterance_ids=[str(idx)], status="done",
    )


@pytest.fixture()
def state(app_factory, monkeypatch):
    s = app_factory().state
    _meeting(s)
    _segment(s, 1)
    cfg = s.settings_repo.get_settings()
    cfg["llm"].update(primary_profile_id="main", fallback_profile_id="backup")
    monkeypatch.setattr(s.settings_repo, "get_settings", lambda: cfg)
    s.events, s.usage = [], []

    async def emit(kind, payload):
        s.events.append((kind, payload))

    s.explain_service.set_event_sink(emit)
    s.explain_service._usage_recorder = lambda **kw: s.usage.append(kw)
    return s


class _Provider:
    provider_name = "fixture"
    model_name = "synthetic"
    is_mock = False


@pytest.mark.parametrize("mode", ["slow", "timeout", "ignore_first_cancel", "slow_with_headroom"])
def test_local_delta_timeout_cannot_replay_completed_request(state, monkeypatch, mode):
    svc = state.explain_service
    svc.set_explain_total_timeout_ms(150 if mode in ("slow", "ignore_first_cancel") else 1500)
    seen = []

    async def sink(event, payload):
        if event == "explain.delta" and payload["attempt"] == 1:
            seen.append(event)
            if mode == "timeout":
                raise TimeoutError("synthetic local sink")
            if mode == "ignore_first_cancel":
                try:
                    await asyncio.sleep(1)
                except asyncio.CancelledError:
                    pass
            await asyncio.sleep(1)

    svc.set_event_sink(sink)
    legacy = json.dumps({
        "talk": "正常讨论", "logic": "业务", "relation": _ANSWER, "questions": "问",
    })
    body = protocol._token(legacy) + protocol._frame(usage=protocol.COUNTS, choices=[]) + protocol.DONE
    row, sent_again = protocol._attempt(state, monkeypatch, body)
    assert seen and not sent_again
    assert [(u["input_tokens"], u["output_tokens"]) for u in state.usage] == [(120, 9)]
    if mode in ("timeout", "slow_with_headroom"):
        assert row.status == "done" and not row.explanation.used_fallback


@pytest.mark.parametrize("late", ["success", "malformed", "cancelled"])
def test_old_summary_cannot_touch_recreated_meeting_or_its_usage(state, monkeypatch, late):
    async def run():
        old_started, new_started = asyncio.Event(), asyncio.Event()
        old_release, new_release = asyncio.Event(), asyncio.Event()

        class Provider(_Provider):
            async def stream_chat(self, messages, **kwargs):
                if "合成限定内容" in str(messages):
                    old_started.set()
                    yield "- " if late == "cancelled" else ""
                    try:
                        await old_release.wait()
                    except asyncio.CancelledError:
                        if late == "cancelled":
                            raise
                        await old_release.wait()
                    yield _doc(other="- 合成限定内容") if late == "success" else "无效纪要"
                else:
                    new_started.set()
                    await new_release.wait()
                    yield _doc(other="- 重建会议")

        monkeypatch.setattr(state.provider_registry, "resolve_llm", lambda *a, **kw: Provider())
        svc = state.v1enh_service
        old = asyncio.create_task(svc.generate_summary("m", template_id="prd_review"))
        await asyncio.wait_for(old_started.wait(), 3)
        svc.delete_meeting("m")
        _meeting(state)
        _segment(state, 1, raw="重建会议")
        fresh = asyncio.create_task(svc.generate_summary("m", template_id="prd_review"))
        await asyncio.wait_for(new_started.wait(), 3)
        old_release.set()
        with pytest.raises(AppError) as err:
            await old
        assert err.value.code == ErrorCode.MEETING_NOT_FOUND
        assert state.v1enh_repo.get_summary("m") is None
        with state.database.connection() as conn:
            assert conn.execute("SELECT COUNT(*) FROM usage_records WHERE meeting_id='m'").fetchone()[0] == 0
        new_release.set()
        saved = await fresh
        assert "重建会议" in saved.content_md and "合成限定内容" not in saved.content_md
        with state.database.connection() as conn:
            assert conn.execute("SELECT COUNT(*) FROM usage_records WHERE meeting_id='m'").fetchone()[0] == 1

    asyncio.run(run())


@pytest.mark.parametrize("mode, phase", [
    ("regenerate", "search"),
    ("regenerate", "search_error"),
    ("regenerate", "main"),
    ("regenerate", "main_late_success"),
    ("regenerate", "backup"),
    ("ask", "search"),
    ("ask", "search_error"),
    ("ask", "main_late_success"),
    ("ask", "main"),
])
def test_delete_fences_even_late_responses(state, monkeypatch, mode, phase):
    async def run():
        svc = state.explain_service
        started, release, cancelled = asyncio.Event(), asyncio.Event(), asyncio.Event()
        sends = []

        async def hold():
            started.set()
            try:
                await release.wait()
            except asyncio.CancelledError:
                # A late network response can win the cancellation race.
                cancelled.set()

        async def search(*args):
            if phase.startswith("search"):
                await hold()
                if phase == "search_error":
                    raise TimeoutError
            return ExplainKBSearchResult([_HIT])

        class Provider(_Provider):
            def __init__(self, name):
                self.name = name

            async def stream_chat(self, messages, **kwargs):
                sends.append(self.name)
                if phase.startswith(self.name):
                    await hold()
                if self.name == "main" and phase != "main_late_success":
                    raise TimeoutError
                yield _ANSWER if mode == "ask" else _EXPLANATION

        svc.set_kb_search_fn(search)
        monkeypatch.setattr(
            state.provider_registry, "resolve_llm",
            lambda *a, profile_id="main": Provider(profile_id),
        )
        if mode == "ask":
            await svc.ask_question("m", question="普通会员退款期限？")
        else:
            await svc.regenerate_segment("s1")
        await asyncio.wait_for(started.wait(), 3)
        observed = len(state.events)
        expected = [] if phase.startswith("search") else ["main"]
        if phase == "backup":
            expected.append("backup")
        assert sends == expected
        state.v1enh_service.delete_meeting("m")
        assert state.meeting_repo.get_meeting("m") is None
        assert not state.explain_repo.list_segments("m")
        assert not state.explain_repo.list_qas("m")
        # Monitor attempted writes, even when SQLite would reject them.
        writes = []
        for method in ("upsert_explanation", "update_segment_status", "fail_qa", "complete_qa"):
            spy = Mock(wraps=getattr(state.explain_repo, method))
            monkeypatch.setattr(state.explain_repo, method, spy)
            writes.append(spy)
        release.set()
        await svc.wait_all_tasks(timeout_s=2)
        assert sends == expected
        assert cancelled.is_set()
        assert state.events[observed:] == []
        assert not state.usage and not any(spy.called for spy in writes)
        assert "m" not in svc._queues

    asyncio.run(run())


def test_delete_cancels_queued_and_timed_tasks_but_preserves_other_meetings(state, monkeypatch):
    async def run():
        svc = state.explain_service
        _meeting(state, "other")
        _segment(state, 9, "other", raw="另一场会议")
        _segment(state, 2)
        _segment(state, 3)
        started, release = asyncio.Event(), asyncio.Event()
        reads, sends = [], []

        async def search(query, *_):
            reads.append(query)
            if len(reads) == 4:
                started.set()
            await release.wait()
            return ExplainKBSearchResult([_HIT])

        class Provider(_Provider):
            async def stream_chat(self, messages, **kwargs):
                sends.append(messages)
                yield _ANSWER if "temperature" in kwargs else _EXPLANATION

        svc.set_kb_search_fn(search)
        monkeypatch.setattr(state.provider_registry, "resolve_llm", lambda *a, **kw: Provider())
        utt = UtteranceView(
            utterance_id="u", meeting_id="m", speaker_id="other", speaker_name="甲",
            speaker_color="#123456", channel="loopback", text="合成限定内容",
            start_ms=0, end_ms=800, created_at="2026-12-26",
        )
        await svc.on_utterance_final(utt)
        assert svc.segmenter.has_unsegmented("m")
        svc._schedule_pause_timer("m", 100)
        timer = svc._queues["m"].pause_timer_task
        for sid in ("s1", "s2", "s3", "s9"):
            await svc.regenerate_segment(sid)
        qa = await svc.ask_question("other", question="普通会员退款期限？")
        await asyncio.wait_for(started.wait(), 3)
        assert len(svc._queues["m"].pending) == 1
        # This worker has not yet entered its coroutine.
        await svc.ask_question("m", question="合成限定内容")
        observed = len(state.events)
        state.v1enh_service.delete_meeting("m")
        assert not svc.segmenter.has_unsegmented("m")
        assert not await svc.on_utterance_final(utt)
        assert not svc.segmenter.has_unsegmented("m")
        release.set()
        await svc.wait_all_tasks()
        assert timer is not None and timer.done()
        assert len(reads) == 4 and len(sends) == 2
        assert "合成限定内容" not in repr(sends)
        assert {p["meeting_id"] for _, p in state.events[observed:]} == {"other"}
        assert state.explain_repo.get_segment("s9").status == "done"
        assert state.explain_repo.get_qa(qa.ask_id).status == "done"
        assert "m" not in svc._queues

    asyncio.run(run())


def test_reused_identifier_does_not_revive_old_work(state, monkeypatch):
    async def run():
        svc = state.explain_service
        started, release = asyncio.Event(), asyncio.Event()
        sends = []

        async def search(query, *_):
            if query == "合成限定内容":
                started.set()
                try:
                    await release.wait()
                except asyncio.CancelledError:
                    await release.wait()
            return ExplainKBSearchResult([_HIT])

        class Provider(_Provider):
            async def stream_chat(self, messages, **kwargs):
                sends.append(messages)
                yield _EXPLANATION

        svc.set_kb_search_fn(search)
        monkeypatch.setattr(state.provider_registry, "resolve_llm", lambda *a, **kw: Provider())
        await svc.regenerate_segment("s1")
        await asyncio.wait_for(started.wait(), 3)
        state.v1enh_service.delete_meeting("m")
        _meeting(state)
        _segment(state, 1, raw="替换后的会议")
        await svc.regenerate_segment("s1")
        release.set()
        await svc.wait_all_tasks()
        assert len(sends) == 1 and "替换后的会议" in repr(sends)
        assert state.explain_repo.get_segment("s1").status == "done"
        assert len(state.usage) == 1

    asyncio.run(run())


def test_rejected_deletion_does_not_cancel(state, monkeypatch):
    async def run():
        svc = state.explain_service
        _meeting(state, "active", ended=False)
        _segment(state, 2, "active")
        started, release = asyncio.Event(), asyncio.Event()

        async def search(*args):
            started.set()
            await release.wait()
            return ExplainKBSearchResult([])

        svc.set_kb_search_fn(search)
        monkeypatch.setattr(state.provider_registry, "resolve_llm", lambda *a, **kw: _Provider())
        qa = await svc.ask_question("active", question="期限是多少？")
        await asyncio.wait_for(started.wait(), 3)
        with pytest.raises(AppError) as err:
            state.v1enh_service.delete_meeting("active")
        assert err.value.status_code == 409
        release.set()
        await svc.wait_all_tasks()
        assert state.explain_repo.get_qa(qa.ask_id).status == "done"

    asyncio.run(run())


def test_delete_discards_only_affected_proofs(state, monkeypatch):
    async def run():
        _meeting(state, "other")
        svc = state.explain_service

        async def search(*args):
            return ExplainKBSearchResult([_HIT])

        class Provider(_Provider):
            async def stream_chat(self, messages, **kwargs):
                yield _ANSWER

        svc.set_kb_search_fn(search)
        monkeypatch.setattr(state.provider_registry, "resolve_llm", lambda *a, **kw: Provider())
        monkeypatch.setattr(svc.verified_sources, "_read_current", lambda *_: [_RULE])
        entries = [
            await svc.ask_question(mid, question="普通会员退款期限？") for mid in ("m", "other")
        ]
        await svc.wait_all_tasks()
        rows = [state.explain_repo.get_qa(qa.ask_id) for qa in entries]
        assert all(svc.verified_sources.resolve(row) for row in rows)
        state.v1enh_service.delete_meeting("m")
        assert not svc.verified_sources.resolve(rows[0])
        assert svc.verified_sources.resolve(rows[1])

    asyncio.run(run())


def test_delete_during_summary_map_cannot_start_another_stage(state, monkeypatch):
    async def run():
        _segment(state, 2, raw="合成长会议。" * 50)
        state.v1enh_service.set_map_reduce_threshold(100)
        started, release = asyncio.Event(), asyncio.Event()
        sends = []

        class Provider(_Provider):
            async def stream_chat(self, messages, **kwargs):
                sends.append(messages)
                started.set()
                try:
                    await release.wait()
                except asyncio.CancelledError:
                    pass
                yield "- 讨论流程。"

        monkeypatch.setattr(state.provider_registry, "resolve_llm", lambda *a, **kw: Provider())
        task = asyncio.create_task(state.v1enh_service.generate_summary("m"))
        await asyncio.wait_for(started.wait(), 3)
        assert "阶段 1/" in repr(sends)
        state.v1enh_service.delete_meeting("m")
        release.set()
        with pytest.raises(AppError) as err:
            await task
        assert err.value.code == ErrorCode.MEETING_NOT_FOUND
        assert len(sends) == 1

    asyncio.run(run())


def test_ask_limit_is_shared_by_windows_and_released_without_cross_meeting_cancellation(
    client, auth_headers, auth_token,
):
    s = client.app.state
    for mid in ("m", "other"):
        _meeting(s, mid)
    release = asyncio.Event()
    searches = []

    async def search(query, *_):
        searches.append(query)
        await release.wait()
        return ExplainKBSearchResult([])

    s.explain_service.set_kb_search_fn(search)
    base = "/api/v1/meetings"

    def post(mid, question):
        return client.post(f"{base}/{mid}/ask", headers=auth_headers, json={"question": question})

    ws_path = f"/ws/events?token={auth_token}"
    with client.websocket_connect(ws_path) as first:
        assert first.receive_json()["type"] == "status"
        with client.websocket_connect(ws_path) as second:
            assert second.receive_json()["type"] == "status"
            assert post("m", "一").status_code == 202
            assert post("m", "二").status_code == 202
            rejected = post("m", "超限")
            assert rejected.status_code == 422
            assert rejected.json()["error"]["code"] == "VALIDATION_ERROR"
            assert len(s.explain_repo.list_qas("m")) == 2
            assert post("other", "三").status_code == 202
        # Closing one window must not let it cancel the other window's work.
        client.portal.call(release.set)
        client.portal.call(s.explain_service.wait_all_tasks)
        assert sorted(searches) == sorted(["一", "二", "三"])
        assert all(q.status == "done" for mid in ("m", "other") for q in s.explain_repo.list_qas(mid))
        assert post("m", "四").status_code == 202
        client.portal.call(s.explain_service.wait_all_tasks)
        rows = client.get(f"{base}/m/qas", headers=auth_headers).json()["items"]
        assert len(rows) == 3 and all(row["status"] == "done" for row in rows)


@pytest.mark.parametrize("phase", ["retrieval", "slow_drip", "empty_heartbeat", "swallowed_timeout"])
def test_ask_total_and_idle_deadlines_fence_late_output(state, monkeypatch, phase):
    async def run():
        svc = state.explain_service
        svc._ask_total_timeout_ms = 2_000 if phase == "empty_heartbeat" else 450
        svc.set_explain_timeout_ms(110 if phase == "empty_heartbeat" else 2_000)
        sends, pieces = [], []

        async def search(*args):
            if phase == "retrieval":
                try:
                    await asyncio.sleep(20)
                except asyncio.CancelledError:
                    pass
            return ExplainKBSearchResult([_HIT])

        class Provider(_Provider):
            async def stream_chat(self, messages, **kwargs):
                sends.append(messages)
                try:
                    while True:
                        piece = " " if phase == "empty_heartbeat" else "普通"
                        pieces.append(piece)
                        yield piece
                        await asyncio.sleep(0.025)
                except asyncio.CancelledError:
                    if phase == "swallowed_timeout":
                        yield _ANSWER
                    else:
                        raise

        svc.set_kb_search_fn(search)
        monkeypatch.setattr(state.provider_registry, "resolve_llm", lambda *a, **kw: Provider())
        qa = await svc.ask_question("m", question="普通会员退款期限？")
        await svc.wait_all_tasks(timeout_s=1.5)
        row = state.explain_repo.get_qa(qa.ask_id)
        assert row.status == "failed" and not row.answer_md and not row.citations
        assert [kind for kind, _ in state.events] == ["error"]
        payload = state.events[0][1]
        assert payload["code"] == ErrorCode.PROVIDER_TIMEOUT.value
        if phase == "retrieval":
            assert payload["source"] == "kb_search" and payload["kb_fault_kind"] == "timeout"
            assert not sends and not state.usage
        else:
            assert len(sends) == len(state.usage) == 1
            assert len(pieces) >= 2 and "source" not in payload

    asyncio.run(run())


@pytest.mark.parametrize("pieces", [
    ["错" * 8193],
    [" " * 4096, " " * 4096, " "],
    ["错。" * 800],  # Rejection notices alone would exceed the published budget.
])
def test_ask_raw_and_rendered_output_are_bounded_and_billed_once(state, monkeypatch, pieces):
    async def run():
        svc = state.explain_service
        closed = asyncio.Event()

        async def search(*args):
            return ExplainKBSearchResult([_HIT])

        class Provider(_Provider):
            async def stream_chat(self, messages, **kwargs):
                try:
                    for piece in pieces:
                        yield piece
                    pytest.fail("output limit did not stop the stream")
                finally:
                    closed.set()

        svc.set_kb_search_fn(search)
        monkeypatch.setattr(state.provider_registry, "resolve_llm", lambda *a, **kw: Provider())
        qa = await svc.ask_question("m", question="普通会员退款期限？")
        await svc.wait_all_tasks()
        row = state.explain_repo.get_qa(qa.ask_id)
        assert closed.is_set() and row.status == "failed"
        assert not row.answer_md and not row.citations and "长度上限" in row.error_message
        assert [kind for kind, _ in state.events] == ["error"]
        assert len(state.usage) == 1
        assert state.usage[0]["output_tokens"] == (len("".join(pieces)) + 1) // 2

    asyncio.run(run())


@pytest.mark.parametrize("action", ["stop", "shutdown"])
def test_cancel_accepted_and_running_asks_without_stranding_rows(state, monkeypatch, action):
    async def run():
        svc = state.explain_service
        _meeting(state, "active", ended=False)
        started, release = asyncio.Event(), asyncio.Event()
        reads, sends = [], []

        async def search(query, *_):
            reads.append(query)
            started.set()
            try:
                await release.wait()
            except asyncio.CancelledError:
                pass
            return ExplainKBSearchResult([_HIT])

        class Provider(_Provider):
            async def stream_chat(self, messages, **kwargs):
                sends.append(messages)
                yield _ANSWER

        svc.set_kb_search_fn(search)
        monkeypatch.setattr(state.provider_registry, "resolve_llm", lambda *a, **kw: Provider())
        await svc.ask_question("active", question="检索中")
        await asyncio.wait_for(started.wait(), 3)
        await svc.ask_question("active", question="尚未启动")
        if action == "stop":
            await svc.on_session_ending("active")
            state.meeting_repo.update_meeting_status("active", status="ended")
        else:
            await svc.shutdown()
        release.set()
        await svc.wait_all_tasks()
        rows = svc.list_meeting_qas("active")
        assert len(rows) == 2 and all(r.status == "failed" and "取消" in r.error_message for r in rows)
        assert reads == ["检索中"] and not sends
        if action == "stop":
            assert [kind for kind, _ in state.events] == ["error", "error"]
            assert {p["ask_id"] for _, p in state.events} == {row.ask_id for row in rows}
            later = await svc.ask_question("active", question="普通会员退款期限？")
            await svc.wait_all_tasks()
            assert state.explain_repo.get_qa(later.ask_id).status == "done"
            assert len(sends) == 1
        else:
            assert not state.events
            with pytest.raises(AppError):
                await svc.ask_question("active", question="不能重开")

    asyncio.run(run())
