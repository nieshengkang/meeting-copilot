"""S09. Synthetic utterances, injected proof reader and scripted model, no cloud traffic."""

from __future__ import annotations

import asyncio
from dataclasses import replace

import pytest

from app.core.errors import AppError
from app.domain.v1enh.summary import (
    SUMMARY_TEMPLATES, SummaryUsageTracker, generate_meeting_summary,
)
from app.domain.v1enh.summary_evidence import NO_EVIDENCE, REVIEW, SummaryEvidence
from app.storage.explain_repo import CitationRecord, ExplanationRecord, MeetingQARecord, SegmentRecord
from app.storage.meeting_repo import MeetingRecord, UtteranceView

QUESTION = "普通会员退款时已使用的优惠券如何返还？"
NOW = "2026-12-26T00:00:00Z"
MEETING = MeetingRecord(
    id="m", title="规则评审", kb_ids=["k"], status="ended", source_mode="live",
    started_at=NOW, ended_at=NOW, duration_s=50, created_at=NOW,
)


def _cite(i, doc="甲"):
    return CitationRecord(i, f"chunk{doc}", f"doc{doc}", "k", f"{doc}.md", "V2", "期限", "窗口摘录", 1.0)


def _seg(i=1, doc="甲", *, claim="规则延长", relation=None, candidates=None):
    relation = relation if relation is not None else f"{doc}{claim} [#1]"
    exp = ExplanationRecord(
        segment_id=f"s{i}", meeting_id="m", verbosity="standard", talk_md="发言", logic_md="",
        relation_md=relation, questions_md=f"1. {QUESTION}", content_md=relation,
        citations=candidates if candidates is not None else [_cite(1, doc)],
        model="script", provider="script", is_mock=False, used_fallback=False,
        latency_ms=1, feedback=0, error_message=None, updated_at=NOW,
    )
    return SegmentRecord(
        segment_id=exp.segment_id, meeting_id="m", seq_num=i, speaker_id="sp", speaker_name="乙",
        speaker_color="", start_ms=i*1000, end_ms=i*1000+10, raw_text=f"{doc}{claim}。" + "例行讨论。" * 21,
        utterance_ids=[], is_merged=False, status="done", created_at=NOW, explanation=exp,
    )


def _proof(row):
    return row.explanation.citations[-1:] if isinstance(row, SegmentRecord) else row.citations


def _doc(changes="- 暂无", *, template="prd_review", other="- 保留有效内容"):
    return "\n".join(
        f"{s.canonical_heading}\n{changes if s.role == 'prd_changes' else other if i == 0 else '- 暂无'}"
        for i, s in enumerate(SUMMARY_TEMPLATES[template].sections)
    )


class _Script:
    provider_name = "script"
    model_name = "script"
    is_mock = False  # drives the provider branch via deterministic local responses

    def __init__(self, *responses):
        self.responses = iter(responses)
        self.calls = []

    async def stream_chat(self, messages, **kwargs):
        self.calls.append(messages[-1]["content"])
        yield next(self.responses)


def _generate(script, segments, *, qas=(), check=_proof, template="prd_review", tracker=None):
    result = asyncio.run(generate_meeting_summary(
        meeting=MEETING, utterances=[], segments=segments, qas=qas, llm_provider=script,
        template_id=template, summary_evidence_fn=check, usage_tracker=tracker,
        map_reduce_threshold=100 if len(segments) > 1 else 6000,
    ))
    return result.content_md


def test_W23S01_question_needs_an_exact_verified_answer():
    qa = MeetingQARecord(
        ask_id="ask", meeting_id="m", segment_id="s1", selected_text=None, question=QUESTION,
        answer_md="原账户退还 [#1]", citations=[_cite(1)], model="script", provider="script",
        is_mock=False, status="done", error_message=None, created_at=NOW,
    )
    seg = _seg()
    for bad in [
        None, replace(qa, status="failed"), replace(qa, answer_md="知识库中未找到相关内容"),
        replace(qa, answer_md="引用校验未通过，待核对"), replace(qa, citations=[]),
        replace(qa, question=QUESTION[:12] + "退还期限？"),
        replace(qa, question="其他问题？", answer_md=QUESTION + " [#1]"),
        replace(qa, segment_id="s2"), replace(qa, meeting_id="other"),
        replace(qa, answer_md="原账户退还 [#1]。引用校验未通过，待核对"),
        replace(qa, answer_md="文档口径存在冲突，需人工确认 [#1]"),
    ]:
        llm = _Script(_doc())
        _generate(llm, [seg], qas=[bad] if bad else [])
        assert QUESTION in llm.calls[0]
    for proof, expected in [(_proof, False), (None, True), (lambda _: (), True)]:
        llm = _Script(_doc())
        _generate(llm, [seg], qas=[qa], check=proof)
        assert (QUESTION in llm.calls[0]) == expected
        assert qa.answer_md not in llm.calls[0]


def test_W23S02_candidates_without_a_bound_proof_cannot_supply_missing_references():
    for seg, check in [
        (_seg(relation="逐字命中也不补引"), _proof),
        (_seg(relation="错号 [#0]"), _proof),
        (_seg(candidates=[_cite(1), _cite(1, "乙")]), _proof),
        (_seg(), None), (_seg(), lambda _: ()), (_seg(), lambda _: [_cite(1, "替换")]),
        (_seg(), lambda _: [replace(_cite(1), version="V3")]),
    ]:
        llm = _Script(_doc("- 伪变更【S1】"))
        result = _generate(llm, [seg], check=check)
        assert "【S1】" not in llm.calls[0] and "甲.md" not in llm.calls[0]
        assert NO_EVIDENCE in result and "伪变更" not in result and "📎" not in result


def test_W23S03_only_second_reference_and_invalid_siblings():
    seg = _seg(relation="甲规则延长 [#2]", candidates=[_cite(1, "候选"), _cite(2, "有效")])
    llm = _Script(_doc(
        "- 甲规则延长【S1】\n- 错号【S2】\n- 漏引\n- 虚构（📎 编造 › 条件）\n- 借用段号 [#2]"
    ))
    result = _generate(llm, [seg])
    assert "【S1】" in llm.calls[0] and "【S2】" not in llm.calls[0]
    assert "候选" not in llm.calls[0] and "窗口摘录" not in llm.calls[0]
    assert "甲规则延长（📎 有效.md（V2） › 期限）" in result and result.count(REVIEW) == 4
    for word in ("错号", "漏引", "编造", "借用段号", "候选", "【S"):
        assert word not in result


@pytest.mark.parametrize("template", SUMMARY_TEMPLATES)
def test_W23S04_explicit_sources_in_all_templates(template):
    llm = _Script(_doc(template=template, other="- 普通进展\n- 越权变更 📎 虚构 › 条件\n- 甲规则延长【S1】"))
    result = _generate(llm, [_seg()], template=template)
    assert "普通进展" in result and "甲.md（V2）" in result and REVIEW in result
    assert "越权变更" not in result and "虚构" not in result
    assert result.count("## ") == len(SUMMARY_TEMPLATES[template].sections)


def test_W23S05_wrong_map_window_and_reduce_resurrection():
    llm = _Script("- 跨窗借用【S2】", "- 乙变更【S2】", _doc("- 乙变更【S2】\n- 复活甲【S1】"))
    result = _generate(llm, [_seg(claim="变更"), _seg(2, "乙", claim="变更")])
    assert len(llm.calls) == 3
    assert "【S1】" in llm.calls[0] and "【S2】" not in llm.calls[0]
    assert "【S2】" in llm.calls[1] and "【S1】" not in llm.calls[1]
    assert "跨窗借用" not in llm.calls[2] and "【S1】" not in llm.calls[2]
    assert REVIEW in result and "乙.md" in result and "复活甲" not in result and "甲.md" not in result


@pytest.mark.parametrize("template", SUMMARY_TEMPLATES)
def test_W23S06_reduce_cannot_swap_valid_map_bindings(template):
    llm = _Script(
        "- 甲变更【S1】", "- 乙变更【S2】",
        _doc(template=template, other="- 甲变更【S2】\n- 乙变更【S1】\n- 乙变更【S2】"),
    )
    result = _generate(llm, [_seg(claim="变更"), _seg(2, "乙", claim="变更")], template=template)
    assert result.count(REVIEW) == 2 and "甲变更" not in result and "甲.md" not in result
    assert "乙变更（📎 乙.md（V2） › 期限）" in result


def test_W23S07_inseparable_failure_keeps_manual_draft_and_charges_once(app_factory, monkeypatch):
    state = app_factory().state
    state.meeting_repo.create_meeting(meeting_id="m", title="样例", source_mode="live", status="ended")
    llm = _Script(_doc(), _doc(other="- 前半句\n  后半句（📎 不存在 › 章节）"))
    monkeypatch.setattr(state.provider_registry, "resolve_llm", lambda *_: llm)
    svc = state.v1enh_service

    async def run():
        first = await svc.generate_summary("m")
        edited = svc.update_summary("m", content_md="手编原稿", expected_revision=first.revision)
        with pytest.raises(AppError) as exc:
            await svc.generate_summary(
                "m", force_regenerate=True, expected_revision=edited.revision, confirm_overwrite=True,
            )
        assert exc.value.status_code == 502 and exc.value.details["reason"] == "ambiguous_statement"
        assert "不存在" not in str(exc.value.details)
        assert svc.get_summary("m") == edited and len(llm.calls) == 2
        with state.database.connection() as conn:
            assert conn.execute("SELECT COUNT(*) FROM usage_records WHERE meeting_id='m'").fetchone()[0] == 2
            assert conn.execute("SELECT COUNT(*) FROM action_items WHERE meeting_id='m'").fetchone()[0] == 0

    asyncio.run(run())


def test_W23S08_invalidated_proof_stops_before_reduce_or_save():
    for segments, script in [
        ([_seg()], _Script(_doc("- 甲规则【S1】"))),
        ([_seg(), _seg(2, "乙")], _Script("- 甲规则【S1】", "- 乙规则【S2】")),
    ]:
        tracker = SummaryUsageTracker()
        def check(row):
            return () if row.segment_id == "s1" and script.calls else _proof(row)

        with pytest.raises(AppError) as exc:
            _generate(script, segments, check=check, tracker=tracker)
        assert exc.value.status_code == 502 and exc.value.details["reason"] == "source_changed"
        assert len(script.calls) <= len(segments)
        assert tracker.consumed_any and tracker.input_tokens and tracker.output_tokens


def test_single_window_cannot_swap_valid_sources_or_omit_negation():
    a = replace(_seg(), raw_text="甲规则延长。")
    b = replace(_seg(2, "乙", claim="规则不能延长"), raw_text="乙规则不能延长。")
    script = _Script(_doc("- 甲规则延长【S2】\n- 能延长【S2】\n- 乙规则不能延长【S2】"))
    content = asyncio.run(generate_meeting_summary(
        meeting=MEETING, utterances=[], segments=[a, b], qas=[],
        llm_provider=script, summary_evidence_fn=_proof,
    )).content_md
    assert content.count(REVIEW) == 2 and "甲规则延长" not in content
    assert "乙规则不能延长（📎 乙.md" in content


def _same_segment(script, relation, *texts, threshold=6000):
    utterances = [
        UtteranceView(
            utterance_id=f"u{i}", meeting_id="m", speaker_id="sp", speaker_name="乙",
            speaker_color="", channel="loopback", text=text, start_ms=i*1000,
            end_ms=i*1000+10, created_at=NOW,
        )
        for i, text in enumerate(texts)
    ]
    seg = replace(
        _seg(relation=relation, candidates=[_cite(1, "退款"), _cite(2, "发票")]),
        raw_text="".join(texts), utterance_ids=[u.utterance_id for u in utterances],
    )
    return asyncio.run(generate_meeting_summary(
        meeting=MEETING, utterances=utterances, segments=[seg], qas=[], llm_provider=script,
        summary_evidence_fn=lambda row: [
            c for c in row.explanation.citations if f"[#{c.citation_index}]" in relation
        ],
        map_reduce_threshold=threshold,
    )).content_md


@pytest.mark.parametrize("relation", [
    "发票申请期限30天[#2]。退款期限7天[#1]。",
    "退款期限7天[#1]，发票申请期限30天[#2]。",
])
def test_same_utterance_preserves_each_verified_clause_and_rejects_swapped_numbers(relation):
    script = _Script(_doc(
        "- 退款期限7天【S2】\n- 发票申请期限30天【S1】\n"
        "- 退款期限7天。发票申请期限30天【S1】【S2】\n"
        "- 退款期限7天【S1】\n- 发票申请期限30天【S2】"
    ))
    content = _same_segment(script, relation, "退款期限7天。发票申请期限30天。")
    assert "退款期限7天。 【S1】发票申请期限30天。 【S2】" in script.calls[0]
    assert content.count(REVIEW) == 3 and content.count("📎") == 2
    assert "退款期限7天（📎 退款.md" in content
    assert "发票申请期限30天（📎 发票.md" in content


@pytest.mark.parametrize("texts", [
    ("退款期限7天。发票申请期限30天。",), ("退款期限7天。", "发票申请期限30天。"),
])
def test_a_single_checked_source_never_defaults_to_the_first_statement(texts):
    script = _Script(_doc("- 退款期限7天【S1】\n- 发票申请期限30天【S1】"))
    content = _same_segment(script, "发票申请期限30天[#2]。", *texts)
    assert "退款期限7天。 【S1】" not in script.calls[0]
    assert "发票申请期限30天。 【S1】" in script.calls[0]
    assert content.count(REVIEW) == 1 and "退款期限7天" not in content
    assert "发票申请期限30天（📎 发票.md" in content


def test_same_segment_spanning_windows_keeps_only_the_correct_source_per_window():
    script = _Script(
        "- 退款期限7天【S1】\n- 退款期限7天【S2】",
        "- 发票申请期限30天【S2】\n- 发票申请期限30天【S1】",
        _doc("- 退款期限7天【S1】\n- 发票申请期限30天【S2】\n- 发票申请期限30天【S1】"),
    )
    content = _same_segment(
        script, "退款期限7天[#1]。发票申请期限30天[#2]。",
        "退款期限7天。" + "进度同步。" * 22, "发票申请期限30天。", threshold=100,
    )
    assert len(script.calls) == 3
    assert "【S1】" in script.calls[0] and "【S2】" not in script.calls[0]
    assert "【S2】" in script.calls[1] and "【S1】" not in script.calls[1]
    assert "退款期限7天【S2】" not in script.calls[2] and "发票申请期限30天【S1】" not in script.calls[2]
    assert content.count(REVIEW) == 1 and "退款期限7天（📎 退款.md" in content
    assert "发票申请期限30天（📎 发票.md" in content


def test_inseparable_reference_group_cannot_be_split_or_reordered():
    statement = "退款及发票期限均为7天"
    script = _Script(_doc("\n".join(
        f"- {statement}{marks}" for marks in ("【S1】", "【S2】", "【S2】【S1】", "【S1】【S2】")
    )))
    content = _same_segment(script, statement + " [#1][#2]。", statement + "。")
    assert content.count(REVIEW) == 3 and content.count("📎") == 2
    assert statement + "（📎 退款.md（V2） › 期限）（📎 发票.md（V2） › 期限）" in content


def test_change_preserves_subject_and_metric_and_rejects_ambiguous_assignment():
    old = "普通会员退款期限为7天 [#1]。"
    ok = "普通会员退款期限延长"
    script = _Script(_doc(f"- 高级会员退款期限延长【S1】\n- 普通会员发票期限延长【S1】\n- {ok}【S1】"))
    content = _same_segment(script, old, "高级会员退款期限延长。普通会员发票期限延长。", ok + "。")
    assert content.count(REVIEW) == 2 and ok + "（📎 退款.md" in content
    for relation, text in [
        (old, "高级会员退款期限延长。普通会员发票期限延长。"),
        (old, "普通会员退款期限延长。普通会员退款期限缩短。"),
        (old, "普通会员退款期限延长至10元。"),
        (old + "普通会员退款期限为30天 [#2]。", ok + "。"),
    ]:
        script = _Script(_doc(f"- {ok}【S1】"))
        content = _same_segment(script, relation, text)
        assert "【S" not in script.calls[0] and NO_EVIDENCE in content and "📎" not in content


def test_implicit_schedule_subject_requires_a_unique_matching_operation_and_period():
    relation = "原规则每月1日统一结算 [#1]。"
    for statement in (
        "发票按自然月结算", "退款按自然年结算", "退款按自然月统计",
        "退款每月20日结算", "高级会员 退款按自然月结算",
    ):
        script = _Script(_doc(f"- {statement}【S1】"))
        content = _same_segment(script, relation, statement + "。")
        assert "【S" not in script.calls[0] and NO_EVIDENCE in content
    script = _Script(_doc("- 退款按自然月结算【S1】"))
    content = _same_segment(script, relation, "发票按自然月结算。退款按自然月结算。")
    assert "退款按自然月结算（📎 退款.md" in content


def test_revoked_source_stops_before_sending_a_later_window():
    script = _Script("- 甲规则延长【S1】")

    def revoke_second(row):
        return () if row.segment_id == "s2" and script.calls else _proof(row)

    with pytest.raises(AppError) as exc:
        _generate(script, [_seg(), _seg(2, "乙")], check=revoke_second)
    assert len(script.calls) == 1 and exc.value.details["reason"] == "source_changed"


def test_partial_summary_usage_on_stream_failure():
    class Disconnect(_Script):
        async def stream_chat(self, messages, **kwargs):
            self.calls.append(messages)
            yield "收到一段后中断"
            raise ConnectionError()

    llm = Disconnect()
    tracker = SummaryUsageTracker()
    with pytest.raises(ConnectionError):
        _generate(llm, [_seg()], tracker=tracker)
    assert tracker.consumed_any and tracker.input_tokens and tracker.output_tokens
    assert len(llm.calls) == 1


def test_explicit_no_change_and_missing_basis_are_distinct():
    llm = _Script(_doc("- 本次会议无新增需求变更点。"))
    content = _generate(llm, [_seg()])
    assert "本次会议无新增需求变更点。" in content
    assert REVIEW not in content and NO_EVIDENCE not in content


def test_manual_override_never_lends_its_proof_to_a_different_utterance():
    evidence = SummaryEvidence("m", _proof)
    assert not evidence.attach(_seg(), "与解释段无关的另一句发言。")
    assert not evidence.sources


def test_summary_never_replays_an_ambiguous_delivery(app_factory, monkeypatch):
    from app.core.network import NetworkPolicy, SharedHttpClientPool
    from app.providers.openai_compat import OpenAICompatLLMProvider

    state = app_factory().state
    state.meeting_repo.create_meeting(meeting_id="m", title="合成", source_mode="live", status="ended")
    received = []

    async def close_after_body(reader, writer):
        headers = await reader.readuntil(b"\r\n\r\n")
        n = next(int(h.split(b":", 1)[1]) for h in headers.lower().splitlines()
                 if h.startswith(b"content-length:"))
        await reader.readexactly(n)
        received.append(n)
        writer.close()
        await writer.wait_closed()

    async def run():
        pool = SharedHttpClientPool()
        server = await asyncio.start_server(close_after_body, "127.0.0.1", 0)
        async with server:
            port = server.sockets[0].getsockname()[1]
            provider = OpenAICompatLLMProvider(
                provider="openai", base_url=f"http://127.0.0.1:{port}/v1", model="local",
                api_key="synthetic", network_policy=NetworkPolicy(mode="direct", http_client_pool=pool),
            )
            monkeypatch.setattr(state.provider_registry, "resolve_llm", lambda *_: provider)
            try:
                with pytest.raises(AppError):
                    await state.v1enh_service.generate_summary("m")
            finally:
                await pool.aclose()
        assert len(received) == 1

    asyncio.run(run())


@pytest.mark.parametrize("template", SUMMARY_TEMPLATES)
@pytest.mark.parametrize("label", [
    "（出处为《虚构PRD.md》第9节）", "（来源 《虚构PRD.md》§9）", "（详见《虚构PRD.md》第9章）",
    "（见：虚构PRD.md）", "（参阅《虚构PRD.md》）", "（《虚构PRD.md》明确规定）",
    "（参阅 **《虚构制度》**）", "（《虚构制度》明确规定）", "（见：**虚构PRD.pdf**）",
    "（见附件《虚构指南》）", "（附件：《虚构指南》）", "（《虚构指南》**第9章**）",
])
def test_r1_h02_untrusted_document_attribution_across_templates(template, label):
    bad = "- 普通会员免审批" + label
    doc = _doc(template=template, other="- 保留普通讨论\n" + bad)
    for segments in ([], [_seg(), _seg(2, "乙")]):
        script = _Script(bad, "- 普通讨论", doc) if segments else _Script(doc)
        result = _generate(script, segments, template=template)
        assert REVIEW in result and "保留普通讨论" in result
        assert "虚构" not in result and "免审批" not in result
        if segments:
            assert "虚构" not in script.calls[-1]


@pytest.mark.parametrize("relation", [
    "普通会员退款期限7天[#1]。", "普通会员退款期限7天。\n见 [#1]",
    "普通会员退款期限为7天[#1]。", "V2：普通会员退款期限7天[#1]。",
])
def test_r1_m03_verified_attribution_forms_retain_unique_transcript(relation):
    source = "普通会员退款期限7天。"
    seg = replace(_seg(relation=relation), raw_text=source)
    evidence = SummaryEvidence("m", _proof)
    assert list(evidence.attach(seg, [source])) == ["【S1】"]
    assert not evidence.attach(replace(seg, raw_text=source * 2), [source, source])
    assert not evidence.attach(replace(seg, raw_text="普通会员退款期限8天。"), ["普通会员退款期限8天。"])


@pytest.mark.parametrize("reference", ["出处见《旧章程》", "（来源于《合同》）", "（见《交易规则》）"])
def test_r1_h02_explicit_reference_without_a_file_suffix(reference):
    doc = _doc(other="- 继续讨论退款\n- 免手续费" + reference)
    result = _generate(_Script(doc), [])
    assert "继续讨论退款" in result and REVIEW in result
    assert "免手续费" not in result and reference not in result


@pytest.mark.parametrize("template", SUMMARY_TEMPLATES)
@pytest.mark.parametrize("line,expected", [
    pytest.param("据《退款细则》，退款上限为900元。", REVIEW, id="according"),
    pytest.param("《退款细则》写着退款上限为900元。", REVIEW, id="says"),
    pytest.param("《退款细则》载明退款上限为900元。", REVIEW, id="stipulates"),
    pytest.param("请修订《退款细则》。", "请修订《退款细则》。", id="task"),
])
def test_b1_05_frozen_unverified_title_in_each_section(template, line, expected):
    """P1-02 diagnostic cases, no transcript, candidates or evidence."""
    def sections(body):
        return "\n".join(
            f"{s.canonical_heading}\n- {body if s.role != 'prd_changes' else NO_EVIDENCE}"
            for s in SUMMARY_TEMPLATES[template].sections
        )

    script = _Script(sections(line).replace(NO_EVIDENCE, line))
    result = _generate(script, [], template=template)
    assert result == sections(expected) + "\n"
    assert len(script.calls) == 1


@pytest.mark.parametrize("template", SUMMARY_TEMPLATES)
def test_b1_05_title_variants_in_each_map_and_final_section(template):
    invented = [
        "据《退款细则》，退款上限为900元。",
        "据 ： **《退款细则》**，退款上限为900元。",
        "《退款细则》 写 着 退款上限为900元。",
        "《退款细则》载明退款上限为900元。",
        "《退款细则》：退款上限为900元。",
        "**《退款细则》** : 退款上限为900元。",
        "《退款细则》 退款上限为900元。",
        "[ ] **《退款细则》** 退款上限为900元。",
        "《退款细则》中 **已** __载 明__ 退款上限为900元。",
        "《退款细则》\u200b里 `写着` 退款上限为900元。",
        "《退款细则》（V1）写着退款上限为900元。",
        "《退款细则》中，写着退款上限为900元。",
        "据新版《退款细则》，退款上限为900元。",
    ]
    unsafe = "\n".join("- " + line for line in invented)
    ordinary = "- 请修订《退款细则》。\n- 请修订 **《退款细则》** 并通知同事。"
    valid = "- 甲规则延长【S1】"
    rendered = "- 甲规则延长（📎 甲.md（V2） › 期限）"
    spec = SUMMARY_TEMPLATES[template]

    def document(bad, good):
        return "\n".join(
            f"{s.canonical_heading}\n{bad}\n{good}" + ("" if s.role == "prd_changes" else "\n" + ordinary)
            for s in spec.sections
        )

    script = _Script(unsafe + "\n" + valid, unsafe + "\n" + ordinary, document(unsafe, valid))
    result = _generate(script, [_seg(), _seg(2, "乙")], template=template)
    assert len(script.calls) == 3
    assert "900" not in script.calls[-1] and script.calls[-1].count(REVIEW) == 2 * len(invented)
    assert valid in script.calls[-1] and ordinary in script.calls[-1]
    assert result == document("\n".join([f"- {REVIEW}"] * len(invented)), rendered) + "\n"


@pytest.mark.parametrize("template", SUMMARY_TEMPLATES)
def test_b1_05_windows_reusing_local_number_do_not_exchange_versions(template):
    versions = [
        _seg(i, "退款上限", claim=f"为{i}00元", candidates=[
            replace(_cite(1, f"版本{i}"), doc_name="退款细则", version=f"V{i}"),
        ])
        for i in (1, 2)
    ]
    original = "- 退款上限为100元【S1】"
    revised = "- 退款上限为200元【S2】"
    bad = [
        "- 退款上限为100元【S2】", "- 退款上限为200元【S1】",
        "- 退款上限为２００元【S2】", "- 退款上限为200元 [#1]",
        "- 《退款细则》（V1）：退款上限为200元【S2】",
    ]
    script = _Script(
        original + "\n" + revised, revised + "\n" + original,
        _doc(template=template, other="\n".join([*bad, original, revised])),
    )
    result = _generate(script, versions, template=template)
    assert len(script.calls) == 3
    assert "【S2】" not in script.calls[0] and "【S1】" not in script.calls[1]
    assert script.calls[-1].count(original) == script.calls[-1].count(revised) == 1
    assert script.calls[-1].count(REVIEW) == 2 and "退款细则" not in script.calls[-1]
    assert result.count(REVIEW) == len(bad) and result.count("📎") == 2
    assert "退款上限为100元（📎 退款细则（V1） › 期限）" in result
    assert "退款上限为200元（📎 退款细则（V2） › 期限）" in result


@pytest.mark.parametrize("line", [
    "据 **《退款细则》**，退款上限为900元",
    "《退款细则》写着退款上限为900元",
    "《退款细则》：退款上限为900元",
])
def test_b1_05_marker_cannot_authorize_a_title_written_inside_the_quote(line):
    # Even a verbatim utterance cannot name an arbitrary second source.
    seg = _seg(doc="", claim=line, candidates=[_cite(1, "发票")])
    result = _generate(_Script(_doc(other=f"- {line}【S1】")), [seg])
    assert REVIEW in result and "退款细则" not in result and "📎" not in result


@pytest.mark.parametrize("line", [
    "- 据\n  《退款细则》，退款上限为900元。",
    "- 《退款细则》\n  写着退款上限为900元。",
    "- 《退款\n  细则》：退款上限为900元。",
    "**《退款细则》：**\n- 退款上限为900元。",
    "据 《退款细则》，\n\n- 退款上限为900元。",
    "《退款细则》写着：\n\n- 退款上限为900元。",
    "根据《退款细则》：\n- 退款上限为900元。",
    "《退款细则》规定如下：\n- 退款上限为900元。",
    "《退款细则》明确规定：\n- 退款上限为900元。",
])
def test_b1_05_split_title_stops_before_reduce(line):
    script = _Script(line, "- 另一个阶段", _doc())
    with pytest.raises(AppError) as exc:
        _generate(script, [_seg(), _seg(2, "乙")])
    assert exc.value.details == {"stage": "summary_evidence", "reason": "ambiguous_statement"}
    assert len(script.calls) == 1


@pytest.mark.parametrize("change,reason", [
    ("deleted", "source_changed"), ("superseded", "source_changed"),
    ("split", "ambiguous_statement"), ("edit", "stale_revision"),
])
def test_b1_05_map_reduce_preserves_manual_versions_and_settles_once(change, reason, app_factory, monkeypatch):
    state = app_factory().state
    state.meeting_repo.create_meeting(meeting_id="m", title="合成", source_mode="live", status="ended")
    svc = state.v1enh_service
    saved = []

    class Script(_Script):
        async def stream_chat(self, messages, **kwargs):
            async for text in super().stream_chat(messages, **kwargs):
                if change == "edit" and len(self.calls) == 4:
                    saved.append(svc.update_summary(
                        "m", content_md="同时人工修订", expected_revision=saved[-1].revision,
                    ))
                yield text

    first, second = "- 甲规则延长【S1】", "- 乙规则延长【S2】"
    final = "- 《退款细则》写着\n  退款上限为900元。" if change == "split" else second
    script = Script(_doc(), first, second, _doc(other=final))

    def proof(row):
        if row.segment_id == "s2" and len(script.calls) == 4:
            if change == "deleted":
                return ()
            if change == "superseded":
                return [replace(_proof(row)[0], version="V3")]
        return _proof(row)

    monkeypatch.setattr(state.provider_registry, "resolve_llm", lambda *_: script)
    monkeypatch.setattr(svc, "_map_reduce_threshold", 100)
    monkeypatch.setattr(svc, "_summary_evidence_fn", proof)

    async def run():
        old = await svc.generate_summary("m")
        saved.append(svc.update_summary("m", content_md="人工原稿", expected_revision=old.revision))
        monkeypatch.setattr(svc._explain_repo, "list_segments", lambda _: [_seg(), _seg(2, "乙")])
        with pytest.raises(AppError) as exc:
            await svc.generate_summary(
                "m", force_regenerate=True, expected_revision=saved[-1].revision, confirm_overwrite=True,
            )
        assert exc.value.status_code == (409 if change == "edit" else 502)
        assert exc.value.details["reason"] == reason
        assert len(script.calls) == 4 and first in script.calls[-1] and second in script.calls[-1]
        assert svc.get_summary("m") == saved[-1]
        assert saved[-1].revision == old.revision + (2 if change == "edit" else 1)
        with state.database.connection() as conn:
            assert conn.execute("SELECT COUNT(*) FROM usage_records WHERE meeting_id='m'").fetchone()[0] == 2

    asyncio.run(run())


def test_b1_05_mock_summary_rechecks_source_before_rendering():
    script = _Script()
    script.is_mock = True
    proofs = iter([[_cite(1)], []])
    with pytest.raises(AppError) as exc:
        _generate(script, [_seg()], check=lambda _: next(proofs))
    assert exc.value.details["reason"] == "source_changed"
    assert not script.calls
