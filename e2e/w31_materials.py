"""End-to-end Wave 31 read-range isolation & live HTTP `kind="validation"` check (`M31-INT-001`, `W31-07-04`).

Standalone executable verification (`python -X utf8 e2e/w31_materials.py`) using a
temporary isolated directory and temporary SQLite database (`create_app(..., w31_validation_enabled=True)`):
1. Desktop material read-range differential via bundled `frontend/electron/agentMaterial.ts`:
   - Only explicitly selected & approved `.ts`/`.py` temp files are read (`openSync`/`readSync`).
   - Unauthorized decoy files in the SAME directory and a SEPARATE directory have 0 reads and 0 matches.
   - Verifies TOCTOU tampering returns `stale` and `revoke` returns `revoked`.
2. Cross-end TypeScript (`ValidationFlow.tsx` + `testCases.ts` + `impact.ts`) + Python (`create_app`)
   live HTTP `kind="validation"` lifecycle:
   - `GET /api/v1/agent/capabilities` (`w31.1`, 14 keys, no `local_files`)
   - `POST /api/v1/agent/tasks`, `POST /candidates`, `GET /status`, `POST /resume` (`keep_pending` & `cancel`)
   - Asserts 0 bytes of code snippets, filenames, local paths, `grantId`, or `materialRef` in
     backend requests, responses, checkpoints, or logs.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = REPO_ROOT / "backend"
FRONTEND_DIR = REPO_ROOT / "frontend"
ESBUILD_BIN = FRONTEND_DIR / "node_modules" / "esbuild" / "bin" / "esbuild"

if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import httpx  # noqa: E402

from app.agent.scope import (  # noqa: E402
    _build_doc_projection,
    _sha256_utf8_text,
    compute_w31_canonical_digest,
)
from app.core.config import RuntimeConfig  # noqa: E402
from app.main import create_app  # noqa: E402
from app.storage.database import Database  # noqa: E402
from app.storage.kb_repo import KBRepository  # noqa: E402

TOKEN = "w31-materials-e2e-token-" + "a" * 32
SESS_A = "a" * 32
REQ_1 = "1" * 32
REQ_2 = "2" * 32

TS_CODE_SENTINEL = "AUTH_TS_CODE_SENTINEL_3101"
PY_CODE_SENTINEL = "AUTH_PY_CODE_SENTINEL_3102"
DECOY_SIBLING_SENTINEL = "DECOY_SIBLING_CODE_SENTINEL_3103"
DECOY_KEY_SENTINEL = "DECOY_SECRET_KEY_SENTINEL_3104"
DECOY_OTHER_SENTINEL = "DECOY_OTHER_DIR_SENTINEL_3105"
UNSELECTED_DOC_SENTINEL = "UNSELECTED_KB_DOC_SENTINEL_3106"


class _LogCaptureHandler(logging.Handler):
    def __init__(self) -> None:
        super().__init__(level=logging.DEBUG)
        self.lines: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        try:
            self.lines.append(self.format(record))
        except Exception:
            self.lines.append(str(record.msg))


def _clear_proxy_env() -> None:
    for key in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
        os.environ.pop(key, None)


def _run_node_material_and_ts_probe(tmp_root: Path, fixture_payload: dict[str, Any]) -> dict[str, Any]:
    """Bundle `agentMaterial.ts`, `ValidationFlow.tsx`, `testCases.ts`, and `impact.ts` and run in Node."""
    if not ESBUILD_BIN.exists():
        raise RuntimeError(f"esbuild binary not found at {ESBUILD_BIN}")

    auth_dir = tmp_root / "auth_dir"
    other_dir = tmp_root / "other_dir"
    bundle_dir = tmp_root / "bundle"
    auth_dir.mkdir(parents=True, exist_ok=True)
    other_dir.mkdir(parents=True, exist_ok=True)
    bundle_dir.mkdir(parents=True, exist_ok=True)

    order_close_ts = auth_dir / "orderClose.ts"
    payment_gate_py = auth_dir / "paymentGate.py"
    decoy_sibling_ts = auth_dir / "decoySibling.ts"
    decoy_secret_key = auth_dir / "decoySecret.key"
    decoy_other_ts = other_dir / "decoyOtherDir.ts"

    order_close_ts.write_text(
        "\n".join(
            [
                f"// {TS_CODE_SENTINEL}",
                "export const NORMAL_ORDER_TIMEOUT_MINUTES = 30;",
                "export const SECKILL_ORDER_TIMEOUT_MINUTES = 15;",
                "export async function closeExpiredSeckillOrder(orderId: string) {",
                "  const payStatus = await queryPaymentStatus(orderId);",
                "  if (payStatus === 'paid') return 'keep_order';",
                "  if (payStatus === 'unpaid') {",
                "    await releaseInventory(orderId);",
                "  }",
                "  return 'closed';",
                "}",
            ]
        ),
        encoding="utf-8",
    )
    payment_gate_py.write_text(
        "\n".join(
            [
                f"# {PY_CODE_SENTINEL}",
                "def check_seckill_order_payment(order_id: str) -> str:",
                "    timeout_minutes = 15",
                "    status = query_payment_status(order_id)",
                "    return status",
            ]
        ),
        encoding="utf-8",
    )
    decoy_sibling_ts.write_text(
        "\n".join(
            [
                f"// {DECOY_SIBLING_SENTINEL}",
                "export const SECKILL_ORDER_TIMEOUT_MINUTES = 99;",
                "export async function siblingDecoy(orderId: string) {",
                "  await queryPaymentStatus(orderId);",
                "  await releaseInventory(orderId);",
                "}",
            ]
        ),
        encoding="utf-8",
    )
    decoy_secret_key.write_text(f"-----BEGIN PRIVATE KEY-----\n{DECOY_KEY_SENTINEL}\n", encoding="utf-8")
    decoy_other_ts.write_text(
        "\n".join(
            [
                f"// {DECOY_OTHER_SENTINEL}",
                "export const NORMAL_ORDER_TIMEOUT_MINUTES = 77;",
                "export async function otherDirDecoy(orderId: string) {",
                "  await releaseInventory(orderId);",
                "}",
            ]
        ),
        encoding="utf-8",
    )

    desk_entry = bundle_dir / "desk_entry.ts"
    desk_entry.write_text(
        f"export {{ AgentMaterialHost }} from {json.dumps((FRONTEND_DIR / 'electron/agentMaterial.ts').as_posix())};\n",
        encoding="utf-8",
    )
    fe_entry = bundle_dir / "fe_entry.ts"
    fe_entry.write_text(
        "\n".join(
            [
                f"export {{ computeValidationCanonicalDigest }} from {json.dumps((FRONTEND_DIR / 'src/agent/ValidationFlow.tsx').as_posix())};",
                f"export {{ buildBenchmarkTestCases }} from {json.dumps((FRONTEND_DIR / 'src/review/agent/testCases.ts').as_posix())};",
                f"export {{ evaluateImpactAssessment }} from {json.dumps((FRONTEND_DIR / 'src/review/agent/impact.ts').as_posix())};",
            ]
        ),
        encoding="utf-8",
    )

    desk_bundle = bundle_dir / "desk_bundle.cjs"
    fe_bundle = bundle_dir / "fe_bundle.mjs"

    for entry_file, out_file, fmt in (
        (desk_entry, desk_bundle, "cjs"),
        (fe_entry, fe_bundle, "esm"),
    ):
        proc = subprocess.run(
            [
                "node",
                str(ESBUILD_BIN),
                str(entry_file),
                "--bundle",
                "--platform=node",
                f"--format={fmt}",
                f"--outfile={out_file}",
                "--jsx=automatic",
                "--define:import.meta.env.MODE=\"\\\"w31\\\"\"",
                "--external:electron",
                "--log-level=error",
            ],
            cwd=str(FRONTEND_DIR),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        if proc.returncode != 0:
            raise RuntimeError(f"esbuild failed for {entry_file.name}:\n{proc.stderr}\n{proc.stdout}")

    input_json = bundle_dir / "input.json"
    input_json.write_text(
        json.dumps(
            {
                "authDir": str(auth_dir),
                "otherDir": str(other_dir),
                "authorizedFiles": [str(order_close_ts), str(payment_gate_py)],
                "decoyFiles": [str(decoy_sibling_ts), str(decoy_secret_key), str(decoy_other_ts)],
                "orderClosePath": str(order_close_ts),
                "paymentGatePath": str(payment_gate_py),
                "fixture": fixture_payload,
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    runner_mjs = bundle_dir / "run_probe.mjs"
    runner_mjs.write_text(
        r"""
import fs from 'node:fs';
import { createRequire } from 'node:module';
import path from 'node:path';
import { webcrypto } from 'node:crypto';

if (!globalThis.crypto) {
  globalThis.crypto = webcrypto;
}

const require = createRequire(import.meta.url);
const { AgentMaterialHost } = require('./desk_bundle.cjs');
const {
  computeValidationCanonicalDigest,
  buildBenchmarkTestCases,
  evaluateImpactAssessment,
} = await import('./fe_bundle.mjs');

const cfg = JSON.parse(fs.readFileSync('./input.json', 'utf-8'));

// 1. Compute TS w31.1 digest, test suite, and candidates.
const fixture = cfg.fixture;
const digestRes = await computeValidationCanonicalDigest({
  kb_id: fixture.kb_id,
  old_doc: fixture.old_doc,
  meeting: fixture.meeting,
  utterances: fixture.utterances,
  new_doc: fixture.new_doc,
});
const suite = buildBenchmarkTestCases({
  oldDoc: fixture.old_doc,
  meetingUtterances: fixture.utterance_inputs,
  newDoc: fixture.new_doc,
  draftVersion: 'v4',
});
const candidates = suite.toCandidates();

// 2. Instrument fsOps around AgentMaterialHost to track EVERY lstat/realpath/open/read path.
const normPath = (p) => path.resolve(p).toLowerCase();
const openEvents = [];
const readEvents = [];
const lstatEvents = [];
const fdToPath = new Map();

const spyFsOps = {
  lstatSync(p) {
    lstatEvents.push(normPath(p));
    return fs.lstatSync(p);
  },
  realpathSyncNative(p) {
    return fs.realpathSync.native(p);
  },
  openSync(p, flags) {
    const fd = fs.openSync(p, flags);
    const np = normPath(p);
    openEvents.push(np);
    fdToPath.set(fd, np);
    return fd;
  },
  fstatSync(fd) {
    return fs.fstatSync(fd);
  },
  readSync(fd, buf, off, len, pos) {
    const p = fdToPath.get(fd) || '';
    if (p) readEvents.push(p);
    return fs.readSync(fd, buf, off, len, pos);
  },
  closeSync(fd) {
    fdToPath.delete(fd);
    return fs.closeSync(fd);
  },
  O_RDONLY: fs.constants.O_RDONLY,
};

const MAIN_URL = 'file:///app/dist/index.html';
const fakeWin = {
  isDestroyed: () => false,
  isFocused: () => true,
  webContents: {
    mainFrame: { url: MAIN_URL },
    getURL: () => MAIN_URL,
  },
};
const fakeEvent = {
  sender: fakeWin.webContents,
  senderFrame: fakeWin.webContents.mainFrame,
};

let currentDialogPaths = cfg.authorizedFiles;
const host = new AgentMaterialHost({
  getMainWindow: () => fakeWin,
  distIndexUrl: MAIN_URL,
  showOpenDialog: async () => ({ canceled: false, filePaths: currentDialogPaths }),
  fsOps: spyFsOps,
});

// Step A: pick inspects ONLY dialog-selected candidate files (0 decoy opens/reads, 0 code returned)
const pickRes = await host.pick(fakeEvent, {
  scopeSnapshot: digestRes.snapshot,
  purpose: 'impact_check',
});
const opensDuringPick = [...openEvents];
const readsDuringPick = [...readEvents];

// Step B: authorize ONLY the two approved files
const authRes = host.authorize(fakeEvent, {
  pickToken: pickRes.pickToken,
  scopeSnapshot: digestRes.snapshot,
  approvedPreviewIds: pickRes.files.map((f) => f.previewId),
});
const opensAfterAuth = [...openEvents];
const readsAfterAuth = [...readEvents];

// Step C: match
const matchRes = host.match(fakeEvent, {
  grantId: authRes.grantId,
  scopeSnapshot: digestRes.snapshot,
  categories: ['timeout_constant', 'payment_status_query', 'inventory_release'],
});
const opensAfterMatch = [...openEvents];
const readsAfterMatch = [...readEvents];

// Evaluate local impact assessment (stays purely in frontend, never sent to backend)
const expectedMaterialRefs = authRes.files.map((f) => f.materialRef);
const expectedMaterialRefByName = Object.fromEntries(
  authRes.files.map((f) => [f.displayName, f.materialRef]),
);
const impact = evaluateImpactAssessment({
  evidenceContext: suite.evidenceContext,
  cases: suite.cases,
  draftVersion: 'v4',
  snapshotKey: digestRes.snapshot,
  materialStatus: 'authorized',
  matchedFiles: matchRes.files,
  targetObjectScope: { expectedMaterialRefs, expectedMaterialRefByName },
});

// Step D: TOCTOU tamper -> match must return stale
fs.appendFileSync(cfg.orderClosePath, '\n// tampered after grant\n', 'utf-8');
const toctouRes = host.match(fakeEvent, {
  grantId: authRes.grantId,
  scopeSnapshot: digestRes.snapshot,
  categories: ['timeout_constant'],
});

// Step E: fresh authorize on paymentGate.py -> revoke -> match must return revoked
currentDialogPaths = [cfg.paymentGatePath];
const pick2 = await host.pick(fakeEvent, {
  scopeSnapshot: digestRes.snapshot,
  purpose: 'impact_check',
});
const auth2 = host.authorize(fakeEvent, {
  pickToken: pick2.pickToken,
  scopeSnapshot: digestRes.snapshot,
  approvedPreviewIds: pick2.files.map((f) => f.previewId),
});
const revokeRes = host.revoke(fakeEvent, { grantId: auth2.grantId });
const afterRevokeMatch = host.match(fakeEvent, {
  grantId: auth2.grantId,
  scopeSnapshot: digestRes.snapshot,
  categories: ['payment_status_query'],
});

console.log(JSON.stringify({
  snapshot: digestRes.snapshot,
  determinableCount: suite.metrics.determinableCount,
  pendingCount: suite.metrics.pendingSupplementCount,
  candidates,
  pickRes,
  authRes,
  matchRes,
  impactSummary: impact.summary,
  toctouRes,
  revokeRes,
  afterRevokeMatch,
  opensDuringPick,
  readsDuringPick,
  opensAfterAuth,
  readsAfterAuth,
  opensAfterMatch,
  readsAfterMatch,
  decoyPathsNorm: cfg.decoyFiles.map(normPath),
  authPathsNorm: cfg.authorizedFiles.map(normPath),
}));
""",
        encoding="utf-8",
    )

    run_proc = subprocess.run(
        ["node", str(runner_mjs)],
        cwd=str(bundle_dir),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if run_proc.returncode != 0:
        raise RuntimeError(f"node probe failed:\n{run_proc.stderr}\n{run_proc.stdout}")

    return json.loads(run_proc.stdout.strip().splitlines()[-1])


def _seed_isolated_db(data_dir: Path) -> dict[str, Any]:
    """Seed temporary isolated SQLite DB with KB, old/new docs, unselected doc, and live ended meeting."""
    db_path = data_dir / "meeting_copilot.db"
    db = Database(db_path)
    db.initialize()
    kb_repo = KBRepository(db)

    kb_id = "kb_w31_e2e"
    old_doc_id = "doc_w31_v1"
    new_doc_id = "doc_w31_v4"
    unselected_doc_id = "doc_w31_unselected"
    meeting_id = "mtg_w31_e2e"
    started_at = "2026-12-28T14:00:00+08:00"
    ended_at = "2026-12-28T14:30:00+08:00"

    kb_repo.create_kb(
        kb_id=kb_id,
        name="W31 E2E 订单规范库",
        description="Isolated temp E2E KB",
        embedding_provider="qwen",
        embedding_model="text-embedding-v3",
        embedding_dim=1024,
    )

    old_chunks = [
        ("chk_old_1", "1.1 普通订单超时", "普通订单自下单创建起满 30 分钟（>= 30 分钟）确认未付则允许关闭订单。"),
        ("chk_old_2", "1.2 已付款保护", "到达超时节点时若已付款成功（paid），优先保留订单，禁止关闭。"),
        ("chk_old_3", "1.3 关单前查支付", "关单前必须先查询支付结果，本次秒杀订单确认未付满 15 分钟（>= 15 分钟）允许关单并释放库存。"),
    ]
    new_chunks = [
        ("chk_new_1", "2.1 普通与秒杀规则", "本次秒杀订单自下单创建起满 15 分钟（>= 15 分钟）允许关单；普通订单保持满 30 分钟（>= 30 分钟）未付关闭。"),
        ("chk_new_2", "2.2 关单前查支付与已付保护", "关单前先查支付结果：已付款订单（paid）保留订单禁止关闭；支付结果未知（payment_unknown）禁止直接关单，待补重试规则；确认未付则关单并在成功后释放库存。"),
    ]
    unselected_chunks = [
        ("chk_unselected_1", "9.9 未选文档", f"未选中文档哨兵 {UNSELECTED_DOC_SENTINEL}"),
    ]

    for doc_id, fname, ver, chunks in (
        (old_doc_id, "prd_v1.md", "v1", old_chunks),
        (new_doc_id, "prd_v4.md", "v4", new_chunks),
        (unselected_doc_id, "prd_unselected.md", "v99", unselected_chunks),
    ):
        kb_repo.save_document_with_chunks(
            doc_id=doc_id,
            kb_id=kb_id,
            filename=fname,
            version=ver,
            file_ext=".md",
            file_size=512,
            file_path="",
            content_md=f"# {fname}",
            status="ready",
            error_message="",
            enabled=True,
            chunks=[(cid, idx, hp, txt, len(txt)) for idx, (cid, hp, txt) in enumerate(chunks, start=1)],
        )

    utts = [
        ("utt_w31_1", "loopback", "spk_pm", "产品经理", 1000, 3000, "提议本次秒杀订单超时时间改为 15 分钟未付关闭。"),
        ("utt_w31_2", "mic", "spk_me", "研发", 3500, 6000, "确认只针对本次秒杀订单改为 15 分钟，普通订单仍然保持 30 分钟吗？"),
        ("utt_w31_3", "loopback", "spk_pm", "产品经理", 6500, 9000, "确认，普通订单保持 30 分钟，仅本次秒杀自下单创建起满 15 分钟触发关单，且关单前必须先查支付结果，已付款优先保留，确认未付关单后释放库存。"),
    ]

    with db.connection() as conn:
        for sid, sname, role, color in (
            ("spk_pm", "产品经理", "other", "#2563eb"),
            ("spk_me", "研发", "self", "#059669"),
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
            (meeting_id, "W31 订单超时评审主会", json.dumps([kb_id]), started_at, ended_at, "2026-12-28T06:00:00Z"),
        )
        for uid, ch, sid, _sname, s_ms, e_ms, txt in utts:
            conn.execute(
                """
                INSERT INTO utterances(id, meeting_id, speaker_id, channel, text, start_ms, end_ms, speaker_confidence, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, 1.0, ?)
                """,
                (uid, meeting_id, sid, ch, txt, s_ms, e_ms, started_at),
            )

    old_chunk_objs = [{"chunk_id": cid, "heading_path": hp, "content": txt} for cid, hp, txt in old_chunks]
    new_chunk_objs = [{"chunk_id": cid, "heading_path": hp, "content": txt} for cid, hp, txt in new_chunks]
    old_proj, _, _ = _build_doc_projection(old_doc_id, "v1", old_chunk_objs)
    new_proj, _, _ = _build_doc_projection(new_doc_id, "v4", new_chunk_objs)
    m_rows = [
        [idx, uid, sid, s_ms, e_ms, _sha256_utf8_text(txt)]
        for idx, (uid, _ch, sid, _sname, s_ms, e_ms, txt) in enumerate(utts)
    ]
    py_digest = compute_w31_canonical_digest(
        kb_id=kb_id,
        old_doc_proj=old_proj,
        meeting_proj=[
            meeting_id,
            0,
            "W31 订单超时评审主会",
            "2026-12-28T06:00:00.000Z",
            "2026-12-28T06:30:00.000Z",
            len(m_rows),
            m_rows,
        ],
        new_doc_proj=new_proj,
    )

    return {
        "kb_id": kb_id,
        "old_doc": {"doc_id": old_doc_id, "version": "v1", "chunks": old_chunk_objs},
        "new_doc": {"doc_id": new_doc_id, "version": "v4", "chunks": new_chunk_objs},
        "meeting": {
            "meeting_id": meeting_id,
            "offset": 0,
            "title": "W31 订单超时评审主会",
            "started_at": started_at,
            "ended_at": ended_at,
        },
        "utterances": [
            {
                "utterance_id": uid,
                "meeting_id": meeting_id,
                "speaker_id": sid,
                "speaker_name": sname,
                "channel": ch,
                "start_ms": s_ms,
                "end_ms": e_ms,
                "text": txt,
                "is_mock": False,
            }
            for uid, ch, sid, sname, s_ms, e_ms, txt in utts
        ],
        "utterance_inputs": [
            {
                "utterance_id": uid,
                "speaker_name": sname,
                "text": txt,
                "start_ms": s_ms,
                "end_ms": e_ms,
                "row": idx,
                "row_index": idx,
            }
            for idx, (uid, _ch, _sid, sname, s_ms, e_ms, txt) in enumerate(utts)
        ],
        "python_digest": py_digest,
    }


async def _drive_validation_http_lifecycle(
    data_dir: Path,
    fixture: dict[str, Any],
    ts_probe: dict[str, Any],
) -> dict[str, Any]:
    cfg = RuntimeConfig(
        host="127.0.0.1",
        port=0,
        auth_token=TOKEN,
        data_dir=data_dir,
        runtime_profile="development",
    )
    app = create_app(
        cfg,
        w28_agent_enabled=True,
        w29_audit_enabled=True,
        w30_lineage_enabled=True,
        w31_validation_enabled=True,
    )

    log_handler = _LogCaptureHandler()
    root_logger = logging.getLogger()
    root_logger.addHandler(log_handler)

    captured_requests: list[dict[str, Any]] = []
    captured_responses: list[dict[str, Any]] = []
    checkpoint_dumps: list[str] = []

    def headers(gen: int | None = None) -> dict[str, str]:
        h = {"X-MC-Token": TOKEN, "X-MC-Agent-Session": SESS_A}
        if gen is not None:
            h["X-MC-Agent-Generation"] = str(gen)
        return h

    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://127.0.0.1",
        ) as client:
            # 1. GET /capabilities
            r_cap = await client.get("/api/v1/agent/capabilities", headers={"X-MC-Token": TOKEN})
            assert r_cap.status_code == 200, f"expected 200 capabilities, got {r_cap.status_code}: {r_cap.text}"
            cap_json = r_cap.json()
            assert cap_json["version"] == "w31.1"
            assert len(cap_json) == 14
            assert "local_files" not in cap_json
            captured_responses.append({"endpoint": "GET /capabilities", "body": cap_json})

            # 2. POST /tasks (kind="validation")
            create_body = {
                "request_id": REQ_1,
                "kind": "validation",
                "generation": 1,
                "scope": {
                    "kb_id": fixture["kb_id"],
                    "old_doc": {"doc_id": fixture["old_doc"]["doc_id"], "version": "v1"},
                    "meeting": {"meeting_id": fixture["meeting"]["meeting_id"], "offset": 0},
                    "new_doc": {"doc_id": fixture["new_doc"]["doc_id"], "version": "v4"},
                },
                "snapshot": ts_probe["snapshot"],
            }
            captured_requests.append({"endpoint": "POST /tasks", "body": create_body})
            r_create = await client.post("/api/v1/agent/tasks", headers=headers(), json=create_body)
            assert r_create.status_code == 201, f"POST /tasks failed: {r_create.status_code} {r_create.text}"
            created = r_create.json()
            captured_responses.append({"endpoint": "POST /tasks", "body": created})
            task_id = created["task_id"]

            # 3. POST /candidates (opaque business candidates from TS `toValidationCandidates()`)
            cand_body = {
                "generation": 1,
                "snapshot": ts_probe["snapshot"],
                "items": ts_probe["candidates"],
            }
            captured_requests.append({"endpoint": "POST /candidates", "body": cand_body})
            r_cand = await client.post(
                f"/api/v1/agent/tasks/{task_id}/candidates",
                headers=headers(),
                json=cand_body,
            )
            assert r_cand.status_code == 200, f"POST /candidates failed: {r_cand.status_code} {r_cand.text}"
            cand_json = r_cand.json()
            assert cand_json["state"] == "WAITING_INPUT"
            captured_responses.append({"endpoint": "POST /candidates", "body": cand_json})

            # 4. GET /tasks/{task_id} -> WAITING_INPUT + inspect LangGraph checkpoint
            r_status = await client.get(f"/api/v1/agent/tasks/{task_id}", headers=headers(gen=1))
            assert r_status.status_code == 200
            status_json = r_status.json()
            assert status_json["state"] == "WAITING_INPUT"
            assert len(status_json["slots"]) >= 1
            captured_responses.append({"endpoint": "GET /status", "body": status_json})

            runner = app.state.w28_agent_runner
            for rec in runner._tasks.values():  # noqa: SLF001
                dump_fn = getattr(rec.graph, "dump_checkpoint_text", None)
                if callable(dump_fn):
                    checkpoint_dumps.append(str(dump_fn()))

            # 5. POST /resume (action="keep_pending")
            resume_body = {
                "generation": 1,
                "snapshot": ts_probe["snapshot"],
                "pause_id": status_json["pause_id"],
                "action": "keep_pending",
            }
            captured_requests.append({"endpoint": "POST /resume", "body": resume_body})
            r_resume = await client.post(
                f"/api/v1/agent/tasks/{task_id}/resume",
                headers=headers(),
                json=resume_body,
            )
            assert r_resume.status_code == 200, f"POST /resume failed: {r_resume.status_code} {r_resume.text}"
            resume_json = r_resume.json()
            assert list(resume_json.keys()) == [
                "task_id",
                "generation",
                "state",
                "action",
                "pending_slots",
            ]
            assert resume_json["state"] == "DONE"
            assert resume_json["action"] == "keep_pending"
            assert resume_json["pending_slots"] == status_json["slots"]
            captured_responses.append({"endpoint": "POST /resume", "body": resume_json})

            # 6. Negative guard check: code/path injection MUST return 422 VALIDATION_ERROR with empty details & zero echo
            r_bad_guard = await client.post(
                "/api/v1/agent/tasks",
                headers=headers(),
                json={
                    "request_id": REQ_2,
                    "kind": "validation",
                    "generation": 2,
                    "scope": create_body["scope"],
                    "snapshot": ts_probe["snapshot"],
                    "snippet": TS_CODE_SENTINEL,
                },
            )
            assert r_bad_guard.status_code == 422
            bad_json = r_bad_guard.json()
            assert bad_json["error"]["code"] == "VALIDATION_ERROR"
            assert bad_json["error"]["details"] == {}
            assert TS_CODE_SENTINEL not in r_bad_guard.text
    finally:
        root_logger.removeHandler(log_handler)
        if hasattr(app.state, "w28_agent_runner") and app.state.w28_agent_runner is not None:
            await app.state.w28_agent_runner.shutdown()

    return {
        "captured_requests": captured_requests,
        "captured_responses": captured_responses,
        "checkpoint_dumps": checkpoint_dumps,
        "logs": log_handler.lines,
    }


def main() -> int:
    _clear_proxy_env()
    with tempfile.TemporaryDirectory(prefix="w31-materials-e2e-") as td:
        tmp_root = Path(td)
        data_dir = tmp_root / "data"
        data_dir.mkdir(parents=True, exist_ok=True)

        # 1. Seed isolated SQLite DB & compute Python canonical w31.1 digest.
        fixture = _seed_isolated_db(data_dir)

        # 2. Run real desktop `AgentMaterialHost` read-range probe & TS `w31.1` digest/candidates in Node.
        ts_probe = _run_node_material_and_ts_probe(tmp_root, fixture)

        # Verify TS and Python w31.1 canonical digests match byte-for-byte.
        assert ts_probe["snapshot"] == fixture["python_digest"], (
            f"w31.1 digest mismatch: ts={ts_probe['snapshot']} py={fixture['python_digest']}"
        )

        # Verify desktop material read-range differential: ONLY selected/authorized files read; 0 decoy reads/matches.
        auth_set = set(ts_probe["authPathsNorm"])
        decoy_set = set(ts_probe["decoyPathsNorm"])
        opens_during_pick = set(ts_probe["opensDuringPick"])
        reads_during_pick = set(ts_probe["readsDuringPick"])
        assert opens_during_pick == auth_set, f"unexpected files opened during pick: {opens_during_pick} vs {auth_set}"
        assert reads_during_pick <= auth_set, f"unexpected files read during pick: {reads_during_pick} vs {auth_set}"
        assert opens_during_pick.isdisjoint(decoy_set), "decoy file was opened during pick!"
        assert reads_during_pick.isdisjoint(decoy_set), "decoy file was read during pick!"
        pick_auth_dump = json.dumps(
            {"pickRes": ts_probe["pickRes"], "authRes": ts_probe["authRes"]},
            ensure_ascii=False,
        )
        for leak_needle in (
            TS_CODE_SENTINEL,
            PY_CODE_SENTINEL,
            DECOY_SIBLING_SENTINEL,
            DECOY_KEY_SENTINEL,
            DECOY_OTHER_SENTINEL,
            tmp_root.name,
            tmp_root.as_posix(),
        ):
            assert leak_needle not in pick_auth_dump, f"code/path leaked in pick/authorize preview: {leak_needle}"

        opens_after_match = set(ts_probe["opensAfterMatch"])
        reads_after_match = set(ts_probe["readsAfterMatch"])
        assert opens_after_match == auth_set, f"unexpected opened files: {opens_after_match} vs {auth_set}"
        assert reads_after_match == auth_set, f"unexpected read files: {reads_after_match} vs {auth_set}"
        assert opens_after_match.isdisjoint(decoy_set), "decoy file was opened!"
        assert reads_after_match.isdisjoint(decoy_set), "decoy file was read!"

        match_res = ts_probe["matchRes"]
        assert match_res["ok"] is True
        matched_names = {f["displayName"] for f in match_res["files"]}
        assert matched_names == {"orderClose.ts", "paymentGate.py"}
        for f in match_res["files"]:
            assert len(f["matches"]) <= 3
            for m in f["matches"]:
                assert m["endLine"] - m["startLine"] + 1 <= 7
                assert len(m["snippet"]) <= 1200
        match_dump = json.dumps(match_res, ensure_ascii=False)
        for decoy_s in (DECOY_SIBLING_SENTINEL, DECOY_KEY_SENTINEL, DECOY_OTHER_SENTINEL, str(tmp_root)):
            assert decoy_s not in match_dump, f"decoy or path leaked into match result: {decoy_s}"

        assert ts_probe["toctouRes"] == {"ok": False, "code": "stale"}
        assert ts_probe["revokeRes"] == {"ok": True}
        assert ts_probe["afterRevokeMatch"] == {"ok": False, "code": "revoked"}

        # Verify SQLite remained clean of J4 / unexpected artifacts.
        conn = sqlite3.connect(f"file:{(data_dir / 'meeting_copilot.db').as_posix()}?mode=ro", uri=True)
        try:
            tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
            assert "agent_tasks" not in tables
        finally:
            conn.close()

        # 3. Drive live HTTP `kind="validation"` lifecycle against `create_app(..., w31_validation_enabled=True)`.
        http_trace = asyncio.run(_drive_validation_http_lifecycle(data_dir, fixture, ts_probe))

        # 4. Assert 0 bytes of code snippets, filenames, local paths, grantId, or materialRef in
        #    backend requests, responses, checkpoints, or logs.
        auth_grant_id = ts_probe["authRes"]["grantId"]
        auth_pick_token = ts_probe["pickRes"]["pickToken"]
        material_refs = [f["materialRef"] for f in ts_probe["authRes"]["files"]]

        forbidden_sentinels = [
            TS_CODE_SENTINEL,
            PY_CODE_SENTINEL,
            DECOY_SIBLING_SENTINEL,
            DECOY_KEY_SENTINEL,
            DECOY_OTHER_SENTINEL,
            UNSELECTED_DOC_SENTINEL,
            "NORMAL_ORDER_TIMEOUT_MINUTES",
            "SECKILL_ORDER_TIMEOUT_MINUTES",
            "queryPaymentStatus",
            "releaseInventory",
            "query_payment_status",
            "orderClose.ts",
            "paymentGate.py",
            "decoySibling.ts",
            "decoySecret.key",
            "decoyOtherDir.ts",
            str(tmp_root),
            tmp_root.as_posix(),
            tmp_root.name,
            str(tmp_root / "auth_dir"),
            str(tmp_root / "other_dir"),
            "grantId",
            "materialRef",
            auth_grant_id,
            auth_pick_token,
            *material_refs,
        ]

        backend_surfaces = {
            "requests": json.dumps(http_trace["captured_requests"], ensure_ascii=False),
            "responses": json.dumps(http_trace["captured_responses"], ensure_ascii=False),
            "checkpoints": "\n".join(http_trace["checkpoint_dumps"]),
            "logs": "\n".join(http_trace["logs"]),
        }
        for surface_name, text in backend_surfaces.items():
            for needle in forbidden_sentinels:
                assert needle not in text, f"FORBIDDEN_LEAK in {surface_name}: {needle!r}"

        summary = {
            "ok": True,
            "w31_digest": fixture["python_digest"],
            "determinable_count": ts_probe["determinableCount"],
            "pending_count": ts_probe["pendingCount"],
            "authorized_opened_files": sorted(opens_after_match),
            "decoy_opened_count": len(opens_after_match & decoy_set),
            "toctou_code": ts_probe["toctouRes"]["code"],
            "after_revoke_code": ts_probe["afterRevokeMatch"]["code"],
            "http_endpoints_verified": [r["endpoint"] for r in http_trace["captured_responses"]],
            "backend_forbidden_leak_bytes": 0,
        }
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
