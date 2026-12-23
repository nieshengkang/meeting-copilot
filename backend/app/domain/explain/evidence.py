"""Query-aware and Markdown-table-aware RAG evidence extraction for Explain & Ask.

Architectural boundary:
- Must NEVER import `app.domain.kb`, `app.domain.realtime`, `app.domain.session_state`, or `app.api.*`.

Design separation:
- UI citations (`build_ui_snippet`): compact (~180-220 chars), single-line, query-aware excerpt for cards/WS/SQLite.
- LLM prompt evidence (`extract_evidence_window` / `build_prompt_kb_block`): rich, bounded windows
  (Top 2-3 hits at ~550-720 chars each within a strict header-inclusive total budget) preserving
  Markdown table headers and matched row context (including ultra-long single-cell KV rows).
"""

from __future__ import annotations

from bisect import bisect_left
from dataclasses import dataclass
import logging
import re
from collections.abc import Sequence
from typing import Protocol

import jieba

from app.storage.explain_repo import CitationRecord

jieba.setLogLevel(logging.WARNING)

# High-signal structured patterns (Unicode-safe around CJK characters: avoid `\b`!)
_TIME_TOKEN_RE = re.compile(r"(?<!\d)\d{1,2}:\d{2}(?::\d{2})?(?!\d)")
# Paired quote matchers; match length 1..24 so 1-char quotes like "A" are consumed as a pair
# instead of stealing the opening quote of a following "盘中口径", then filter len >= 2 in Python.
_QUOTED_PHRASE_RE = re.compile(
    r"“([^”\r\n]{1,24})”"
    r"|‘([^’\r\n]{1,24})’"
    r"|「([^」\r\n]{1,24})」"
    r"|『([^』\r\n]{1,24})』"
    r"|《([^》\r\n]{1,24})》"
    r'|\"([^\"\r\n]{1,24})\"'
    r"|(?<![a-zA-Z0-9])'([^'\r\n]{1,24})'(?![a-zA-Z0-9])"
)
_PERCENT_OR_NUM_RE = re.compile(r"(?<![a-z0-9])[+-]?\d+(?:\.\d+)?%")
_COMPOUND_STEM_RE = re.compile(r"([\u4e00-\u9fff]{2,})\s*[+\-]\s*\d+(?:\.\d+)?%?")
_ALNUM_CODE_RE = re.compile(
    r"(?<![a-z0-9])(?:t\+\d+|v\d+(?:\.\d+)*|[a-z][a-z0-9_.-]*[a-z0-9])(?![a-z0-9])"
)
_VALID_TOKEN_RE = re.compile(r"[a-z0-9\u4e00-\u9fff]+")
_CJK_RUN_RE = re.compile(r"[\u4e00-\u9fff]{3,}")
_TABLE_SEP_RE = re.compile(r"^\s*\|?(?:\s*:?-{3,}:?\s*\|)+\s*(?::?-{3,}:?\s*\|?)?\s*$")

_COMPARISON_SYMBOLS = frozenset({"≤", "≥", "<", "＜", ">", "＞"})
_NEGATED_COMPARISON_CUES: tuple[tuple[tuple[str, ...], tuple[str, ...], float], ...] = (
    (("不低于", "不小于", "不少于"), ("≥",), 1.55),
    (("不超过", "不大于", "不多于"), ("≤",), 1.55),
)
_POSITIVE_COMPARISON_CUES: tuple[tuple[tuple[str, ...], tuple[str, ...], float], ...] = (
    (("等于", "正好"), ("≤", "≥"), 1.55),
    (("低于", "小于", "不足"), ("<", "＜", "≤"), 1.52),
    (("高于", "大于", "超过"), (">", "＞", "≥"), 1.52),
)

# Unified canonical key for all comparison words and math-operator aliases so windows
# never double-count a prose word (e.g., "等于"/"低于") together with a symbol ("≤"/"<").
_CANONICAL_TERM_MAP: dict[str, str] = {
    "等于": "__cmp_op__",
    "正好": "__cmp_op__",
    "不低于": "__cmp_op__",
    "不超过": "__cmp_op__",
    "不小于": "__cmp_op__",
    "不大于": "__cmp_op__",
    "小于等于": "__cmp_op__",
    "大于等于": "__cmp_op__",
    "低于": "__cmp_op__",
    "小于": "__cmp_op__",
    "高于": "__cmp_op__",
    "大于": "__cmp_op__",
    "超过": "__cmp_op__",
    "≤": "__cmp_op__",
    "≥": "__cmp_op__",
    "<": "__cmp_op__",
    "＜": "__cmp_op__",
    ">": "__cmp_op__",
    "＞": "__cmp_op__",
}

_MAX_PRIMARY_MATCHES = 300
_MAX_FALLBACK_BIGRAMS = 24
_MAX_FALLBACK_MATCHES = 200

_ENGLISH_STOPWORDS = frozenset(
    {
        "is",
        "in",
        "on",
        "at",
        "to",
        "of",
        "by",
        "or",
        "an",
        "as",
        "be",
        "do",
        "go",
        "if",
        "it",
        "no",
        "so",
        "up",
        "we",
        "the",
        "and",
        "for",
        "are",
        "but",
        "not",
        "you",
        "all",
        "can",
        "had",
        "her",
        "was",
        "one",
        "our",
        "out",
        "has",
        "use",
        "this",
        "that",
        "with",
        "from",
        "have",
        "will",
        "what",
        "when",
        "http",
        "https",
        "true",
        "false",
    }
)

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
        "应该",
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


def _extract_trailing_cjk_stem(cjk_run: str) -> str:
    """Extract the trailing domain noun immediately before `+15%`/`-10%` (e.g., `等于平仓线` -> `平仓线`)."""
    tokens = [tok.strip() for tok in jieba.cut(cjk_run) if tok.strip()]
    if not tokens:
        return ""
    last = tokens[-1]
    if len(last) == 1:
        if (
            len(tokens) >= 2
            and tokens[-2] not in _FILLER_PHRASES
            and tokens[-2] not in _CANONICAL_TERM_MAP
            and tokens[-2] not in _SINGLE_CHAR_STOPWORDS
        ):
            merged = tokens[-2] + last
            return merged if merged not in _FILLER_PHRASES else ""
        return ""
    if last in _FILLER_PHRASES or last in _CANONICAL_TERM_MAP:
        return ""
    return last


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
    for groups in _QUOTED_PHRASE_RE.findall(raw):
        phrase = next((g for g in groups if g), "")
        cleaned = re.sub(r"\s+", " ", phrase.strip()).lower()
        if len(cleaned) >= 2 and cleaned not in _FILLER_PHRASES and cleaned not in _ENGLISH_STOPWORDS:
            _add(cleaned, 3.6)

    # 3. Percentages (e.g., +15%, 15%, 115%) and compound numeric-offset stems (e.g., 平仓线+15% -> 平仓线)
    for m in _PERCENT_OR_NUM_RE.findall(lowered):
        _add(m, 3.2)
        if m.startswith(("+", "-")):
            _add(m[1:], 2.6)
    for cjk_run in _COMPOUND_STEM_RE.findall(lowered):
        stem = _extract_trailing_cjk_stem(cjk_run)
        if len(stem) >= 2:
            _add(stem, 2.8)

    # 3b. General Chinese comparison-word to math-operator aliases on primary query
    # Handle negated cues ("不低于"/"不超过") first and mask them before matching positive cues.
    if weight_scale >= 0.9:
        cue_text = lowered
        for cues, symbols, alias_weight in _NEGATED_COMPARISON_CUES:
            matched_neg = False
            for cue in cues:
                if cue in cue_text:
                    matched_neg = True
                    cue_text = cue_text.replace(cue, " ")
            if matched_neg:
                for sym in symbols:
                    _add(sym, alias_weight)
        for cues, symbols, alias_weight in _POSITIVE_COMPARISON_CUES:
            if any(cue in cue_text for cue in cues):
                for sym in symbols:
                    _add(sym, alias_weight)

    # 4. Technical/version/date-offset codes (e.g., t+1, v2.3.0, kafka)
    for m in _ALNUM_CODE_RE.findall(lowered):
        if m not in _ENGLISH_STOPWORDS:
            _add(m, 2.8)

    # 5. Jieba search-mode terms for Chinese/mixed prose
    fallback_singles: list[str] = []
    for raw_tok in jieba.cut_for_search(lowered):
        cleaned = raw_tok.strip()
        if not cleaned:
            continue
        for tok in _VALID_TOKEN_RE.findall(cleaned):
            if not tok or tok in _FILLER_PHRASES or tok in _ENGLISH_STOPWORDS:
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


def _has_valid_ascii_or_digit_boundary(
    lowered_text: str,
    start: int,
    end: int,
    term: str,
) -> bool:
    """Reject numeric/ASCII/markup false hits (e.g. `15%` in `115%`/`3.15%`, `v2.3` in `v2.3.0`, `<br>`, `->`)."""
    if not term:
        return False
    text_len = len(lowered_text)

    # Guard ASCII `<` and `>` against HTML tags, autolinks, arrows (`->`, `=>`), and Markdown blockquotes
    if term == "<":
        if end < text_len:
            nxt = lowered_text[end]
            if (nxt.isascii() and nxt.isalpha()) or nxt in "/!-":
                return False
        return True
    if term == ">":
        if start == 0 or lowered_text[start - 1] == "\n":
            return False
        prev = lowered_text[start - 1]
        if prev in "-=/\"'" or (prev.isascii() and prev.isalnum()):
            return False
        # Also block indented Markdown blockquote markers (`  > quote`)
        line_start = lowered_text.rfind("\n", 0, start) + 1
        if lowered_text[line_start:start].strip() == "":
            return False
        return True

    first, last = term[0], term[-1]
    if first.isascii() and first.isalnum():
        if start > 0 and lowered_text[start - 1].isascii() and lowered_text[start - 1].isalnum():
            return False
    if last.isascii() and last.isalnum():
        if end < text_len and lowered_text[end].isascii() and lowered_text[end].isalnum():
            return False

    # Reject decimal/version/timestamp substring splits (e.g. `15%` in `3.15%`, `v2.3` in `v2.3.0`, `15` in `15:00`)
    if first.isdigit():
        if start >= 2 and lowered_text[start - 1] == "." and lowered_text[start - 2].isdigit():
            return False
        if term.isdigit() and start >= 2 and lowered_text[start - 1] == ":" and lowered_text[start - 2].isdigit():
            return False
    if last.isdigit():
        if end + 1 < text_len and lowered_text[end] in ".:" and lowered_text[end + 1].isdigit():
            return False
    return True


def _find_term_matches(
    lowered_text: str,
    terms: Sequence[tuple[str, float]],
    *,
    max_per_term: int = 24,
    max_total_matches: int = _MAX_PRIMARY_MATCHES,
) -> list[tuple[int, int, str, float]]:
    """Find bounded (start, end, term, weight) occurrences in lowered_text."""
    matches: list[tuple[int, int, str, float]] = []
    for term, weight in terms:
        if not term:
            continue
        tlen = len(term)
        pos = 0
        count = 0
        while count < max_per_term and len(matches) < max_total_matches:
            idx = lowered_text.find(term, pos)
            if idx == -1:
                break
            end = idx + tlen
            if not _has_valid_ascii_or_digit_boundary(lowered_text, idx, end, term):
                pos = idx + 1
                continue
            matches.append((idx, end, term, weight))
            pos = idx + max(1, tlen)
            count += 1
        if len(matches) >= max_total_matches:
            break

    if matches:
        matches.sort(key=lambda item: item[0])
        return matches

    # Bounded fallback: 2-char CJK bigrams from longer terms when zero exact matches exist
    seen_bigrams: set[str] = set()
    for term, weight in terms:
        if len(seen_bigrams) >= _MAX_FALLBACK_BIGRAMS or len(matches) >= _MAX_FALLBACK_MATCHES:
            break
        for run in _CJK_RUN_RE.findall(term):
            if len(seen_bigrams) >= _MAX_FALLBACK_BIGRAMS or len(matches) >= _MAX_FALLBACK_MATCHES:
                break
            for idx in range(len(run) - 1):
                if len(seen_bigrams) >= _MAX_FALLBACK_BIGRAMS or len(matches) >= _MAX_FALLBACK_MATCHES:
                    break
                bg = run[idx : idx + 2]
                if bg in seen_bigrams or bg in _FILLER_PHRASES:
                    continue
                seen_bigrams.add(bg)
                pos = 0
                count = 0
                while count < 10 and len(matches) < _MAX_FALLBACK_MATCHES:
                    found = lowered_text.find(bg, pos)
                    if found == -1:
                        break
                    matches.append((found, found + 2, bg, weight * 0.4))
                    pos = found + 2
                    count += 1

    matches.sort(key=lambda item: item[0])
    return matches


def _has_strong_domain_match(text: str, terms: Sequence[tuple[str, float]]) -> bool:
    """Return True iff `text` matches >=1 high-signal term (>=2.5) or >=2 distinct non-alias terms."""
    if not text or not terms:
        return False
    lowered = text.lower()
    matched_keys: set[str] = set()
    for term, weight in terms:
        if not term or weight < 1.0 or term in _COMPARISON_SYMBOLS:
            continue
        pos = 0
        tlen = len(term)
        found_valid = False
        while True:
            idx = lowered.find(term, pos)
            if idx == -1:
                break
            if _has_valid_ascii_or_digit_boundary(lowered, idx, idx + tlen, term):
                found_valid = True
                break
            pos = idx + 1
        if found_valid:
            if weight >= 2.5:
                return True
            key = _CANONICAL_TERM_MAP.get(term, term)
            if key != "__cmp_op__":
                matched_keys.add(key)
                if len(matched_keys) >= 2:
                    return True
    return False


def _score_text_with_terms(text: str, terms: Sequence[tuple[str, float]]) -> float:
    if not text or not terms:
        return 0.0
    lowered = text.lower()
    matches = _find_term_matches(lowered, terms, max_per_term=8, max_total_matches=128)
    if not matches:
        return 0.0
    counts: dict[str, int] = {}
    weights: dict[str, float] = {}
    for _, _, term, weight in matches:
        key = _CANONICAL_TERM_MAP.get(term, term)
        counts[key] = counts.get(key, 0) + 1
        if weight > weights.get(key, 0.0):
            weights[key] = weight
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
    """Select the highest-density query-aware window in `text`, strictly `<= max_chars`."""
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
    window_budget = max(6, max_chars - 6)
    match_starts = [m[0] for m in matches]
    max_match_len = max(m[1] - m[0] for m in matches)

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
        # Jump directly to first match that could overlap [start, end)
        scan_idx = bisect_left(match_starts, max(0, start - max_match_len))
        term_counts: dict[str, int] = {}
        term_weights: dict[str, float] = {}
        hit_centers: list[float] = []

        while scan_idx < len(matches):
            m_start, m_end, term, weight = matches[scan_idx]
            scan_idx += 1
            if m_start >= end:
                break
            if m_end <= start:
                continue
            full_inside = m_start >= start and m_end <= end
            # Allow partial credit when a single term is longer than window_budget
            if not full_inside and (m_end - m_start) <= window_budget:
                continue
            eff_weight = weight if full_inside else weight * 0.75
            key = _CANONICAL_TERM_MAP.get(term, term)
            term_counts[key] = term_counts.get(key, 0) + 1
            if eff_weight > term_weights.get(key, 0.0):
                term_weights[key] = eff_weight
            clamped_start = max(start, m_start)
            clamped_end = min(end, m_end)
            hit_centers.append((clamped_start + clamped_end) / 2.0)

        if not term_counts:
            continue

        score = 0.0
        for term, cnt in term_counts.items():
            w = term_weights[term]
            score += w + min(cnt - 1, 3) * (0.15 * w)

        mean_pos = sum(hit_centers) / len(hit_centers)
        rel = (mean_pos - start) / max(1, end - start)
        score -= abs(rel - 0.45) * 0.2

        if score > best_score:
            best_score = score
            best_span = (start, end)

    start, end = best_span
    scan_idx = bisect_left(match_starts, max(0, start - max_match_len))
    covered: list[tuple[int, int]] = []
    while scan_idx < len(matches):
        m_start, m_end, _, _ = matches[scan_idx]
        scan_idx += 1
        if m_start >= end:
            break
        if m_end <= start:
            continue
        if (m_start >= start and m_end <= end) or (m_end - m_start) > window_budget:
            covered.append((max(start, m_start), min(end, m_end)))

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

    avail = max(0, max_chars - len(prefix) - len(suffix))
    if avail == 0:
        return _head_slice(snippet or cleaned, max_chars)
    return f"{prefix}{snippet[:avail].rstrip()}{suffix}"[:max_chars]


def _is_unescaped_pipe(text: str, idx: int) -> bool:
    if idx < 0 or idx >= len(text) or text[idx] != "|":
        return False
    backslashes = 0
    pos = idx - 1
    while pos >= 0 and text[pos] == "\\":
        backslashes += 1
        pos -= 1
    return (backslashes % 2) == 0


def _parse_markdown_row_cells(line: str) -> list[str]:
    """Split a Markdown table row on unescaped `|`, safely preserving `\\|` and `\\\\|`."""
    stripped = line.strip()
    if stripped.startswith("|"):
        stripped = stripped[1:]
    if stripped and _is_unescaped_pipe(stripped, len(stripped) - 1):
        stripped = stripped[:-1]

    cells: list[str] = []
    buf: list[str] = []
    idx = 0
    length = len(stripped)
    while idx < length:
        if stripped[idx] == "|" and _is_unescaped_pipe(stripped, idx):
            cells.append("".join(buf).strip())
            buf.clear()
        else:
            buf.append(stripped[idx])
        idx += 1
    cells.append("".join(buf).strip())
    return cells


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
) -> str | None:
    """Window long cell(s) inside a Markdown row while preserving column count & strict `<= max_row_chars`.

    Returns `None` when `max_row_chars` is too small to preserve table column structure cleanly,
    signaling the caller to fall back to plain query-aware windowing.
    """
    stripped = row_line.strip()
    if max_row_chars <= 0:
        return None
    if len(stripped) <= max_row_chars:
        return stripped

    cells = _parse_markdown_row_cells(stripped)
    num_cols = len(cells)
    if num_cols < 2:
        # 1-column Markdown table row: window the single cell and preserve outer pipes if room permits
        if max_row_chars < 16:
            return None
        inner_budget = max_row_chars - 4  # "| " + " |"
        return _format_markdown_row(
            [_extract_best_text_window(cells[0], terms, max_chars=inner_budget)]
        )

    overhead = 4 + 3 * (num_cols - 1)  # "| " + " | " * (n-1) + " |"
    min_per_col = 6
    if max_row_chars < overhead + num_cols * min_per_col:
        return None

    cell_scores = [_score_text_with_terms(cell, terms) for cell in cells]

    # Keep short cells (<= 40 chars) intact when room permits; long cells (including col 0!) get windowed
    fixed_mask = [len(c) <= 40 for c in cells]
    if all(fixed_mask):
        # Every cell is individually short, yet row total exceeds max_row_chars -> shrink lowest-value/longest
        shrink_idx = max(range(num_cols), key=lambda i: (len(cells[i]), -cell_scores[i]))
        fixed_mask[shrink_idx] = False

    # If fixed cells consume too much budget, unfix them starting from longest/lowest-scoring cells
    # so we never drop matches in column 0 and never alter column count
    min_dynamic_needed = 16
    while True:
        fixed_len = sum(len(cells[i]) for i, is_fixed in enumerate(fixed_mask) if is_fixed)
        long_indices = [i for i, is_fixed in enumerate(fixed_mask) if not is_fixed]
        remaining = max_row_chars - overhead - fixed_len
        if long_indices and remaining >= len(long_indices) * min_dynamic_needed:
            break
        fixed_candidates = [i for i, is_fixed in enumerate(fixed_mask) if is_fixed]
        if not fixed_candidates:
            # Cannot satisfy minimum comfortable per-column width -> let caller fall back cleanly
            return None
        # Prefer unfixing longer, lower-scoring fixed cells (keep short key labels last)
        drop_idx = max(
            fixed_candidates,
            key=lambda i: (len(cells[i]), -cell_scores[i], i != 0),
        )
        fixed_mask[drop_idx] = False

    long_indices = [i for i, is_fixed in enumerate(fixed_mask) if not is_fixed]
    fixed_len = sum(len(cells[i]) for i, is_fixed in enumerate(fixed_mask) if is_fixed)
    remaining = max_row_chars - overhead - fixed_len

    # Allocate remaining budget across dynamic cells proportional to query match relevance
    weights = [max(1.0, cell_scores[i] * 2.0 + 0.5) for i in long_indices]
    total_weight = sum(weights)
    new_cells = list(cells)

    # First reserve minimum width per dynamic cell, then distribute surplus by weight
    allocations = [min_dynamic_needed for _ in long_indices]
    surplus = max(0, remaining - min_dynamic_needed * len(long_indices))
    distributed = 0
    for pos, w in enumerate(weights):
        if pos == len(weights) - 1:
            extra = max(0, surplus - distributed)
        else:
            extra = int(surplus * (w / total_weight))
        allocations[pos] += extra
        distributed += extra

    for idx, cell_budget in zip(long_indices, allocations):
        new_cells[idx] = _extract_best_text_window(cells[idx], terms, max_chars=cell_budget)

    rebuilt = _format_markdown_row(new_cells)
    if len(rebuilt) <= max_row_chars:
        return rebuilt
    return _head_slice(rebuilt, max_row_chars)


def _extract_markdown_table_window(
    content: str,
    terms: Sequence[tuple[str, float]],
    max_chars: int,
) -> str | None:
    """Extract table-header + matched row neighborhood (or windowed long row) strictly `<= max_chars`."""
    lines = content.splitlines()
    tables = _find_markdown_tables(lines)
    if not tables:
        return None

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

    h_idx, sep_idx, _ = best_table

    # If prose outside the table clearly carries the answer, defer to prose windowing.
    # Also, when lexical overlap is zero and non-empty prose precedes the table, defer to
    # standard head-slicing so leading prose is not discarded in favor of a small trailing table.
    if prose_score > best_table_score and prose_score > 0.0:
        return None
    if best_table_score <= 0.0 and any(lines[i].strip() for i in range(h_idx)):
        return None

    header_line = lines[h_idx].strip()
    sep_line = lines[sep_idx].strip()
    header_prefix = f"{header_line}\n{sep_line}"
    if len(header_prefix) + 32 >= max_chars:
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
        if fitted_row is None:
            return None
        result = f"{header_prefix}\n{fitted_row}"
        return result if len(result) <= max_chars else None

    # Case B: Multi-row table — keep anchor + other matched rows + adjacent neighbors in original order
    selected: set[int] = {anchor_idx}
    used_chars = len(anchor_line)

    if anchor_score > 0.0:
        for r_idx, r_score in ranked_rows[1:]:
            if r_score <= 0.0:
                break
            row_len = len(lines[r_idx].strip()) + 1
            if used_chars + row_len <= body_budget:
                selected.add(r_idx)
                used_chars += row_len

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
    """Extract a rich, query-aware, Markdown-table-aware evidence window strictly `<= max_chars`."""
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
    if table_window is not None and len(table_window) <= max_chars:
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
    """Build a compact single-line query-aware UI snippet strictly `<= max_chars`."""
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
                body_budget = max_chars - len(prefix)
                if body_budget >= 16:
                    body = re.sub(r"\s+", " ", cells[1])
                    windowed = _extract_best_text_window(
                        body, resolved_terms, max_chars=body_budget
                    )
                    candidate = f"{prefix}{windowed}"
                    return candidate if len(candidate) <= max_chars else _head_slice(candidate, max_chars)
            row_flat = re.sub(r"\s+", " ", " | ".join(c for c in cells if c))
            return _extract_best_text_window(row_flat, resolved_terms, max_chars=max_chars)

    return _extract_best_text_window(collapsed, resolved_terms, max_chars=max_chars)


def _format_citation_header(citation: CitationRecord, *, max_len: int | None = None) -> str:
    full = (
        f"[#{citation.citation_index}] {citation.doc_name} ({citation.version})"
        f" › {citation.heading_path}"
    )
    if max_len is None or len(full) <= max_len:
        return full
    tag = f"[#{citation.citation_index}] "
    if max_len <= len(tag):
        return tag.strip()[:max_len]
    return tag + _head_slice(full[len(tag) :], max_len - len(tag))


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
    tail_surplus_max_chars: int = 480,
    total_budget_chars: int = 2600,
    auxiliary_text: str | None = None,
) -> str:
    """Assemble header-inclusive, bounded, query-aware KB evidence preserving 1-to-1 `[#1]..[#N]` alignment."""
    if not hits or not citations:
        return empty_msg if kb_empty else no_hit_msg

    pairs = list(zip(citations, hits))
    n = len(pairs)
    terms = extract_query_terms(query, auxiliary_text=auxiliary_text)
    budget = max(0, total_budget_chars)

    # Cap per-header length only if raw headers would eat more than 45% of total budget
    raw_headers = [_format_citation_header(c) for c, _ in pairs]
    join_overhead = max(0, n - 1)  # "\n" between blocks
    sep_overhead = n * 2  # ":\n" or ": " per block
    header_cap: int | None = None
    if sum(len(h) for h in raw_headers) + sep_overhead + join_overhead > max(0, int(budget * 0.45)):
        header_cap = max(12, (int(budget * 0.45) - sep_overhead - join_overhead) // max(1, n))
        headers = [_format_citation_header(c, max_len=header_cap) for c, _ in pairs]
    else:
        headers = raw_headers

    total_meta = sum(len(h) for h in headers) + sep_overhead + join_overhead
    body_budget = max(0, budget - total_meta)
    rich_slots = min(n, max(0, top_rich_count))
    tail_slots = max(0, n - rich_slots)

    # Reserve a baseline share for tail hits so `[#1]..[#N]` stay aligned under tighter budgets
    tail_min = min(tail_max_chars, max(24, body_budget // max(1, n * 2))) if tail_slots > 0 else 0
    if tail_slots * tail_min > body_budget:
        tail_min = body_budget // max(1, n)

    remaining_body = body_budget
    blocks: list[str] = []

    for pos, ((citation, hit), header) in enumerate(zip(pairs, headers)):
        if pos < rich_slots:
            remaining_rich = rich_slots - pos
            reserved_for_tails = tail_slots * tail_min
            avail_for_rich = max(0, remaining_body - reserved_for_tails)
            fair_rich = avail_for_rich // max(1, remaining_rich)
            per_hit_cap = min(rich_max_chars, fair_rich, remaining_body)
        else:
            remaining_tail = max(1, n - pos)
            fair_tail = remaining_body // remaining_tail
            has_domain_match = _has_strong_domain_match(hit.content, terms)
            tail_cap = (
                max(tail_max_chars, tail_surplus_max_chars)
                if has_domain_match
                else tail_max_chars
            )
            per_hit_cap = min(tail_cap, fair_tail, remaining_body)

        evidence = (
            extract_evidence_window(hit.content, max_chars=per_hit_cap, terms=terms)
            if per_hit_cap > 0
            else ""
        )
        if not evidence and citation.snippet and per_hit_cap > 0:
            evidence = _head_slice(citation.snippet, per_hit_cap)

        if evidence:
            remaining_body = max(0, remaining_body - len(evidence))
            if "\n" in evidence:
                blocks.append(f"{header}:\n{evidence}")
            else:
                blocks.append(f"{header}: {evidence}")
        else:
            # Never silently drop a citation or fall back to no_hit_msg when citations exist
            blocks.append(header)

    return "\n".join(blocks)


# ---------------------------------------------------------------------------
# M21-BE-007: Citation validity & evidence consistency guard (Contract 04 §1.2)
#
# These helpers only enforce the *existing* contract boundary that a relation
# statement may cite only numbers in this round's evidence set.  They are a
# deterministic, deliberately narrow check (numbers/units/dates/negation/version
# tokens), not a semantic entailment score; semantic support is left to blind
# review.
# ---------------------------------------------------------------------------

CITATION_UNVERIFIED_NOTE = "（引用校验未通过，待核对）"

_CITATION_REF_RE = re.compile(r"\[#(\d+)\]")
# Capture group keeps the separator in re.split's result: without it re.split drops
# newline separators and a multi-line relation/answer loses its line breaks (R1-06).
_CLAUSE_SPLIT_RE = re.compile(r"((?<=[。！？!?；;])|\n+)")
_SEPARATOR_ONLY_RE = re.compile(r"^\n+$")
_SUBSTANTIVE_TEXT_RE = re.compile(r"[0-9A-Za-z\u4e00-\u9fff]")
_LEAD_IN_ONLY_RE = re.compile(
    r"^\s*(?:[-*+•]|\d+[.)])?\s*(?:(?:参见|详见|来源|依据|参考|出自|见上|见)(?:\s*[:：])?\s*)+$"
)
_QUANTITY_RE = re.compile(
    r"(?<![0-9.])(\d+(?:\.\d+)?)(个月|万元|亿元|分钟|小时|%|元|块|天|日|月|年|秒|次|倍|条|项|个)"
)
_DATE_RE = re.compile(r"(?<!\d)(\d{4})[年/-](\d{1,2})[月/-](\d{1,2})日?")
_VERSION_TOKEN_RE = re.compile(r"(?:v\d+(?:\.\d+)*|第\d+版)")
_POLARITY_STEMS = ("支持", "允许", "可以", "包含", "适用", "享受", "提供", "生效", "计入")
_NEG_PREFIXES = ("不", "未", "无", "没", "非", "禁止", "不得", "不可", "不能")
_CITATION_BOILERPLATE_TERMS = frozenset(
    {
        "知识库",
        "对应",
        "文档",
        "原文",
        "出处",
        "规则",
        "条款",
        "内容",
        "如下",
        "规定",
        "说明",
        "参考",
        "参见",
        "详见",
        "来源",
        "依据",
        "出自",
        "部分",
        "方面",
        "原则",
        "机制",
        "策略",
        "功能",
        "系统",
        "分钟",
        "小时",
        "万元",
        "亿元",
        "个月",
    }
)


def _extract_claim_domain_terms(text: str) -> set[str]:
    terms: set[str] = set()
    for raw_tok in jieba.cut(_compact_text(text)):
        for tok in _VALID_TOKEN_RE.findall(raw_tok):
            if (
                len(tok) < 2
                or tok.isdigit()
                or tok in _FILLER_PHRASES
                or tok in _ENGLISH_STOPWORDS
                or tok in _CITATION_BOILERPLATE_TERMS
            ):
                continue
            terms.add(tok)
    return terms


def _is_complementary_citation_source(
    claim: str,
    source: str,
    other_sources: Sequence[str],
    passing_sources: Sequence[str],
) -> bool:
    """Return True only when an individually-flagged citation complements sibling citations.

    Prevents flagging grounded multi-source syntheses (e.g. ``30分钟取消并退还优惠券[#2][#1]``)
    while keeping strict R9 rejection for redundant/contradictory tag-alongs (e.g.
    ``退款期限为30天[#1][#2]`` where ``[#1]`` says ``7天`` and adds no unique domain term).
    """
    compact_claim = _compact_text(claim)
    compact_src = _compact_text(source)

    # Guard 1: no direct polarity contradiction with the claim
    for stem in _POLARITY_STEMS:
        if stem in compact_claim and stem in compact_src:
            if _is_negated(compact_claim, stem) != _is_negated(compact_src, stem):
                return False

    # Guard 2: no explicit date/version contradiction with the claim
    claim_dates = _date_anchors(claim)
    src_dates = _date_anchors(source)
    if claim_dates and src_dates and claim_dates.isdisjoint(src_dates):
        return False

    claim_versions = _version_anchors(claim)
    src_versions = _version_anchors(source)
    if claim_versions and src_versions and claim_versions.isdisjoint(src_versions):
        return False

    # Condition 3a: contributes a unique factual anchor absent from other cited sources
    other_quantities: set[tuple[str, str]] = set()
    other_dates: set[tuple[str, str, str]] = set()
    other_versions: set[str] = set()
    for other in other_sources:
        other_quantities.update(_quantity_anchors(other))
        other_dates.update(_date_anchors(other))
        other_versions.update(_version_anchors(other))

    claim_quantities = _quantity_anchors(claim)
    src_quantities = _quantity_anchors(source)
    if (
        ((claim_quantities & src_quantities) - other_quantities)
        or ((claim_dates & src_dates) - other_dates)
        or ((claim_versions & src_versions) - other_versions)
    ):
        return True

    # Condition 3b: contributes a unique non-numeric domain term absent from all passing sources
    claim_terms = _extract_claim_domain_terms(claim)
    passing_compact = [_compact_text(ps) for ps in passing_sources]
    return any(
        (term in compact_src) and not any(term in pc for pc in passing_compact)
        for term in claim_terms
    )


@dataclass(frozen=True)
class CitationValidationResult:
    """Result of validating ``[#n]`` references in one relation/answer text."""

    text: str
    invalid_indices: tuple[int, ...] = ()
    unsupported_indices: tuple[int, ...] = ()
    had_reference: bool = False

    @property
    def flagged(self) -> bool:
        return bool(self.invalid_indices or self.unsupported_indices)


def _compact_text(text: str) -> str:
    return re.sub(r"\s+", "", text or "").casefold().replace("％", "%")


def _quantity_anchors(text: str) -> set[tuple[str, str]]:
    anchors: set[tuple[str, str]] = set()
    for match in _QUANTITY_RE.finditer(_compact_text(text)):
        unit = match.group(2)
        if unit == "日":
            unit = "天"
        anchors.add((match.group(1), unit))
    return anchors


def _date_anchors(text: str) -> set[tuple[str, str, str]]:
    return {
        (match.group(1), match.group(2).zfill(2), match.group(3).zfill(2))
        for match in _DATE_RE.finditer(_compact_text(text))
    }


def _version_anchors(text: str) -> set[str]:
    return set(_VERSION_TOKEN_RE.findall(_compact_text(text)))


def _is_negated(compact_text: str, stem: str) -> bool:
    return any(f"{prefix}{stem}" in compact_text for prefix in _NEG_PREFIXES)


def build_citation_source_text(hit: EvidenceHitLike) -> str:
    """Assemble the exact source text visible to the LLM for citation verification.

    ``build_prompt_kb_block`` exposes ``doc_name``, ``version``, and ``heading_path``
    alongside ``content`` in the prompt header, so verifying against ``content`` alone
    falsely flags grounded references that echo the document's own version (e.g. V2.0).
    """
    parts = [
        str(getattr(hit, "doc_name", "") or "").strip(),
        str(getattr(hit, "version", "") or "").strip(),
        str(getattr(hit, "heading_path", "") or "").strip(),
        str(getattr(hit, "content", "") or "").strip(),
    ]
    return "\n".join(p for p in parts if p)


def claim_conflicts_with_source(claim: str, source: str) -> bool:
    """Return True when a claim's hard facts visibly contradict the cited source.

    Covers the narrow conflict classes required by M21-BE-007: amount/unit, date,
    version, and negation.  A return value of False is *not* a claim of semantic
    support — only that this deterministic check found no contradiction.
    """
    compact_claim = _compact_text(claim)
    compact_source = _compact_text(source)
    if not compact_claim:
        return False

    source_quantities = _quantity_anchors(source)
    for anchor in _quantity_anchors(claim):
        if anchor not in source_quantities:
            return True
    source_dates = _date_anchors(source)
    for date_anchor in _date_anchors(claim):
        if date_anchor not in source_dates:
            return True
    source_versions = _version_anchors(source)
    for version_anchor in _version_anchors(claim):
        if version_anchor not in source_versions:
            return True

    for stem in _POLARITY_STEMS:
        if stem not in compact_claim or stem not in compact_source:
            continue
        if _is_negated(compact_claim, stem) != _is_negated(compact_source, stem):
            return True
    return False


def claim_conflicts_with_sources(claim: str, sources: Sequence[str]) -> bool:
    """Return True when a claim visibly contradicts the union of cited sources in one clause.

    A multi-citation clause such as ``普通用户30分钟自动取消并退还优惠券[#2][#1]`` may draw
    ``30分钟`` from ``[#2]`` and ``退还优惠券`` from ``[#1]``.  Validating against each source
    alone falsely flags grounded synthesis.
    """
    compact_claim = _compact_text(claim)
    if not compact_claim or not sources:
        return False
    if len(sources) == 1:
        return claim_conflicts_with_source(claim, sources[0])

    union_quantities: set[tuple[str, str]] = set()
    union_dates: set[tuple[str, str, str]] = set()
    union_versions: set[str] = set()
    compact_sources: list[str] = []
    for src in sources:
        union_quantities.update(_quantity_anchors(src))
        union_dates.update(_date_anchors(src))
        union_versions.update(_version_anchors(src))
        compact_sources.append(_compact_text(src))

    for anchor in _quantity_anchors(claim):
        if anchor not in union_quantities:
            return True
    for date_anchor in _date_anchors(claim):
        if date_anchor not in union_dates:
            return True
    for version_anchor in _version_anchors(claim):
        if version_anchor not in union_versions:
            return True

    for stem in _POLARITY_STEMS:
        if stem not in compact_claim:
            continue
        present_in = [cs for cs in compact_sources if stem in cs]
        if present_in and not any(
            _is_negated(cs, stem) == _is_negated(compact_claim, stem) for cs in present_in
        ):
            return True
    return False


def find_citation_indices(text: str) -> list[int]:
    """Return every well-formed ``[#n]`` index in appearance order."""
    return [int(match.group(1)) for match in _CITATION_REF_RE.finditer(text or "")]


def validate_citation_references(
    text: str,
    citations: Sequence[CitationRecord],
    *,
    source_texts: Sequence[str] | None = None,
) -> CitationValidationResult:
    """Validate ``[#n]`` references against the current evidence set.

    - an index outside the current ``citations`` set is invalid (``[#0]``/``[#99]``);
    - an in-range index whose sentence's number/unit/date/version/negation
      conflicts with the cited source is marked unsupported;
    - invalid/unsupported markers are removed from the text and the sentence gets
      :data:`CITATION_UNVERIFIED_NOTE` so a human can tell it is "待核对".
    """
    if not text:
        return CitationValidationResult(text=text)

    source_by_index: dict[int, str] = {}
    for position, citation in enumerate(citations):
        if source_texts is not None and position < len(source_texts):
            source = source_texts[position] or ""
        else:
            source = citation.snippet or ""
        source_by_index[citation.citation_index] = source or citation.snippet or ""

    invalid_indices: list[int] = []
    unsupported_indices: list[int] = []
    had_reference = False
    pieces: list[str] = []
    last_claim_text = ""

    for part in _CLAUSE_SPLIT_RE.split(text):
        if not part or _SEPARATOR_ONLY_RE.match(part):
            pieces.append(part)
            continue
        matches = list(_CITATION_REF_RE.finditer(part))
        if not matches:
            pieces.append(part)
            if _SUBSTANTIVE_TEXT_RE.search(part):
                last_claim_text = part.strip()
            continue
        had_reference = True
        own_claim = _CITATION_REF_RE.sub("", part).strip()
        # F2: bare lead-ins like "见", "详见", "来源：" carry no factual claim of their own
        # and must backtrack to the immediately preceding valid claim.
        claim_without_lead_in = _LEAD_IN_ONLY_RE.sub("", own_claim).strip()
        has_own_claim = bool(_SUBSTANTIVE_TEXT_RE.search(claim_without_lead_in))
        # R9: a standalone marker after punctuation or newline (e.g. "30天。[#1]" or
        # "30天。\n[#1]") must be checked against the immediately preceding claim.
        claim_text = own_claim if has_own_claim else last_claim_text
        bad_indices: set[int] = set()
        in_range_indices: list[int] = []
        for match in matches:
            index = int(match.group(1))
            if index not in source_by_index:
                invalid_indices.append(index)
                bad_indices.add(index)
            else:
                in_range_indices.append(index)

        unique_in_range = list(dict.fromkeys(in_range_indices))
        if len(unique_in_range) == 1:
            only_index = unique_in_range[0]
            if claim_conflicts_with_source(claim_text, source_by_index[only_index]):
                unsupported_indices.append(only_index)
                bad_indices.add(only_index)
        elif len(unique_in_range) >= 2:
            joint_conflict = claim_conflicts_with_sources(
                claim_text, [source_by_index[idx] for idx in unique_in_range]
            )
            if joint_conflict:
                flagged_any = False
                for idx in unique_in_range:
                    if claim_conflicts_with_source(claim_text, source_by_index[idx]):
                        unsupported_indices.append(idx)
                        bad_indices.add(idx)
                        flagged_any = True
                if not flagged_any:
                    for idx in unique_in_range:
                        unsupported_indices.append(idx)
                        bad_indices.add(idx)
            else:
                passing = [
                    idx
                    for idx in unique_in_range
                    if not claim_conflicts_with_source(claim_text, source_by_index[idx])
                ]
                failing = [idx for idx in unique_in_range if idx not in passing]
                passing_sources = [source_by_index[p] for p in passing]
                for idx in failing:
                    other_sources = [
                        source_by_index[o] for o in unique_in_range if o != idx
                    ]
                    if not _is_complementary_citation_source(
                        claim_text,
                        source_by_index[idx],
                        other_sources,
                        passing_sources,
                    ):
                        unsupported_indices.append(idx)
                        bad_indices.add(idx)
        if bad_indices:
            cleaned = _CITATION_REF_RE.sub(
                lambda m: "" if int(m.group(1)) in bad_indices else m.group(0), part
            ).rstrip()
            cleaned = f"{cleaned}{CITATION_UNVERIFIED_NOTE}"
            pieces.append(cleaned)
        else:
            pieces.append(part)
        if has_own_claim:
            last_claim_text = own_claim

    return CitationValidationResult(
        text="".join(pieces),
        invalid_indices=tuple(sorted(set(invalid_indices))),
        unsupported_indices=tuple(sorted(set(unsupported_indices))),
        had_reference=had_reference,
    )
