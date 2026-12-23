#!/usr/bin/env python3
"""Real LLM streaming latency (TTFT P50/P90) & marker-compliance evaluator (M17-QA-003 AC-2).

Reads credentials strictly from environment variables (never prints or writes keys, never falls
back to Mock):
  - MC_EVAL_LLM_BASE_URL   (OpenAI-compatible `/v1` base URL)
  - MC_EVAL_LLM_MODEL      (model name, e.g. qwen-plus)
  - MC_EVAL_LLM_API_KEY    (API key)

Exit codes:
  0: evaluation completed
  1: runtime failure
  2: missing required environment variables (fail-closed)
"""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import os
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = REPO_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.network import NetworkPolicy
from app.domain.explain.explainer import (
    IncrementalSectionSplitter,
    _build_explain_messages,
)
from app.providers.openai_compat import OpenAICompatLLMProvider
from app.storage.explain_repo import CitationRecord

PRD_G1_TTFT_TARGET_MS = 5000.0

SYNTHETIC_SEGMENTS: tuple[tuple[str, str, list[CitationRecord]], ...] = (
    (
        "产品确认积分有效期从12个月改成24个月，老积分也要兼容。",
        "他人 1",
        [
            CitationRecord(
                citation_index=1,
                chunk_id="chunk_syn_1",
                doc_id="doc_syn_1",
                kb_id="kb_syn_1",
                doc_name="积分体系-PRD-V2.0.md",
                version="V2.0",
                heading_path="积分体系 › 2. 有效期规则",
                snippet="V2.0 起新发放积分有效期为 24 个月；V1.0 存量积分维持原到期日。",
                score=0.92,
            )
        ],
    ),
    (
        "退款之后如果积分快过期了，按原到期时间退还是重新算？",
        "我",
        [],
    ),
    (
        "研发说结算表会加 orig_expire_at 字段防止刷单延期。",
        "他人 2",
        [],
    ),
    (
        "下周一评审灰度名单，本周五前先把跨版本回归用例补齐。",
        "我",
        [],
    ),
    (
        "大家有没有确认扫码支付失败时的自动重试上限和告警阈值？",
        "他人 1",
        [],
    ),
)

OFF_FORMAT_MESSAGES: list[dict[str, str]] = [
    {
        "role": "system",
        "content": (
            "不要使用任何 <SECTION:...> 尖括号标记，直接用两句普通中文自然段总结下面的发言。"
        ),
    },
    {
        "role": "user",
        "content": "我们决定把导出文件上限保持在 50 MB，下周再看是否要支持分卷导出。",
    },
]


def _percentile(values: list[float], pct: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    rank = max(0, min(len(ordered) - 1, math.ceil((pct / 100.0) * len(ordered)) - 1))
    return round(ordered[rank], 1)


def _require_env() -> tuple[str, str, str]:
    base_url = os.environ.get("MC_EVAL_LLM_BASE_URL", "").strip()
    model = os.environ.get("MC_EVAL_LLM_MODEL", "").strip()
    api_key = os.environ.get("MC_EVAL_LLM_API_KEY", "").strip()
    missing = [
        name
        for name, val in (
            ("MC_EVAL_LLM_BASE_URL", base_url),
            ("MC_EVAL_LLM_MODEL", model),
            ("MC_EVAL_LLM_API_KEY", api_key),
        )
        if not val
    ]
    if missing:
        print(
            f"[ERROR] Missing required env var(s): {', '.join(missing)}. "
            "Refusing to fall back to Mock.",
            file=sys.stderr,
        )
        raise SystemExit(2)
    return base_url, model, api_key


async def _run_one(
    provider: OpenAICompatLLMProvider,
    messages: list[dict[str, str]],
    *,
    timeout_ms: int,
    label: str,
) -> dict[str, Any]:
    splitter = IncrementalSectionSplitter()
    start = time.perf_counter()
    first_raw_ms: float | None = None
    first_section_ms: float | None = None
    raw_chars = 0
    section_deltas = 0
    error_info: str | None = None

    try:
        async for chunk in provider.stream_chat(messages, timeout_ms=timeout_ms):
            now_ms = (time.perf_counter() - start) * 1000.0
            if chunk:
                raw_chars += len(chunk)
                if first_raw_ms is None:
                    first_raw_ms = round(now_ms, 1)
                emitted = splitter.feed(chunk)
                if emitted:
                    section_deltas += len(emitted)
                    if first_section_ms is None:
                        first_section_ms = round(now_ms, 1)
        tail = splitter.finish()
        if tail:
            section_deltas += len(tail)
            if first_section_ms is None:
                first_section_ms = round((time.perf_counter() - start) * 1000.0, 1)
    except Exception as exc:  # noqa: BLE001
        error_info = f"{type(exc).__name__}: {getattr(exc, 'code', '')}"

    total_ms = round((time.perf_counter() - start) * 1000.0, 1)
    return {
        "label": label,
        "ok": error_info is None,
        "error": error_info,
        "splitter_mode": splitter.mode,
        "sections_seen": sorted(splitter.sections.keys()),
        "ttft_raw_ms": first_raw_ms,
        "ttft_section_ms": first_section_ms,
        "total_ms": total_ms,
        "raw_chars": raw_chars,
        "section_delta_count": section_deltas,
    }


async def _main_async(args: argparse.Namespace) -> int:
    base_url, model, api_key = _require_env()
    policy = NetworkPolicy(
        mode="auto",
        no_proxy=("localhost", "127.0.0.1"),
        secret_values_provider=lambda: (api_key,),
    )
    provider = OpenAICompatLLMProvider(
        provider="openai_compat",
        base_url=base_url,
        model=model,
        api_key=api_key,
        network_policy=policy,
    )

    normal_results: list[dict[str, Any]] = []
    count = max(1, min(args.samples, len(SYNTHETIC_SEGMENTS)))
    for idx in range(count):
        text, speaker, citations = SYNTHETIC_SEGMENTS[idx]
        messages = _build_explain_messages(
            raw_text=text,
            speaker_name=speaker,
            meeting_title="合成验收会议",
            rolling_context="",
            citations=citations,
            kb_empty=not citations,
            verbosity="normal",
        )
        res = await _run_one(
            provider,
            messages,
            timeout_ms=args.timeout_ms,
            label=f"normal_{idx + 1}",
        )
        normal_results.append(res)

    off_format_result = await _run_one(
        provider,
        OFF_FORMAT_MESSAGES,
        timeout_ms=args.timeout_ms,
        label="off_format_guard",
    )

    raw_ttfts = [r["ttft_raw_ms"] for r in normal_results if r["ok"] and r["ttft_raw_ms"] is not None]
    sec_ttfts = [
        r["ttft_section_ms"]
        for r in normal_results
        if r["ok"] and r["ttft_section_ms"] is not None
    ]
    marked_ok = sum(1 for r in normal_results if r["ok"] and r["splitter_mode"] == "marked")
    p90_sec = _percentile(sec_ttfts, 90)
    today = datetime.now().strftime("%Y-%m-%d")
    report = {
        "evaluated_at": datetime.now().isoformat(timespec="seconds"),
        "model": model,
        "base_url_host": base_url.split("/")[2] if "://" in base_url else "",
        "prd_g1_target_ms": PRD_G1_TTFT_TARGET_MS,
        "summary": {
            "normal_samples": len(normal_results),
            "succeeded": sum(1 for r in normal_results if r["ok"]),
            "marker_compliant": marked_ok,
            "marker_compliance_rate": round(marked_ok / len(normal_results), 3),
            "ttft_raw_p50_ms": _percentile(raw_ttfts, 50),
            "ttft_raw_p90_ms": _percentile(raw_ttfts, 90),
            "ttft_section_p50_ms": _percentile(sec_ttfts, 50),
            "ttft_section_p90_ms": p90_sec,
            "g1_p90_within_5s": (p90_sec <= PRD_G1_TTFT_TARGET_MS) if p90_sec is not None else False,
            "off_format_fallback_safe": (
                off_format_result["ok"] and off_format_result["splitter_mode"] != "marked"
            ),
        },
        "normal_results": normal_results,
        "off_format_result": off_format_result,
    }

    out_path = (
        Path(args.out).resolve()
        if args.out
        else REPO_ROOT / "planning" / "progress" / today / "v1.10.0-real-acceptance" / "llm_latency_report.json"
    )
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    print(f"[INFO] Wrote report: {out_path}")
    return 0 if report["summary"]["succeeded"] > 0 else 1


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--samples", type=int, default=5, help="Number of synthetic segments (1-5).")
    parser.add_argument("--timeout-ms", type=int, default=20000, help="Per-request stream timeout in ms.")
    parser.add_argument("--out", type=str, default=None, help="Optional JSON report path.")
    args = parser.parse_args()
    return asyncio.run(_main_async(args))


if __name__ == "__main__":
    raise SystemExit(main())
