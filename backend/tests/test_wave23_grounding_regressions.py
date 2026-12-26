"""Delivery B03/H03. All documents, meetings and model streams are synthetic."""

from __future__ import annotations

import asyncio
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from app.domain.explain.asker import stream_generate_ask_answer
from app.domain.explain.evidence import CITATION_UNVERIFIED_NOTE, CONFLICT_NOTE
from app.domain.explain.explainer import ExplainKBSearchResult
from .test_wave23_evidence import _Stream, _hit


HEADER = "|类型|订单金额|退款期限|\n|---|---|---|\n"
LOW = "|普通会员|100元|7天|"
HIGH = "|普通会员|200元|30天|"
QUESTION = "普通会员订单金额200元的退款期限是多少？"
PARTIAL = "普通会员退款期限7天[#1]。"
COMPLETE = "普通会员，订单金额为200元，退款期限为30天[#1]。"


def checked(hits, reply, question="普通会员退款期限？"):
    deltas = []

    async def record(delta, _):
        deltas.append(delta)

    answer = asyncio.run(stream_generate_ask_answer(
        question=question, selected_text=None, segment_text=None, meeting_title="合成评审",
        prior_segments=[], kb_result=ExplainKBSearchResult(hits=hits),
        llm_provider=_Stream(list(reply)), on_delta=record,
    ))
    assert "".join(deltas) == answer.answer_md
    return answer


@pytest.mark.parametrize("rows", [[LOW, HIGH], [HIGH, LOW]])
@pytest.mark.parametrize("amount,days", [(100, 7), (200, 30)])
def test_row_identity_survives_reordering_and_query_selection(rows, amount, days):
    hits = [_hit(HEADER + "\n".join(rows))]
    question = QUESTION.replace("200", str(amount))
    correct = f"普通会员，订单金额为{amount}元，退款期限为{days}天[#1]。"
    other = "普通会员，订单金额为100元，退款期限为7天[#1]。" if amount == 200 else COMPLETE
    for claim in [PARTIAL, PARTIAL.replace("7", "30"), other,
                  correct.replace(f"{days}天", "99天"), HEADER + (LOW if amount == 200 else HIGH) + " [#1]"]:
        answer = checked(hits, claim, question)
        assert not answer.verified_indices and answer.answer_md == CITATION_UNVERIFIED_NOTE
    for claim in [correct, HEADER + (HIGH if amount == 200 else LOW) + " [#1]"]:
        answer = checked(hits, claim, question)
        assert answer.verified_indices == (1,) and answer.answer_md == claim


@pytest.mark.parametrize("value", ["100元", "1000元", ""])
def test_single_visible_row_does_not_establish_an_unconditional_policy(value):
    table = HEADER + LOW.replace("100元", value)
    for claim in [PARTIAL, table + " [#1]"]:
        assert not checked([_hit(table)], claim, QUESTION).verified_indices


def test_condition_columns_are_not_independent_measures():
    for column, cell in [("客单价", "120元"), ("购买数量", "1件"), ("年龄", "25岁"), ("下单天数", "5天")]:
        body = HEADER.replace("订单金额", column) + LOW.replace("100元", cell)
        assert not checked([_hit(body)], PARTIAL).verified_indices
    independent = HEADER.replace("订单金额", "换货期限") + LOW.replace("100元", "10天")
    assert checked([_hit(independent)], PARTIAL).verified_indices == (1,)
    duplicate = independent + "\n" + HIGH.replace("200元", "20天")
    assert not checked([_hit(duplicate)], PARTIAL).verified_indices


@pytest.mark.parametrize("qualifier", [
    "不含节假日", "节假日除外", "法定假日不计入", "如遇节假日顺延", "不包括休息日",
    "2027年1月1日起生效", "截至2026年12月31日为止", "适用条件：仅限首单",
    "仅首单享受", "此规则限首单", "节假日不纳入计算", "周末不计天数",
])
@pytest.mark.parametrize("prefix", [False, True])
def test_adjacent_date_and_exception_are_part_of_the_same_quote(qualifier, prefix):
    parts = ["普通会员退款期限7天", qualifier]
    if prefix:
        parts.reverse()
    source = _hit("。\n".join(parts) + "。")
    answer = checked([source], PARTIAL)
    assert answer.answer_md == CITATION_UNVERIFIED_NOTE and not answer.verified_indices
    full = "，".join(parts) + "[#1]。"
    assert checked([source], full).answer_md == full


@pytest.mark.parametrize("change", [
    "已调整为", "调整至", "改为", "已经更改成", "现已变更为", "已更新到", "延长至", "由7天调整为",
    "已变为", "已延至", "统一调整为", "由7天变为", "现已统一变为", "增至", "增加到",
])
def test_change_verb_does_not_define_a_new_metric_or_create_proof(change):
    old = _hit("普通会员退款期限7天。")
    changed = "普通会员退款期限" + change + "30天"
    new = replace(_hit(changed + "。", 2), version="V3.0")
    for reply in [PARTIAL, changed + "[#2]。"]:
        answer = checked([old, new], reply)
        assert not answer.verified_indices and CONFLICT_NOTE in answer.answer_md
        assert "天" not in answer.answer_md
    both = checked([old, new], PARTIAL + changed + "[#2]。")
    assert both.verified_indices == (1, 2) and CONFLICT_NOTE in both.answer_md
    for control in [changed.replace("30天", "7天"), changed.replace("普通会员", "企业会员")]:
        assert checked([old, replace(new, content=control + "。")], PARTIAL).answer_md == PARTIAL
    assert not checked([new], "普通会员退款期限30天[#1]。").verified_indices


@pytest.mark.parametrize("low,high", [
    ("≤100元", ">100元"), ("0-100元", "101-200元"), ("100元以内", "200元及以上"),
    ("0元至100元", "101元至200元"), ("小于100元", "大于100元"),
])
@pytest.mark.parametrize("question", [QUESTION, QUESTION.replace("200", "二百")])
def test_order_bands_select_only_the_matching_complete_row(low, high, question):
    source = HEADER + LOW.replace("100元", low) + "\n" + HIGH.replace("200元", high)
    wrong = f"普通会员，订单金额为{low}，退款期限为7天[#1]。"
    right = f"普通会员，订单金额为{high}，退款期限为30天[#1]。"
    assert not checked([_hit(source)], wrong, question).verified_indices
    assert checked([_hit(source)], right, question).answer_md == right


@pytest.mark.parametrize("question", [
    "普通会员订单金额二百元的退款期限是多少？", "企业会员订单金额100元退款期限是多少？",
    "企业会员订单金额一百元的退款期限是多少？", "非普通会员订单金额100元的退款期限是多少？",
])
def test_single_row_is_not_a_fallback_for_unmatched_audiences_or_values(question):
    answer = checked([_hit(HEADER + LOW)], "普通会员，订单金额为100元，退款期限为7天[#1]。", question)
    assert answer.answer_md == CITATION_UNVERIFIED_NOTE and not answer.verified_indices


@pytest.mark.parametrize("condition", ["特殊档", "未指定", "约100元", "100元到", "待核对"])
def test_opaque_amount_is_not_an_eligible_answer(condition):
    source = HEADER + LOW.replace("100元", condition)
    answer = checked([_hit(source)], source + " [#1]", QUESTION)
    assert not answer.verified_indices


def test_different_numeric_subject_or_order_condition_does_not_signal_version_conflict():
    for before, after in [
        ("产品101的退款期限7天", "产品102的退款期限已调整为30天"),
        ("普通会员订单金额100元的退款期限7天", "普通会员订单金额200元的退款期限改为30天"),
    ]:
        hits = [_hit(before + "。"), replace(_hit(after + "。", 2), version="V3.0")]
        reply = before + "[#1]。"
        assert checked(hits, reply).answer_md == reply


def test_checked_outcome_matches_events_sqlite_get_and_restart(app_factory, auth_headers):
    base = "/api/v1/meetings/m"
    saved = {}

    def read_back(client):
        response = client.get(base + "/qas", headers=auth_headers)
        assert response.status_code == 200
        items = response.json()["items"]
        assert {r["ask_id"]: r["answer_md"] for r in items} == saved
        assert all(r["status"] == "done" and "citation_policy" not in r for r in items)

    with TestClient(app_factory()) as client:
        state = client.app.state
        state.meeting_repo.create_meeting(
            meeting_id="m", title="合成", kb_ids=["default"], source_mode="live",
        )
        document = "# 退款\n\n" + HEADER + LOW + "\n" + HIGH
        upload = client.post(
            "/api/v1/kbs/default/documents/upload", headers=auth_headers,
            files={"file": ("退款.md", document.encode(), "text/markdown")},
        )
        assert upload.status_code in (200, 201), upload.text
        events = []

        async def capture(kind, item):
            events.append((kind, item))

        state.explain_service.set_event_sink(capture)
        for reply, expected in [(PARTIAL, CITATION_UNVERIFIED_NOTE), (COMPLETE, COMPLETE)]:
            events.clear()
            provider = _Stream(list(reply))
            state.provider_registry.resolve_llm = lambda *a, **kw: provider
            resp = client.post(base + "/ask", headers=auth_headers, json={"question": QUESTION})
            assert resp.status_code == 202
            client.portal.call(state.explain_service.wait_all_tasks)
            assert len(provider.requests) == 1
            assert all(v in provider.requests[0][-1]["content"] for v in ["100元", "200元"])
            ask_id = resp.json()["ask_id"]
            row = state.explain_repo.get_qa(ask_id)
            assert row.answer_md == expected and row.status == "done"
            assert bool(state.explain_service.verified_sources.resolve(row)) == (reply == COMPLETE)
            assert [kind for kind, _ in events] == ["ask.delta", "ask.done"]
            assert events[0][1]["delta"] == events[1][1]["answer_md"] == expected
            assert all(p["citation_policy"] == "checked_v1" for _, p in events)
            saved[ask_id] = expected
        read_back(client)
    with TestClient(app_factory()) as restarted:
        read_back(restarted)
        for ask_id in saved:
            state = restarted.app.state
            assert not state.explain_service.verified_sources.resolve(state.explain_repo.get_qa(ask_id))
