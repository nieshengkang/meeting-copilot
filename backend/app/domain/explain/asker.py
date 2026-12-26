"""In-meeting follow-up Q&A generator with RAG citations (Contract 04 §1.3, §3.5, §4.4).

Architectural boundary:
- Must NEVER import `app.domain.kb`, `app.domain.realtime`, `app.domain.session_state`, or `app.api.*`.
"""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass

from app.core.errors import AppError, ErrorCode
from app.providers.base import LLMProvider
from app.providers.mock import MockLLMProvider
from app.storage.explain_repo import CitationRecord, SegmentRecord

from .evidence import (
    CheckedFactStream,
    build_prompt_evidence,
    mock_quoted_answer,
)
from .explainer import (
    ExplainKBSearchResult,
    NO_KB_CONTENT_EMPTY_MSG,
    NO_KB_CONTENT_NO_HIT_MSG,
    build_citations,
    build_rolling_context,
)

AskDeltaFn = Callable[[str, bool], Awaitable[None]]
DEFAULT_ASK_TOTAL_TIMEOUT_MS = 60_000
MAX_ASK_OUTPUT_CHARS = 8_192


def _check_output_size(chars: int) -> None:
    if chars > MAX_ASK_OUTPUT_CHARS:
        raise AppError(
            code=ErrorCode.PROVIDER_UNREACHABLE, status_code=502,
            message="LLM follow-up exceeded the output limit",
            details={"reason": "ask_output_limit"},
        )


@dataclass(frozen=True)
class GeneratedAskAnswer:
    answer_md: str
    citations: list[CitationRecord]
    model: str
    provider: str
    is_mock: bool
    prompt_kb_block: str = ""
    usage_input_chars: int = 0
    usage_output_chars: int = 0
    verified_indices: tuple[int, ...] = ()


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
        "每条历史事实逐字摘录完整原句，保留主体和相邻限制条件。表格逐行写成一句，保留行键、条件、列名及原值，"
        "只用符合问题全部条件的行。句末标注对应 [#编号] 后再写句号。无法唯一核对时提示待核对。\n"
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
    total_deadline: float | None = None,
    on_delta: AskDeltaFn | None = None,
    on_usage_chars: Callable[[int, int], None] | None = None,
) -> GeneratedAskAnswer:
    """Stream a follow-up Q&A answer with RAG citations and anti-hallucination guarantees."""
    loop = asyncio.get_running_loop()
    if total_deadline is None:
        total_deadline = loop.time() + DEFAULT_ASK_TOTAL_TIMEOUT_MS / 1000

    def check_deadline() -> None:
        if loop.time() >= total_deadline:
            raise AppError(
                code=ErrorCode.PROVIDER_TIMEOUT, status_code=504,
                message="LLM follow-up total timeout",
            )
        task = asyncio.current_task()
        if task and task.cancelling():
            raise asyncio.CancelledError

    check_deadline()
    if not kb_result.hits:
        text = NO_KB_CONTENT_EMPTY_MSG if kb_result.kb_empty else NO_KB_CONTENT_NO_HIT_MSG
        simulated = llm_provider.is_mock or kb_result.is_mock
        if on_delta is not None:
            await on_delta(text, simulated)
        return GeneratedAskAnswer(
            answer_md=text, citations=[], provider="local_rule", model="", is_mock=simulated,
        )

    query_focus = f"{question} {selected_text}".strip() if selected_text else question
    citations = build_citations(
        kb_result.hits,
        query=query_focus,
        auxiliary_text=segment_text,
    )
    rolling_ctx = build_rolling_context(prior_segments)
    kb_block, windows = build_prompt_evidence(
        kb_result.hits, citations, query=query_focus, auxiliary_text=segment_text, is_ask=True,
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

    # The original card can carry a row key missing from a terse question.
    # Conflicting amounts must fail closed instead of choosing an arbitrary row.
    checked_context = " ".join(filter(None, (query_focus, segment_text)))
    guard = CheckedFactStream(citations, windows, question=checked_context)
    input_chars = sum(len(m["content"]) for m in messages)
    output_chars = 0
    published_chars = 0

    async def publish(deltas: Sequence[str]) -> None:
        # Rejection notices may be longer than the raw response.
        nonlocal published_chars
        published_chars += sum(map(len, deltas))
        _check_output_size(published_chars)
        if on_delta is not None:
            for delta in deltas:
                check_deadline()
                await on_delta(delta, llm_provider.is_mock)

    simulated = isinstance(llm_provider, MockLLMProvider)
    has_content = False
    # HTTP read timeouts are refreshed by SSE comments. Only text from the
    # model should refresh this deadline, including text still held by T3.
    check_deadline()
    iterator = llm_provider.stream_chat(messages, timeout_ms=timeout_ms, temperature=0.0).__aiter__()
    idle = max(0.001, timeout_ms / 1000)
    deadline = loop.time() + idle
    try:
        while True:
            check_deadline()
            try:
                if loop.time() >= deadline:
                    raise TimeoutError
                async with asyncio.timeout_at(min(deadline, total_deadline)):
                    piece = await anext(iterator)
                output_chars += len(piece or "")
                check_deadline()
                if loop.time() >= deadline:
                    raise TimeoutError
            except StopAsyncIteration:
                check_deadline()
                if loop.time() >= deadline:
                    raise AppError(
                        code=ErrorCode.PROVIDER_TIMEOUT, status_code=504,
                        message="LLM follow-up idle timeout",
                    )
                break
            except TimeoutError as exc:
                raise AppError(
                    code=ErrorCode.PROVIDER_TIMEOUT, status_code=504,
                    message="LLM follow-up idle timeout",
                ) from exc
            _check_output_size(output_chars)
            if not piece:
                continue
            if piece.strip():
                deadline = loop.time() + idle
            if simulated:
                continue
            has_content |= bool(piece.strip())
            await publish(guard.feed(piece))
    finally:
        if on_usage_chars is not None:
            on_usage_chars(input_chars, output_chars)
        close = getattr(iterator, "aclose", None)
        if close is not None:
            with contextlib.suppress(Exception):
                await close()

    check_deadline()
    if not simulated and not has_content:
        raise AppError(
            code=ErrorCode.PROVIDER_UNREACHABLE,
            status_code=502,
            message="LLM follow-up answer returned an empty response",
            details={"reason": "empty_response"},
        )
    tail = mock_quoted_answer(citations, windows) if simulated else ""
    await publish(guard.feed(tail, final=True))
    check_deadline()
    result = guard.result()
    return GeneratedAskAnswer(
        answer_md=result.text,
        citations=citations,
        model=llm_provider.model_name,
        provider=llm_provider.provider_name,
        is_mock=llm_provider.is_mock,
        prompt_kb_block=kb_block,
        usage_input_chars=input_chars,
        usage_output_chars=output_chars,
        verified_indices=result.verified_indices,
    )
