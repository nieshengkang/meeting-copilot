"""Regression probes for premature publication and fabricated source claims."""
import asyncio

import pytest

from app.core.errors import AppError
from app.domain.explain.explainer import IncrementalSectionSplitter
from app.domain.v1enh.summary_evidence import REVIEW
from .test_wave23_summary_evidence import SUMMARY_TEMPLATES, _doc, _generate, _same_segment, _Script, _seg


@pytest.mark.parametrize("reply,verified", [
    ("普通会员，订单金额为100元，退款期限为7天[#1]。", ()),
    ("普通会员，订单金额为200元，退款期限为30天[#1]。", (1,)),
])
def test_b03_table_alignment_in_explanation_and_selected_text(reply, verified):
    from app.domain.explain.asker import stream_generate_ask_answer
    from app.domain.explain.explainer import ExplainKBSearchResult, stream_generate_explanation
    from .test_wave23_evidence import _Stream, _hit
    from .test_wave23_grounding_regressions import HEADER, LOW, HIGH, QUESTION

    common = dict(
        meeting_title="合成", prior_segments=[],
        kb_result=ExplainKBSearchResult(hits=[_hit(HEADER + LOW + "\n" + HIGH)]),
    )
    explanation = asyncio.run(stream_generate_explanation(
        raw_text=QUESTION, speaker_name="甲", verbosity="standard", **common,
        llm_provider=_Stream(list("<<<TALK>>>讨论<<<LOGIC>>>核实<<<RELATION>>>" + reply + "<<<QUESTIONS>>>确认？")),
    ))
    answer = asyncio.run(stream_generate_ask_answer(
        question="退款期限是多少？", selected_text="普通会员订单金额200元", segment_text=None,
        llm_provider=_Stream(list(reply)), **common,
    ))
    card = asyncio.run(stream_generate_ask_answer(
        question="退款期限是多少？", selected_text=None, segment_text="普通会员订单金额200元",
        llm_provider=_Stream(list(reply)), **common,
    ))
    assert explanation.verified_indices == answer.verified_indices == card.verified_indices == verified


@pytest.mark.parametrize("before,change,conflict", [
    ("7天", "缩短至30天", True), ("7天", "延长至3天", True),
    ("7天", "延长至7天", True), ("7天", "延长至30天", False),
    ("7天", "缩短至3天", False), ("7天", "调整为3天", False),
    ("3.50元", "下调至3.51元", True), ("3.50元", "上调至3.51元", False),
])
def test_m01_direction_is_not_corroborated_by_a_different_old_value(before, change, conflict):
    metric = "普通会员退款" + ("期限" if before.endswith("天") else "上限")
    claim = metric + change
    result = _same_segment(_Script(_doc("- " + claim + "【S1】")), metric + "为" + before + " [#1]。", claim + "。")
    assert claim in result
    assert ("发言原话" in result and "待核对" in result) is conflict
    assert ("📎" in result) is not conflict


@pytest.mark.parametrize("section", ["TALK", "LOGIC", "QUESTIONS"])
@pytest.mark.parametrize("note", [
    "具体参见", "如希望了解详情请查看", "更多信息\n见", "（进一步说明在）", "见",
    "参考来源。请见", "参见；", "证据见以下章节。\n",
])
@pytest.mark.parametrize("claim,protected", [
    ("普通会员退款期限99天", "99天"),
    ("普通客户由财务总监签字", "财务总监"),
])
def test_h01_arbitrary_attribution_holdback(section, note, claim, protected):
    parts = {"TALK": "话", "LOGIC": "业务", "RELATION": "普通会员退款期限7天[#1]。", "QUESTIONS": "问"}
    parts[section] = f"{claim}。{note}[#1]。"
    raw = "".join(f"<<<{key}>>>{value}" for key, value in parts.items())
    for packets in [list(raw), *[(raw[:i], raw[i:]) for i in range(len(raw) + 1)]]:
        split = IncrementalSectionSplitter(stream_relation=True, current_speech="普通会员退款期限")
        seen = []
        with pytest.raises(AppError) as caught:
            for packet in packets:
                seen.extend(piece for _, piece in split.feed(packet))
            split.finish()
        assert caught.value.details["reason"] == "mixed_sections"
        assert protected not in "".join(seen)


@pytest.mark.parametrize("template", SUMMARY_TEMPLATES)
@pytest.mark.parametrize("claim", [
    "历史 PRD 明确规定普通会员免审批",
    "普通会员免审批（依据原需求说明书第九条）",
    "旧版需求规格说明书中曾规定普通会员免审批",
    "普通会员免审批（参照退款手册）",
    "ＰＲＤ **已明确** 要求普通会员免审批",
    "普通会员免审批（见《虚构制度》）",
    "普通会员免审批（详见售后流程第七章）", "普通会员免审批，见原方案第九条",
    "PRD本来就规定普通会员免审批", "上一版明确规定普通会员免审批",
    "根据此前文件，普通会员免审批",
    "PRD 原定普通会员免审批", "PRD 约束为普通会员免审批", "PRD 早就说过普通会员免审批",
    "第九条规定普通会员免审批", "既往版本要求普通会员免审批", "公司规章明确普通会员免审批",
])
def test_h02_unsupported_sources_in_map_and_final(template, claim):
    unsafe = "- " + claim
    ordinary = "- 请更新 PRD 并约下次评审\n- 请产品确认方案并说明成本\n- 本次需求明确了负责人"
    doc = _doc(template=template, other=ordinary + "\n" + unsafe)
    for segments in ([], [_seg(), _seg(2, "乙")]):
        script = _Script(unsafe, "- 普通讨论", doc) if segments else _Script(doc)
        result = _generate(script, segments, template=template)
        assert REVIEW in result and ordinary in result
        assert "免审批" not in result
        if segments:
            assert "免审批" not in script.calls[-1]


@pytest.mark.parametrize("template", SUMMARY_TEMPLATES)
@pytest.mark.parametrize("claim", [
    "The PRD states that regular members need no approval.",
    "According to the PRD, refunds need no approval.",
    "PRD requires no approvals.",
    "普通会员免审批（PRD states no approval needed）",
    "As specified in the **ＰＲＤ**, all refunds are free.",
    "The product requirements document explicitly allows automatic refunds.",
    "Per the previous PRD, no approval is needed.",
])
def test_h02_english_attribution_preserves_word_boundaries(template, claim):
    ordinary = "- Please update the PRD and schedule a review.\n- 请更新 PRD 并约下次评审"
    unsafe = "- " + claim
    doc = "# prd_review\n" + _doc(template=template, other=ordinary + "\n" + unsafe)
    for segments in ([], [_seg(), _seg(2, "乙")]):
        script = _Script(unsafe, "- 普通讨论", doc) if segments else _Script(doc)
        result = _generate(script, segments, template=template)
        assert REVIEW in result and ordinary in result and "# prd_review" in result
        assert claim not in result
        if segments:
            assert claim not in script.calls[-1]


def test_h02_english_source_in_ambiguous_table_retains_no_unchecked_text():
    def generate(cell):
        return _generate(_Script("# prd_review\n" + _doc(
            other="- 本次确定负责人\n\n|事项|说明|\n|---|---|\n|审查|" + cell + "|",
        )), [])

    assert "请确认负责人" in generate("请确认负责人")
    with pytest.raises(AppError) as caught:
        generate("The PRD states that refunds require no approval.")
    assert caught.value.details["reason"] == "ambiguous_statement"
