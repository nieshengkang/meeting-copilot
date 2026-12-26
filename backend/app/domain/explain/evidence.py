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
from collections import Counter
from dataclasses import dataclass
from decimal import Decimal
import logging
import re
import unicodedata
from collections.abc import Sequence
from itertools import chain
from typing import Protocol

import jieba

from app.storage.explain_repo import CitationRecord

from .fact_stream import FactUnits, strip_attribution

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
    _windows: list[str] | None = None,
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
        header = re.sub(r"[\r\n]", " ", header)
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
        if _windows is not None:
            # Capture the actual clipped fields here. Never recover boundaries by
            # splitting the prompt on references that could occur in document text.
            _windows.append(header + "\n" + evidence)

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


NO_KB_CONTENT_EMPTY_MSG = "知识库中未找到相关内容（导入 PRD 可获得历史对比）"
NO_KB_CONTENT_NO_HIT_MSG = "知识库中未找到相关内容"
CITATION_UNVERIFIED_NOTE = "引用校验未通过，待核对"
CONFLICT_NOTE = "文档口径存在冲突，需人工确认"


def build_prompt_evidence(
    hits: Sequence[EvidenceHitLike],
    citations: Sequence[CitationRecord],
    *,
    query: str,
    auxiliary_text: str | None = None,
    is_ask: bool = False,
    kb_empty: bool = False,
) -> tuple[str, tuple[str, ...]]:
    """One extraction pass supplies the model and the verifier, in original order."""
    windows: list[str] = []
    block = build_prompt_kb_block(
        hits, citations, query=query, auxiliary_text=auxiliary_text,
        kb_empty=kb_empty, no_hit_msg=NO_KB_CONTENT_NO_HIT_MSG,
        empty_msg=NO_KB_CONTENT_EMPTY_MSG, top_rich_count=3,
        rich_max_chars=720 if is_ask else 550,
        tail_max_chars=160 if is_ask else 140,
        total_budget_chars=2700 if is_ask else 2150,
        _windows=windows,
    )
    return block, tuple(windows)


# CCR-026 T2. Accept a positive match within a single sentence or a named
# table cell. An absence of contradicting tokens never implies support.
_CITATION_REF_RE = re.compile(r"\[#([0-9]{1,6})\]")
_SENTENCE_END = re.compile(r"[。！？!?；;\n]+")
_VERSION = re.compile(r"(?i)v[0-9]+(?:\.[0-9]+)*|第[0-9]+版")
_PREFIX = re.compile(
    r"^(?:[•*]|\d+[.)、](?!\d)|第[一二三四五六七八九十\d]+行:|"
    r"第\d+(?:\.\d+)*条:|可以找到:|PRD明确规定|根据知识库[:,]?|"
    r"据原文[:,]?|原文:|历史PRD:|文档口径存在冲突,需人工确认:)"
)
_COMPARISONS = {
    "不低于": "≥", "不小于": "≥", "不少于": "≥", "大于等于": "≥", ">=": "≥",
    "不超过": "≤", "不大于": "≤", "不多于": "≤", "小于等于": "≤", "<=": "≤",
    "低于": "<", "小于": "<", "高于": ">", "大于": ">",
}
_COMPARISON_RE = re.compile("|".join(map(re.escape, _COMPARISONS)))
_EXCEPTIONS = re.compile(r"除外|除非|例外|但|不含|另有|不适用|仅限|前提|除.+以外")
_UNSAFE_CONTEXT = re.compile(
    r"不|没|未|非|否|禁止|严禁|禁用|作废|取消|撤回|驳回|废弃|废止|无效|拒绝|反例|错误|假设|草案|提案|待定|待确认|例外|除外|尚需"
)
_SUBJECT = re.compile(r"^[A-Za-z0-9\u4e00-\u9fff]{1,8}(?:用户|会员|客户|部门|员工|商品|订单)")
_FOLLOW_ON = re.compile(r"^(?:\w{1,6}(?:金额|余额|积分|额度|费用)|逾期|超出部分)(?:原路|自动|可|需|须|应)")
_VALUE_RE = re.compile(r"(?:[≤≥<>=])?[+-]?\d+(?:\.\d+)?")
_INVALID_WINDOW = re.compile(r"\.\.\.|…|\[#|<<<|>>>")
_CLAIM_SPLIT = re.compile(r"并且|并|且|,|以及")


def find_citation_indices(text: str) -> list[int]:
    return [int(match.group(1)) for match in _CITATION_REF_RE.finditer(text or "")]


def _canonical(text: str) -> str:
    text = unicodedata.normalize("NFKC", text)
    text = re.sub(r"^\s*-\s+(?=[A-Za-z\u4e00-\u9fff])", "", text)
    text = re.sub(r"\s+", "", text).strip("。!;")
    text = re.sub(r"([Vv]\d+(?:\.\d+)*)规定", r"\1:", text)
    text = re.sub(r"(?<=[期额率限数格])为(?=\d)", "", text)
    return _COMPARISON_RE.sub(lambda m: _COMPARISONS[m.group()], text)


# A heading and an adjacent qualifier can constrain several otherwise
# self-contained sentences. Do not detach a line from that scope.
_WITHDRAWN = re.compile(
    r"已?废止|已?废弃|已?作废|已?失效|不再(?:生效|执行|适用)|未生效|已?撤回|已?撤销|"
    r"取消的|无效(?:规则|条款)|不适用的|反例|错误示例|驳回|已停用"
)
_SCOPE_LEAD = re.compile(
    r"^(?:但|然而|不过|除非|例外|前提|仅适用|只适用|不适用|以上|上述|该条|本条|仅限|只限|限于)"
    r"|^(?:注[:：]?|[（(])?(?:不含|不包括|不包含|不计入|不计算|不算|排除|除去|扣除|另有|另计|另行|遇|若|如遇|除.+以外)"
    r"|(?:除外|不计(?:入)?|不含|不包括|不适用|另算|顺延|另行规定|另行计算)[）)]?$"
)
_SCOPE_HEADER = re.compile(
    r"仅限|只限|限于|仅适用|只适用|不适用|条件为|前提是|(?:仅|只)对.+(?:有效|生效|适用)|专享"
    r"|(?:适用范围|适用对象|适用人群|适用条件|限制条件|条件|前提)\s*(?:[:：]|为|是)\s*(?=\S)"
    r"|适用于|(?:仅|只)(?:针对|面向)|^(?:针对|面向)[^，,。；;！!\n]+$"
    r"|(?:^|仅|只)限(?:首单|新客|老客|首次|企业|个人|会员|境内|境外|线上|线下|指定)"
    r"|(?:不含|不包括|不包含|除外|不计入|不计算|顺延|另行规定|另行计算|另行处理)"
    r"|^(?:自|从|截至|截止|至)?(?:\d{4}[年./-])?\d{1,2}[月./-]\d{1,2}日?(?:起|前|后|至|生效|失效|为止)"
    r"|^(?:有效期|生效日期|失效日期|执行日期|截止日期|例外情况)"
    r"|(?:仅|只|限)(?:首单|首笔|首次|新客|老客|企业|个人|会员|境内|境外|线上|线下|指定)"
    r"|(?:不计|不纳入|不算|不列入|不包括|扣除|排除|另算|另计)"
)
_SCOPE_ACTION = re.compile(r"仅限.{1,10}(?:人|员|方)(?:办理|操作|提交申请)")


def _scoped_sentences(text: str) -> list[str]:
    groups: list[str] = []
    scope = ""
    for raw in re.split(r"[。；;！!\n]+", text):
        raw = raw.strip()
        if not raw:
            continue
        # A complete, independent instruction can stand on its own. A
        # preposed scope also constrains subsequent claims in this block.
        independent = _SCOPE_ACTION.fullmatch(raw)
        restriction = _SCOPE_HEADER.search(raw) and not independent
        # A short, opaque follow-on to a measured policy may carry a
        # restriction even if we do not know the wording. Only split on
        # another self-contained assertion or an independent instruction.
        follows = _SCOPE_LEAD.search(raw) or (
            groups and _QUANTITY.search(groups[-1]) and not _QUANTITY.search(raw)
            and not re.search(r"(?:留存|保存|保留)[零一二两三四五六七八九十百千]+(?:天|日|周|个月|年)", raw)
            and not _SUBJECT.match(raw)
        )
        if groups and not independent and (follows or restriction):
            groups[-1] += "，" + raw
        else:
            groups.append(f"{scope}，{raw}" if scope else raw)
        # A qualifier can end the preceding rule AND introduce the next one.
        # Do not consume it as a suffix of a heading. Accumulate adjacent
        # qualifiers so a later one cannot erase a tighter earlier scope.
        if restriction:
            scope = f"{scope}，{raw}" if scope else raw
    return groups


def _prose_facts(text: str) -> set[str]:
    facts: set[str] = set()
    if _WITHDRAWN.search(text):
        return facts
    for raw in _scoped_sentences(text):
        if "?" in raw or "？" in raw:
            continue
        # Standalone named interval definitions inside a long specifications cell
        # can be quoted. Brackets elsewhere do not detach text from its context.
        if not _UNSAFE_CONTEXT.search(text) and not _EXCEPTIONS.search(text):
            for block in re.findall(r"【[^【】\n:：]{1,40}[:：][^【】\n]{1,350}】", raw):
                if not _INVALID_WINDOW.search(block) and re.search(r"[<>＜＞≥≤]", block):
                    facts.add(_canonical(block))
        if not raw.strip() or _INVALID_WINDOW.search(raw):
            continue
        sentence = _PREFIX.sub("", _canonical(raw)).strip()
        if not sentence or not re.search(r"[A-Za-z\u4e00-\u9fff]", sentence):
            continue
        facts.add(sentence)
        if _EXCEPTIONS.search(sentence) or _SCOPE_HEADER.search(sentence):
            continue
        clauses = sentence.split(",")
        # Independent named subjects in the same sentence remain distinct.
        if len(clauses) > 1 and all(_SUBJECT.match(c) and re.search(r"\d", c) for c in clauses):
            facts.update(clauses)
        elif len(clauses) == 2 and _FOLLOW_ON.match(clauses[1]):
            facts.add(clauses[0])
    return facts


# A numeric field may itself be a condition (amount, age, quantity, etc.).
# Project only known independent duration measures, never an unknown sibling.
_INDEPENDENT_PERIOD = re.compile(r"(?:退款|退货|换货|退换货|保修|维修|质保|售后)(?:期限|时限|周期|时长|期)")
_PERIOD_VALUE = re.compile(r"[<>≤≥]?\d+(?:\.\d+)?(?:天|日|工作日|自然日|小时|分钟|月|年)")


def _table_facts(header: list[str], cells: list[str], *, unique_subject: bool) -> set[str]:
    """Bind values to the same row identifier and their own column header."""
    if len(header) != len(cells) or len(cells) < 2 or not cells[0]:
        return set()
    columns = [_canonical(c) for c in header]
    if len(set(columns)) != len(columns) or any(not c or _INVALID_WINDOW.search(c) for c in columns):
        return set()
    key = _canonical(cells[0])
    if _INVALID_WINDOW.search(key):
        return set()
    if len(cells) == 2 and key in {"需求具体描述", "需求描述", "说明", "业务规则", "内容"}:
        return _prose_facts(cells[1])
    if any(_INVALID_WINDOW.search(cell) for cell in cells):
        return set()
    values = [_canonical(c) for c in cells]
    facts: set[str] = set()
    numbered = columns[0] in {"序号", "编号", "行号"} and key.isdecimal()
    if any(_WITHDRAWN.search(value) for value in values):
        return facts
    if columns[1:] == ["触发条件", "处理动作"]:
        condition, action = values[1:]
        if condition and action:
            subject = "" if numbered else key
            facts.add(f"{subject}当{condition}时{action}")
            facts.add(f"{subject}{condition},{action}")
            if not numbered:
                facts.add(f"{subject}:{condition},{action}")
                facts.add(f"{subject}:当{condition}时{action}")
                facts.add(f"{columns[0]}为{key},触发条件为{condition},处理动作为{action}")
        return facts
    # Compare subjects before filtering on the question. A selected order
    # must not turn into a general policy just because only one row remains.
    if len(columns) > 2:
        row = list(zip(columns[1:], values[1:]))
        if all(values):
            facts.add(_canonical(",".join([key, *(f"{c}为{v}" for c, v in row)])))
        if not unique_subject or numbered or not all(
            _INDEPENDENT_PERIOD.fullmatch(c) and _PERIOD_VALUE.fullmatch(v) for c, v in row
        ):
            return facts
    for col, val in zip(columns[1:], values[1:]):
        if not val:
            continue
        for name in (key + col, col + key):
            facts.update((_canonical(name + val), _canonical(name + "为" + val), name + ":" + val))
        if numbered:
            facts.add(_canonical(col + val))
    return facts


_TableRow = tuple[tuple[str, ...], tuple[str, ...]]


_QUANTITY = re.compile(r"(?<![\d.])(\d+(?:\.\d+)?)(万元|元|件|次|岁|个|台|份|%|小时|分钟|天|日|月|年)")
_KEY_COLUMN = re.compile(r"金额|条件|年龄|订单|地区|区域|城市|渠道|类型|等级|身份|范围|对象|类别|人群|场景|门槛|数量")
_MONEY_COLUMN = re.compile(r"金额|价格|单价|总额|价款|金额档|消费额|实付|订单额|满额")
_MONEY_UNIT = re.compile(r"(?:万)?元")
_MONEY_INPUT = re.compile(r"(?<![\d.])([+-]?\d+(?:\.\d+)?)(万?)元")
_MONEY_POINT = re.compile(r"([<≤>≥=]?)(\d+(?:\.\d+)?)(万?)元(以上|以下|以内|及以上|及以下)?")
_MONEY_RANGE = re.compile(r"(\d+(?:\.\d+)?)(万元|元)?(?:至|到|[-~—–])(\d+(?:\.\d+)?)(万元|元)")
_CN_AMOUNT = re.compile(r"[零〇一二两三四五六七八九十百千]+(?=万?元)")
_AUDIENCE = re.compile(r"会员|用户|客户|员工|访客|游客|商户|商家|买家|卖家|企业|个人")


def _yuan(value: str, scale: str) -> Decimal:
    return Decimal(value) * (10000 if scale.startswith("万") else 1)


def _matches_amount(value: str, asked: Decimal) -> bool:
    """Never derive a new claim from a range. Only veto a mismatched row."""
    span = _MONEY_RANGE.fullmatch(value)
    if span:
        lo, lo_unit, hi, hi_unit = span.groups()
        return _yuan(lo, lo_unit or hi_unit) <= asked <= _yuan(hi, hi_unit)
    point = _MONEY_POINT.fullmatch(value)
    if not point:
        return False
    sign, amount, scale, suffix = point.groups()
    if sign and suffix:
        return False
    if suffix:
        sign = "≥" if suffix.endswith("以上") else "≤"
    target = _yuan(amount, scale)
    return {"": asked == target, "=": asked == target, "≤": asked <= target, "<": asked < target,
            "≥": asked >= target, ">": asked > target}[sign]


def _row_matches_question(
    columns: tuple[str, ...], values: tuple[str, ...], options: dict[str, set[str]], question: str,
) -> bool:
    """Use explicit question keys strictly as a veto, never as evidence.

    A matching amount in a *different* column does not qualify this row.
    The quoted outcome may itself be the subject of a yes/no question.
    """
    if not question:
        return True
    money = {_yuan(m[1], m[2]) for m in _MONEY_INPUT.finditer(question)}
    if any(_MONEY_COLUMN.search(column) for column in columns) and _AUDIENCE.search(question):
        # An isolated window can contain only one audience. Do not require
        # a contradictory sibling row to notice a customer mismatch.
        for value in values:
            if _AUDIENCE.search(value) and (value not in question or "非" + value in question):
                return False
    for column, value in zip(columns, values):
        if _INDEPENDENT_PERIOD.fullmatch(column) or (
            column == columns[-1] and not _KEY_COLUMN.search(column)
        ):
            continue
        if _MONEY_COLUMN.search(column) and (money or _MONEY_UNIT.search(question)):
            if len(money) != 1 or not _matches_amount(value, next(iter(money))):
                return False
            continue
        quantity = _QUANTITY.fullmatch(value)
        if quantity:
            amounts = {m[0] for m in _QUANTITY.finditer(question) if m[2] == quantity[2]}
            if amounts and value not in amounts:
                return False
            explicit = re.search(re.escape(column) + r"(?:为|是|:|=)?(\d+(?:\.\d+)?)", question)
            if explicit and quantity[1] != explicit[1]:
                return False
        else:
            named = {s for s in options[column] if s and s in question and (
                s not in {"普通", "标准", "一般", "默认"} or column + s in question
            )}
            if named and (value not in named or any(value != n and value in n for n in named)):
                return False
    return True


def _visible_facts(body: str, *, question: str = "") -> tuple[set[str], set[_TableRow]]:
    facts: set[str] = set()
    rows: set[_TableRow] = set()
    header: list[str] | None = None
    lines = body.splitlines()
    prose = [line for line in lines if "|" not in line]
    # Do not lend unqualified cell values to another region or audience
    # when the scope is declared immediately above the table.
    if any(
        _WITHDRAWN.search(line) or (
            _SCOPE_HEADER.search(line) and ("|" in body or line.rstrip().endswith(("：", ":")))
        )
        for line in prose
    ):
        return facts, rows
    for block in re.split(r"^.*\|.*$", body, flags=re.MULTILINE):
        facts.update(_prose_facts(block))
    pending: list[tuple[list[str], list[str]]] = []
    for i, line in enumerate(lines):
        if "|" not in line:
            header = None
        elif _TABLE_SEP_RE.fullmatch(line):
            continue
        elif i + 1 < len(lines) and _TABLE_SEP_RE.fullmatch(lines[i + 1]):
            header = _parse_markdown_row_cells(line)
        elif header is not None:
            cells = _parse_markdown_row_cells(line)
            if len(cells) == len(header) >= 2 and all(cells):
                pending.append((header, cells))
    subjects = Counter(_canonical(cells[0]) for _, cells in pending)
    # Repeated headers with different order may denote distinct tables.
    # Candidate values in one layout do not select a row in another.
    layouts: dict[tuple[str, ...], dict[str, set[str]]] = {}
    for header, cells in pending:
        options = layouts.setdefault(tuple(map(_canonical, header)), {})
        for col, value in zip(header, cells):
            options.setdefault(_canonical(col), set()).add(_canonical(value))
    for header, cells in pending:
        columns = tuple(map(_canonical, header))
        values = tuple(map(_canonical, cells))
        if not _row_matches_question(columns, values, layouts[columns], question):
            continue
        if (
            len(set(columns)) == len(columns) and all(columns) and all(values)
            and not any(_INVALID_WINDOW.search(c) for c in (*header, *cells))
            and not any(_WITHDRAWN.search(cell) for cell in cells)
        ):
            rows.add((columns, values))
        facts.update(_table_facts(header, cells, unique_subject=subjects[values[0]] == 1))
    return facts, rows


def claim_conflicts_with_source(claim: str, source: str) -> bool:
    """Legacy conflict check retained for callers asking only about hard contradictions."""
    claim = _canonical(claim)
    source = _canonical(source)
    tokens = r"\d+(?:\.\d+)?(?:万元|亿元|个月|分钟|小时|%|元|块|天|日|月|年|秒|次|倍|条|项|个)"
    if set(re.findall(tokens, claim)) - set(re.findall(tokens, source)):
        return True
    if set(_VERSION.findall(claim)) - set(_VERSION.findall(source)):
        return True
    for stem in ("支持", "允许", "可以", "包含", "适用", "享受", "提供", "生效", "计入"):
        if stem in claim and stem in source:
            pattern = rf"(?:不|未|无|没|非|禁止|不得|不可|不能){stem}"
            if bool(re.search(pattern, claim)) != bool(re.search(pattern, source)):
                return True
    return False


@dataclass(frozen=True)
class CitationValidationResult:
    text: str
    invalid_indices: tuple[int, ...] = ()
    unsupported_indices: tuple[int, ...] = ()
    had_reference: bool = False
    verified_indices: tuple[int, ...] = ()
    rejected: bool = False

    @property
    def flagged(self) -> bool:
        return self.rejected or bool(self.invalid_indices or self.unsupported_indices)


@dataclass(frozen=True)
class _Source:
    header: str
    body: str
    facts: set[str]
    rows: set[_TableRow]
    labels: set[str]
    doc: str
    version: str

    def fact_for(self, claim: str) -> str:
        if claim in self.facts:
            return claim
        head, sep, rest = claim.partition(":")
        if sep and head and head in self.labels and rest in self.facts:
            return rest
        return ""


def _sources(
    citations: Sequence[CitationRecord], source_texts: Sequence[str],
    *, question: str = "",
) -> dict[int, _Source]:
    result: dict[int, _Source] = {}
    if len(citations) != len(source_texts):
        return result
    question = _CN_AMOUNT.sub(lambda m: _day_number(m[0]), _canonical(question))
    for citation, window in zip(citations, source_texts):
        index = citation.citation_index
        if index in result or index <= 0:
            return {}
        prefix = f"[#{index}] "
        if window.startswith(prefix):
            header, _, body = window[len(prefix):].partition("\n")
        else:
            header, body = "", window
        labels: set[str] = set()
        if header == _format_citation_header(citation)[len(prefix):] and not _INVALID_WINDOW.search(header):
            doc = citation.doc_name
            version = citation.version
            heading = citation.heading_path
            title = f"{doc} ({version})"
            labels.update(_canonical(label) for label in (
                doc, version, title, header,
                f"{title} › {heading.split('›')[-1]}",
            ) if label)
        if _WITHDRAWN.search(citation.heading_path) or _SCOPE_HEADER.search(citation.heading_path):
            continue
        facts, rows = _visible_facts(body, question=question)
        result[index] = _Source(
            header, body, facts, rows, labels,
            _VERSION.sub("", citation.doc_name) if labels else "", citation.version if labels else "",
        )
    return result


def mock_quoted_answer(citations: Sequence[CitationRecord], windows: Sequence[str]) -> str:
    """Simulate a cited verbatim sentence. The normal guard checks this text too."""
    for index, source in _sources(citations, windows).items():
        for sentence in _SENTENCE_END.split(source.body):
            if _canonical(sentence) in source.facts and not _INVALID_WINDOW.search(source.header):
                return f"{source.header}：{sentence.strip()} [#{index}]。"
    return CITATION_UNVERIFIED_NOTE


def _supported_indices(claim: str, sources: dict[int, _Source]) -> set[int]:
    """Every atomic fact must match a source, and every cited source must contribute."""
    matched = {i for i, source in sources.items() if source.fact_for(claim)}
    if matched or len(sources) < 2:
        return matched
    atoms = _CLAIM_SPLIT.split(claim)
    if len(atoms) < 2 or any(not atom for atom in atoms):
        return set()
    for atom in atoms:
        own = {i for i, source in sources.items() if source.fact_for(atom)}
        if not own:
            return set()
        matched.update(own)
    return matched


_CN_DAY_COUNT = re.compile(r"[零〇一二两三四五六七八九十百千]{1,12}(?=(?:个)?(?:工作|自然|日历)?[日天])")
_DATE_PART = r"(?:\d{1,2}|[零〇一二两三四五六七八九十]{1,3})"
_CALENDAR_DATE = re.compile(
    rf"(?<!\d)(\d{{4}}|[零〇一二三四五六七八九]{{4}})年({_DATE_PART})月({_DATE_PART})日"
    r"|(?<!\d)(\d{4})-(\d{2})-(\d{2})(?!\d)"
)


def _day_number(digits: str) -> str:
    """Read short Chinese counts without changing subjects or document names."""
    digits = digits.replace("两", "二")
    if not re.search(r"[十百千]", digits):
        return "".join(str(int(unicodedata.numeric(c))) for c in digits)
    total = digit = 0
    for char in digits:
        value = int(unicodedata.numeric(char))
        if value < 10:
            digit = value
        else:
            total += (digit or 1) * value
            digit = 0
    return str(total + digit)


def _calendar_date(match: re.Match[str]) -> str:
    year, month, day = (int(_day_number(part)) for part in match.groups() if part)
    return f"{year}年{month}月{day}日"


_ACTION_WORD = (
    r"(?:调整|变更|更改|修改|更新|修订|变|改|调|设定|设|定|延长|延|缩短|放宽|收紧|提高|降低|上调|下调|"
    r"增加?|减少?|上升|下降|提升|升|降|涨|缩|扩展|扩大|缩减|减小|压缩|放宽)"
)
_CHANGE_VERB = re.compile(
    r"(?:(?:现已|已经|目前已|已|现|目前|最新|现在|统一|正式|全部|重新|被){0,4}"
    rf"(?:{_ACTION_WORD}(?:为|至|到|成)|为|是)|(?<!不)等于|:)(?=[≤≥<>]?\d)"
)
_EARLIER_VALUE = re.compile(
    r"(?:由|从)(?:原来(?:的)?|原先(?:的)?|原)?\d+(?:\.\d+)?(?:个)?(?:工作日|自然日|日历日|日|天|小时|分钟|元|%)"
    rf"(?={_ACTION_WORD})"
)
_OUTCOME_NAME = re.compile(
    r"(?:期限|时限|时长|上限|下限|费用|手续费|费率|有效期|截止日期|生效日期|数量|次数|最大值|最小值)(?=[≤≥<>=+\-]?\d)"
)


def _metric_text(fact: str) -> str:
    """Normalise notation only for conflict detection, never for proving a claim."""
    fact = _VERSION.sub("", fact)
    fact = re.sub(r"(?<=\w)的(?=[\u4e00-\u9fff])", "", fact)
    fact = _CALENDAR_DATE.sub(_calendar_date, fact)
    fact = re.sub(r"\((工作日|自然日|日历日|天|日)\):?(\d+)", r"\2\1", fact)
    fact = _CN_DAY_COUNT.sub(lambda m: _day_number(m[0]), fact)
    fact = _EARLIER_VALUE.sub("", fact)
    fact = _CHANGE_VERB.sub("", fact)
    return re.sub(r"(?<=\d)(?:个)?(?:自然|日历)?[日天](?![期历])", "天", fact)


def _metric(fact: str) -> str:
    """Group comparable claims without treating a workday as a calendar day."""
    fact = re.sub(r"不(?=支持|允许|提供|适用|生效)", "", _metric_text(fact))
    fact = re.sub(r"(?<=\d)(?:个)?工作日", "天", fact)
    # Keep numeric identity and antecedent conditions (e.g. product 1 vs
    # product 2 or two different order amounts) intact when a later named
    # outcome is the measure under comparison.
    start = max((m.end() for m in _OUTCOME_NAME.finditer(fact)), default=0)
    return fact[:start] + _VALUE_RE.sub("#", fact[start:])


def _conflicts(sources: dict[int, _Source]) -> dict[tuple[int, str], set[tuple[int, str]]]:
    groups: dict[tuple[str, str], list[tuple[int, str]]] = {}
    for i, source in sources.items():
        if not source.doc or not source.version:
            continue
        for fact in source.facts:
            groups.setdefault((source.doc, _metric(fact)), []).append((i, fact))
    conflicts: dict[tuple[int, str], set[tuple[int, str]]] = {}
    for entries in groups.values():
        for idx, fact in entries:
            distinct = {
                (other, value) for other, value in entries
                if sources[other].version != sources[idx].version and _metric_text(value) != _metric_text(fact)
            }
            if distinct:
                conflicts[idx, fact] = distinct
    return conflicts


class CheckedFactStream:
    """The only publisher of historical claims, shared by deltas and final output."""

    def __init__(
        self, citations: Sequence[CitationRecord], source_texts: Sequence[str], *, question: str = "",
    ):
        self._sources = _sources(citations, source_texts, question=question)
        self._conflicts = _conflicts(self._sources)
        self._held: tuple[int, str, str] | None = None
        self._table: tuple[str, ...] = ()
        self._heading = ""
        self._separator = ""
        self._units = FactUnits()
        self._verified: dict[int, None] = {}
        self._unsupported: set[int] = set()
        self._invalid: set[int] = set()
        self._rejected = False
        self._had_reference = False
        self._parts: list[str] = []

    def _table_unit(self, unit: str, refs: list[int]) -> str:
        """Hold an output header until a cited row verifies its column order."""
        raw = _CITATION_REF_RE.sub("", unit).strip().rstrip("。").strip()
        cells = tuple(map(_canonical, _parse_markdown_row_cells(raw)))
        if not refs and not self._table and not _TABLE_SEP_RE.fullmatch(raw):
            self._table, self._heading = cells, unit
            return ""
        if (
            not refs and _TABLE_SEP_RE.fullmatch(raw) and self._heading and not self._separator
            and len(cells) == len(self._table)
        ):
            self._separator = unit
            return ""
        index = refs[0] if len(refs) == 1 else 0
        source = self._sources.get(index)
        if (
            source and self._separator and (self._table, cells) in source.rows
            and not any(i == index for i, _ in self._conflicts)
            and re.search(rf"(?:\|\s*\[#{index}\]|\[#{index}\]\s*\|)[。\s]*$", unit)
        ):
            prefix = self._heading + self._separator if self._heading else ""
            self._heading = ""
            self._verified[index] = None
            return prefix + unit
        self._rejected = True
        self._table, self._heading, self._separator = (), "", ""
        return CITATION_UNVERIFIED_NOTE

    def _check(self, unit: str | None) -> str:
        if unit is None:
            self._table, self._heading, self._separator = (), "", ""
            self._rejected = True
            return CITATION_UNVERIFIED_NOTE
        refs = find_citation_indices(unit)
        indices = set(refs)
        self._had_reference |= bool(refs)
        if unit.lstrip().startswith("|"):
            return self._table_unit(unit, refs)
        self._table, self._heading, self._separator = (), "", ""
        raw_claim = strip_attribution(_CITATION_REF_RE.sub("", unit).strip().rstrip("。；;!！"))
        claim = _PREFIX.sub("", _canonical(raw_claim)).strip("|")
        if not indices and claim == _canonical(CONFLICT_NOTE):
            return unit
        invalid = indices - self._sources.keys()
        self._invalid.update(invalid)
        selected = {i: self._sources[i] for i in refs if i not in invalid}
        matches = list(_CITATION_REF_RE.finditer(unit))
        # Multiple inline citations bind their own clauses. In contrast, a
        # trailing group [#1][#2] describes the entire preceding synthesis.
        inline = any(unit[m.end():n.start()].strip() for m, n in zip(matches, matches[1:]))
        if inline:
            matched: set[int] = set()
            start = 0
            for marker in matches:
                atom = _canonical(unit[start:marker.start()]).lstrip(",")
                index = int(marker.group(1))
                if index not in selected or not selected[index].fact_for(atom):
                    matched = set()
                    break
                matched.add(index)
                start = marker.end()
        else:
            matched = _supported_indices(claim, selected)
        if matches and unit[matches[-1].end():].strip("。；;!！ \t\r\n"):
            matched = set()
        self._unsupported.update(selected.keys() - matched)
        if not indices or invalid or matched != indices or any(
            marker != str(int(marker)) for marker in _CITATION_REF_RE.findall(unit)
        ):
            self._rejected = True
            trailing = len(unit) - len(unit.rstrip("\n"))
            return "\n" * (unit.count("\n") - trailing) + CITATION_UNVERIFIED_NOTE + "\n" * trailing
        if self._conflicts:
            bound = {(i, source.fact_for(claim)) for i, source in selected.items()}
            if self._held:
                previous, fact, text = self._held
                if bound & self._conflicts[previous, fact] and len(bound) == 1:
                    self._held = None
                    self._verified.update(dict.fromkeys([previous, *refs]))
                    return f"{text}{unit}{CONFLICT_NOTE}。"
            if len(bound) == 1 and next(iter(bound)) in self._conflicts:
                index, fact = next(iter(bound))
                self._held = (index, fact, unit)
                return ""
            if any(i in selected and fact in claim for i, fact in self._conflicts):
                self._rejected = True
                return CONFLICT_NOTE + "。" + CITATION_UNVERIFIED_NOTE
        self._verified.update(dict.fromkeys(refs))
        return unit

    def feed(self, text: str, *, final: bool = False) -> list[str]:
        out: list[str] = []
        for unit in chain(self._units.feed(text), self._units.finish() if final else ()):
            held = self._held
            checked = self._check(unit)
            if held and self._held:
                self._rejected = True
                out.append(CONFLICT_NOTE + "。" + CITATION_UNVERIFIED_NOTE)
                if held is self._held:
                    self._held = None
            if checked:
                out.append(checked)
        if final and self._held:
            self._held = None
            self._rejected = True
            out.append(CONFLICT_NOTE + "。" + CITATION_UNVERIFIED_NOTE)
        if final and self._heading:
            self._table, self._heading, self._separator = (), "", ""
            self._rejected = True
            out.append(CITATION_UNVERIFIED_NOTE)
        self._parts.extend(out)
        return out

    def result(self) -> CitationValidationResult:
        return CitationValidationResult(
            text="".join(self._parts), invalid_indices=tuple(sorted(self._invalid)),
            unsupported_indices=tuple(sorted(self._unsupported)),
            had_reference=self._had_reference, verified_indices=tuple(self._verified),
            rejected=self._rejected,
        )


def validate_citation_references(
    text: str, citations: Sequence[CitationRecord], *, source_texts: Sequence[str] | None = None,
) -> CitationValidationResult:
    """Recheck an entire answer with the same packet-independent production guard."""
    stream = CheckedFactStream(citations, source_texts or ())
    stream.feed(text, final=True)
    return stream.result()
