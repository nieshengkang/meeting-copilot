"""RAG four-section explainer with anti-hallucination & verbosity enforcement (Contract 04 §1.2).

Architectural boundary:
- Must NEVER import `app.domain.kb`, `app.domain.realtime`, `app.domain.session_state`, or `app.api.*`.
"""

from __future__ import annotations

import json
import re
import time
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from typing import Literal

from app.providers.base import LLMProvider
from app.providers.mock import MockLLMProvider
from app.storage.explain_repo import CitationRecord, SegmentRecord

from .evidence import build_prompt_kb_block, build_ui_snippet, extract_query_terms

VerbosityLevel = Literal["concise", "standard", "detailed"]
ExplainSectionKey = Literal["talk", "logic", "relation", "questions"]

NO_KB_CONTENT_EMPTY_MSG = "知识库中未找到相关内容（导入 PRD 可获得历史对比）"
NO_KB_CONTENT_NO_HIT_MSG = "知识库中未找到相关内容"


@dataclass(frozen=True)
class ExplainKBHit:
    chunk_id: str
    doc_id: str
    kb_id: str
    doc_name: str
    version: str
    heading_path: str
    content: str
    score: float


@dataclass(frozen=True)
class ExplainKBSearchResult:
    hits: list[ExplainKBHit]
    kb_empty: bool = False


KBSearchFn = Callable[
    [str, Sequence[str] | None, str | None, int],
    Awaitable[ExplainKBSearchResult],
]

ExplainDeltaFn = Callable[[ExplainSectionKey, str, bool], Awaitable[None]]


@dataclass(frozen=True)
class ExplainSections:
    talk: str
    logic: str
    relation: str
    questions: str

    def to_dict(self) -> dict[str, str]:
        return {
            "talk": self.talk,
            "logic": self.logic,
            "relation": self.relation,
            "questions": self.questions,
        }


@dataclass(frozen=True)
class GeneratedExplanation:
    verbosity: VerbosityLevel
    sections: ExplainSections
    content_md: str
    citations: list[CitationRecord]
    model: str
    provider: str
    is_mock: bool
    latency_ms: int
    prompt_kb_block: str = ""


def make_snippet(
    content: str,
    max_chars: int = 160,
    *,
    query: str | None = None,
    auxiliary_text: str | None = None,
) -> str:
    if query or auxiliary_text:
        return build_ui_snippet(
            content,
            query=query,
            max_chars=max_chars,
            auxiliary_text=auxiliary_text,
        )
    cleaned = re.sub(r"\s+", " ", (content or "").strip())
    if len(cleaned) <= max_chars:
        return cleaned
    return cleaned[:max_chars].rstrip() + "..."


def build_citations(
    hits: Sequence[ExplainKBHit],
    *,
    max_snippet_chars: int = 200,
    query: str | None = None,
    auxiliary_text: str | None = None,
) -> list[CitationRecord]:
    """Convert top KB search hits into 1-indexed Contract 04 CitationRecords."""
    if not hits:
        return []
    terms = (
        extract_query_terms(query, auxiliary_text=auxiliary_text)
        if (query or auxiliary_text)
        else None
    )
    return [
        CitationRecord(
            citation_index=idx,
            chunk_id=hit.chunk_id,
            doc_id=hit.doc_id,
            kb_id=hit.kb_id,
            doc_name=hit.doc_name,
            version=hit.version,
            heading_path=hit.heading_path,
            snippet=(
                build_ui_snippet(hit.content, max_chars=max_snippet_chars, terms=terms)
                if terms is not None
                else make_snippet(hit.content, max_chars=max_snippet_chars)
            ),
            score=round(float(hit.score), 6),
        )
        for idx, hit in enumerate(hits, start=1)
    ]


def build_rolling_context(
    prior_segments: Sequence[SegmentRecord],
    *,
    max_chars: int = 600,
) -> str:
    """Assemble recent 3 segments' raw text + earlier segments' rolling summary within ~600 chars."""
    if not prior_segments or max_chars <= 0:
        return ""

    recent = list(prior_segments[-3:])
    earlier = list(prior_segments[:-3])

    recent_lines = [
        f"[{seg.speaker_name}] {seg.raw_text.strip()}"
        for seg in recent
        if seg.raw_text.strip()
    ]
    recent_block = "\n".join(recent_lines)

    if not earlier:
        return recent_block[:max_chars]

    earlier_points: list[str] = []
    for seg in earlier[-8:]:
        txt = seg.raw_text.strip()
        if txt:
            short = txt[:32] + ("…" if len(txt) > 32 else "")
            earlier_points.append(f"{seg.speaker_name}:{short}")

    summary_prefix = "【前序摘要】" + "；".join(earlier_points)
    combined = f"{summary_prefix}\n【最近发言】\n{recent_block}" if recent_block else summary_prefix
    if len(combined) <= max_chars:
        return combined

    # Prioritize preserving the most recent segments while trimming the summary prefix
    if len(recent_block) >= max_chars:
        return recent_block[-max_chars:]
    budget = max(0, max_chars - len(recent_block) - 1)
    if budget <= 10:
        return recent_block[:max_chars]
    return f"{summary_prefix[:budget]}\n{recent_block}"


def format_explanation_markdown(
    sections: ExplainSections,
    verbosity: VerbosityLevel,
) -> str:
    """Format the 4 (or 2 in concise mode) explanation sections into Contract 04 markdown."""
    if verbosity == "concise":
        return (
            f"### 🗣 他在说什么\n{sections.talk}\n\n"
            f"### ❓ 你可以问\n{sections.questions}"
        )
    return (
        f"### 🗣 他在说什么\n{sections.talk}\n\n"
        f"### 🧩 业务逻辑\n{sections.logic}\n\n"
        f"### 📚 和以往需求的关系\n{sections.relation}\n\n"
        f"### ❓ 你可以问\n{sections.questions}"
    )


def _build_explain_messages(
    *,
    raw_text: str,
    speaker_name: str,
    meeting_title: str,
    rolling_context: str,
    citations: Sequence[CitationRecord],
    kb_empty: bool,
    verbosity: VerbosityLevel,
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
        "你是会议需求评审助手（业务翻译官）。输入可能包含多位远端参会者的多轮问答剧本"
        "（形如「[角色]：内容」），也可能残留单句内未切开的重叠抢话或反问。"
        "请先辨析「谁提出疑问/诉求、谁给出确认/解答、哪些仍是未决争议」，再翻译成大白话，输出 JSON 对象，"
        "包含键 talk, logic, relation, questions。\n"
        "反幻觉铁律：relation 区块只能依据提供的知识库检索片段并标注 [#编号]；"
        "若知识库无命中，relation 必须原样输出「知识库中未找到相关内容」。"
    )
    user_prompt = (
        f"会议主题：{meeting_title or '未命名会议'}\n"
        f"主说话人：{speaker_name}（原文中可能包含其他参会者）\n"
        f"详略档位：{verbosity}\n"
        f"前序上下文：{rolling_context or '无'}\n"
        f"知识库检索结果：\n{kb_block}\n"
        f"当前发言原文：{raw_text}"
    )
    return [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_prompt},
    ]


_HEADING_SPLIT_RE = re.compile(
    r"###\s*(?:[🗣🧩📚❓]\s*)?(他在说什么|业务逻辑|和以往需求的关系|你可以问)\s*\n?",
    flags=re.MULTILINE,
)


def _parse_llm_sections_output(
    raw_output: str,
    *,
    fallback_sections: dict[str, str],
) -> dict[str, str]:
    cleaned = raw_output.strip()
    if not cleaned:
        return dict(fallback_sections)

    # 1. Try JSON object (with optional markdown code fence)
    json_candidate = cleaned
    if json_candidate.startswith("```"):
        json_candidate = re.sub(r"^```(?:json)?\s*|\s*```$", "", json_candidate).strip()
    if json_candidate.startswith("{") and json_candidate.endswith("}"):
        try:
            parsed = json.loads(json_candidate)
            if isinstance(parsed, dict) and any(
                k in parsed for k in ("talk", "logic", "relation", "questions")
            ):
                return {
                    "talk": str(parsed.get("talk") or fallback_sections["talk"]).strip(),
                    "logic": str(parsed.get("logic") or fallback_sections["logic"]).strip(),
                    "relation": str(parsed.get("relation") or fallback_sections["relation"]).strip(),
                    "questions": str(parsed.get("questions") or fallback_sections["questions"]).strip(),
                }
        except json.JSONDecodeError:
            pass

    # 2. Try Markdown headings (### 🗣 他在说什么 / ### 🧩 业务逻辑 / ...)
    parts = _HEADING_SPLIT_RE.split(cleaned)
    if len(parts) >= 3:
        extracted: dict[str, str] = {}
        heading_map = {
            "他在说什么": "talk",
            "业务逻辑": "logic",
            "和以往需求的关系": "relation",
            "你可以问": "questions",
        }
        idx = 1
        while idx + 1 < len(parts):
            title = parts[idx].strip()
            body = parts[idx + 1].strip()
            key = heading_map.get(title)
            if key and body:
                extracted[key] = body
            idx += 2
        if extracted:
            return {
                "talk": extracted.get("talk") or fallback_sections["talk"],
                "logic": extracted.get("logic") or fallback_sections["logic"],
                "relation": extracted.get("relation") or fallback_sections["relation"],
                "questions": extracted.get("questions") or fallback_sections["questions"],
            }

    # 3. Fallback: treat plain text output as `talk`
    result = dict(fallback_sections)
    result["talk"] = cleaned
    return result


def _split_for_delta_stream(text: str) -> list[str]:
    if not text:
        return []
    if len(text) <= 12:
        return [text]
    mid = len(text) // 2
    return [text[:mid], text[mid:]]


async def stream_generate_explanation(
    *,
    raw_text: str,
    speaker_name: str,
    meeting_title: str,
    prior_segments: Sequence[SegmentRecord],
    kb_result: ExplainKBSearchResult,
    verbosity: VerbosityLevel,
    llm_provider: LLMProvider,
    timeout_ms: int = 15000,
    on_delta: ExplainDeltaFn | None = None,
) -> GeneratedExplanation:
    """Generate a 4-section RAG explanation, enforcing anti-hallucination & verbosity rules."""
    start = time.perf_counter()
    citations = build_citations(kb_result.hits, query=raw_text)
    rolling_ctx = build_rolling_context(prior_segments)
    kb_block = build_prompt_kb_block(
        kb_result.hits,
        citations,
        query=raw_text,
        kb_empty=kb_result.kb_empty,
        no_hit_msg=NO_KB_CONTENT_NO_HIT_MSG,
        empty_msg=NO_KB_CONTENT_EMPTY_MSG,
        top_rich_count=3,
        rich_max_chars=550,
        tail_max_chars=140,
        total_budget_chars=2150,
    )

    fallback_sections = MockLLMProvider.build_explain_sections(
        raw_text=raw_text,
        speaker_name=speaker_name,
        meeting_title=meeting_title,
        kb_hits=citations,
        kb_empty=kb_result.kb_empty,
    )
    if verbosity == "detailed":
        fallback_sections["logic"] = (
            fallback_sections["logic"]
            + "\n- 详细实现关注点：建议核对状态机幂等性、监控埋点与灰度开关策略"
        )

    messages = _build_explain_messages(
        raw_text=raw_text,
        speaker_name=speaker_name,
        meeting_title=meeting_title,
        rolling_context=rolling_ctx,
        citations=citations,
        kb_empty=kb_result.kb_empty,
        verbosity=verbosity,
        kb_block=kb_block,
    )

    # Always drive `llm_provider.stream_chat` so timeout / concurrency / custom mock hooks execute
    raw_chunks: list[str] = []
    async for piece in llm_provider.stream_chat(messages, timeout_ms=timeout_ms):
        if piece:
            raw_chunks.append(piece)

    if isinstance(llm_provider, MockLLMProvider):
        resolved = fallback_sections
    else:
        resolved = _parse_llm_sections_output(
            "".join(raw_chunks),
            fallback_sections=fallback_sections,
        )

    # Anti-Hallucination Iron Rule (Contract 04 §1.2 & AC-4):
    # When KB has 0 hits, relation MUST contain "知识库中未找到相关内容" and citations MUST be []
    if not citations:
        mandatory_no_hit = (
            NO_KB_CONTENT_EMPTY_MSG if kb_result.kb_empty else NO_KB_CONTENT_NO_HIT_MSG
        )
        if NO_KB_CONTENT_NO_HIT_MSG not in resolved["relation"]:
            resolved["relation"] = mandatory_no_hit
        elif kb_result.kb_empty and NO_KB_CONTENT_EMPTY_MSG not in resolved["relation"]:
            resolved["relation"] = mandatory_no_hit
    else:
        # Ensure at least [#1] citation reference is present when hits exist
        if "[#1]" not in resolved["relation"]:
            first = citations[0]
            resolved["relation"] = (
                f"{resolved['relation'].rstrip()}（关联出处：{first.doc_name} › {first.heading_path} [#1]）"
            )

    # Verbosity Iron Rule (Contract 04 §1.2 & AC-4):
    # `concise` outputs ONLY `talk` and `questions` (`logic` and `relation` are strictly "")
    if verbosity == "concise":
        sections = ExplainSections(
            talk=resolved["talk"],
            logic="",
            relation="",
            questions=resolved["questions"],
        )
        active_keys: tuple[ExplainSectionKey, ...] = ("talk", "questions")
    else:
        sections = ExplainSections(
            talk=resolved["talk"],
            logic=resolved["logic"],
            relation=resolved["relation"],
            questions=resolved["questions"],
        )
        active_keys = ("talk", "logic", "relation", "questions")

    if on_delta is not None:
        sec_map = sections.to_dict()
        for sec_key in active_keys:
            for delta_piece in _split_for_delta_stream(sec_map[sec_key]):
                await on_delta(sec_key, delta_piece, llm_provider.is_mock)

    content_md = format_explanation_markdown(sections, verbosity)
    latency_ms = max(1, int((time.perf_counter() - start) * 1000))

    return GeneratedExplanation(
        verbosity=verbosity,
        sections=sections,
        content_md=content_md,
        citations=citations,
        model=llm_provider.model_name,
        provider=llm_provider.provider_name,
        is_mock=llm_provider.is_mock,
        latency_ms=latency_ms,
        prompt_kb_block=kb_block,
    )
