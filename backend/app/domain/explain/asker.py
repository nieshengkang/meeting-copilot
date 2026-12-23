"""In-meeting follow-up Q&A generator with RAG citations (Contract 04 §1.3, §3.5, §4.4).

Architectural boundary:
- Must NEVER import `app.domain.kb`, `app.domain.realtime`, `app.domain.session_state`, or `app.api.*`.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass

from app.core.errors import AppError, ErrorCode
from app.providers.base import LLMProvider
from app.providers.mock import MockLLMProvider
from app.storage.explain_repo import CitationRecord, SegmentRecord

from .evidence import (
    build_citation_source_text,
    build_prompt_kb_block,
    validate_citation_references,
)
from .explainer import (
    ExplainKBSearchResult,
    NO_KB_CONTENT_EMPTY_MSG,
    NO_KB_CONTENT_NO_HIT_MSG,
    build_citations,
    build_rolling_context,
)

AskDeltaFn = Callable[[str, bool], Awaitable[None]]


@dataclass(frozen=True)
class GeneratedAskAnswer:
    answer_md: str
    citations: list[CitationRecord]
    model: str
    provider: str
    is_mock: bool
    prompt_kb_block: str = ""


def _build_ask_messages(
    *,
    question: str,
    selected_text: str | None,
    segment_text: str | None,
    meeting_title: str,
    rolling_context: str,
    citations: Sequence[CitationRecord],
    kb_empty: bool,
    kb_block: str | None = None,
) -> list[dict[str, str]]:
    if kb_block is None:
        if citations:
            kb_block = "\n".join(
                f"[#{c.citation_index}] {c.doc_name} ({c.version}) › {c.heading_path}: {c.snippet}"
                for c in citations
            )
        else:
            kb_block = NO_KB_CONTENT_EMPTY_MSG if kb_empty else NO_KB_CONTENT_NO_HIT_MSG

    system_prompt = (
        "你是会议需求评审助手。会议上下文可能是多位远端参会者的多轮问答剧本，也可能残留单句内未切开的重叠抢话；"
        "请先判断谁提出疑问/诉求、谁给出确认/解答、哪些仍是未决争议，再结合知识库检索片段简洁清晰、严谨准确地回答用户的会中追问。\n"
        "1. 反幻觉铁律：只能依据知识库已命中的片段回答并标注 [#编号]；若知识库无命中，必须说明「知识库中未找到相关内容」，严禁编造。"
        "每条分句尽量只标注与该分句事实直接对应的单个 [#编号]，涉及多条片段时拆分为多个分句分别标注。\n"
        "2. 口径冲突披露铁律：若不同片段或章节对同一规则的边界条件、比较符号（如「低于/<」与「≤/小于等于」、「高于/>」与「≥/大于等于」）或阈值存在不一致，"
        "且该差异直接影响当前问题的结论（例如所问取值恰好落在冲突边界点上），严禁自行消解、合并或强行给出单一结论；必须分别引用出处 [#编号] 如实列出各方原文差异，并明确输出「文档口径存在冲突，需人工确认」。"
        "若差异仅属概述与细则补充且对当前取值的结论一致，则正常给出结论并可简注细则口径。\n"
        "3. 数值与区间边界核对：回答涉及具体数值或区间状态的问题时，先列出命中的完整区间定义与默认阈值（含上下界符号），再将目标数值逐项代入比对大小关系后给出结论。"
    )
    user_prompt = (
        f"会议主题：{meeting_title or '未命名会议'}\n"
        f"所在段原文：{segment_text or '无'}\n"
        f"划词选中内容：{selected_text or '无'}\n"
        f"会议滚动上下文：{rolling_context or '无'}\n"
        f"知识库检索结果：\n{kb_block}\n"
        f"用户追问：{question}"
    )
    return [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_prompt},
    ]


async def stream_generate_ask_answer(
    *,
    question: str,
    selected_text: str | None,
    segment_text: str | None,
    meeting_title: str,
    prior_segments: Sequence[SegmentRecord],
    kb_result: ExplainKBSearchResult,
    llm_provider: LLMProvider,
    timeout_ms: int = 15000,
    on_delta: AskDeltaFn | None = None,
) -> GeneratedAskAnswer:
    """Stream a follow-up Q&A answer with RAG citations and anti-hallucination guarantees."""
    query_focus = f"{question} {selected_text}".strip() if selected_text else question
    citations = build_citations(
        kb_result.hits,
        query=query_focus,
        auxiliary_text=segment_text,
    )
    rolling_ctx = build_rolling_context(prior_segments)
    kb_block = build_prompt_kb_block(
        kb_result.hits,
        citations,
        query=query_focus,
        auxiliary_text=segment_text,
        kb_empty=kb_result.kb_empty,
        no_hit_msg=NO_KB_CONTENT_NO_HIT_MSG,
        empty_msg=NO_KB_CONTENT_EMPTY_MSG,
        top_rich_count=3,
        rich_max_chars=720,
        tail_max_chars=160,
        tail_surplus_max_chars=480,
        total_budget_chars=2700,
    )

    messages = _build_ask_messages(
        question=question,
        selected_text=selected_text,
        segment_text=segment_text,
        meeting_title=meeting_title,
        rolling_context=rolling_ctx,
        citations=citations,
        kb_empty=kb_result.kb_empty,
        kb_block=kb_block,
    )

    if isinstance(llm_provider, MockLLMProvider):
        # Still consume stream_chat so any custom wrapper/delay hook executes
        async for _ in llm_provider.stream_chat(messages, timeout_ms=timeout_ms, temperature=0.0):
            pass
        answer_md = MockLLMProvider.build_ask_answer(
            question=question,
            selected_text=selected_text,
            segment_text=segment_text,
            kb_hits=citations,
            kb_empty=kb_result.kb_empty,
        )
        mid = max(1, len(answer_md) // 2)
        deltas = [answer_md[:mid], answer_md[mid:]]
        if on_delta is not None:
            for d in deltas:
                if d:
                    await on_delta(d, True)
    else:
        streamed_parts: list[str] = []
        async for piece in llm_provider.stream_chat(
            messages, timeout_ms=timeout_ms, temperature=0.0
        ):
            if piece:
                streamed_parts.append(piece)
                if on_delta is not None:
                    await on_delta(piece, llm_provider.is_mock)
        answer_md = "".join(streamed_parts).strip()
        if not answer_md:
            # M21-BE-001: a real provider that yields no usable text is an explicit failure.
            # Never substitute the deterministic Mock answer (that would be is_mock=false template).
            raise AppError(
                code=ErrorCode.PROVIDER_UNREACHABLE,
                status_code=502,
                message="LLM follow-up answer returned an empty response",
                details={"reason": "empty_response"},
            )

        # M21-BE-007 / R9: validate citation references even when citations is empty so
        # fabricated markers like [#99] are never left verbatim in zero-evidence answers.
        citation_audit = validate_citation_references(
            answer_md,
            citations,
            source_texts=[build_citation_source_text(hit) for hit in kb_result.hits],
        )
        answer_md = citation_audit.text

    return GeneratedAskAnswer(
        answer_md=answer_md,
        citations=citations,
        model=llm_provider.model_name,
        provider=llm_provider.provider_name,
        is_mock=llm_provider.is_mock,
        prompt_kb_block=kb_block,
    )
