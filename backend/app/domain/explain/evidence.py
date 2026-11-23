"""Query-aware and Markdown-table-aware RAG evidence extraction for Explain & Ask.

Architectural boundary:
- Must NEVER import `app.domain.kb`, `app.domain.realtime`, `app.domain.session_state`, or `app.api.*`.

Design separation:
- UI citations (`build_ui_snippet`): compact (~180-220 chars), single-line, query-aware excerpt for cards/WS/SQLite.
- LLM prompt evidence (`extract_evidence_window` / `build_prompt_kb_block`): rich, bounded windows
  (Top 2-3 hits at ~550-750 chars each within a strict total budget) preserving Markdown table headers
  and matched row context (including ultra-long single-cell KV rows).
"""

from __future__ import annotations

import logging
import re
from collections.abc import Sequence
from typing import Protocol

import jieba

from app.storage.explain_repo import CitationRecord

jieba.setLogLevel(logging.WARNING)

# High-signal structured patterns (Unicode-safe around CJK characters: avoid `\b`!)
_TIME_TOKEN_RE = re.compile(r"(?<!\d)\d{1,2}:\d{2}(?::\d{2})?(?!\d)")
_QUOTED_PHRASE_RE = re.compile(r"[“‘「『《\"']([^”’」』》\"'\r\n]{2,24})[”’」』》\"']")
_PERCENT_OR_NUM_RE = re.compile(r"(?<![a-z0-9])[+-]?\d+(?:\.\d+)?%")
_ALNUM_CODE_RE = re.compile(
    r"(?<![a-z0-9])(?:t\+\d+|v\d+(?:\.\d+)*|[a-z][a-z0-9_.-]{1,})(?![a-z0-9])"
)
_VALID_TOKEN_RE = re.compile(r"[a-z0-9\u4e00-\u9fff]+")
_CJK_RUN_RE = re.compile(r"[\u4e00-\u9fff]{3,}")
_TABLE_SEP_RE = re.compile(r"^\s*\|?(?:\s*:?-{3,}:?\s*\|)+\s*(?::?-{3,}:?\s*\|?)?\s*$")
_UNESCAPED_PIPE_RE = re.compile(r"(?<!\\)\|")

_SINGLE_CHAR_STOPWORDS = frozenset(
    {
        "的",
        "了",
        "在",
        "是",
        "和",
        "与",
        "或",
        "及",
        "把",
        "被",
        "从",
        "到",
        "为",
        "以",
        "有",
        "无",
        "这",
        "那",
        "个",
        "吗",
        "嘛",
        "呢",
        "啊",
        "吧",
        "呀",
        "么",
        "你",
        "我",
        "他",
        "她",
        "它",
        "们",
        "能",
        "可",
        "会",
        "要",
        "就",
        "也",
        "都",
        "还",
        "很",
        "再",
        "不",
        "没",
        "请",
        "问",
        "看",
        "说",
        "找",
        "下",
        "中",
    }
)

_FILLER_PHRASES = frozenset(
    {
        "这个",
        "那个",
        "一下",
        "什么",
        "怎么",
        "怎样",
        "如何",
        "是否",
        "能否",
        "能不能",
        "可以",
        "你能",
        "找到",
        "找得到",
        "帮我",
        "请问",
        "告诉",
        "解释",
        "说明",
        "具体",
        "相关",
        "内容",
        "问题",
        "意思",
        "哪里",
        "哪个",
        "哪些",
        "有没有",
        "是不是",
        "为什么",
        "多少",
        "关于",
        "里面",
        "其中",
        "以及",
        "或者",
        "一下吗",
        "找到嘛",
    }
)

_BOUNDARY_CHARS = frozenset("\n。；！？!?;")


class EvidenceHitLike(Protocol):
    doc_name: str
    version: str
    heading_path: str
    content: str


def _collect_terms_from_text(
    text: str,
    *,
    weight_scale: float,
    term_weights: dict[str, float],
) -> None:
    raw = (text or "").strip()
    if not raw:
        return
    lowered = raw.lower()

    def _add(term: str, weight: float) -> None:
        t = term.strip().lower()
        if not t:
            return
        scaled = weight * weight_scale
        if scaled > term_weights.get(t, 0.0):
            term_weights[t] = scaled

    # 1. Exact time tokens (e.g., 15:00, 09:15)
    for m in _TIME_TOKEN_RE.findall(lowered):
        _add(m, 4.0)

    # 2. Explicitly quoted business phrases (e.g., “盘中口径”, ‘盘后口径’)
    for m in _QUOTED_PHRASE_RE.findall(raw):
        cleaned = re.sub(r"\s+", " ", m.strip()).lower()
        if cleaned and cleaned not in _FILLER_PHRASES:
            _add(cleaned, 3.6)

    # 3. Percentages (e.g., +15%, 15%, 115%)
    for m in _PERCENT_OR_NUM_RE.findall(lowered):
        _add(m, 3.2)
        if m.startswith(("+", "-")):
            _add(m[1:], 2.6)

    # 4. Technical/version/date-offset codes (e.g., t+1, v2.3.0, kafka)
    for m in _ALNUM_CODE_RE.findall(lowered):
        if m not in {"http", "https", "true", "false"}:
            _add(m, 2.8)

    # 5. Jieba search-mode terms for Chinese/mixed prose
    fallback_singles: list[str] = []
    for raw_tok in jieba.cut_for_search(lowered):
        cleaned = raw_tok.strip()
        if not cleaned:
            continue
        for tok in _VALID_TOKEN_RE.findall(cleaned):
            if not tok or tok in _FILLER_PHRASES:
                continue
            if len(tok) == 1:
                if tok not in _SINGLE_CHAR_STOPWORDS and not tok.isdigit():
                    fallback_singles.append(tok)
                continue
            if tok.isdigit() and len(tok) <= 2:
                # Bare 1-2 digit numbers (like "15" from "15:00") are noisy on their own
                _add(tok, 0.7)
            elif len(tok) >= 4:
                _add(tok, 2.5)
            elif len(tok) == 3:
                _add(tok, 2.0)
            else:
                _add(tok, 1.5)

    # Only keep single-character tokens when richer terms are absent
    if not term_weights:
        for tok in fallback_singles[:8]:
            _add(tok, 0.8)


def extract_query_terms(
    query: str | None,
    *,
    auxiliary_text: str | None = None,
    max_terms: int = 24,
) -> list[tuple[str, float]]:
    """Extract deduplicated weighted query terms from primary query + optional auxiliary context."""
    term_weights: dict[str, float] = {}
    if query:
        _collect_terms_from_text(query, weight_scale=1.0, term_weights=term_weights)
    if auxiliary_text:
        _collect_terms_from_text(auxiliary_text, weight_scale=0.45, term_weights=term_weights)

    ranked = sorted(
        term_weights.items(),
        key=lambda item: (item[1], len(item[0])),
        reverse=True,
    )
    return ranked[:max_terms]


def _find_term_matches(
    lowered_text: str,
    terms: Sequence[tuple[str, float]],
    *,
    max_per_term: int = 24,
) -> list[tuple[int, int, str, float]]:
    """Find (start, end, term, weight) occurrences in lowered_text."""
    matches: list[tuple[int, int, str, float]] = []
    for term, weight in terms:
        if not term:
            continue
        tlen = len(term)
        pos = 0
        count = 0
        while count < max_per_term:
            idx = lowered_text.find(term, pos)
            if idx == -1:
                break
            matches.append((idx, idx + tlen, term, weight))
            pos = idx + max(1, tlen)
            count += 1

    if matches:
        matches.sort(key=lambda item: item[0])
        return matches

    # Gentle fallback: 2-char CJK bigrams from longer terms when zero exact matches exist
    seen_bigrams: set[str] = set()
    for term, weight in terms:
        for run in _CJK_RUN_RE.findall(term):
            for idx in range(len(run) - 1):
                bg = run[idx : idx + 2]
                if bg in seen_bigrams or bg in _FILLER_PHRASES:
                    continue
                seen_bigrams.add(bg)
                pos = 0
                count = 0
                while count < 12:
                    found = lowered_text.find(bg, pos)
                    if found == -1:
                        break
                    matches.append((found, found + 2, bg, weight * 0.4))
                    pos = found + 2
                    count += 1
    matches.sort(key=lambda item: item[0])
    return matches


def _score_text_with_terms(text: str, terms: Sequence[tuple[str, float]]) -> float:
    if not text or not terms:
        return 0.0
    lowered = text.lower()
    matches = _find_term_matches(lowered, terms, max_per_term=8)
    if not matches:
        return 0.0
    counts: dict[str, int] = {}
    weights: dict[str, float] = {}
    for _, _, term, weight in matches:
        counts[term] = counts.get(term, 0) + 1
        if weight > weights.get(term, 0.0):
            weights[term] = weight
    score = 0.0
    for term, cnt in counts.items():
        w = weights[term]
        score += w + min(cnt - 1, 3) * (0.15 * w)
    return score


def _head_slice(text: str, max_chars: int) -> str:
    cleaned = text.strip()
    if max_chars <= 0:
        return ""
    if len(cleaned) <= max_chars:
        return cleaned
    if max_chars <= 3:
        return cleaned[:max_chars]
    budget = max_chars - 3
    end = budget
    # Snap gently backward to a clean sentence boundary within last 24 chars
    min_snap = max(int(budget * 0.7), budget - 24)
    for idx in range(budget, min_snap, -1):
        if cleaned[idx - 1] in _BOUNDARY_CHARS:
            end = idx
            break
    return cleaned[:end].rstrip() + "..."


def _extract_best_text_window(
    text: str,
    terms: Sequence[tuple[str, float]],
    max_chars: int,
) -> str:
    """Select the highest-density query-aware window in `text` within `max_chars`."""
    cleaned = text.strip()
    if not cleaned or max_chars <= 0:
        return ""
    if len(cleaned) <= max_chars:
        return cleaned
    if not terms or max_chars <= 12:
        return _head_slice(cleaned, max_chars)

    lowered = cleaned.lower()
    matches = _find_term_matches(lowered, terms)
    if not matches:
        return _head_slice(cleaned, max_chars)

    text_len = len(cleaned)
    # Reserve up to 6 chars for optional leading "..." and trailing "..."
    window_budget = max(12, max_chars - 6)

    candidate_starts: set[int] = set()
    for m_start, m_end, _, _ in matches:
        center = (m_start + m_end) // 2
        for start in (
            max(0, center - window_budget // 2),
            max(0, m_start - window_budget // 4),
        ):
            end = min(text_len, start + window_budget)
            if end == text_len:
                start = max(0, end - window_budget)
            candidate_starts.add(start)

    best_score = -1.0
    best_span = (0, min(text_len, window_budget))

    for start in sorted(candidate_starts):
        end = min(text_len, start + window_budget)
        term_counts: dict[str, int] = {}
        term_weights: dict[str, float] = {}
        hit_centers: list[float] = []
        for m_start, m_end, term, weight in matches:
            if m_end <= start:
                continue
            if m_start >= end:
                break
            if m_start >= start and m_end <= end:
                term_counts[term] = term_counts.get(term, 0) + 1
                if weight > term_weights.get(term, 0.0):
                    term_weights[term] = weight
                hit_centers.append((m_start + m_end) / 2.0)

        if not term_counts:
            continue

        score = 0.0
        for term, cnt in term_counts.items():
            w = term_weights[term]
            score += w + min(cnt - 1, 3) * (0.15 * w)

        # Mild tie-breaker favoring windows where matches sit comfortably inside [25%, 75%]
        mean_pos = sum(hit_centers) / len(hit_centers)
        rel = (mean_pos - start) / max(1, end - start)
        score -= abs(rel - 0.45) * 0.2

        if score > best_score:
            best_score = score
            best_span = (start, end)

    start, end = best_span
    covered = [
        (m_start, m_end)
        for m_start, m_end, _, _ in matches
        if m_start >= start and m_end <= end
    ]
    min_hit_start = covered[0][0] if covered else start
    max_hit_end = max(m_end for _, m_end in covered) if covered else end

    # Soft boundary snapping without ever dropping a covered match
    if start > 0:
        snap_limit = min(min_hit_start, start + 40)
        for idx in range(start, snap_limit):
            if cleaned[idx] in _BOUNDARY_CHARS:
                next_pos = idx + 1
                while next_pos < min_hit_start and cleaned[next_pos] in " \t":
                    next_pos += 1
                start = next_pos
                break

    if end < text_len:
        snap_floor = max(max_hit_end, end - 40)
        for idx in range(end, snap_floor, -1):
            if cleaned[idx - 1] in _BOUNDARY_CHARS:
                end = idx
                break

    snippet = cleaned[start:end].strip()
    prefix = "..." if start > 0 else ""
    suffix = "..." if end < text_len else ""
    assembled = f"{prefix}{snippet}{suffix}"
    if len(assembled) <= max_chars:
        return assembled

    # Hard safety cap preserving matched region
    excess = len(assembled) - max_chars
    trim_right = max(0, len(snippet) - excess)
    return f"{prefix}{snippet[:trim_right].rstrip()}{suffix}"[:max_chars]


def _parse_markdown_row_cells(line: str) -> list[str]:
    stripped = line.strip()
    if stripped.startswith("|"):
        stripped = stripped[1:]
    if stripped.endswith("|"):
        stripped = stripped[:-1]
    return [cell.strip() for cell in _UNESCAPED_PIPE_RE.split(stripped)]


def _format_markdown_row(cells: Sequence[str]) -> str:
    return "| " + " | ".join(cells) + " |"


def _find_markdown_tables(lines: Sequence[str]) -> list[tuple[int, int, int]]:
    """Return list of (header_idx, sep_idx, end_exclusive) for Markdown table blocks."""
    tables: list[tuple[int, int, int]] = []
    idx = 0
    total = len(lines)
    while idx + 2 < total:
        if "|" in lines[idx] and _TABLE_SEP_RE.match(lines[idx + 1]):
            end = idx + 2
            while end < total and lines[end].strip() and "|" in lines[end]:
                end += 1
            if end > idx + 2:
                tables.append((idx, idx + 1, end))
                idx = end
                continue
        idx += 1
    return tables


def _fit_single_long_table_row(
    row_line: str,
    terms: Sequence[tuple[str, float]],
    max_row_chars: int,
) -> str:
    """Window ultra-long cell(s) inside a Markdown table row while preserving short key cell(s)."""
    stripped = row_line.strip()
    if len(stripped) <= max_row_chars:
        return stripped
    cells = _parse_markdown_row_cells(stripped)
    if len(cells) < 2:
        return _extract_best_text_window(stripped, terms, max_chars=max_row_chars)

    # Identify key/short cells to keep intact vs long cells to window
    cell_scores = [_score_text_with_terms(cell, terms) for cell in cells]
    overhead = 4 + 3 * (len(cells) - 1)  # "| " + " | " * (n-1) + " |"

    # Keep short cells (e.g., column 0 key like `需求具体描述`) intact when budget allows
    fixed_mask = [len(c) <= 40 for c in cells]
    if all(fixed_mask):
        # Every cell is short individually, yet sum exceeds max_row_chars -> shrink longest cell
        longest_idx = max(range(len(cells)), key=lambda i: len(cells[i]))
        fixed_mask[longest_idx] = False

    fixed_len = sum(len(cells[i]) for i, is_fixed in enumerate(fixed_mask) if is_fixed)
    remaining = max_row_chars - overhead - fixed_len

    if remaining < 40:
        # Preserve column 0 key if compact, window the rest into the highest-scoring cell
        key_cell = cells[0][:32]
        body_idx = max(range(1, len(cells)), key=lambda i: (cell_scores[i], len(cells[i])))
        body_budget = max(24, max_row_chars - len(key_cell) - 7)
        windowed = _extract_best_text_window(cells[body_idx], terms, max_chars=body_budget)
        return _format_markdown_row([key_cell, windowed])

    long_indices = [i for i, is_fixed in enumerate(fixed_mask) if not is_fixed]
    total_weight = sum(max(1.0, cell_scores[i] + 0.5) for i in long_indices)
    new_cells = list(cells)
    used_long = 0
    for pos, idx in enumerate(long_indices):
        if pos == len(long_indices) - 1:
            cell_budget = max(20, remaining - used_long)
        else:
            share = max(1.0, cell_scores[idx] + 0.5) / total_weight
            cell_budget = max(20, int(remaining * share))
        new_cells[idx] = _extract_best_text_window(cells[idx], terms, max_chars=cell_budget)
        used_long += len(new_cells[idx])

    rebuilt = _format_markdown_row(new_cells)
    if len(rebuilt) <= max_row_chars:
        return rebuilt
    return rebuilt[: max(0, max_row_chars - 3)].rstrip() + "..."


def _extract_markdown_table_window(
    content: str,
    terms: Sequence[tuple[str, float]],
    max_chars: int,
) -> str | None:
    """Extract table-header + matched row neighborhood (or windowed ultra-long row) if table-relevant."""
    lines = content.splitlines()
    tables = _find_markdown_tables(lines)
    if not tables:
        return None

    # Compare non-table prose score vs best table block score
    table_line_indices: set[int] = set()
    for h_idx, _, end_idx in tables:
        table_line_indices.update(range(h_idx, end_idx))
    prose_text = "\n".join(
        line for idx, line in enumerate(lines) if idx not in table_line_indices and line.strip()
    )
    prose_score = _score_text_with_terms(prose_text, terms) if prose_text else 0.0

    best_table: tuple[int, int, int] | None = None
    best_table_score = -1.0
    best_row_scores: list[tuple[int, float]] = []

    for tbl in tables:
        h_idx, sep_idx, end_idx = tbl
        row_scores = [
            (r_idx, _score_text_with_terms(lines[r_idx], terms))
            for r_idx in range(sep_idx + 1, end_idx)
        ]
        top_row_score = max((s for _, s in row_scores), default=0.0)
        header_score = _score_text_with_terms(lines[h_idx], terms) * 0.4
        tbl_score = top_row_score + header_score
        if tbl_score > best_table_score:
            best_table_score = tbl_score
            best_table = tbl
            best_row_scores = row_scores

    if best_table is None:
        return None

    # If prose outside the table clearly carries the answer, defer to prose windowing
    if prose_score > best_table_score and prose_score > 0.0:
        return None

    h_idx, sep_idx, end_idx = best_table
    header_line = lines[h_idx].strip()
    sep_line = lines[sep_idx].strip()
    header_prefix = f"{header_line}\n{sep_line}"
    if len(header_prefix) + 32 >= max_chars:
        # Budget too tight to keep full Markdown table header + content meaningfully
        return None

    body_budget = max_chars - len(header_prefix) - 1  # -1 for newline before first data row
    data_indices = [r_idx for r_idx, _ in best_row_scores]

    # Choose anchor row: highest scoring row, or first data row when no lexical hits
    ranked_rows = sorted(best_row_scores, key=lambda item: (item[1], -item[0]), reverse=True)
    anchor_idx, anchor_score = ranked_rows[0]
    anchor_line = lines[anchor_idx].strip()

    # Case A: Anchor row itself exceeds remaining budget (e.g., ultra-long single-cell KV row!)
    if len(anchor_line) > body_budget:
        fitted_row = _fit_single_long_table_row(anchor_line, terms, max_row_chars=body_budget)
        return f"{header_prefix}\n{fitted_row}"

    # Case B: Multi-row table — keep anchor + other matched rows + adjacent neighbors in original order
    selected: set[int] = {anchor_idx}
    used_chars = len(anchor_line)

    # First add other positively-scored rows in descending score order
    if anchor_score > 0.0:
        for r_idx, r_score in ranked_rows[1:]:
            if r_score <= 0.0:
                break
            row_len = len(lines[r_idx].strip()) + 1
            if used_chars + row_len <= body_budget:
                selected.add(r_idx)
                used_chars += row_len

    # Then expand with ±1, ±2... neighbor rows around anchor for context
    anchor_pos = data_indices.index(anchor_idx)
    max_radius = max(anchor_pos, len(data_indices) - 1 - anchor_pos)
    for dist in range(1, max_radius + 1):
        for cand_pos in (anchor_pos - dist, anchor_pos + dist):
            if 0 <= cand_pos < len(data_indices):
                r_idx = data_indices[cand_pos]
                if r_idx in selected:
                    continue
                row_len = len(lines[r_idx].strip()) + 1
                if used_chars + row_len <= body_budget:
                    selected.add(r_idx)
                    used_chars += row_len

    # Ensure if zero lexical match, we naturally preserve top rows starting from the first row
    if anchor_score <= 0.0 and len(selected) == 1 and anchor_idx == data_indices[0]:
        for r_idx in data_indices[1:]:
            row_len = len(lines[r_idx].strip()) + 1
            if used_chars + row_len <= body_budget:
                selected.add(r_idx)
                used_chars += row_len
            else:
                break

    ordered_rows = [lines[r_idx].strip() for r_idx in sorted(selected)]
    return f"{header_prefix}\n" + "\n".join(ordered_rows)


def extract_evidence_window(
    content: str,
    *,
    query: str | None = None,
    max_chars: int = 720,
    auxiliary_text: str | None = None,
    terms: Sequence[tuple[str, float]] | None = None,
) -> str:
    """Extract a rich, query-aware, Markdown-table-aware evidence window for LLM prompts."""
    cleaned = (content or "").strip()
    if not cleaned or max_chars <= 0:
        return ""
    if len(cleaned) <= max_chars:
        return cleaned

    resolved_terms = (
        list(terms)
        if terms is not None
        else extract_query_terms(query, auxiliary_text=auxiliary_text)
    )

    table_window = _extract_markdown_table_window(cleaned, resolved_terms, max_chars=max_chars)
    if table_window is not None:
        return table_window

    return _extract_best_text_window(cleaned, resolved_terms, max_chars=max_chars)


def build_ui_snippet(
    content: str,
    *,
    query: str | None = None,
    max_chars: int = 200,
    auxiliary_text: str | None = None,
    terms: Sequence[tuple[str, float]] | None = None,
) -> str:
    """Build a compact single-line query-aware UI snippet for CitationRecord cards."""
    raw = (content or "").strip()
    if not raw or max_chars <= 0:
        return ""

    collapsed = re.sub(r"\s+", " ", raw)
    if len(collapsed) <= max_chars:
        return collapsed

    resolved_terms = (
        list(terms)
        if terms is not None
        else extract_query_terms(query, auxiliary_text=auxiliary_text)
    )
    if not resolved_terms:
        return _head_slice(collapsed, max_chars)

    # For Markdown tables, surface the matched row's key/body directly instead of wasting chars on `| --- |`
    lines = raw.splitlines()
    tables = _find_markdown_tables(lines)
    if tables:
        table_line_indices: set[int] = set()
        for h_idx, _, end_idx in tables:
            table_line_indices.update(range(h_idx, end_idx))
        prose_text = " ".join(
            line.strip()
            for idx, line in enumerate(lines)
            if idx not in table_line_indices and line.strip()
        )
        prose_score = _score_text_with_terms(prose_text, resolved_terms) if prose_text else 0.0

        best_row_line = ""
        best_row_score = -1.0
        for _, sep_idx, end_idx in tables:
            for r_idx in range(sep_idx + 1, end_idx):
                sc = _score_text_with_terms(lines[r_idx], resolved_terms)
                if sc > best_row_score:
                    best_row_score = sc
                    best_row_line = lines[r_idx]

        if best_row_score > 0.0 and best_row_score >= prose_score:
            cells = _parse_markdown_row_cells(best_row_line)
            if len(cells) == 2 and 0 < len(cells[0]) <= 32 and cells[1]:
                prefix = f"{cells[0]}："
                body = re.sub(r"\s+", " ", cells[1])
                body_budget = max(24, max_chars - len(prefix))
                return prefix + _extract_best_text_window(body, resolved_terms, max_chars=body_budget)
            row_flat = re.sub(r"\s+", " ", " | ".join(c for c in cells if c))
            return _extract_best_text_window(row_flat, resolved_terms, max_chars=max_chars)

    return _extract_best_text_window(collapsed, resolved_terms, max_chars=max_chars)


def build_prompt_kb_block(
    hits: Sequence[EvidenceHitLike],
    citations: Sequence[CitationRecord],
    *,
    query: str | None,
    kb_empty: bool,
    no_hit_msg: str,
    empty_msg: str,
    top_rich_count: int = 3,
    rich_max_chars: int = 720,
    tail_max_chars: int = 160,
    total_budget_chars: int = 2400,
    auxiliary_text: str | None = None,
) -> str:
    """Assemble bounded, query-aware KB evidence for LLM prompts with Top 2-3 priority."""
    if not hits or not citations:
        return empty_msg if kb_empty else no_hit_msg

    terms = extract_query_terms(query, auxiliary_text=auxiliary_text)
    pairs = list(zip(citations, hits))
    remaining_budget = max(0, total_budget_chars)
    blocks: list[str] = []

    rich_slots = min(len(pairs), max(0, top_rich_count))
    for pos, (citation, hit) in enumerate(pairs):
        if remaining_budget < 60:
            break
        if pos < rich_slots:
            remaining_rich = max(1, rich_slots - pos)
            fair_cap = remaining_budget // remaining_rich
            per_hit_cap = min(rich_max_chars, max(60, fair_cap), remaining_budget)
        else:
            remaining_tail = max(1, len(pairs) - pos)
            per_hit_cap = min(tail_max_chars, max(60, remaining_budget // remaining_tail), remaining_budget)

        evidence = extract_evidence_window(
            hit.content,
            max_chars=per_hit_cap,
            terms=terms,
        )
        if not evidence:
            continue
        remaining_budget = max(0, remaining_budget - len(evidence))

        header = (
            f"[#{citation.citation_index}] {citation.doc_name} ({citation.version})"
            f" › {citation.heading_path}"
        )
        if "\n" in evidence:
            blocks.append(f"{header}:\n{evidence}")
        else:
            blocks.append(f"{header}: {evidence}")

    if not blocks:
        return empty_msg if kb_empty else no_hit_msg
    return "\n".join(blocks)
