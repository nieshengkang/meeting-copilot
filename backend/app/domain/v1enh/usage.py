"""Local usage estimation, provider pricing table, and window bucketing (Contract 05 §1.4 & §3.4)."""

from __future__ import annotations

import math
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Literal

from app.storage.v1enh_repo import UsageRecord, UsageWriteSpec, V1EnhRepository

UsageKind = Literal["asr", "llm", "embedding"]
PricingBasis = Literal["provider_table", "generic", "mock"]
PricingUnit = Literal["hour", "1k_tokens", "mock"]
ProviderUsageRange = Literal["30d", "month", "all"]
DailyUsageRange = Literal["7d", "30d", "month"]

# Approved reference pricing table effective date (Decision 17 / OD-019 / CCR-006 §3.4).
# Re-verified against official pricing pages on 2026-12-11 (CCR-008); pay-as-you-go list prices,
# lowest tier where the provider uses volume tiers.
# Applies ONLY to newly recorded usage entries; historical records are never recalculated.
PRICING_UPDATED_AT = "2026-12-11"

# Generic fallback rates (CNY) for unrecognized providers/models; never reported externally.
# - ASR: ~0.0024 CNY / minute (0.144 CNY / hour)
# - LLM: ~0.002 CNY / 1K input tokens, ~0.006 CNY / 1K output tokens
# - Embedding: ~0.0005 CNY / 1K tokens
ASR_GENERIC_CNY_PER_HOUR = 0.144
ASR_CNY_PER_MS = ASR_GENERIC_CNY_PER_HOUR / 3_600_000.0
LLM_INPUT_CNY_PER_1K = 0.002
LLM_OUTPUT_CNY_PER_1K = 0.006
EMBEDDING_CNY_PER_1K = 0.0005

# Provider-specific reference rates (CNY, Decision 17 §2.2 & CCR-006 §3.4; sources in CCR-008).
# Volcengine 豆包语音：豆包流式语音识别模型 2.0 后付费 1 元/小时；1.0（大模型流式语音识别，历史模型价格）4.5 元/小时
VOLCENGINE_ASR_2_0_CNY_PER_HOUR = 1.00
VOLCENGINE_ASR_1_0_CNY_PER_HOUR = 4.50
# DashScope 实时 ASR（华北2 北京）：paraformer-realtime-v2 0.00024 元/秒；fun-asr-realtime 与 qwen3-asr-flash-realtime 0.00033 元/秒
DASHSCOPE_ASR_PARAFORMER_CNY_PER_HOUR = 0.864
DASHSCOPE_ASR_FUN_QWEN3_CNY_PER_HOUR = 1.188
# Tencent 实时语音识别后付费最低阶梯（0~299 小时/日）3.20 元/小时
TENCENT_ASR_CNY_PER_HOUR = 3.20
# DashScope qwen-plus（华北2 北京，输入 ≤128k，非思考）：输入 0.8 元/百万 tokens，输出 2 元/百万 tokens
DASHSCOPE_QWEN_PLUS_INPUT_CNY_PER_1K = 0.0008
DASHSCOPE_QWEN_PLUS_OUTPUT_CNY_PER_1K = 0.002
# DashScope text-embedding-v3 / v4：0.0005 元/千输入 tokens
DASHSCOPE_EMBEDDING_CNY_PER_1K = 0.0005

_VOLCENGINE_ALIASES = frozenset({"volcengine", "doubao", "bytedance"})
_DASHSCOPE_ALIASES = frozenset({"dashscope", "aliyun", "alibaba", "qwen"})
_TENCENT_ALIASES = frozenset({"tencent"})


@dataclass(frozen=True)
class UnitPriceRef:
    basis: PricingBasis
    label: str
    unit: PricingUnit
    cny_per_unit: float | None = None
    input_cny_per_1k: float | None = None
    output_cny_per_1k: float | None = None
    updated_at: str = PRICING_UPDATED_AT


def resolve_unit_price_ref(
    *,
    kind: UsageKind | str,
    provider: str = "",
    model: str = "",
    is_mock: bool = False,
) -> UnitPriceRef:
    """Resolve current reference unit pricing & basis for a (kind, provider, model, is_mock) tuple."""
    if is_mock:
        return UnitPriceRef(
            basis="mock",
            label="¥0.00（演示模式）",
            unit="mock",
            cny_per_unit=0.0,
            updated_at=PRICING_UPDATED_AT,
        )

    prov = provider.strip().lower()
    mod = model.strip().lower()

    if kind == "asr":
        if prov in _VOLCENGINE_ALIASES:
            # `bigmodel_*` engines map to 豆包流式语音识别 1.0（历史模型价格）; `seedasr_*` map to 2.0
            if mod.startswith("bigmodel"):
                return UnitPriceRef(
                    basis="provider_table",
                    label="¥4.50 / 小时",
                    unit="hour",
                    cny_per_unit=VOLCENGINE_ASR_1_0_CNY_PER_HOUR,
                    updated_at=PRICING_UPDATED_AT,
                )
            return UnitPriceRef(
                basis="provider_table",
                label="¥1.00 / 小时",
                unit="hour",
                cny_per_unit=VOLCENGINE_ASR_2_0_CNY_PER_HOUR,
                updated_at=PRICING_UPDATED_AT,
            )
        if prov in _DASHSCOPE_ALIASES:
            if mod.startswith("fun-asr") or mod.startswith("qwen3-asr"):
                return UnitPriceRef(
                    basis="provider_table",
                    label="¥1.188 / 小时",
                    unit="hour",
                    cny_per_unit=DASHSCOPE_ASR_FUN_QWEN3_CNY_PER_HOUR,
                    updated_at=PRICING_UPDATED_AT,
                )
            return UnitPriceRef(
                basis="provider_table",
                label="¥0.864 / 小时",
                unit="hour",
                cny_per_unit=DASHSCOPE_ASR_PARAFORMER_CNY_PER_HOUR,
                updated_at=PRICING_UPDATED_AT,
            )
        if prov in _TENCENT_ALIASES:
            return UnitPriceRef(
                basis="provider_table",
                label="¥3.20 / 小时",
                unit="hour",
                cny_per_unit=TENCENT_ASR_CNY_PER_HOUR,
                updated_at=PRICING_UPDATED_AT,
            )
        return UnitPriceRef(
            basis="generic",
            label="¥0.144 / 小时",
            unit="hour",
            cny_per_unit=ASR_GENERIC_CNY_PER_HOUR,
            updated_at=PRICING_UPDATED_AT,
        )

    if kind == "llm":
        if prov in _DASHSCOPE_ALIASES and mod.startswith("qwen-plus"):
            return UnitPriceRef(
                basis="provider_table",
                label="入 ¥0.0008 / 出 ¥0.002",
                unit="1k_tokens",
                input_cny_per_1k=DASHSCOPE_QWEN_PLUS_INPUT_CNY_PER_1K,
                output_cny_per_1k=DASHSCOPE_QWEN_PLUS_OUTPUT_CNY_PER_1K,
                updated_at=PRICING_UPDATED_AT,
            )
        return UnitPriceRef(
            basis="generic",
            label="入 ¥0.002 / 出 ¥0.006",
            unit="1k_tokens",
            input_cny_per_1k=LLM_INPUT_CNY_PER_1K,
            output_cny_per_1k=LLM_OUTPUT_CNY_PER_1K,
            updated_at=PRICING_UPDATED_AT,
        )

    if kind == "embedding":
        if prov in _DASHSCOPE_ALIASES and (
            mod.startswith("text-embedding-v3") or mod.startswith("text-embedding-v4")
        ):
            return UnitPriceRef(
                basis="provider_table",
                label="¥0.0005 / 千 tok",
                unit="1k_tokens",
                cny_per_unit=DASHSCOPE_EMBEDDING_CNY_PER_1K,
                updated_at=PRICING_UPDATED_AT,
            )
        return UnitPriceRef(
            basis="generic",
            label="¥0.0005 / 千 tok",
            unit="1k_tokens",
            cny_per_unit=EMBEDDING_CNY_PER_1K,
            updated_at=PRICING_UPDATED_AT,
        )

    return UnitPriceRef(
        basis="generic",
        label="通用参考价",
        unit="1k_tokens",
        cny_per_unit=0.0,
        updated_at=PRICING_UPDATED_AT,
    )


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
    provider: str = "",
    model: str = "",
) -> float:
    """Compute local estimated cost in CNY using approved provider reference pricing.

    Mock usage ALWAYS costs 0.0. When provider/model are omitted or unrecognized,
    falls back deterministically to the generic reference rates.
    """
    if is_mock:
        return 0.0

    ref = resolve_unit_price_ref(
        kind=kind,
        provider=provider,
        model=model,
        is_mock=False,
    )
    if kind == "asr":
        cny_per_hour = ref.cny_per_unit if ref.cny_per_unit is not None else ASR_GENERIC_CNY_PER_HOUR
        cost = (max(0, int(audio_ms)) / 3_600_000.0) * cny_per_hour
    elif kind == "llm":
        in_rate = ref.input_cny_per_1k if ref.input_cny_per_1k is not None else LLM_INPUT_CNY_PER_1K
        out_rate = ref.output_cny_per_1k if ref.output_cny_per_1k is not None else LLM_OUTPUT_CNY_PER_1K
        cost = (
            (max(0, int(input_tokens)) / 1000.0) * in_rate
            + (max(0, int(output_tokens)) / 1000.0) * out_rate
        )
    elif kind == "embedding":
        emb_rate = ref.cny_per_unit if ref.cny_per_unit is not None else EMBEDDING_CNY_PER_1K
        cost = (max(0, int(input_tokens)) / 1000.0) * emb_rate
    else:
        cost = 0.0
    return round(cost, 6)


def compute_usage_window(
    *,
    range_key: ProviderUsageRange | DailyUsageRange,
    tz_offset_minutes: int = 0,
    now_utc: datetime | None = None,
) -> tuple[str | None, str, list[str]]:
    """Compute UTC ISO bounds `[start_iso, end_iso)` and ordered local YYYY-MM-DD dates.

    - `7d`: 7 local calendar days inclusive ending today
    - `30d`: 30 local calendar days inclusive ending today
    - `month`: local calendar 1st of month through today inclusive
    - `all`: `start_iso = None`, `end_iso` = next local midnight in UTC, `local_dates = []`
    """
    current_utc = now_utc or datetime.now(timezone.utc)
    if current_utc.tzinfo is None:
        current_utc = current_utc.replace(tzinfo=timezone.utc)
    else:
        current_utc = current_utc.astimezone(timezone.utc)

    tz = timezone(timedelta(minutes=int(tz_offset_minutes)))
    today_local = current_utc.astimezone(tz).date()
    next_midnight_local = datetime(
        today_local.year,
        today_local.month,
        today_local.day,
        0,
        0,
        0,
        tzinfo=tz,
    ) + timedelta(days=1)
    end_iso = next_midnight_local.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    if range_key == "all":
        return None, end_iso, []

    if range_key == "7d":
        start_local = today_local - timedelta(days=6)
    elif range_key == "30d":
        start_local = today_local - timedelta(days=29)
    elif range_key == "month":
        start_local = today_local.replace(day=1)
    else:
        raise ValueError(f"Unsupported usage range: {range_key!r}")

    start_dt_local = datetime(
        start_local.year,
        start_local.month,
        start_local.day,
        0,
        0,
        0,
        tzinfo=tz,
    )
    start_iso = start_dt_local.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    local_dates: list[str] = []
    cursor = start_local
    while cursor <= today_local:
        local_dates.append(cursor.isoformat())
        cursor += timedelta(days=1)

    return start_iso, end_iso, local_dates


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
    created_at: str | None = None,
) -> UsageRecord:
    """Persist a single local usage record with deterministic provider-aware cost estimation."""
    cost = estimate_cost_cny(
        kind=kind,
        is_mock=is_mock,
        audio_ms=audio_ms,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        provider=provider,
        model=model,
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
        created_at=created_at,
    )


def compute_llm_usage_spec(
    *,
    run_id: str,
    meeting_id: str | None,
    provider: str,
    model: str,
    is_mock: bool,
    input_tokens: int,
    output_tokens: int,
    created_at: str | None = None,
) -> UsageWriteSpec:
    """Build a deterministic `UsageWriteSpec` (`id=usg_<run_id>`) for atomic single-tx billing."""
    cost = estimate_cost_cny(
        kind="llm",
        is_mock=is_mock,
        audio_ms=0,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        provider=provider,
        model=model,
    )
    return UsageWriteSpec(
        record_id=f"usg_{run_id}",
        meeting_id=meeting_id,
        kind="llm",
        provider=provider,
        model=model,
        is_mock=is_mock,
        audio_ms=0,
        input_tokens=max(0, int(input_tokens)),
        output_tokens=max(0, int(output_tokens)),
        estimated_cost_cny=0.0 if is_mock else cost,
        created_at=created_at,
    )
