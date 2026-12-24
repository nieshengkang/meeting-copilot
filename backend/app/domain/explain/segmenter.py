"""Semantic segmenter for M4 finalized transcripts (Contract 04 Section 1.1 & AC-2).

Architectural boundary:
- Pure domain module; zero imports from `app.domain.kb`, `app.domain.realtime`,
  `app.domain.session_state`, or `app.api.*`.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, Literal

TriggerReason = Literal[
    "pause",
    "max_chars",
    "speaker_switch",
    "max_seconds",
    "explain_now",
    "flush",
]

DEFAULT_MIN_CHARS = 15
DEFAULT_SPEAKER_SWITCH_MIN_CHARS = 90
DEFAULT_PAUSE_SECONDS = 2.0
DEFAULT_MAX_CHARS = 150
DEFAULT_MAX_SECONDS = 45

GREETING_PHRASES: frozenset[str] = frozenset(
    {
        "好的",
        "收到",
        "嗯嗯",
        "能听到吗",
        "看得到屏幕吗",
        "下一页",
        "没问题",
        "大家好",
        "喂喂",
        "嗯",
        "好",
        "好的好的",
        "收到收到",
        "明白",
        "知道了",
        "可以",
        "可以的",
        "对的",
        "是的",
        "行",
        "行的",
        "喂",
        "你好",
        "哈喽",
        "ok",
        "okay",
        "hello",
        "hi",
    }
)

_ORDERED_GREETINGS: tuple[str, ...] = tuple(
    sorted(GREETING_PHRASES, key=len, reverse=True)
)
_NON_WORD_RE = re.compile(r"[^\w\u4e00-\u9fff]+", flags=re.UNICODE)
_TRAILING_PUNCT_SET = frozenset("。！？；，、,.!?;:：")


def normalize_for_segment(text: str) -> str:
    """Strip all punctuation, symbols, underscores, and whitespace (lowercase)."""
    if not text:
        return ""
    return _NON_WORD_RE.sub("", text.lower()).replace("_", "")


def is_greeting_only(text: str) -> bool:
    """Return True if normalized text is empty or consists solely of common greeting phrases."""
    norm = normalize_for_segment(text)
    if not norm:
        return True
    if norm in GREETING_PHRASES:
        return True
    remainder = norm
    changed = True
    while changed and remainder:
        changed = False
        for phrase in _ORDERED_GREETINGS:
            if remainder.startswith(phrase):
                remainder = remainder[len(phrase) :]
                changed = True
                break
    return remainder == ""


def is_trivial_or_greeting(text: str, *, min_chars: int = DEFAULT_MIN_CHARS) -> bool:
    """Return True if text should NOT auto-trigger explanation (< 15 normalized chars or greeting)."""
    norm = normalize_for_segment(text)
    if len(norm) < min_chars:
        return True
    return is_greeting_only(text)


@dataclass(frozen=True)
class ExplainSettingsConfig:
    auto_explain: bool = False
    verbosity: Literal["concise", "standard", "detailed"] = "standard"
    explain_self: bool = False
    pause_seconds: float = DEFAULT_PAUSE_SECONDS
    max_chars: int = DEFAULT_MAX_CHARS
    max_seconds: int = DEFAULT_MAX_SECONDS
    min_chars: int = DEFAULT_MIN_CHARS
    speaker_switch_min_chars: int = DEFAULT_SPEAKER_SWITCH_MIN_CHARS

    @classmethod
    def from_settings_dict(cls, settings: Mapping[str, Any] | None) -> ExplainSettingsConfig:
        if not settings:
            return cls()
        raw = settings.get("explain", settings) if isinstance(settings, Mapping) else {}
        if not isinstance(raw, Mapping):
            return cls()
        verbosity_raw = str(raw.get("verbosity", "standard")).strip().lower()
        verbosity: Literal["concise", "standard", "detailed"] = (
            verbosity_raw  # type: ignore[assignment]
            if verbosity_raw in {"concise", "standard", "detailed"}
            else "standard"
        )
        return cls(
            auto_explain=bool(raw.get("auto_explain", False)),
            verbosity=verbosity,
            explain_self=bool(raw.get("explain_self", False)),
            pause_seconds=float(raw.get("pause_seconds", DEFAULT_PAUSE_SECONDS)),
            max_chars=int(raw.get("max_chars", DEFAULT_MAX_CHARS)),
            max_seconds=int(raw.get("max_seconds", DEFAULT_MAX_SECONDS)),
            min_chars=int(raw.get("min_chars", DEFAULT_MIN_CHARS)),
            speaker_switch_min_chars=int(
                raw.get("speaker_switch_min_chars", DEFAULT_SPEAKER_SWITCH_MIN_CHARS)
            ),
        )


@dataclass(frozen=True)
class UtteranceInput:
    utterance_id: str
    meeting_id: str
    channel: str
    speaker_id: str
    speaker_name: str
    speaker_color: str
    text: str
    start_ms: int
    end_ms: int


@dataclass(frozen=True)
class SegmentDraft:
    meeting_id: str
    speaker_id: str
    speaker_name: str
    speaker_color: str
    start_ms: int
    end_ms: int
    raw_text: str
    utterance_ids: list[str]
    trigger_reason: TriggerReason


def _join_utterance_texts(items: list[UtteranceInput]) -> str:
    if not items:
        return ""
    parts: list[str] = []
    for item in items:
        piece = item.text.strip()
        if not piece:
            continue
        if not parts:
            parts.append(piece)
        else:
            prev = parts[-1]
            if prev[-1] in _TRAILING_PUNCT_SET or piece[0] in _TRAILING_PUNCT_SET:
                parts.append(piece)
            else:
                parts.append(piece)
    return "".join(parts)


def _join_group_texts(items: list[UtteranceInput]) -> str:
    return _join_utterance_texts(items)


def format_segment_text(items: list[UtteranceInput]) -> str:
    """Return plain text for single-speaker segments or a scripted multi-speaker dialogue."""
    if not items:
        return ""
    distinct_speakers = {item.speaker_id for item in items}
    if len(distinct_speakers) < 2:
        return _join_utterance_texts(items)

    groups: list[tuple[str, list[UtteranceInput]]] = []
    for item in items:
        if groups and groups[-1][0] == item.speaker_id:
            groups[-1][1].append(item)
        else:
            groups.append((item.speaker_id, [item]))

    lines: list[str] = []
    for _, group_items in groups:
        text = _join_group_texts(group_items).strip()
        if not text:
            continue
        name = re.sub(
            r"[\[\]\r\n]+",
            " ",
            group_items[0].speaker_name or "未知说话人",
        ).strip()
        lines.append(f"[{name}]：{text}")
    return "\n".join(lines)


@dataclass
class _MeetingBufferState:
    buffer: list[UtteranceInput] = field(default_factory=list)
    unsegmented: list[UtteranceInput] = field(default_factory=list)
    latest_utterance: UtteranceInput | None = None

    @property
    def raw_text(self) -> str:
        return _join_utterance_texts(self.buffer)

    @property
    def char_count(self) -> int:
        return len(self.raw_text)

    @property
    def first_start_ms(self) -> int:
        return self.buffer[0].start_ms if self.buffer else 0

    @property
    def last_end_ms(self) -> int:
        return max(u.end_ms for u in self.buffer) if self.buffer else 0

    @property
    def primary_speaker(self) -> tuple[str, str, str]:
        if not self.buffer:
            return ("spk_other", "他人", "#2563eb")
        first = self.buffer[0]
        return (first.speaker_id, first.speaker_name, first.speaker_color)


class SemanticSegmenter:
    """Stateful per-meeting semantic segmenter supporting 5 triggers + filtering rules."""

    def __init__(self) -> None:
        self._states: dict[str, _MeetingBufferState] = {}

    def _get_state(self, meeting_id: str) -> _MeetingBufferState:
        state = self._states.get(meeting_id)
        if state is None:
            state = _MeetingBufferState()
            self._states[meeting_id] = state
        return state

    def has_pending_buffer(self, meeting_id: str) -> bool:
        state = self._states.get(meeting_id)
        return bool(state and state.buffer)

    def has_unsegmented(self, meeting_id: str) -> bool:
        state = self._states.get(meeting_id)
        return bool(state and state.unsegmented)

    def clear_meeting(self, meeting_id: str) -> None:
        self._states.pop(meeting_id, None)

    def _pop_buffer_as_draft(
        self,
        meeting_id: str,
        state: _MeetingBufferState,
        *,
        reason: TriggerReason,
        min_chars: int,
        force: bool = False,
        override_text: str | None = None,
    ) -> SegmentDraft | None:
        if not state.buffer:
            return None
        items = list(state.buffer)
        state.buffer.clear()

        raw_text = (
            override_text.strip()
            if (override_text is not None and override_text.strip())
            else format_segment_text(items)
        )
        plain_text = _join_utterance_texts(items)
        if not force and is_trivial_or_greeting(plain_text, min_chars=min_chars):
            return None

        utt_ids = [u.utterance_id for u in items]
        utt_id_set = set(utt_ids)
        state.unsegmented = [
            u for u in state.unsegmented if u.utterance_id not in utt_id_set
        ]
        first = items[0]
        start_ms = min(u.start_ms for u in items)
        end_ms = max(u.end_ms for u in items)
        return SegmentDraft(
            meeting_id=meeting_id,
            speaker_id=first.speaker_id,
            speaker_name=first.speaker_name,
            speaker_color=first.speaker_color,
            start_ms=start_ms,
            end_ms=max(start_ms, end_ms),
            raw_text=raw_text,
            utterance_ids=utt_ids,
            trigger_reason=reason,
        )

    def ingest(
        self,
        utterance: UtteranceInput,
        settings: ExplainSettingsConfig | None = None,
    ) -> list[SegmentDraft]:
        """Ingest a finalized utterance and return any segments triggered immediately."""
        cfg = settings or ExplainSettingsConfig()
        state = self._get_state(utterance.meeting_id)

        # Track every utterance so manual `explain_now` can always include all new utterances
        # since the previous explanation (even greetings / short fragments / mic when requested).
        state.latest_utterance = utterance
        if not any(u.utterance_id == utterance.utterance_id for u in state.unsegmented):
            state.unsegmented.append(utterance)

        # When auto_explain is paused (default), accumulate transcripts only — never auto-emit drafts.
        if not cfg.auto_explain:
            if (
                (utterance.channel != "mic" or cfg.explain_self)
                and not is_greeting_only(utterance.text)
            ):
                state.buffer.append(utterance)
            return []

        # Filtering Rule 1: `mic` ("我") channel excluded from auto-buffer unless explain_self=True
        if utterance.channel == "mic" and not cfg.explain_self:
            return []

        emitted: list[SegmentDraft] = []
        pause_threshold_ms = int(round(cfg.pause_seconds * 1000.0))
        max_duration_ms = int(round(cfg.max_seconds * 1000.0))

        # Check pre-append triggers against existing buffer
        if state.buffer:
            gap_ms = utterance.start_ms - state.last_end_ms
            if gap_ms >= pause_threshold_ms:
                draft = self._pop_buffer_as_draft(
                    utterance.meeting_id,
                    state,
                    reason="pause",
                    min_chars=cfg.min_chars,
                )
                if draft is not None:
                    emitted.append(draft)
            elif (
                utterance.speaker_id != state.buffer[-1].speaker_id
                and state.char_count >= cfg.speaker_switch_min_chars
            ):
                draft = self._pop_buffer_as_draft(
                    utterance.meeting_id,
                    state,
                    reason="speaker_switch",
                    min_chars=cfg.min_chars,
                )
                if draft is not None:
                    emitted.append(draft)

        # Filtering Rule 2: pure greetings do not enter automatic buffer
        if is_greeting_only(utterance.text):
            return emitted

        state.buffer.append(utterance)

        # Check post-append triggers (max_chars and max_seconds)
        if state.char_count >= cfg.max_chars:
            draft = self._pop_buffer_as_draft(
                utterance.meeting_id,
                state,
                reason="max_chars",
                min_chars=cfg.min_chars,
            )
            if draft is not None:
                emitted.append(draft)
        elif (state.last_end_ms - state.first_start_ms) >= max_duration_ms:
            draft = self._pop_buffer_as_draft(
                utterance.meeting_id,
                state,
                reason="max_seconds",
                min_chars=cfg.min_chars,
            )
            if draft is not None:
                emitted.append(draft)

        return emitted

    def flush_if_paused(
        self,
        meeting_id: str,
        *,
        now_ms: int | None = None,
        settings: ExplainSettingsConfig | None = None,
    ) -> SegmentDraft | None:
        """Flush buffered utterances when a pause >= pause_seconds has elapsed."""
        cfg = settings or ExplainSettingsConfig()
        if not cfg.auto_explain:
            return None
        state = self._states.get(meeting_id)
        if state is None or not state.buffer:
            return None

        if now_ms is not None:
            pause_threshold_ms = int(round(cfg.pause_seconds * 1000.0))
            if (now_ms - state.last_end_ms) < pause_threshold_ms:
                return None

        return self._pop_buffer_as_draft(
            meeting_id,
            state,
            reason="pause",
            min_chars=cfg.min_chars,
        )

    def flush_on_stop(
        self,
        meeting_id: str,
        *,
        settings: ExplainSettingsConfig | None = None,
    ) -> SegmentDraft | None:
        """Auto-flush non-trivial buffered utterances when replay finishes or listening stops."""
        cfg = settings or ExplainSettingsConfig()
        if not cfg.auto_explain:
            return None
        state = self._states.get(meeting_id)
        if state is None or not state.buffer:
            return None
        return self._pop_buffer_as_draft(
            meeting_id,
            state,
            reason="flush",
            min_chars=cfg.min_chars,
        )

    def explain_now(
        self,
        meeting_id: str,
        *,
        specific_utterance: UtteranceInput | None = None,
        override_text: str | None = None,
        fallback_utterance: UtteranceInput | None = None,
        fallback_utterances: list[UtteranceInput] | None = None,
    ) -> SegmentDraft | None:
        """Force immediate segment creation over new utterances since the last explanation.

        Bypasses <15 chars, greeting, and mic filters. Returns None when there is no new
        content to explain (never re-explains an already-explained utterance unless explicitly
        requested via `specific_utterance`, `override_text`, or `fallback_utterance`).
        """
        state = self._get_state(meeting_id)
        cleaned_override = override_text.strip() if override_text and override_text.strip() else None

        if specific_utterance is not None:
            state.buffer = [
                u for u in state.buffer if u.utterance_id != specific_utterance.utterance_id
            ]
            state.unsegmented = [
                u for u in state.unsegmented if u.utterance_id != specific_utterance.utterance_id
            ]
            return SegmentDraft(
                meeting_id=meeting_id,
                speaker_id=specific_utterance.speaker_id,
                speaker_name=specific_utterance.speaker_name,
                speaker_color=specific_utterance.speaker_color,
                start_ms=specific_utterance.start_ms,
                end_ms=max(specific_utterance.start_ms, specific_utterance.end_ms),
                raw_text=cleaned_override or specific_utterance.text.strip(),
                utterance_ids=[specific_utterance.utterance_id],
                trigger_reason="explain_now",
            )

        if state.unsegmented:
            items = list(state.unsegmented)
            state.unsegmented.clear()
            state.buffer.clear()
            first = items[0]
            start_ms = min(u.start_ms for u in items)
            end_ms = max(u.end_ms for u in items)
            raw_text = cleaned_override or format_segment_text(items)
            return SegmentDraft(
                meeting_id=meeting_id,
                speaker_id=first.speaker_id,
                speaker_name=first.speaker_name,
                speaker_color=first.speaker_color,
                start_ms=start_ms,
                end_ms=max(start_ms, end_ms),
                raw_text=raw_text,
                utterance_ids=[u.utterance_id for u in items],
                trigger_reason="explain_now",
            )

        if state.buffer:
            return self._pop_buffer_as_draft(
                meeting_id,
                state,
                reason="explain_now",
                min_chars=0,
                force=True,
                override_text=cleaned_override,
            )

        if fallback_utterances:
            items = list(fallback_utterances)
            first = items[0]
            start_ms = min(u.start_ms for u in items)
            end_ms = max(u.end_ms for u in items)
            raw_text = cleaned_override or format_segment_text(items)
            return SegmentDraft(
                meeting_id=meeting_id,
                speaker_id=first.speaker_id,
                speaker_name=first.speaker_name,
                speaker_color=first.speaker_color,
                start_ms=start_ms,
                end_ms=max(start_ms, end_ms),
                raw_text=raw_text,
                utterance_ids=[u.utterance_id for u in items],
                trigger_reason="explain_now",
            )

        if fallback_utterance is not None:
            state.unsegmented = [
                u for u in state.unsegmented if u.utterance_id != fallback_utterance.utterance_id
            ]
            return SegmentDraft(
                meeting_id=meeting_id,
                speaker_id=fallback_utterance.speaker_id,
                speaker_name=fallback_utterance.speaker_name,
                speaker_color=fallback_utterance.speaker_color,
                start_ms=fallback_utterance.start_ms,
                end_ms=max(fallback_utterance.start_ms, fallback_utterance.end_ms),
                raw_text=cleaned_override or fallback_utterance.text.strip(),
                utterance_ids=[fallback_utterance.utterance_id],
                trigger_reason="explain_now",
            )

        if cleaned_override:
            return SegmentDraft(
                meeting_id=meeting_id,
                speaker_id="spk_other",
                speaker_name="他人",
                speaker_color="#2563eb",
                start_ms=0,
                end_ms=0,
                raw_text=cleaned_override,
                utterance_ids=[],
                trigger_reason="explain_now",
            )

        return None
