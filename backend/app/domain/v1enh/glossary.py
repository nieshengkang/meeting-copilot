"""Glossary extraction (Mock deterministic rules + Cloud LLM) and active hotwords (Contract 05 §1.3)."""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from dataclasses import dataclass

from app.core.errors import AppError, ErrorCode
from app.providers.base import LLMProvider
from app.storage.kb_repo import SearchCandidateChunk

from .usage import estimate_tokens

MAX_ACTIVE_HOTWORDS = 100

# Pattern 1: Bold markdown definition, e.g. **滚动12个月**：每笔积分自获得起满12个月过期
_BOLD_DEF_RE = re.compile(
    r"\*\*([^\*\n]{2,24})\*\*\s*(?:[：:\-—–]+|\s*[（(])([^。\n）)]{3,120})"
)

# Pattern 2: Parenthetical definition, e.g. 滚动12个月（每笔积分自获得起满12个月过期）
_PAREN_DEF_RE = re.compile(
    r"([\u4e00-\u9fffA-Za-z0-9_]{2,20})\s*[（(]([^（）()\n]{4,120})[）)]"
)

# Pattern 3: Bullet/line colon definition, e.g. - 积分冻结期：退款审核期间积分不可使用
_COLON_DEF_RE = re.compile(
    r"(?:^|\n)\s*(?:[-*•\d.]+\s*)?([\u4e00-\u9fffA-Za-z0-9_]{2,18})\s*[：:]\s*([^\n。；;]{4,120})"
)

# Pattern 4: Domain acronyms (2-10 uppercase letters/digits)
_ACRONYM_RE = re.compile(r"\b([A-Z][A-Z0-9_]{1,9})\b")

# Common Chinese clause prefixes before parenthetical terms
_LEADING_VERB_PREFIX_RE = re.compile(
    r"^(?:系统|平台|本系统|业务|我们)?(?:支持|提供|包含|包括|新增|引入|使用|采用|启用|定义|简称|称为|即|为|针对|关于|以及|和|与|的)+"
)

_STOP_TERMS = frozenset(
    {
        "注意",
        "说明",
        "备注",
        "示例",
        "背景",
        "目标",
        "范围",
        "规则",
        "方案",
        "总结",
        "结论",
        "问题",
        "风险",
        "依赖",
        "版本",
        "时间",
        "名称",
        "类型",
        "状态",
        "描述",
        "默认",
        "其他",
        "目录",
        "概述",
        "简介",
        "引言",
        "附录",
        "正文",
        "章节",
        "会议",
        "需求",
        "评审",
        "需求评审",
        "会议需求评审",
        "讨论",
        "纪要",
        "文档",
        "http",
        "https",
        "json",
        "true",
        "false",
        "null",
    }
)

_HOTWORD_CONTROL_RE = re.compile(r"[,|&=\r\n\t]+")
_DOC_EXT_RE = re.compile(r"\.(?:docx|md|pdf|xlsx|xls|csv|txt)$", re.IGNORECASE)
_VERSION_NOISE_RE = re.compile(r"(?:[_\-\s]*[vV]\d+(?:\.\d+)*)$")
_PAGE_MARKER_RE = re.compile(r"[（(]?\s*第\s*\d+\s*[页章节部分]\s*[）)]?")
_SECTION_NUM_PREFIX_RE = re.compile(r"^\s*(?:[#*•\-]+\s*)?(?:\d+(?:\.\d+)*[、.\s]*|[一二三四五六七八九十]+[、.\s]+)")
_IDENTIFIER_TOKEN_RE = re.compile(r"\b[A-Za-z][A-Za-z0-9_\-]{1,23}\b")
_HEADING_SPLIT_RE = re.compile(r"[›>/\\|｜—–:：;；、，,（）()\[\]【】]+")


@dataclass(frozen=True)
class ExtractedTermCandidate:
    term: str
    definition: str
    source_chunk_id: str | None
    source_doc_id: str | None
    source_doc_name: str
    source_heading_path: str


def _is_valid_term(term: str) -> bool:
    cleaned = term.strip()
    if len(cleaned) < 2 or len(cleaned) > 32:
        return False
    if cleaned.lower() in _STOP_TERMS:
        return False
    if cleaned.isdigit():
        return False
    return True


def _clean_definition(raw: str) -> str:
    cleaned = raw.strip().strip("：:-—–（）() ")
    if len(cleaned) > 160:
        cleaned = cleaned[:157].rstrip() + "..."
    return cleaned


def extract_terms_rule_based(
    chunks: Sequence[SearchCandidateChunk],
    *,
    max_terms: int = 50,
) -> list[ExtractedTermCandidate]:
    """Deterministic Mock rule-based extractor using markdown bold, parentheses, colons & headings."""
    seen: set[str] = set()
    results: list[ExtractedTermCandidate] = []

    def _add(term: str, definition: str, chunk: SearchCandidateChunk) -> None:
        if len(results) >= max_terms:
            return
        t_clean = term.strip()
        if not _is_valid_term(t_clean):
            return
        key = t_clean.lower()
        if key in seen:
            return
        d_clean = _clean_definition(definition)
        if not d_clean:
            d_clean = f"出自《{chunk.doc_name}》{chunk.heading_path or '正文'}的业务术语"
        seen.add(key)
        results.append(
            ExtractedTermCandidate(
                term=t_clean,
                definition=d_clean,
                source_chunk_id=chunk.chunk_id,
                source_doc_id=chunk.doc_id,
                source_doc_name=chunk.doc_name,
                source_heading_path=chunk.heading_path,
            )
        )

    for chunk in chunks:
        text = chunk.content or ""
        # 1. Bold definitions
        for match in _BOLD_DEF_RE.finditer(text):
            _add(match.group(1), match.group(2), chunk)
        # 2. Parenthetical definitions
        for match in _PAREN_DEF_RE.finditer(text):
            raw_term = _LEADING_VERB_PREFIX_RE.sub("", match.group(1).strip()).strip()
            _add(raw_term or match.group(1), match.group(2), chunk)
        # 3. Bullet/colon definitions
        for match in _COLON_DEF_RE.finditer(text):
            _add(match.group(1), match.group(2), chunk)

    # 4. Fallback: heading leaf titles & domain acronyms if still few terms
    for chunk in chunks:
        if len(results) >= max_terms:
            break
        if chunk.heading_path:
            leaf = chunk.heading_path.split("›")[-1].strip()
            leaf = re.sub(r"^[\d.]+\s*", "", leaf).strip()
            if 2 <= len(leaf) <= 20:
                snippet = " ".join((chunk.content or "").split())[:90]
                _add(leaf, snippet, chunk)
        for match in _ACRONYM_RE.finditer(chunk.content or ""):
            acronym = match.group(1)
            if acronym.lower() not in _STOP_TERMS:
                snippet = " ".join((chunk.content or "").split())[:90]
                _add(acronym, f"文档中出现的业务缩写（{snippet}）", chunk)

    return results


async def extract_terms_with_llm(
    chunks: Sequence[SearchCandidateChunk],
    llm_provider: LLMProvider,
    *,
    timeout_ms: int = 20_000,
    max_terms: int = 50,
) -> tuple[list[ExtractedTermCandidate], int, int]:
    """Extract glossary terms using a cloud LLM, returning `(candidates, input_tokens, output_tokens)`."""
    if not chunks:
        return [], 0, 0

    chunk_map = {c.chunk_id: c for c in chunks}
    context_lines: list[str] = []
    char_budget = 6000
    used_chars = 0
    for c in chunks:
        piece = f"[{c.chunk_id}] 《{c.doc_name} › {c.heading_path}》\n{c.content[:500]}\n"
        if used_chars + len(piece) > char_budget and context_lines:
            break
        context_lines.append(piece)
        used_chars += len(piece)

    user_prompt = (
        "请从以下知识库文档片段中抽取关键业务术语、专有名词、规则名称或缩写，"
        "严格输出 JSON 数组，每个元素包含 term、definition、chunk_id 字段，"
        "不要编造文档中不存在的释义。\n\n"
        + "\n".join(context_lines)
    )
    messages = [
        {
            "role": "system",
            "content": "你是严谨的业务术语抽取助手，只返回合法 JSON 数组，不要输出多余说明。",
        },
        {"role": "user", "content": user_prompt},
    ]

    output_parts: list[str] = []
    async for delta in llm_provider.stream_chat(messages, timeout_ms=timeout_ms, temperature=0.1):
        output_parts.append(delta)
    raw_output = "".join(output_parts).strip()
    if not raw_output:
        raise AppError(
            code=ErrorCode.PROVIDER_UNREACHABLE,
            status_code=502,
            message="LLM glossary extraction returned an empty response",
            details={"stage": "glossary_extract", "reason": "empty_response"},
        )

    input_tokens = estimate_tokens(messages[0]["content"] + "\n" + user_prompt)
    output_tokens = estimate_tokens(raw_output)

    # Parse JSON array (tolerate markdown code fence)
    json_str = raw_output
    fence_match = re.search(r"```(?:json)?\s*([\s\S]*?)```", raw_output)
    if fence_match:
        json_str = fence_match.group(1).strip()
    start_idx = json_str.find("[")
    end_idx = json_str.rfind("]")
    if start_idx >= 0 and end_idx > start_idx:
        json_str = json_str[start_idx : end_idx + 1]

    try:
        data = json.loads(json_str)
    except (json.JSONDecodeError, TypeError, ValueError) as exc:
        raise AppError(
            code=ErrorCode.PROVIDER_UNREACHABLE,
            status_code=502,
            message="LLM glossary extraction returned a malformed JSON payload",
            details={"stage": "glossary_extract", "reason": "parse_error"},
        ) from exc
    if not isinstance(data, list):
        raise AppError(
            code=ErrorCode.PROVIDER_UNREACHABLE,
            status_code=502,
            message="LLM glossary extraction returned a non-array JSON payload",
            details={"stage": "glossary_extract", "reason": "parse_error"},
        )

    parsed_candidates: list[ExtractedTermCandidate] = []
    seen: set[str] = set()
    for entry in data:
        if not isinstance(entry, dict) or len(parsed_candidates) >= max_terms:
            continue
        t_val = str(entry.get("term", "")).strip()
        d_val = _clean_definition(str(entry.get("definition", "")))
        cid = str(entry.get("chunk_id", "")).strip() or None
        if not _is_valid_term(t_val) or t_val.lower() in seen:
            continue
        if cid is not None and cid not in chunk_map:
            # A source id that does not exist in the supplied chunks is not a valid source mark.
            continue
        src = chunk_map.get(cid) if cid else chunks[0]
        if src is None:
            continue
        seen.add(t_val.lower())
        parsed_candidates.append(
            ExtractedTermCandidate(
                term=t_val,
                definition=d_val or f"出自《{src.doc_name}》的业务术语",
                source_chunk_id=src.chunk_id,
                source_doc_id=src.doc_id,
                source_doc_name=src.doc_name,
                source_heading_path=src.heading_path,
            )
        )

    # No silent rule-based fallback on the real LLM path: the deterministic rule extractor is
    # a Mock-mode capability only (`extract_kb_terms` calls it when llm_provider.is_mock).
    return parsed_candidates, input_tokens, output_tokens


def build_active_hotwords(terms: Sequence[str], *, limit: int = MAX_ACTIVE_HOTWORDS) -> list[str]:
    """Deduplicate active term strings preserving order, capped at 100 for ASR hotword injection."""
    seen: set[str] = set()
    hotwords: list[str] = []
    cap = max(1, min(MAX_ACTIVE_HOTWORDS, int(limit)))
    for raw in terms:
        cleaned = _HOTWORD_CONTROL_RE.sub(" ", str(raw)).strip()
        cleaned = " ".join(cleaned.split())
        if not _is_valid_term(cleaned):
            continue
        key = cleaned.lower()
        if key in seen:
            continue
        seen.add(key)
        hotwords.append(cleaned)
        if len(hotwords) >= cap:
            break
    return hotwords


def _extract_clean_phrases_from_label(raw_label: str) -> list[str]:
    """Extract clean domain phrases and English identifiers from a title or heading path."""
    text = _PAGE_MARKER_RE.sub(" ", str(raw_label or "")).strip()
    if not text:
        return []
    out: list[str] = []
    for segment in _HEADING_SPLIT_RE.split(text):
        seg = _SECTION_NUM_PREFIX_RE.sub("", segment).strip(" _-#*•")
        if not seg:
            continue
        if _is_valid_term(seg):
            out.append(seg)
        # Strip trailing generic meeting suffixes like "会员积分V3评审" -> "会员积分V3"
        stripped_suffix = re.sub(r"(?:需求评审会?|评审会?|项目会?|周会|讨论会|设计文档|需求文档|说明书)$", "", seg).strip(" _-")
        if stripped_suffix and stripped_suffix != seg and _is_valid_term(stripped_suffix):
            out.append(stripped_suffix)
        for ident_match in _IDENTIFIER_TOKEN_RE.finditer(seg):
            token = ident_match.group(0).strip("_-")
            if re.fullmatch(r"[vV]\d+", token):
                continue
            if _is_valid_term(token):
                out.append(token)
    return out


def extract_metadata_hotword_candidates(
    *,
    meeting_title: str | None = None,
    doc_filenames: Sequence[str] = (),
    heading_paths: Sequence[str] = (),
) -> list[str]:
    """Extract hotword candidates strictly from meeting title, doc filenames, and heading paths.

    Privacy guarantee (CCR-005 / OD-013): NEVER accepts or inspects document body content.
    """
    candidates: list[str] = []
    if meeting_title and meeting_title.strip():
        candidates.extend(_extract_clean_phrases_from_label(meeting_title))

    for fname in doc_filenames:
        stem = _DOC_EXT_RE.sub("", str(fname or "").strip())
        stem_no_ver = _VERSION_NOISE_RE.sub("", stem).strip(" _-")
        for target in (stem_no_ver, stem):
            if target:
                candidates.extend(_extract_clean_phrases_from_label(target))

    for hpath in heading_paths:
        if hpath:
            candidates.extend(_extract_clean_phrases_from_label(hpath))

    return candidates
