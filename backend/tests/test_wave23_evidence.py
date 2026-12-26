"""Wave 23 T2–T4. Offline, deterministic streams only. No provider or device access."""

from __future__ import annotations

import asyncio
import json
from dataclasses import replace
from types import SimpleNamespace

import pytest

from app.core.errors import AppError
from app.domain.explain.asker import stream_generate_ask_answer
from app.domain.explain.evidence import (
    CITATION_UNVERIFIED_NOTE,
    build_prompt_evidence,
    validate_citation_references,
)
from app.domain.explain.explainer import (
    ExplainKBHit,
    ExplainKBSearchResult,
    IncrementalSectionSplitter,
    build_citations,
    build_rolling_context,
    stream_generate_explanation,
)
from app.providers.mock import MockLLMProvider


def _hit(content: str, index: int = 1) -> ExplainKBHit:
    return ExplainKBHit(
        chunk_id=f"c{index}", doc_id=f"d{index}", kb_id="k1", doc_name="规则.md",
        version="V2.0", heading_path="条款", content=content, score=0.9,
    )


class _Stream:
    """A script taking the ordinary streaming path, not a real cloud connection."""
    is_mock = False
    model_name = "script"
    provider_name = "offline"

    def __init__(self, chunks):
        self.chunks = chunks
        self.requests = []

    async def stream_chat(self, messages, **kwargs):
        self.requests.append(messages)
        for chunk in self.chunks:
            if isinstance(chunk, Exception):
                raise chunk
            yield chunk


def _ask(llm, hits, cb=None, **kwargs):
    return stream_generate_ask_answer(
        question="普通会员退款期限", selected_text=None, segment_text=None, meeting_title="评审",
        prior_segments=[], kb_result=ExplainKBSearchResult(hits=hits),
        llm_provider=llm, on_delta=cb, **kwargs,
    )


def _explain(llm, hits, cb=None, **kwargs):
    return stream_generate_explanation(
        raw_text="普通会员退款期限", speaker_name="对方", meeting_title="评审", prior_segments=[],
        kb_result=ExplainKBSearchResult(hits=hits), verbosity="standard",
        llm_provider=llm, on_delta=cb, **kwargs,
    )


# Fixed pairs use the same source for each positive and negative. The negative
# should not expose even a prefix of its assertion or retain a plausible marker.
_PAIRS = [
    (["普通会员退款期限7天，VIP会员退款期限30天。"], "普通会员退款期限7天[#1]。", "普通会员退款期限30天[#1]。", (1,)),
    (["退款期限7天，定制商品除外。"], "退款期限7天，定制商品除外[#1]。", "退款期限7天[#1]。", (1,)),
    (["金额低于100元无需审批。"], "金额<100元无需审批[#1]。", "金额≤100元无需审批[#1]。", (1,)),
    (["返现比例为1.5%。"], "返现比例为1.5%[#1]。", "返现比例为15%[#1]。", (1,)),
    (["冻结时间为7小时。"], "冻结时间为7小时[#1]。", "冻结时间为7天[#1]。", (1,)),
    (["政策自2026-12-01生效。"], "政策自2026-12-01生效[#1]。", "政策自2026-12-10生效[#1]。", (1,)),
    (["特价商品不支持换货。"], "特价商品不支持换货[#1]。", "特价商品支持换货[#1]。", (1,)),
    (["仅限本人办理。"], "V2.0：仅限本人办理[#1]。", "V1.0：仅限本人办理[#1]。", (1,)),
    (["|类型|退款期限|换货期限|\n|---|---|---|\n|普通会员|7天|30天|"], "普通会员退款期限7天[#1]。", "普通会员退款期限30天[#1]。", (1,)),
    (["运费到付。", "发票按月寄送。"], "发票按月寄送[#2]。", "发票按月寄送。", (2,)),
    (["退款期限7天。", "发票保留30天。"], "退款期限7天并发票保留30天[#1][#2]。", "退款期限30天并发票保留7天[#1][#2]。", (1, 2)),
    (["普通会员退款期限7天。" + "仅限本人办理。" * 180 + "发票保留60天。"], "普通会员退款期限7天[#1]。", "发票保留60天[#1]。", (1,)),
]


@pytest.mark.parametrize(
    "number", range(1, 25), ids=[f"W23F{i:02d}" for i in range(1, 25)],
)
def test_checked_fact_pair(number: int) -> None:
    source, good, bad, refs = _PAIRS[(number - 1) // 2]
    hits = [_hit(body, idx) for idx, body in enumerate(source, 1)]
    raw = good if number % 2 else bad
    expected = good if number % 2 else CITATION_UNVERIFIED_NOTE
    expected_refs = refs if number % 2 else ()
    seen: list[str] = []

    async def record(delta, is_mock):
        seen.append(delta)

    async def relation(section, delta, is_mock):
        if section == "relation":
            seen.append(delta)

    llm = _Stream(list(raw))
    answer = asyncio.run(_ask(llm, hits, record))
    assert len(llm.requests) == 1
    assert answer.answer_md == expected == "".join(seen)
    assert answer.verified_indices == expected_refs
    assert len(answer.citations) == len(hits)
    assert answer.usage_input_chars == sum(len(m["content"]) for m in llm.requests[0])
    assert answer.usage_output_chars == len(raw)
    if number in (23, 24):
        assert "60天" not in answer.prompt_kb_block
    seen.clear()
    output = f"<<<TALK>>>话<<<LOGIC>>>理<<<RELATION>>>{raw}<<<QUESTIONS>>>问"
    llm = _Stream(list(output))
    explanation = asyncio.run(_explain(llm, hits, relation))
    assert len(llm.requests) == 1 and explanation.usage_output_chars == len(output)
    assert explanation.sections.relation == expected == "".join(seen)
    assert explanation.verified_indices == expected_refs


def test_W23D01_number_and_marker_split_everywhere() -> None:
    text = "每笔手续费1.25元[#1]。"
    for split in range(1, len(text)):
        parts = []

        async def record(delta, is_mock):
            parts.append(delta)

        result = asyncio.run(_ask(_Stream([text[:split], text[split:]]), [_hit("每笔手续费1.25元。")], record))
        assert parts == [text] and result.answer_md == text


def test_W23D02_standalone_attribution_and_invalid_tail() -> None:
    good = "退款期限7天。\n见 [#1]"
    bad = "退款期限30天。\n见 [#1]"
    for raw in (good, bad):
        llm = _Stream(list(raw))
        result = asyncio.run(_ask(llm, [_hit("退款期限7天。")]))
        assert result.answer_md.strip() == (good if raw == good else CITATION_UNVERIFIED_NOTE)


def test_W23D03_single_overflow_suppressed_until_boundary() -> None:
    raw = ("未经核验" * 2000) + "退款期限7天[#1]。退款期限7天[#1]。"
    parts = []

    async def record(delta, is_mock):
        parts.append(delta)

    result = asyncio.run(_ask(_Stream(list(raw)), [_hit("退款期限7天。")], record))
    assert parts == [CITATION_UNVERIFIED_NOTE, "退款期限7天[#1]。"]
    assert result.answer_md == "".join(parts)


def test_W23D04_early_verified_fact_without_leaking_the_next() -> None:
    first = "退款期限7天[#1]。"
    for explain in (True, False):
        parts = []

        class Barrier(_Stream):
            async def stream_chat(self, messages, **kwargs):
                if explain:
                    yield "<<<TALK>>>先发"
                    assert parts.pop() == "先发"
                    yield "<<<LOGIC>>>规则<<<RELATION>>>"
                yield first
                assert parts == [first]
                yield "需财务总监审批 [#"
                assert parts == [first]
                yield "1]。"
                if explain:
                    yield "<<<QUESTIONS>>>还要确认什么？"

        async def record(delta, is_mock):
            parts.append(delta)

        async def section(key, delta, is_mock):
            if key in ("talk", "relation"):
                parts.append(delta)

        hits = [_hit("退款期限7天。")]
        if explain:
            asyncio.run(_explain(Barrier([]), hits, section))
        else:
            asyncio.run(_ask(Barrier([]), hits, record))
        assert parts == [first, CITATION_UNVERIFIED_NOTE]


@pytest.mark.parametrize("legacy", ["json", "markdown"])
def test_legacy_relation_never_bypasses_guard(legacy: str) -> None:
    content = "退款需店长审批[#1]。"
    output = (
        json.dumps(dict(talk="话", logic="理", relation=content, questions="问")) if legacy == "json"
        else f"### 他在说什么\n话\n### 业务逻辑\n理\n### 和以往需求的关系\n{content}\n### 你可以问\n问"
    )
    pieces = []

    async def record(key, delta, is_mock):
        pieces.append(delta)

    result = asyncio.run(_explain(_Stream(list(output)), [_hit("退款期限7天。")], record))
    assert "店长" not in "".join(pieces)
    assert result.sections.relation == CITATION_UNVERIFIED_NOTE


@pytest.mark.parametrize("method", [_ask, _explain])
def test_account_for_partial_output_once(method) -> None:
    llm = _Stream(["部分输出", RuntimeError("closed")])
    usage = []
    with pytest.raises(RuntimeError):
        asyncio.run(method(llm, [_hit("退款期限7天。")], on_usage_chars=lambda a, b: usage.append((a, b))))
    assert usage == [(sum(len(m["content"]) for m in llm.requests[0]), len("部分输出"))]


def test_context_prefers_latest_complete_sentences_and_does_not_reread_ids() -> None:
    last = "刚刚决定上线前需要法务签字。"
    lines = [SimpleNamespace(speaker_name="甲", raw_text="早段" * 300)] * 11
    lines.append(SimpleNamespace(speaker_name="乙", raw_text=("旧句。" * 599) + last))
    value = build_rolling_context(lines)
    assert len(value) <= 600 and value.endswith(last)
    assert "早段" not in value
    assert value.startswith("[乙] 旧句。")
    for total in (600, 601):
        raw = "长" * (total - len("[乙] ") - 1) + "尾"
        value = build_rolling_context([SimpleNamespace(speaker_name="乙", raw_text=raw)])
        assert len(value) <= 600 and value.endswith("尾")
        assert ("前文截断" in value) == (total > 600)


def test_snippet_cannot_supply_window_evidence_or_invent_missing_source() -> None:
    hits = [_hit("退款期限7天。")]
    cites = [replace(build_citations(hits)[0], snippet="需店长审批。")]
    _, windows = build_prompt_evidence(hits, cites, query="退款")
    for sources in (windows, (), None):
        result = validate_citation_references("需店长审批[#1]。", cites, source_texts=sources)
        assert result.text == CITATION_UNVERIFIED_NOTE
        assert result.verified_indices == ()


def test_explicit_mock_only_quotes_verified_text() -> None:
    mock = MockLLMProvider(model="offline")
    hits = [_hit("退款期限7天。")]
    for result in (asyncio.run(_ask(mock, hits)), asyncio.run(_explain(mock, hits))):
        assert result.verified_indices == (1,) and result.is_mock


@pytest.mark.parametrize(
    "source,output", [
        ("退款期限7天。", "V1：退款期限7天[#1]。"),
        ("VIP规则：退款期限7天。", "退款期限7天[#1]。"),
        ("普通会员退款期限7天，仅适用未拆封商品。", "普通会员退款期限7天[#1]。"),
        ("普通会员退款期限7天？", "普通会员退款期限7天[#1]。"),
        ("退款期限7天。", "退款期限7天，需总监批准？[#1]。"),
        ("退款期限7天。", "退款期限7天[#1]需总监审批。"),
        ("仅限管理员退款。", "管理员退款[#1]。"),
        ("1.5%手续费。", "5%手续费[#1]。"),
        ("-100元抵扣。", "100元抵扣[#1]。"),
        ("严禁【普通会员退款期限为30天】，该提案已否决。", "【普通会员退款期限为30天】[#1]。"),
        ("废止【规则：满100元≤限额】。", "【规则：满100元≤限额】[#1]。"),
        ("|等级|换货期限|\n|---|---|\n|VIP|30天|", "VIP30天[#1]。"),
        ("|等级|期限|例外|\n|---|---|---|\n|VIP|7天|促销订单|", "VIP期限7天[#1]。"),
    ],
)
def test_no_claim_by_substring_or_omitted_condition(source: str, output: str) -> None:
    original = replace(_hit(source), version="V10")
    answer = asyncio.run(_ask(_Stream(list(output)), [original]))
    assert not answer.verified_indices and "[#1]" not in answer.answer_md
    assert CITATION_UNVERIFIED_NOTE in answer.answer_md


def test_inline_references_cannot_exchange_sources() -> None:
    hits = [_hit("普通会员7天。"), _hit("VIP会员30天。", 2)]
    good = "普通会员7天[#1]，VIP会员30天[#2]。"
    bad = "普通会员7天[#2]，VIP会员30天[#1]。"
    assert asyncio.run(_ask(_Stream([good]), hits)).answer_md == good
    assert asyncio.run(_ask(_Stream([bad]), hits)).answer_md == CITATION_UNVERIFIED_NOTE


def test_table_subject_required_except_for_explicit_row_numbers() -> None:
    named = "|等级|触发条件|处理动作|\n|---|---|---|\n|VIP|满100元|免审批|\n|普通|满100元|需审批|"
    numbered = "|序号|触发条件|处理动作|\n|---|---|---|\n|1|满100元|免审批|"
    for body, claim, ok in [
        (named, "当满100元时免审批", False),
        (named, "普通：当满100元时免审批", False),
        (named, "VIP：当满100元时免审批", True),
        (named, "普通：当满100元时需审批", True),
        (numbered, "当满100元时免审批", True),
    ]:
        raw = f"{claim}[#1]。"
        actual = asyncio.run(_ask(_Stream(list(raw)), [_hit(body)]))
        assert actual.answer_md == (raw if ok else CITATION_UNVERIFIED_NOTE)
        assert actual.verified_indices == ((1,) if ok else ())


def test_conflicting_versions_are_never_chosen_silently() -> None:
    hits = [replace(_hit("退款期限7天。"), version="V1.0"), _hit("退款期限30天。", 2)]
    first = "V1.0：退款期限7天[#1]。"
    second = "V2.0：退款期限30天[#2]。"
    for raw in (first, second, first + second):
        frames = []

        async def record(delta, is_mock):
            frames.append(delta)

        answer = asyncio.run(_ask(_Stream(list(raw)), hits, record))
        assert answer.answer_md == "".join(frames)
        assert "文档口径存在冲突，需人工确认" in answer.answer_md
        if raw == first + second:
            assert first in answer.answer_md and second in answer.answer_md
            assert answer.verified_indices == (1, 2)
        else:
            assert not answer.verified_indices
            assert "[#" not in answer.answer_md and "天" not in answer.answer_md


def test_repeated_table_header_rebinds_columns() -> None:
    source = (
        "|等级|退款期限|换货期限|\n|---|---|---|\n|普通会员|7天|10天|\n"
        "|等级|换货期限|退款期限|\n|---|---|---|\n|VIP会员|15天|30天|"
    )
    good = "VIP会员退款期限30天[#1]。"
    bad = "VIP会员退款期限15天[#1]。"
    assert asyncio.run(_ask(_Stream([good]), [_hit(source)])).answer_md == good
    assert asyncio.run(_ask(_Stream([bad]), [_hit(source)])).answer_md == CITATION_UNVERIFIED_NOTE


def test_raw_table_columns_and_row_must_match_before_emission() -> None:
    header = "|等级|退款期限|换货期限|\n|---|---|---|\n"
    row = "|普通会员|7天|30天|"
    hits = [_hit(header + row)]
    good = f"{header}{row} [#1]"
    bad = good.replace("退款期限|换货期限", "换货期限|退款期限")
    for raw in (good, bad):
        frames = []

        async def record(delta, is_mock):
            frames.append(delta)

        result = asyncio.run(_ask(_Stream(list(raw)), hits, record))
        assert result.answer_md == (good if raw == good else CITATION_UNVERIFIED_NOTE)
        assert frames == [result.answer_md]


def test_backwards_marker_cannot_move_relation_suffix_to_talk() -> None:
    llm = _Stream(list("<<<TALK>>>说明<<<LOGIC>>>逻辑<<<RELATION>>>店长<<<TALK>>>审批1000元[#1]。"))
    parts = []

    async def record(section, delta, is_mock):
        parts.append(delta)

    with pytest.raises(AppError) as exc:
        asyncio.run(_explain(llm, [_hit("退款期限7天。")], record))
    assert exc.value.details["reason"] == "section_order"
    assert "".join(parts) == "说明逻辑"


@pytest.mark.parametrize("mixed", [
    "<<<TALK>>>说明<<<LOGIC>>>逻辑\n### 和以往需求的关系\n需财务总监审批[#1]。<<<QUESTIONS>>>如何处理？",
    "<<<TALK>>>说明<<<LOGIC>>>逻辑<<<RELATION>>>需财务总监审批[#1]。<<<QUESTIONS>>>历史PRD规定需财务总监审批[#1]。",
    "<<<TALK>>>说明<<<LOGIC>>>逻辑\n### 📚 和以往需求的关系\n需财务总监审批[#1]。<<<QUESTIONS>>>问题",
])
def test_mixed_historical_section_is_rejected_before_the_fact(mixed: str) -> None:
    for chunks in ([mixed], list(mixed)):
        seen = []

        async def record(section, delta, is_mock):
            seen.append(delta)

        with pytest.raises(AppError) as exc:
            asyncio.run(_explain(_Stream(chunks), [_hit("退款期限7天。")], record))
        assert exc.value.details["reason"] == "mixed_sections"
        assert "财务总监" not in "".join(seen) and "审批" not in "".join(seen)


@pytest.mark.parametrize("amount", [99, 100, 101])
def test_boundary_not_replaced_with_answer_to_a_different_amount(amount: int) -> None:
    rule = "低于100元可用。"
    answer = asyncio.run(_ask(_Stream([f"低于{amount}元可用[#1]。"]), [_hit(rule)]))
    assert bool(answer.verified_indices) == (amount == 100)


@pytest.mark.parametrize("source,heading", [
    ("普通会员退款期限7天。但仅限首单。", "规则"),
    ("旧提案已撤回，以下条款不再生效。普通会员退款期限7天。", "规则"),
    ("仅适用于线下渠道：\n普通会员退款期限7天。", "规则"),
    ("普通会员退款期限7天。", "规则 › 已废止条款"),
    ("|会员类型|地区|退款期限|\n|---|---|---|\n|普通会员|上海|7天|\n|普通会员|北京|30天|", "规则"),
    ("|会员类型|退款期限|状态|\n|---|---|---|\n|普通会员|7天|已废止|\n|普通会员|30天|生效|", "规则"),
])
def test_r1_b03_qualifiers_cannot_be_detached(source, heading):
    seen = []

    async def record(delta, mock):
        seen.append(delta)

    result = asyncio.run(stream_generate_ask_answer(
        question="北京普通会员退款期限", selected_text=None, segment_text=None, meeting_title="合成",
        prior_segments=[], kb_result=ExplainKBSearchResult([replace(_hit(source), heading_path=heading)]),
        llm_provider=_Stream(list("普通会员退款期限7天[#1]。")), on_delta=record,
    ))
    assert "7天" in result.prompt_kb_block
    assert "".join(seen) == result.answer_md == CITATION_UNVERIFIED_NOTE
    assert not result.verified_indices


def test_r1_b03_complete_scope_can_be_quoted():
    for body, claim in [
        ("普通会员退款期限7天。但仅限首单。", "普通会员退款期限7天，但仅限首单[#1]。"),
        ("|会员类型|地区|退款期限|\n|---|---|---|\n|普通会员|上海|7天|\n|普通会员|北京|30天|",
         "普通会员，地区为北京，退款期限为30天[#1]。"),
    ]:
        assert asyncio.run(_ask(_Stream(list(claim)), [_hit(body)])).answer_md == claim


@pytest.mark.parametrize("section", ["TALK", "LOGIC", "QUESTIONS"])
@pytest.mark.parametrize("prefix", ["按旧版 PRD，", ""])
def test_r1_h01_other_sections_cannot_publish_cited_history(section, prefix):
    parts = {"TALK": "讨论。", "LOGIC": "核对。", "RELATION": "普通会员退款期限30天[#1]。", "QUESTIONS": "确认？"}
    parts[section] = prefix + "普通会员退款期限30天[#1]。"
    raw = "".join(f"<<<{k}>>>{v}" for k, v in parts.items())
    for chunks in (list(raw), [raw]):
        seen = []

        async def cb(key, piece, mock):
            seen.append(piece)

        with pytest.raises(AppError) as caught:
            asyncio.run(_explain(_Stream(chunks), [_hit("普通会员退款期限7天。")], cb))
        assert caught.value.details["reason"] == "mixed_sections"
        assert "30天" not in "".join(seen) and "[#1]" not in "".join(seen)


@pytest.mark.parametrize("other", [
    "普通会员退款期限30日", "普通会员的退款期限为30天", "普通会员退款期限30个自然日",
    "普通会员退款期限定为30天", "普通会员退款期限30日历日",
    "普通会员的退款期限为30个自然天", "普通会员退款期限三十天",
    "普通会员退款期限为二十一天", "普通会员退款期限调整为三十个工作日",
    "普通会员退款期限等于30天", "普通会员退款期限（天）：30", "普通会员退款期限(工作日)：30",
])
def test_r1_h04_equivalent_version_metrics_must_not_hide_conflicts(other):
    hits = [replace(_hit("普通会员退款期限7天。"), version="V1"), _hit(other + "。", 2)]
    one = "普通会员退款期限7天[#1]。"
    answer = asyncio.run(_ask(_Stream(list(one)), hits))
    assert "7天" not in answer.answer_md and "口径存在冲突" in answer.answer_md
    both = asyncio.run(_ask(_Stream(list(one + other + "[#2]。")), hits))
    assert both.verified_indices == (1, 2) and "口径存在冲突" in both.answer_md
    different = [hits[0], _hit("VIP会员的退款期限为30天。", 2)]
    assert asyncio.run(_ask(_Stream([one]), different)).answer_md == one


@pytest.mark.parametrize(("other", "conflict"), [
    ("二〇二六年一月三日", True), ("二〇二六年二月一日", True), ("2026-01-03", True),
    ("2026年01月01日", False), ("2026-01-01", False), ("二零二六年一月一日", False),
])
def test_r1_h04_complete_dates_compare_year_month_day(other, conflict):
    for date in ("2026年1月1日", "二〇二六年一月一日"):
        line = f"普通会员退款截止日期{date}"
        hits = [replace(_hit(line + "。"), version="V1"), _hit(f"普通会员退款截止日期{other}。", 2)]
        answer = asyncio.run(_ask(_Stream(list(line + "[#1]。")), hits))
        assert ("口径存在冲突" in answer.answer_md) is conflict
        assert bool(answer.verified_indices) is not conflict


@pytest.mark.parametrize("scope", ["该规则仅适用首单。", "仅限首单。\n", "本节只对企业客户有效。\n"])
def test_r1_b03_preceding_scope_with_no_colon(scope):
    claim = "银行转账手续费5元[#1]。"
    result = asyncio.run(_ask(_Stream(list(claim)), [_hit(scope + "银行转账手续费5元。")]))
    assert not result.verified_indices and result.answer_md == CITATION_UNVERIFIED_NOTE


@pytest.mark.parametrize("prefix", ["退款说明如下：\n", "下面说明退款周期。", "第一节\n\n"])
@pytest.mark.parametrize("scope", ["仅限首单。", "本节只对企业客户有效。\n", "仅限首单，且仅适用于线上。"])
def test_r1_b03_preamble_does_not_consume_the_next_scope(prefix, scope):
    source = _hit(prefix + scope + "\n普通会员退款期限7天。")
    seen = []

    async def record(delta, mock):
        seen.append(delta)

    result = asyncio.run(_ask(_Stream(list("普通会员退款期限7天[#1]。")), [source], record))
    assert not result.verified_indices
    assert result.answer_md == "".join(seen) == CITATION_UNVERIFIED_NOTE
    full = scope.strip().rstrip("。") + "，普通会员退款期限7天[#1]。"
    assert asyncio.run(_ask(_Stream(list(full)), [source])).answer_md == full


def test_r1_b03_successive_restrictions_must_stay_together():
    source = _hit("适用范围：\n仅限企业客户。\n仅限首单。\n退款期限7天。")
    for partial in ["仅限首单，", "仅限企业客户，", ""]:
        result = asyncio.run(_ask(_Stream([partial + "退款期限7天[#1]。"]), [source]))
        assert not result.verified_indices
    full = "仅限企业客户，仅限首单，退款期限7天[#1]。"
    assert asyncio.run(_ask(_Stream([full]), [source])).answer_md == full


@pytest.mark.parametrize("scope", [
    "适用条件：首单", "本节适用范围：首单", "适用范围为首单", "前提：首单", "仅针对首单",
    "限首单", "仅适用于企业客户", "适用对象为企业客户", "仅面向企业客户",
])
def test_r1_b03_named_scope_is_part_of_the_fact(scope):
    source = _hit(f"退款说明如下：\n{scope}。\n普通会员退款期限7天。")
    partial = "普通会员退款期限7天[#1]。"
    full = scope + "，" + partial
    assert not asyncio.run(_ask(_Stream(list(partial)), [source])).verified_indices
    assert asyncio.run(_ask(_Stream(list(full)), [source])).answer_md == full


@pytest.mark.parametrize("partition", [1, 3, 13, 1000])
def test_r1_h01_terminal_marker_does_not_leak_a_non_numeric_predicate(partition):
    text = "<<<TALK>>>本次讨论。<<<LOGIC>>>普通客户由财务总监签字[#1]。<<<RELATION>>>核对。<<<QUESTIONS>>>确认？"
    stream = _Stream([text[i:i + partition] for i in range(0, len(text), partition)])
    seen = []

    async def emit(section, part, mock):
        seen.append(part)

    with pytest.raises(AppError) as caught:
        asyncio.run(_explain(stream, [_hit("普通客户自助办理。")], emit))
    assert caught.value.details["reason"] == "mixed_sections"
    assert "财务总监" not in "".join(seen) and "签字" not in "".join(seen)


@pytest.mark.parametrize("note", [
    "见 [#1]", "详见：[#1]", "参见 [#1]", "来源：[#1]", "依据 [#1]",
    "参考：[#1]", "出自 [#1]", "见上 [#1]", "参 见\n【＃1】", "详见 ［#1］",
    "（见 [#1]）", "( 详见：[#1])", "出处：[#1]", "（出处：[#1]）", "引用 [#1]",
    "参考资料：[#1]", "资料来源：[#1]", "（参\n见 [#1]）", "原文见 [#1]",
    "- 来源：[#1]", "1. 见 [#1]", "（请见 [#1]）", "（注：[#1]）",
    "（据 [#1]）", "📎 [#1]", "相关出处：[#1]", "2、**附件**：[#1]",
])
def test_r1_h01_split_attribution_does_not_release_the_previous_clause(note):
    # The last token of a packet may only be the first character of a label.
    prefix = "<<<TALK>>>讨论。<<<LOGIC>>>普通客户由财务总监签字。\n"
    for cut in range(len(note) + 1):
        splitter = IncrementalSectionSplitter(stream_relation=True, current_speech="讨论。")
        seen = []
        with pytest.raises(AppError) as caught:
            for chunk in (prefix + note[:cut], note[cut:]):
                seen.extend(part for _, part in splitter.feed(chunk))
        assert caught.value.details["reason"] == "mixed_sections"
        assert "财务总监" not in "".join(seen) and "签字" not in "".join(seen)


def test_r1_h01_ordinary_next_sentence_releases_the_previous_clause_before_finish():
    splitter = IncrementalSectionSplitter(stream_relation=True, current_speech="讨论。")
    parts = splitter.feed("<<<TALK>>>先梳理待办。参")
    parts.extend(splitter.feed("加讨论的人"))
    assert "先梳理待办。" in "".join(part for _, part in parts)
    parts.extend(splitter.finish())
    assert "".join(part for _, part in parts) == "先梳理待办。参加讨论的人"


def test_r1_h04_workdays_not_interchangeable_with_calendar_days():
    old = replace(_hit("退款期限7天。"), version="V1")
    claim = "退款期限7天[#1]。"
    for other, ok in [("退款期限7日。", True), ("退款期限7个工作日。", False),
                      ("退款期限定为七个日历日。", True), ("退款期限七工作日。", False)]:
        result = asyncio.run(_ask(_Stream([claim]), [old, _hit(other, 2)]))
        assert (result.answer_md == claim) is ok
    # Normalization is for conflict signals only. It must never supply missing proof.
    assert not asyncio.run(_ask(_Stream([claim]), [_hit("退款期限七天。")])).verified_indices


def test_r1_m04_valid_content_refreshes_idle_before_a_complete_fact():
    class Slow(_Stream):
        async def stream_chat(self, messages, **kwargs):
            for piece in self.chunks:
                await asyncio.sleep(.035)
                yield piece

    result = asyncio.run(_ask(Slow(["退款", "期限", "7", "天[", "#1", "]。"]),
                              [_hit("退款期限7天。")], timeout_ms=160))
    assert result.answer_md == "退款期限7天[#1]。"


def test_r1_m04_whitespace_does_not_refresh_idle():
    class Spaces(_Stream):
        async def stream_chat(self, messages, **kwargs):
            for _ in range(20):
                await asyncio.sleep(.01)
                yield " "

    with pytest.raises(AppError) as caught:
        asyncio.run(_ask(Spaces([]), [_hit("退款期限7天。")], timeout_ms=60))
    assert caught.value.code.value == "PROVIDER_TIMEOUT"
