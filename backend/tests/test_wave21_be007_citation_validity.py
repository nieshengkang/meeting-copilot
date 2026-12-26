"""M21-BE-007（Wave 21）引用合法性与证据一致性 — 回归测试。

全部为合成数据（7 天退款条款 / 预算 1000 元等）。
覆盖：
- AC-1：无证据维持约定文案；有证据的 [#0]、[#99]、缺编号、重复、跨增量标记分别测试；
  终稿中的每个可引用编号都能逐条定位回本次证据的原文。
- AC-2：仅有退款证据时，预算结论不能标成有据；正确引用 [#2] 不误绑 [#1]；
  金额、天数、比例、版本（另加日期、否定）各有正反样本。
- AC-3：同一份已净化的终稿在服务事件、SQLite 持久化与 API 读取路径保持同值。
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest

from app.core.secrets import InMemorySecretStore
from app.domain.explain import evidence as evidence_mod
from app.domain.explain.asker import stream_generate_ask_answer
from app.domain.explain.explainer import (
    ExplainKBHit,
    ExplainKBSearchResult,
    NO_KB_CONTENT_NO_HIT_MSG,
    stream_generate_explanation,
)
from app.domain.explain.segmenter import SegmentDraft
from app.domain.explain.service import ExplainService
from app.providers.base import ConnectivityResult, LLMProvider
from app.providers.registry import ProviderRegistry
from app.storage.database import Database
from app.storage.explain_repo import CitationRecord, ExplainRepository
from app.storage.meeting_repo import MeetingRepository
from app.storage.settings_repo import SettingsRepository, default_settings_dict

# The UI-facing note is asserted literally so this file also runs against the pre-fix module.
CITATION_UNVERIFIED_NOTE = "引用校验未通过，待核对"


def find_citation_indices(text: str) -> list[int]:
    return evidence_mod.find_citation_indices(text)


def validate_citation_references(*args: Any, **kwargs: Any) -> Any:
    return evidence_mod.validate_citation_references(*args, **kwargs)


def claim_conflicts_with_source(claim: str, source: str) -> bool:
    return evidence_mod.claim_conflicts_with_source(claim, source)


# ---------------------------------------------------------------------------
# Fixtures & stream doubles (synthetic data only)
# ---------------------------------------------------------------------------


def _hit(
    chunk_id: str = "chk_refund",
    content: str = "第 3.1 条：用户签收后 7 天内可申请无条件退款，退款金额原路退回。",
    *,
    doc_name: str = "退款规则.md",
    version: str = "V1.0",
    heading_path: str = "退款规则 › 3.1 退款期限",
    score: float = 0.9,
) -> ExplainKBHit:
    return ExplainKBHit(
        chunk_id=chunk_id,
        doc_id=f"doc_{chunk_id}",
        kb_id="kb_default",
        doc_name=doc_name,
        version=version,
        heading_path=heading_path,
        content=content,
        score=score,
    )


def _refund_hit() -> ExplainKBHit:
    return _hit()


def _invoice_hit() -> ExplainKBHit:
    return _hit(
        "chk_invoice",
        "第 5.2 条：电子发票应在订单完成后 30 天内开具，逾期可申请补开。",
        doc_name="发票规则.md",
        version="V1.0",
        heading_path="发票规则 › 5.2 开票时限",
        score=0.8,
    )


def _cite(index: int = 1, *, snippet: str = "用户签收后 7 天内可申请无条件退款。") -> CitationRecord:
    return CitationRecord(
        citation_index=index,
        chunk_id=f"chk_{index}",
        doc_id=f"doc_{index}",
        kb_id="kb_default",
        doc_name="退款规则.md",
        version="V1.0",
        heading_path="退款规则 › 3.1 退款期限",
        snippet=snippet,
        score=0.9,
    )


class _ChunkedLLMProvider(LLMProvider):
    """Non-mock stream double: yields arbitrary chunks (citation marker may split across two)."""

    def __init__(self, chunks: list[str], *, model: str = "stub-model") -> None:
        self._chunks = list(chunks)
        self._model = model
        self.calls = 0

    @property
    def provider_name(self) -> str:
        return "stub-llm"

    @property
    def model_name(self) -> str:
        return self._model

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
        for chunk in self._chunks:
            yield chunk


def _tokenize(text: str, size: int) -> list[str]:
    return [text[i : i + size] for i in range(0, len(text), size)]


def _full_output(relation: str) -> str:
    return (
        "<<<TALK>>>这是给不熟悉业务的同事听的大白话解释。"
        "<<<LOGIC>>>- 这是业务逻辑要点"
        f"<<<RELATION>>>{relation}"
        "<<<QUESTIONS>>>1. 还剩什么问题要确认？"
    )


async def _run_explain(
    relation: str,
    hits: list[ExplainKBHit],
    *,
    kb_empty: bool = False,
    chunks: list[str] | None = None,
) -> tuple[Any, list[tuple[str, str, bool]]]:
    deltas: list[tuple[str, str, bool]] = []

    async def _on_delta(section: str, delta: str, is_mock: bool) -> None:
        deltas.append((section, delta, is_mock))

    provider = _ChunkedLLMProvider(chunks if chunks is not None else [_full_output(relation)])
    result = await stream_generate_explanation(
        raw_text="用户签收后 7 天内可申请无条件退款，退款金额原路退回。",
        speaker_name="他人",
        meeting_title="退款规则评审",
        prior_segments=[],
        kb_result=ExplainKBSearchResult(hits=hits, kb_empty=kb_empty),
        verbosity="standard",
        llm_provider=provider,
        on_delta=_on_delta,
    )
    return result, deltas


def _run(coro: Any) -> Any:
    return asyncio.run(coro)


# ---------------------------------------------------------------------------
# AC-1 — citation index validity, missing/duplicate/cross-chunk markers
# ---------------------------------------------------------------------------


def test_ac1_find_citation_indices_reads_only_wellformed_markers() -> None:
    text = "前半句 [#1]，中间 [# 2] 不是合法写法，后面 [#99]。"
    assert find_citation_indices(text) == [1, 99]


def test_ac1_no_evidence_keeps_mandated_text_and_does_not_show_model_relation() -> None:
    """无证据：模型编造的关系区块原文不得出现在终稿。"""
    result = _run(_run_explain("根据历史 PRD，预算可报 1000 元 [#1]。", [], kb_empty=False))
    assert result[0].citations == []
    assert result[0].sections.relation == NO_KB_CONTENT_NO_HIT_MSG
    assert "1000" not in result[0].sections.relation
    assert "历史 PRD" not in result[0].sections.relation


@pytest.mark.parametrize("bad_marker", ["[#0]", "[#99]"])
def test_ac1_out_of_range_citation_is_removed_and_flagged(bad_marker: str) -> None:
    """越界编号（[#0]、[#99]）不得留在终稿，且不得被自动补 [#1] 洗成有据。"""
    relation = f"本年度市场推广预算为 1000 元 {bad_marker}。"
    result, _deltas = _run(_run_explain(relation, [_refund_hit()]))
    final_relation = result.sections.relation
    assert bad_marker not in final_relation
    assert "[#1]" not in final_relation
    assert CITATION_UNVERIFIED_NOTE in final_relation
    assert "1000" not in final_relation
    assert len(result.citations) == 1
    assert result.citations[0].citation_index == 1


def test_ac1_missing_marker_never_auto_bound_even_when_claim_is_supported() -> None:
    """Wave 23 D2-A 即使事实完全吻合也不可自动绑定出处。"""
    result, _deltas = _run(_run_explain("用户签收后 7 天内可申请无条件退款。", [_refund_hit()]))
    final_relation = result.sections.relation
    assert final_relation == CITATION_UNVERIFIED_NOTE
    assert result.citations[0].citation_index == 1
    assert result.verified_indices == ()
    assert "7 天" not in "".join(d for key, d, _ in _deltas if key == "relation")


def test_ac1_duplicate_marker_stays_bound_to_the_same_source() -> None:
    result, _deltas = _run(
        _run_explain("用户签收后 7 天内可申请无条件退款 [#1][#1]。", [_refund_hit()])
    )
    final_relation = result.sections.relation
    assert final_relation.count("[#1]") == 2
    assert CITATION_UNVERIFIED_NOTE not in final_relation


def test_ac1_cross_chunk_marker_is_recognized_in_final() -> None:
    """跨增量拆开的编号：分片边界落在 [#1] 中间也不得被当成非法或丢失。"""
    relation = "用户签收后 7 天内可申请无条件退款 [#1]。"
    full = _full_output(relation)
    before, after = full.split("[#1]")
    chunks = [before + "[#", "1]" + after]
    result, deltas = _run(_run_explain(relation, [_refund_hit()], chunks=chunks))
    assert "[#1]" in result.sections.relation
    assert CITATION_UNVERIFIED_NOTE not in result.sections.relation
    joined = "".join(delta for section, delta, _ in deltas if section == "relation")
    assert joined == result.sections.relation


def test_ac1_cross_chunk_out_of_range_marker_is_flagged() -> None:
    relation = "本年度市场推广预算为 1000 元 [#99]。"
    full = _full_output(relation)
    before, after = full.split("[#99]")
    chunks = [before + "[#", "99]" + after]
    result, _deltas = _run(_run_explain(relation, [_refund_hit()], chunks=chunks))
    assert "[#99]" not in result.sections.relation
    assert CITATION_UNVERIFIED_NOTE in result.sections.relation


def test_ac1_correct_second_citation_is_not_misbound_to_first() -> None:
    """正确引用 [#2] 不得因为「缺字面 [#1]」被自动补上 [#1]。"""
    hits = [_refund_hit(), _invoice_hit()]
    relation = "电子发票应在订单完成后 30 天内开具 [#2]。"
    result, _deltas = _run(_run_explain(relation, hits))
    final_relation = result.sections.relation
    assert "[#2]" in final_relation
    assert "[#1]" not in final_relation
    assert "关联出处" not in final_relation
    cited = result.citations[1]
    assert cited.citation_index == 2
    assert cited.chunk_id == "chk_invoice"
    assert "30 天" in cited.snippet


def test_ac1_valid_citation_points_back_to_exact_source_text() -> None:
    """有证据的正常引用：终稿编号能逐条定位回原文。"""
    result, _deltas = _run(_run_explain("用户签收后 7 天内可申请无条件退款 [#1]。", [_refund_hit()]))
    citation = result.citations[0]
    assert citation.citation_index == 1
    assert citation.chunk_id == "chk_refund"
    assert "7 天" in citation.snippet
    assert "7 天" in result.sections.relation


def test_r1_06_validate_citation_references_preserves_multiline_layout() -> None:
    """R1-06 回归：含 [#n] 的多行文本经校验后，换行必须原样保留。"""
    source = "用户签收后 7 天内可申请无条件退款。"
    text = (
        "第一行：用户签收后 7 天内可申请无条件退款 [#1]。\n"
        "第二行无引用\n"
        "第三行：本年度市场推广预算为 1000 元 [#99]。"
    )
    result = validate_citation_references(text, [_cite(1, snippet=source)], source_texts=[source])
    assert result.text.count("\n") == 2
    assert result.text.splitlines()[0] == "第一行：用户签收后 7 天内可申请无条件退款 [#1]。"
    assert result.text.splitlines()[1] == CITATION_UNVERIFIED_NOTE
    assert result.text.splitlines()[2] == CITATION_UNVERIFIED_NOTE
    assert CITATION_UNVERIFIED_NOTE in result.text


def test_r1_06_multiline_relation_stream_final_keeps_newlines() -> None:
    """R1-06 回归（explainer 终稿）：多行 relation 经 stream_generate_explanation 后不粘连。"""
    relation = (
        "第一行：用户签收后 7 天内可申请无条件退款 [#1]。\n"
        "第二行无引用\n"
        "第三行：本年度市场推广预算为 1000 元 [#99]。"
    )
    result, _deltas = _run(_run_explain(relation, [_refund_hit()]))
    final_relation = result.sections.relation
    assert final_relation.count("\n") == 2
    assert final_relation.splitlines()[1] == CITATION_UNVERIFIED_NOTE
    assert "[#99]" not in final_relation


def test_r1_06_multiline_ask_answer_keeps_newlines() -> None:
    """R1-06 回归（asker 终稿）：多行 answer 经校验后不丢失换行。"""
    answer = "第一行：用户签收后 7 天内可申请无条件退款 [#1]。\n第二行无引用\n第三行：预算 1000 元 [#99]。"
    provider = _ChunkedLLMProvider([answer])

    async def _go() -> Any:
        return await stream_generate_ask_answer(
            question="退款多久内可以申请？",
            selected_text=None,
            segment_text=None,
            meeting_title="退款规则评审",
            prior_segments=[],
            kb_result=ExplainKBSearchResult(hits=[_refund_hit()], kb_empty=False),
            llm_provider=provider,
        )

    result = _run(_go())
    assert result.answer_md.count("\n") == 2
    assert result.answer_md.splitlines()[1] == CITATION_UNVERIFIED_NOTE
    assert "[#99]" not in result.answer_md


# ---------------------------------------------------------------------------
# AC-2 — evidence consistency: amount / days / ratio / version (+ date, negation)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("topic", "source", "good", "bad"),
    [
        (
            "金额",
            "退款规则：单笔退款金额最高 500 元，超出部分需人工审核。",
            "退款规则：单笔退款金额最高 500 元 [#1]。",
            "退款规则：单笔退款金额最高 1000 元 [#1]。",
        ),
        (
            "天数",
            "用户签收商品后 7 天内可申请无理由退款。",
            "用户签收商品后 7 天内可申请无理由退款 [#1]。",
            "用户签收商品后 30 天内可申请无理由退款 [#1]。",
        ),
        (
            "比例",
            "已发货订单申请退款时按订单金额的 10% 收取手续费。",
            "已发货订单申请退款时按订单金额的 10% 收取手续费 [#1]。",
            "已发货订单申请退款时按订单金额的 20% 收取手续费 [#1]。",
        ),
        (
            "版本",
            "《退款规则》V2.0：本规则自发布之日起执行。",
            "《退款规则》V2.0 规定本规则自发布之日起执行 [#1]。",
            "《退款规则》V1.0 规定本规则自发布之日起执行 [#1]。",
        ),
        (
            "日期",
            "本规则自 2025-01-01 起生效。",
            "本规则自 2025-01-01 起生效 [#1]。",
            "本规则自 2026-01-01 起生效 [#1]。",
        ),
        (
            "否定",
            "定制类商品不支持 7 天无理由退货。",
            "定制类商品不支持 7 天无理由退货 [#1]。",
            "定制类商品支持 7 天无理由退货 [#1]。",
        ),
    ],
)
def test_ac2_amount_days_ratio_version_positive_negative_pairs(
    topic: str, source: str, good: str, bad: str
) -> None:
    """每个主题都有正反一对：事实一致保留编号，硬冲突不绑定并标待核对。"""
    citations = [_cite(1, snippet=source[:200])]

    good_result = validate_citation_references(good, citations, source_texts=[source])
    assert not good_result.flagged, topic
    assert good_result.text == good

    bad_result = validate_citation_references(bad, citations, source_texts=[source])
    assert bad_result.flagged, topic
    assert "[#1]" not in bad_result.text
    assert CITATION_UNVERIFIED_NOTE in bad_result.text


def test_ac2_claim_conflict_function_is_conservative_on_missing_evidence() -> None:
    assert claim_conflicts_with_source("本年度市场推广预算为 1000 元", "用户签收后 7 天内可申请无条件退款。") is True
    assert claim_conflicts_with_source("用户签收后 7 天内可申请无条件退款", "用户签收后 7 天内可申请无条件退款。") is False
    assert claim_conflicts_with_source("没有数字的中性描述", "用户签收后 7 天内可申请无条件退款。") is False


def test_ac2_only_refund_evidence_budget_conclusion_not_sourced() -> None:
    """反例主样本：仅有 7 天退款证据时，预算 1000 元的越界编号结论不能标成有据。"""
    result, _deltas = _run(_run_explain("本年度市场推广预算为 1000 元 [#99]。", [_refund_hit()]))
    final_relation = result.sections.relation
    assert "[#99]" not in final_relation
    assert "[#1]" not in final_relation
    assert CITATION_UNVERIFIED_NOTE in final_relation
    assert "预算" not in final_relation


def test_ac2_budget_claim_without_marker_is_not_auto_bound_to_refund() -> None:
    """同反例无编号版本：不得把「缺 [#1] 补出处」自动套到无支撑的预算结论上。"""
    result, _deltas = _run(_run_explain("本年度市场推广预算为 1000 元。", [_refund_hit()]))
    final_relation = result.sections.relation
    assert "[#1]" not in final_relation
    assert CITATION_UNVERIFIED_NOTE in final_relation


def test_ac2_valid_index_but_conflicting_amount_is_not_bound() -> None:
    """编号在范围内但数字与原文冲突：同样不能算有据。"""
    result, _deltas = _run(_run_explain("单笔退款金额最高 1000 元 [#1]。", [_refund_hit()]))
    final_relation = result.sections.relation
    assert "[#1]" not in final_relation
    assert CITATION_UNVERIFIED_NOTE in final_relation


# ---------------------------------------------------------------------------
# AC-1/AC-2 — ask path uses the same citation validity rule
# ---------------------------------------------------------------------------


def test_ask_path_out_of_range_citation_is_removed() -> None:
    provider = _ChunkedLLMProvider(["本年度市场推广预算为 1000 元 [#99]。"])

    async def _go() -> Any:
        return await stream_generate_ask_answer(
            question="预算可以报多少？",
            selected_text=None,
            segment_text=None,
            meeting_title="退款规则评审",
            prior_segments=[],
            kb_result=ExplainKBSearchResult(hits=[_refund_hit()], kb_empty=False),
            llm_provider=provider,
        )

    result = _run(_go())
    assert "[#99]" not in result.answer_md
    assert "[#1]" not in result.answer_md
    assert CITATION_UNVERIFIED_NOTE in result.answer_md


# ---------------------------------------------------------------------------
# AC-3 — persistence and cross-surface consistency (service + SQLite + reads)
# ---------------------------------------------------------------------------


class _AnyStyleProvider(_ChunkedLLMProvider):
    pass


def _make_service(tmp_path: Path, name: str) -> tuple[ExplainService, dict[str, Any]]:
    db = Database(tmp_path / name)
    db.initialize()
    settings_repo = SettingsRepository(db)
    meeting_repo = MeetingRepository(db)
    explain_repo = ExplainRepository(db)
    secret_store = InMemorySecretStore()
    registry = ProviderRegistry()
    emitted: list[tuple[str, dict[str, Any]]] = []

    async def _sink(event_type: str, payload: dict[str, Any]) -> None:
        emitted.append((event_type, payload))

    hits_box: dict[str, list[ExplainKBHit]] = {"hits": []}

    async def _kb_search(query: str, kb_ids: Any, title: str | None, top_k: int) -> ExplainKBSearchResult:
        return ExplainKBSearchResult(hits=list(hits_box["hits"]), kb_empty=False)

    service = ExplainService(
        explain_repo=explain_repo,
        meeting_repo=meeting_repo,
        settings_repo=settings_repo,
        secret_store=secret_store,
        provider_registry=registry,
        kb_search_fn=_kb_search,
        event_sink=_sink,
        enable_pause_timer=False,
    )
    return service, {
        "db": db,
        "settings_repo": settings_repo,
        "meeting_repo": meeting_repo,
        "explain_repo": explain_repo,
        "registry": registry,
        "emitted": emitted,
        "hits_box": hits_box,
    }


def _draft(meeting_id: str, utt_id: str) -> SegmentDraft:
    return SegmentDraft(
        meeting_id=meeting_id,
        speaker_id="spk_other",
        speaker_name="他人",
        speaker_color="#2563eb",
        start_ms=0,
        end_ms=2000,
        raw_text="用户签收后 7 天内可申请无条件退款，退款金额原路退回。",
        utterance_ids=[utt_id],
        trigger_reason="pause",
    )


def test_ac3_persisted_relation_is_same_across_event_repo_and_list_read(tmp_path: Path) -> None:
    """已净化终稿在 explain.done 事件、SQLite 持久化和列表读取（主窗/浮窗/历史共用）同值。"""
    service, ctx = _make_service(tmp_path, "w21_007_persist.db")
    ctx["meeting_repo"].create_meeting(
        meeting_id="mtg_w21_007", title="退款规则评审", kb_ids=[], source_mode="mock"
    )
    ctx["hits_box"]["hits"] = [_refund_hit()]
    provider = _ChunkedLLMProvider([_full_output("本年度市场推广预算为 1000 元 [#99]。")])
    ctx["registry"].resolve_llm = lambda *args, **kwargs: provider  # type: ignore[method-assign]

    async def _go() -> Any:
        seg = await service.enqueue_segment_draft(_draft("mtg_w21_007", "utt_w21_007"))
        await service.wait_for_meeting_tasks("mtg_w21_007", timeout_s=10.0)
        return seg

    seg = _run(_go())
    dones = [p for t, p in ctx["emitted"] if t == "explain.done"]
    assert len(dones) == 1
    done_relation = dones[0]["sections"]["relation"]
    assert "[#99]" not in done_relation and CITATION_UNVERIFIED_NOTE in done_relation

    loaded = ctx["explain_repo"].get_segment(seg.segment_id)
    assert loaded is not None and loaded.explanation is not None
    exp = loaded.explanation
    assert exp.relation_md == done_relation
    assert "[#99]" not in exp.content_md

    listed = service.list_meeting_segments("mtg_w21_007")[0].explanation
    assert listed is not None and listed.relation_md == done_relation
    assert listed.content_md == exp.content_md

    # Re-open the same SQLite file: persisted text is what all history reads see.
    db2 = Database(tmp_path / "w21_007_persist.db")
    db2.initialize()
    loaded2 = ExplainRepository(db2).get_segment(seg.segment_id)
    assert loaded2 is not None and loaded2.explanation is not None
    assert loaded2.explanation.relation_md == done_relation


def test_ac3_ask_answer_persisted_sanitized_too(tmp_path: Path) -> None:
    service, ctx = _make_service(tmp_path, "w21_007_ask_persist.db")
    ctx["meeting_repo"].create_meeting(
        meeting_id="mtg_w21_007_ask", title="退款规则评审", kb_ids=[], source_mode="mock"
    )
    ctx["hits_box"]["hits"] = [_refund_hit()]
    ctx["registry"].resolve_llm = lambda *args, **kwargs: _ChunkedLLMProvider(
        ["本年度市场推广预算为 1000 元 [#99]。"]
    )  # type: ignore[method-assign]

    async def _go() -> Any:
        qa = await service.ask_question("mtg_w21_007_ask", question="预算可以报多少？")
        await service.wait_all_tasks(timeout_s=10.0)
        return qa

    qa = _run(_go())
    qas = service.list_meeting_qas("mtg_w21_007_ask")
    assert len(qas) == 1
    assert qas[0].ask_id == qa.ask_id
    assert "[#99]" not in qas[0].answer_md
    assert CITATION_UNVERIFIED_NOTE in qas[0].answer_md
    done = [p for t, p in ctx["emitted"] if t == "ask.done"]
    assert done and done[0]["answer_md"] == qas[0].answer_md


def test_real_versioned_doc_header_echo_is_not_falsely_flagged() -> None:
    """真机回归：正文不含 V2.0 但标题/version 含 V2.0 时，复述 V2.0 不得误标待核对；错版本/错时长仍须拦截。"""
    hit = _hit(
        chunk_id="chk_order_timeout",
        doc_name="订单超时自动取消需求-V2.0.md",
        version="V2.0",
        heading_path="订单超时自动取消需求 V2.0 › 1. 超时时长规则",
        content="普通用户未支付订单30分钟自动取消，VIP会员延长至60分钟自动取消。",
    )
    good_relation = (
        "订单超时自动取消需求-V2.0.md (V2.0) › 1. 超时时长规则："
        "普通用户未支付订单30分钟自动取消，VIP会员延长至60分钟自动取消。 [#1]"
    )
    result, _deltas = _run(_run_explain(good_relation, [hit]))
    assert "[#1]" in result.sections.relation
    assert CITATION_UNVERIFIED_NOTE not in result.sections.relation

    # Ask path must behave identically when echoing the versioned document header
    provider_ask = _ChunkedLLMProvider([good_relation])

    async def _ask() -> Any:
        return await stream_generate_ask_answer(
            question="VIP会员订单超时时间是多久？",
            selected_text=None,
            segment_text=None,
            meeting_title="订单超时评审",
            prior_segments=[],
            kb_result=ExplainKBSearchResult(hits=[hit], kb_empty=False),
            llm_provider=provider_ask,
        )

    ask_res = _run(_ask())
    assert "[#1]" in ask_res.answer_md
    assert CITATION_UNVERIFIED_NOTE not in ask_res.answer_md

    # Wrong version V1.0 MUST still be flagged
    bad_ver = "订单超时自动取消需求-V1.0.md (V1.0)：普通用户30分钟自动取消 [#1]。"
    ver_res, _ = _run(_run_explain(bad_ver, [hit]))
    assert "[#1]" not in ver_res.sections.relation
    assert CITATION_UNVERIFIED_NOTE in ver_res.sections.relation

    # Wrong duration 90分钟 MUST still be flagged
    bad_dur = "普通用户未支付订单90分钟自动取消 [#1]。"
    dur_res, _ = _run(_run_explain(bad_dur, [hit]))
    assert "[#1]" not in dur_res.sections.relation
    assert CITATION_UNVERIFIED_NOTE in dur_res.sections.relation


def test_polarity_stem_absent_from_source_is_not_false_conflict() -> None:
    """原文根本未出现某极性词（如「支持」）时，结论写「不支持」不应被误判为极性冲突。"""
    assert (
        claim_conflicts_with_source(
            "系统不支持超时后继续支付",
            "普通用户未支付订单30分钟自动取消。",
        )
        is False
    )
    assert (
        claim_conflicts_with_source(
            "定制类商品支持7天无理由退货",
            "定制类商品不支持7天无理由退货。",
        )
        is True
    )


def test_multi_citation_clause_joint_evidence_not_falsely_flagged() -> None:
    """单分句同时引用多出处（[#2][#1]）时，跨来源事实合并支撑不得误标待核对；真冲突/越界仍须拦截。"""
    coupon_hit = _hit(
        chunk_id="chk_coupon",
        doc_name="订单超时自动取消需求-V2.0.md",
        version="V2.0",
        heading_path="订单超时自动取消需求 V2.0 › 2. 取消后联动处理",
        content="订单超时自动取消后，系统自动退还已使用的优惠券（含满减券，5分钟内退回原账户），并立刻同步释放锁定库存。",
    )
    timeout_hit = _hit(
        chunk_id="chk_timeout",
        doc_name="订单超时自动取消需求-V2.0.md",
        version="V2.0",
        heading_path="订单超时自动取消需求 V2.0 › 1. 超时时长规则",
        content="普通用户未支付订单30分钟自动取消，VIP会员延长至60分钟自动取消。",
    )

    # T2: the previous abbreviated claim omitted the unpaid-order condition.
    shortened = "普通用户30分钟自动取消并退还优惠券对应知识库[#2][#1]；"
    incomplete, _ = _run(_run_explain(shortened, [coupon_hit, timeout_hit]))
    assert incomplete.sections.relation == CITATION_UNVERIFIED_NOTE
    # Positive: distinct complete facts with their respective conditions.
    coupon_hit = _hit("chk_coupon", "订单取消后退还优惠券。")
    good_rel = "普通用户未支付订单30分钟自动取消并订单取消后退还优惠券[#2][#1]；"
    good_res, _ = _run(_run_explain(good_rel, [coupon_hit, timeout_hit]))
    assert "[#2]" in good_res.sections.relation
    assert "[#1]" in good_res.sections.relation
    assert CITATION_UNVERIFIED_NOTE not in good_res.sections.relation

    # Positive: two-quantity complementary synthesis (30分钟 from [#2], 5分钟 from [#1])
    coupon_hit = _hit("chk_coupon", "订单取消后在5分钟内退还优惠券。")
    two_qty_rel = "普通用户未支付订单30分钟自动取消并订单取消后在5分钟内退还优惠券[#2][#1]；"
    two_qty_res, _ = _run(_run_explain(two_qty_rel, [coupon_hit, timeout_hit]))
    assert "[#2]" in two_qty_res.sections.relation
    assert "[#1]" in two_qty_res.sections.relation
    assert CITATION_UNVERIFIED_NOTE not in two_qty_res.sections.relation

    # Negative: redundant/contradictory tag-along source (R9 invariant preserved)
    r9_c1 = _cite(1, snippet="退款期限为7天")
    r9_c2 = _cite(2, snippet="退款期限为30天")
    r9_res = validate_citation_references(
        "退款期限为30天 [#1][#2]", [r9_c1, r9_c2], source_texts=[r9_c1.snippet, r9_c2.snippet]
    )
    assert r9_res.unsupported_indices == (1,)
    assert "[#1]" not in r9_res.text
    assert "[#2]" not in r9_res.text and "30天" not in r9_res.text
    assert CITATION_UNVERIFIED_NOTE in r9_res.text

    # Negative: wrong quantity (45分钟) absent from both sources
    bad_qty_rel = two_qty_rel.replace("30分钟", "45分钟")
    bad_qty_res, _ = _run(_run_explain(bad_qty_rel, [coupon_hit, timeout_hit]))
    assert "[#1]" not in bad_qty_res.sections.relation
    assert "[#2]" not in bad_qty_res.sections.relation
    assert CITATION_UNVERIFIED_NOTE in bad_qty_res.sections.relation

    # Negative: mixed valid + out-of-range marker
    mixed_rel = "普通用户未支付订单30分钟自动取消 [#2][#99]。"
    mixed_res, _ = _run(_run_explain(mixed_rel, [coupon_hit, timeout_hit]))
    assert "[#99]" not in mixed_res.sections.relation
    assert CITATION_UNVERIFIED_NOTE in mixed_res.sections.relation

    # Negative: polarity conflict on one source while the other is silent on that stem
    c1 = _cite(1, snippet="定制商品不支持退货。")
    c2 = _cite(2, snippet="VIP会员60分钟取消。")
    pol_res = validate_citation_references(
        "定制商品支持60分钟退货 [#1][#2]。",
        [c1, c2],
        source_texts=["定制商品不支持退货。", "VIP会员60分钟取消。"],
    )
    assert pol_res.flagged is True
    assert CITATION_UNVERIFIED_NOTE in pol_res.text


