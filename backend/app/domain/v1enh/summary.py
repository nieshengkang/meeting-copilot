"""Post-meeting 7-section summary generator with Map-Reduce for long meetings (Contract 05 §1.1)."""

from __future__ import annotations

import logging
import re
from collections.abc import Sequence
from dataclasses import dataclass

from app.core.errors import AppError, ErrorCode
from app.providers.base import LLMProvider
from app.storage.explain_repo import CitationRecord, MeetingQARecord, SegmentRecord
from app.storage.meeting_repo import MeetingRecord, UtteranceView

from .usage import estimate_tokens

logger = logging.getLogger(__name__)

DEFAULT_MAP_REDUCE_CHAR_THRESHOLD = 6000

SUMMARY_SECTION_HEADINGS: tuple[str, ...] = (
    "## 1. 会议信息",
    "## 2. 议题列表",
    "## 3. 核心结论",
    "## 4. 需求变更点",
    "## 5. 待确认问题",
    "## 6. Action Items",
    "## 7. 风险与依赖",
)


@dataclass(frozen=True)
class SummaryGenerationResult:
    content_md: str
    model: str
    provider: str
    is_mock: bool
    used_map_reduce: bool
    input_tokens: int
    output_tokens: int


@dataclass(frozen=True)
class _WindowItem:
    start_ms: int
    speaker_name: str
    text: str
    explanation_talk: str = ""
    explanation_relation: str = ""
    explanation_questions: str = ""
    citations: tuple[CitationRecord, ...] = ()
    utterance_id: str = ""
    segment_id: str = ""


def compute_meeting_char_count(
    utterances: Sequence[UtteranceView],
    segments: Sequence[SegmentRecord],
) -> int:
    """Count total characters across utterances and segments (Contract 05 §1.1)."""
    utt_chars = sum(len(u.text or "") for u in utterances)
    seg_chars = sum(
        len(s.raw_text or "")
        + (len(s.explanation.content_md or "") if s.explanation is not None else 0)
        for s in segments
    )
    return utt_chars + seg_chars


def _format_ms(ms: int) -> str:
    total_s = max(0, int(ms) // 1000)
    mins, secs = divmod(total_s, 60)
    hours, mins = divmod(mins, 60)
    if hours > 0:
        return f"{hours:02d}:{mins:02d}:{secs:02d}"
    return f"{mins:02d}:{secs:02d}"


def _format_duration_s(duration_s: int) -> str:
    safe_s = max(0, int(duration_s))
    mins, secs = divmod(safe_s, 60)
    hours, mins = divmod(mins, 60)
    if hours > 0:
        return f"{hours}小时{mins}分{secs}秒"
    if mins > 0:
        return f"{mins}分{secs}秒"
    return f"{secs}秒"


def _collect_window_items(
    utterances: Sequence[UtteranceView],
    segments: Sequence[SegmentRecord],
) -> list[_WindowItem]:
    """Build the summary fact input from the final transcript.

    ``utterances`` (the final transcript rows) is the fact backbone: every valid
    ``utterance_id`` becomes exactly one window item in stable time order.
    Semantic segments only supplement the utterances they reference: their
    explanation fields and citations are attached once to the segment's first
    covered utterance, never as a second copy of the same speech text.
    Legacy meetings with no utterance rows fall back to their existing segments.
    """
    if not utterances:
        items: list[_WindowItem] = []
        for seg in segments:
            exp = seg.explanation
            items.append(
                _WindowItem(
                    start_ms=seg.start_ms,
                    speaker_name=seg.speaker_name,
                    text=seg.raw_text.strip(),
                    explanation_talk=exp.talk_md.strip() if exp else "",
                    explanation_relation=exp.relation_md.strip() if exp else "",
                    explanation_questions=exp.questions_md.strip() if exp else "",
                    citations=tuple(exp.citations) if exp else (),
                    segment_id=seg.segment_id,
                )
            )
        items.sort(key=lambda item: item.start_ms)
        return items

    ordered_utterances = [
        utt
        for _, utt in sorted(
            enumerate(utterances),
            key=lambda pair: (
                int(pair[1].start_ms),
                str(pair[1].created_at or ""),
                pair[0],
            ),
        )
    ]
    segment_by_utterance: dict[str, SegmentRecord] = {}
    for seg in sorted(segments, key=lambda s: (int(s.seq_num), int(s.start_ms), s.segment_id)):
        for utterance_id in seg.utterance_ids:
            segment_by_utterance.setdefault(utterance_id, seg)

    items = []
    anchored_segment_ids: set[str] = set()
    for utt in ordered_utterances:
        seg = segment_by_utterance.get(utt.utterance_id)
        anchor = seg is not None and seg.segment_id not in anchored_segment_ids
        if anchor:
            anchored_segment_ids.add(seg.segment_id)
        exp = seg.explanation if anchor else None
        items.append(
            _WindowItem(
                start_ms=utt.start_ms,
                speaker_name=utt.speaker_name,
                text=(utt.text or "").strip(),
                explanation_talk=exp.talk_md.strip() if exp else "",
                explanation_relation=exp.relation_md.strip() if exp else "",
                explanation_questions=exp.questions_md.strip() if exp else "",
                citations=tuple(exp.citations) if exp else (),
                utterance_id=utt.utterance_id,
                segment_id=seg.segment_id if seg is not None else "",
            )
        )
    return items


def split_into_time_windows(
    items: Sequence[_WindowItem],
    *,
    window_char_budget: int,
) -> list[list[_WindowItem]]:
    """Split timeline items into ordered time windows for Map-Reduce processing."""
    if not items:
        return []
    budget = max(200, int(window_char_budget))
    windows: list[list[_WindowItem]] = []
    current: list[_WindowItem] = []
    current_chars = 0

    for item in items:
        item_len = (
            len(item.text)
            + len(item.explanation_talk)
            + len(item.explanation_relation)
            + len(item.explanation_questions)
        )
        if current and (current_chars + item_len > budget):
            windows.append(current)
            current = [item]
            current_chars = item_len
        else:
            current.append(item)
            current_chars += item_len
    if current:
        windows.append(current)

    # Guarantee at least 2 batches when triggered by threshold and we have >= 2 items
    if len(windows) == 1 and len(items) >= 2:
        mid = len(items) // 2
        windows = [list(items[:mid]), list(items[mid:])]
    return windows


def _extract_unanswered_questions(
    segments: Sequence[SegmentRecord],
    qas: Sequence[MeetingQARecord],
) -> list[str]:
    """Collect suggested questions from explanations that were NOT answered in follow-up Q&As."""
    answered_texts = " ".join(
        f"{qa.question} {qa.answer_md}" for qa in qas if qa.status == "done"
    ).lower()
    unanswered: list[str] = []
    seen: set[str] = set()

    for seg in segments:
        exp = seg.explanation
        if exp is None or not exp.questions_md.strip():
            continue
        for raw_line in exp.questions_md.splitlines():
            line = re.sub(r"^\s*(?:\d+[.、)）]|[-*•])\s*", "", raw_line).strip()
            if len(line) < 4:
                continue
            key = line.lower()
            if key in seen:
                continue
            # Check if a substantial portion of the question was already asked & answered
            probe = line[:12].lower()
            if probe and probe in answered_texts:
                continue
            seen.add(key)
            unanswered.append(line)
    return unanswered


def _build_mock_summary(
    *,
    meeting: MeetingRecord,
    utterances: Sequence[UtteranceView],
    segments: Sequence[SegmentRecord],
    qas: Sequence[MeetingQARecord],
    used_map_reduce: bool,
    window_char_budget: int,
) -> str:
    items = _collect_window_items(utterances, segments)

    # Collect unique speakers preserving order
    speakers: list[str] = []
    for u in utterances:
        if u.speaker_name and u.speaker_name not in speakers:
            speakers.append(u.speaker_name)
    if not speakers:
        for s in segments:
            if s.speaker_name and s.speaker_name not in speakers:
                speakers.append(s.speaker_name)
    speaker_str = "、".join(speakers) if speakers else "未记录"

    # Map phase (if Map-Reduce enabled)
    map_stage_notes: list[str] = []
    if used_map_reduce and items:
        windows = split_into_time_windows(items, window_char_budget=window_char_budget)
        for idx, win in enumerate(windows, start=1):
            t_start = _format_ms(win[0].start_ms)
            t_end = _format_ms(win[-1].start_ms)
            lead_text = win[0].text[:48] + ("…" if len(win[0].text) > 48 else "")
            map_stage_notes.append(
                f"- **阶段 {idx}（{t_start} ~ {t_end}，共 {len(win)} 段）**：围绕「{lead_text}」展开讨论"
            )

    # Section 1: 会议信息
    sec1_lines = [
        f"- **会议主题**：{meeting.title or '未命名会议'}",
        f"- **开始时间**：{meeting.started_at}",
        f"- **会议时长**：{_format_duration_s(meeting.duration_s)}",
        f"- **参会说话人**：{speaker_str}",
        f"- **生成模式**：Mock 模拟纪要（{'Map-Reduce 分段汇总' if used_map_reduce else '单次汇总'}）",
    ]

    # Section 2: 议题列表
    sec2_lines: list[str] = []
    if used_map_reduce and map_stage_notes:
        sec2_lines.extend(map_stage_notes)
    elif items:
        for idx, item in enumerate(items[:12], start=1):
            brief = item.text[:60] + ("…" if len(item.text) > 60 else "")
            sec2_lines.append(f"{idx}. `[{_format_ms(item.start_ms)}]` **{item.speaker_name}**：{brief}")
    else:
        sec2_lines.append("- 本次会议暂无转写发言记录。")

    # Section 3: 核心结论
    sec3_lines: list[str] = []
    for item in items[:6]:
        summary_line = item.explanation_talk or item.text
        short_line = summary_line[:100] + ("…" if len(summary_line) > 100 else "")
        sec3_lines.append(f"- {short_line}")
    if not sec3_lines:
        sec3_lines.append("- 暂无明确会议结论。")

    # Section 4: 需求变更点 (strictly citation-grounded)
    sec4_lines: list[str] = []
    seen_cites: set[str] = set()
    for item in items:
        if not item.citations:
            continue
        cite_labels: list[str] = []
        for c in item.citations:
            label = f"📎 {c.doc_name} › {c.heading_path or '正文'}"
            if label not in cite_labels:
                cite_labels.append(label)
        cite_key = f"{item.text[:30]}|{'|'.join(cite_labels)}"
        if cite_key in seen_cites:
            continue
        seen_cites.add(cite_key)
        change_desc = item.text[:80] + ("…" if len(item.text) > 80 else "")
        sec4_lines.append(f"- {change_desc}（{'；'.join(cite_labels)}）")
    if not sec4_lines:
        sec4_lines.append("- 知识库中未找到历史 PRD 对比出处，本次需求变更点以现场讨论口径为准。")

    # Section 5: 待确认问题
    unanswered_qs = _extract_unanswered_questions(segments, qas)
    sec5_lines: list[str] = []
    for q_text in unanswered_qs[:8]:
        sec5_lines.append(f"- {q_text}")
    if not sec5_lines:
        sec5_lines.append("- 暂无遗留待确认问题。")

    # Section 6: Action Items
    sec6_lines: list[str] = []
    for spk in speakers[:4]:
        spk_items = [it for it in items if it.speaker_name == spk]
        if spk_items:
            focus = spk_items[-1].text[:50] + ("…" if len(spk_items[-1].text) > 50 else "")
            sec6_lines.append(f"- [ ] **@{spk}**：跟进并确认「{focus}」的落地细则与验收口径")
    if not sec6_lines:
        sec6_lines.append("- [ ] **@参会人**：会后核对需求评审结论并同步排期")

    # Section 7: 风险与依赖
    sec7_lines = [
        "- **存量数据与兼容性风险**：需确认新老规则切换时的存量数据迁移与灰度策略。",
        "- **逆向与异常依赖**：需提前评估退款、撤销或第三方接口超时的回滚与兜底方案。",
    ]

    title = meeting.title or "未命名会议"
    blocks = [
        f"# 会议纪要：{title}",
        "",
        SUMMARY_SECTION_HEADINGS[0],
        *sec1_lines,
        "",
        SUMMARY_SECTION_HEADINGS[1],
        *sec2_lines,
        "",
        SUMMARY_SECTION_HEADINGS[2],
        *sec3_lines,
        "",
        SUMMARY_SECTION_HEADINGS[3],
        *sec4_lines,
        "",
        SUMMARY_SECTION_HEADINGS[4],
        *sec5_lines,
        "",
        SUMMARY_SECTION_HEADINGS[5],
        *sec6_lines,
        "",
        SUMMARY_SECTION_HEADINGS[6],
        *sec7_lines,
    ]
    return "\n".join(blocks).strip() + "\n"


_FENCE_OPEN_RE = re.compile(r"^[ ]{0,3}(`{3,}|~{3,})(.*)$")
_OUTER_MD_FENCE_OPEN_RE = re.compile(
    r"^[ ]{0,3}(`{3,}|~{3,})[ \t]*(?:markdown|md)[ \t]*$", re.IGNORECASE
)
_TOP_HEADING_RE = re.compile(r"^\s*#{1,2}\s+\S")
_HTML_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)
_HTML_UNCLOSED_COMMENT_RE = re.compile(r"<!--.*$", re.DOTALL)
_BULLET_PREFIX_RE = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s*(?:\[[ xX]\]\s*)?")
_SUBSTANTIVE_BODY_RE = re.compile(r"[0-9A-Za-z\u4e00-\u9fff]")
_NUMBERED_H2_RE = re.compile(r"^(\d+)\s*[.、]\s*(.+?)\s*$")
_CANONICAL_H2_BY_NUMBER: dict[str, tuple[str, str]] = {
    "1": ("会议信息", SUMMARY_SECTION_HEADINGS[0]),
    "2": ("议题列表", SUMMARY_SECTION_HEADINGS[1]),
    "3": ("核心结论", SUMMARY_SECTION_HEADINGS[2]),
    "4": ("需求变更点", SUMMARY_SECTION_HEADINGS[3]),
    "5": ("待确认问题", SUMMARY_SECTION_HEADINGS[4]),
    "6": ("action items", SUMMARY_SECTION_HEADINGS[5]),
    "7": ("风险与依赖", SUMMARY_SECTION_HEADINGS[6]),
}


def _unwrap_outer_markdown_fence(text: str) -> str:
    """Strip an outer ```markdown / ```md fence wrapping the entire summary document.

    Strictly requires an explicit ``markdown`` or ``md`` info string and verifies that no
    intermediate closing fence splits the document, so bare ``` or ~~~ fences hiding fake
    headings inside a response still fail validation.
    """
    stripped = text.strip()
    lines = stripped.splitlines()
    if len(lines) < 3:
        return stripped
    open_match = _OUTER_MD_FENCE_OPEN_RE.match(lines[0])
    if not open_match:
        return stripped
    marker = open_match.group(1)
    fence_char = marker[0]
    fence_len = len(marker)
    close_re = re.compile(rf"^[ ]{{0,3}}{re.escape(fence_char)}{{{fence_len},}}[ \t]*$")
    if not close_re.match(lines[-1]):
        return stripped
    if any(close_re.match(line) for line in lines[1:-1]):
        return stripped
    return "\n".join(lines[1:-1]).strip()


def _match_required_heading(stripped_line: str) -> str | None:
    """Match a real H2 line (outside fences/comments) to its canonical summary heading."""
    normalized = re.sub(r"\s+", " ", stripped_line.strip())
    if normalized in SUMMARY_SECTION_HEADINGS:
        return normalized
    h2_match = re.match(r"^##\s+(.+?)\s*$", normalized)
    if not h2_match:
        return None
    title_raw = h2_match.group(1).strip()
    if len(title_raw) >= 4 and title_raw.startswith("**") and title_raw.endswith("**"):
        title_raw = title_raw[2:-2].strip()
    title_raw = re.sub(r"[:：]\s*$", "", title_raw).strip()
    num_match = _NUMBERED_H2_RE.match(title_raw)
    if not num_match:
        return None
    num, label = num_match.group(1), num_match.group(2).strip()
    entry = _CANONICAL_H2_BY_NUMBER.get(num)
    if entry is None:
        return None
    expected_label, canonical = entry
    if num == "6":
        stripped_label = re.sub(r"\s*(?:[（(][^）)]*[）)])\s*$", "", label).strip()
        if stripped_label.casefold() == expected_label:
            return canonical
        return None
    if label == expected_label:
        return canonical
    return None


def _strip_html_comments_line(line: str, in_comment: bool) -> tuple[str, bool]:
    """Strip single-line, multi-line, and unclosed HTML comments outside code fences (F3)."""
    out: list[str] = []
    pos = 0
    while pos < len(line):
        if in_comment:
            end_idx = line.find("-->", pos)
            if end_idx == -1:
                return "".join(out), True
            pos = end_idx + 3
            in_comment = False
        else:
            start_idx = line.find("<!--", pos)
            if start_idx == -1:
                out.append(line[pos:])
                break
            out.append(line[pos:start_idx])
            pos = start_idx + 4
            in_comment = True
    return "".join(out), in_comment


def _has_substantive_section_body(body: str) -> bool:
    """Return True when a section contains real body text (including explicit '无/暂无').

    Rejects empty text, whitespace, HTML comments (including unclosed `<!-- ...`), empty
    bullets/checkboxes, horizontal rules, punctuation-only placeholders, and empty subheadings.
    """
    without_comments = _HTML_COMMENT_RE.sub("", body or "")
    without_comments = _HTML_UNCLOSED_COMMENT_RE.sub("", without_comments)
    for raw_line in without_comments.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if re.match(r"^(?:---+|\*\*\*+|___+)$", line):
            continue
        if re.match(r"^#{3,6}\s*$", line):
            continue
        if re.match(r"^#{3,6}\s+\S", line):
            # Subheading alone does not count as generated content unless another line carries body.
            continue
        stripped = _BULLET_PREFIX_RE.sub("", line)
        # Remove common Markdown emphasis / inline code delimiters before checking content.
        stripped = re.sub(r"[*_`~]+", "", stripped).strip()
        if _SUBSTANTIVE_BODY_RE.search(stripped):
            return True
    return False


def _validate_summary_sections(markdown_text: str, *, stage: str) -> str:
    """Validate a real LLM summary by parsing each required H2 section outside code fences/comments.

    Rejects empty output, missing required headings (including ones only mentioned in prose,
    CommonMark backtick/tilde code blocks, or HTML comments), duplicate required headings, and
    sections with no substantive body (R10 / F3).
    Explicit statements like "无" / "暂无" / "本次会议无新增需求变更点" are valid content.
    """
    cleaned = _unwrap_outer_markdown_fence(markdown_text)
    if not cleaned:
        logger.warning(
            "Summary validation failed: stage=%s reason=empty_response lines=0", stage
        )
        raise AppError(
            code=ErrorCode.PROVIDER_UNREACHABLE,
            status_code=502,
            message=f"LLM summary {stage} returned an empty response",
            details={"stage": stage, "reason": "empty_response"},
        )

    lines = cleaned.splitlines()
    line_count = len(lines)
    section_bodies: dict[str, list[str]] = {}
    duplicates: list[str] = []
    output_lines: list[str] = []
    current_heading: str | None = None
    fence_char: str | None = None
    fence_len = 0
    in_comment = False

    for line in lines:
        if fence_char is not None:
            close_match = re.match(rf"^[ ]{{0,3}}({re.escape(fence_char)}{{{fence_len},}})\s*$", line)
            if close_match:
                fence_char = None
                fence_len = 0
            if current_heading is not None:
                section_bodies[current_heading].append(line)
            output_lines.append(line)
            continue

        stripped_line, in_comment = _strip_html_comments_line(line, in_comment)
        if not stripped_line.strip() and stripped_line != line:
            output_lines.append(line)
            continue

        open_match = _FENCE_OPEN_RE.match(stripped_line)
        if open_match:
            marker = open_match.group(1)
            info = open_match.group(2)
            # CommonMark: backtick fence info strings may not contain backticks.
            if marker[0] == "~" or "`" not in info:
                fence_char = marker[0]
                fence_len = len(marker)
                if current_heading is not None:
                    section_bodies[current_heading].append(stripped_line)
                output_lines.append(line)
                continue

        matched_heading = _match_required_heading(stripped_line)
        if matched_heading is not None:
            if matched_heading in section_bodies:
                duplicates.append(matched_heading)
            else:
                section_bodies[matched_heading] = []
            current_heading = matched_heading
            output_lines.append(matched_heading)
            continue
        if _TOP_HEADING_RE.match(stripped_line):
            current_heading = None
            output_lines.append(line)
            continue
        if current_heading is not None:
            section_bodies[current_heading].append(stripped_line)
        output_lines.append(line)

    if duplicates:
        dup_list = sorted(set(duplicates))
        logger.warning(
            "Summary validation failed: stage=%s reason=duplicate_sections detail=%s lines=%d",
            stage,
            dup_list,
            line_count,
        )
        raise AppError(
            code=ErrorCode.PROVIDER_UNREACHABLE,
            status_code=502,
            message=f"LLM summary {stage} contains duplicate required sections: {', '.join(dup_list)}",
            details={"stage": stage, "reason": "duplicate_sections", "duplicates": dup_list},
        )

    missing = [heading for heading in SUMMARY_SECTION_HEADINGS if heading not in section_bodies]
    if missing:
        logger.warning(
            "Summary validation failed: stage=%s reason=missing_sections detail=%s lines=%d",
            stage,
            missing,
            line_count,
        )
        raise AppError(
            code=ErrorCode.PROVIDER_UNREACHABLE,
            status_code=502,
            message=f"LLM summary {stage} is missing required sections: {', '.join(missing)}",
            details={"stage": stage, "reason": "missing_sections", "missing": missing},
        )

    empty_sections = [
        heading
        for heading in SUMMARY_SECTION_HEADINGS
        if not _has_substantive_section_body("\n".join(section_bodies[heading]))
    ]
    if empty_sections:
        logger.warning(
            "Summary validation failed: stage=%s reason=empty_sections detail=%s lines=%d",
            stage,
            empty_sections,
            line_count,
        )
        raise AppError(
            code=ErrorCode.PROVIDER_UNREACHABLE,
            status_code=502,
            message=f"LLM summary {stage} has empty required sections: {', '.join(empty_sections)}",
            details={"stage": stage, "reason": "empty_sections", "empty": empty_sections},
        )

    return "\n".join(output_lines).strip() + "\n"


async def _collect_llm_text(
    llm_provider: LLMProvider,
    messages: list[dict[str, str]],
    *,
    timeout_ms: int = 60_000,
) -> tuple[str, int, int]:
    parts: list[str] = []
    async for delta in llm_provider.stream_chat(messages, timeout_ms=timeout_ms, temperature=0.2):
        parts.append(delta)
    output = "".join(parts).strip()
    in_tok = estimate_tokens("\n".join(m.get("content", "") for m in messages))
    out_tok = estimate_tokens(output)
    return output, in_tok, out_tok


async def generate_meeting_summary(
    *,
    meeting: MeetingRecord,
    utterances: Sequence[UtteranceView],
    segments: Sequence[SegmentRecord],
    qas: Sequence[MeetingQARecord],
    llm_provider: LLMProvider,
    map_reduce_threshold: int = DEFAULT_MAP_REDUCE_CHAR_THRESHOLD,
    timeout_ms: int = 60_000,
) -> SummaryGenerationResult:
    """Generate a 7-section Markdown meeting summary, using Map-Reduce for long meetings."""
    threshold = max(100, int(map_reduce_threshold))
    total_chars = compute_meeting_char_count(utterances, segments)
    used_map_reduce = total_chars > threshold
    window_budget = max(200, threshold // 2)

    if llm_provider.is_mock:
        mock_md = _build_mock_summary(
            meeting=meeting,
            utterances=utterances,
            segments=segments,
            qas=qas,
            used_map_reduce=used_map_reduce,
            window_char_budget=window_budget,
        )
        in_tok = max(1, estimate_tokens(f"{meeting.title}\n" + "\n".join(u.text for u in utterances)))
        out_tok = estimate_tokens(mock_md)
        return SummaryGenerationResult(
            content_md=mock_md,
            model=llm_provider.model_name,
            provider=llm_provider.provider_name,
            is_mock=True,
            used_map_reduce=used_map_reduce,
            input_tokens=in_tok,
            output_tokens=out_tok,
        )

    items = _collect_window_items(utterances, segments)
    total_in_tokens = 0
    total_out_tokens = 0
    unanswered_qs = _extract_unanswered_questions(segments, qas)

    if used_map_reduce and items:
        windows = split_into_time_windows(items, window_char_budget=window_budget)
        stage_summaries: list[str] = []
        for idx, win in enumerate(windows, start=1):
            win_lines = [
                f"[{_format_ms(it.start_ms)}] {it.speaker_name}: {it.text}"
                + (
                    f" (出处: {'; '.join(f'📎 {c.doc_name} › {c.heading_path}' for c in it.citations)})"
                    if it.citations
                    else ""
                )
                for it in win
            ]
            map_messages = [
                {
                    "role": "system",
                    "content": (
                        "你是严谨的需求评审会议记录整理专家。输入可能是多位远端参会者的多轮问答/抢话记录，"
                        "请先区分提问方诉求、解答方结论与未决争议，再提炼该时间段的议题、结论、"
                        "变更点（保留📎出处）与待确认项。"
                    ),
                },
                {
                    "role": "user",
                    "content": f"会议主题：{meeting.title}\n阶段 {idx}/{len(windows)} 发言记录：\n"
                    + "\n".join(win_lines),
                },
            ]
            stage_text, in_t, out_t = await _collect_llm_text(
                llm_provider, map_messages, timeout_ms=timeout_ms
            )
            if not stage_text.strip():
                raise AppError(
                    code=ErrorCode.PROVIDER_UNREACHABLE,
                    status_code=502,
                    message=f"LLM summary map stage {idx}/{len(windows)} returned an empty response",
                    details={"stage": "summary_map", "stage_index": idx, "reason": "empty_response"},
                )
            total_in_tokens += in_t
            total_out_tokens += out_t
            stage_summaries.append(f"### 阶段 {idx}\n{stage_text}")
        context_body = "\n\n".join(stage_summaries)
    else:
        lines = [
            f"[{_format_ms(it.start_ms)}] {it.speaker_name}: {it.text}"
            + (
                f" (出处: {'; '.join(f'📎 {c.doc_name} › {c.heading_path}' for c in it.citations)})"
                if it.citations
                else ""
            )
            for it in items
        ]
        context_body = "\n".join(lines) or "（无发言记录）"

    headings_spec = "\n".join(SUMMARY_SECTION_HEADINGS)
    unanswered_hint = "\n".join(f"- {q}" for q in unanswered_qs[:10]) or "无"
    reduce_messages = [
        {
            "role": "system",
            "content": (
                "你是专业的需求评审会后纪要生成助手。请严格输出包含以下全部 7 个二级标题的 Markdown 纪要：\n"
                f"{headings_spec}\n"
                "请直接输出纯 Markdown 正文，严禁使用 ```markdown 或 ``` 代码块围栏包裹整篇纪要；\n"
                "上述 7 个二级标题必须保持逐字一致（不要改为三级标题、不要加粗或附加括号后缀），且每个标题下都必须有具体正文（若某项确无内容请明确写「- 暂无」，不得留空）。\n"
                "输入材料可能包含多位远端参会者的对话剧本（如「[角色]：内容」）或残留抢话。"
                "请按「谁提出疑问/诉求、谁给出确认/解答、哪些仍未决」梳理，避免把多人问答误判为单人发言。\n"
                "需求变更点仅可引用提供材料中存在的 `📎 文档名 › 章节` 出处，严禁编造。"
            ),
        },
        {
            "role": "user",
            "content": (
                f"会议主题：{meeting.title}\n"
                f"开始时间：{meeting.started_at}\n"
                f"会议时长：{_format_duration_s(meeting.duration_s)}\n"
                f"会中尚未回答的推荐提问：\n{unanswered_hint}\n\n"
                f"会议记录/阶段摘要：\n{context_body}"
            ),
        },
    ]
    final_raw, in_t, out_t = await _collect_llm_text(
        llm_provider, reduce_messages, timeout_ms=timeout_ms
    )
    total_in_tokens += in_t
    total_out_tokens += out_t
    final_md = _validate_summary_sections(final_raw, stage="reduce")

    return SummaryGenerationResult(
        content_md=final_md,
        model=llm_provider.model_name,
        provider=llm_provider.provider_name,
        is_mock=False,
        used_map_reduce=used_map_reduce,
        input_tokens=total_in_tokens,
        output_tokens=total_out_tokens,
    )


def build_export_filename(meeting_title: str, meeting_id: str) -> str:
    """Build a safe `.md` filename for Content-Disposition attachment download."""
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", (meeting_title or "").strip()).strip(" ._")
    if not cleaned:
        cleaned = meeting_id
    if len(cleaned) > 64:
        cleaned = cleaned[:64].rstrip(" ._")
    return f"{cleaned}-会议纪要.md"
