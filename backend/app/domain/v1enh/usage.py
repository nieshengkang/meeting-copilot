"""Local usage estimation and cost calculation (Contract 05 §1.4 & §3.4)."""

from __future__ import annotations

import math
import uuid
from typing import Literal

from app.storage.v1enh_repo import UsageRecord, V1EnhRepository

UsageKind = Literal["asr", "llm", "embedding"]

# Local reference rates (CNY) for non-mock cloud estimation; never reported externally.
# - ASR: ~0.0024 CNY / minute (0.144 CNY / hour)
# - LLM: ~0.002 CNY / 1K input tokens, ~0.006 CNY / 1K output tokens
# - Embedding: ~0.0005 CNY / 1K tokens
ASR_CNY_PER_MS = 0.0024 / 60_000.0
LLM_INPUT_CNY_PER_1K = 0.002
LLM_OUTPUT_CNY_PER_1K = 0.006
EMBEDDING_CNY_PER_1K = 0.0005


def estimate_tokens(text: str) -> int:
    """Estimate token count for mixed Chinese/English text deterministically."""
    cleaned = text.strip()
    if not cleaned:
        return 0
    cjk_count = sum(1 for ch in cleaned if "\u4e00" <= ch <= "\u9fff")
    other_count = len(cleaned) - cjk_count
    # Rough heuristic: ~1 token per 1.5 CJK chars, ~1 token per 4 ASCII/Latin chars
    est = math.ceil(cjk_count / 1.5 + other_count / 4.0)
    return max(1, int(est))


def estimate_cost_cny(
    *,
    kind: UsageKind,
    is_mock: bool,
    audio_ms: int = 0,
    input_tokens: int = 0,
    output_tokens: int = 0,
) -> float:
    """Compute local estimated cost in CNY. Mock usage ALWAYS costs 0.0."""
    if is_mock:
        return 0.0
    if kind == "asr":
        cost = max(0, int(audio_ms)) * ASR_CNY_PER_MS
    elif kind == "llm":
        cost = (
            (max(0, int(input_tokens)) / 1000.0) * LLM_INPUT_CNY_PER_1K
            + (max(0, int(output_tokens)) / 1000.0) * LLM_OUTPUT_CNY_PER_1K
        )
    elif kind == "embedding":
        cost = (max(0, int(input_tokens)) / 1000.0) * EMBEDDING_CNY_PER_1K
    else:
        cost = 0.0
    return round(cost, 6)


def record_usage_entry(
    repo: V1EnhRepository,
    *,
    meeting_id: str | None,
    kind: UsageKind,
    provider: str,
    model: str,
    is_mock: bool,
    audio_ms: int = 0,
    input_tokens: int = 0,
    output_tokens: int = 0,
) -> UsageRecord:
    """Persist a single local usage record with deterministic cost estimation."""
    cost = estimate_cost_cny(
        kind=kind,
        is_mock=is_mock,
        audio_ms=audio_ms,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
    )
    return repo.record_usage(
        record_id=f"usg_{uuid.uuid4().hex[:12]}",
        meeting_id=meeting_id,
        kind=kind,
        provider=provider,
        model=model,
        is_mock=is_mock,
        audio_ms=audio_ms,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        estimated_cost_cny=cost,
    )
