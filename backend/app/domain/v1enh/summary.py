"""Post-meeting 7-section summary generator with Map-Reduce for long meetings (Contract 05 §1.1)."""

from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Sequence
from dataclasses import dataclass, replace

from app.core.errors import AppError, ErrorCode
from app.providers.base import LLMProvider
from app.providers.openai_compat import OpenAICompatLLMProvider
from app.storage.explain_repo import CitationRecord, MeetingQARecord, SegmentRecord
from app.storage.meeting_repo import MeetingRecord, UtteranceView

from .summary_evidence import (
    NO_EVIDENCE,
    SOURCE_INSTRUCTIONS,
    Source,
    SummaryEvidence,
    SummaryEvidenceFn,
    check_statements,
    escape_source_tokens,
)
from .usage import estimate_tokens

logger = logging.getLogger(__name__)

DEFAULT_MAP_REDUCE_CHAR_THRESHOLD = 6000
DEFAULT_SUMMARY_TEMPLATE_ID = "prd_review"
VALID_SUMMARY_TEMPLATE_IDS: tuple[str, ...] = (
    "prd_review",
    "weekly_sync",
    "tech_design",
    "brief_followup",
)


@dataclass(frozen=True)
class SummarySectionSpec:
    role: str
    title: str
    canonical_heading: str
    case_insensitive: bool = False
    allow_paren_suffix: bool = False


@dataclass(frozen=True)
class SummaryTemplateSpec:
    id: str
    display_name: str
    sections: tuple[SummarySectionSpec, ...]
    action_items_index: int  # 1-based position of Action Items H2
    map_system_prompt: str
    reduce_rules: str

    @property
    def headings(self) -> tuple[str, ...]:
        return tuple(s.canonical_heading for s in self.sections)


def _make_sections(specs: Sequence[tuple[str, str, bool, bool]]) -> tuple[SummarySectionSpec, ...]:
    return tuple(
        SummarySectionSpec(
            role=role,
            title=title,
            canonical_heading=f"## {idx}. {title}",
            case_insensitive=ci,
            allow_paren_suffix=allow_paren,
        )
        for idx, (role, title, ci, allow_paren) in enumerate(specs, start=1)
    )


SUMMARY_TEMPLATES: dict[str, SummaryTemplateSpec] = {
    "prd_review": SummaryTemplateSpec(
        id="prd_review",
        display_name="需求评审",
        sections=_make_sections(
            [
                ("meeting_info", "会议信息", False, False),
                ("topics", "议题列表", False, False),
                ("conclusions", "核心结论", False, False),
                ("prd_changes", "需求变更点", False, False),
                ("open_questions", "待确认问题", False, False),
                ("action_items", "Action Items", True, True),
                ("risks", "风险与依赖", False, False),
            ]
        ),
        action_items_index=6,
        map_system_prompt=(
            "你是严谨的需求评审会议记录整理专家。输入可能是多位远端参会者的多轮问答/抢话记录，"
            "请先区分提问方诉求、解答方结论与未决争议，再提炼该时间段的议题、结论、"
            "变更点（保留该条的来源标记）与待确认项。"
        ),
        reduce_rules=(
            "需求变更点每项必须带来源标记；无可核对的历史 PRD 出处时只写“无可核对的历史 PRD 出处”。"
        ),
    ),
    "weekly_sync": SummaryTemplateSpec(
        id="weekly_sync",
        display_name="周会同步",
        sections=_make_sections(
            [
                ("meeting_info", "会议信息", False, False),
                ("progress", "进展同步", False, False),
                ("conclusions", "关键结论", False, False),
                ("risks", "阻塞与风险", False, False),
                ("action_items", "Action Items", True, True),
            ]
        ),
        action_items_index=5,
        map_system_prompt=(
            "你是严谨的团队周会记录整理专家。请区分各参会者的进展汇报、关键结论、"
            "阻塞/风险与待办事项，避免混淆发言人与责任人。"
        ),
        reduce_rules=(
            "聚焦本周进展同步、关键结论、阻塞与风险和后续 Action Items，仅依据输入材料整理，严禁编造出处。"
        ),
    ),
    "tech_design": SummaryTemplateSpec(
        id="tech_design",
        display_name="技术方案",
        sections=_make_sections(
            [
                ("meeting_info", "会议信息", False, False),
                ("topics", "方案议题", False, False),
                ("architecture_conclusions", "架构与接口结论", False, False),
                ("risks", "风险与折中", False, False),
                ("open_questions", "待确认问题", False, False),
                ("action_items", "Action Items", True, True),
            ]
        ),
        action_items_index=6,
        map_system_prompt=(
            "你是严谨的技术方案评审记录专家。请提取方案议题、架构与接口结论、"
            "关键风险与权衡折中、未决技术问题与后续跟进事项。"
        ),
        reduce_rules=(
            "准确保留接口/架构约束与折中依据，仅依据输入材料整理，严禁编造出处或结论。"
        ),
    ),
    "brief_followup": SummaryTemplateSpec(
        id="brief_followup",
        display_name="短报跟进",
        sections=_make_sections(
            [
                ("one_liner", "一句话结论", False, False),
                ("decisions", "关键决定", False, False),
                ("action_items", "Action Items", True, True),
                ("open_questions", "待确认问题", False, False),
            ]
        ),
        action_items_index=3,
        map_system_prompt=(
            "你是严谨的会议短报整理专家。请提炼本段最核心的一句话结论、关键决定、"
            "待办事项与待确认问题，保持精炼。"
        ),
        reduce_rules=(
            "输出精炼短报，严禁扩写未在会议中提及的内容，严禁编造出处。"
        ),
    ),
}

# Backward-compatible constant for the default `prd_review` 7-section layout.
SUMMARY_SECTION_HEADINGS: tuple[str, ...] = SUMMARY_TEMPLATES[DEFAULT_SUMMARY_TEMPLATE_ID].headings


def get_summary_template(template_id: str) -> SummaryTemplateSpec:
    """Resolve a built-in summary template or raise 422 with zero raw input echo."""
    if not isinstance(template_id, str):
        raise AppError(
            code=ErrorCode.VALIDATION_ERROR,
            status_code=422,
            message="Unsupported summary template_id",
            details={},
        )
    spec = SUMMARY_TEMPLATES.get(template_id)
    if spec is None:
        raise AppError(
            code=ErrorCode.VALIDATION_ERROR,
            status_code=422,
            message="Unsupported summary template_id",
            details={},
        )
    return spec


@dataclass
class SummaryUsageTracker:
    """Accumulates confirmed LLM token consumption across Mock / Map / Reduce stages."""

    input_tokens: int = 0
    output_tokens: int = 0
    consumed_any: bool = False

    def record(self, in_tokens: int, out_tokens: int) -> None:
        self.input_tokens += max(0, int(in_tokens))
        self.output_tokens += max(0, int(out_tokens))
        self.consumed_any = True


@dataclass(frozen=True)
class SummaryGenerationResult:
    content_md: str
    model: str
    provider: str
    is_mock: bool
    used_map_reduce: bool
    input_tokens: int
    output_tokens: int
    template_id: str = DEFAULT_SUMMARY_TEMPLATE_ID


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
    sources: tuple[tuple[str, Source], ...] = ()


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
    explanation fields and candidates are kept once on the first covered
    utterance. Actual sources are bound to individual statements separately.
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


def _bound_items(
    utterances: Sequence[UtteranceView],
    segments: Sequence[SegmentRecord],
    evidence: SummaryEvidence,
) -> list[_WindowItem]:
    """Resolve each segment against all of its utterances before splitting windows."""
    items = _collect_window_items(utterances, segments)
    by_segment = {seg.segment_id: seg for seg in segments}
    positions: dict[str, list[int]] = {}
    for i, item in enumerate(items):
        if item.segment_id:
            positions.setdefault(item.segment_id, []).append(i)
    for segment_id, indices in positions.items():
        seg = by_segment[segment_id]
        if utterances and len(indices) != len(seg.utterance_ids):
            continue  # Incomplete coverage makes a unique match impossible to establish.
        statements = [escape_source_tokens(items[i].text) for i in indices]
        by_item: dict[int, list[tuple[str, Source]]] = {}
        for marks, source in evidence.attach(seg, statements).items():
            i = indices[source.utterance_index]
            by_item.setdefault(i, []).append((marks, source))
        for i, pairs in by_item.items():
            items[i] = replace(items[i], sources=tuple(pairs))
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
    evidence: SummaryEvidence,
) -> list[str]:
    """An exact question and a verifiable answer are required, never a prefix or an echo."""
    by_question: dict[str, list[MeetingQARecord]] = {}
    for qa in qas:
        by_question.setdefault(qa.question.strip(), []).append(qa)
    unanswered: list[str] = []
    seen: set[str] = set()

    for seg in segments:
        exp = seg.explanation
        if exp is None or not exp.questions_md.strip() or seg.meeting_id != evidence.meeting_id:
            continue
        for raw_line in exp.questions_md.splitlines():
            line = re.sub(r"^\s*(?:\d+[.、)）]|[-*•])\s*", "", raw_line).strip()
            if len(line) < 4:
                continue
            if line in seen:
                continue
            if any(
                (qa.segment_id is None or qa.segment_id == seg.segment_id) and evidence.answered(qa)
                for qa in by_question.get(line, ())
            ):
                continue
            seen.add(line)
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
    evidence: SummaryEvidence,
    template_id: str = DEFAULT_SUMMARY_TEMPLATE_ID,
) -> str:
    template = get_summary_template(template_id)
    items = _bound_items(utterances, segments, evidence)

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

    meeting_info_lines = [
        f"- **会议主题**：{meeting.title or '未命名会议'}",
        f"- **开始时间**：{meeting.started_at}",
        f"- **会议时长**：{_format_duration_s(meeting.duration_s)}",
        f"- **参会说话人**：{speaker_str}",
        f"- **生成模式**：Mock 模拟纪要（{template.display_name} · {'Map-Reduce 分段汇总' if used_map_reduce else '单次汇总'}）",
    ]

    topic_lines: list[str] = []
    if used_map_reduce and map_stage_notes:
        topic_lines.extend(map_stage_notes)
    elif items:
        for idx, item in enumerate(items[:12], start=1):
            brief = item.text[:60] + ("…" if len(item.text) > 60 else "")
            topic_lines.append(f"{idx}. `[{_format_ms(item.start_ms)}]` **{item.speaker_name}**：{brief}")
    else:
        topic_lines.append("- 本次会议暂无转写发言记录。")

    conclusion_lines: list[str] = []
    for item in items[:6]:
        summary_line = item.explanation_talk or item.text
        short_line = summary_line[:100] + ("…" if len(summary_line) > 100 else "")
        conclusion_lines.append(f"- {short_line}")
    if not conclusion_lines:
        conclusion_lines.append("- 暂无明确会议结论。")

    prd_change_lines: list[str] = []
    for item in items:
        for markers, source in item.sources:
            prd_change_lines.append(f"- {source.claim}{markers}")
    if not prd_change_lines:
        prd_change_lines.append(f"- {NO_EVIDENCE}")

    unanswered_qs = _extract_unanswered_questions(segments, qas, evidence)
    open_q_lines: list[str] = [f"- {q_text}" for q_text in unanswered_qs[:8]]
    if not open_q_lines:
        open_q_lines.append("- 暂无遗留待确认问题。")

    action_lines: list[str] = []
    for spk in speakers[:4]:
        spk_items = [it for it in items if it.speaker_name == spk]
        if spk_items:
            focus = spk_items[-1].text[:50] + ("…" if len(spk_items[-1].text) > 50 else "")
            action_lines.append(f"- [ ] **@{spk}**：跟进并确认「{focus}」的落地细则与验收口径")
    if not action_lines:
        action_lines.append("- [ ] **@参会人**：会后核对会议结论并同步排期")

    risk_lines = [
        "- **存量数据与兼容性风险**：需确认新老规则切换时的存量数据迁移与灰度策略。",
        "- **逆向与异常依赖**：需提前评估退款、撤销或第三方接口超时的回滚与兜底方案。",
    ]

    one_liner_lines = [
        f"- 围绕「{meeting.title or '未命名会议'}」完成对齐，"
        + (f"核心结论：{(items[0].explanation_talk or items[0].text)[:80]}" if items else "暂无转写发言记录。")
    ]

    role_bodies: dict[str, list[str]] = {
        "meeting_info": meeting_info_lines,
        "topics": topic_lines,
        "progress": topic_lines,
        "conclusions": conclusion_lines,
        "architecture_conclusions": conclusion_lines,
        "decisions": conclusion_lines,
        "prd_changes": prd_change_lines,
        "open_questions": open_q_lines,
        "action_items": action_lines,
        "risks": risk_lines,
        "one_liner": one_liner_lines,
    }

    title = meeting.title or "未命名会议"
    blocks: list[str] = [f"# 会议纪要：{title}", ""]
    for idx, sec in enumerate(template.sections):
        if idx > 0:
            blocks.append("")
        blocks.append(sec.canonical_heading)
        body = role_bodies[sec.role]
        blocks.extend(body if sec.role == "prd_changes" else map(escape_source_tokens, body))
    return "\n".join(blocks).strip() + "\n"


_FENCE_OPEN_RE = re.compile(r"^[ ]{0,3}(`{3,}|~{3,})(.*)$")
_OUTER_MD_FENCE_OPEN_RE = re.compile(
    r"^[ ]{0,3}(`{3,}|~{3,})[ \t]*(?:markdown|md)[ \t]*$", re.IGNORECASE
)
_TOP_HEADING_RE = re.compile(r"^[ ]{0,3}#{1,2}\s+\S")
_ATX_H2_RE = re.compile(r"^[ ]{0,3}##\s+(.+?)\s*$")
_HTML_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)
_HTML_UNCLOSED_COMMENT_RE = re.compile(r"<!--.*$", re.DOTALL)
_BULLET_PREFIX_RE = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s*(?:\[[ xX]\]\s*)?")
_SUBSTANTIVE_BODY_RE = re.compile(r"[0-9A-Za-z\u4e00-\u9fff]")
_NUMBERED_H2_RE = re.compile(r"^([1-9]\d*)\s*[.、]\s*(.+?)\s*$")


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


def _match_required_heading(
    raw_line: str,
    template: SummaryTemplateSpec | None = None,
) -> str | None:
    """Match a real ATX H2 line (at most 3 leading spaces, outside fences/comments)
    to its canonical template heading by semantic role (no hardcoded section index)."""
    spec = template if template is not None else SUMMARY_TEMPLATES[DEFAULT_SUMMARY_TEMPLATE_ID]
    # CommonMark: lines indented >= 4 spaces or starting with a tab are indented code blocks.
    if raw_line.startswith("\t") or raw_line.startswith("    "):
        return None
    h2_match = _ATX_H2_RE.match(raw_line)
    if not h2_match:
        return None
    normalized_full = re.sub(r"\s+", " ", raw_line.strip())
    if normalized_full in spec.headings:
        return normalized_full

    title_raw = re.sub(r"\s+", " ", h2_match.group(1)).strip()
    title_raw = re.sub(r"[:：]\s*$", "", title_raw).strip()
    if len(title_raw) >= 4 and title_raw.startswith("**") and title_raw.endswith("**"):
        title_raw = title_raw[2:-2].strip()
    title_raw = re.sub(r"[:：]\s*$", "", title_raw).strip()

    num_match = _NUMBERED_H2_RE.match(title_raw)
    if num_match:
        num = int(num_match.group(1))
        label = num_match.group(2).strip()
        if num < 1 or num > len(spec.sections):
            return None
        candidates = (spec.sections[num - 1],)
    else:
        return None

    for sec in candidates:
        cand_label = label
        if sec.allow_paren_suffix:
            cand_label = re.sub(r"\s*(?:[（(][^）)]*[）)])\s*$", "", cand_label).strip()
        if sec.case_insensitive:
            if cand_label.casefold() == sec.title.casefold():
                return sec.canonical_heading
        else:
            if cand_label == sec.title:
                return sec.canonical_heading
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


def _validate_summary_sections(
    markdown_text: str,
    *,
    stage: str,
    template_id: str = DEFAULT_SUMMARY_TEMPLATE_ID,
) -> str:
    """Validate a real LLM summary against the selected built-in template.

    Rejects empty output, missing required headings (including ones only mentioned in prose,
    CommonMark backtick/tilde code blocks, 4-space/tab indented code blocks, or HTML comments),
    duplicate required headings, extra H2 headings, out-of-order H2 headings, and sections
    with no substantive body. Explicit statements like "无" / "暂无" remain valid.
    """
    template = get_summary_template(template_id)
    expected_headings = template.headings
    cleaned = _unwrap_outer_markdown_fence(markdown_text)
    if not cleaned:
        logger.warning(
            "Summary validation failed: template=%s stage=%s reason=empty_response lines=0",
            template.id,
            stage,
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
    seen_order: list[str] = []
    duplicates: list[str] = []
    extra_headings: list[str] = []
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

        matched_heading = _match_required_heading(stripped_line, template)
        if matched_heading is not None:
            if matched_heading in section_bodies:
                duplicates.append(matched_heading)
            else:
                section_bodies[matched_heading] = []
                seen_order.append(matched_heading)
            current_heading = matched_heading
            output_lines.append(matched_heading)
            continue
        if (
            not stripped_line.startswith("\t")
            and not stripped_line.startswith("    ")
            and _ATX_H2_RE.match(stripped_line)
        ):
            extra_headings.append(re.sub(r"\s+", " ", stripped_line.strip()))
            current_heading = None
            output_lines.append(line)
            continue
        if (
            not stripped_line.startswith("\t")
            and not stripped_line.startswith("    ")
            and _TOP_HEADING_RE.match(stripped_line)
        ):
            current_heading = None
            output_lines.append(line)
            continue
        if current_heading is not None:
            section_bodies[current_heading].append(stripped_line)
        output_lines.append(line)

    if duplicates:
        dup_list = sorted(set(duplicates))
        logger.warning(
            "Summary validation failed: template=%s stage=%s reason=duplicate_sections detail=%s lines=%d",
            template.id,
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

    if extra_headings:
        logger.warning(
            "Summary validation failed: template=%s stage=%s reason=extra_sections count=%d lines=%d",
            template.id,
            stage,
            len(extra_headings),
            line_count,
        )
        raise AppError(
            code=ErrorCode.PROVIDER_UNREACHABLE,
            status_code=502,
            message=f"LLM summary {stage} contains unexpected H2 sections",
            details={"stage": stage, "reason": "extra_sections", "extra_count": len(extra_headings)},
        )

    missing = [heading for heading in expected_headings if heading not in section_bodies]
    if missing:
        logger.warning(
            "Summary validation failed: template=%s stage=%s reason=missing_sections detail=%s lines=%d",
            template.id,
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

    if tuple(seen_order) != expected_headings:
        logger.warning(
            "Summary validation failed: template=%s stage=%s reason=out_of_order_sections lines=%d",
            template.id,
            stage,
            line_count,
        )
        raise AppError(
            code=ErrorCode.PROVIDER_UNREACHABLE,
            status_code=502,
            message=f"LLM summary {stage} sections are out of order for template {template.id}",
            details={"stage": stage, "reason": "out_of_order_sections"},
        )

    empty_sections = [
        heading
        for heading in expected_headings
        if not _has_substantive_section_body("\n".join(section_bodies[heading]))
    ]
    if empty_sections:
        logger.warning(
            "Summary validation failed: template=%s stage=%s reason=empty_sections detail=%s lines=%d",
            template.id,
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
    usage_tracker: SummaryUsageTracker | None = None,
) -> tuple[str, int, int]:
    # A previous stage may have swallowed cancellation during meeting deletion.
    if (task := asyncio.current_task()) is not None and task.cancelling():
        raise asyncio.CancelledError
    parts: list[str] = []
    completed = False
    try:
        async for delta in llm_provider.stream_chat(messages, timeout_ms=timeout_ms, temperature=0.2):
            parts.append(delta)
        completed = True
    finally:
        # Take one snapshot per stage, including error/EOF/cancellation. Only
        # missing counters are estimated from actual prompts and raw output.
        # A reported total alone cannot establish either category's share.
        counts = llm_provider.checked_usage if isinstance(llm_provider, OpenAICompatLLMProvider) else {}
        raw = "".join(parts)
        in_tok = counts.get("prompt_tokens")
        if in_tok is None:
            in_tok = estimate_tokens("\n".join(m.get("content", "") for m in messages))
        out_tok = counts.get("completion_tokens")
        if out_tok is None:
            out_tok = estimate_tokens(raw)
        if usage_tracker is not None and (completed or raw or any(counts.values())):
            usage_tracker.record(in_tok, out_tok)
    return raw.strip(), in_tok, out_tok


async def generate_meeting_summary(
    *,
    meeting: MeetingRecord,
    utterances: Sequence[UtteranceView],
    segments: Sequence[SegmentRecord],
    qas: Sequence[MeetingQARecord],
    llm_provider: LLMProvider,
    template_id: str = DEFAULT_SUMMARY_TEMPLATE_ID,
    map_reduce_threshold: int = DEFAULT_MAP_REDUCE_CHAR_THRESHOLD,
    timeout_ms: int = 60_000,
    usage_tracker: SummaryUsageTracker | None = None,
    summary_evidence_fn: SummaryEvidenceFn | None = None,
) -> SummaryGenerationResult:
    """Generate a Markdown meeting summary using one of the 4 built-in templates."""
    template = get_summary_template(template_id)
    threshold = max(100, int(map_reduce_threshold))
    total_chars = compute_meeting_char_count(utterances, segments)
    used_map_reduce = total_chars > threshold
    window_budget = max(200, threshold // 2)
    evidence = SummaryEvidence(meeting.id, summary_evidence_fn)
    changes_heading = next(
        (s.canonical_heading for s in template.sections if s.role == "prd_changes"), None
    )

    if llm_provider.is_mock:
        mock_md = _build_mock_summary(
            meeting=meeting,
            utterances=utterances,
            segments=segments,
            qas=qas,
            used_map_reduce=used_map_reduce,
            window_char_budget=window_budget,
            evidence=evidence,
            template_id=template.id,
        )
        evidence.verify_current()
        mock_md, _ = check_statements(
            mock_md, evidence.sources, headings=template.headings, changes_heading=changes_heading
        )
        in_tok = max(1, estimate_tokens(f"{meeting.title}\n" + "\n".join(u.text for u in utterances)))
        out_tok = estimate_tokens(mock_md)
        if usage_tracker is not None:
            usage_tracker.record(in_tok, out_tok)
        return SummaryGenerationResult(
            content_md=mock_md,
            model=llm_provider.model_name,
            provider=llm_provider.provider_name,
            is_mock=True,
            used_map_reduce=used_map_reduce,
            input_tokens=in_tok,
            output_tokens=out_tok,
            template_id=template.id,
        )

    items = _bound_items(utterances, segments, evidence)
    total_in_tokens = 0
    total_out_tokens = 0
    title = escape_source_tokens(meeting.title)

    def window_context(window: Sequence[_WindowItem]) -> tuple[str, dict[str, Source]]:
        # The user content cannot mint source markers. Insert each verified
        # group immediately after its own sentence without duplicating speech.
        sources: dict[str, Source] = {}
        lines = []
        for item in window:
            prefix = escape_source_tokens(f"[{_format_ms(item.start_ms)}] {item.speaker_name}: ")
            text = escape_source_tokens(item.text)
            parts, start = [prefix], 0
            for markers, source in item.sources:
                sources[markers] = source
                parts.extend((text[start:source.end], " ", markers))
                start = source.end
            parts.append(text[start:])
            lines.append("".join(parts))
        return "\n".join(lines), sources

    mapped: set[str] | None = None
    if used_map_reduce and items:
        windows = split_into_time_windows(items, window_char_budget=window_budget)
        stage_summaries: list[str] = []
        mapped = set()
        for idx, win in enumerate(windows, start=1):
            if idx > 1:
                evidence.verify_current(segment_ids={item.segment_id for item in win if item.sources})
            win_text, win_sources = window_context(win)
            map_messages = [
                {"role": "system", "content": template.map_system_prompt + SOURCE_INSTRUCTIONS},
                {
                    "role": "user",
                    "content": f"会议主题：{title}\n阶段 {idx}/{len(windows)} 发言记录：\n{win_text}",
                },
            ]
            stage_text, in_t, out_t = await _collect_llm_text(
                llm_provider, map_messages, timeout_ms=timeout_ms, usage_tracker=usage_tracker
            )
            total_in_tokens += in_t
            total_out_tokens += out_t
            if not stage_text.strip():
                raise AppError(
                    code=ErrorCode.PROVIDER_UNREACHABLE,
                    status_code=502,
                    message=f"LLM summary map stage {idx}/{len(windows)} returned an empty response",
                    details={"stage": "summary_map", "stage_index": idx, "reason": "empty_response"},
                )
            stage_text, accepted = check_statements(stage_text, win_sources)
            mapped.update(accepted)
            stage_summaries.append(f"### 阶段 {idx}\n{stage_text}")
        evidence.verify_current()
        context_body = "\n\n".join(stage_summaries)
    else:
        context_body, _ = window_context(items)
        context_body = context_body or "（无发言记录）"

    headings_spec = "\n".join(template.headings)
    section_count = len(template.sections)
    unanswered_qs = _extract_unanswered_questions(segments, qas, evidence)
    unanswered_hint = "\n".join(f"- {escape_source_tokens(q)}" for q in unanswered_qs[:10]) or "无"
    reduce_messages = [
        {
            "role": "system",
            "content": (
                f"你是专业的会议纪要生成助手（当前模板：{template.display_name}）。"
                f"请严格按顺序输出以下全部 {section_count} 个二级标题的 Markdown 纪要：\n"
                f"{headings_spec}\n"
                "请直接输出纯 Markdown 正文，严禁使用 ```markdown 或 ``` 代码块围栏包裹整篇纪要；\n"
                f"上述 {section_count} 个二级标题必须逐字一致、顺序不变且不得新增多余二级标题"
                "（不要改为三级标题、不要加粗或附加括号后缀），且每个标题下都必须有具体正文（若某项确无内容请明确写「- 暂无」，不得留空）。\n"
                "输入材料可能包含多位远端参会者的对话剧本（如「[角色]：内容」）或残留抢话。"
                "请按「谁提出疑问/诉求、谁给出确认/解答、哪些仍未决」梳理，避免把多人问答误判为单人发言。\n"
                f"{template.reduce_rules}{SOURCE_INSTRUCTIONS}"
                "如输入为阶段摘要，带标记的整条陈述与标记须逐字沿用，不合并、不改写、不补标。"
            ),
        },
        {
            "role": "user",
            "content": (
                f"会议主题：{title}\n"
                f"开始时间：{meeting.started_at}\n"
                f"会议时长：{_format_duration_s(meeting.duration_s)}\n"
                f"会中尚未回答的推荐提问：\n{unanswered_hint}\n\n"
                f"会议记录/阶段摘要：\n{context_body}"
            ),
        },
    ]
    final_raw, in_t, out_t = await _collect_llm_text(
        llm_provider, reduce_messages, timeout_ms=timeout_ms, usage_tracker=usage_tracker
    )
    total_in_tokens += in_t
    total_out_tokens += out_t
    final_md = _validate_summary_sections(final_raw, stage="reduce", template_id=template.id)
    evidence.verify_current()
    final_md, _ = check_statements(
        final_md,
        evidence.sources if mapped is None or mapped else {},
        headings=template.headings,
        changes_heading=changes_heading,
        mapped=mapped,
    )

    return SummaryGenerationResult(
        content_md=final_md,
        model=llm_provider.model_name,
        provider=llm_provider.provider_name,
        is_mock=False,
        used_map_reduce=used_map_reduce,
        input_tokens=total_in_tokens,
        output_tokens=total_out_tokens,
        template_id=template.id,
    )


def build_export_filename(meeting_title: str, meeting_id: str) -> str:
    """Build a safe `.md` filename for Content-Disposition attachment download."""
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", (meeting_title or "").strip()).strip(" ._")
    if not cleaned:
        cleaned = meeting_id
    if len(cleaned) > 64:
        cleaned = cleaned[:64].rstrip(" ._")
    return f"{cleaned}-会议纪要.md"
