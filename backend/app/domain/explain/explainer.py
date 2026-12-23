"""RAG four-section explainer with anti-hallucination & verbosity enforcement (Contract 04 §1.2).

Architectural boundary:
- Must NEVER import `app.domain.kb`, `app.domain.realtime`, `app.domain.session_state`, or `app.api.*`.

Streaming (CCR-009, 2026-12-12):
- The LLM is asked to emit plain text with explicit section markers
  (`<<<TALK>>> ... <<<LOGIC>>> ... <<<RELATION>>> ... <<<QUESTIONS>>> ...`).
- Tokens are split incrementally: as soon as a section marker is recognized its content is
  pushed through `on_delta`; a partial marker split across tokens is held back until it resolves.
- `explain.delta` payloads are provisional; the authoritative final sections are returned in
  `GeneratedExplanation` (persisted and broadcast as `explain.done`).
- If the model ignores the markers (JSON / Markdown headings / plain text), the raw output is
  buffered and parsed by the legacy parser, then emitted section by section.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import re
import time
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from typing import Literal, NoReturn, cast

from app.core.errors import AppError, ErrorCode
from app.providers.base import LLMProvider
from app.providers.mock import MockLLMProvider
from app.storage.explain_repo import CitationRecord, SegmentRecord

from .evidence import (
    CITATION_UNVERIFIED_NOTE,
    build_citation_source_text,
    build_prompt_kb_block,
    build_ui_snippet,
    claim_conflicts_with_source,
    extract_query_terms,
    find_citation_indices,
    validate_citation_references,
)

VerbosityLevel = Literal["concise", "standard", "detailed"]
ExplainSectionKey = Literal["talk", "logic", "relation", "questions"]

NO_KB_CONTENT_EMPTY_MSG = "知识库中未找到相关内容（导入 PRD 可获得历史对比）"
NO_KB_CONTENT_NO_HIT_MSG = "知识库中未找到相关内容"

SECTION_KEYS: tuple[ExplainSectionKey, ...] = ("talk", "logic", "relation", "questions")
SECTION_MARKERS: dict[ExplainSectionKey, str] = {
    "talk": "<<<TALK>>>",
    "logic": "<<<LOGIC>>>",
    "relation": "<<<RELATION>>>",
    "questions": "<<<QUESTIONS>>>",
}

# Marker grammar: `<<<KEY>>>` with at most one space on each side, case-insensitive.
_MARKER_RE = re.compile(r"<<<( ?)(TALK|LOGIC|RELATION|QUESTIONS)( ?)>>>", re.IGNORECASE)
_MARKER_VARIANTS: tuple[str, ...] = tuple(
    f"<<<{left}{name}{right}>>>"
    for name in sorted({key.upper() for key in SECTION_KEYS} | {key.lower() for key in SECTION_KEYS})
    for left in ("", " ")
    for right in ("", " ")
)
_MAX_MARKER_LEN = max(len(variant) for variant in _MARKER_VARIANTS)
# Case-insensitive holdback: `_MARKER_RE` accepts any casing, so a partial marker must be
# matched case-insensitively as well (otherwise `<<<Log` + `ic>>>` leaks the marker as text).
_MARKER_VARIANTS_UPPER: tuple[str, ...] = tuple(variant.upper() for variant in _MARKER_VARIANTS)
# Text emitted before the first marker is treated as preamble and ignored in marked mode.
# Beyond this limit we stop waiting for a marker and degrade to legacy parsing.
_PREAMBLE_LIMIT_CHARS = 512
# Chunk size used when a section cannot be streamed (Mock provider / legacy output formats).
_DELTA_CHUNK_CHARS = 24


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


def _active_section_keys(verbosity: VerbosityLevel) -> tuple[ExplainSectionKey, ...]:
    """Sections allowed to appear in deltas / final output for the given verbosity."""
    if verbosity == "concise":
        return ("talk", "questions")
    return SECTION_KEYS


def _raise_empty_explanation_response() -> NoReturn:
    raise AppError(
        code=ErrorCode.PROVIDER_UNREACHABLE,
        status_code=502,
        message="LLM explanation returned an empty response",
        details={"reason": "empty_response"},
    )


def _validate_explanation_sections(
    sections: dict[str, str],
    *,
    active_keys: tuple[ExplainSectionKey, ...],
    has_citations: bool,
) -> None:
    """Reject a real (non-mock) explanation whose required sections are missing.

    `relation` is only required when the prompt actually contains KB evidence: with zero
    citations the system-designated no-hit text is authoritative and replaces the block.
    """
    missing = [
        key
        for key in active_keys
        if not (key == "relation" and not has_citations)
        and not (sections.get(key) or "").strip()
    ]
    if missing:
        raise AppError(
            code=ErrorCode.PROVIDER_UNREACHABLE,
            status_code=502,
            message="LLM explanation response is missing required sections: " + ", ".join(missing),
            details={"reason": "missing_sections", "missing": missing},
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

    marker_order = " → ".join(SECTION_MARKERS[key] for key in _active_section_keys(verbosity))
    system_prompt = (
        "你是会议需求评审助手（业务翻译官）。输入可能包含多位远端参会者的多轮问答剧本"
        "（形如「[角色]：内容」），也可能残留单句内未切开的重叠抢话或反问。"
        "请先辨析「谁提出疑问/诉求、谁给出确认/解答、哪些仍是未决争议」，再翻译成大白话。\n"
        "输出格式（必须严格遵守）：按固定顺序输出纯文本，每个区块以标记开头，依次为 "
        f"{marker_order}；标记之后只写该区块正文，不要输出 JSON、Markdown 标题、代码块围栏或任何额外说明。\n"
        "反幻觉铁律：relation 区块只能依据提供的知识库检索片段并标注 [#编号]；"
        "若知识库无命中，relation 必须原样输出「知识库中未找到相关内容」。"
        "每条分句只标注与该分句事实直接对应的单个 [#编号]；若同时涉及多条知识库片段，请拆分为多个用分号隔开的分句分别标注。"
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


def _find_marker(text: str) -> tuple[int, int, ExplainSectionKey] | None:
    """Return `(start, end, section_key)` of the first complete marker in `text`."""
    match = _MARKER_RE.search(text)
    if match is None:
        return None
    return match.start(), match.end(), cast(ExplainSectionKey, match.group(2).lower())


def _partial_marker_suffix_len(text: str) -> int:
    """Length of the longest suffix that could still grow into a complete marker."""
    tail = text[-_MAX_MARKER_LEN:]
    if "<" not in tail:
        return 0
    for size in range(len(tail), 0, -1):
        suffix = tail[-size:]
        suffix_upper = suffix.upper()
        if any(variant.startswith(suffix_upper) for variant in _MARKER_VARIANTS_UPPER):
            return size
    return 0


class IncrementalSectionSplitter:
    """Incrementally split marked LLM output into per-section deltas (CCR-009).

    - `feed(chunk)` returns `(section_key, delta)` pairs that are safe to emit immediately;
    - a marker split across tokens is held back until it resolves (or the stream ends);
    - if no marker ever appears, the splitter degrades to `legacy` mode and keeps the raw
      text so the caller can fall back to JSON / Markdown / plain-text parsing.
    """

    def __init__(self) -> None:
        self._mode: Literal["detect", "marked", "legacy"] = "detect"
        self._raw = ""
        self._pending = ""
        self._current: ExplainSectionKey | None = None
        self._sections: dict[str, str] = {}
        self._emitted: dict[str, int] = {}

    @property
    def mode(self) -> str:
        """`detect` (no marker yet) / `marked` / `legacy` (no markers, use fallback parser)."""
        return self._mode

    @property
    def raw_text(self) -> str:
        """Buffered output for legacy parsing (`detect` / `legacy` mode; preamble only once marked)."""
        return self._raw

    @property
    def sections(self) -> dict[str, str]:
        """Raw (unstripped) content collected per section in marked mode."""
        return dict(self._sections)

    def feed(self, chunk: str) -> list[tuple[ExplainSectionKey, str]]:
        if not chunk:
            return []
        if self._mode == "legacy":
            self._raw += chunk
            return []
        if self._mode == "detect":
            self._raw += chunk
            found = _find_marker(self._raw)
            if found is None:
                if len(self._raw) > _PREAMBLE_LIMIT_CHARS:
                    self._mode = "legacy"
                return []
            start, end, key = found
            preamble, rest = self._raw[:start], self._raw[end:]
            self._mode = "marked"
            self._current = key
            self._raw = preamble
            return self._consume_marked(rest)
        return self._consume_marked(chunk)

    def finish(self) -> list[tuple[ExplainSectionKey, str]]:
        """Flush text held back as a possible partial marker at end of stream."""
        if self._mode != "marked":
            return []
        pending, self._pending = self._pending, ""
        self._append_to_current(pending)
        return self._emit_current()

    def _consume_marked(self, text: str) -> list[tuple[ExplainSectionKey, str]]:
        emitted: list[tuple[ExplainSectionKey, str]] = []
        self._pending += text
        while True:
            found = _find_marker(self._pending)
            if found is None:
                break
            start, end, key = found
            if start > 0:
                self._append_to_current(self._pending[:start])
                emitted.extend(self._emit_current())
            self._current = key
            self._pending = self._pending[end:]

        if self._pending:
            hold = _partial_marker_suffix_len(self._pending)
            safe_text = self._pending[: len(self._pending) - hold]
            self._pending = self._pending[len(self._pending) - hold :]
            self._append_to_current(safe_text)
            emitted.extend(self._emit_current())
        return emitted

    def _append_to_current(self, content: str) -> None:
        if not content or self._current is None:
            return
        self._sections[self._current] = self._sections.get(self._current, "") + content

    def _emit_current(self) -> list[tuple[ExplainSectionKey, str]]:
        """Emit the not-yet-emitted content of the current section, without outer whitespace.

        Leading whitespace is skipped and trailing whitespace is held back until more content
        arrives (or the section ends), so the concatenated deltas equal the stripped section.
        """
        if self._current is None:
            return []
        content = self._sections.get(self._current, "")
        start = self._emitted.get(self._current, 0)
        if start == 0:
            start = len(content) - len(content.lstrip())
        safe_end = len(content.rstrip())
        if safe_end <= start:
            return []
        self._emitted[self._current] = safe_end
        return [(self._current, content[start:safe_end])]


_HEADING_SPLIT_RE = re.compile(
    r"###\s*(?:[🗣🧩📚❓]\s*)?(他在说什么|业务逻辑|和以往需求的关系|你可以问)\s*\n?",
    flags=re.MULTILINE,
)


def _parse_llm_sections_output(raw_output: str) -> dict[str, str] | None:
    """Parse legacy (non-marker) LLM output into sections without any template fallback.

    Returns None when the text has no recognizable structured shape (parse failure). Only what
    the model actually produced is returned; missing keys stay empty so the caller's section
    validation can fail explicitly instead of filling in Mock template text.
    """
    cleaned = raw_output.strip()
    if not cleaned:
        return None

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
                    "talk": str(parsed.get("talk") or "").strip(),
                    "logic": str(parsed.get("logic") or "").strip(),
                    "relation": str(parsed.get("relation") or "").strip(),
                    "questions": str(parsed.get("questions") or "").strip(),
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
                "talk": extracted.get("talk", ""),
                "logic": extracted.get("logic", ""),
                "relation": extracted.get("relation", ""),
                "questions": extracted.get("questions", ""),
            }

    # 3. No recognizable structured shape: a plain text answer is not a complete explanation.
    return None


def _chunk_for_delta_stream(text: str, max_chars: int = _DELTA_CHUNK_CHARS) -> list[str]:
    """Split non-streamable section text into consecutive deltas without losing characters."""
    if not text:
        return []
    step = max(1, int(max_chars))
    return [text[idx : idx + step] for idx in range(0, len(text), step)]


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
    idle_timeout_ms: int | None = None,
) -> GeneratedExplanation:
    """Generate a 4-section RAG explanation, enforcing anti-hallucination & verbosity rules.

    Deltas are pushed through `on_delta` while tokens arrive (marked output format). The
    returned `GeneratedExplanation` carries the authoritative final sections. An idle timeout
    (`idle_timeout_ms`, defaulting to `timeout_ms`) aborts the stream when no token arrives
    for that long; the total duration cap is enforced by the caller.
    """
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

    active_keys = _active_section_keys(verbosity)
    is_mock_provider = isinstance(llm_provider, MockLLMProvider)
    fallback_sections: dict[str, str] = {}
    if is_mock_provider:
        # Mock template content exists for EXPLICIT mock providers only. A real provider
        # path must never call MockLLMProvider content builders (M21-BE-001 AC-3).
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

    resolved_idle_ms = int(timeout_ms if idle_timeout_ms is None else idle_timeout_ms)
    idle_timeout_s = max(0.001, resolved_idle_ms / 1000.0)
    splitter = IncrementalSectionSplitter()
    streamed_keys: set[str] = set()

    mandatory_no_hit = (
        NO_KB_CONTENT_EMPTY_MSG if kb_result.kb_empty else NO_KB_CONTENT_NO_HIT_MSG
    )

    async def _push_streamed(section_key: ExplainSectionKey, delta: str) -> None:
        if section_key not in active_keys or not delta.strip():
            return
        if section_key == "relation" and not citations:
            # Anti-hallucination iron rule (SSOT §4.3): with zero citations the authoritative
            # `relation` is always the mandatory no-hit message, so the model's raw relation
            # text (which may be fabricated) is never streamed. Emit the authoritative text
            # once, in place, and drop any further relation deltas.
            if "relation" in streamed_keys:
                return
            streamed_keys.add("relation")
            if on_delta is not None:
                await on_delta("relation", mandatory_no_hit, llm_provider.is_mock)
            return
        streamed_keys.add(section_key)
        if on_delta is not None:
            await on_delta(section_key, delta, llm_provider.is_mock)

    # Always drive `llm_provider.stream_chat` so timeout / concurrency / custom mock hooks execute
    iterator = llm_provider.stream_chat(messages, timeout_ms=timeout_ms).__aiter__()
    try:
        while True:
            try:
                piece = await asyncio.wait_for(iterator.__anext__(), timeout=idle_timeout_s)
            except StopAsyncIteration:
                break
            except asyncio.TimeoutError as exc:
                raise AppError(
                    code=ErrorCode.EXPLAIN_TIMEOUT,
                    status_code=504,
                    message=f"LLM explanation idle timeout: no token for {resolved_idle_ms}ms",
                    details={"idle_timeout_ms": resolved_idle_ms},
                ) from exc
            if not piece or is_mock_provider:
                # Mock LLM output is deterministic and comes from `fallback_sections`
                continue
            for section_key, delta in splitter.feed(piece):
                await _push_streamed(section_key, delta)
    finally:
        aclose = getattr(iterator, "aclose", None)
        if aclose is not None:
            with contextlib.suppress(Exception):
                await aclose()

    if is_mock_provider:
        resolved = dict(fallback_sections)
    elif splitter.mode == "marked":
        for section_key, delta in splitter.finish():
            await _push_streamed(section_key, delta)
        parsed_sections = splitter.sections
        if not any((value or "").strip() for value in parsed_sections.values()):
            _raise_empty_explanation_response()
        _validate_explanation_sections(
            parsed_sections,
            active_keys=active_keys,
            has_citations=bool(citations),
        )
        resolved = {key: (parsed_sections.get(key) or "").strip() for key in SECTION_KEYS}
    else:
        # No markers at all: keep the legacy JSON / Markdown / plain-text parsing.
        # The real path never borrows Mock template text for sections the model did not emit.
        raw_output = splitter.raw_text.strip()
        if not raw_output:
            _raise_empty_explanation_response()
        parsed_sections = _parse_llm_sections_output(raw_output)
        if parsed_sections is None:
            raise AppError(
                code=ErrorCode.PROVIDER_UNREACHABLE,
                status_code=502,
                message="LLM explanation response could not be parsed into required sections",
                details={"reason": "parse_error"},
            )
        _validate_explanation_sections(
            parsed_sections,
            active_keys=active_keys,
            has_citations=bool(citations),
        )
        resolved = {key: (parsed_sections.get(key) or "").strip() for key in SECTION_KEYS}

    # Anti-Hallucination Iron Rule (Contract 04 §1.2 & AC-4):
    # When KB has 0 hits, relation MUST contain "知识库中未找到相关内容" and citations MUST be []
    if not citations:
        # Zero citations: the authoritative `relation` is exactly the mandatory no-hit message.
        # A model reply that merely *contains* the phrase (e.g. followed by a fabricated tail
        # or a dangling `[#n]`) is replaced wholesale (independent review, PR #99).
        resolved["relation"] = mandatory_no_hit
    else:
        # M21-BE-007: a citation number is only meaningful inside this round's evidence set.
        # Validate the final relation (the authoritative text): out-of-range numbers are removed
        # and the sentence is flagged 待核对; a hard conflict with the cited source is not bound.
        source_texts = [build_citation_source_text(hit) for hit in kb_result.hits]
        if not is_mock_provider:
            citation_audit = validate_citation_references(
                resolved["relation"], citations, source_texts=source_texts
            )
            resolved["relation"] = citation_audit.text
            citation_flagged = citation_audit.flagged
            citation_had_reference = citation_audit.had_reference
        else:
            # Explicit Mock templates are deterministic and keep their established text.
            citation_flagged = False
            citation_had_reference = bool(find_citation_indices(resolved["relation"]))

        # The pre-existing "缺 [#1] 补出处" convention applies only when the block has no
        # citation-shaped reference at all (not when it already carries a valid [#2], and
        # never after a failed citation check — otherwise a fabricated number would be
        # whitewashed by an unrelated [#1]).
        if not citation_flagged and not citation_had_reference:
            first = citations[0]
            if not is_mock_provider and claim_conflicts_with_source(
                resolved["relation"], source_texts[0]
            ):
                resolved["relation"] = (
                    f"{resolved['relation'].rstrip()}{CITATION_UNVERIFIED_NOTE}"
                )
            elif "[#1]" not in resolved["relation"]:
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
    else:
        sections = ExplainSections(
            talk=resolved["talk"],
            logic=resolved["logic"],
            relation=resolved["relation"],
            questions=resolved["questions"],
        )

    if on_delta is not None:
        # Sections that could not be streamed (Mock / legacy formats / missing markers) are
        # emitted from the authoritative final text so every active section gets at least one delta.
        sec_map = sections.to_dict()
        for sec_key in active_keys:
            if sec_key in streamed_keys:
                continue
            for delta_piece in _chunk_for_delta_stream(sec_map[sec_key]):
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
