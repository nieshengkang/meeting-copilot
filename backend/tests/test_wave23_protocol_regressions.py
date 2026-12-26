"""Delivery B01 and H13. In-memory transport, synthetic content and temporary SQLite only."""

from __future__ import annotations

import asyncio
import json

import httpx
import pytest

from app.core.errors import AppError
from app.domain.explain.explainer import ExplainKBSearchResult
from app.domain.v1enh.summary import SummaryUsageTracker, _collect_llm_text, generate_meeting_summary
from app.domain.v1enh.usage import estimate_tokens
from app.providers.openai_compat import OpenAICompatLLMProvider

from .test_wave23_core import _HIT, _ask, _explain_with_backup, _http_args, env as env
from .test_wave23_summary_evidence import MEETING, _doc, _seg


DONE = "data: [DONE]\n\n"
COUNTS = {"prompt_tokens": 120, "completion_tokens": 9}
PROMPT = [{"role": "user", "content": "合成记录"}]


def _frame(**kwargs):
    return f"data: {json.dumps(kwargs)}\n\n"


def _token(text):
    return _frame(choices=[{"index": 0, "delta": {"content": text}}])


def _attempt(env, monkeypatch, body, status=200):
    sent = []

    def respond(request):
        sent.append(json.loads(request.content)["messages"])
        headers = {"Location": "https://fixture.invalid/job/1"} if status == 202 else {}
        return httpx.Response(status, text=body, headers=headers)

    provider = OpenAICompatLLMProvider(**_http_args(respond))
    result, backup = _explain_with_backup(env, monkeypatch, provider)
    assert len(sent) == 1
    if backup.sent:
        assert backup.sent == sent
    return result, backup.sent


@pytest.mark.parametrize("status,body", [
    (202, ""),
    (202, _token("<<<TALK>>>PRIVATE_JOB") + DONE),
    (201, DONE),
    (204, ""),
    (206, DONE),
    (401, DONE),
    (200, ""),
    (200, ": heartbeat\n\n"),
    (200, 'data: [DONE]\ndata: {"error":"wrong"}\n\n'),
    (200, "event: ping\ndata: [DONE]\n\n"),
    (200, "data: [DONE]\nevent: ping\n\n"),
    (200, "event: ping\nevent: message\ndata: [DONE]\n\n"),
    (200, "data: [DONE]\n"),
    (200, "event: ping\n" + _token("<<<TALK>>>PRIVATE_PING") + DONE),
    (200, json.dumps({"usage": COUNTS})),
    (200, '{"choices":[{"delta":{},"finish_reason":"stop"}]}'),
    (200, '{"choices":[{"message":{"content":""},"finish_reason":null}]}'),
])
def test_unconfirmed_result_cannot_send_to_backup(env, monkeypatch, status, body):
    result, sent_again = _attempt(env, monkeypatch, body, status)
    assert not sent_again and result.status == "failed"
    assert not any(kind in {"explain.delta", "explain.done"} for kind, _ in env.events)
    assert "PRIVATE_" not in repr((result, env.events))


@pytest.mark.parametrize("text", [
    '[{"error":"合成错误","reason":"<<<TALK>>>PRIVATE_ERROR"}]',
    '{"error":"合成错误","reason":"<<<TALK>>>PRIVATE_ERROR"}',
    '"<<<TALK>>>PRIVATE_ERROR"',
    '{"talk":"<<<TALK>>>PRIVATE_ERROR"}',
    '```json\n[{"talk":"<<<TALK>>>PRIVATE_ERROR"}]\n```',
    '```json\n{"talk":"PRIVATE_ERROR"}',
    '说明：{"error":"<<<TALK>>>PRIVATE_ERROR"}',
    '错误内容 ### 他在说什么\nPRIVATE_ERROR',
])
@pytest.mark.parametrize("end", ["", DONE])
def test_nested_sections_are_never_a_truncated_explanation(env, monkeypatch, text, end, caplog):
    body = "".join(_token(char) for char in text) + end
    result, sent_again = _attempt(env, monkeypatch, body)
    assert result.status == "failed" and not sent_again
    assert not any(kind in {"explain.delta", "explain.done"} for kind, _ in env.events)
    assert "PRIVATE_" not in caplog.text + repr((result, env.events, env.usage))


@pytest.mark.parametrize("body", [
    DONE,
    _token("<<<TALK>>>合成内容"),
    _token("<<<TALK>>>缺少后续分区") + DONE,
    '{"choices":[{"message":{"content":""},"finish_reason":"stop"}]}',
])
def test_confirmed_empty_or_recognizable_interruption_allows_one_retry(env, monkeypatch, body):
    result, sent_again = _attempt(env, monkeypatch, body)
    assert result.status == "done" and result.explanation.used_fallback and len(sent_again) == 1


def test_complete_multiline_event_and_inert_heartbeat(env, monkeypatch):
    body = ('event: ping\ndata: {}\n\nevent: message\nid: 1\n'
            'data: {"choices": [],\ndata: "usage":{"prompt_tokens":120}}\n\n' + DONE)
    result, sent_again = _attempt(env, monkeypatch, body)
    assert result.status == "done" and len(sent_again) == 1
    assert env.usage[0]["input_tokens"] == 120


@pytest.mark.parametrize("invalid", [
    {"error": {"message": "PRIVATE_ERROR"}, "choices": []},
    {"choices": [{"delta": {"content": "PRIVATE_REFUSED"}, "finish_reason": "content_filter"}]},
])
def test_rejected_frame_preserves_valid_cumulative_counters(env, monkeypatch, invalid):
    body = _frame(choices=[], usage={"prompt_tokens": 120}) + _frame(usage=COUNTS, **invalid) + DONE
    result, sent_again = _attempt(env, monkeypatch, body)
    assert result.status == "failed" and not sent_again
    assert [(u["input_tokens"], u["output_tokens"]) for u in env.usage] == [(120, 9)]
    assert "PRIVATE_" not in repr((result, env.events, env.usage))


@pytest.mark.parametrize("body,expected", [
    (_frame(usage={"prompt_tokens": 120, "completion_tokens": 10})
     + _frame(error={}, usage={"prompt_tokens": 0, "completion_tokens": 0}), (120, 10)),
    (_frame(usage={"prompt_tokens": 120, "completion_tokens": None}, error={}), (120, 0)),
    ("event: error\n" + _frame(usage=COUNTS, error={}), (120, 9)),
    (_frame(usage=COUNTS) + _frame(usage={"prompt_tokens": 0, "completion_tokens": 10},
                                   choices=[{"delta": {"content": "<<<TALK>>>PRIVATE"}}]), (120, 10)),
])
def test_invalid_event_cannot_erase_confirmed_usage_or_release_text(env, monkeypatch, body, expected):
    result, sent_again = _attempt(env, monkeypatch, body + DONE)
    assert not sent_again and result.status == "failed"
    assert not any(kind == "explain.delta" for kind, _ in env.events)
    assert [(u["input_tokens"], u["output_tokens"]) for u in env.usage] == [expected]


def test_error_usage_on_ask_has_no_answer_or_replay(env):
    sent = []

    def respond(request):
        sent.append(request.url.host)
        return httpx.Response(200, text=_frame(error={"message": "PRIVATE"}, usage=COUNTS) + DONE)

    qa = _ask(env, OpenAICompatLLMProvider(**_http_args(respond)), ExplainKBSearchResult([_HIT]))
    assert sent == ["fixture.invalid"] and qa.status == "failed" and not qa.answer_md
    assert [(u["input_tokens"], u["output_tokens"]) for u in env.usage] == [(120, 9)]


def test_primary_and_backup_settle_once_each(env, monkeypatch):
    body = _frame(choices=[], usage={"prompt_tokens": 120, "total_tokens": 129}) + DONE
    result, sent_again = _attempt(env, monkeypatch, body)
    assert result.status == "done" and sent_again
    assert [u["provider"] for u in env.usage] == ["ollama", "local-fixture"]
    assert (env.usage[0]["input_tokens"], env.usage[0]["output_tokens"]) == (120, 0)
    assert env.usage[1]["input_tokens"] > 0 and env.usage[1]["output_tokens"] > 0


def _checked(body):
    def respond(request):
        return httpx.Response(200, text=body)

    return OpenAICompatLLMProvider(**_http_args(respond)).for_checked_stream()


@pytest.mark.parametrize("counts,expected", [
    ({"prompt_tokens": 120, "completion_tokens": 0}, (120, 0)),
    ({"prompt_tokens": 120, "total_tokens": 129}, (120, 0)),
    ({"completion_tokens": 9}, (estimate_tokens("合成记录"), 9)),
    (COUNTS, (120, 9)),
])
@pytest.mark.parametrize("end", ["done", "eof", "error"])
def test_one_summary_attempt_settles_known_consumption_even_without_text(counts, expected, end):
    error = {"error": {"message": "PRIVATE_ERROR"}} if end == "error" else {}
    provider = _checked(_frame(choices=[], usage=counts, **error) + ("" if end == "eof" else DONE))
    tracker = SummaryUsageTracker()
    operation = _collect_llm_text(provider, PROMPT, usage_tracker=tracker)
    if end == "done":
        assert asyncio.run(operation) == ("", *expected)
    else:
        with pytest.raises(AppError):
            asyncio.run(operation)
    assert tracker.consumed_any and (tracker.input_tokens, tracker.output_tokens) == expected


@pytest.mark.parametrize("usage", [{"prompt_tokens": False}, {"completion_tokens": -1}, "PRIVATE"])
def test_invalid_usage_does_not_create_a_charge(usage):
    provider = _checked(_frame(choices=[], usage=usage, error={"message": "PRIVATE"}) + DONE)
    tracker = SummaryUsageTracker()
    with pytest.raises(AppError):
        asyncio.run(_collect_llm_text(provider, PROMPT, usage_tracker=tracker))
    assert not tracker.consumed_any and provider.checked_usage == {}


@pytest.mark.parametrize("reduce_failure", [True, False])
def test_map_reduce_uses_one_counter_snapshot_per_stage(reduce_failure):
    attempts = []

    def respond(request):
        is_map = "发言记录：" in json.loads(request.content)["messages"][-1]["content"]
        attempts.append(is_map)
        if is_map:
            body = _token("阶段摘要") + _frame(choices=[], usage=COUNTS) + DONE
        elif reduce_failure:
            body = _frame(error={"message": "PRIVATE"}, usage={"prompt_tokens": 150})
        else:
            body = _token(_doc()) + _frame(choices=[], usage={"prompt_tokens": 150}) + DONE
        return httpx.Response(200, text=body)

    provider = OpenAICompatLLMProvider(**_http_args(respond)).for_checked_stream()
    tracker = SummaryUsageTracker()
    operation = generate_meeting_summary(
        meeting=MEETING, utterances=[], segments=[_seg(1), _seg(2)], qas=[],
        llm_provider=provider, usage_tracker=tracker, map_reduce_threshold=100,
    )
    if reduce_failure:
        with pytest.raises(AppError):
            asyncio.run(operation)
    else:
        result = asyncio.run(operation)
        assert (result.input_tokens, result.output_tokens) == (tracker.input_tokens, tracker.output_tokens)
    assert attempts == [True, True, False]
    assert tracker.input_tokens == 390
    assert tracker.output_tokens == 18 + (0 if reduce_failure else estimate_tokens(_doc()))
