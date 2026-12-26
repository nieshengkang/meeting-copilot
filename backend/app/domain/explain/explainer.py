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
    CheckedFactStream,
    NO_KB_CONTENT_EMPTY_MSG,
    NO_KB_CONTENT_NO_HIT_MSG,
    build_prompt_evidence,
    build_ui_snippet,
    extract_query_terms,
    mock_quoted_answer,
)
from .fact_stream import pending_clause_start

VerbosityLevel = Literal["concise", "standard", "detailed"]
ExplainSectionKey = Literal["talk", "logic", "relation", "questions"]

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
# Checked responses may have a short conversational introduction. Never
# search inside an arbitrary wrapper (e.g. an upstream error) for a marker.
_MARKED_PREAMBLE = re.compile(r"(?:好的[，,。]?\s*)?(?:(?:以下是解释|先说结论|说明)[:：]?)?")
# Chunk size used when a section cannot be streamed (Mock provider / legacy output formats).
_DELTA_CHUNK_CHARS = 24
_MISPLACED_HISTORY = re.compile(
    r"(?:#{1,6}\s*(?:📚\ufe0f?\s*)?(?:和以往需求的关系|历史(?:关系|对比|需求|依据)))"
    r"|(?:历史|以往|旧版?|原版?)\s*(?:PRD|需求文档|文档)\s*(?:中|里|规定|要求|明确|显示|写明|约定|指出|记载|[:：])"
    r"|(?:根据|按照|依据)\s*(?:历史|旧版?|原版?)?\s*PRD"
    r"|PRD\s*(?:明确)?(?:规定|要求|记载|写明)"
    r"|(?:按|据)?\s*(?:旧版?|历史|以往|原版?)\s*(?:PRD|需求文档)(?=[\s,，:：。]|$)"
    r"|[【\[［]\s*[#＃]",
    re.IGNORECASE,
)


# Keep the substantive part of a pending rule private until we know whether
# a citation follows. Ordinary narration still flows immediately (CCR-009).
_RULE_START = re.compile(
    r"[\d一二三四五六七八九十百千万#＃\[［【]|(?:会员|期限|审批|政策|规则|条款|版本|PRD|文档|知识库|历史|旧版)"
    r"|[须需应限禁否免仅不由经]|必须|可以|允许|支持|要求|规定|不得|根据|按照|依据",
    re.IGNORECASE,
)
_LIST_NUMBER = re.compile(r"\s*\d+[.、)]\s+")


def _reject_misplaced_history(text: str) -> None:
    # Detect structural signals before publishing the following assertion.
    # Ordinary talk still streams on the first token.
    if _MISPLACED_HISTORY.search(text):
        raise AppError(
            code=ErrorCode.PROVIDER_UNREACHABLE,
            status_code=502,
            message="LLM explanation mixed protected and ordinary sections",
            details={"reason": "mixed_sections"},
        )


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
    is_mock: bool = False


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
    usage_input_chars: int = 0
    usage_output_chars: int = 0
    verified_indices: tuple[int, ...] = ()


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
    """Spend the bounded budget backwards, then present the selected text in time order."""
    if not prior_segments or max_chars <= 0:
        return ""
    remaining = min(600, max_chars)
    recent: list[str] = []
    for seg in reversed(prior_segments[-3:]):
        text = seg.raw_text.strip()
        if not text:
            continue
        label = f"[{seg.speaker_name}] "
        available = remaining - len(label) - bool(recent)
        if available < len(text):
            # Start after a real sentence boundary whenever the latest sentence fits.
            start = max(0, len(text) - available)
            boundary = re.search(r"[。！？!?；;\n]\s*(?=\S)", text[max(0, start - 1):])
            if boundary:
                text = text[max(0, start - 1) + boundary.end():]
            else:
                mark = "【前文截断】"
                room = available - len(mark)
                if room <= 0:
                    if not recent and remaining > len(mark):
                        return mark + text[-(remaining - len(mark)):]
                    break
                text = mark + text[-room:]
        line = label + text
        remaining -= len(line) + bool(recent)
        recent.append(line)
    earlier: list[str] = []
    remaining -= len("【前序摘要】") + bool(recent)
    for seg in reversed(prior_segments[-11:-3]):
        text = seg.raw_text.strip()
        if not text:
            continue
        point = f"{seg.speaker_name}:{text[:32]}" + ("…" if len(text) > 32 else "")
        if len(point) + bool(earlier) > remaining:
            break
        remaining -= len(point) + bool(earlier)
        earlier.append(point)
    if earlier:
        recent.append("【前序摘要】" + "；".join(reversed(earlier)))
    return "\n".join(reversed(recent))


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


def _raise_invalid_explanation() -> NoReturn:
    raise AppError(
        code=ErrorCode.PROVIDER_UNREACHABLE,
        status_code=502,
        message="LLM explanation response could not be parsed into required sections",
        details={"reason": "parse_error"},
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
    for key in active_keys:
        if key != "relation":
            _reject_misplaced_history(sections.get(key, ""))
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
        "每条历史事实逐字摘录完整原句，保留主体与相邻限制条件。表格保留行键、条件、列名及原值。"
        "标注对应 [#编号] 后再写句号。多项事实分别标注。无法核对时提示待核对。"
        "不得把历史陈述改放在其他区块。发现版本冲突须分列原句与出处，提示文档口径存在冲突，需人工确认。"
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


def _check_section_order(previous: ExplainSectionKey | None, current: ExplainSectionKey) -> None:
    # Gaps are allowed here. An overwritten or misplaced section must never
    # masquerade as a missing one and authorize a second delivery.
    if previous is not None and SECTION_KEYS.index(current) <= SECTION_KEYS.index(previous):
        raise AppError(
            code=ErrorCode.PROVIDER_UNREACHABLE,
            status_code=502,
            message="LLM explanation section order is invalid",
            details={"reason": "section_order"},
        )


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

    def __init__(self, *, stream_relation: bool = False, current_speech: str | None = None) -> None:
        self._current_speech = current_speech
        self._stream_relation = stream_relation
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
            if self._stream_relation and self._raw.lstrip().startswith(("[", '"')):
                # Neither an array nor a JSON string can be a section map.
                _raise_invalid_explanation()
            if self._stream_relation and self._raw.lstrip().startswith(("{", "###", "```")):
                self._mode = "legacy"
                return []
            found = _find_marker(self._raw)
            if found is None:
                if len(self._raw) > _PREAMBLE_LIMIT_CHARS:
                    self._mode = "legacy"
                return []
            start, end, key = found
            preamble, rest = self._raw[:start], self._raw[end:]
            if self._stream_relation and not _MARKED_PREAMBLE.fullmatch(preamble.strip()):
                _raise_invalid_explanation()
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
        return self._emit_current(closed=True)

    def _consume_marked(self, text: str) -> list[tuple[ExplainSectionKey, str]]:
        emitted: list[tuple[ExplainSectionKey, str]] = []
        self._pending += text
        while True:
            found = _find_marker(self._pending)
            if found is None:
                break
            start, end, key = found
            if self._stream_relation:
                _check_section_order(self._current, key)
            if start > 0:
                self._append_to_current(self._pending[:start])
            emitted.extend(self._emit_current(closed=True))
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

    def _emit_current(self, *, closed: bool = False) -> list[tuple[ExplainSectionKey, str]]:
        """Emit the not-yet-emitted content of the current section, without outer whitespace.

        Leading whitespace is skipped and trailing whitespace is held back until more content
        arrives (or the section ends), so the concatenated deltas equal the stripped section.
        """
        if self._current is None:
            return []
        content = self._sections.get(self._current, "")
        if self._stream_relation and self._current == "relation":
            # Discard each raw packet as soon as the bounded fact verifier consumes it.
            self._sections["relation"] = ""
            return [("relation", content)] if content else []
        if self._stream_relation:
            _reject_misplaced_history(content)
        start = self._emitted.get(self._current, 0)
        if start == 0:
            start = len(content) - len(content.lstrip())
        safe_end = len(content.rstrip())
        if self._stream_relation and not closed:
            pending = pending_clause_start(content)
            # A numbered list prefix is layout, not a metric. Match from
            # the clause start even when a keyword spans multiple packets.
            prefix = _LIST_NUMBER.match(content, pending)
            lead = prefix.end() if prefix else pending
            # A citation may have several intervening captions. Sentence
            # punctuation alone never declassifies a possible business rule.
            opening = _LIST_NUMBER.match(content)
            risk = _RULE_START.search(content, opening.end() if opening else 0)
            if risk:
                safe_end = min(safe_end, risk.start())
            # With KB evidence, a novel assertion could be followed by a
            # reference in the very next packet. Allow ordinary verbatim
            # speech through. For paraphrases keep the predicate pending
            # and stream the introduction and complete clauses.
            if self._current_speech is not None and content[lead:safe_end] not in self._current_speech:
                safe_end = min(safe_end, lead + 2)
        if safe_end <= start:
            return []
        self._emitted[self._current] = safe_end
        return [(self._current, content[start:safe_end])]


_HEADING_SPLIT_RE = re.compile(
    r"###\s*(?:[🗣🧩📚❓]\ufe0f?\s*)?(他在说什么|业务逻辑|和以往需求的关系|你可以问)\s*\n?",
    flags=re.MULTILINE,
)


def _legacy_json_sections(pairs: list[tuple[str, object]]) -> dict[str, str]:
    """Validate each decoded key before a dict can silently overwrite it."""
    sections: dict[str, str] = {}
    for key, value in pairs:
        if key not in SECTION_KEYS or key in sections or not isinstance(value, str):
            raise ValueError("Invalid legacy explanation section")
        sections[key] = value.strip()
    return sections


def _parse_llm_sections_output(raw_output: str) -> dict[str, str] | None:
    """Parse legacy (non-marker) LLM output into sections without any template fallback.

    Returns None when the text has no recognizable structured shape (parse failure). Only what
    the model actually produced is returned; missing keys stay empty so the caller's section
    validation can fail explicitly instead of filling in Mock template text.
    """
    cleaned = raw_output.strip()
    if not cleaned or _find_marker(cleaned) is not None:
        return None

    # 1. Try JSON object (with optional markdown code fence)
    json_candidate = cleaned
    if json_candidate.startswith("```"):
        fence = re.fullmatch(r"```(?:json)?\s*(\{.*\})\s*```", json_candidate, re.DOTALL)
        if not fence:
            return None
        json_candidate = fence.group(1)
    if json_candidate.startswith(("{", "[")):
        try:
            parsed = json.loads(json_candidate, object_pairs_hook=_legacy_json_sections)
        except (ValueError, RecursionError):
            # Do not reinterpret a heading embedded in invalid JSON as Markdown.
            return None
        if (not isinstance(parsed, dict) or not parsed
                or any(_find_marker(value) is not None for value in parsed.values())):
            return None
        return {key: parsed.get(key, "") for key in SECTION_KEYS}

    # 2. Try Markdown headings (### 🗣 他在说什么 / ### 🧩 业务逻辑 / ...)
    parts = _HEADING_SPLIT_RE.split(cleaned)
    if len(parts) >= 3 and not parts[0].strip():
        extracted: dict[str, str] = {}
        heading_map: dict[str, ExplainSectionKey] = {
            "他在说什么": "talk",
            "业务逻辑": "logic",
            "和以往需求的关系": "relation",
            "你可以问": "questions",
        }
        previous: ExplainSectionKey | None = None
        for idx in range(1, len(parts), 2):
            key = heading_map[parts[idx]]
            _check_section_order(previous, key)
            previous = key  # Empty headings still count for ordering and uniqueness.
            extracted[key] = parts[idx + 1].strip()
        if any(extracted.values()):
            return {key: extracted.get(key, "") for key in SECTION_KEYS}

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
    on_usage_chars: Callable[[int, int], None] | None = None,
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
    kb_block, windows = build_prompt_evidence(
        kb_result.hits, citations, query=raw_text, kb_empty=kb_result.kb_empty,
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
    splitter = IncrementalSectionSplitter(
        stream_relation=True, current_speech=raw_text if citations else None,
    )
    guard = CheckedFactStream(citations, windows, question=raw_text)
    input_chars = sum(len(m["content"]) for m in messages)
    output_chars = 0
    streamed_keys: set[str] = set()

    mandatory_no_hit = (
        NO_KB_CONTENT_EMPTY_MSG if kb_result.kb_empty else NO_KB_CONTENT_NO_HIT_MSG
    )

    async def _push_checked(text: str, *, final: bool = False) -> None:
        if not citations:
            if "relation" not in streamed_keys:
                streamed_keys.add("relation")
                if on_delta is not None:
                    await on_delta("relation", mandatory_no_hit, llm_provider.is_mock)
            return
        for delta in guard.feed(text, final=final):
            streamed_keys.add("relation")
            if on_delta is not None:
                await on_delta("relation", delta, llm_provider.is_mock)

    async def _push_streamed(section_key: ExplainSectionKey, delta: str) -> None:
        if section_key not in active_keys:
            return
        if section_key == "relation":
            await _push_checked(delta)
            return
        if section_key == "questions" and verbosity != "concise":
            await _push_checked("", final=True)
        streamed_keys.add(section_key)
        if on_delta is not None:
            await on_delta(section_key, delta, llm_provider.is_mock)

    iterator = llm_provider.stream_chat(messages, timeout_ms=timeout_ms).__aiter__()
    loop = asyncio.get_running_loop()
    idle_deadline = loop.time() + idle_timeout_s
    try:
        while True:
            try:
                remaining = idle_deadline - loop.time()
                if remaining <= 0:
                    raise asyncio.TimeoutError
                # Keep provider dispatch in the guarded worker. On Python 3.11
                # wait_for() would schedule a child even for the first send.
                async with asyncio.timeout_at(idle_deadline):
                    piece = await anext(iterator)
                if loop.time() >= idle_deadline:
                    raise asyncio.TimeoutError
            except StopAsyncIteration:
                break
            except asyncio.TimeoutError as exc:
                raise AppError(
                    code=ErrorCode.EXPLAIN_TIMEOUT,
                    status_code=504,
                    message=f"LLM explanation idle timeout: no token for {resolved_idle_ms}ms",
                    details={"idle_timeout_ms": resolved_idle_ms},
                ) from exc
            if not piece:
                continue
            output_chars += len(piece)
            if piece.strip():
                idle_deadline = loop.time() + idle_timeout_s
            if not is_mock_provider:
                for section_key, delta in splitter.feed(piece):
                    await _push_streamed(section_key, delta)
    except AppError as exc:
        # EOF after arbitrary bytes does not establish a truncated explanation.
        # A malformed buffered payload must never authorize a second delivery.
        if (exc.details.get("reason") == "incomplete_stream" and splitter.mode != "marked"
                and _parse_llm_sections_output(splitter.raw_text) is None):
            _raise_invalid_explanation()
        raise
    finally:
        if on_usage_chars is not None:
            on_usage_chars(input_chars, output_chars)
        aclose = getattr(iterator, "aclose", None)
        if aclose is not None:
            with contextlib.suppress(Exception):
                await aclose()

    if is_mock_provider:
        resolved = dict(fallback_sections)
        for key in active_keys:
            if key != "relation":
                _reject_misplaced_history(resolved[key])
        if citations:
            resolved["relation"] = mock_quoted_answer(citations, windows)
    elif splitter.mode == "marked":
        for section_key, delta in splitter.finish():
            await _push_streamed(section_key, delta)
        parsed_sections = splitter.sections
        if citations and verbosity != "concise":
            await _push_checked("", final=True)
            parsed_sections["relation"] = guard.result().text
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
            _raise_invalid_explanation()
        _validate_explanation_sections(
            parsed_sections,
            active_keys=active_keys,
            has_citations=bool(citations),
        )
        resolved = {key: (parsed_sections.get(key) or "").strip() for key in SECTION_KEYS}

    if not citations:
        resolved["relation"] = mandatory_no_hit
    elif verbosity != "concise" and (is_mock_provider or splitter.mode != "marked"):
        # Buffered legacy formats and deterministic simulations go through the exact
        # same guard, including the rule that missing references are never repaired.
        guard.feed(resolved["relation"], final=True)
        resolved["relation"] = guard.result().text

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
            if sec_key == "relation":
                await on_delta(sec_key, sec_map[sec_key], llm_provider.is_mock)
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
        usage_input_chars=input_chars,
        usage_output_chars=output_chars,
        verified_indices=guard.result().verified_indices,
    )
