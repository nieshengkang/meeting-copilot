"""Heading-aware semantic Markdown chunker with strict table integrity (Contract 02 Section 2.2)."""

from __future__ import annotations

import re
from dataclasses import dataclass

HEADING_PATH_SEPARATOR = " › "
MIN_CHUNK_CHARS = 300
MAX_CHUNK_CHARS = 800
OVERLAP_CHARS = 50
MAX_TABLE_CHUNK_CHARS = 1200
MAX_SINGLE_TABLE_ROW_CHARS = 6000
# Oversized-header policy (docs/01-prd/21-Wave19-超长表头分块增量裁决-v1.0.md):
# a header that alone takes more than half of the single-row cap would squeeze every data row
# into a truncated sliver, so the first data sub-chunk carries the full header and the remaining
# sub-chunks repeat a compact column-label header (at most a quarter of the cap).
OVERSIZED_HEADER_DIVISOR = 2
COMPACT_HEADER_DIVISOR = 4
# Minimum characters kept per cell when a row is shortened. Data rows keep the historical floor
# of 4 (CCR-004); headers keep more so a shortened column label stays readable.
MIN_CELL_CHARS = 4
MIN_HEADER_CELL_CHARS = 12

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


def _split_escaped_pipe_cells(row_line: str) -> list[str]:
    """Split a Markdown table row on unescaped `|` while preserving `\\|` inside cells."""
    stripped = row_line.strip()
    if stripped.startswith("|"):
        stripped = stripped[1:]
    if stripped.endswith("|"):
        backslashes = 0
        pos = len(stripped) - 2
        while pos >= 0 and stripped[pos] == "\\":
            backslashes += 1
            pos -= 1
        if backslashes % 2 == 0:
            stripped = stripped[:-1]

    cells: list[str] = []
    buf: list[str] = []
    idx = 0
    length = len(stripped)
    while idx < length:
        if stripped[idx] == "\\" and idx + 1 < length and stripped[idx + 1] == "|":
            buf.append("\\|")
            idx += 2
            continue
        if stripped[idx] == "|":
            cells.append("".join(buf).strip())
            buf.clear()
            idx += 1
            continue
        buf.append(stripped[idx])
        idx += 1
    cells.append("".join(buf).strip())
    return cells


def _truncate_single_row_preserving_columns(
    row_line: str,
    max_row_chars: int,
    *,
    min_cell_chars: int = MIN_CELL_CHARS,
) -> str:
    """Shrink longest cells inside a super-long row without altering Markdown column count."""
    if len(row_line) <= max_row_chars:
        return row_line

    cells = _split_escaped_pipe_cells(row_line)
    num_cols = max(1, len(cells))
    overhead = 4 + 3 * (num_cols - 1)  # "| " + " | " * (n - 1) + " |"
    avail = max(num_cols * min_cell_chars, max_row_chars - overhead)

    # Iteratively trim the currently longest cell until the formatted row fits within budget.
    trimmed = list(cells)
    while sum(len(c) for c in trimmed) > avail:
        longest_idx = max(range(num_cols), key=lambda i: len(trimmed[i]))
        cur_len = len(trimmed[longest_idx])
        if cur_len <= min_cell_chars:
            break
        excess = sum(len(c) for c in trimmed) - avail
        target_len = max(min_cell_chars, cur_len - excess)
        cut = max(1, target_len - 3)
        prefix = trimmed[longest_idx][:cut].rstrip()
        # Avoid leaving a dangling escape backslash before "..."
        if prefix.endswith("\\"):
            prefix = prefix[:-1]
        trimmed[longest_idx] = prefix + "..."

    return _format_row(trimmed)


def _format_row(cells: list[str]) -> str:
    """Render cells as one GFM row (`| a | b |`)."""
    return "| " + " | ".join(cells) + " |"


def _min_row_chars(num_cols: int, *, min_cell_chars: int = MIN_CELL_CHARS) -> int:
    """Shortest row that still carries `num_cols` columns with `min_cell_chars` per cell."""
    return 4 + 3 * (num_cols - 1) + min_cell_chars * num_cols


def _max_columns_per_group(*, max_single_row_chars: int, compact_budget: int) -> int:
    """Largest column count whose chunks can still honour the single-row cap.

    A data sub-chunk is `compact header + separator + one row`; its shortest possible form is
    `15n + 1` (compact header) `+ 1 + 6n + 1` (separator) `+ 1 + 7n + 1` (row) `= 28n + 5`, and the
    compact header alone must fit `compact_budget`.
    """
    per_col_compact = MIN_HEADER_CELL_CHARS + 3
    compact_limit = max(1, (compact_budget - 1) // per_col_compact)
    per_col_chunk = per_col_compact + (3 + 3) + (MIN_CELL_CHARS + 3)
    chunk_limit = max(1, (max_single_row_chars - 5) // per_col_chunk)
    return max(1, min(compact_limit, chunk_limit))


def _split_table_by_columns(lines: list[str], *, max_cols: int) -> list[str] | None:
    """Split a table into column groups of at most `max_cols` columns.

    Every group repeats the first column so a sub-chunk retrieved on its own still identifies the
    row it belongs to (with `max_cols <= 1` the groups degrade to single columns and carry no row
    identifier); every other column is covered exactly once across the groups. Rows are padded
    with empty cells to the widest column count, so a malformed row never loses data, and a
    separator row whose column count does not match is rebuilt as a minimal `| --- |` row.
    Returns `None` when the table is already narrow enough.
    """
    if len(lines) < 2:
        return None
    header_cells = _split_escaped_pipe_cells(lines[0])
    sep_cells = _split_escaped_pipe_cells(lines[1])
    row_cells = [_split_escaped_pipe_cells(row) for row in lines[2:]]
    num_cols = max([len(header_cells), *(len(cells) for cells in row_cells)])
    if num_cols <= max_cols:
        return None

    def _pad(cells: list[str]) -> list[str]:
        return cells + [""] * (num_cols - len(cells))

    header_cells = _pad(header_cells)
    if len(sep_cells) != num_cols:
        sep_cells = ["---"] * num_cols
    row_cells = [_pad(cells) for cells in row_cells]

    if max_cols <= 1:
        column_groups: list[list[int]] = [[i] for i in range(num_cols)]
    else:
        column_groups = [list(range(0, min(max_cols, num_cols)))]
        start = max_cols
        while start < num_cols:
            end = min(start + max_cols - 1, num_cols)
            column_groups.append([0, *range(start, end)])
            start = end

    groups: list[str] = []
    for idx in column_groups:
        group_lines = [
            _format_row([header_cells[i] for i in idx]),
            _format_row([sep_cells[i] for i in idx]),
        ]
        group_lines.extend(_format_row([cells[i] for i in idx]) for cells in row_cells)
        groups.append("\n".join(group_lines))
    return groups


def _clamp_pieces(pieces: list[str], max_single_row_chars: int) -> list[str]:
    """Last-resort hard cap, reachable only with extreme internal parameters.

    Column grouping (which pads malformed rows) and separator normalization already keep every
    realistic table inside the cap, so this is a defensive net: it cuts the text so the embedding
    input stays bounded, which can truncate a row inside that one chunk.
    """
    return [
        piece if len(piece) <= max_single_row_chars else piece[:max_single_row_chars]
        for piece in pieces
    ]


def _single_row_chunk(header_prefix: str, row_line: str, max_single_row_chars: int) -> str:
    """One data row with its header prefix, shortened to the single-row cap if needed."""
    combined = f"{header_prefix}\n{row_line}"
    if len(combined) <= max_single_row_chars:
        return combined
    row_budget = max(1, max_single_row_chars - len(header_prefix) - 1)
    safe_row = _truncate_single_row_preserving_columns(row_line, row_budget)
    return f"{header_prefix}\n{safe_row}"


def _split_rows_with_header(
    header_prefix: str,
    data_rows: list[str],
    *,
    max_table_chars: int,
    max_single_row_chars: int,
) -> list[str]:
    """Group data rows under one repeated header prefix (unchanged Wave 11 behaviour)."""
    pieces: list[str] = []
    current_rows: list[str] = []

    for row in data_rows:
        if not current_rows:
            if len(header_prefix) + 1 + len(row) > max_table_chars:
                pieces.append(_single_row_chunk(header_prefix, row, max_single_row_chars))
            else:
                current_rows = [row]
            continue

        candidate = "\n".join([header_prefix, *current_rows, row])
        if len(candidate) <= max_table_chars:
            current_rows.append(row)
        else:
            pieces.append("\n".join([header_prefix, *current_rows]))
            if len(header_prefix) + 1 + len(row) > max_table_chars:
                pieces.append(_single_row_chunk(header_prefix, row, max_single_row_chars))
                current_rows = []
            else:
                current_rows = [row]

    if current_rows:
        pieces.append("\n".join([header_prefix, *current_rows]))

    return pieces


def _split_oversized_table_impl(
    table_text: str,
    *,
    max_table_chars: int = MAX_TABLE_CHUNK_CHARS,
    max_single_row_chars: int = MAX_SINGLE_TABLE_ROW_CHARS,
) -> list[str]:
    """Split an oversized GFM table on whole-row boundaries while repeating header + separator.

    Oversized header (`header + separator` longer than `max_single_row_chars // 2`): the first
    data sub-chunk carries the full header and every following sub-chunk repeats a compact
    column-label header (same column count, long cells shortened), so the header can never crowd
    out the data rows and no header-only chunk is created. Headers within budget keep the
    original behaviour of repeating the untouched header on every sub-chunk.

    Very wide tables whose column count makes the caps unreachable at any row length are first
    split into column groups (each group repeating the first column as the row identifier); each
    group is then split vertically. This only triggers when the vertical split would exceed the
    single-row cap, so tables that already fit are untouched. `max_single_row_chars` is an
    internal/test parameter; a caller passing a very small cap can therefore trigger grouping on a
    table that would fit under the default cap.
    """
    if len(table_text) <= max_table_chars:
        return [table_text]

    lines = table_text.split("\n")
    compact_budget = max(1, max_single_row_chars // COMPACT_HEADER_DIVISOR)
    max_cols = _max_columns_per_group(
        max_single_row_chars=max_single_row_chars,
        compact_budget=compact_budget,
    )

    if len(lines) <= 2:
        # Header-only table: keep it whole unless it exceeds the single-row cap.
        if len(table_text) <= max_single_row_chars:
            return [table_text]
        groups = _split_table_by_columns(lines, max_cols=max_cols)
        if groups is not None:
            pieces: list[str] = []
            for group in groups:
                pieces.extend(
                    _split_oversized_table(
                        group,
                        max_table_chars=max_table_chars,
                        max_single_row_chars=max_single_row_chars,
                    )
                )
            return pieces
        sep_line = lines[1] if len(lines) == 2 else ""
        if sep_line:
            minimal_sep = _format_row(["---"] * max(1, len(_split_escaped_pipe_cells(lines[0]))))
            if len(sep_line) > len(minimal_sep):
                # A padded separator would eat the whole header budget; this branch only runs for
                # tables that already exceed the single-row cap, so normalizing it is safe.
                sep_line = minimal_sep
        budget = max(1, max_single_row_chars - len(sep_line) - (1 if sep_line else 0))
        safe_header = _truncate_single_row_preserving_columns(
            lines[0],
            budget,
            min_cell_chars=MIN_HEADER_CELL_CHARS,
        )
        return [f"{safe_header}\n{sep_line}" if sep_line else safe_header]

    header_line = lines[0]
    sep_line = lines[1]
    header_prefix = f"{header_line}\n{sep_line}"
    data_rows = lines[2:]
    sep_len = len(sep_line)
    num_cols = max(
        1,
        len(_split_escaped_pipe_cells(header_line)),
        *(len(_split_escaped_pipe_cells(row)) for row in data_rows),
    )
    row_min = _min_row_chars(num_cols)
    header_min = _min_row_chars(num_cols, min_cell_chars=MIN_HEADER_CELL_CHARS)
    oversized = len(header_prefix) > max(1, max_single_row_chars // OVERSIZED_HEADER_DIVISOR)

    # The actual separator length is used (not the theoretical minimum) because it is emitted
    # verbatim; otherwise a padded separator could push a chunk past the cap. The plain
    # "header + shortest row" check only applies to the non-oversized path, where the header is
    # repeated untouched; the oversized path shortens the header first and is covered by the
    # compact / full-header bounds below.
    needs_column_split = (
        not oversized and len(header_prefix) + 1 + row_min > max_single_row_chars
    ) or (
        oversized
        and (
            header_min > compact_budget
            or header_min + 1 + sep_len + 1 + row_min > max_single_row_chars
            or compact_budget + 1 + sep_len + 1 + row_min > max_single_row_chars
        )
    )
    if needs_column_split:
        groups = _split_table_by_columns(lines, max_cols=max_cols)
        if groups is not None:
            pieces = []
            for group in groups:
                pieces.extend(
                    _split_oversized_table(
                        group,
                        max_table_chars=max_table_chars,
                        max_single_row_chars=max_single_row_chars,
                    )
                )
            return pieces
        # Grouping is not applicable (the table is narrow enough), so an oversized separator is
        # what keeps the chunks above the cap: normalize it to the minimal form instead of letting
        # the last-resort clamp cut data rows away.
        minimal_sep = _format_row(["---"] * num_cols)
        if sep_len > len(minimal_sep):
            sep_line = minimal_sep
            sep_len = len(sep_line)
            header_prefix = f"{header_line}\n{sep_line}"
            oversized = len(header_prefix) > max(1, max_single_row_chars // OVERSIZED_HEADER_DIVISOR)

    if not oversized:
        return _split_rows_with_header(
            header_prefix,
            data_rows,
            max_table_chars=max_table_chars,
            max_single_row_chars=max_single_row_chars,
        )

    # Oversized header: the first data sub-chunk carries the full header (shortened only if it
    # cannot share a chunk with the first row), the rest repeat the compact header. The reserve is
    # `len(sep) + 2 + min(row_min, len(first_row))` because the chunk is `header + "\n" + sep + "\n" + row`.
    first_row, rest_rows = data_rows[0], data_rows[1:]
    reserve = min(row_min, len(first_row))
    first_header_budget = max(1, max_single_row_chars - sep_len - 2 - reserve)
    full_header = _truncate_single_row_preserving_columns(
        header_line,
        first_header_budget,
        min_cell_chars=MIN_HEADER_CELL_CHARS,
    )
    full_prefix = f"{full_header}\n{sep_line}"
    compact_header = _truncate_single_row_preserving_columns(
        header_line,
        compact_budget,
        min_cell_chars=MIN_HEADER_CELL_CHARS,
    )
    compact_prefix = f"{compact_header}\n{sep_line}"

    pieces = [_single_row_chunk(full_prefix, first_row, max_single_row_chars)]
    pieces.extend(
        _split_rows_with_header(
            compact_prefix,
            rest_rows,
            max_table_chars=max_table_chars,
            max_single_row_chars=max_single_row_chars,
        )
    )
    return pieces


def _split_oversized_table(
    table_text: str,
    *,
    max_table_chars: int = MAX_TABLE_CHUNK_CHARS,
    max_single_row_chars: int = MAX_SINGLE_TABLE_ROW_CHARS,
) -> list[str]:
    """`_split_oversized_table_impl` plus the last-resort hard cap (see `_clamp_pieces`)."""
    return _clamp_pieces(
        _split_oversized_table_impl(
            table_text,
            max_table_chars=max_table_chars,
            max_single_row_chars=max_single_row_chars,
        ),
        max_single_row_chars,
    )


def chunk_markdown(
    content_md: str,
    *,
    min_chars: int = MIN_CHUNK_CHARS,
    max_chars: int = MAX_CHUNK_CHARS,
    overlap_chars: int = OVERLAP_CHARS,
    max_table_chars: int = MAX_TABLE_CHUNK_CHARS,
) -> list[TextChunk]:
    """Split Markdown content into semantic chunks respecting heading paths and table integrity.

    Rules (Contract 02 Section 2.2):
    - Splits along Markdown heading boundaries and tracks full `heading_path` (` › `).
    - Target prose chunk size is 300..800 characters; overlong sections split with 50-char overlap.
    - Tables <= 1200 chars stay intact in one chunk; tables > 1200 chars split on whole-row
      boundaries and repeat the Markdown header + separator on every sub-chunk.
    - Oversized headers (header + separator > MAX_SINGLE_TABLE_ROW_CHARS // 2) put the full header
      on the first data sub-chunk and repeat a compact column-label header on the rest; tables too
      wide to honour the single-row cap are first split into column groups.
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
                if len(unit.text) > max_table_chars:
                    _flush_buffer()
                    section_chunks.extend(
                        _split_oversized_table(unit.text, max_table_chars=max_table_chars)
                    )
                elif not buffer:
                    if len(unit.text) > max_chars:
                        # Table in (800, 1200] chars: keep intact in its own chunk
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
