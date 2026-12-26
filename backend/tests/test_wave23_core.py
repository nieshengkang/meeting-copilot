"""Wave 23 T1/3/4/6/7/8. Isolated SQLite, local LanceDB, synthetic providers only."""

from __future__ import annotations

import asyncio
from dataclasses import replace
import json

import httpx
import pytest

from app.core.errors import AppError, ErrorCode
from app.domain.explain.explainer import (
    ExplainKBHit, ExplainKBSearchResult, NO_KB_CONTENT_EMPTY_MSG,
    NO_KB_CONTENT_NO_HIT_MSG, build_rolling_context,
)
from app.domain.explain.segmenter import SegmentDraft
from app.domain.explain.verified_sources import VerifiedSources
from app.providers.openai_compat import OpenAICompatLLMProvider
from app.storage.meeting_repo import UtteranceView


class Scripted:
    is_mock = False  # exercise the production parser with a local scripted stream
    provider_name = "local-fixture"
    model_name = "scripted"

    def __init__(self, *parts):
        self.parts = parts
        self.sent = []

    async def stream_chat(self, messages, **kwargs):
        self.sent.append(messages)
        for item in self.parts:
            if isinstance(item, Exception):
                raise item
            yield item


@pytest.fixture()
def env(app_factory):
    state = app_factory().state
    state.meeting_repo.create_meeting(
        meeting_id="m", title="合成主题", kb_ids=["default"], source_mode="live"
    )
    state.events = []
    state.usage = []

    async def emit(kind, payload):
        state.events.append((kind, payload))

    state.explain_service.set_event_sink(emit)
    state.explain_service._usage_recorder = lambda **kw: state.usage.append(kw)
    return state


def _draft(n):
    return SegmentDraft(
        meeting_id="m", speaker_id="other", speaker_name="甲", speaker_color="#123456",
        start_ms=n * 100, end_ms=n * 100 + 70, raw_text=f"第{n}段退款规则。",
        utterance_ids=[str(n)], trigger_reason="pause",
    )


def _persist(env, n, text):
    return env.explain_repo.create_segment(
        segment_id=f"s{n}", meeting_id="m", speaker_id="other", speaker_name="甲",
        speaker_color="#123456", start_ms=n * 10, end_ms=n * 10 + 5, raw_text=text,
        utterance_ids=[str(n)], status="done",
    )


_RULE = "普通会员退款期限为7天。"
_HIT = ExplainKBHit("chunk", "doc", "default", "需求.md", "v1", "退款", _RULE, 1.0)


def _ask(env, provider, outcome, **kwargs):
    async def run():
        async def search(*args):
            if isinstance(outcome, Exception):
                raise outcome
            return outcome

        svc = env.explain_service
        if outcome is not None:
            svc.set_kb_search_fn(search)
        env.provider_registry.resolve_llm = lambda *a, **kw: provider
        item = await svc.ask_question("m", question="普通会员退款期限", **kwargs)
        await svc.wait_all_tasks()
        return env.explain_repo.get_qa(item.ask_id)
    return asyncio.run(run())


@pytest.mark.parametrize("empty,expected", [
    (True, NO_KB_CONTENT_EMPTY_MSG), (False, NO_KB_CONTENT_NO_HIT_MSG),
], ids=["W23A01", "W23A02"])
def test_local_rule(env, empty, expected):
    llm = Scripted("错误审批人")
    outcome = None if empty else ExplainKBSearchResult([], is_mock=True)
    qa = _ask(env, llm, outcome)
    assert not llm.sent and not env.usage
    assert (qa.answer_md, qa.provider, qa.model, qa.status) == (expected, "local_rule", "", "done")
    assert qa.is_mock == (not empty)
    assert not qa.citations
    assert [k for k, _ in env.events] == ["ask.delta", "ask.done"]
    assert env.events[0][1]["delta"] == env.events[1][1]["answer_md"] == expected
    assert all(p["citation_policy"] == "checked_v1" for _, p in env.events)


@pytest.mark.parametrize("fault,kind", [
    (TimeoutError("SENSITIVE"), "timeout"),
    (ConnectionError("SENSITIVE"), "unreachable"),
    (RuntimeError("SENSITIVE"), "storage_error"),
], ids=["W23A03", "W23A04", "W23A05"])
def test_retrieval_fault(env, fault, kind):
    llm = Scripted("错误审批人")
    qa = _ask(env, llm, fault)
    assert qa.status == "failed" and not qa.answer_md and not llm.sent and not env.usage
    assert "SENSITIVE" not in repr((qa, env.events))
    assert [k for k, _ in env.events] == ["error"]
    assert env.events[0][1]["kb_fault_kind"] == kind


def test_W23A06_missing_explicit_scope_is_not_empty(env):
    env.meeting_repo.update_meeting_kb_ids("m", ["deleted"])
    llm = Scripted()
    assert _ask(env, llm, None).status == "failed"
    assert env.events[0][1]["kb_fault_kind"] == "kb_not_found" and not llm.sent


def _upload(client, headers):
    res = client.post(
        "/api/v1/kbs/default/documents/upload", headers=headers,
        files={"file": ("需求.md", ("# 退款\n\n" + _RULE).encode(), "text/markdown")},
    )
    assert res.status_code in (200, 201), res.text


def test_W23A07_missing_vector_table_is_not_no_hit(client, auth_headers):
    _upload(client, auth_headers)
    state = client.app.state
    state.vector_store.drop_kb_table("default")
    with pytest.raises(AppError) as caught:
        asyncio.run(state.explain_service._kb_search_fn("普通会员退款期限", ["default"], "", 5))
    assert caught.value.code == ErrorCode.KB_REINDEX_REQUIRED


def test_W23A08_empty_llm_on_hit_is_failure(env):
    llm = Scripted()
    assert _ask(env, llm, ExplainKBSearchResult([_HIT])).status == "failed"
    assert len(llm.sent) == 1 and [k for k, _ in env.events] == ["error"]


def test_W23P05_untrusted_error_and_partial_usage(env, caplog):
    private = "SENTINEL_SECRET"
    provider = Scripted("未闭合错误断言", AppError(
        code=ErrorCode.PROVIDER_UNREACHABLE, message=private, status_code=502,
    ))
    qa = _ask(env, provider, ExplainKBSearchResult([_HIT]))
    assert qa.status == "failed" and not qa.answer_md
    assert private not in repr((env.events, qa, caplog.text))
    assert len(env.usage) == 1 and env.usage[0]["output_tokens"] == 4


def test_W23P06_blocked_output_charged_at_raw_length(env):
    text = "无依据的财务总监审批" * 12
    qa = _ask(env, Scripted(text), ExplainKBSearchResult([_HIT], is_mock=True))
    assert "待核对" in qa.answer_md and "财务总监" not in repr(env.events)
    assert qa.is_mock and not env.usage[0]["is_mock"]
    assert env.usage[0]["output_tokens"] == (len(text) + 1) // 2


def test_W23P07_no_replay_after_request_body_received(env):
    async def scenario():
        requests = []

        async def close(reader, writer):
            header = await reader.readuntil(b"\r\n\r\n")
            n = next(int(s.split(b":", 1)[1]) for s in header.lower().splitlines()
                     if s.startswith(b"content-length:"))
            requests.append(await reader.readexactly(n))
            writer.close()
            await writer.wait_closed()

        server = await asyncio.start_server(close, "127.0.0.1", 0)
        from app.core.network import NetworkPolicy, SharedHttpClientPool
        pool = SharedHttpClientPool()
        async with server:
            port = server.sockets[0].getsockname()[1]
            provider = OpenAICompatLLMProvider(
                provider="openai", base_url=f"http://127.0.0.1:{port}/v1", model="fixture",
                api_key="synthetic", network_policy=NetworkPolicy(mode="direct", http_client_pool=pool),
            ).for_checked_stream()
            with pytest.raises(AppError):
                async for _ in provider.stream_chat([{"role": "user", "content": "test"}]):
                    pytest.fail("socket closed without output")
            assert len(requests) == 1
            from app.providers.openai_compat import OpenAICompatEmbeddingProvider
            embed = OpenAICompatEmbeddingProvider(
                provider="openai_compatible", base_url=f"http://127.0.0.1:{port}/v1",
                model="fixture", api_key="synthetic",
                network_policy=NetworkPolicy(mode="direct", http_client_pool=pool),
            ).for_checked_query()
            with pytest.raises(AppError):
                await embed.embed_texts(["synthetic"])
            assert len(requests) == 2
            await pool.aclose()
    asyncio.run(scenario())


def test_W23P08_upstream_error_frame_is_not_relayed(env):
    def handler(request):
        return httpx.Response(200, headers={"content-type": "text/event-stream"},
                              text='data: {"error":{"message":"SENSITIVE"}}\n\n')
    llm = OpenAICompatLLMProvider(
        provider="openai", base_url="http://127.0.0.1:1/v1", model="fixture",
        api_key="synthetic", transport=httpx.MockTransport(handler),
    )
    qa = _ask(env, llm, ExplainKBSearchResult([_HIT]))
    assert qa.status == "failed" and "SENSITIVE" not in repr((env.events, qa))


def test_manual_once_after_600_finals_then_only_the_new_utterance(env, monkeypatch):
    svc = env.explain_service
    cfg = svc._load_explain_settings()
    assert cfg.auto_explain is False
    monkeypatch.setattr(svc, "_load_explain_settings", lambda: cfg)
    llm = Scripted("<<<TALK>>>讨论上线。<<<LOGIC>>>核对。<<<RELATION>>>无。<<<QUESTIONS>>>何时？")
    monkeypatch.setattr(env.provider_registry, "resolve_llm", lambda *a, **kw: llm)

    def final(i, text):
        return UtteranceView(
            utterance_id=f"u{i}", meeting_id="m", speaker_id="other", speaker_name="甲",
            speaker_color="#123456", channel="loopback", text=text,
            start_ms=i * 1000, end_ms=i * 1000 + 800, created_at="2026-12-26",
        )

    async def run():
        last = "刚刚决定上线前需要法务签字。"
        for i in range(1, 601):
            text = f"第{i}句合成发言讨论上线以及相关的评审要求。" if i < 600 else last
            assert await svc.on_utterance_final(final(i, text)) == []
        assert not llm.sent and not svc.list_meeting_segments("m")
        first = await svc.explain_now("m")
        await svc.wait_all_tasks()
        assert first.utterance_ids == [f"u{i}" for i in range(1, 601)]
        assert first.raw_text.count(last) == 1 and len(llm.sent) == 1
        assert await svc.explain_now_if_available("m") is None
        assert await svc.on_utterance_final(final(601, "复核上线日期。")) == []
        second = await svc.explain_now("m")
        await svc.wait_all_tasks()
        assert second.utterance_ids == ["u601"] and len(llm.sent) == 2
        assert last in str(llm.sent[1]) and "第1句合成发言" not in str(llm.sent[1])
        assert all(s.status == "done" for s in svc.list_meeting_segments("m"))
    asyncio.run(run())


def test_W23C01_recent_end_survives_600_utterances(env):
    raw = "\n".join(f"第{i}句合成发言。" for i in range(1, 600)) + "\n第600句上线需要法务签字。"
    seg = _persist(env, 1, raw)
    ctx = build_rolling_context([seg])
    assert len(ctx) <= 600 and "第600句上线需要法务签字" in ctx
    assert env.explain_repo.get_segment(seg.segment_id).raw_text == raw


def test_W23C02_long_unbroken_tail(env):
    ctx = build_rolling_context([_persist(env, 1, "甲" * 601 + "保留结尾")])
    assert len(ctx) <= 600 and "前文截断" in ctx and "保留结尾" in ctx


def test_W23C03_prior_segment_does_not_read_future(env):
    segs = [_persist(env, i, f"规则{i}。") for i in range(1, 17)]
    rows = env.explain_repo.list_prior_segments("m", before_seq_num=segs[12].seq_num)
    assert len(rows) == 11 and rows[0].segment_id == "s2"
    assert "规则12。" in build_rolling_context(rows)
    assert not any(f"规则{i}。" in build_rolling_context(rows) for i in range(13, 17))


def test_W23C04_regeneration_survives_backpressure(env):
    async def run():
        svc = env.explain_service
        repo = env.explain_repo
        old = _persist(env, 0, "不可改变的原文")
        repo.upsert_explanation(
            meeting_id="m", segment_id=old.segment_id, verbosity="standard",
            talk_md="旧稿", logic_md="", relation_md="", questions_md="",
            content_md="旧稿", citations=[], model="fixture", provider="script",
            is_mock=True, used_fallback=False, latency_ms=5,
        )
        repo.update_feedback(old.segment_id, 1)
        before = repo.get_segment(old.segment_id)
        started, release = asyncio.Event(), asyncio.Event()
        calls = []

        async def stalled(query, *_):
            calls.append(query)
            if len(calls) == 2:
                started.set()
            await release.wait()
            raise TimeoutError("synthetic")

        svc.set_kb_search_fn(stalled)
        for n in [1, 2]:
            await svc.enqueue_segment_draft(_draft(n))
        await asyncio.wait_for(started.wait(), 3)
        await asyncio.gather(*(svc.regenerate_segment(old.segment_id) for _ in range(3)))
        for n in [3, 4, 5]:
            await svc.enqueue_segment_draft(_draft(n))
        assert len(repo.list_segments("m")) == 6
        assert repo.get_segment(old.segment_id) == before
        merged = await svc.enqueue_segment_draft(_draft(6))
        assert merged.is_merged and merged.utterance_ids == ["3", "4", "5", "6"]
        assert repo.get_segment(old.segment_id) == before and len(calls) == 2
        release.set()
        await svc.wait_all_tasks()
        assert repo.get_segment(old.segment_id) == before
        assert calls.count(before.raw_text) == 1 and len(calls) == 4
    asyncio.run(run())


def test_proof_survives_only_same_process_and_exact_sources(client, auth_headers):
    _upload(client, auth_headers)
    state = client.app.state
    state.meeting_repo.create_meeting(meeting_id="m", title="合成主题", kb_ids=["default"], source_mode="live")
    state.events, state.usage = [], []
    result = asyncio.run(state.explain_service._kb_search_fn("普通会员退款期限", ["default"], "", 5))
    assert result.hits
    qa = _ask(state, Scripted("普通会员退款期限为7天 [#1]。"), result)
    proof = state.explain_service.verified_sources
    assert proof.resolve(qa) == tuple(qa.citations[:1])
    assert proof.resolve(replace(qa, answer_md="篡改内容")) == ()
    assert VerifiedSources(state.explain_repo.current_source_texts).resolve(qa) == ()
    state.meeting_repo.update_meeting_kb_ids("m", ["different"])
    assert proof.resolve(qa) == ()
    state.meeting_repo.update_meeting_kb_ids("m", ["default"])
    with state.database.connection() as conn:
        conn.execute("UPDATE kb_documents SET version='v99' WHERE id=?", (qa.citations[0].doc_id,))
    assert proof.resolve(qa) == ()


def test_done_broadcast_failure_never_rewrites_success_as_failed(env):
    async def sink(kind, _payload):
        if kind == "ask.done":
            raise RuntimeError("client disconnected")
    env.explain_service.set_event_sink(sink)
    qa = _ask(env, Scripted(), None)
    assert qa.status == "done" and qa.answer_md == NO_KB_CONTENT_EMPTY_MSG
    assert env.explain_repo.fail_qa(ask_id=qa.ask_id, error_message="late") is None
    assert env.explain_repo.get_qa(qa.ask_id) == qa


def test_disabled_explicit_scope_cannot_expand_to_other_kbs(client, auth_headers):
    _upload(client, auth_headers)
    state = client.app.state
    state.kb_repo.create_kb(kb_id="gone", name="停用", description="", embedding_provider="mock",
                            embedding_model="mock", embedding_dim=4)
    state.kb_repo.update_kb("gone", enabled=False)
    assert asyncio.run(state.explain_service._kb_search_fn(
        "普通会员退款期限", ["gone"], "", 5
    )).kb_empty
    state.kb_repo.update_kb("default", enabled=False)
    assert asyncio.run(state.explain_service._kb_search_fn(
        "普通会员退款期限", ["default"], "", 5
    )).kb_empty


def test_original_question_and_actual_selection_have_separate_recipients(client, auth_headers):
    _upload(client, auth_headers)
    state = client.app.state
    state.meeting_repo.create_meeting(meeting_id="m", title="TOPIC", kb_ids=["default"], source_mode="live")
    state.events, state.usage = [], []
    _persist(state, 1, "只进滚动上下文的HISTORY")
    target = _persist(state, 2, "不应自动夹入向量查询的SEGMENT")
    embedded = []
    embed = state.kb_service._resolve_embedding_provider()
    orig = embed.embed_texts

    async def capture(texts, **kw):
        embedded.extend(texts)
        return await orig(texts, **kw)

    embed.embed_texts = capture
    state.kb_service._resolve_embedding_provider = lambda: embed
    llm = Scripted("普通会员退款期限为7天 [#1]。")
    row = _ask(state, llm, None, selected_text="选文", segment_id=target.segment_id)
    assert row.status == "done"
    assert embedded == ["普通会员退款期限 选文 TOPIC"]
    assert len(llm.sent) == 1
    assert all(token in llm.sent[0][-1]["content"] for token in ("HISTORY", "TOPIC", "SEGMENT", "选文", "需求.md"))


def test_explanation_primary_and_fallback_receive_identical_scoped_inputs(env, monkeypatch):
    svc = env.explain_service
    _persist(env, 0, "已成段的HISTORY")
    settings = env.settings_repo.get_settings()
    settings["llm"] = {**settings["llm"], "primary_profile_id": "a", "fallback_profile_id": "b"}
    monkeypatch.setattr(env.settings_repo, "get_settings", lambda: settings)
    primary = Scripted("<<<TALK>>>中断", TimeoutError("PRIVATE"))
    backup = Scripted("<<<TALK>>>核对。<<<LOGIC>>>规则。<<<RELATION>>>" + _RULE + "[#1]。"
                      "<<<QUESTIONS>>>是否更新？")
    providers = {"a": primary, "b": backup}
    monkeypatch.setattr(env.provider_registry, "resolve_llm", lambda *a, profile_id: providers[profile_id])
    searches = []

    async def search(*args):
        searches.append(args)
        return ExplainKBSearchResult([_HIT])

    async def run():
        svc.set_kb_search_fn(search)
        await svc.on_utterance_final(UtteranceView(
            utterance_id="u", meeting_id="m", speaker_id="other", speaker_name="甲",
            speaker_color="#123456", channel="loopback", text="未成段的NEVER_SEND",
            start_ms=0, end_ms=500, created_at="2026-12-26",
        ))
        row = await svc.enqueue_segment_draft(_draft(1))
        await svc.wait_all_tasks()
        return env.explain_repo.get_segment(row.segment_id)

    result = asyncio.run(run())
    assert searches == [(_draft(1).raw_text, ["default"], "合成主题", 5)]
    assert result.status == "done" and result.explanation.used_fallback
    assert primary.sent == backup.sent and len(backup.sent) == 1
    prompt = backup.sent[0][-1]["content"]
    for field in ("甲", "合成主题", _draft(1).raw_text, "HISTORY", "需求.md", _RULE):
        assert field in prompt
    assert "NEVER_SEND" not in prompt and "PRIVATE" not in repr(env.events)
    assert len(env.usage) == 2


def test_cross_meeting_ask_and_unapproved_transcript_routes_do_not_send(client, auth_headers):
    state = client.app.state
    for mid in ("m", "other"):
        state.meeting_repo.create_meeting(meeting_id=mid, title=mid, kb_ids=[], source_mode="live")
    segment = _persist(state, 1, "其他会议的原文")
    llm = Scripted()
    state.provider_registry.resolve_llm = lambda *a, **kw: llm
    url = "/api/v1/meetings/other"
    data = {"question": "查询", "segment_id": segment.segment_id}
    assert client.post(url + "/ask", json=data).status_code == 401
    assert client.post(url + "/ask", headers={"X-MC-Token": "wrong"}, json=data).status_code == 401
    assert client.post(url + "/ask", headers=auth_headers, json=data).status_code == 404
    for suffix in ("/transcript-quotes", "/transcript-quotes/preview"):
        assert client.post(url + suffix, headers=auth_headers, json={}).status_code == 404
    assert not state.explain_repo.list_qas("other") and not llm.sent


@pytest.mark.parametrize("parts,allow", [
    ([], True),
    (["<<<TALK>>>尚未结束"], True),
    ([TimeoutError()], True),
    ([AppError(code=ErrorCode.PROVIDER_AUTH_FAILED, message="auth", status_code=401)], False),
    (["<<<TALK>>>根据PRD规定，错误。"], False),
    (["<<<LOGIC>>>错误<<<TALK>>>回退"], False),
    (["无合法区块"], False),
    ([RuntimeError("internal")], False),
    (["<<<TALK>>>部分文本", RuntimeError("internal")], False),
])
def test_r1_b01_fallback_has_an_explicit_allowlist(env, monkeypatch, parts, allow):
    primary = Scripted(*parts)
    result, backup = _explain_with_backup(env, monkeypatch, primary)
    assert len(primary.sent) == 1 and len(backup.sent) == int(allow)
    assert result.status == ("done" if allow else "failed")
    if allow:
        assert primary.sent == backup.sent and result.explanation.used_fallback


def _explain_with_backup(env, monkeypatch, primary):
    settings = env.settings_repo.get_settings()
    settings["llm"].update(primary_profile_id="main", fallback_profile_id="backup")
    monkeypatch.setattr(env.settings_repo, "get_settings", lambda: settings)
    backup = Scripted(
        "<<<TALK>>>核对。<<<LOGIC>>>规则。<<<RELATION>>>普通会员退款期限为7天[#1]。<<<QUESTIONS>>>确认？"
    )
    providers = {"main": primary, "backup": backup}
    monkeypatch.setattr(env.provider_registry, "resolve_llm", lambda *a, profile_id: providers[profile_id])

    async def search(*args):
        return ExplainKBSearchResult([_HIT])

    async def run():
        env.explain_service.set_kb_search_fn(search)
        row = await env.explain_service.enqueue_segment_draft(_draft(1))
        await env.explain_service.wait_all_tasks()
        return env.explain_repo.get_segment(row.segment_id)

    return asyncio.run(run()), backup


def _http_args(handler):
    from app.core.network import NetworkPolicy

    return dict(provider="ollama", base_url="https://fixture.invalid", model="offline",
                api_key=None, network_policy=NetworkPolicy(mode="direct", secret_values_provider=lambda: []),
                transport=httpx.MockTransport(handler))


@pytest.mark.parametrize("embedding", [True, False])
@pytest.mark.parametrize("field", ["code", "type"])
def test_r1_h03_no_upstream_text_in_checked_http_errors(caplog, embedding, field):
    from app.providers.openai_compat import OpenAICompatEmbeddingProvider

    def respond(request):
        return httpx.Response(400, json={"error": {field: "PRIVATE_BODY_MARK", "message": "PRIVATE_MSG"}})

    async def run():
        if embedding:
            provider = OpenAICompatEmbeddingProvider(**_http_args(respond)).for_checked_query()
            await provider.embed_texts(["合成"])
        else:
            provider = OpenAICompatLLMProvider(**_http_args(respond)).for_checked_stream()
            async for _ in provider.stream_chat([{"role": "user", "content": "合成"}]):
                pass

    with pytest.raises(AppError) as caught:
        asyncio.run(run())
    assert caught.value.details["network"]["http_status"] == 400
    assert "PRIVATE_" not in caplog.text + repr(caught.value.details)


@pytest.mark.parametrize("text", ["", "普通会员退款期限为7天[#1]。"])
def test_r1_m02_one_record_even_for_confirmed_empty_reply(env, text):
    def reply(request):
        frames = [{"choices": [{"delta": {"content": text}}]},
                  {"choices": [], "usage": {"prompt_tokens": 120, "completion_tokens": 0 if not text else 9}}]
        return httpx.Response(200, text="".join(f"data: {json.dumps(f)}\n\n" for f in frames) + "data: [DONE]\n\n")

    provider = OpenAICompatLLMProvider(**_http_args(reply))
    result = _ask(env, provider, ExplainKBSearchResult([_HIT]))
    assert result.status == ("done" if text else "failed")
    assert len(env.usage) == 1
    assert (env.usage[0]["input_tokens"], env.usage[0]["output_tokens"]) == (120, 9 if text else 0)


def test_r1_m04_heartbeats_do_not_extend_followup_idle(env):
    closed, sent = [], []

    class Comments(httpx.AsyncByteStream):
        async def __aiter__(self):
            for _ in range(32):
                await asyncio.sleep(.01)
                yield b": ping\n\n"

        async def aclose(self):
            closed.append(True)

    def respond(request):
        sent.append(True)
        return httpx.Response(200, stream=Comments())

    env.explain_service.set_explain_timeout_ms(60)
    result = _ask(env, OpenAICompatLLMProvider(**_http_args(respond)), ExplainKBSearchResult([_HIT]))
    assert sent == closed == [True] and result.status == "failed"
    assert [p["code"] for kind, p in env.events if kind == "error"] == [ErrorCode.PROVIDER_TIMEOUT.value]
    assert not env.usage


@pytest.mark.parametrize("frame", [
    "not-json", '{"choices": "invalid"}',
    '{"choices":[{"delta":{"refusal":"PRIVATE"}}]}',
    '{"choices":[{"finish_reason":"content_filter","delta":{}}]}',
])
def test_r1_b01_invalid_sse_is_not_an_empty_retry(frame):
    def reply(request):
        return httpx.Response(200, text=f"data: {frame}\n\ndata: [DONE]\n\n")

    async def run():
        provider = OpenAICompatLLMProvider(**_http_args(reply)).for_checked_stream()
        async for _ in provider.stream_chat([{"role": "user", "content": "检测"}]):
            pytest.fail("invalid SSE response must not produce text")

    with pytest.raises(AppError) as caught:
        asyncio.run(run())
    assert caught.value.details == {"reason": "invalid_frame"}
    assert "PRIVATE" not in str(caught.value)


@pytest.mark.parametrize("frame", [
    '{"choices":[{"delta":{},"finish_reason":"error"}]}',
    '{"choices":[{"delta":{},"finish_reason":"sensitive"}]}',
    '{"choices":[{"delta":{},"finish_reason":"function_call"}]}',
    '{"choices":[{"delta":{},"finish_reason":"PRIVATE_UNKNOWN"}]}',
    '{"choices":[{"delta":{},"finish_reason":false}]}',
    '{"choices":[{"delta":[]}]}',
    '{"choices":[{"delta":false,"message":{"content":""}}]}',
    '{"choices":[{"delta":{"content":[]}}]}',
    '{"choices":[{"delta":{"function_call":{"name":"PRIVATE_TOOL"}}}]}',
    '{"choices":[{"delta":{"role":"tool"}}]}',
    '{"choices":[{"delta":{},"error":{"code":"authentication_failed","message":"PRIVATE_AUTH"}}]}',
    '{"choices":[{"delta":{"error":"PRIVATE_AUTH"}}]}',
    '{"choices":[{"delta":{}},{"delta":{"refusal":"PRIVATE_REFUSAL"}}]}',
    '{"choices":[{"delta":{"content":"PRIVATE_TEXT"}},null]}',
    '{"choices":[{}]}',
    '{"choices":[{"message":{}}]}',
    '{"object":"error","choices":[{"delta":{}}]}',
    '{"choices":[],"usage":{"prompt_tokens":"PRIVATE_INVALID"}}',
    '{"choices":[],"usage":{"prompt_tokens":120,"error":"PRIVATE_AUTH"}}',
    '{"choices":[],"code":"PRIVATE_ERROR","message":"PRIVATE_BODY"}',
    '{"choices":[{"delta":{},"finish_reason":"error","finish_reason":"stop"}]}',
    'event: error\n\ndata: {"choices":[{"delta":{}}]}',
    'event: PRIVATE_ERROR',
    'error: PRIVATE_BODY',
    'data: {"choices":[{"delta":{"content":"<<<TALK>>>部分内容"}}]}\n\nevent: error',
])
def test_r1_b01_checked_errors_never_deliver_to_backup(env, monkeypatch, caplog, frame):
    calls = []

    def reply(request):
        calls.append(request.url.host)
        line = "data: " + frame if frame.startswith("{") else frame
        return httpx.Response(200, text=f"{line}\n\ndata: [DONE]\n\n")

    primary = OpenAICompatLLMProvider(**_http_args(reply))
    result, backup = _explain_with_backup(env, monkeypatch, primary)
    assert calls == ["fixture.invalid"] and not backup.sent
    assert result.status == "failed"
    assert "PRIVATE_" not in caplog.text + repr((result, env.events, env.usage))


@pytest.mark.parametrize("frames", [
    "",
    'data: {"choices":[{"delta":{"role":"assistant","content":null},"finish_reason":null}]}\n\n'
    'data: {"choices":[{"delta":{},"finish_reason":"stop"}]}\n\n',
    'data: {"choices":[],"usage":{"prompt_tokens":120,"completion_tokens":0}}\n\n',
    'data: {"choices":[{"delta":{"content":"<<<TALK>>>一半"},"finish_reason":"length"}]}\n\n',
])
def test_r1_b01_checked_valid_empty_or_truncated_retries_once(env, monkeypatch, frames):
    sent = []

    def reply(request):
        sent.append(json.loads(request.content)["messages"])
        return httpx.Response(200, text=frames + "data: [DONE]\n\n")

    result, backup = _explain_with_backup(env, monkeypatch, OpenAICompatLLMProvider(**_http_args(reply)))
    assert len(sent) == 1 and sent == backup.sent
    assert result.status == "done" and result.explanation.used_fallback


@pytest.mark.parametrize("body", [
    'id: 1\nevent: message\ndata: {"id":"r1","object":"chat.completion.chunk","created":1750000000,'
    '"provider":"fixture","model":"offline","system_fingerprint":"fp1","service_tier":"default",'
    '"usage":null,"choices":[{"index":0,"delta":{"role":"assistant","content":null,'
    '"reasoning_content":"不回显推理"},"logprobs":null,"finish_reason":null}]}\n\n'
    'data: {"choices":[{"index":0,"delta":{"content":"正常"},"finish_reason":null}]}\n\n'
    'data: {"choices":[{"delta":{},"finish_reason":"stop"}]}\n\n'
    'data: {"choices":[],"usage":{"prompt_tokens":10}}\n\ndata: [DONE]\n\n',
    '{"object":"chat.completion","choices":[{"message":{"role":"assistant","content":"正常"},'
    '"finish_reason":"stop"}],"usage":{"prompt_tokens":10}}',
])
def test_r1_b01_checked_valid_content_and_usage(body):
    def reply(request):
        return httpx.Response(200, text=body)

    async def run():
        provider = OpenAICompatLLMProvider(**_http_args(reply)).for_checked_stream()
        assert [x async for x in provider.stream_chat([{"role": "user", "content": "检测"}])] == ["正常"]
        assert provider.checked_usage == {"prompt_tokens": 10}

    asyncio.run(run())


@pytest.mark.parametrize("body,outcome", [
    ("### 业务逻辑\n核对。\n### 他在说什么\n说明。", "invalid"),
    ("### 他在说什么\n普通会员退款期限30天[#1]。\n### 他在说什么\n说明。", "invalid"),
    ("### 🗣️ 他在说什么\n\n### 🗣 他在说什么\n说明。", "invalid"),
    ("### 你可以问\n\n### 业务逻辑\n核对。", "invalid"),
    ('{"talk":"普通会员退款期限30天[#1]。","talk":"说明。"}', "invalid"),
    ('```json\n{"talk":"说明。","logic":"规则。","lo\\u0067ic":"重复。"}\n```', "invalid"),
    ('{"talk":"说明。","logic":false,"relation":"合成条款RULE[#1]。","questions":"是否？"}', "invalid"),
    ('{"talk":"说明。","logic":null}', "invalid"),
    ('{"talk":"说明。","logic":0}', "invalid"),
    ('{"talk":"说明。","logic":["规则。"]}', "invalid"),
    ('{"talk":"说明。","logic":{"text":"规则。"}}', "invalid"),
    ('{"talk":"说明。","error":"PRIVATE_ERROR"}', "invalid"),
    ('{"talk":"### 他在说什么\n说明。"', "invalid"),
    ('{"talk":"说明。","logic":"规则。","questions":"是否？"}', "missing"),
    ("### 他在说什么\n说明。\n### 业务逻辑\n规则。\n### 你可以问\n是否？", "missing"),
    ('```json\n{"talk":"说明。","logic":"规则。","relation":"普通会员退款期限为7天[#1]。",'
     '"questions":"是否？"}\n```', "complete"),
    ("### 🗣️ 他在说什么\n说明。\n### 🧩 业务逻辑\n规则。\n"
     "### 📚 和以往需求的关系\n普通会员退款期限为7天[#1]。\n### ❓ 你可以问\n是否？", "complete"),
])
def test_r1_b01_legacy_validates_structure_before_missing_sections(env, monkeypatch, caplog, body, outcome):
    sent = []

    def reply(request):
        sent.append(json.loads(request.content)["messages"])
        frames = [
            {"choices": [{"index": 0, "delta": {"content": body[:5]}}]},
            {"choices": [{"index": 0, "delta": {"content": body[5:]}, "finish_reason": "stop"}]},
        ]
        return httpx.Response(200, text="".join(f"data: {json.dumps(f)}\n\n" for f in frames) + "data: [DONE]\n\n")

    result, backup = _explain_with_backup(env, monkeypatch, OpenAICompatLLMProvider(**_http_args(reply)))
    assert len(sent) == 1
    assert backup.sent == (sent if outcome == "missing" else [])
    assert result.status == ("failed" if outcome == "invalid" else "done")
    if outcome == "invalid":
        assert not any(k in ("explain.delta", "explain.done") for k, _ in env.events)
        public = caplog.text + repr((result, env.events, env.usage))
        assert "30天" not in public and "PRIVATE_ERROR" not in public
    else:
        assert result.explanation.used_fallback == (outcome == "missing")
