"""Heading-aware semantic Markdown chunker with strict table integrity (Contract 02 Section 2.2)."""

from __future__ import annotations

import re
from dataclasses import dataclass

HEADING_PATH_SEPARATOR = " › "
MIN_CHUNK_CHARS = 300
MAX_CHUNK_CHARS = 800
OVERLAP_CHARS = 50

_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*#*$")
_FENCE_RE = re.compile(r"^\s*(`{3,}|~{3,})")
_TABLE_SEP_RE = re.compile(
    r"^\s*\|?\s*:?-{3,}:?\s*(?:\|\s*:?-{3,}:?\s*)+\|?\s*$"
    r"|^\s*\|\s*:?-{3,}:?\s*\|\s*$"
)
_SENTENCE_BREAK_CHARS = frozenset({"。", "！", "？", ".", "!", "?", ";", "；", "\n"})


@dataclass(frozen=True)
class TextChunk:
    chunk_index: int
    heading_path: str
    content: str
    char_count: int


@dataclass(frozen=True)
class _Section:
    heading_path: str
    lines: list[str]


@dataclass(frozen=True)
class _Block:
    text: str
    is_table: bool


def _is_table_header(line: str) -> bool:
    stripped = line.strip()
    return bool(stripped) and "|" in stripped


def _is_table_row(line: str) -> bool:
    stripped = line.strip()
    return bool(stripped) and "|" in stripped


def _split_into_sections(content_md: str) -> list[_Section]:
    """Split Markdown into ordered sections keyed by full heading_path."""
    lines = content_md.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    sections: list[_Section] = []
    heading_stack: list[tuple[int, str]] = []
    current_path = ""
    current_lines: list[str] = []
    in_fence = False
    fence_marker = ""

    def _flush() -> None:
        if any(line.strip() for line in current_lines):
            sections.append(_Section(heading_path=current_path, lines=list(current_lines)))

    for line in lines:
        fence_match = _FENCE_RE.match(line)
        if fence_match:
            marker = fence_match.group(1)[0]
            if not in_fence:
                in_fence = True
                fence_marker = marker
            elif marker == fence_marker:
                in_fence = False
                fence_marker = ""
            current_lines.append(line)
            continue

        if not in_fence:
            heading_match = _HEADING_RE.match(line)
            if heading_match:
                _flush()
                current_lines = []
                level = len(heading_match.group(1))
                title = heading_match.group(2).strip()
                while heading_stack and heading_stack[-1][0] >= level:
                    heading_stack.pop()
                heading_stack.append((level, title))
                current_path = HEADING_PATH_SEPARATOR.join(t for _, t in heading_stack)
                continue

        current_lines.append(line)

    _flush()

    # Edge case: document only contained headings and no body text
    if not sections and heading_stack:
        title_text = HEADING_PATH_SEPARATOR.join(t for _, t in heading_stack)
        sections.append(_Section(heading_path=title_text, lines=[title_text]))

    return sections


def _parse_section_blocks(lines: list[str]) -> list[_Block]:
    """Segment a section's lines into atomic Markdown table blocks and prose/code blocks."""
    blocks: list[_Block] = []
    prose_buf: list[str] = []
    i = 0
    n = len(lines)
    in_fence = False
    fence_marker = ""

    def _flush_prose() -> None:
        nonlocal prose_buf
        text = "\n".join(prose_buf).strip()
        if text:
            blocks.append(_Block(text=text, is_table=False))
        prose_buf = []

    while i < n:
        line = lines[i]

        fence_match = _FENCE_RE.match(line)
        if fence_match:
            marker = fence_match.group(1)[0]
            if not in_fence:
                in_fence = True
                fence_marker = marker
            elif marker == fence_marker:
                in_fence = False
                fence_marker = ""
            prose_buf.append(line)
            i += 1
            continue

        if not in_fence:
            # Detect start of a GitHub-Flavored Markdown table (header + separator row)
            if (
                i + 1 < n
                and _is_table_header(line)
                and _TABLE_SEP_RE.match(lines[i + 1])
            ):
                _flush_prose()
                table_lines = [line.strip(), lines[i + 1].strip()]
                i += 2
                while i < n and _is_table_row(lines[i]):
                    table_lines.append(lines[i].strip())
                    i += 1
                blocks.append(_Block(text="\n".join(table_lines), is_table=True))
                continue

            if not line.strip():
                _flush_prose()
                i += 1
                continue

        prose_buf.append(line)
        i += 1

    _flush_prose()
    return blocks


def _find_split_end(text: str, start: int, max_chars: int, min_chars: int) -> int:
    """Choose a clean boundary in [start + min_chars, start + max_chars]."""
    text_len = len(text)
    hard_end = min(text_len, start + max_chars)
    if hard_end >= text_len:
        return text_len

    min_end = min(text_len, start + min_chars)

    # Prefer paragraph break (\n\n) first
    para_pos = text.rfind("\n\n", min_end, hard_end)
    if para_pos != -1 and para_pos >= min_end:
        return para_pos + 2

    # Prefer sentence ending or newline
    for idx in range(hard_end - 1, min_end - 1, -1):
        if text[idx] in _SENTENCE_BREAK_CHARS:
            return idx + 1

    # Prefer whitespace boundary if available
    space_pos = text.rfind(" ", min_end, hard_end)
    if space_pos != -1 and space_pos >= min_end:
        return space_pos + 1

    return hard_end


def _split_long_prose(
    text: str,
    *,
    min_chars: int = MIN_CHUNK_CHARS,
    max_chars: int = MAX_CHUNK_CHARS,
    overlap_chars: int = OVERLAP_CHARS,
) -> list[str]:
    """Split overlong prose into overlapping chunks of [min_chars, max_chars].

    Guarantees that adjacent chunks within the same prose run share an exact
    `overlap_chars` suffix/prefix overlap.
    """
    cleaned = text.strip()
    if not cleaned:
        return []
    if len(cleaned) <= max_chars:
        return [cleaned]

    chunks: list[str] = []
    start = 0
    total = len(cleaned)
    effective_overlap = max(0, min(overlap_chars, min_chars - 1))

    while start < total:
        end = _find_split_end(cleaned, start, max_chars, min_chars)
        chunk = cleaned[start:end]
        if chunk.strip():
            chunks.append(chunk)
        if end >= total:
            break
        next_start = max(start + 1, end - effective_overlap)
        start = next_start

    return chunks


def chunk_markdown(
    content_md: str,
    *,
    min_chars: int = MIN_CHUNK_CHARS,
    max_chars: int = MAX_CHUNK_CHARS,
    overlap_chars: int = OVERLAP_CHARS,
) -> list[TextChunk]:
    """Split Markdown content into semantic chunks respecting heading paths and table integrity.

    Rules (Contract 02 Section 2.2):
    - Splits along Markdown heading boundaries and tracks full `heading_path` (` › `).
    - Target chunk size is 300..800 characters; overlong sections split with 50-char overlap.
    - A single Markdown table is NEVER split across chunks, even if it exceeds 800 characters.
    """
    sections = _split_into_sections(content_md)
    emitted: list[TextChunk] = []

    for section in sections:
        blocks = _parse_section_blocks(section.lines)
        if not blocks:
            continue

        # Group consecutive prose blocks so section-level prose splitting has continuous overlap,
        # while keeping every table block strictly atomic.
        merged_units: list[_Block] = []
        for blk in blocks:
            if not blk.is_table and merged_units and not merged_units[-1].is_table:
                merged_units[-1] = _Block(
                    text=f"{merged_units[-1].text}\n\n{blk.text}",
                    is_table=False,
                )
            else:
                merged_units.append(blk)

        section_chunks: list[str] = []
        buffer = ""
        buffer_has_table = False

        def _flush_buffer() -> None:
            nonlocal buffer, buffer_has_table
            if buffer.strip():
                section_chunks.append(buffer)
            buffer = ""
            buffer_has_table = False

        for unit in merged_units:
            if unit.is_table:
                if not buffer:
                    if len(unit.text) > max_chars:
                        # Table exceeds 800 chars: keep completely intact in its own chunk
                        section_chunks.append(unit.text)
                    else:
                        buffer = unit.text
                        buffer_has_table = True
                else:
                    candidate = f"{buffer}\n\n{unit.text}"
                    if len(candidate) <= max_chars:
                        buffer = candidate
                        buffer_has_table = True
                    else:
                        _flush_buffer()
                        if len(unit.text) > max_chars:
                            section_chunks.append(unit.text)
                        else:
                            buffer = unit.text
                            buffer_has_table = True
                continue

            # Prose unit
            if not buffer:
                pieces = _split_long_prose(
                    unit.text,
                    min_chars=min_chars,
                    max_chars=max_chars,
                    overlap_chars=overlap_chars,
                )
                if len(pieces) == 1:
                    buffer = pieces[0]
                    buffer_has_table = False
                elif len(pieces) > 1:
                    section_chunks.extend(pieces[:-1])
                    buffer = pieces[-1]
                    buffer_has_table = False
            else:
                candidate = f"{buffer}\n\n{unit.text}"
                if len(candidate) <= max_chars:
                    buffer = candidate
                elif buffer_has_table:
                    # Flush table-containing buffer without slicing into the table for overlap
                    _flush_buffer()
                    pieces = _split_long_prose(
                        unit.text,
                        min_chars=min_chars,
                        max_chars=max_chars,
                        overlap_chars=overlap_chars,
                    )
                    if len(pieces) == 1:
                        buffer = pieces[0]
                        buffer_has_table = False
                    elif len(pieces) > 1:
                        section_chunks.extend(pieces[:-1])
                        buffer = pieces[-1]
                        buffer_has_table = False
                else:
                    # Both buffer and unit are prose: combine and split seamlessly with exact overlap
                    combined = f"{buffer}\n\n{unit.text}"
                    buffer = ""
                    pieces = _split_long_prose(
                        combined,
                        min_chars=min_chars,
                        max_chars=max_chars,
                        overlap_chars=overlap_chars,
                    )
                    if len(pieces) == 1:
                        buffer = pieces[0]
                    elif len(pieces) > 1:
                        section_chunks.extend(pieces[:-1])
                        buffer = pieces[-1]

        _flush_buffer()

        for text in section_chunks:
            emitted.append(
                TextChunk(
                    chunk_index=len(emitted),
                    heading_path=section.heading_path,
                    content=text,
                    char_count=len(text),
                )
            )

    return emitted
