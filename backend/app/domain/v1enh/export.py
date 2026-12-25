"""Transcript & summary multi-format export renderers (Contract 05 §3.1 / §3.2, 20 号增量裁决).

Architectural boundary:
- Must NEVER import `app.domain.kb`, `app.domain.realtime`, `app.domain.explain`,
  `app.domain.session_state`, or `app.api.*`.
- Pure local rendering: no persistence, no network, no third-party dependency beyond the
  already-bundled `python-docx`. Every artifact is generated in-process on this machine.
"""

from __future__ import annotations

import csv
import html as html_lib
import io
import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass

from docx import Document
from docx.oxml.ns import qn

from app.storage.meeting_repo import UtteranceView
from app.storage.v1enh_repo import ActionItemWithMeetingRecord

from .summary import build_export_filename

TRANSCRIPT_EXPORT_FORMATS: tuple[str, ...] = ("srt", "vtt", "txt", "md")
SUMMARY_EXPORT_FORMATS: tuple[str, ...] = ("md", "docx", "html")
ACTION_ITEMS_EXPORT_FORMATS: tuple[str, ...] = ("md", "csv")
TRANSCRIPT_EXPORT_CHANNELS: tuple[str, ...] = ("all", "loopback", "mic")

TEXT_PLAIN_MEDIA_TYPE = "text/plain; charset=utf-8"
VTT_MEDIA_TYPE = "text/vtt; charset=utf-8"
MARKDOWN_MEDIA_TYPE = "text/markdown; charset=utf-8"
CSV_MEDIA_TYPE = "text/csv; charset=utf-8"
HTML_MEDIA_TYPE = "text/html; charset=utf-8"
DOCX_MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"

_CSV_FORMULA_PREFIXES = ("=", "+", "-", "@")
_CSV_CTRL_PREFIXES = ("\t", "\r", "\n")
_MD_ESCAPE_RE = re.compile(r"([\\|\[\]()<>`])")
_ACTION_ITEMS_EXPORT_HEADERS: tuple[str, ...] = (
    "会议名称",
    "会议日期",
    "任务",
    "负责人",
    "截止时间",
    "优先级",
    "状态",
    "原句时间",
    "证据状态",
    "数据来源",
)

_MONO_FONT = "Consolas"
_SUMMARY_FILENAME_SUFFIX = "-会议纪要.md"

_WHITESPACE_RE = re.compile(r"\s+")
_FENCE_RE = re.compile(r"^\s*(`{3,}|~{3,})")
_HEADING_RE = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
_HR_RE = re.compile(r"^\s*(?:-{3,}|\*{3,}|_{3,})\s*$")
_BULLET_RE = re.compile(r"^\s*[-*+]\s+(.*)$")
_ORDERED_RE = re.compile(r"^\s*\d+[.)]\s+(.*)$")
_QUOTE_RE = re.compile(r"^\s*>\s?(.*)$")
_TABLE_SEP_RE = re.compile(
    r"^\s*\|?\s*:?-{3,}:?\s*(?:\|\s*:?-{3,}:?\s*)*\|?\s*$"
    r"|^\s*\|\s*:?-{3,}:?\s*\|\s*$"
)
_INLINE_DOCX_RE = re.compile(
    r"(\*\*(?P<bold>[^*]+?)\*\*|`(?P<code>[^`]+)`|\*(?P<italic>[^*\s][^*]*?)\*)"
)
_HTML_BOLD_RE = re.compile(r"\*\*(.+?)\*\*")
_HTML_CODE_RE = re.compile(r"`([^`]+)`")
_HTML_ITALIC_RE = re.compile(r"(?<!\*)\*([^*\s][^*]*?)\*(?!\*)")

_HTML_STYLE = """\
:root { color-scheme: light; }
body {
  margin: 0;
  padding: 32px 16px;
  background: #f5f6f8;
  color: #1f2329;
  font-family: "Microsoft YaHei", "PingFang SC", "Noto Sans CJK SC", sans-serif;
  line-height: 1.7;
}
.doc {
  max-width: 860px;
  margin: 0 auto;
  padding: 32px 40px;
  background: #ffffff;
  border: 1px solid #e5e6eb;
  border-radius: 8px;
}
h1 { font-size: 24px; margin: 0 0 20px; }
h2 { font-size: 19px; margin: 28px 0 12px; border-bottom: 1px solid #e5e6eb; padding-bottom: 6px; }
h3 { font-size: 16px; margin: 20px 0 8px; }
h4, h5, h6 { font-size: 14px; margin: 16px 0 8px; }
p { margin: 8px 0; }
ul, ol { margin: 8px 0; padding-left: 24px; }
li { margin: 4px 0; }
blockquote {
  margin: 12px 0;
  padding: 8px 14px;
  border-left: 3px solid #c9cdd4;
  color: #4e5969;
  background: #f7f8fa;
}
pre {
  margin: 12px 0;
  padding: 12px 14px;
  background: #f7f8fa;
  border: 1px solid #e5e6eb;
  border-radius: 4px;
  overflow-x: auto;
  font-family: "Consolas", "Courier New", monospace;
  white-space: pre-wrap;
  word-break: break-word;
}
code { font-family: "Consolas", "Courier New", monospace; }
table { border-collapse: collapse; width: 100%; margin: 12px 0; }
th, td { border: 1px solid #e5e6eb; padding: 6px 10px; text-align: left; vertical-align: top; }
th { background: #f2f3f5; }
"""


@dataclass(frozen=True)
class ExportArtifact:
    """A fully rendered downloadable file (bytes + media type + UTF-8 filename)."""

    filename: str
    content: bytes
    media_type: str

    @property
    def extension(self) -> str:
        return f".{self.filename.rsplit('.', 1)[-1]}"


@dataclass(frozen=True)
class _Block:
    kind: str  # heading | paragraph | bullets | numbers | code | quote | table
    level: int = 0
    lines: tuple[str, ...] = ()
    rows: tuple[tuple[str, ...], ...] = ()


# ---------------------------------------------------------------------------
# Filenames
# ---------------------------------------------------------------------------


def _sanitized_title(meeting_title: str, meeting_id: str) -> str:
    base = build_export_filename(meeting_title, meeting_id)
    if base.endswith(_SUMMARY_FILENAME_SUFFIX):
        return base[: -len(_SUMMARY_FILENAME_SUFFIX)]
    return base


def build_summary_export_filename(meeting_title: str, meeting_id: str, extension: str) -> str:
    """Build a safe summary filename; `extension` must include the leading dot."""
    return f"{_sanitized_title(meeting_title, meeting_id)}-会议纪要{extension}"


def build_transcript_export_filename(meeting_title: str, meeting_id: str, extension: str) -> str:
    """Build a safe transcript filename; `extension` must include the leading dot."""
    return f"{_sanitized_title(meeting_title, meeting_id)}-会议转写{extension}"


# ---------------------------------------------------------------------------
# Transcript renderers
# ---------------------------------------------------------------------------


def _format_timestamp(ms: int, *, separator: str) -> str:
    clamped = max(0, int(ms))
    hours, rem = divmod(clamped, 3_600_000)
    minutes, rem = divmod(rem, 60_000)
    seconds, millis = divmod(rem, 1000)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d}{separator}{millis:03d}"


def _format_clock(ms: int) -> str:
    return _format_timestamp(ms, separator=",")[:8]


def _cue_bounds(start_ms: int, end_ms: int) -> tuple[int, int]:
    start = max(0, int(start_ms))
    end = max(0, int(end_ms))
    if end <= start:
        # SRT / VTT require end > start; degenerate rows get a 1ms cue so no content is dropped.
        end = start + 1
    return start, end


def _normalize_inline(text: str) -> str:
    return _WHITESPACE_RE.sub(" ", (text or "").strip())


def _speaker_label(utterance: UtteranceView) -> str:
    return _normalize_inline(utterance.speaker_name) or "未知说话人"


def _cue_text(utterance: UtteranceView) -> str:
    speaker = _speaker_label(utterance)
    text = _normalize_inline(utterance.text)
    return f"{speaker}：{text}" if text else speaker


def render_transcript_srt(utterances: Sequence[UtteranceView]) -> str:
    """Render one SRT cue per utterance (`end > start` guaranteed, indices contiguous)."""
    blocks: list[str] = []
    for index, utterance in enumerate(utterances, start=1):
        start, end = _cue_bounds(utterance.start_ms, utterance.end_ms)
        blocks.append(
            f"{index}\n"
            f"{_format_timestamp(start, separator=',')} --> "
            f"{_format_timestamp(end, separator=',')}\n"
            f"{_cue_text(utterance)}"
        )
    return "\n\n".join(blocks) + "\n" if blocks else ""


def render_transcript_vtt(utterances: Sequence[UtteranceView]) -> str:
    """Render a WebVTT file with one cue per utterance."""
    blocks: list[str] = ["WEBVTT"]
    for index, utterance in enumerate(utterances, start=1):
        start, end = _cue_bounds(utterance.start_ms, utterance.end_ms)
        blocks.append(
            f"{index}\n"
            f"{_format_timestamp(start, separator='.')} --> "
            f"{_format_timestamp(end, separator='.')}\n"
            f"{_cue_text(utterance)}"
        )
    return "\n\n".join(blocks) + "\n"


def render_transcript_txt(utterances: Sequence[UtteranceView]) -> str:
    """Render plain text lines `[HH:MM:SS] 说话人：文本`."""
    lines = [
        f"[{_format_clock(max(0, int(utterance.start_ms)))}] {_cue_text(utterance)}"
        for utterance in utterances
    ]
    return "\n".join(lines) + "\n" if lines else ""


def render_transcript_md(meeting_title: str, utterances: Sequence[UtteranceView]) -> str:
    """Render a Markdown transcript with a title heading and one bullet per utterance."""
    title = _normalize_inline(meeting_title) or "未命名会议"
    lines = [f"# 会议转写：{title}", ""]
    for utterance in utterances:
        clock = _format_clock(max(0, int(utterance.start_ms)))
        speaker = _speaker_label(utterance)
        text = _normalize_inline(utterance.text)
        suffix = f"：{text}" if text else ""
        lines.append(f"- [{clock}] **{speaker}**{suffix}")
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------
# Minimal Markdown block parser (shared by DOCX / HTML renderers)
# ---------------------------------------------------------------------------


def _split_table_row(line: str) -> list[str]:
    stripped = line.strip()
    if stripped.startswith("|"):
        stripped = stripped[1:]
    if stripped.endswith("|") and not stripped.endswith("\\|"):
        stripped = stripped[:-1]

    cells: list[str] = []
    buf: list[str] = []
    idx = 0
    while idx < len(stripped):
        ch = stripped[idx]
        if ch == "\\" and idx + 1 < len(stripped) and stripped[idx + 1] == "|":
            buf.append("|")
            idx += 2
            continue
        if ch == "|":
            cells.append("".join(buf).strip())
            buf = []
            idx += 1
            continue
        buf.append(ch)
        idx += 1
    cells.append("".join(buf).strip())
    return cells


def _starts_block(line: str, next_line: str | None) -> bool:
    if _FENCE_RE.match(line) or _HEADING_RE.match(line) or _HR_RE.match(line):
        return True
    if _BULLET_RE.match(line) or _ORDERED_RE.match(line) or _QUOTE_RE.match(line):
        return True
    return next_line is not None and "|" in line and bool(_TABLE_SEP_RE.match(next_line))


def _parse_markdown_blocks(content_md: str) -> list[_Block]:
    lines = (content_md or "").replace("\r\n", "\n").replace("\r", "\n").split("\n")
    blocks: list[_Block] = []
    i = 0
    total = len(lines)

    while i < total:
        line = lines[i]
        if not line.strip():
            i += 1
            continue

        fence = _FENCE_RE.match(line)
        if fence:
            marker = fence.group(1)[0]
            i += 1
            code_lines: list[str] = []
            while i < total:
                closing = _FENCE_RE.match(lines[i])
                if closing and closing.group(1)[0] == marker:
                    i += 1
                    break
                code_lines.append(lines[i])
                i += 1
            blocks.append(_Block(kind="code", lines=tuple(code_lines)))
            continue

        heading = _HEADING_RE.match(line)
        if heading:
            blocks.append(
                _Block(
                    kind="heading",
                    level=len(heading.group(1)),
                    lines=(heading.group(2).strip(),),
                )
            )
            i += 1
            continue

        if _HR_RE.match(line):
            i += 1
            continue

        if "|" in line and i + 1 < total and _TABLE_SEP_RE.match(lines[i + 1]):
            header = _split_table_row(line)
            i += 2
            rows: list[tuple[str, ...]] = []
            while i < total and lines[i].strip() and "|" in lines[i]:
                rows.append(tuple(_split_table_row(lines[i])))
                i += 1
            blocks.append(_Block(kind="table", level=1, lines=tuple(header), rows=tuple(rows)))
            continue

        bullet = _BULLET_RE.match(line)
        if bullet:
            items: list[str] = []
            while i < total:
                match = _BULLET_RE.match(lines[i])
                if not match:
                    break
                items.append(match.group(1).strip())
                i += 1
            blocks.append(_Block(kind="bullets", lines=tuple(items)))
            continue

        if _ORDERED_RE.match(line):
            items = []
            while i < total:
                match = _ORDERED_RE.match(lines[i])
                if not match:
                    break
                items.append(match.group(1).strip())
                i += 1
            blocks.append(_Block(kind="numbers", lines=tuple(items)))
            continue

        if _QUOTE_RE.match(line):
            quoted: list[str] = []
            while i < total:
                match = _QUOTE_RE.match(lines[i])
                if not match:
                    break
                quoted.append(match.group(1).strip())
                i += 1
            blocks.append(_Block(kind="quote", lines=tuple(quoted)))
            continue

        paragraph: list[str] = []
        while i < total:
            current = lines[i]
            if not current.strip():
                break
            next_line = lines[i + 1] if i + 1 < total else None
            if paragraph and _starts_block(current, next_line):
                break
            paragraph.append(current.strip())
            i += 1
        blocks.append(_Block(kind="paragraph", lines=tuple(paragraph)))

    return blocks


# ---------------------------------------------------------------------------
# Summary DOCX renderer
# ---------------------------------------------------------------------------


def _style_code_run(run: object) -> None:
    font = getattr(run, "font", None)
    if font is not None:
        font.name = _MONO_FONT
    try:
        rpr = run._element.get_or_add_rPr()  # type: ignore[attr-defined]
        rpr.get_or_add_rFonts().set(qn("w:eastAsia"), _MONO_FONT)
    except AttributeError:  # pragma: no cover - defensive against python-docx API drift
        pass


def _append_inline_runs(paragraph: object, text: str) -> None:
    pos = 0
    for match in _INLINE_DOCX_RE.finditer(text):
        if match.start() > pos:
            paragraph.add_run(text[pos : match.start()])  # type: ignore[attr-defined]
        if match.group("bold") is not None:
            paragraph.add_run(match.group("bold")).bold = True  # type: ignore[attr-defined]
        elif match.group("code") is not None:
            _style_code_run(paragraph.add_run(match.group("code")))  # type: ignore[attr-defined]
        else:
            paragraph.add_run(match.group("italic")).italic = True  # type: ignore[attr-defined]
        pos = match.end()
    if pos < len(text):
        paragraph.add_run(text[pos:])  # type: ignore[attr-defined]


def render_summary_docx(content_md: str, *, title: str = "") -> bytes:
    """Render summary Markdown into a `.docx` (headings / lists / code blocks / simple tables)."""
    document = Document()
    if title:
        document.core_properties.title = title

    for block in _parse_markdown_blocks(content_md):
        if block.kind == "heading":
            heading = document.add_heading(level=min(max(block.level, 1), 9))
            _append_inline_runs(heading, block.lines[0] if block.lines else "")
        elif block.kind == "bullets":
            for item in block.lines:
                _append_inline_runs(document.add_paragraph(style="List Bullet"), item)
        elif block.kind == "numbers":
            for item in block.lines:
                _append_inline_runs(document.add_paragraph(style="List Number"), item)
        elif block.kind == "code":
            paragraph = document.add_paragraph()
            _style_code_run(paragraph.add_run("\n".join(block.lines)))
        elif block.kind == "quote":
            for item in block.lines:
                _append_inline_runs(document.add_paragraph(), item)
        elif block.kind == "table":
            cols = max(1, len(block.lines))
            table = document.add_table(rows=1, cols=cols)
            try:
                table.style = "Table Grid"
            except KeyError:  # pragma: no cover - template without Table Grid
                pass
            for idx in range(cols):
                cell_paragraph = table.rows[0].cells[idx].paragraphs[0]
                _append_inline_runs(cell_paragraph, block.lines[idx] if idx < len(block.lines) else "")
                for run in cell_paragraph.runs:
                    run.bold = True
            for row in block.rows:
                cells = table.add_row().cells
                for idx in range(cols):
                    _append_inline_runs(
                        cells[idx].paragraphs[0],
                        row[idx] if idx < len(row) else "",
                    )
        else:
            for item in block.lines:
                _append_inline_runs(document.add_paragraph(), item)

    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


# ---------------------------------------------------------------------------
# Summary HTML renderer
# ---------------------------------------------------------------------------


def _inline_html(text: str) -> str:
    escaped = html_lib.escape(text, quote=True)
    escaped = _HTML_BOLD_RE.sub(r"<strong>\1</strong>", escaped)
    escaped = _HTML_CODE_RE.sub(r"<code>\1</code>", escaped)
    return _HTML_ITALIC_RE.sub(r"<em>\1</em>", escaped)


def _first_heading(content_md: str) -> str:
    for block in _parse_markdown_blocks(content_md):
        if block.kind == "heading" and block.lines:
            return block.lines[0]
    return ""


def render_summary_html(content_md: str, *, title: str = "") -> str:
    """Render summary Markdown into a self-contained HTML file (all body text escaped)."""
    doc_title = _normalize_inline(title) or _first_heading(content_md) or "会议纪要"
    parts: list[str] = []

    for block in _parse_markdown_blocks(content_md):
        if block.kind == "heading":
            level = min(max(block.level, 1), 6)
            parts.append(f"<h{level}>{_inline_html(block.lines[0] if block.lines else '')}</h{level}>")
        elif block.kind == "bullets":
            items = "".join(f"<li>{_inline_html(item)}</li>" for item in block.lines)
            parts.append(f"<ul>{items}</ul>")
        elif block.kind == "numbers":
            items = "".join(f"<li>{_inline_html(item)}</li>" for item in block.lines)
            parts.append(f"<ol>{items}</ol>")
        elif block.kind == "code":
            code = html_lib.escape("\n".join(block.lines), quote=True)
            parts.append(f"<pre><code>{code}</code></pre>")
        elif block.kind == "quote":
            inner = "".join(f"<p>{_inline_html(item)}</p>" for item in block.lines)
            parts.append(f"<blockquote>{inner}</blockquote>")
        elif block.kind == "table":
            cols = max(1, len(block.lines))
            head = "".join(
                f"<th>{_inline_html(block.lines[idx] if idx < len(block.lines) else '')}</th>"
                for idx in range(cols)
            )
            body_rows = []
            for row in block.rows:
                cells = "".join(
                    f"<td>{_inline_html(row[idx] if idx < len(row) else '')}</td>"
                    for idx in range(cols)
                )
                body_rows.append(f"<tr>{cells}</tr>")
            parts.append(
                f"<table><thead><tr>{head}</tr></thead><tbody>{''.join(body_rows)}</tbody></table>"
            )
        else:
            parts.extend(f"<p>{_inline_html(item)}</p>" for item in block.lines)

    body = "\n".join(parts)
    return (
        "<!DOCTYPE html>\n"
        '<html lang="zh-CN">\n'
        "<head>\n"
        '<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        f"<title>{html_lib.escape(doc_title, quote=True)}</title>\n"
        f"<style>\n{_HTML_STYLE}</style>\n"
        "</head>\n"
        "<body>\n"
        f'<main class="doc">\n{body}\n</main>\n'
        "</body>\n"
        "</html>\n"
    )


# ---------------------------------------------------------------------------
# Wave 22 Action Items local export (MD / CSV, strict 10-column whitelist, REV-H-04)
# ---------------------------------------------------------------------------


def _escape_csv_formula(value: str) -> str:
    """Dual-condition CSV formula-injection defense (`[REV-H-04]`).

    Prepend `'` to the ORIGINAL value if:
    1. raw value starts with Tab / CR / LF; OR
    2. after skipping leading Unicode whitespace and `Cc`/`Cf` chars (incl. BOM & `\\u200b`),
       the first remaining char is one of `= + - @`.
    """
    if not value:
        return ""
    if value.startswith(_CSV_CTRL_PREFIXES):
        return f"'{value}"
    idx = 0
    length = len(value)
    while idx < length:
        ch = value[idx]
        if ch.isspace() or unicodedata.category(ch) in ("Cc", "Cf"):
            idx += 1
            continue
        if ch in _CSV_FORMULA_PREFIXES:
            return f"'{value}"
        break
    return value


def _escape_md_cell(value: str) -> str:
    """Replace newlines with spaces and escape `\\ | [ ] ( ) < >` and backticks (`[REV-H-04]`)."""
    flat = (value or "").replace("\r\n", " ").replace("\r", " ").replace("\n", " ")
    return _MD_ESCAPE_RE.sub(r"\\\1", flat)


def _action_item_source_label(record: ActionItemWithMeetingRecord) -> str:
    item = record.item
    parts = [record.source_mode, item.origin]
    if item.is_mock:
        parts.append("mock")
    return "/".join(parts)


def _action_item_export_row(record: ActionItemWithMeetingRecord) -> tuple[str, ...]:
    """Build exact 10-column whitelist row (NO quote text, NO internal IDs, NO request metadata)."""
    item = record.item
    meeting_date = (record.started_at or "")[:10]
    src_time = _format_clock(item.source_start_ms) if item.source_start_ms is not None else ""
    evidence_label = "原文已定位" if item.evidence_status == "verified" else "待核对"
    return (
        record.meeting_title,
        meeting_date,
        item.title,
        item.owner_name,
        item.due_text,
        item.priority,
        item.status,
        src_time,
        evidence_label,
        _action_item_source_label(record),
    )


def render_action_items_csv(records: Sequence[ActionItemWithMeetingRecord]) -> bytes:
    """Render UTF-8 BOM + CRLF CSV with dual-condition formula injection defense."""
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\r\n", quoting=csv.QUOTE_MINIMAL)
    writer.writerow(_ACTION_ITEMS_EXPORT_HEADERS)
    for rec in records:
        row = _action_item_export_row(rec)
        writer.writerow([_escape_csv_formula(cell) for cell in row])
    return b"\xef\xbb\xbf" + buf.getvalue().encode("utf-8")


def render_action_items_md(records: Sequence[ActionItemWithMeetingRecord]) -> str:
    """Render a safe local Markdown table with escaped cell content (no raw HTML/links)."""
    header_line = "| " + " | ".join(_ACTION_ITEMS_EXPORT_HEADERS) + " |"
    sep_line = "| " + " | ".join("---" for _ in _ACTION_ITEMS_EXPORT_HEADERS) + " |"
    lines = ["# 行动项清单", "", header_line, sep_line]
    for rec in records:
        row = _action_item_export_row(rec)
        lines.append("| " + " | ".join(_escape_md_cell(cell) for cell in row) + " |")
    return "\n".join(lines) + "\n"
