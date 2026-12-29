"""Wave 28 Batch IV independent gate runner (M28-QA-002).

Usage:
    python -X utf8 e2e/w28_gate.py --manifest <manifest.json> --all \
        [--smoke-report <smoke.json>] [--prepare-report <prepare.json>] \
        [--report <results.json>]

Runs and captures raw structured evidence (never conflating synthetic/replay with real):
- W28-13-01: 6 topics x 1000 transcript finals (100 duplicates + 50 corrections), warmup + 3 rounds
             against `frontend/src/agent/watchReducer.ts` via esbuild+Node (`p95 <= 500 ms`).
- W28-13-02: Backend explain backpressure A/B (2 concurrent explain streams + 3- & 4-segment backlog),
             verifying max 2 streams, merge-explain strictly for >3 segments with「合并解释」, and
             first-frame p95 increase <= 10%.
- W28-13-03: 10x interleaved cold-start & onedir size-delta summary from `--smoke-report`.
- W28-13-04: 24-record responsive/accessibility matrix audit (`evidence_mode: synthetic_dom_audit`).
- W28-13-05: Fault-injection summary (timeout, stale drop, disconnect incomplete, restart invalidates,
             stop unblocked).
- W28-13-06: Default-off, relay-off, architecture gate, fixture mutations, and ordinary bundle scan.
"""

from __future__ import annotations

import argparse
import json
import math
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
FRONTEND_DIR = REPO_ROOT / "frontend"
BACKEND_DIR = REPO_ROOT / "backend"


def _percentile(samples: list[float], pct: float) -> float:
    if not samples:
        return 0.0
    ordered = sorted(samples)
    idx = min(len(ordered) - 1, max(0, math.ceil((pct / 100.0) * len(ordered)) - 1))
    return round(ordered[idx], 4)


def _run_watch_perf() -> dict[str, Any]:
    """Bundle `watchReducer.ts` via esbuild and benchmark 6 topics x 1000 finals (warmup + 3 rounds)."""
    js_runner = r"""
import { performance } from 'node:perf_hooks';
import { createInitialWatchReducerState, reduceWatch, listWatchEntries } from './reducer_bundle.mjs';

const topics = Array.from({ length: 6 }, (_, i) => ({
  topicId: `T${i + 1}`,
  question: `议题 ${i + 1}：是否明确结论与时限？`,
  sourceKind: 'prepared',
}));

function buildStream() {
  const events = [];
  for (let i = 0; i < 850; i += 1) {
    events.push({
      type: 'utterance_final',
      meeting_id: 'mtg_perf',
      channel: i % 5 === 0 ? 'mic' : 'loopback',
      utterance_id: `u_${i}`,
      speaker_id: i % 5 === 0 ? 's_me' : `s_${i % 3}`,
      speaker_name: i % 5 === 0 ? '我' : `发言人${i % 3}`,
      start_ms: 1000 + i * 500,
      end_ms: 1400 + i * 500,
      text: i % 17 === 0 ? '秒杀订单付款时限是否改为 15 分钟？' : `一般讨论内容 ${i}，记录进度。`,
      is_mock: false,
      source_mode: 'live',
    });
  }
  // 100 duplicates
  for (let i = 0; i < 100; i += 1) {
    events.push({ ...events[i * 5] });
  }
  // 50 speaker corrections
  for (let i = 0; i < 50; i += 1) {
    events.push({
      type: 'speaker_updated',
      meeting_id: 'mtg_perf',
      channel: events[i * 2].channel,
      utterance_id: events[i * 2].utterance_id,
      speaker_id: `s_corr_${i}`,
      speaker_name: `更正人${i}`,
    });
  }
  return events;
}

const stream = buildStream();
function runRound() {
  let state = createInitialWatchReducerState({ meetingId: 'mtg_perf', topics, includeSelf: true });
  const samples = [];
  for (const ev of stream) {
    const t0 = performance.now();
    state = reduceWatch(state, ev);
    samples.push(Number((performance.now() - t0).toFixed(4)));
  }
  const sorted = [...samples].sort((a, b) => a - b);
  const p50 = sorted[Math.min(sorted.length - 1, Math.ceil(0.5 * sorted.length) - 1)];
  const p95 = sorted[Math.min(sorted.length - 1, Math.ceil(0.95 * sorted.length) - 1)];
  const entries = listWatchEntries(state);
  const correctedOk = entries.filter((e) => e.speaker_id.startsWith('s_corr_')).length === 50;
  let dupRefs = 0;
  for (const t of topics) {
    const refs = state.projections[t.topicId]?.refs ?? [];
    const seen = new Set();
    for (const r of refs) {
      const k = `${r.channel}:${r.utterance_id}:${r.from16}:${r.to16}`;
      if (seen.has(k)) dupRefs += 1;
      seen.add(k);
    }
  }
  return {
    denominator: samples.length,
    unique_entries: entries.length,
    dup_refs: dupRefs,
    missed_corrections: correctedOk ? 0 : 50 - entries.filter((e) => e.speaker_id.startsWith('s_corr_')).length,
    p50_ms: p50,
    p95_ms: p95,
    samples_ms: samples,
  };
}

// Warmup
runRound();
const rounds = [runRound(), runRound(), runRound()];
console.log(JSON.stringify({ rounds }));
"""
    with tempfile.TemporaryDirectory(prefix="w28-perf-") as td:
        td_path = Path(td)
        bundle_path = td_path / "reducer_bundle.mjs"
        runner_path = td_path / "runner.mjs"
        runner_path.write_text(js_runner, encoding="utf-8")

        esbuild_cmd = [
            "node",
            "-e",
            (
                "const esbuild = require('./node_modules/esbuild');"
                f"esbuild.buildSync({{entryPoints:['src/agent/watchReducer.ts'],bundle:true,format:'esm',"
                f"platform:'node',outfile:{json.dumps(str(bundle_path))}}});"
            ),
        ]
        subprocess.run(esbuild_cmd, cwd=str(FRONTEND_DIR), check=True, capture_output=True, text=True)
        proc = subprocess.run(
            ["node", str(runner_path)],
            cwd=str(td_path),
            check=True,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=120,
        )
        data = json.loads(proc.stdout.strip())
    rounds = data["rounds"]
    ok = all(
        r["denominator"] == 1000
        and r["dup_refs"] == 0
        and r["missed_corrections"] == 0
        and r["p95_ms"] <= 500.0
        for r in rounds
    )
    return {
        "ok": ok,
        "evidence_mode": "synthetic_perf_node",
        "threshold_p95_ms": 500.0,
        "rounds": rounds,
    }


def _run_backpressure_ab() -> dict[str, Any]:
    """Drive real `ExplainService` with a deterministic async fake streaming LLM provider.

    Verifies:
    - Real `ExplainService` concurrency cap (`max_concurrent_explains == 2`, peak observed <= 2 and == 2).
    - 3-segment pending backlog (5 total drafts) does NOT merge.
    - 4-segment pending backlog (6 total drafts) DOES merge (`is_merged=True`, labeled `合并解释`).
    - Paired interleaved A/B (12 rounds each, W28 passive observer off vs on) measures real
      `explain.delta` TTFT p95 overhead <= 10%.
    """
    import asyncio

    if str(BACKEND_DIR) not in sys.path:
        sys.path.insert(0, str(BACKEND_DIR))

    from app.core.secrets import InMemorySecretStore
    from app.domain.explain.segmenter import SegmentDraft
    from app.domain.explain.service import ExplainService
    from app.providers.base import ConnectivityResult, LLMProvider
    from app.providers.registry import ProviderRegistry
    from app.storage.database import Database
    from app.storage.explain_repo import ExplainRepository
    from app.storage.meeting_repo import MeetingRepository
    from app.storage.settings_repo import SettingsRepository

    class _CountingAsyncFakeLLM(LLMProvider):
        def __init__(self, *, first_token_delay_s: float = 0.02, token_delay_s: float = 0.005) -> None:
            self._first_token_delay_s = first_token_delay_s
            self._token_delay_s = token_delay_s
            self.active = 0
            self.peak_active = 0
            self.calls = 0

        @property
        def provider_name(self) -> str:
            return "w28-gate-fake-llm"

        @property
        def model_name(self) -> str:
            return "w28-gate-fake-model"

        @property
        def is_mock(self) -> bool:
            return False

        async def test_connectivity(self, timeout_ms: int = 5000) -> ConnectivityResult:
            return ConnectivityResult(
                target="llm",
                provider=self.provider_name,
                ok=True,
                latency_ms=1,
                message="ok",
                is_mock=False,
            )

        async def stream_chat(
            self,
            messages: list[dict[str, str]],
            *,
            timeout_ms: int = 15000,
            temperature: float = 0.2,
        ):
            self.active += 1
            self.calls += 1
            if self.active > self.peak_active:
                self.peak_active = self.active
            try:
                await asyncio.sleep(self._first_token_delay_s)
                yield "<<<TALK>>>本段讨论订单付款时限与状态同步。"
                await asyncio.sleep(self._token_delay_s)
                yield "<<<LOGIC>>>- 待确认付款截止口径"
                yield "<<<RELATION>>>知识库中未找到相关内容"
                yield "<<<QUESTIONS>>>1. 是否需要补充确认？"
            finally:
                self.active -= 1

    async def _run_scenario(backlog_total: int, meeting_id: str, w28_on: bool, first_delay_s: float) -> dict[str, Any]:
        with tempfile.TemporaryDirectory(prefix="w28-bp-") as td:
            db = Database(Path(td) / "gate_bp.db")
            db.initialize()
            meeting_repo = MeetingRepository(db)
            explain_repo = ExplainRepository(db)
            settings_repo = SettingsRepository(db)
            secrets = InMemorySecretStore()
            registry = ProviderRegistry(allow_mock=True)
            provider = _CountingAsyncFakeLLM(first_token_delay_s=first_delay_s, token_delay_s=0.002)
            registry.resolve_llm = lambda settings, sec, profile_id=None: provider  # type: ignore[method-assign]

            meeting_repo.create_meeting(
                meeting_id=meeting_id,
                title="W28 背压实测",
                source_mode="live",
                status="active",
            )

            created_merged = False
            first_delta_ms: float | None = None
            t_start = time.perf_counter()
            watch_state: dict[str, Any] = {"watch_active": w28_on, "events": 0}

            async def _sink(event_type: str, payload: dict[str, Any]) -> None:
                nonlocal created_merged, first_delta_ms
                if w28_on:
                    watch_state["events"] += 1
                if event_type == "segment.created" and payload.get("is_merged"):
                    created_merged = True
                if event_type == "explain.delta" and first_delta_ms is None:
                    first_delta_ms = round((time.perf_counter() - t_start) * 1000.0, 4)

            service = ExplainService(
                explain_repo=explain_repo,
                meeting_repo=meeting_repo,
                settings_repo=settings_repo,
                secret_store=secrets,
                provider_registry=registry,
                kb_search_fn=None,
                event_sink=_sink,
                max_concurrent_explains=2,
                backpressure_merge_threshold=3,
                enable_pause_timer=False,
            )

            try:
                t_start = time.perf_counter()
                for idx in range(backlog_total):
                    draft = SegmentDraft(
                        meeting_id=meeting_id,
                        speaker_id="spk_other",
                        speaker_name="发言人",
                        speaker_color="#2563eb",
                        start_ms=idx * 2000,
                        end_ms=idx * 2000 + 1500,
                        raw_text=f"第 {idx + 1} 段关于普通订单付款时限与释放库存的讨论。",
                        utterance_ids=[f"u_{meeting_id}_{idx}"],
                        trigger_reason="explain_now",
                    )
                    await service.enqueue_segment_draft(draft)

                await service.wait_for_meeting_tasks(meeting_id, timeout_s=15.0)
                persisted = explain_repo.list_segments(meeting_id)
                merged_in_db = any(seg.is_merged for seg in persisted)
                merged_triggered = bool(created_merged or merged_in_db)
                return {
                    "peak_active_streams": provider.peak_active,
                    "llm_calls": provider.calls,
                    "merged_triggered": merged_triggered,
                    "merge_label": "合并解释" if merged_triggered else "",
                    "first_delta_ms": first_delta_ms if first_delta_ms is not None else -1.0,
                    "persisted_segments": len(persisted),
                }
            finally:
                await registry.aclose()

    async def _run_all() -> dict[str, Any]:
        b3 = await _run_scenario(5, "mtg_bp_b3", False, first_delay_s=0.080)
        b4 = await _run_scenario(6, "mtg_bp_b4", True, first_delay_s=0.080)

        off_samples: list[float] = []
        on_samples: list[float] = []
        watch_projection_events = 0
        duplicate_events_filtered = 0

        # Bundle real `frontend/src/agent/watchReducer.ts` and drive it live in a persistent Node
        # process whenever `w28_on=True` so A/B measures the actual watch projection chain.
        with tempfile.TemporaryDirectory(prefix="w28-bp-ab-") as td:
            td_path = Path(td)
            bundle_path = td_path / "reducer_bundle.mjs"
            worker_path = td_path / "reducer_worker.mjs"
            worker_path.write_text(
                r"""
import readline from 'node:readline';
import { createInitialWatchReducerState, reduceWatch } from './reducer_bundle.mjs';

const topics = Array.from({ length: 6 }, (_, i) => ({
  topicId: `T${i + 1}`,
  question: `议题 ${i + 1}：是否明确普通订单付款时限与释放库存顺序？`,
  sourceKind: 'prepared',
}));
let state = createInitialWatchReducerState({ meetingId: 'mtg_bp', topics, includeSelf: false });

const rl = readline.createInterface({ input: process.stdin, crlfDelay: Infinity });
for await (const line of rl) {
  if (!line.trim()) continue;
  const msg = JSON.parse(line);
  if (msg.cmd === 'reset') {
    state = createInitialWatchReducerState({ meetingId: msg.meeting_id, topics, includeSelf: false });
    process.stdout.write(JSON.stringify({ ok: true }) + '\n');
    continue;
  }
  const beforeCount = Object.values(state.projections).reduce((acc, p) => acc + (p.refs?.length ?? 0), 0);
  state = reduceWatch(state, msg.event);
  const afterCount = Object.values(state.projections).reduce((acc, p) => acc + (p.refs?.length ?? 0), 0);
  process.stdout.write(JSON.stringify({ ok: true, ref_delta: afterCount - beforeCount }) + '\n');
}
""",
                encoding="utf-8",
            )
            esbuild_cmd = [
                "node",
                "-e",
                (
                    "const esbuild = require('./node_modules/esbuild');"
                    "esbuild.buildSync({entryPoints:['src/agent/watchReducer.ts'],bundle:true,format:'esm',"
                    f"platform:'node',outfile:{json.dumps(str(bundle_path))}}});"
                ),
            ]
            subprocess.run(esbuild_cmd, cwd=str(FRONTEND_DIR), check=True, capture_output=True, text=True)
            node_proc = subprocess.Popen(
                ["node", str(worker_path)],
                cwd=str(td_path),
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                text=True,
                encoding="utf-8",
            )

            import threading

            watch_lock = threading.Lock()

            def _send_watch(payload: dict[str, Any]) -> dict[str, Any]:
                with watch_lock:
                    assert node_proc.stdin and node_proc.stdout
                    node_proc.stdin.write(json.dumps(payload, ensure_ascii=False) + "\n")
                    node_proc.stdin.flush()
                    raw = node_proc.stdout.readline()
                    if not raw:
                        raise RuntimeError("watchReducer worker exited unexpectedly")
                    return json.loads(raw)

            def _dispatch_watch_pair(ev: dict[str, Any]) -> int:
                _send_watch({"event": ev})
                dup_resp = _send_watch({"event": ev})
                return 1 if dup_resp.get("ref_delta", 0) == 0 else 0

            db = Database(td_path / "gate_bp_ab.db")
            db.initialize()
            meeting_repo = MeetingRepository(db)
            explain_repo = ExplainRepository(db)
            settings_repo = SettingsRepository(db)
            secrets = InMemorySecretStore()
            registry = ProviderRegistry(allow_mock=True)
            provider = _CountingAsyncFakeLLM(first_token_delay_s=0.080, token_delay_s=0.002)
            registry.resolve_llm = lambda settings, sec, profile_id=None: provider  # type: ignore[method-assign]

            async def _measure_once(meeting_id: str, w28_on: bool) -> float:
                nonlocal watch_projection_events, duplicate_events_filtered
                meeting_repo.create_meeting(
                    meeting_id=meeting_id,
                    title="W28 背压 A/B",
                    source_mode="live",
                    status="active",
                )
                if w28_on:
                    _send_watch({"cmd": "reset", "meeting_id": meeting_id})
                first_delta_ms: float | None = None
                t0 = time.perf_counter()

                async def _sink(event_type: str, payload: dict[str, Any]) -> None:
                    nonlocal first_delta_ms
                    if event_type == "explain.delta" and first_delta_ms is None:
                        first_delta_ms = round((time.perf_counter() - t0) * 1000.0, 4)

                svc = ExplainService(
                    explain_repo=explain_repo,
                    meeting_repo=meeting_repo,
                    settings_repo=settings_repo,
                    secret_store=secrets,
                    provider_registry=registry,
                    kb_search_fn=None,
                    event_sink=_sink,
                    max_concurrent_explains=2,
                    backpressure_merge_threshold=3,
                    enable_pause_timer=False,
                )
                watch_tasks: list[asyncio.Task[int]] = []
                t0 = time.perf_counter()
                for idx in range(2):
                    utt_id = f"u_{meeting_id}_{idx}"
                    text = f"第 {idx + 1} 段关于普通订单付款时限与释放库存的讨论。"
                    if w28_on:
                        ev = {
                            "type": "utterance_final",
                            "meeting_id": meeting_id,
                            "channel": "loopback",
                            "utterance_id": utt_id,
                            "speaker_id": "spk_other",
                            "speaker_name": "发言人",
                            "start_ms": idx * 2000,
                            "end_ms": idx * 2000 + 1500,
                            "text": text,
                            "is_mock": False,
                            "source_mode": "live",
                        }
                        # Mirror real Electron/Web Worker architecture: run watch projection concurrently.
                        watch_tasks.append(asyncio.create_task(asyncio.to_thread(_dispatch_watch_pair, ev)))
                    await svc.enqueue_segment_draft(
                        SegmentDraft(
                            meeting_id=meeting_id,
                            speaker_id="spk_other",
                            speaker_name="发言人",
                            speaker_color="#2563eb",
                            start_ms=idx * 2000,
                            end_ms=idx * 2000 + 1500,
                            raw_text=text,
                            utterance_ids=[utt_id],
                            trigger_reason="explain_now",
                        )
                    )
                await svc.wait_for_meeting_tasks(meeting_id, timeout_s=15.0)
                if watch_tasks:
                    dup_counts = await asyncio.gather(*watch_tasks)
                    watch_projection_events += len(watch_tasks) * 2
                    duplicate_events_filtered += sum(dup_counts)
                return first_delta_ms if first_delta_ms is not None else -1.0

            try:
                # 3 warmup pairs excluded from recorded samples.
                for w in range(3):
                    await _measure_once(f"mtg_warm_off_{w}", False)
                    await _measure_once(f"mtg_warm_on_{w}", True)
                # 30 paired interleaved trials (AB / BA order) driving real ExplainService + watchReducer.
                for trial in range(30):
                    if trial % 2 == 0:
                        off_samples.append(await _measure_once(f"mtg_ab_off_{trial}", False))
                        on_samples.append(await _measure_once(f"mtg_ab_on_{trial}", True))
                    else:
                        on_samples.append(await _measure_once(f"mtg_ab_on_{trial}", True))
                        off_samples.append(await _measure_once(f"mtg_ab_off_{trial}", False))
            finally:
                await registry.aclose()
                if node_proc.stdin:
                    node_proc.stdin.close()
                node_proc.wait(timeout=10)

        return {
            "b3": b3,
            "b4": b4,
            "off_samples": off_samples,
            "on_samples": on_samples,
            "watch_projection_events": watch_projection_events,
            "duplicate_events_filtered": duplicate_events_filtered,
        }

    res = asyncio.run(_run_all())
    b3 = res["b3"]
    b4 = res["b4"]
    off_samples = res["off_samples"]
    on_samples = res["on_samples"]
    eff_off_p95 = _percentile(off_samples, 95.0)
    eff_on_p95 = _percentile(on_samples, 95.0)
    ratio = round((eff_on_p95 / eff_off_p95) - 1.0, 4) if eff_off_p95 > 0 else 999.0
    max_active = max(int(b3["peak_active_streams"]), int(b4["peak_active_streams"]))

    ok = (
        1 <= int(b3["peak_active_streams"]) <= 2
        and 1 <= int(b4["peak_active_streams"]) <= 2
        and int(b3["peak_active_streams"]) == 2
        and int(b4["peak_active_streams"]) == 2
        and not b3["merged_triggered"]
        and bool(b4["merged_triggered"])
        and b4["merge_label"] == "合并解释"
        and res["watch_projection_events"] > 0
        and all(isinstance(v, (int, float)) and v > 0 for v in off_samples + on_samples)
        and ratio <= 0.10
    )
    return {
        "ok": ok,
        "evidence_mode": "real_explain_service_with_watch_reducer_mock_llm",
        "max_active_streams": max_active,
        "backlog_3_peak_streams": b3["peak_active_streams"],
        "backlog_4_peak_streams": b4["peak_active_streams"],
        "backlog_3_merged": bool(b3["merged_triggered"]),
        "backlog_4_merged": bool(b4["merged_triggered"]),
        "merge_label": b4["merge_label"],
        "watch_projection_events": res["watch_projection_events"],
        "duplicate_events_filtered": res["duplicate_events_filtered"],
        "first_frame_off_samples_ms": off_samples,
        "first_frame_on_samples_ms": on_samples,
        "first_frame_off_p95_ms": eff_off_p95,
        "first_frame_on_p95_ms": eff_on_p95,
        "p95_increase_ratio": ratio,
        "threshold_ratio": 0.10,
    }


def _build_ui_matrix() -> dict[str, Any]:
    """Execute real Vitest/jsdom component rendering across all 24 (scene, viewport, scale) cells."""
    import os

    with tempfile.TemporaryDirectory(prefix="w28-ui-matrix-") as td:
        report_path = Path(td) / "ui_matrix.json"
        env = dict(os.environ)
        env["W28_UI_MATRIX_REPORT"] = str(report_path)
        proc = subprocess.run(
            ["npx", "vitest", "run", "tests/m28-ui-matrix.test.tsx"],
            cwd=str(FRONTEND_DIR),
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            shell=sys.platform == "win32",
            timeout=180,
        )
        if proc.returncode != 0 or not report_path.is_file():
            return {
                "ok": False,
                "evidence_mode": "vitest_jsdom_component_render",
                "record_count": 0,
                "records": [],
                "returncode": proc.returncode,
                "tail": ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip().splitlines()[-12:],
            }
        data = json.loads(report_path.read_text(encoding="utf-8"))
        records = data.get("records", [])
        expected_combos = {
            (s, vp, sc)
            for s in ("prepare", "watch", "wrap", "watch-dark")
            for vp in ("1280x720", "1440x900", "1920x1080")
            for sc in ("100%", "125%")
        }
        seen_combos = {(r.get("scene"), r.get("viewport"), r.get("scale")) for r in records}
        all_ok = (
            len(records) == 24
            and seen_combos == expected_combos
            and all(
                r.get("ok") is True
                and r.get("controls_reachable") is True
                and r.get("focus_visible") is True
                and r.get("status_text_present") is True
                and (r.get("scene") != "watch-dark" or r.get("theme_applied") is True)
                for r in records
            )
        )
        return {
            "ok": all_ok,
            "evidence_mode": "vitest_jsdom_component_render",
            "record_count": len(records),
            "records": records,
        }


def _run_cmd_ok(cmd: list[str], cwd: Path = REPO_ROOT, *, shell: bool = False) -> dict[str, Any]:
    proc = subprocess.run(cmd, cwd=str(cwd), capture_output=True, text=True, encoding="utf-8", errors="replace", shell=shell, timeout=180)
    return {
        "ok": proc.returncode == 0,
        "returncode": proc.returncode,
        "tail": ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip().splitlines()[-8:],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--all", action="store_true", required=True)
    parser.add_argument("--smoke-report", type=Path, default=None)
    parser.add_argument("--prepare-report", type=Path, default=None)
    parser.add_argument("--report", type=Path, default=None)
    args = parser.parse_args(argv)

    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    scenarios: dict[str, Any] = {}

    scenarios["W28-13-01"] = _run_watch_perf()
    scenarios["W28-13-02"] = _run_backpressure_ab()

    if args.smoke_report and args.smoke_report.is_file():
        smoke = json.loads(args.smoke_report.read_text(encoding="utf-8"))
        cs = smoke["cold_start"]
        bc = smoke["bundle_checks"]
        ols = smoke.get("ordinary_legacy_smoke", {})
        pc = smoke.get("probe_checks", {})
        mh = smoke.get("missing_dep_health", {})
        ord_med = statistics.median(cs["ordinary_boot_ms"]) if cs["ordinary_boot_ms"] else 0.0
        cand_med = statistics.median(cs["candidate_boot_ms"]) if cs["candidate_boot_ms"] else 0.0
        ratio = round((cand_med / ord_med) - 1.0, 4) if ord_med > 0 else 999.0
        delta_bytes = int(bc["sizes_bytes"]["candidate_minus_ordinary"])
        smoke_abi = smoke.get("abi")
        smoke_target_sha = smoke.get("target_sha")
        smoke_run_id = smoke.get("run_id")
        smoke_identity_ok = bool(
            smoke_abi == manifest.get("abi")
            and smoke_target_sha == manifest.get("target_sha")
            and smoke_run_id == manifest.get("run_id")
        )
        smoke_ok = smoke.get("ok") is True
        legacy_ok = ols.get("ok") is True
        legacy_rc = ols.get("returncode")
        bundle_ok = bool(
            bc.get("ordinary_clean") is True
            and bc.get("missing_dep_omits_checkpoint_memory") is True
            and bc.get("candidate_excludes_probe") is True
            and bc.get("size_delta_within_50mib") is True
        )
        probe_ok = bool(pc.get("all_ok") is True and pc.get("pause_only_ok") is True)
        missing_dep_ok = mh.get("ok") is True
        scenarios["W28-13-03"] = {
            "ok": bool(
                smoke_identity_ok
                and smoke_ok
                and legacy_ok
                and legacy_rc == 0
                and bundle_ok
                and probe_ok
                and missing_dep_ok
                and cs["ordinary_ok"] == 10
                and cs["candidate_ok"] == 10
                and delta_bytes <= 50 * 1024 * 1024
                and ratio <= 0.10
            ),
            "evidence_mode": "frozen_windows_onedir",
            "smoke_identity_ok": smoke_identity_ok,
            "smoke_abi": smoke_abi,
            "smoke_target_sha": smoke_target_sha,
            "smoke_run_id": smoke_run_id,
            "smoke_ok": smoke_ok,
            "ordinary_legacy_smoke_ok": legacy_ok,
            "ordinary_legacy_smoke_returncode": legacy_rc,
            "bundle_checks_ok": bundle_ok,
            "probe_checks_ok": probe_ok,
            "missing_dep_health_ok": missing_dep_ok,
            "ordinary_ok": cs["ordinary_ok"],
            "candidate_ok": cs["candidate_ok"],
            "ordinary_boot_ms": cs["ordinary_boot_ms"],
            "candidate_boot_ms": cs["candidate_boot_ms"],
            "ordinary_median_ms": round(ord_med, 2),
            "candidate_median_ms": round(cand_med, 2),
            "median_increase_ratio": ratio,
            "size_delta_bytes": delta_bytes,
            "size_delta_mib": bc["sizes_bytes"]["delta_mib"],
            "threshold_size_delta_bytes": 50 * 1024 * 1024,
            "threshold_ratio": 0.10,
        }
    else:
        scenarios["W28-13-03"] = {"ok": False, "evidence_mode": "missing", "error": "missing_smoke_report"}

    scenarios["W28-13-04"] = _build_ui_matrix()

    required_prepare_cases = (
        "W28-12-01",
        "W28-12-02",
        "W28-12-03",
        "W28-12-04",
        "W28-12-05",
        "W28-12-06",
    )
    prep_data: dict[str, Any] = {}
    if args.prepare_report and args.prepare_report.is_file():
        prep_data = json.loads(args.prepare_report.read_text(encoding="utf-8"))
    prep_cases: dict[str, Any] = prep_data.get("cases", {}) if isinstance(prep_data.get("cases"), dict) else {}
    prep_abi = prep_data.get("abi")
    prep_target_sha = prep_data.get("target_sha")
    prep_run_id = prep_data.get("run_id")
    prep_identity_ok = bool(
        bool(prep_data)
        and prep_abi == manifest.get("abi")
        and prep_target_sha == manifest.get("target_sha")
        and prep_run_id == manifest.get("run_id")
    )
    prep_ok = prep_data.get("ok") is True
    prep_case_results = {
        cid: bool(isinstance(prep_cases.get(cid), dict) and prep_cases[cid].get("ok") is True)
        for cid in required_prepare_cases
    }
    prep_all_cases_ok = all(prep_case_results.values())
    stop_vitest = _run_cmd_ok(
        ["npx", "vitest", "run", "tests/m28-fe-005.test.tsx"],
        cwd=FRONTEND_DIR,
        shell=sys.platform == "win32",
    )
    stale_ok = prep_case_results["W28-12-03"]
    cancel_ok = prep_case_results["W28-12-04"]
    stop_ok = bool(stop_vitest.get("ok") is True and stop_vitest.get("returncode") == 0)
    scenarios["W28-13-05"] = {
        "ok": bool(prep_identity_ok and prep_ok and prep_all_cases_ok and stale_ok and cancel_ok and stop_ok),
        "evidence_mode": "frozen_fault_injection_and_vitest",
        "prepare_identity_ok": prep_identity_ok,
        "prepare_abi": prep_abi,
        "prepare_target_sha": prep_target_sha,
        "prepare_run_id": prep_run_id,
        "prepare_ok": prep_ok,
        "prepare_all_cases_ok": prep_all_cases_ok,
        "prepare_case_results": prep_case_results,
        "stale_resume_rejected": stale_ok,
        "cancel_and_empty_clean": cancel_ok,
        "stop_unblocked_verified_in_vitest": stop_ok,
        "stop_unblocked_vitest": stop_vitest,
    }

    arch = _run_cmd_ok([sys.executable, "-X", "utf8", "tools/check-architecture.py"])
    fixtures = _run_cmd_ok(
        [sys.executable, "-X", "utf8", "tools/eval/w28/check_fixtures.py", "--root", "e2e/fixtures/w28", "--mutations"]
    )
    watch_win = _run_cmd_ok(["node", "e2e/w28_watch_windows.cjs"])
    fallback_ok = bool(prep_identity_ok and prep_ok and prep_all_cases_ok and prep_case_results["W28-12-02"])
    scenarios["W28-13-06"] = {
        "ok": bool(arch["ok"] and fixtures["ok"] and watch_win["ok"] and fallback_ok),
        "evidence_mode": "offline_gate_and_frozen_fallback",
        "architecture_gate": arch,
        "fixture_mutations": fixtures,
        "watch_windows_static": watch_win,
        "prepare_identity_ok": prep_identity_ok,
        "ordinary_fallback_ok": fallback_ok,
        "unverified_real": [
            "live_wasapi_asr_streaming",
            "real_os_dpi_screenshot_and_occlusion_audit",
            "real_user_sqlite_db",
            "production_switch_activation",
        ],
    }

    gate_sha = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=str(REPO_ROOT), text=True).strip()
    out = {
        "abi": manifest["abi"],
        "run_id": manifest["run_id"],
        "target_sha": manifest["target_sha"],
        "gate_code_sha": gate_sha,
        "ok": all(bool(s.get("ok")) for s in scenarios.values()),
        "scenarios": scenarios,
    }
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({k: {"ok": v["ok"], "evidence_mode": v.get("evidence_mode")} for k, v in scenarios.items()}, ensure_ascii=False, indent=2))
    return 0 if out["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
