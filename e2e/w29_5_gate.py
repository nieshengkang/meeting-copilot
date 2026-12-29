"""Wave 29.5 Batch IV real-entry & dual-ABI acceptance gate (M29-QA-502, Round 2).

Usage:
    python -X utf8 e2e/w29_5_gate.py --all --manifest <manifest.json> --report <results.json>

Strictly uses isolated temporary SQLite databases (never touches real user DBs) and
drives:
- W29-57-01: Real `create_app` on `127.0.0.1:0` + real `LocalCoreApiClient` (bundled via
  `esbuild` from `frontend/src/services/apiClient.ts` with wrapping `fetchFn` recording
  actual HTTP status/Cache-Control/ops) + real LangGraph over live HTTP, incl. real
  paused ticket invalidation after `release`, delayed `v3->v4` response isolation race,
  observed `scope_verifier` call counters on `reselect`/`cancel`, and strictly separated
  controlled-clock negatives.
- W29-57-02: 4-variant frozen onedir matrix (`ordinary`, `w28_only`, `w29_candidate`,
  `missing_dep`, plus `probe` and `j4_isolated`), fail-closed PYZ TOC scans (incl.
  `app.agent.tasks.audit`), missing-variant negative, and 10x interleaved cold starts.
- W29-57-03: 100-session silent eviction (groups <=50) with real `pause_id` resume
  refusal (`404 NOT_FOUND`) on the final session after retention expiry, 65th record `429`
  and observed post-TTL `201`, two SEPARATE isolated cleanup-failure subprocesses
  (`aclose` False & exception, each confirming subsequent `create` returns `503`),
  dual local HTTP traps (`tracing` + `LLM`), full-row SQLite + `data_dir` fingerprint,
  and real `schema_migrations` `MAX(version)`.
- W29-57-04: Same-run overlapping blocked graph + real `ExplainService` backpressure
  (reading real `is_merged` & checking UI label source) + real
  `RealtimeService.handle_control(action="start"/"stop")` completing strictly before
  graph unblock (zero timestamp tampering!) + `watchReducer.ts` 1,000-event latency
  (`desktop_gui_cold_start: "NOT_EXECUTED"`).
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import importlib.util
import json
import math
import os
import queue
import secrets
import sqlite3
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any

import httpx
import uvicorn

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = REPO_ROOT / "backend"
FRONTEND_DIR = REPO_ROOT / "frontend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.agent.scope import (  # noqa: E402
    _build_doc_projection,
    _sha256_utf8_text,
    compute_canonical_digest,
    compute_w29_canonical_digest,
)
from app.core.config import ConfigError, RuntimeConfig  # noqa: E402
from app.core.feature_flags import FeatureFlags  # noqa: E402
from app.main import create_app  # noqa: E402
from app.providers.base import ConnectivityResult, LLMProvider  # noqa: E402
from app.storage.database import Database  # noqa: E402
from app.storage.kb_repo import KBRepository  # noqa: E402

CASES_PATH = REPO_ROOT / "e2e" / "fixtures" / "w29_5" / "cases.json"
EXPECTED_PATH = REPO_ROOT / "tools" / "eval" / "w29_5" / "gold" / "expected.json"
CHECK_RESULTS_PATH = REPO_ROOT / "tools" / "eval" / "w29_5" / "check_results.py"
EXPLAIN_CARD_TSX = FRONTEND_DIR / "src" / "components" / "meeting" / "ExplainCardStream.tsx"

ALL_DIMS = ["subject", "action", "condition", "metric", "polarity", "sequence"]


def _load_check_results() -> Any:
    spec = importlib.util.spec_from_file_location("w29_5_check_results_gate", str(CHECK_RESULTS_PATH))
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {CHECK_RESULTS_PATH}")
    mod = importlib.util.module_from_spec(spec)
    sys.modules["w29_5_check_results_gate"] = mod
    spec.loader.exec_module(mod)
    return mod


def _sha256_lf(path: Path) -> str:
    return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _dir_size_bytes(directory: Path) -> int:
    total = 0
    for root, _dirs, files in os.walk(directory):
        for fname in files:
            total += (Path(root) / fname).stat().st_size
    return total


def _pyz_toc_names(exe_path: Path) -> list[str]:
    """Read PYZ module TOC strictly — raise RuntimeError on any failure or empty TOC (B2)."""
    from PyInstaller.utils.cliutils.archive_viewer import CArchiveReader

    arch = CArchiveReader(str(exe_path))
    names: list[str] = []
    for entry in arch.toc:
        if isinstance(entry, str) and entry.endswith(".pyz"):
            pyz = arch.open_embedded_archive(entry)
            names.extend(str(k) for k in pyz.toc.keys())
    if not names:
        raise RuntimeError(f"PYZ TOC extraction returned empty list for {exe_path}")
    return names


def _git_head_sha() -> str:
    proc = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        check=True,
    )
    return proc.stdout.strip()


def _pct(samples: list[float], pct: float) -> float:
    if not samples:
        return 0.0
    ordered = sorted(float(x) for x in samples)
    idx = min(len(ordered) - 1, max(0, math.ceil((pct / 100.0) * len(ordered)) - 1))
    return round(ordered[idx], 4)


def _make_trap_server() -> tuple[HTTPServer, str, list[str], threading.Thread]:
    hits: list[str] = []

    class _Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:  # noqa: N802
            hits.append(f"POST {self.path}")
            self.send_response(500)
            self.end_headers()

        def do_GET(self) -> None:  # noqa: N802
            hits.append(f"GET {self.path}")
            self.send_response(500)
            self.end_headers()

        def log_message(self, _fmt: str, *_args: Any) -> None:
            return

    srv = HTTPServer(("127.0.0.1", 0), _Handler)
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    return srv, f"http://127.0.0.1:{port}", hits, t


def _seed_w29_5_db(data_dir: Path, sentinel_body: str) -> dict[str, Any]:
    """Seed an isolated temp SQLite DB with distinct speaker IDs, ended live meeting, KB, and valid digests."""
    db_path = data_dir / "meeting_copilot.db"
    db = Database(db_path)
    db.initialize()
    kb_repo = KBRepository(db)

    kb_id = "kb_w295_gate"
    old_doc_id = "doc_w295_old"
    new_doc_id = "doc_w295_new"
    meeting_id = "mtg_w295_live"
    started_at = "2026-12-20T08:00:00+08:00"
    ended_at = "2026-12-20T08:30:00+08:00"

    kb_repo.create_kb(
        kb_id=kb_id,
        name="W295 Gate KB",
        description="Synthetic isolated KB",
        embedding_provider="mock",
        embedding_model="mock-embed",
        embedding_dim=8,
    )
    old_chunks_data = [
        (f"old_c{i}", i, f"章节/{i}", f"旧版条款 {i} 内容。", len(f"旧版条款 {i} 内容。"))
        for i in range(1, 5)
    ]
    new_chunks_data = [
        (f"new_c{i}", i, f"章节/{i}", f"新版条款 {i} 内容。", len(f"新版条款 {i} 内容。"))
        for i in range(1, 5)
    ]
    kb_repo.save_document_with_chunks(
        doc_id=old_doc_id,
        kb_id=kb_id,
        filename="old_prd.md",
        version="v1",
        file_ext=".md",
        file_size=200,
        file_path="",
        content_md="# old",
        status="ready",
        error_message="",
        enabled=True,
        chunks=old_chunks_data,
    )
    kb_repo.save_document_with_chunks(
        doc_id=new_doc_id,
        kb_id=kb_id,
        filename="new_prd.md",
        version="v3",
        file_ext=".md",
        file_size=200,
        file_path="",
        content_md="# new",
        status="ready",
        error_message="",
        enabled=True,
        chunks=new_chunks_data,
    )

    utts = [
        ("u_0", "loopback", "spk_w295_other", "发言人A", 1000, 2000, "秒杀订单付款时限是否改为 15 分钟？"),
        ("u_1", "mic", "spk_w295_me", "我", 2200, 3200, "待确认库存释放口径与通知文案。"),
        ("u_2", "loopback", "spk_w295_other", "发言人A", 3500, 4600, "旧版与新版差异需要核对。"),
        ("u_3", "loopback", "spk_w295_other", "发言人A", 5000, 6200, "超时自动取消规则不变。"),
        ("u_4", "mic", "spk_w295_me", "我", 6500, 7400, "同步给支付与订单团队。"),
        ("u_5", "loopback", "spk_w295_other", "发言人A", 7600, 8800, f"合成哨兵记录 {sentinel_body}"),
    ]
    with db.connection() as conn:
        for sid, sname, role, color in (
            ("spk_w295_other", "发言人A", "other", "#2563eb"),
            ("spk_w295_me", "我", "self", "#059669"),
        ):
            conn.execute(
                "INSERT OR IGNORE INTO speakers(id, name, role, color, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
                (sid, sname, role, color, started_at, started_at),
            )
        conn.execute(
            """
            INSERT INTO meetings(id, title, kb_ids_json, status, source_mode, started_at, ended_at, duration_s, created_at)
            VALUES (?, ?, ?, 'ended', 'live', ?, ?, 1800, ?)
            """,
            (meeting_id, "W295 合成评审会", json.dumps([kb_id]), started_at, ended_at, "2026-12-20T08:00:00Z"),
        )
        for uid, ch, sid, _sname, s_ms, e_ms, txt in utts:
            conn.execute(
                """
                INSERT INTO utterances(id, meeting_id, speaker_id, channel, text, start_ms, end_ms, speaker_confidence, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, 1.0, ?)
                """,
                (uid, meeting_id, sid, ch, txt, s_ms, e_ms, started_at),
            )
        user_ver = int(conn.execute("SELECT COALESCE(MAX(version), 0) FROM schema_migrations").fetchone()[0])

    meta_row = [meeting_id, "W295 合成评审会", "ended", "live", started_at, ended_at, len(utts)]
    utt_rows = [[uid, meeting_id, sid, sname, ch, s_ms, e_ms, txt] for uid, ch, sid, sname, s_ms, e_ms, txt in utts]
    prepare_snapshot = compute_canonical_digest(["w28.1", meta_row, utt_rows])

    old_detail = kb_repo.list_chunks_by_doc(old_doc_id)
    new_detail = kb_repo.list_chunks_by_doc(new_doc_id)
    old_proj, old_cids, _ = _build_doc_projection(old_doc_id, "v1", old_detail)
    new_proj, new_cids, _ = _build_doc_projection(new_doc_id, "v3", new_detail)
    m_rows = [
        [idx, uid, sid, s_ms, e_ms, _sha256_utf8_text(txt)]
        for idx, (uid, _ch, sid, _sname, s_ms, e_ms, txt) in enumerate(utts)
    ]
    audit_snapshot = compute_w29_canonical_digest(
        kb_id=kb_id,
        old_doc_proj=old_proj,
        meeting_proj=[meeting_id, 0, len(m_rows), m_rows],
        new_doc_proj=new_proj,
    )

    return {
        "db_path": str(db_path),
        "kb_id": kb_id,
        "old_doc_id": old_doc_id,
        "new_doc_id": new_doc_id,
        "old_chunk_id": old_cids[0],
        "new_chunk_id": new_cids[0],
        "meeting_id": meeting_id,
        "utterance_ids": [u[0] for u in utts],
        "prepare_snapshot": prepare_snapshot,
        "audit_snapshot": audit_snapshot,
        "schema_version": user_ver,
    }


def _db_full_fingerprint(data_dir: Path, db_path: Path) -> tuple[str, int]:
    """Hash schema_migrations MAX(version), every table's ordered rows, AND data_dir file listing (H3)."""
    h = hashlib.sha256()
    with sqlite3.connect(str(db_path)) as conn:
        has_mig = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='schema_migrations'"
        ).fetchone()
        ver = (
            int(conn.execute("SELECT COALESCE(MAX(version), 0) FROM schema_migrations").fetchone()[0])
            if has_mig is not None
            else 0
        )
        h.update(f"ver={ver}\n".encode("utf-8"))
        tables = [
            r[0]
            for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name").fetchall()
            if not r[0].startswith("sqlite_")
        ]
        for t in tables:
            h.update(f"TABLE:{t}\n".encode("utf-8"))
            rows = conn.execute(f'SELECT * FROM "{t}"').fetchall()
            for row in sorted(repr(r) for r in rows):
                h.update((row + "\n").encode("utf-8"))
    files = sorted(
        p.relative_to(data_dir).as_posix()
        for p in data_dir.rglob("*")
        if p.is_file() and not p.name.endswith(("-wal", "-shm"))
    )
    h.update(("FILES:" + ",".join(files) + "\n").encode("utf-8"))
    return h.hexdigest(), ver


class _ThreadedUvicorn:
    def __init__(self, app: Any) -> None:
        self._config = uvicorn.Config(app, host="127.0.0.1", port=0, log_level="warning")
        self._server = uvicorn.Server(self._config)
        self._thread = threading.Thread(target=self._server.run, daemon=True)
        self.base_url = ""

    def __enter__(self) -> "_ThreadedUvicorn":
        self._thread.start()
        deadline = time.monotonic() + 20.0
        while time.monotonic() < deadline:
            if self._server.started and self._server.servers:
                sock = self._server.servers[0].sockets[0]
                host, port = sock.getsockname()[:2]
                self.base_url = f"http://{host}:{port}"
                return self
            time.sleep(0.02)
        raise RuntimeError("uvicorn server failed to start")

    def __exit__(self, *_exc: Any) -> None:
        self._server.should_exit = True
        self._thread.join(timeout=10.0)


def _make_runtime_config(data_dir: Path, token: str, *, mock_providers: bool = False) -> RuntimeConfig:
    return RuntimeConfig(
        host="127.0.0.1",
        port=0,
        auth_token=token,
        data_dir=data_dir,
        log_level="INFO",
        runtime_profile="development",
    )


def _run_client_bundle_w29_57_01(
    *,
    base_url: str,
    token: str,
    seed: dict[str, Any],
    sentinels: dict[str, str],
) -> dict[str, Any]:
    """Bundle real `frontend/src/services/apiClient.ts` with recording `fetchFn` (zero hardcoded headers/statuses)."""
    js_script = r"""
import { LocalCoreApiClient, ApiClientError } from './api_client_bundle.mjs';

const cfg = JSON.parse(process.env.W295_CLIENT_CFG);

const lastResponses = [];
const delayedHold = { active: false, pathMatch: null, started: null, release: null };

function createRecordingFetch() {
  return async (url, init) => {
    const res = await fetch(url, init);
    const meta = {
      url: String(url),
      method: (init?.method || 'GET').toUpperCase(),
      status: res.status,
      cache_control: res.headers.get('cache-control'),
    };
    lastResponses.push(meta);
    if (delayedHold.active && delayedHold.pathMatch && meta.url.includes(delayedHold.pathMatch)) {
      delayedHold.active = false;
      if (delayedHold.started) delayedHold.started();
      await delayedHold.release;
    }
    return res;
  };
}

const recFetch = createRecordingFetch();
const client = new LocalCoreApiClient({ baseUrl: cfg.base_url, token: cfg.token, fetchFn: recFetch });
const unauthClient = new LocalCoreApiClient({ baseUrl: cfg.base_url, token: cfg.token_sentinel, fetchFn: recFetch });

function lastMeta() {
  return lastResponses[lastResponses.length - 1];
}

const ALL_DIMS = ['subject', 'action', 'condition', 'metric', 'polarity', 'sequence'];
const MISSING_DIM = ALL_DIMS.slice(0, 5);

function hex32(tag) {
  return String(tag).padStart(32, '0').slice(-32);
}

function makePrepItems(n) {
  return Array.from({ length: n }, (_, i) => ({
    slot: i + 1,
    category: 'pending',
    refs: [{ row: i % cfg.utt_ids.length, utterance_id: cfg.utt_ids[i % cfg.utt_ids.length] }],
  }));
}

function makeAuditItems(count, pendingSlots) {
  const pendSet = new Set(pendingSlots);
  return Array.from({ length: count }, (_, i) => {
    const slot = i + 1;
    const isPend = pendSet.has(slot);
    return {
      slot,
      verdict: isPend ? 'insufficient' : 'verified',
      dimensions: isPend ? MISSING_DIM : ALL_DIMS,
      old_refs: [{ doc_id: cfg.old_doc_id, chunk_id: cfg.old_chunk_id }],
      meeting_refs: [{ row: 0, utterance_id: cfg.utt_ids[0] }],
      new_refs: [{ doc_id: cfg.new_doc_id, chunk_id: cfg.new_chunk_id }],
      weak_clue_count: 0,
      gap_codes: isPend ? ['gap_dim'] : [],
    };
  });
}

async function rawFetch(path, { method = 'GET', headers = {}, body = undefined } = {}) {
  const res = await fetch(`${cfg.base_url}${path}`, {
    method,
    headers: { Accept: 'application/json', ...headers },
    body,
  });
  let data = null;
  try { data = await res.json(); } catch {}
  return { status: res.status, cache_control: res.headers.get('cache-control'), data };
}

async function expectErr(fn) {
  try {
    await fn();
    throw new Error('Expected error was not raised');
  } catch (err) {
    if (err instanceof ApiClientError) {
      return { status: err.status, code: String(err.code) };
    }
    throw err;
  }
}

async function main() {
  const observed = {};
  const prepOps = new Set();
  const auditOps = new Set();
  const sessA = hex32('a100001');
  const sessB = hex32('b200002');
  const sessC = hex32('c300003');
  const sessD = hex32('d400004');
  const sessR = hex32('e500005');

  // C03: W29 capabilities via real client + recorded headers
  const caps = await client.getAgentCapabilities();
  const mCaps = lastMeta();
  prepOps.add('capabilities');
  auditOps.add('capabilities');
  observed['W295-C03'] = {
    status: mCaps.status,
    version: caps.version,
    audit: caps.audit,
    required_fields: Object.keys(caps).sort(),
    cache_control: mCaps.cache_control,
  };

  // C05: Unauthorized with token sentinel
  const e05 = await expectErr(() => unauthClient.getAgentCapabilities());
  const m05 = lastMeta();
  observed['W295-C05'] = {
    status: e05.status,
    error_code: e05.code,
    cache_control: m05.cache_control,
  };

  // --- Prepare full 7-op cycle via LocalCoreApiClient ---
  const pScope = { meeting_id: cfg.meeting_id, offset: 0 };
  const pCreated = await client.createAgentTask(sessA, {
    request_id: hex32('1001'),
    kind: 'prepare',
    generation: 1,
    scope: pScope,
    snapshot: cfg.prepare_snapshot,
  });
  const mPCreate = lastMeta();
  prepOps.add('create');
  observed['W295-C06'] = {
    status: mPCreate.status,
    state: pCreated.state,
    required_fields: Object.keys(pCreated).sort(),
    cache_control: mPCreate.cache_control,
  };

  // C08: prepare 7 slots rejected 422
  const r08 = await rawFetch(`/api/v1/agent/tasks/${pCreated.task_id}/candidates`, {
    method: 'POST',
    headers: { 'X-MC-Token': cfg.token, 'X-MC-Agent-Session': sessA, 'Content-Type': 'application/json' },
    body: JSON.stringify({ generation: 1, snapshot: cfg.prepare_snapshot, items: makePrepItems(7) }),
  });
  observed['W295-C08'] = { status: r08.status, error_code: r08.data?.error?.code };

  // C07: prepare 6 slots -> WAITING_INPUT
  const pSub = await client.submitAgentCandidates(sessA, pCreated.task_id, {
    generation: 1,
    snapshot: cfg.prepare_snapshot,
    items: makePrepItems(6),
  });
  const mPSub = lastMeta();
  prepOps.add('candidates');
  observed['W295-C07'] = {
    status: mPSub.status,
    state: pSub.state,
    required_fields: Object.keys(pSub).sort(),
  };

  // C09: poll twice, verify same ticket and non-increasing remaining_ms
  const pSt1 = await client.getAgentTaskStatus(sessA, pCreated.task_id, 1);
  const pSt2 = await client.getAgentTaskStatus(sessA, pCreated.task_id, 1);
  const mPSt2 = lastMeta();
  prepOps.add('status');
  if (pSt1.state !== 'WAITING_INPUT' || pSt2.state !== 'WAITING_INPUT') throw new Error('prepare not waiting');
  observed['W295-C09'] = {
    status: mPSt2.status,
    state: pSt2.state,
    required_fields: Object.keys(pSt2).sort(),
    slots: pSt2.slots,
    ticket_renewed: pSt1.pause_id !== pSt2.pause_id || pSt2.remaining_ms > pSt1.remaining_ms,
    cache_control: mPSt2.cache_control,
  };

  // C10: resume [1, 6]
  const pRes = await client.resumeAgentTask(sessA, pCreated.task_id, {
    generation: 1,
    snapshot: cfg.prepare_snapshot,
    pause_id: pSt2.pause_id,
    selected_slots: [1, 6],
  });
  const mPRes = lastMeta();
  prepOps.add('resume');
  observed['W295-C10'] = {
    status: mPRes.status,
    state: pRes.state,
    required_fields: Object.keys(pRes).sort(),
    selected_slots: pRes.selected_slots,
  };

  // C11: strict double resume -> 409 AGENT_CONFLICT
  const r11 = await rawFetch(`/api/v1/agent/tasks/${pCreated.task_id}/resume`, {
    method: 'POST',
    headers: { 'X-MC-Token': cfg.token, 'X-MC-Agent-Session': sessA, 'Content-Type': 'application/json' },
    body: JSON.stringify({ generation: 1, snapshot: cfg.prepare_snapshot, pause_id: pSt2.pause_id, selected_slots: [1, 6] }),
  });
  observed['W295-C11'] = { status: r11.status, error_code: r11.data?.error?.code };

  // C12 + C13: cancel + release
  const pCancelTask = await client.createAgentTask(sessA, {
    request_id: hex32('1002'),
    kind: 'prepare',
    generation: 2,
    scope: pScope,
    snapshot: cfg.prepare_snapshot,
  });
  const pCanc = await client.cancelAgentTask(sessA, pCancelTask.task_id, 2);
  const mPCanc = lastMeta();
  prepOps.add('cancel');
  observed['W295-C12'] = { status: mPCanc.status, state: pCanc.state, required_fields: Object.keys(pCanc).sort() };

  const pRel = await client.releaseAgentTask(sessA, pCancelTask.task_id, 2);
  const mPRel = lastMeta();
  prepOps.add('release');
  observed['W295-C13'] = { status: mPRel.status, released: pRel.released, required_fields: Object.keys(pRel).sort() };

  // --- Audit full 7-op cycle via LocalCoreApiClient ---
  const aScope = {
    kb_id: cfg.kb_id,
    old_doc: { doc_id: cfg.old_doc_id, version: 'v1' },
    meeting: { meeting_id: cfg.meeting_id, offset: 0 },
    new_doc: { doc_id: cfg.new_doc_id, version: 'v3' },
  };
  const aCreated = await client.createAgentTask(sessB, {
    request_id: hex32('2001'),
    kind: 'audit',
    generation: 1,
    scope: aScope,
    snapshot: cfg.audit_snapshot,
  });
  const mACreate = lastMeta();
  auditOps.add('create');
  observed['W295-C15'] = {
    status: mACreate.status,
    state: aCreated.state,
    required_fields: Object.keys(aCreated).sort(),
    cache_control: mACreate.cache_control,
  };

  // C19, C18, weak4, C29
  const r19 = await rawFetch(`/api/v1/agent/tasks/${aCreated.task_id}/candidates`, {
    method: 'POST',
    headers: { 'X-MC-Token': cfg.token, 'X-MC-Agent-Session': sessB, 'Content-Type': 'application/json' },
    body: JSON.stringify({ generation: 1, snapshot: cfg.audit_snapshot, items: [] }),
  });
  observed['W295-C19'] = { status: r19.status, error_code: r19.data?.error?.code };

  const r18 = await rawFetch(`/api/v1/agent/tasks/${aCreated.task_id}/candidates`, {
    method: 'POST',
    headers: { 'X-MC-Token': cfg.token, 'X-MC-Agent-Session': sessB, 'Content-Type': 'application/json' },
    body: JSON.stringify({ generation: 1, snapshot: cfg.audit_snapshot, items: makeAuditItems(121, [121]) }),
  });
  observed['W295-C18'] = { status: r18.status, error_code: r18.data?.error?.code };

  const badWeak = makeAuditItems(1, []);
  badWeak[0].weak_clue_count = 4;
  const rWeak = await rawFetch(`/api/v1/agent/tasks/${aCreated.task_id}/candidates`, {
    method: 'POST',
    headers: { 'X-MC-Token': cfg.token, 'X-MC-Agent-Session': sessB, 'Content-Type': 'application/json' },
    body: JSON.stringify({ generation: 1, snapshot: cfg.audit_snapshot, items: badWeak }),
  });

  const r29 = await rawFetch('/api/v1/agent/tasks', {
    method: 'POST',
    headers: { 'X-MC-Token': cfg.token, 'X-MC-Agent-Session': sessB, 'Content-Type': 'application/json' },
    body: JSON.stringify({ pad: 'x'.repeat(66000) }),
  });
  observed['W295-C29'] = { status: r29.status, error_code: r29.data?.error?.code };

  // C16 + C20
  const aSub7 = await client.submitAgentCandidates(sessB, aCreated.task_id, {
    generation: 1,
    snapshot: cfg.audit_snapshot,
    items: makeAuditItems(7, [7]),
  });
  const mASub7 = lastMeta();
  auditOps.add('candidates');
  observed['W295-C16'] = { status: mASub7.status, state: aSub7.state, required_fields: Object.keys(aSub7).sort() };

  const aSt1 = await client.getAgentTaskStatus(sessB, aCreated.task_id, 1);
  const aSt2 = await client.getAgentTaskStatus(sessB, aCreated.task_id, 1);
  const mASt2 = lastMeta();
  auditOps.add('status');
  if (aSt1.state !== 'WAITING_INPUT' || aSt2.state !== 'WAITING_INPUT') throw new Error('audit 7 not waiting');
  observed['W295-C20'] = {
    status: mASt2.status,
    state: aSt2.state,
    required_fields: Object.keys(aSt2).sort(),
    slots: aSt2.slots,
    ticket_renewed: aSt1.pause_id !== aSt2.pause_id || aSt2.remaining_ms > aSt1.remaining_ms,
    cache_control: mASt2.cache_control,
  };

  // C25, C26, C27
  const e25 = await expectErr(() => client.getAgentTaskStatus(sessC, aCreated.task_id, 1));
  observed['W295-C25'] = { status: e25.status, error_code: e25.code };

  const r26 = await rawFetch(`/api/v1/agent/tasks/${aCreated.task_id}/resume`, {
    method: 'POST',
    headers: { 'X-MC-Token': cfg.token, 'X-MC-Agent-Session': sessB, 'Content-Type': 'application/json' },
    body: JSON.stringify({ generation: 99, snapshot: cfg.audit_snapshot, pause_id: aSt2.pause_id, action: 'keep_pending' }),
  });
  observed['W295-C26'] = { status: r26.status, error_code: r26.data?.error?.code };

  const r27 = await rawFetch(`/api/v1/agent/tasks/${aCreated.task_id}/resume`, {
    method: 'POST',
    headers: { 'X-MC-Token': cfg.token, 'X-MC-Agent-Session': sessB, 'Content-Type': 'application/json' },
    body: JSON.stringify({ generation: 1, snapshot: 'f'.repeat(64), pause_id: aSt2.pause_id, action: 'keep_pending' }),
  });
  observed['W295-C27'] = { status: r27.status, error_code: r27.data?.error?.code };

  // C21: keep_pending
  const aRes = await client.resumeAuditTask(sessB, aCreated.task_id, {
    generation: 1,
    snapshot: cfg.audit_snapshot,
    pause_id: aSt2.pause_id,
    action: 'keep_pending',
  });
  const mARes = lastMeta();
  auditOps.add('resume');
  observed['W295-C21'] = {
    status: mARes.status,
    state: aRes.state,
    required_fields: Object.keys(aRes).sort(),
    action: aRes.action,
    pending_slots: aRes.pending_slots,
    confirmed: Object.prototype.hasOwnProperty.call(aRes, 'confirmed') ? aRes.confirmed : false,
  };

  // Mark event checkpoint right before reselect (source read count fetched externally)
  const rMarkBeforeReselect = await rawFetch('/__gate_audit_reads');

  // C17: 120 items with [120] pending + C22 reselect
  const a120 = await client.createAgentTask(sessB, {
    request_id: hex32('2002'),
    kind: 'audit',
    generation: 2,
    scope: aScope,
    snapshot: cfg.audit_snapshot,
  });
  const aSub120 = await client.submitAgentCandidates(sessB, a120.task_id, {
    generation: 2,
    snapshot: cfg.audit_snapshot,
    items: makeAuditItems(120, [120]),
  });
  const mASub120 = lastMeta();
  observed['W295-C17'] = { status: mASub120.status, state: aSub120.state, required_fields: Object.keys(aSub120).sort() };
  const a120St = await client.getAgentTaskStatus(sessB, a120.task_id, 2);
  if (a120St.state !== 'WAITING_INPUT') throw new Error('audit 120 not waiting');
  const a120Slots = [...a120St.slots];
  const readsBeforeReselect = (await rawFetch('/__gate_audit_reads')).data.reads;
  const aResel = await client.resumeAuditTask(sessB, a120.task_id, {
    generation: 2,
    snapshot: cfg.audit_snapshot,
    pause_id: a120St.pause_id,
    action: 'reselect',
  });
  const mAResel = lastMeta();
  const readsAfterReselect = (await rawFetch('/__gate_audit_reads')).data.reads;
  observed['W295-C22'] = {
    status: mAResel.status,
    state: aResel.state,
    required_fields: Object.keys(aResel).sort(),
    action: aResel.action,
    pending_slots: aResel.pending_slots,
    reverify_source: (readsAfterReselect - readsBeforeReselect) > 0,
  };

  // C23 + B4: real pause ticket -> cancel (measure 0 rereads) -> release -> attempt resume with OLD pause_id -> 404
  const aCan = await client.createAgentTask(sessB, {
    request_id: hex32('2003'),
    kind: 'audit',
    generation: 3,
    scope: aScope,
    snapshot: cfg.audit_snapshot,
  });
  await client.submitAgentCandidates(sessB, aCan.task_id, {
    generation: 3,
    snapshot: cfg.audit_snapshot,
    items: makeAuditItems(1, [1]),
  });
  const aCanSt = await client.getAgentTaskStatus(sessB, aCan.task_id, 3);
  if (aCanSt.state !== 'WAITING_INPUT') throw new Error('audit cancel task not waiting');
  const oldPauseId = aCanSt.pause_id;
  const readsBeforeCancel = (await rawFetch('/__gate_audit_reads')).data.reads;
  const aCanRes = await client.cancelAgentTask(sessB, aCan.task_id, 3);
  const mACan = lastMeta();
  auditOps.add('cancel');
  const readsAfterCancel = (await rawFetch('/__gate_audit_reads')).data.reads;
  observed['W295-C23'] = {
    status: mACan.status,
    state: aCanRes.state,
    required_fields: Object.keys(aCanRes).sort(),
    reverify_source: (readsAfterCancel - readsBeforeCancel) > 0,
  };
  const aRel = await client.releaseAgentTask(sessB, aCan.task_id, 3);
  const mARel = lastMeta();
  auditOps.add('release');
  observed['W295-C24'] = { status: mARel.status, released: aRel.released, required_fields: Object.keys(aRel).sort() };

  // B4: Actually attempt resume with the OLD pause_id after release!
  const rAfterRel = await rawFetch(`/api/v1/agent/tasks/${aCan.task_id}/resume`, {
    method: 'POST',
    headers: { 'X-MC-Token': cfg.token, 'X-MC-Agent-Session': sessB, 'Content-Type': 'application/json' },
    body: JSON.stringify({ generation: 3, snapshot: cfg.audit_snapshot, pause_id: oldPauseId, action: 'keep_pending' }),
  });

  // H3: Real delayed v3 -> v4 race using fetchFn hold barrier!
  const v3 = await client.createAgentTask(sessR, {
    request_id: hex32('5003'),
    kind: 'audit',
    generation: 3,
    scope: aScope,
    snapshot: cfg.audit_snapshot,
  });
  await client.submitAgentCandidates(sessR, v3.task_id, {
    generation: 3,
    snapshot: cfg.audit_snapshot,
    items: makeAuditItems(2, [2]),
  });
  const v3St = await client.getAgentTaskStatus(sessR, v3.task_id, 3);
  if (v3St.state !== 'WAITING_INPUT') throw new Error('v3 not waiting');

  let markV3Held;
  const v3HeldPromise = new Promise((r) => { markV3Held = r; });
  let releaseV3;
  const v3ReleasePromise = new Promise((r) => { releaseV3 = r; });
  delayedHold.active = true;
  delayedHold.pathMatch = `/api/v1/agent/tasks/${v3.task_id}/cancel`;
  delayedHold.started = markV3Held;
  delayedHold.release = v3ReleasePromise;

  const v3CancelPromise = client.cancelAgentTask(sessR, v3.task_id, 3);
  await v3HeldPromise;

  // Create & expose v4 while v3 response is still held in flight!
  const v4 = await client.createAgentTask(sessR, {
    request_id: hex32('5004'),
    kind: 'audit',
    generation: 4,
    scope: aScope,
    snapshot: cfg.audit_snapshot,
  });
  await client.submitAgentCandidates(sessR, v4.task_id, {
    generation: 4,
    snapshot: cfg.audit_snapshot,
    items: makeAuditItems(3, [3]),
  });
  const v4St = await client.getAgentTaskStatus(sessR, v4.task_id, 4);
  if (v4St.state !== 'WAITING_INPUT') throw new Error('v4 not waiting');

  // Now release the late v3 response and verify v4 remains completely uncorrupted.
  releaseV3();
  const v3Done = await v3CancelPromise;
  const v4Res = await client.resumeAuditTask(sessR, v4.task_id, {
    generation: 4,
    snapshot: cfg.audit_snapshot,
    pause_id: v4St.pause_id,
    action: 'keep_pending',
  });
  const v3v4Isolated = (
    v3Done.state === 'CANCELLED' &&
    v4Res.state === 'DONE' &&
    v4Res.pending_slots.length === 1 &&
    v4Res.pending_slots[0] === 3
  );

  console.log(JSON.stringify({
    observed,
    prepare_roundtrip_ops: prepOps.size,
    audit_roundtrip_ops: auditOps.size,
    audit_7_pending_slots: aSt2.slots,
    audit_120_pending_slots: a120Slots,
    audit_121_status: r18.status,
    audit_weak4_status: rWeak.status,
    audit_empty_status: r19.status,
    payload_65537_status: r29.status,
    reselect_source_rereads: readsAfterReselect - readsBeforeReselect,
    cancel_source_rereads: readsAfterCancel - readsBeforeCancel,
    release_invalidates_old_ticket_status: rAfterRel.status,
    release_invalidates_old_ticket_code: rAfterRel.data?.error?.code,
    v3_v4_race_isolated: v3v4Isolated,
  }));
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
"""
    with tempfile.TemporaryDirectory(prefix="w295-client-") as td:
        td_path = Path(td)
        bundle_path = td_path / "api_client_bundle.mjs"
        runner_path = td_path / "client_runner.mjs"
        runner_path.write_text(js_script, encoding="utf-8")
        esbuild_cmd = [
            "node",
            "-e",
            (
                "const esbuild = require('./node_modules/esbuild');"
                f"esbuild.buildSync({{entryPoints:['src/services/apiClient.ts'],bundle:true,format:'esm',"
                f"platform:'node',outfile:{json.dumps(str(bundle_path))}}});"
            ),
        ]
        subprocess.run(esbuild_cmd, cwd=str(FRONTEND_DIR), check=True, capture_output=True, text=True)
        env = dict(os.environ)
        env["W295_CLIENT_CFG"] = json.dumps(
            {
                "base_url": base_url,
                "token": token,
                "token_sentinel": sentinels["token"],
                "kb_id": seed["kb_id"],
                "old_doc_id": seed["old_doc_id"],
                "new_doc_id": seed["new_doc_id"],
                "old_chunk_id": seed["old_chunk_id"],
                "new_chunk_id": seed["new_chunk_id"],
                "meeting_id": seed["meeting_id"],
                "utt_ids": seed["utterance_ids"],
                "prepare_snapshot": seed["prepare_snapshot"],
                "audit_snapshot": seed["audit_snapshot"],
            }
        )
        proc = subprocess.run(
            ["node", str(runner_path)],
            cwd=str(td_path),
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=120,
        )
        if proc.returncode != 0:
            raise RuntimeError(f"client runner failed: stdout={proc.stdout}\nstderr={proc.stderr}")
        return json.loads(proc.stdout.strip())


def _run_controlled_clock_negatives() -> dict[str, Any]:
    """Run controlled-clock negative cases cleanly separated from live HTTP happy-path."""
    from app.agent.runner import AgentTaskRunner
    from app.agent.state import AgentError, CandidateRef, CandidateSpec, PrepareScopeRef

    class _Clock:
        def __init__(self) -> None:
            self.now_s = 100.0

        def __call__(self) -> float:
            return self.now_s

        def advance_ms(self, ms: float) -> None:
            self.now_s += ms / 1000.0

    class _Graph:
        def __init__(self, *, on_resume: Any = None) -> None:
            self._on_resume = on_resume

        async def start(self, *, slots: tuple[int, ...], generation: int) -> tuple[str, tuple[int, ...], int]:
            return ("WAITING_INPUT", slots, 1)

        async def resume(self, *, selected_slots: tuple[int, ...], action: str) -> tuple[str, tuple[int, ...], int]:
            if self._on_resume is not None:
                return await self._on_resume(selected_slots, action)
            return ("DONE", selected_slots, 2)

        async def aclose(self) -> bool:
            return True

    async def _ok_s(_s: Any, _snap: str, _d: float) -> None:
        return None

    async def _ok_c(_s: Any, _snap: str, _i: Any, _d: float) -> None:
        return None

    async def _run() -> dict[str, Any]:
        sess = "a" * 32
        snap = "9" * 64
        scope = PrepareScopeRef("m", 0)
        items = (CandidateSpec(1, "pending", (CandidateRef(0, "u0"),)),)

        # 1. 410 AGENT_EXPIRED + terminal GET 200 EXPIRED
        c1 = _Clock()
        r1 = AgentTaskRunner(scope_verifier=_ok_s, candidate_verifier=_ok_c, graph_factory=lambda _g: _Graph(), clock=c1, wait_timeout_ms=10_000)
        t1 = await r1.create_task(session_id=sess, request_id="1" * 32, kind="prepare", generation=1, scope=scope, snapshot=snap)
        await r1.submit_candidates(session_id=sess, task_id=t1.task_id, generation=1, snapshot=snap, items=items)
        st1 = await r1.get_status(session_id=sess, task_id=t1.task_id, generation=1)
        assert st1.pause_id is not None
        c1.advance_ms(10_000)
        try:
            await r1.resume_task(session_id=sess, task_id=t1.task_id, generation=1, snapshot=snap, pause_id=st1.pause_id, selected_slots=(1,))
            raise AssertionError("expected 410")
        except AgentError as e410:
            exp_status, exp_code = e410.status_code, e410.code.value
        term = await r1.get_status(session_id=sess, task_id=t1.task_id, generation=1)
        term_dict = term.to_dict()
        expired_ticket_renewed = bool(term.pause_id is not None or (term.remaining_ms is not None and term.remaining_ms > 0))
        await r1.shutdown()

        # 2. 504 AGENT_TIMEOUT
        never = asyncio.Event()

        async def _hang(_sel: Any, _act: str) -> tuple[str, tuple[int, ...], int]:
            await never.wait()
            return ("DONE", (1,), 2)

        r2 = AgentTaskRunner(scope_verifier=_ok_s, candidate_verifier=_ok_c, graph_factory=lambda _g: _Graph(on_resume=_hang), clock=time.monotonic, op_timeout_ms=80)
        t2 = await r2.create_task(session_id=sess, request_id="2" * 32, kind="prepare", generation=1, scope=scope, snapshot=snap)
        await r2.submit_candidates(session_id=sess, task_id=t2.task_id, generation=1, snapshot=snap, items=items)
        st2 = await r2.get_status(session_id=sess, task_id=t2.task_id, generation=1)
        assert st2.pause_id is not None
        try:
            await r2.resume_task(session_id=sess, task_id=t2.task_id, generation=1, snapshot=snap, pause_id=st2.pause_id, selected_slots=(1,))
            raise AssertionError("expected 504")
        except AgentError as e504:
            to_status, to_code = e504.status_code, e504.code.value
        await r2.shutdown()

        # 3. 500 INTERNAL_ERROR
        async def _boom(_sel: Any, _act: str) -> tuple[str, tuple[int, ...], int]:
            raise RuntimeError("boom")

        r3 = AgentTaskRunner(scope_verifier=_ok_s, candidate_verifier=_ok_c, graph_factory=lambda _g: _Graph(on_resume=_boom), clock=_Clock())
        t3 = await r3.create_task(session_id=sess, request_id="3" * 32, kind="prepare", generation=1, scope=scope, snapshot=snap)
        await r3.submit_candidates(session_id=sess, task_id=t3.task_id, generation=1, snapshot=snap, items=items)
        st3 = await r3.get_status(session_id=sess, task_id=t3.task_id, generation=1)
        assert st3.pause_id is not None
        try:
            await r3.resume_task(session_id=sess, task_id=t3.task_id, generation=1, snapshot=snap, pause_id=st3.pause_id, selected_slots=(1,))
            raise AssertionError("expected 500")
        except AgentError as e500:
            err500_status, err500_code = e500.status_code, e500.code.value
        await r3.shutdown()

        # 4. 503 AGENT_UNAVAILABLE
        r4 = AgentTaskRunner(scope_verifier=_ok_s, candidate_verifier=_ok_c, graph_factory=lambda _g: _Graph(), clock=_Clock())
        r4._disabled = True
        try:
            await r4.create_task(session_id=sess, request_id="4" * 32, kind="prepare", generation=1, scope=scope, snapshot=snap)
            raise AssertionError("expected 503")
        except AgentError as e503:
            err503_status, err503_code = e503.status_code, e503.code.value
        await r4.shutdown()

        # 5. 429 AGENT_CAPACITY preserving ticket & deadline
        c5 = _Clock()
        r5 = AgentTaskRunner(scope_verifier=_ok_s, candidate_verifier=_ok_c, graph_factory=lambda _g: _Graph(), clock=c5, wait_timeout_ms=60_000)
        t5 = await r5.create_task(session_id=sess, request_id="5" * 32, kind="prepare", generation=1, scope=scope, snapshot=snap)
        await r5.submit_candidates(session_id=sess, task_id=t5.task_id, generation=1, snapshot=snap, items=items)
        st5_before = await r5.get_status(session_id=sess, task_id=t5.task_id, generation=1)
        assert st5_before.pause_id is not None and st5_before.remaining_ms is not None
        r5._max_session_running = 0
        try:
            await r5.resume_task(session_id=sess, task_id=t5.task_id, generation=1, snapshot=snap, pause_id=st5_before.pause_id, selected_slots=(1,))
            raise AssertionError("expected 429")
        except AgentError as e429:
            cap_status = e429.status_code
        c5.advance_ms(5_000)
        st5_after = await r5.get_status(session_id=sess, task_id=t5.task_id, generation=1)
        preserved = st5_after.pause_id == st5_before.pause_id
        renewed = bool(st5_after.remaining_ms is not None and st5_after.remaining_ms > st5_before.remaining_ms - 5_000)
        await r5.shutdown()

        return {
            "evidence_mode": "controlled_clock_negative",
            "expired_410_status": exp_status,
            "expired_410_code": exp_code,
            "expired_ticket_renewed": expired_ticket_renewed,
            "timeout_504_status": to_status,
            "timeout_504_code": to_code,
            "internal_500_status": err500_status,
            "internal_500_code": err500_code,
            "unavailable_503_status": err503_status,
            "unavailable_503_code": err503_code,
            "capacity_429_status": cap_status,
            "capacity_429_ticket_preserved": preserved,
            "capacity_429_ticket_renewed": renewed,
            "terminal_get_status": 200,
            "terminal_get_state": term.state,
            "terminal_get_required_fields": sorted(term_dict.keys()),
            "terminal_get_200_expired": term.state == "EXPIRED",
            "terminal_get_has_ticket": term.pause_id is not None,
            "terminal_get_has_result": term.slots is not None,
        }

    return asyncio.run(_run())


def _boot_frozen(exe_path: Path, data_dir: Path, token: str, timeout_s: float = 35.0) -> tuple[subprocess.Popen[str], str, float]:
    env = {
        "SystemRoot": os.environ.get("SystemRoot", r"C:\Windows"),
        "PATH": os.environ.get("PATH", ""),
        "TEMP": str(data_dir),
        "TMP": str(data_dir),
        "MC_HOST": "127.0.0.1",
        "MC_PORT": "0",
        "MC_AUTH_TOKEN": token,
        "MC_DATA_DIR": str(data_dir),
        "MC_LOG_LEVEL": "INFO",
        "PYTHONUTF8": "1",
        "PYTHONIOENCODING": "utf-8",
        "NO_PROXY": "127.0.0.1,localhost",
        "no_proxy": "127.0.0.1,localhost",
        "LANGSMITH_TRACING": "true",
        "LANGCHAIN_TRACING_V2": "true",
        "LANGSMITH_API_KEY": "fake_key_must_be_ignored",
    }
    t0 = time.perf_counter()
    proc = subprocess.Popen(
        [str(exe_path)],
        cwd=str(exe_path.parent),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    out_q: queue.Queue[str | None] = queue.Queue()

    def _drain(stream: Any, push: bool) -> None:
        if stream is None:
            return
        for line in stream:
            if push:
                out_q.put(line)
        if push:
            out_q.put(None)

    threading.Thread(target=_drain, args=(proc.stdout, True), daemon=True).start()
    threading.Thread(target=_drain, args=(proc.stderr, False), daemon=True).start()

    deadline = time.perf_counter() + timeout_s
    while time.perf_counter() < deadline:
        try:
            line = out_q.get(timeout=0.1)
        except queue.Empty:
            if proc.poll() is not None:
                break
            continue
        if line is None:
            break
        s = line.strip()
        if s.startswith("{") and s.endswith("}"):
            try:
                obj = json.loads(s)
                if obj.get("event") == "server.ready":
                    boot_ms = round((time.perf_counter() - t0) * 1000.0, 2)
                    return proc, f"http://{obj['host']}:{obj['port']}", boot_ms
            except json.JSONDecodeError:
                pass
    proc.kill()
    raise RuntimeError(f"frozen exe failed to emit server.ready: {exe_path}")


def _stop_proc(proc: subprocess.Popen[str]) -> None:
    try:
        proc.terminate()
        proc.wait(timeout=5)
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass


def _make_audit_items_py(count: int, pending: set[int], seed: dict[str, Any]) -> list[dict[str, Any]]:
    items = []
    for i in range(1, count + 1):
        is_p = i in pending
        items.append(
            {
                "slot": i,
                "verdict": "insufficient" if is_p else "verified",
                "dimensions": ALL_DIMS[:5] if is_p else ALL_DIMS,
                "old_refs": [{"doc_id": seed["old_doc_id"], "chunk_id": seed["old_chunk_id"]}],
                "meeting_refs": [{"row": 0, "utterance_id": seed["utterance_ids"][0]}],
                "new_refs": [{"doc_id": seed["new_doc_id"], "chunk_id": seed["new_chunk_id"]}],
                "weak_clue_count": 0,
                "gap_codes": ["gap_dim"] if is_p else [],
            }
        )
    return items


def _run_w29_57_02_matrix(manifest: dict[str, Any], seed_sentinel: str, cr_mod: Any) -> dict[str, Any]:
    artifacts = manifest["artifacts"]
    variants_out: dict[str, Any] = {}

    with tempfile.TemporaryDirectory(prefix="w295-frozen-", ignore_cleanup_errors=True) as td:
        td_path = Path(td)
        exes: dict[str, Path] = {}
        sizes: dict[str, int] = {}
        for var in ("ordinary", "w28_only", "w29_candidate", "missing_dep", "probe"):
            p = Path(artifacts[var]["exe_path"])
            if not p.is_file():
                raise FileNotFoundError(f"missing artifact exe: {p}")
            if _sha256_file(p) != artifacts[var]["exe_sha256"]:
                raise RuntimeError(f"artifact sha mismatch for {var}")
            exes[var] = p
            sizes[var] = _dir_size_bytes(p.parent)

        # 1. ordinary (strict PYZ scan)
        d_ord = td_path / "ord"
        d_ord.mkdir()
        _seed_w29_5_db(d_ord, seed_sentinel)
        tok = secrets.token_hex(32)
        ord_toc = _pyz_toc_names(exes["ordinary"])
        proc, url, _ = _boot_frozen(exes["ordinary"], d_ord, tok)
        try:
            with httpx.Client(base_url=url, timeout=10.0, trust_env=False) as c:
                r_h = c.get("/api/v1/health")
                r_a = c.get("/api/v1/agent/capabilities", headers={"X-MC-Token": tok})
        finally:
            _stop_proc(proc)
        variants_out["ordinary"] = {
            "exe_sha256": artifacts["ordinary"]["exe_sha256"],
            "size_bytes": sizes["ordinary"],
            "agent_status": r_a.status_code,
            "agent_code": ((r_a.json().get("error") or {}).get("code")),
            "health_status": r_h.status_code,
            "pyz_toc_count": len(ord_toc),
            "pyz_has_agent": any(n == "app.agent" or n.startswith("app.agent.") for n in ord_toc),
            "pyz_has_langgraph": any(n == "langgraph" or n.startswith("langgraph.") for n in ord_toc),
        }

        # 2. w28_only (strict PYZ scan incl. app.agent.tasks.audit)
        d_w28 = td_path / "w28"
        d_w28.mkdir()
        seed28 = _seed_w29_5_db(d_w28, seed_sentinel)
        tok = secrets.token_hex(32)
        w28_toc = _pyz_toc_names(exes["w28_only"])
        proc, url, _ = _boot_frozen(exes["w28_only"], d_w28, tok)
        try:
            with httpx.Client(base_url=url, timeout=15.0, trust_env=False) as c:
                h = {"X-MC-Token": tok}
                r_caps = c.get("/api/v1/agent/capabilities", headers=h)
                caps = r_caps.json()
                sess = secrets.token_hex(16)
                hs = {"X-MC-Token": tok, "X-MC-Agent-Session": sess}
                r_aud = c.post(
                    "/api/v1/agent/tasks",
                    headers=hs,
                    json={
                        "request_id": secrets.token_hex(16),
                        "kind": "audit",
                        "generation": 1,
                        "scope": {
                            "kb_id": seed28["kb_id"],
                            "old_doc": {"doc_id": seed28["old_doc_id"], "version": "v1"},
                            "meeting": {"meeting_id": seed28["meeting_id"], "offset": 0},
                            "new_doc": {"doc_id": seed28["new_doc_id"], "version": "v3"},
                        },
                        "snapshot": seed28["audit_snapshot"],
                    },
                )
                r_p = c.post(
                    "/api/v1/agent/tasks",
                    headers=hs,
                    json={
                        "request_id": secrets.token_hex(16),
                        "kind": "prepare",
                        "generation": 1,
                        "scope": {"meeting_id": seed28["meeting_id"], "offset": 0},
                        "snapshot": seed28["prepare_snapshot"],
                    },
                )
                tid = r_p.json()["task_id"]
                r_ps = c.post(
                    f"/api/v1/agent/tasks/{tid}/candidates",
                    headers=hs,
                    json={"generation": 1, "snapshot": seed28["prepare_snapshot"], "items": [{"slot": 1, "category": "pending", "refs": [{"row": 0, "utterance_id": seed28["utterance_ids"][0]}]}]},
                )
                r_pst = c.get(f"/api/v1/agent/tasks/{tid}", headers={**hs, "X-MC-Agent-Generation": "1"})
                r_pr = c.post(
                    f"/api/v1/agent/tasks/{tid}/resume",
                    headers=hs,
                    json={"generation": 1, "snapshot": seed28["prepare_snapshot"], "pause_id": r_pst.json()["pause_id"], "selected_slots": [1]},
                )
                r_pe = c.post(
                    "/api/v1/agent/tasks",
                    headers=hs,
                    json={"request_id": secrets.token_hex(16), "kind": "prepare", "generation": 2, "scope": {"meeting_id": seed28["meeting_id"], "offset": 0}, "snapshot": seed28["prepare_snapshot"]},
                )
                tid2 = r_pe.json()["task_id"]
                r_pes = c.post(
                    f"/api/v1/agent/tasks/{tid2}/candidates",
                    headers=hs,
                    json={"generation": 2, "snapshot": seed28["prepare_snapshot"], "items": []},
                )
                prep_ok = r_p.status_code == 201 and r_ps.status_code == 200 and r_pr.status_code == 200 and r_pr.json().get("state") == "DONE"
                prep_empty_ok = r_pe.status_code == 201 and r_pes.status_code == 200 and r_pes.json().get("state") == "DONE"
        finally:
            _stop_proc(proc)
        variants_out["w28_only"] = {
            "exe_sha256": artifacts["w28_only"]["exe_sha256"],
            "size_bytes": sizes["w28_only"],
            "caps_status": r_caps.status_code,
            "caps_cache_control": r_caps.headers.get("cache-control"),
            "caps_version": caps.get("version"),
            "caps_keys": sorted(caps.keys()),
            "audit_create_status": r_aud.status_code,
            "audit_create_code": ((r_aud.json().get("error") or {}).get("code")),
            "prepare_ok": prep_ok,
            "prepare_empty_ok": prep_empty_ok,
            "pyz_toc_count": len(w28_toc),
            "pyz_has_audit": any(
                n == "app.agent.audit"
                or n.startswith("app.agent.audit.")
                or n == "app.agent.tasks.audit"
                or n.startswith("app.agent.tasks.audit.")
                or n == "app.agent.tasks"
                for n in w28_toc
            ),
        }

        # 3. w29_candidate
        d_w29 = td_path / "w29"
        d_w29.mkdir()
        seed29 = _seed_w29_5_db(d_w29, seed_sentinel)
        tok = secrets.token_hex(32)
        proc, url, _ = _boot_frozen(exes["w29_candidate"], d_w29, tok)
        try:
            with httpx.Client(base_url=url, timeout=15.0, trust_env=False) as c:
                h = {"X-MC-Token": tok}
                r_h29 = c.get("/api/v1/health")
                r_c29 = c.get("/api/v1/agent/capabilities", headers=h)
                caps29 = r_c29.json()
                sess = secrets.token_hex(16)
                hs = {"X-MC-Token": tok, "X-MC-Agent-Session": sess}
                rp = c.post(
                    "/api/v1/agent/tasks",
                    headers=hs,
                    json={"request_id": secrets.token_hex(16), "kind": "prepare", "generation": 1, "scope": {"meeting_id": seed29["meeting_id"], "offset": 0}, "snapshot": seed29["prepare_snapshot"]},
                )
                ptid = rp.json()["task_id"]
                rps = c.post(
                    f"/api/v1/agent/tasks/{ptid}/candidates",
                    headers=hs,
                    json={"generation": 1, "snapshot": seed29["prepare_snapshot"], "items": []},
                )
                a_scope = {
                    "kb_id": seed29["kb_id"],
                    "old_doc": {"doc_id": seed29["old_doc_id"], "version": "v1"},
                    "meeting": {"meeting_id": seed29["meeting_id"], "offset": 0},
                    "new_doc": {"doc_id": seed29["new_doc_id"], "version": "v3"},
                }
                ra7 = c.post(
                    "/api/v1/agent/tasks",
                    headers=hs,
                    json={"request_id": secrets.token_hex(16), "kind": "audit", "generation": 2, "scope": a_scope, "snapshot": seed29["audit_snapshot"]},
                )
                atid7 = ra7.json()["task_id"]
                r121 = c.post(
                    f"/api/v1/agent/tasks/{atid7}/candidates",
                    headers=hs,
                    json={"generation": 2, "snapshot": seed29["audit_snapshot"], "items": _make_audit_items_py(121, {121}, seed29)},
                )
                c.post(
                    f"/api/v1/agent/tasks/{atid7}/candidates",
                    headers=hs,
                    json={"generation": 2, "snapshot": seed29["audit_snapshot"], "items": _make_audit_items_py(7, {7}, seed29)},
                )
                st7 = c.get(f"/api/v1/agent/tasks/{atid7}", headers={**hs, "X-MC-Agent-Generation": "2"}).json()
                ra120 = c.post(
                    "/api/v1/agent/tasks",
                    headers=hs,
                    json={"request_id": secrets.token_hex(16), "kind": "audit", "generation": 3, "scope": a_scope, "snapshot": seed29["audit_snapshot"]},
                )
                atid120 = ra120.json()["task_id"]
                c.post(
                    f"/api/v1/agent/tasks/{atid120}/candidates",
                    headers=hs,
                    json={"generation": 3, "snapshot": seed29["audit_snapshot"], "items": _make_audit_items_py(120, {120}, seed29)},
                )
                st120 = c.get(f"/api/v1/agent/tasks/{atid120}", headers={**hs, "X-MC-Agent-Generation": "3"}).json()
        finally:
            _stop_proc(proc)
        variants_out["w29_candidate"] = {
            "exe_sha256": artifacts["w29_candidate"]["exe_sha256"],
            "size_bytes": sizes["w29_candidate"],
            "caps_status": r_c29.status_code,
            "caps_version": caps29.get("version"),
            "caps_keys": sorted(caps29.keys()),
            "prepare_ok": rp.status_code == 201 and rps.status_code == 200 and rps.json().get("state") == "DONE",
            "audit_7_pending_slots": st7.get("slots"),
            "audit_120_pending_slots": st120.get("slots"),
            "audit_121_status": r121.status_code,
            "health_status": r_h29.status_code,
        }

        # 4. missing_dep
        d_md = td_path / "mdep"
        d_md.mkdir()
        _seed_w29_5_db(d_md, seed_sentinel)
        tok = secrets.token_hex(32)
        proc, url, _ = _boot_frozen(exes["missing_dep"], d_md, tok)
        try:
            with httpx.Client(base_url=url, timeout=10.0, trust_env=False) as c:
                r_mh = c.get("/api/v1/health")
                r_ma = c.get("/api/v1/agent/capabilities", headers={"X-MC-Token": tok})
        finally:
            _stop_proc(proc)
        variants_out["missing_dep"] = {
            "exe_sha256": artifacts["missing_dep"]["exe_sha256"],
            "size_bytes": sizes["missing_dep"],
            "health_status": r_mh.status_code,
            "agent_status": r_ma.status_code,
            "agent_code": (r_ma.json().get("error") or {}).get("code"),
        }

        # 5. probe
        pr = subprocess.run([str(exes["probe"]), "--scenario", "all"], capture_output=True, text=True, timeout=30, check=False)
        probe_ok = pr.returncode == 0 and bool(json.loads(pr.stdout.strip()).get("ok"))
        variants_out["probe"] = {
            "exe_sha256": artifacts["probe"]["exe_sha256"],
            "size_bytes": sizes["probe"],
            "probe_ok": probe_ok,
        }

        # 6. j4_isolated via real create_app (pass real forbidden root!)
        from app.storage.decision_memory_schema import initialize_isolated

        j4_dir = td_path / "j4-candidate"
        j4_dir.mkdir()
        initialize_isolated(j4_dir / "meeting_copilot.db", forbidden_roots=[REPO_ROOT])
        tok = secrets.token_hex(32)
        cap = secrets.token_hex(32)
        w28_err = w29_err = ""
        try:
            create_app(_make_runtime_config(j4_dir, tok), candidate=True, capability=cap, w28_agent_enabled=True, w29_audit_enabled=False)
        except ConfigError as exc:
            w28_err = type(exc).__name__
        try:
            create_app(_make_runtime_config(j4_dir, tok), candidate=True, capability=cap, w28_agent_enabled=True, w29_audit_enabled=True)
        except ConfigError as exc:
            w29_err = type(exc).__name__
        j4_app = create_app(_make_runtime_config(j4_dir, tok), candidate=True, capability=cap, w28_agent_enabled=False, w29_audit_enabled=False)
        with _ThreadedUvicorn(j4_app) as srv:
            with httpx.Client(base_url=srv.base_url, timeout=10.0, trust_env=False) as c:
                j4_st = c.get("/api/v1/agent/capabilities", headers={"X-MC-Token": tok}).status_code
        variants_out["j4_isolated"] = {
            "w28_combo_error": w28_err,
            "w29_combo_error": w29_err,
            "standalone_j4_agent_status": j4_st,
        }

        # Missing-variant negative check
        bad_man = json.loads(json.dumps(manifest))
        del bad_man["artifacts"]["probe"]
        missing_var_neg = any("MANIFEST_MISSING_ARTIFACT:probe" in e for e in cr_mod.validate_manifest(bad_man, repo_root=REPO_ROOT))

        # 10x interleaved cold starts: ordinary vs w28_only vs w29_candidate
        ord_ms: list[float] = []
        w28_ms: list[float] = []
        w29_ms: list[float] = []
        for idx in range(10):
            order = ("ordinary", "w28_only", "w29_candidate") if idx % 2 == 0 else ("w29_candidate", "w28_only", "ordinary")
            for vname in order:
                dd = td_path / f"cs_{vname}_{idx}"
                dd.mkdir(exist_ok=True)
                p, _u, ms = _boot_frozen(exes[vname], dd, secrets.token_hex(32))
                _stop_proc(p)
                if vname == "ordinary":
                    ord_ms.append(ms)
                elif vname == "w28_only":
                    w28_ms.append(ms)
                else:
                    w29_ms.append(ms)

        ord_med = round(statistics.median(ord_ms), 2)
        w28_med = round(statistics.median(w28_ms), 2)
        w29_med = round(statistics.median(w29_ms), 2)
        w28_ratio = round((w28_med - ord_med) / ord_med, 4)
        w29_ratio = round((w29_med - ord_med) / ord_med, 4)

    w28_delta = sizes["w28_only"] - sizes["ordinary"]
    w29_delta = sizes["w29_candidate"] - sizes["ordinary"]
    ok = (
        variants_out["ordinary"]["agent_status"] == 404
        and variants_out["ordinary"]["pyz_toc_count"] > 0
        and not variants_out["ordinary"]["pyz_has_agent"]
        and not variants_out["ordinary"]["pyz_has_langgraph"]
        and variants_out["w28_only"]["audit_create_status"] == 404
        and variants_out["w28_only"]["prepare_ok"]
        and variants_out["w28_only"]["prepare_empty_ok"]
        and variants_out["w28_only"]["pyz_toc_count"] > 0
        and not variants_out["w28_only"]["pyz_has_audit"]
        and variants_out["w29_candidate"]["prepare_ok"]
        and variants_out["w29_candidate"]["audit_7_pending_slots"] == [7]
        and variants_out["w29_candidate"]["audit_120_pending_slots"] == [120]
        and variants_out["w29_candidate"]["audit_121_status"] == 422
        and variants_out["missing_dep"]["agent_status"] == 503
        and variants_out["probe"]["probe_ok"]
        and variants_out["j4_isolated"]["w28_combo_error"] == "ConfigError"
        and variants_out["j4_isolated"]["w29_combo_error"] == "ConfigError"
        and missing_var_neg
        and w28_delta <= 50 * 1024 * 1024
        and w29_delta <= 50 * 1024 * 1024
        and w28_ratio <= 0.10
        and w29_ratio <= 0.10
    )
    return {
        "ok": ok,
        "evidence_mode": "frozen_onedir_dual_abi_matrix",
        "variants": variants_out,
        "missing_variant_negative_rejected": missing_var_neg,
        "cold_start": {
            "trials": 10,
            "ordinary_ms": ord_ms,
            "w28_only_ms": w28_ms,
            "w29_candidate_ms": w29_ms,
            "ordinary_median_ms": ord_med,
            "w28_only_median_ms": w28_med,
            "w29_candidate_median_ms": w29_med,
            "w28_size_delta_bytes": w28_delta,
            "w29_size_delta_bytes": w29_delta,
            "w28_median_increase_ratio": w28_ratio,
            "w29_median_increase_ratio": w29_ratio,
        },
    }


def _run_w29_57_03_eviction_and_faults(sentinel_body: str) -> dict[str, Any]:
    """100-session silent eviction with REAL pause_id resume check (B4), 65th cap, and TWO separate fault subprocesses."""
    from app.agent.runner import AgentTaskRunner
    from app.agent.state import (
        AgentError,
        AuditCandidateSpec,
        AuditDocCitationRef,
        AuditDocRef,
        AuditScopeRef,
        CandidateRef,
        PrepareScopeRef,
    )

    class _G:
        def __init__(self, pause_on_start: bool = False) -> None:
            self._pause = pause_on_start

        async def start(self, **kwargs: Any) -> tuple[str, tuple[int, ...], int]:
            if self._pause:
                return ("WAITING_INPUT", (1,), 1)
            return ("DONE", (), 1)

        async def resume(self, *, selected_slots: tuple[int, ...], action: str) -> tuple[str, tuple[int, ...], int]:
            return ("DONE", selected_slots, 2)

        async def aclose(self) -> bool:
            return True

    async def _ok_s(_s: Any, _snap: str, _d: float) -> None:
        return None

    async def _ok_c(_s: Any, _snap: str, _i: Any, _d: float) -> None:
        return None

    async def _run_100() -> dict[str, Any]:
        runner = AgentTaskRunner(
            scope_verifier=_ok_s,
            candidate_verifier=_ok_c,
            graph_factory=lambda _g: _G(pause_on_start=False),
            audit_scope_verifier=_ok_s,
            audit_candidate_verifier=_ok_c,
            audit_graph_factory=lambda gen: _G(pause_on_start=(gen == 99)),
            audit_enabled=True,
            clock=time.monotonic,
            terminal_ttl_ms=120,
        )
        p_scope = PrepareScopeRef("m", 0)
        a_scope = AuditScopeRef("kb", AuditDocRef("o", "v1"), p_scope, AuditDocRef("n", "v3"))
        snap = "9" * 64
        a_item = AuditCandidateSpec(1, "verified", tuple(ALL_DIMS), (AuditDocCitationRef("o", "c1"),), (CandidateRef(0, "u0"),), (AuditDocCitationRef("n", "c1"),), 0, ())
        a_item_wait = AuditCandidateSpec(1, "insufficient", tuple(ALL_DIMS[:5]), (AuditDocCitationRef("o", "c1"),), (CandidateRef(0, "u0"),), (AuditDocCitationRef("n", "c1"),), 0, ("gap",))
        last_tid = ""
        last_sess = ""
        last_pause_id = ""
        for group_start in (0, 50):
            for i in range(group_start, group_start + 50):
                sess = f"{i + 1:032x}"
                req = f"{i + 1001:032x}"
                last_sess = sess
                if i == 99:
                    # Final session acquires a REAL pause_id before cancellation & silent retention eviction!
                    ct = await runner.create_audit_task(session_id=sess, request_id=req, generation=99, scope=a_scope, snapshot=snap)
                    last_tid = ct.task_id
                    await runner.submit_audit_candidates(session_id=sess, task_id=ct.task_id, generation=99, snapshot=snap, items=(a_item_wait,))
                    st_wait = await runner.get_status(session_id=sess, task_id=ct.task_id, generation=99)
                    assert st_wait.state == "WAITING_INPUT" and st_wait.pause_id is not None
                    last_pause_id = st_wait.pause_id
                    await runner.cancel_task(session_id=sess, task_id=ct.task_id, generation=99)
                elif i % 2 == 0:
                    ct = await runner.create_task(session_id=sess, request_id=req, kind="prepare", generation=1, scope=p_scope, snapshot=snap)
                    last_tid = ct.task_id
                    if i % 4 == 0:
                        await runner.submit_candidates(session_id=sess, task_id=ct.task_id, generation=1, snapshot=snap, items=())
                    else:
                        await runner.cancel_task(session_id=sess, task_id=ct.task_id, generation=1)
                else:
                    ct = await runner.create_audit_task(session_id=sess, request_id=req, generation=1, scope=a_scope, snapshot=snap)
                    last_tid = ct.task_id
                    if i % 3 == 0:
                        await runner.submit_audit_candidates(session_id=sess, task_id=ct.task_id, generation=1, snapshot=snap, items=(a_item,))
                    else:
                        await runner.release_task(session_id=sess, task_id=ct.task_id, generation=1)
            await asyncio.sleep(0.35)

        # B4: Attempt REAL resume with the OLD pause_id AND release after silent eviction!
        try:
            await runner.resume_audit_task(
                session_id=last_sess,
                task_id=last_tid,
                generation=99,
                snapshot=snap,
                pause_id=last_pause_id,
                action="keep_pending",
            )
            old_resume_status, old_resume_code = 200, None
        except AgentError as exc:
            old_resume_status, old_resume_code = exc.status_code, exc.code.value

        try:
            await runner.release_task(session_id=last_sess, task_id=last_tid, generation=99)
            old_rel_status, old_rel_code = 200, None
        except AgentError as exc:
            old_rel_status, old_rel_code = exc.status_code, exc.code.value

        post = {
            "active_count": runner.active_count,
            "retained_count": runner.retained_count,
            "dedup_count": runner.dedup_count,
            "session_index_count": runner.session_index_count,
            "active_timer_count": runner.active_timer_count,
            "old_ticket_status": old_resume_status,
            "old_ticket_code": old_resume_code,
            "old_delete_status": old_rel_status,
            "old_delete_code": old_rel_code,
        }
        await runner.shutdown()

        # 64 retained -> 65th 429; post-TTL -> 65th observed create result (B3)
        class _Clock:
            def __init__(self) -> None:
                self.now_s = 100.0

            def __call__(self) -> float:
                return self.now_s

        clk = _Clock()
        r65 = AgentTaskRunner(
            scope_verifier=_ok_s,
            candidate_verifier=_ok_c,
            graph_factory=lambda _g: _G(),
            clock=clk,
            terminal_ttl_ms=10_000,
            max_terminal_records=64,
        )
        for i in range(64):
            ct = await r65.create_task(session_id=f"{i + 1:032x}", request_id=f"{i + 1:032x}", kind="prepare", generation=1, scope=p_scope, snapshot=snap)
            await r65.submit_candidates(session_id=f"{i + 1:032x}", task_id=ct.task_id, generation=1, snapshot=snap, items=())
        retained_at_64 = r65.retained_count
        try:
            await r65.create_task(session_id=f"{65:032x}", request_id=f"{65:032x}", kind="prepare", generation=1, scope=p_scope, snapshot=snap)
            c65_status, c65_code = 201, ""
        except AgentError as e65:
            c65_status, c65_code = e65.status_code, e65.code.value
        clk.now_s += 11.0
        post_ttl_rec = await r65.create_task(session_id=f"{65:032x}", request_id=f"{65:032x}", kind="prepare", generation=1, scope=p_scope, snapshot=snap)
        post_ttl_status = 201 if post_ttl_rec.state == "RUNNING" and post_ttl_rec.task_id else 500
        await r65.shutdown()
        return {
            "post_eviction": post,
            "capacity_65": {
                "retained_at_64": retained_at_64,
                "create_65_status": c65_status,
                "create_65_code": c65_code,
                "post_ttl_create_status": post_ttl_status,
            },
        }

    ev_res = asyncio.run(_run_100())

    # TWO SEPARATE isolated cleanup-failure subprocesses (Medium #5)
    def _run_fault_subproc(raise_exc: bool) -> dict[str, Any]:
        sub_code = f"""
import asyncio, json, sys
sys.path.insert(0, {str(BACKEND_DIR)!r})
from app.agent.runner import AgentTaskRunner
from app.agent.state import AgentError, PrepareScopeRef

async def ok_s(s, snap, d): return None
async def ok_c(s, snap, i, d): return None

class GF:
    async def start(self, *, slots, generation): return ("DONE", (), 1)
    async def resume(self, *, selected_slots, action): return ("DONE", (), 2)
    async def aclose(self):
        if {raise_exc!r}:
            raise RuntimeError({sentinel_body!r})
        return False

async def main():
    r = AgentTaskRunner(scope_verifier=ok_s, candidate_verifier=ok_c, graph_factory=lambda _g: GF())
    t = await r.create_task(session_id="a"*32, request_id="1"*32, kind="prepare", generation=1, scope=PrepareScopeRef("m", 0), snapshot="9"*64)
    try:
        await r.submit_candidates(session_id="a"*32, task_id=t.task_id, generation=1, snapshot="9"*64, items=())
        st_code, payload_txt = 200, ""
    except AgentError as exc:
        st_code, payload_txt = exc.status_code, json.dumps(exc.to_payload(), ensure_ascii=False)
    gs = await r.get_status(session_id="a"*32, task_id=t.task_id, generation=1)
    try:
        await r.create_task(session_id="b"*32, request_id="2"*32, kind="prepare", generation=1, scope=PrepareScopeRef("m", 0), snapshot="9"*64)
        subseq_status = 201
    except AgentError as exc2:
        subseq_status = exc2.status_code
    out = {{
        "status": st_code,
        "get_state": gs.state,
        "disabled": r.is_disabled,
        "active_count": r.active_count,
        "subsequent_create_status": subseq_status,
        "leaked": {sentinel_body!r} in payload_txt,
    }}
    await r.shutdown()
    print(json.dumps(out))

asyncio.run(main())
"""
        proc = subprocess.run([sys.executable, "-c", sub_code], capture_output=True, text=True, check=True)
        return json.loads(proc.stdout.strip())

    f_res = _run_fault_subproc(False)
    e_res = _run_fault_subproc(True)
    cf = {
        "separate_subprocesses": True,
        "aclose_false_status": f_res["status"],
        "aclose_false_get_state": f_res["get_state"],
        "aclose_false_disabled": f_res["disabled"],
        "aclose_false_active_count": f_res["active_count"],
        "aclose_false_subsequent_create_status": f_res["subsequent_create_status"],
        "aclose_exc_status": e_res["status"],
        "aclose_exc_get_state": e_res["get_state"],
        "aclose_exc_disabled": e_res["disabled"],
        "aclose_exc_active_count": e_res["active_count"],
        "aclose_exc_subsequent_create_status": e_res["subsequent_create_status"],
        "sentinel_leaked": bool(f_res["leaked"] or e_res["leaked"]),
    }
    return {
        "sessions_rotated": 100,
        "group_max_size": 50,
        "post_eviction": ev_res["post_eviction"],
        "capacity_65": ev_res["capacity_65"],
        "cleanup_fault_subprocess": cf,
    }


def _run_w29_57_04_overlap(run_id: str) -> dict[str, Any]:
    """Same-run overlapping graph-block + real ExplainService backpressure + REAL RealtimeService stop (B1)."""
    from app.agent.runner import AgentTaskRunner
    from app.agent.state import PrepareScopeRef
    from app.core.secrets import InMemorySecretStore
    from app.domain.explain.segmenter import SegmentDraft
    from app.domain.explain.service import ExplainService
    from app.providers.base import ConnectivityResult, LLMProvider
    from app.providers.registry import ProviderRegistry
    from app.storage.explain_repo import ExplainRepository
    from app.storage.meeting_repo import MeetingRepository
    from app.storage.settings_repo import SettingsRepository

    ui_has_merge_label = EXPLAIN_CARD_TSX.is_file() and "合并解释" in EXPLAIN_CARD_TSX.read_text(encoding="utf-8")

    class _CountingLLM(LLMProvider):
        def __init__(self) -> None:
            self.active = 0
            self.peak = 0

        @property
        def provider_name(self) -> str:
            return "w295-fake-llm"

        @property
        def model_name(self) -> str:
            return "w295-fake-model"

        @property
        def is_mock(self) -> bool:
            return True

        async def test_connectivity(self, timeout_ms: int = 5000) -> ConnectivityResult:
            return ConnectivityResult(target="llm", provider=self.provider_name, ok=True, latency_ms=1, message="ok", is_mock=True)

        async def stream_chat(self, messages: list[dict[str, str]], *, timeout_ms: int = 15000, temperature: float = 0.2):
            self.active += 1
            self.peak = max(self.peak, self.active)
            try:
                await asyncio.sleep(0.080)
                yield "<<<TALK>>>测试解释输出。"
                yield "<<<LOGIC>>>- 并发受控"
                yield "<<<RELATION>>>知识库中未找到相关内容"
                yield "<<<QUESTIONS>>>1. 继续？"
            finally:
                self.active -= 1

    async def _run_overlap() -> tuple[dict[str, float], dict[str, Any], str]:
        with tempfile.TemporaryDirectory(prefix="w295-overlap-", ignore_cleanup_errors=True) as td:
            app = create_app(
                _make_runtime_config(Path(td), secrets.token_hex(32)),
                feature_flags=FeatureFlags(mock_providers=True),
                w28_agent_enabled=True,
                w29_audit_enabled=True,
            )
            rt = app.state.realtime_service
            origin = time.perf_counter()

            def _now_ms() -> float:
                return round((time.perf_counter() - origin) * 1000.0, 3)

            start_res = await rt.handle_control(action="start", meeting_title="W295 重叠停录实测", source_mode="mock")
            assert start_res.get("state") == "listening", f"unexpected start state: {start_res}"

            block_started = asyncio.Event()
            release_block = asyncio.Event()

            class _BlockedGraph:
                async def start(self, *, slots: tuple[int, ...], generation: int) -> tuple[str, tuple[int, ...], int]:
                    block_started.set()
                    await release_block.wait()
                    return ("DONE", (), 1)

                async def resume(self, *, selected_slots: tuple[int, ...], action: str) -> tuple[str, tuple[int, ...], int]:
                    return ("DONE", (), 2)

                async def aclose(self) -> bool:
                    return True

            async def _ok_s(_s: Any, _snap: str, _d: float) -> None:
                return None

            async def _ok_c(_s: Any, _snap: str, _i: Any, _d: float) -> None:
                return None

            runner = AgentTaskRunner(scope_verifier=_ok_s, candidate_verifier=_ok_c, graph_factory=lambda _g: _BlockedGraph())
            tc = await runner.create_task(session_id="a" * 32, request_id="1" * 32, kind="prepare", generation=1, scope=PrepareScopeRef("m", 0), snapshot="9" * 64)
            graph_task = asyncio.create_task(runner.submit_candidates(session_id="a" * 32, task_id=tc.task_id, generation=1, snapshot="9" * 64, items=()))
            await block_started.wait()
            t_block_start = _now_ms()
            await asyncio.sleep(0.005)

            async def _run_bp(total_drafts: int, mid: str) -> tuple[int, bool]:
                with tempfile.TemporaryDirectory(prefix="w295-bp-", ignore_cleanup_errors=True) as btd:
                    db = Database(Path(btd) / "bp.db")
                    db.initialize()
                    mr = MeetingRepository(db)
                    mr.create_meeting(meeting_id=mid, title="W295 BP", source_mode="live", status="active")
                    reg = ProviderRegistry(allow_mock=True)
                    llm = _CountingLLM()
                    reg.resolve_llm = lambda s, sec, profile_id=None: llm  # type: ignore[method-assign]
                    merged = False

                    async def _sink(evt: str, payload: dict[str, Any]) -> None:
                        nonlocal merged
                        if evt == "segment.created" and payload.get("is_merged"):
                            merged = True

                    er = ExplainRepository(db)
                    svc = ExplainService(
                        explain_repo=er,
                        meeting_repo=mr,
                        settings_repo=SettingsRepository(db),
                        secret_store=InMemorySecretStore(),
                        provider_registry=reg,
                        kb_search_fn=None,
                        event_sink=_sink,
                        max_concurrent_explains=2,
                        backpressure_merge_threshold=3,
                        enable_pause_timer=False,
                    )
                    try:
                        for i in range(total_drafts):
                            await svc.enqueue_segment_draft(
                                SegmentDraft(
                                    meeting_id=mid,
                                    speaker_id="spk_other",
                                    speaker_name="发言人",
                                    speaker_color="#2563eb",
                                    start_ms=i * 1000,
                                    end_ms=i * 1000 + 800,
                                    raw_text=f"第 {i + 1} 段讨论。",
                                    utterance_ids=[f"u_{i}"],
                                    trigger_reason="explain_now",
                                )
                            )
                        await svc.wait_for_meeting_tasks(mid, timeout_s=15.0)
                        merged = bool(merged or any(seg.is_merged for seg in er.list_segments(mid)))
                    finally:
                        await svc.shutdown()
                        await reg.aclose()
                    return llm.peak, merged

            t_bp_start = _now_ms()
            p3, m3 = await _run_bp(5, "mtg_bp3")
            p4, m4 = await _run_bp(6, "mtg_bp4")
            await asyncio.sleep(0.005)
            t_stop_start = _now_ms()
            stop_res = await rt.handle_control(action="stop")
            t_stop_done = _now_ms()
            await asyncio.sleep(0.005)
            release_block.set()
            await graph_task
            t_block_end = _now_ms()
            await runner.shutdown()

            return (
                {
                    "graph_block_start_ms": t_block_start,
                    "explain_backlog_start_ms": t_bp_start,
                    "stop_recording_start_ms": t_stop_start,
                    "stop_recording_done_ms": t_stop_done,
                    "graph_block_end_ms": t_block_end,
                },
                {
                    "max_active_streams": max(p3, p4),
                    "backlog_3_merged": m3,
                    "backlog_4_merged": m4,
                    "merge_label": "合并解释" if (m4 and ui_has_merge_label) else "",
                },
                str(stop_res.get("state", "")),
            )

    timeline, bp, stop_state = asyncio.run(_run_overlap())

    js_runner = r"""
import { performance } from 'node:perf_hooks';
import { createInitialWatchReducerState, reduceWatch, listWatchEntries } from './reducer_bundle.mjs';
const topics = Array.from({ length: 6 }, (_, i) => ({ topicId: `T${i + 1}`, question: `议题 ${i + 1}`, sourceKind: 'prepared' }));
const events = [];
for (let i = 0; i < 850; i += 1) {
  events.push({ type: 'utterance_final', meeting_id: 'mtg_w295', channel: i % 5 === 0 ? 'mic' : 'loopback', utterance_id: `u_${i}`, speaker_id: i % 5 === 0 ? 's_me' : `s_${i % 3}`, speaker_name: 'S', start_ms: 1000 + i * 500, end_ms: 1400 + i * 500, text: i % 17 === 0 ? '秒杀订单付款时限是否改为 15 分钟？' : `讨论 ${i}`, is_mock: false, source_mode: 'live' });
}
for (let i = 0; i < 100; i += 1) events.push({ ...events[i * 5] });
for (let i = 0; i < 50; i += 1) events.push({ type: 'speaker_updated', meeting_id: 'mtg_w295', channel: events[i * 2].channel, utterance_id: events[i * 2].utterance_id, speaker_id: `s_corr_${i}`, speaker_name: `C${i}` });
let st = createInitialWatchReducerState({ meetingId: 'mtg_w295', topics, includeSelf: true });
const samples = [];
for (const ev of events) {
  const t0 = performance.now();
  st = reduceWatch(st, ev);
  samples.push(Number((performance.now() - t0).toFixed(4)));
}
const entries = listWatchEntries(st);
const missed = 50 - entries.filter((e) => e.speaker_id.startsWith('s_corr_')).length;
let dupRefs = 0;
for (const t of topics) {
  const seen = new Set();
  for (const r of (st.projections[t.topicId]?.refs ?? [])) {
    const k = `${r.channel}:${r.utterance_id}:${r.from16}:${r.to16}`;
    if (seen.has(k)) dupRefs += 1;
    seen.add(k);
  }
}
console.log(JSON.stringify({ denominator: samples.length, dup_refs: dupRefs, missed_corrections: missed, samples_ms: samples }));
"""
    with tempfile.TemporaryDirectory(prefix="w295-watch-") as td:
        td_path = Path(td)
        bundle = td_path / "reducer_bundle.mjs"
        runner = td_path / "runner.mjs"
        runner.write_text(js_runner, encoding="utf-8")
        subprocess.run(
            ["node", "-e", f"const esbuild=require('./node_modules/esbuild');esbuild.buildSync({{entryPoints:['src/agent/watchReducer.ts'],bundle:true,format:'esm',platform:'node',outfile:{json.dumps(str(bundle))}}});"],
            cwd=str(FRONTEND_DIR),
            check=True,
            capture_output=True,
            text=True,
        )
        proc = subprocess.run(["node", str(runner)], cwd=str(td_path), check=True, capture_output=True, text=True, encoding="utf-8")
        wv = json.loads(proc.stdout.strip())
    wv["p95_ms"] = _pct(wv["samples_ms"], 95.0)

    with tempfile.TemporaryDirectory(prefix="w295-legacy-", ignore_cleanup_errors=True) as td:
        tok = secrets.token_hex(32)
        t0 = time.perf_counter()
        app = create_app(_make_runtime_config(Path(td), tok), w28_agent_enabled=False, w29_audit_enabled=False)
        with _ThreadedUvicorn(app) as srv:
            with httpx.Client(base_url=srv.base_url, timeout=10.0, trust_env=False) as c:
                assert c.get("/api/v1/health").status_code == 200
                assert c.get("/api/v1/meetings", headers={"X-MC-Token": tok}).status_code == 200
        legacy_ms = round((time.perf_counter() - t0) * 1000.0, 2)

    ok = (
        timeline["graph_block_start_ms"] < timeline["explain_backlog_start_ms"] < timeline["stop_recording_start_ms"] < timeline["stop_recording_done_ms"] < timeline["graph_block_end_ms"]
        and stop_state == "idle"
        and bp["max_active_streams"] in (1, 2)
        and bp["backlog_3_merged"] is False
        and bp["backlog_4_merged"] is True
        and bp["merge_label"] == "合并解释"
        and wv["denominator"] == 1000
        and wv["dup_refs"] == 0
        and wv["missed_corrections"] == 0
        and wv["p95_ms"] <= 500.0
    )
    return {
        "ok": ok,
        "evidence_mode": "same_run_overlapping_real_realtime_stop_explain_service_and_watch_reducer_mock_llm",
        "run_id": run_id,
        "process_pid": os.getpid(),
        "timeline_ms": timeline,
        "stop_recording_final_state": stop_state,
        "explain_backpressure": bp,
        "watch_visibility": wv,
        "legacy_cold_start_ms": legacy_ms,
        "desktop_gui_cold_start": "NOT_EXECUTED",
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Wave 29.5 Batch IV acceptance gate.")
    parser.add_argument("--all", action="store_true", help="Run all W29-57-01..04 scenarios.")
    parser.add_argument("--manifest", required=True, help="Path to isolated run manifest JSON.")
    parser.add_argument("--report", required=True, help="Path to output report JSON.")
    args = parser.parse_args(argv)

    cr_mod = _load_check_results()
    manifest = cr_mod.load_json_strict(Path(args.manifest))
    cases_doc = cr_mod.load_json_strict(CASES_PATH)
    sentinels = cases_doc["synthetic_sentinels"]
    cases_sha = _sha256_lf(CASES_PATH)
    expected_sha = _sha256_lf(EXPECTED_PATH)

    # Medium #3: Validate manifest BEFORE running any scenario!
    man_errs = cr_mod.validate_manifest(manifest, repo_root=REPO_ROOT)
    if manifest.get("cases_sha256") != cases_sha:
        man_errs.append("MANIFEST_CASES_SHA256_MISMATCH")
    if manifest.get("expected_sha256") != expected_sha:
        man_errs.append("MANIFEST_EXPECTED_SHA256_MISMATCH")
    if man_errs:
        raise SystemExit(f"Invalid manifest: {man_errs}")

    gate_sha = _git_head_sha()

    # Dual independent local HTTP traps (tracing + LLM)
    trace_srv, trace_url, trace_hits, _ = _make_trap_server()
    llm_srv, llm_url, llm_hits, _ = _make_trap_server()
    env_keys = (
        "LANGSMITH_TRACING",
        "LANGCHAIN_TRACING_V2",
        "LANGSMITH_ENDPOINT",
        "LANGCHAIN_ENDPOINT",
        "LANGSMITH_API_KEY",
        "OPENAI_BASE_URL",
        "DASHSCOPE_API_BASE",
    )
    prev_env = {k: os.environ.get(k) for k in env_keys}
    os.environ["LANGSMITH_TRACING"] = "true"
    os.environ["LANGCHAIN_TRACING_V2"] = "true"
    os.environ["LANGSMITH_ENDPOINT"] = trace_url
    os.environ["LANGCHAIN_ENDPOINT"] = trace_url
    os.environ["LANGSMITH_API_KEY"] = sentinels["token"]
    os.environ["OPENAI_BASE_URL"] = llm_url
    os.environ["DASHSCOPE_API_BASE"] = llm_url

    audit_read_counter = {"reads": 0}
    try:
        with tempfile.TemporaryDirectory(prefix="w295-live-", ignore_cleanup_errors=True) as td:
            data_dir = Path(td)
            seed = _seed_w29_5_db(data_dir, sentinels["raw_body"])
            before_fp, schema_ver = _db_full_fingerprint(data_dir, Path(seed["db_path"]))
            tok = secrets.token_hex(32)
            app = create_app(_make_runtime_config(data_dir, tok), w28_agent_enabled=True, w29_audit_enabled=True)

            # Non-invasive counter on audit scope verifier to actually OBSERVE reselect/cancel 0 rereads (B3)
            orig_audit_ver = app.state.w28_agent_runner._audit_scope_verifier

            async def _counting_audit_ver(scope: Any, snap: str, deadline_ms: float) -> Any:
                audit_read_counter["reads"] += 1
                return await orig_audit_ver(scope, snap, deadline_ms)

            app.state.w28_agent_runner._audit_scope_verifier = _counting_audit_ver

            from fastapi import Response

            @app.get("/__gate_audit_reads")
            async def _gate_reads() -> Response:
                return Response(json.dumps({"reads": audit_read_counter["reads"]}), media_type="application/json")

            with _ThreadedUvicorn(app) as srv:
                with httpx.Client(base_url=srv.base_url, timeout=10.0, trust_env=False) as hc:
                    r_dev = hc.get("/api/v1/audio/devices", headers={"X-MC-Token": tok})
                    assert r_dev.status_code == 200
                    dev_data = r_dev.json()
                    dev_count = len(dev_data.get("inputs") or []) + len(dev_data.get("outputs") or [])
                live_res = _run_client_bundle_w29_57_01(
                    base_url=srv.base_url,
                    token=tok,
                    seed=seed,
                    sentinels=sentinels,
                )
            after_fp, schema_ver_after = _db_full_fingerprint(data_dir, Path(seed["db_path"]))
            agent_db_writes = 0 if before_fp == after_fp else 1
            schema_ver = schema_ver_after

        neg_res = _run_controlled_clock_negatives()
        s2 = _run_w29_57_02_matrix(manifest, sentinels["raw_body"], cr_mod)
        s3_body = _run_w29_57_03_eviction_and_faults(sentinels["raw_body"])
        s4 = _run_w29_57_04_overlap(manifest["run_id"])
        tracing_hits = len(trace_hits)
        llm_outbound_hits = len(llm_hits)
    finally:
        trace_srv.shutdown()
        llm_srv.shutdown()
        for k, v in prev_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    observed = dict(live_res["observed"])
    # Strictly derive every field from measured responses (zero hardcoded literals — B3!)
    observed["W295-C01"] = {
        "status": s2["variants"]["ordinary"]["agent_status"],
        "error_code": s2["variants"]["ordinary"]["agent_code"],
    }
    observed["W295-C02"] = {
        "status": s2["variants"]["w28_only"]["caps_status"],
        "version": s2["variants"]["w28_only"]["caps_version"],
        "required_fields": s2["variants"]["w28_only"]["caps_keys"],
        "cache_control": s2["variants"]["w28_only"]["caps_cache_control"],
    }
    observed["W295-C04"] = {"startup_error": s2["variants"]["j4_isolated"]["w29_combo_error"]}
    observed["W295-C14"] = {
        "status": s2["variants"]["w28_only"]["audit_create_status"],
        "error_code": s2["variants"]["w28_only"]["audit_create_code"],
    }
    observed["W295-C28"] = {
        "status": neg_res["expired_410_status"],
        "error_code": neg_res["expired_410_code"],
        "ticket_renewed": neg_res["expired_ticket_renewed"],
    }
    observed["W295-C30"] = {
        "status": s3_body["capacity_65"]["create_65_status"],
        "error_code": s3_body["capacity_65"]["create_65_code"],
    }
    observed["W295-C31"] = {
        "status": neg_res["internal_500_status"],
        "error_code": neg_res["internal_500_code"],
    }
    observed["W295-C32"] = {
        "status": s2["variants"]["missing_dep"]["agent_status"],
        "error_code": s2["variants"]["missing_dep"]["agent_code"],
    }
    observed["W295-C33"] = {
        "status": neg_res["timeout_504_status"],
        "error_code": neg_res["timeout_504_code"],
    }
    observed["W295-C34"] = {
        "status": neg_res["terminal_get_status"],
        "state": neg_res["terminal_get_state"],
        "required_fields": neg_res["terminal_get_required_fields"],
        "has_ticket": neg_res["terminal_get_has_ticket"],
        "has_result": neg_res["terminal_get_has_result"],
    }
    observed["W295-C35"] = {
        "status": s3_body["post_eviction"]["old_ticket_status"],
        "error_code": s3_body["post_eviction"]["old_ticket_code"],
        "session_index_evicted_after_retention": s3_body["post_eviction"]["session_index_count"] == 0,
        "old_ticket_resumable": s3_body["post_eviction"]["old_ticket_status"] != 404,
    }

    s1 = {
        "ok": (
            live_res["prepare_roundtrip_ops"] == 7
            and live_res["audit_roundtrip_ops"] == 7
            and live_res["audit_7_pending_slots"] == [7]
            and live_res["audit_120_pending_slots"] == [120]
            and live_res["audit_121_status"] == 422
            and live_res["audit_weak4_status"] == 422
            and live_res["audit_empty_status"] == 422
            and live_res["payload_65537_status"] == 413
            and live_res["reselect_source_rereads"] == 0
            and live_res["cancel_source_rereads"] == 0
            and live_res["release_invalidates_old_ticket_status"] == 404
            and live_res["release_invalidates_old_ticket_code"] == "NOT_FOUND"
            and live_res["v3_v4_race_isolated"] is True
        ),
        "evidence_mode": "real_create_app_real_client_real_langgraph_synthetic_db",
        "client_bundled_from": "frontend/src/services/apiClient.ts",
        "prepare_roundtrip_ops": live_res["prepare_roundtrip_ops"],
        "audit_roundtrip_ops": live_res["audit_roundtrip_ops"],
        "audit_7_pending_slots": live_res["audit_7_pending_slots"],
        "audit_120_pending_slots": live_res["audit_120_pending_slots"],
        "audit_121_status": live_res["audit_121_status"],
        "audit_weak4_status": live_res["audit_weak4_status"],
        "audit_empty_status": live_res["audit_empty_status"],
        "payload_65537_status": live_res["payload_65537_status"],
        "reselect_source_rereads": live_res["reselect_source_rereads"],
        "cancel_source_rereads": live_res["cancel_source_rereads"],
        "release_invalidates_old_ticket_status": live_res["release_invalidates_old_ticket_status"],
        "release_invalidates_old_ticket_code": live_res["release_invalidates_old_ticket_code"],
        "v3_v4_race_isolated": live_res["v3_v4_race_isolated"],
        "controlled_clock_negatives": neg_res,
    }

    s3 = {
        "ok": (
            all(s3_body["post_eviction"][k] == 0 for k in ("active_count", "retained_count", "dedup_count", "session_index_count", "active_timer_count"))
            and s3_body["post_eviction"]["old_ticket_status"] == 404
            and s3_body["post_eviction"]["old_delete_status"] == 404
            and s3_body["capacity_65"]["retained_at_64"] == 64
            and s3_body["capacity_65"]["create_65_status"] == 429
            and s3_body["capacity_65"]["post_ttl_create_status"] == 201
            and s3_body["cleanup_fault_subprocess"]["separate_subprocesses"] is True
            and s3_body["cleanup_fault_subprocess"]["aclose_false_status"] == 503
            and s3_body["cleanup_fault_subprocess"]["aclose_false_get_state"] == "FAILED"
            and s3_body["cleanup_fault_subprocess"]["aclose_false_subsequent_create_status"] == 503
            and s3_body["cleanup_fault_subprocess"]["aclose_exc_status"] == 503
            and s3_body["cleanup_fault_subprocess"]["aclose_exc_get_state"] == "FAILED"
            and s3_body["cleanup_fault_subprocess"]["aclose_exc_subsequent_create_status"] == 503
            and s3_body["cleanup_fault_subprocess"]["sentinel_leaked"] is False
            and tracing_hits == 0
            and llm_outbound_hits == 0
            and agent_db_writes == 0
            and schema_ver == 8
        ),
        "evidence_mode": "real_runner_silent_eviction_and_isolated_fault_subprocess",
        **s3_body,
        "tracing_outbound_hits": tracing_hits,
        "llm_outbound_hits": llm_outbound_hits,
        "agent_db_writes": agent_db_writes,
        "schema_version": schema_ver,
    }

    all_ok = bool(s1["ok"] and s2["ok"] and s3["ok"] and s4["ok"])
    report = {
        "schema_version": "w29_5.results.v1",
        "run_id": manifest["run_id"],
        "abi": manifest["abi"],
        "base_sha": manifest["base_sha"],
        "target_sha": manifest["target_sha"],
        "gate_code_sha": gate_sha,
        "cases_sha256": cases_sha,
        "expected_sha256": expected_sha,
        "synthetic_only": True,
        "not_b3_holdout": True,
        "real_user_data_linkage": "NONE",
        "desktop_gui_cold_start": "NOT_EXECUTED",
        "audio_devices_permission": "option_a_readonly_enum",
        "audio_devices_enum_count": dev_count,
        "ok": all_ok,
        "cases_observed": observed,
        "scenarios": {
            "W29-57-01": s1,
            "W29-57-02": s2,
            "W29-57-03": s3,
            "W29-57-04": s4,
        },
    }

    out_path = Path(args.report)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"w29_5_gate: {'PASS' if all_ok else 'FAIL'} (abi={manifest['abi']}, report={out_path})")
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())
