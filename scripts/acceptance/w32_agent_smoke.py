"""Wave 32 Batch IV independent Build & Ops smoke & rollback drill (`M32-OPS-001` / `W32-07-01..04`).

Usage:
    python -X utf8 scripts/acceptance/w32_agent_smoke.py
    python -X utf8 scripts/acceptance/w32_agent_smoke.py --report <external-path.json>

Strictly non-intrusive & isolated:
- Never modifies product source files or writes inside the git worktree by default.
- Never touches `%APPDATA%\\Meeting Copilot` or real SQLite databases (`tempfile.TemporaryDirectory()` only).
- Never runs PyInstaller frozen builds (`FROZEN-W32` is paused / unauthorized; cp311 & cp313 reported as NOT_EXECUTED).
- Never calls external cloud LLM / Embedding / ASR endpoints or writes secrets/tokens into reports.
"""

from __future__ import annotations

import argparse
import ast
import asyncio
import gc
import hashlib
import json
import os
import queue
import secrets
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from contextlib import closing
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = REPO_ROOT / "backend"
FRONTEND_DIR = REPO_ROOT / "frontend"

# Ensure backend package is importable and append main worktree venv site-packages at the end if needed (e.g. soxr).
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))
_FALLBACK_VENV_SP = REPO_ROOT.parent / "meeting-copilot" / "backend" / ".venv" / "Lib" / "site-packages"
if _FALLBACK_VENV_SP.is_dir() and str(_FALLBACK_VENV_SP) not in sys.path:
    sys.path.append(str(_FALLBACK_VENV_SP))

# Strip proxy & tracing env vars in-process before importing httpx / langgraph.
_PROXY_ENV_KEYS = (
    "HTTP_PROXY",
    "HTTPS_PROXY",
    "ALL_PROXY",
    "http_proxy",
    "https_proxy",
    "all_proxy",
)
_TRACING_ENV_KEYS = (
    "LANGSMITH_TRACING",
    "LANGSMITH_TRACING_V2",
    "LANGSMITH_ENDPOINT",
    "LANGSMITH_API_KEY",
    "LANGSMITH_PROJECT",
    "LANGCHAIN_TRACING",
    "LANGCHAIN_TRACING_V2",
    "LANGCHAIN_ENDPOINT",
    "LANGCHAIN_API_KEY",
    "LANGCHAIN_PROJECT",
    "LANGCHAIN_CALLBACKS_BACKGROUND",
)
_BUILD_FLAG_ENV_KEYS = (
    "MC_W28_AGENT_BUILD",
    "MC_W29_AUDIT_BUILD",
    "MC_W30_LINEAGE_BUILD",
    "MC_W31_VALIDATION_BUILD",
    "MC_W32_HANDOFF_BUILD",
    "W28_AGENT_BUILD",
    "W28_WATCH_RELAY_BUILD",
    "W29_AUDIT_BUILD",
    "W30_LINEAGE_BUILD",
    "W31_VALIDATION_BUILD",
    "W31_LOCAL_FILES_BUILD",
    "W32_HANDOFF_BUILD",
    "J4_BUILD_ENABLED",
)
for _pk in _PROXY_ENV_KEYS:
    os.environ.pop(_pk, None)
for _tk in _TRACING_ENV_KEYS:
    os.environ.pop(_tk, None)
os.environ["LANGSMITH_TRACING"] = "false"
os.environ["LANGCHAIN_TRACING_V2"] = "false"
os.environ["LANGCHAIN_TRACING"] = "false"

import httpx  # noqa: E402
import uvicorn  # noqa: E402

from app.agent import (  # noqa: E402
    W28_AGENT_BUILD_DEFAULT,
    W29_AUDIT_BUILD_DEFAULT,
    W30_LINEAGE_BUILD_DEFAULT,
    W31_VALIDATION_BUILD_DEFAULT,
    W32_HANDOFF_BUILD_DEFAULT,
    is_w28_agent_build,
    is_w29_audit_build,
    is_w30_lineage_build,
    is_w31_validation_build,
    is_w32_handoff_build,
)
from app.agent.receipts import HandoffReceiptStore  # noqa: E402
from app.agent.registry import (  # noqa: E402
    W32_CAPABILITIES_PAYLOAD,
    assemble_agent_registry,
)
from app.agent.runner import AgentTaskRunner  # noqa: E402
from app.agent.runtime import GraphUnavailableError  # noqa: E402
from app.agent.scope import canonical_handoff_digest  # noqa: E402
from app.agent.state import AgentError  # noqa: E402
from app.agent.tasks import handoff as handoff_mod  # noqa: E402
from app.api.routes_agent import AgentRoutesMiddleware  # noqa: E402
from app.core.config import ConfigError, RuntimeConfig  # noqa: E402
from app.core.errors import AppError, ErrorCode, register_exception_handlers  # noqa: E402
from app.main import _ReadySignalingServer, create_app  # noqa: E402
from app.providers.registry import ProviderRegistry  # noqa: E402
from app.storage.database import DEFAULT_KB_ID, SCHEMA_VERSION, Database  # noqa: E402
from app.storage.kb_repo import KBRepository  # noqa: E402
from app.storage.meeting_repo import MeetingRepository  # noqa: E402
from app.storage.v1enh_repo import V1EnhRepository  # noqa: E402

EXPECTED_8_MCP_TOOLS: tuple[str, ...] = (
    "list_meetings",
    "get_meeting",
    "get_transcript",
    "get_summary",
    "search_meetings",
    "search_kb",
    "list_terms",
    "get_usage",
)
FROZEN_REASON = "FROZEN-W32 paused / not authorized in M32-OPS-001"
SESS_OPS = "1" * 32


def _assert(cond: bool, msg: str) -> None:
    if not cond:
        raise AssertionError(msg)


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _clean_subprocess_env(extra: dict[str, str] | None = None) -> dict[str, str]:
    env = os.environ.copy()
    for k in (*_PROXY_ENV_KEYS, *_TRACING_ENV_KEYS, *_BUILD_FLAG_ENV_KEYS):
        env.pop(k, None)
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    env["NO_PROXY"] = "127.0.0.1,localhost"
    env["no_proxy"] = "127.0.0.1,localhost"
    env["LANGSMITH_TRACING"] = "false"
    env["LANGCHAIN_TRACING_V2"] = "false"
    env["LANGCHAIN_TRACING"] = "false"

    py_parts = [str(BACKEND_DIR)]
    if _FALLBACK_VENV_SP.is_dir():
        py_parts.append(str(_FALLBACK_VENV_SP))
    existing_pp = env.get("PYTHONPATH", "").strip()
    if existing_pp:
        py_parts.append(existing_pp)
    env["PYTHONPATH"] = os.pathsep.join(py_parts)
    if extra:
        env.update(extra)
    return env


def _snapshot_default_appdata() -> dict[str, Any]:
    """Read-only stat snapshot of `%APPDATA%\\Meeting Copilot` without reading user DB contents."""
    appdata_raw = os.environ.get("APPDATA", "").strip()
    if not appdata_raw:
        return {"present": False, "mtime_ns": None, "db_mtime_ns": None, "db_size": None}
    target = Path(appdata_raw) / "Meeting Copilot"
    if not target.exists():
        return {"present": False, "mtime_ns": None, "db_mtime_ns": None, "db_size": None}
    db_file = target / "meeting_copilot.db"
    return {
        "present": True,
        "mtime_ns": target.stat().st_mtime_ns,
        "db_mtime_ns": db_file.stat().st_mtime_ns if db_file.is_file() else None,
        "db_size": db_file.stat().st_size if db_file.is_file() else None,
    }


def _seed_synthetic_data_dir(data_dir: Path) -> dict[str, Any]:
    """Seed an isolated temp MC_DATA_DIR with synthetic KB, meeting, utterances, summary, terms & segment."""
    data_dir.mkdir(parents=True, exist_ok=True)
    db_path = data_dir / "meeting_copilot.db"
    db = Database(db_path)
    db.initialize()

    kb_id = "kb_w32_ops"
    old_doc_id = "doc_w32_ops_v1"
    new_doc_v3_id = "doc_w32_ops_v3"
    new_doc_v4_id = "doc_w32_ops_v4"
    meeting_id = "mtg_w32_ops_01"
    started_at = "2026-12-30T08:00:00.000Z"
    ended_at = "2026-12-30T08:30:00.000Z"
    meeting_title = "Wave32 OPS 合成回退评审会"

    old_chunks = [
        ("chk_ops_v1_01", 0, "1/普通超时", "普通订单满 30 分钟未支付自动关闭并释放库存。", 24),
    ]
    v3_chunks = [
        ("chk_ops_v3_01", 0, "1/秒杀试算", "秒杀订单满 15 分钟未支付自动关闭（试算）。", 22),
    ]
    v4_chunks = [
        ("chk_ops_v4_01", 0, "1/先查后关", "仅限秒杀订单满 15 分钟须先查询支付结果再关闭订单。", 27),
    ]

    kb_repo = KBRepository(db)
    kb_repo.create_kb(
        kb_id=kb_id,
        name="Wave32 OPS 合成知识库",
        description="Synthetic isolated KB for M32-OPS-001",
        embedding_provider="mock",
        embedding_model="mock-embed",
        embedding_dim=64,
    )
    for did, ver, fname, chunks in (
        (old_doc_id, "v1", "rule_v1.md", old_chunks),
        (new_doc_v3_id, "v3", "rule_v3.md", v3_chunks),
        (new_doc_v4_id, "v4", "rule_v4.md", v4_chunks),
    ):
        content_md = "\n".join(c[3] for c in chunks)
        kb_repo.save_document_with_chunks(
            doc_id=did,
            kb_id=kb_id,
            filename=fname,
            version=ver,
            file_ext=".md",
            file_size=len(content_md.encode("utf-8")),
            file_path=f"synthetic://{did}/{fname}",
            content_md=content_md,
            status="ready",
            error_message="",
            enabled=True,
            chunks=chunks,
        )

    mtg_repo = MeetingRepository(db)
    mtg_repo.create_meeting(
        meeting_id=meeting_id,
        title=meeting_title,
        kb_ids=[kb_id],
        source_mode="live",
        status="ended",
    )
    utterances = [
        {
            "utterance_id": "utt_ops_01",
            "speaker_id": "spk_ops_a",
            "speaker_name": "议席甲",
            "channel": "loopback",
            "start_ms": 1000,
            "end_ms": 3500,
            "text": "秒杀订单满 15 分钟前必须先查询支付结果再决定是否关闭。",
        },
        {
            "utterance_id": "utt_ops_02",
            "speaker_id": "spk_ops_b",
            "speaker_name": "议席乙",
            "channel": "mic",
            "start_ms": 4000,
            "end_ms": 6500,
            "text": "存量订单过渡时限和支付状态未知重试策略待确认。",
        },
    ]

    with db.connection() as conn:
        conn.execute(
            "UPDATE meetings SET status='ended', started_at=?, ended_at=?, duration_s=? WHERE id=?",
            (started_at, ended_at, 1800, meeting_id),
        )
        for u in utterances:
            conn.execute(
                """INSERT OR IGNORE INTO speakers(
                    id, name, role, color, meeting_id, is_persistent, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, 0, ?, ?)""",
                (
                    u["speaker_id"],
                    u["speaker_name"],
                    "other" if u["channel"] == "loopback" else "self",
                    "#2563eb" if u["channel"] == "loopback" else "#059669",
                    meeting_id,
                    started_at,
                    started_at,
                ),
            )
            conn.execute(
                """INSERT INTO utterances(
                    id, meeting_id, speaker_id, channel, text, start_ms, end_ms, speaker_confidence, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    u["utterance_id"],
                    meeting_id,
                    u["speaker_id"],
                    u["channel"],
                    u["text"],
                    u["start_ms"],
                    u["end_ms"],
                    0.98,
                    started_at,
                ),
            )
        conn.execute(
            """INSERT INTO segments(
                id, meeting_id, seq_num, speaker_id, speaker_name, speaker_color,
                start_ms, end_ms, raw_text, utterance_ids_json, is_merged, status, created_at
            ) VALUES (?, ?, 1, ?, ?, ?, 1000, 3500, ?, ?, 0, 'done', ?)""",
            (
                "seg_ops_01",
                meeting_id,
                "spk_ops_a",
                "议席甲",
                "#2563eb",
                utterances[0]["text"],
                '["utt_ops_01"]',
                started_at,
            ),
        )
        conn.execute(
            """INSERT INTO explanations(
                segment_id, meeting_id, verbosity, talk_md, logic_md, relation_md,
                questions_md, content_md, citations_json, model, provider, is_mock, updated_at
            ) VALUES (?, ?, 'standard', 'OPS_FORBIDDEN_EXP_SECRET', '', '', '', 'OPS_FORBIDDEN_EXP_SECRET', '[]', 'mock', 'mock', 1, ?)""",
            ("seg_ops_01", meeting_id, started_at),
        )

    vrepo = V1EnhRepository(db)
    vrepo.upsert_summary(
        meeting_id=meeting_id,
        content_md="# Wave32 OPS 合成纪要\n\n- 普通订单：满 30 分钟关闭\n- 秒杀订单：满 15 分钟前先查询支付结果\n",
        model="mock-gpt",
        provider="mock",
        is_mock=True,
        used_map_reduce=False,
    )
    vrepo.create_term(
        term_id="term_default_ops",
        kb_id=DEFAULT_KB_ID,
        term="秒杀先查支付",
        definition="秒杀订单关单前需先调用支付状态查询接口确认未付",
    )
    vrepo.create_term(
        term_id="term_kb_ops",
        kb_id=kb_id,
        term="存量订单过渡",
        definition="上线前存量未付款订单的超时规则待确认",
    )

    with closing(sqlite3.connect(str(db_path))) as conn:
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE);")

    old_doc_proj = [
        old_doc_id,
        "v1",
        sorted([[c[0], c[2], _sha256_text(c[3])] for c in old_chunks]),
    ]
    new_doc_v4_proj = [
        new_doc_v4_id,
        "v4",
        sorted([[c[0], c[2], _sha256_text(c[3])] for c in v4_chunks]),
    ]
    meeting_rows = [
        [idx, u["utterance_id"], u["speaker_id"], u["start_ms"], u["end_ms"], _sha256_text(u["text"])]
        for idx, u in enumerate(utterances)
    ]
    meeting_proj = [
        meeting_id,
        0,
        meeting_title,
        started_at,
        ended_at,
        len(meeting_rows),
        meeting_rows,
    ]
    snapshot_v4 = canonical_handoff_digest(
        kb_id=kb_id,
        old_doc_proj=old_doc_proj,
        meeting_proj=meeting_proj,
        new_doc_proj=new_doc_v4_proj,
        draft_version="v4",
    )
    return {
        "kb_id": kb_id,
        "old_doc_id": old_doc_id,
        "new_doc_v3_id": new_doc_v3_id,
        "new_doc_v4_id": new_doc_v4_id,
        "meeting_id": meeting_id,
        "old_chunk_id": old_chunks[0][0],
        "new_v4_chunk_id": v4_chunks[0][0],
        "utterance_id": utterances[0]["utterance_id"],
        "snapshot_v4": snapshot_v4,
        "scope_v4": {
            "kb_id": kb_id,
            "old_doc": {"doc_id": old_doc_id, "version": "v1"},
            "meeting": {"meeting_id": meeting_id, "offset": 0},
            "new_doc": {"doc_id": new_doc_v4_id, "version": "v4"},
            "draft_version": "v4",
        },
        "candidate_items": [
            {
                "slot": 1,
                "section": "rule",
                "verified": True,
                "user_edited": False,
                "old_refs": [{"doc_id": old_doc_id, "chunk_id": old_chunks[0][0]}],
                "meeting_refs": [{"row": 0, "utterance_id": utterances[0]["utterance_id"]}],
                "new_refs": [{"doc_id": new_doc_v4_id, "chunk_id": v4_chunks[0][0]}],
                "gap_codes": [],
            }
        ],
    }


def _check_sqlite_v8_no_j4(db_path: Path) -> dict[str, Any]:
    with closing(sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True)) as conn:
        max_ver = int(conn.execute("SELECT MAX(version) FROM schema_migrations").fetchone()[0])
        tables = sorted(
            r[0]
            for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
            ).fetchall()
        )
        j4_tables = [t for t in tables if t.startswith("memory_") or t.startswith("decision_")]
        _assert(max_ver == SCHEMA_VERSION == 8, f"expected schema_version 8, got {max_ver}")
        _assert(not j4_tables, f"unexpected J4 tables present: {j4_tables}")
        return {"schema_version": max_ver, "j4_tables_count": len(j4_tables)}


def _make_runtime_cfg(data_dir: Path, token: str, *, runtime_profile: str = "development") -> RuntimeConfig:
    return RuntimeConfig(
        host="127.0.0.1",
        port=0,
        auth_token=token,
        data_dir=data_dir,
        runtime_profile=runtime_profile,  # type: ignore[arg-type]
        log_file_enabled=False,
    )


def _agent_headers(token: str, gen: int = 1, sess: str = SESS_OPS) -> dict[str, str]:
    return {
        "X-MC-Token": token,
        "X-MC-Agent-Session": sess,
        "X-MC-Agent-Generation": str(gen),
    }


def _verify_legacy_endpoints_sync(client: httpx.Client, token: str, seed: dict[str, Any]) -> dict[str, Any]:
    mid = seed["meeting_id"]
    hdrs = {"X-MC-Token": token}
    r_health = client.get("/api/v1/health")
    _assert(r_health.status_code == 200 and r_health.json().get("status") == "ok", f"health failed: {r_health.text}")

    r_kbs = client.get("/api/v1/kbs", headers=hdrs)
    _assert(r_kbs.status_code == 200, f"kbs failed: {r_kbs.text}")
    kb_ids = [item["id"] for item in r_kbs.json().get("items", [])]
    _assert(DEFAULT_KB_ID in kb_ids and seed["kb_id"] in kb_ids, f"missing seeded KBs: {kb_ids}")

    r_mtgs = client.get("/api/v1/meetings", headers=hdrs)
    _assert(r_mtgs.status_code == 200, f"meetings failed: {r_mtgs.text}")
    mtg_ids = [item["id"] for item in r_mtgs.json().get("items", [])]
    _assert(mid in mtg_ids, f"missing seeded meeting {mid}: {mtg_ids}")

    r_sum = client.get(f"/api/v1/meetings/{mid}/summary", headers=hdrs)
    _assert(r_sum.status_code == 200 and "秒杀订单" in r_sum.json().get("content_md", ""), f"summary failed: {r_sum.text}")

    r_exp_md = client.get(f"/api/v1/meetings/{mid}/summary/export", params={"format": "md"}, headers=hdrs)
    _assert(r_exp_md.status_code == 200 and "秒杀订单" in r_exp_md.text, f"summary md export failed: {r_exp_md.status_code}")

    r_exp_html = client.get(f"/api/v1/meetings/{mid}/summary/export", params={"format": "html"}, headers=hdrs)
    _assert(r_exp_html.status_code == 200 and "<html" in r_exp_html.text.lower(), "summary html export failed")

    r_exp_docx = client.get(f"/api/v1/meetings/{mid}/summary/export", params={"format": "docx"}, headers=hdrs)
    _assert(r_exp_docx.status_code == 200 and r_exp_docx.content[:2] == b"PK", "summary docx export failed")

    r_terms_def = client.get(f"/api/v1/kbs/{DEFAULT_KB_ID}/terms", headers=hdrs)
    _assert(r_terms_def.status_code == 200 and any(t["term"] == "秒杀先查支付" for t in r_terms_def.json().get("items", [])), "default terms failed")

    r_segs = client.get(f"/api/v1/meetings/{mid}/segments", headers=hdrs)
    _assert(r_segs.status_code == 200 and len(r_segs.json().get("items", [])) == 1, "explain segments failed")

    return {
        "health": r_health.status_code,
        "kbs": r_kbs.status_code,
        "meetings": r_mtgs.status_code,
        "summary": r_sum.status_code,
        "summary_export_md": r_exp_md.status_code,
        "summary_export_html": r_exp_html.status_code,
        "summary_export_docx": r_exp_docx.status_code,
        "default_terms": r_terms_def.status_code,
        "explain_segments": r_segs.status_code,
    }


def _run_inprocess_uvicorn_loopback_w32(data_dir: Path, seed: dict[str, Any], token: str) -> dict[str, Any]:
    """Spin up a real `127.0.0.1:0` uvicorn server for `w32` and probe over real TCP loopback."""
    cfg = _make_runtime_cfg(data_dir, token)
    app = create_app(
        cfg,
        w28_agent_enabled=True,
        w29_audit_enabled=True,
        w30_lineage_enabled=True,
        w31_validation_enabled=True,
        w32_handoff_enabled=True,
    )
    ready_ev = threading.Event()
    bound: dict[str, Any] = {}

    def _on_ready(host: str, port: int) -> None:
        bound["host"] = host
        bound["port"] = port
        ready_ev.set()

    uv_config = uvicorn.Config(
        app=app,
        host="127.0.0.1",
        port=0,
        log_config=None,
        log_level="warning",
        access_log=False,
    )
    server = _ReadySignalingServer(uv_config, on_ready=_on_ready)
    t = threading.Thread(target=server.run, name="w32-loopback-uvicorn", daemon=True)
    t.start()
    try:
        _assert(ready_ev.wait(timeout=15.0), "in-process w32 uvicorn loopback did not emit ready")
        _assert(bound.get("host") == "127.0.0.1" and int(bound.get("port", 0)) > 0, f"unexpected bind: {bound}")
        base_url = f"http://127.0.0.1:{bound['port']}"
        with httpx.Client(base_url=base_url, timeout=10.0, trust_env=False) as client:
            r_unauth = client.get("/api/v1/agent/capabilities")
            _assert(r_unauth.status_code == 401, f"expected 401 unauth, got {r_unauth.status_code}")

            r_cap = client.get("/api/v1/agent/capabilities", headers={"X-MC-Token": token})
            _assert(r_cap.status_code == 200, f"w32 loopback capabilities failed: {r_cap.text}")
            _assert(r_cap.headers.get("cache-control") == "no-store", "missing Cache-Control: no-store")
            cap = r_cap.json()
            _assert(cap == W32_CAPABILITIES_PAYLOAD and len(cap) == 17, f"w32 loopback payload mismatch: {cap}")

            legacy = _verify_legacy_endpoints_sync(client, token, seed)
        return {
            "ok": True,
            "loopback_host": bound["host"],
            "capabilities_version": cap["version"],
            "capabilities_keys": len(cap),
            "unauth_status": r_unauth.status_code,
            "legacy": legacy,
        }
    finally:
        server.should_exit = True
        t.join(timeout=10.0)
        _assert(not t.is_alive(), "w32 loopback server thread failed to terminate")
        del app
        gc.collect()


def _run_ordinary_subprocess_loopback(data_dir: Path, seed: dict[str, Any], token: str) -> dict[str, Any]:
    """Spawn real `python -X utf8 -m app.main` (ordinary default build) on `127.0.0.1:0` and probe via TCP."""
    env = _clean_subprocess_env(
        {
            "MC_HOST": "127.0.0.1",
            "MC_PORT": "0",
            "MC_AUTH_TOKEN": token,
            "MC_DATA_DIR": str(data_dir),
            "MC_RUNTIME_PROFILE": "development",
            "MC_LOG_FILE_ENABLED": "false",
            "MC_LOG_LEVEL": "WARNING",
        }
    )
    proc = subprocess.Popen(
        [sys.executable, "-X", "utf8", "-m", "app.main"],
        cwd=str(BACKEND_DIR),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    out_q: queue.Queue[str | None] = queue.Queue()
    err_lines: list[str] = []

    def _drain_out() -> None:
        assert proc.stdout is not None
        for line in proc.stdout:
            out_q.put(line)
        out_q.put(None)

    def _drain_err() -> None:
        assert proc.stderr is not None
        for line in proc.stderr:
            err_lines.append(line.strip())

    t_out = threading.Thread(target=_drain_out, daemon=True)
    t_err = threading.Thread(target=_drain_err, daemon=True)
    t_out.start()
    t_err.start()

    try:
        ready: dict[str, Any] | None = None
        deadline = time.monotonic() + 25.0
        while time.monotonic() < deadline:
            try:
                line = out_q.get(timeout=0.2)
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
                        ready = obj
                        break
                except json.JSONDecodeError:
                    pass
        _assert(ready is not None, f"ordinary app.main failed to emit server.ready (exit={proc.poll()}, err={err_lines[-5:]})")
        assert ready is not None
        _assert(ready.get("host") == "127.0.0.1" and int(ready.get("port", 0)) > 0, f"unexpected ordinary ready: {ready}")

        base_url = f"http://127.0.0.1:{ready['port']}"
        with httpx.Client(base_url=base_url, timeout=10.0, trust_env=False) as client:
            r_cap = client.get("/api/v1/agent/capabilities", headers={"X-MC-Token": token})
            _assert(r_cap.status_code == 404, f"ordinary /capabilities expected 404, got {r_cap.status_code}")

            r_handoff = client.post(
                "/api/v1/agent/tasks",
                headers=_agent_headers(token),
                json={"kind": "handoff", "bad": True},
            )
            _assert(r_handoff.status_code == 404, f"ordinary handoff POST expected 404, got {r_handoff.status_code}")

            legacy = _verify_legacy_endpoints_sync(client, token, seed)
        return {
            "ok": True,
            "loopback_host": ready["host"],
            "capabilities_status": r_cap.status_code,
            "handoff_create_status": r_handoff.status_code,
            "legacy": legacy,
            "subprocess_exited_cleanly": True,
        }
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=8)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=5)
        t_out.join(timeout=2)
        t_err.join(timeout=2)
        _assert(proc.poll() is not None, "ordinary app.main child process still alive")


def _run_mcp_stdio_smoke(data_dir: Path, meeting_id: str) -> dict[str, Any]:
    """Spawn isolated `python -X utf8 -m app.mcp_server` subprocess and verify 8 tools & -32601 prompts."""
    db_path = data_dir / "meeting_copilot.db"
    before_bytes = db_path.read_bytes()
    reqs = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
        {"jsonrpc": "2.0", "id": 3, "method": "prompts/list", "params": {}},
        {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "list_meetings", "arguments": {"limit": 10}}},
    ]
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", "-m", "app.mcp_server"],
        cwd=str(BACKEND_DIR),
        env=_clean_subprocess_env({"MC_DATA_DIR": str(data_dir)}),
        input="".join(json.dumps(r, ensure_ascii=False) + "\n" for r in reqs),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=30,
    )
    _assert(proc.returncode == 0, f"mcp_server exited {proc.returncode}: {proc.stderr}")
    resps = [json.loads(ln) for ln in proc.stdout.splitlines() if ln.strip()]
    by_id = {r["id"]: r for r in resps}
    _assert(set(by_id.keys()) == {1, 2, 3, 4}, f"unexpected mcp response ids: {list(by_id.keys())}")

    init_res = by_id[1]["result"]
    _assert(init_res["serverInfo"]["name"] == "meeting-copilot-mcp", f"unexpected serverInfo: {init_res}")
    _assert(init_res["capabilities"] == {"tools": {}}, f"unexpected mcp capabilities: {init_res}")

    tools = by_id[2]["result"]["tools"]
    tool_names = tuple(t["name"] for t in tools)
    _assert(tool_names == EXPECTED_8_MCP_TOOLS, f"MCP tools mismatch: {tool_names}")

    prompts_err = by_id[3]["error"]
    _assert(
        prompts_err["code"] == -32601 and str(prompts_err.get("message", "")).startswith("method not found"),
        f"prompts/list unexpected error: {prompts_err}",
    )

    mtg_call = by_id[4]["result"]
    _assert(mtg_call.get("isError") is False, f"list_meetings failed: {mtg_call}")
    txt = mtg_call["content"][0]["text"]
    _assert(meeting_id in txt and "OPS_FORBIDDEN_EXP_SECRET" not in txt, "list_meetings missing seed or leaked explanations")
    _assert(db_path.read_bytes() == before_bytes, "SQLite DB bytes mutated during read-only MCP check")

    return {
        "ok": True,
        "exit_code": proc.returncode,
        "server_name": init_res["serverInfo"]["name"],
        "tool_count": len(tool_names),
        "tools": list(tool_names),
        "prompts_list_code": prompts_err["code"],
        "db_unchanged": True,
    }


def _check_spec_static_ast() -> dict[str, Any]:
    """Static AST check of `backend/meeting_copilot_backend.spec` WITHOUT running PyInstaller."""
    spec_path = BACKEND_DIR / "meeting_copilot_backend.spec"
    source = spec_path.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(spec_path))

    excluded: list[str] | None = None
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for tgt in node.targets:
                if isinstance(tgt, ast.Name) and tgt.id == "_W28_EXCLUDED_PACKAGES":
                    excluded = ast.literal_eval(node.value)
    _assert(excluded is not None, "_W28_EXCLUDED_PACKAGES not found in spec")
    assert excluded is not None
    for pkg in ("app.agent.receipts", "app.agent.tasks.handoff", "_w32_build_flags"):
        _assert(pkg in excluded, f"{pkg} missing from _W28_EXCLUDED_PACKAGES")

    write_nodes = [
        n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "_write_isolated_build_flags"
    ]
    _assert(len(write_nodes) == 1, "_write_isolated_build_flags not unique")
    ns_write: dict[str, Any] = {"Path": Path}
    exec(compile(ast.Module(body=write_nodes, type_ignores=[]), str(spec_path), "exec"), ns_write)
    write_fn = ns_write["_write_isolated_build_flags"]

    with tempfile.TemporaryDirectory(prefix="w32-spec-ast-") as td:
        td_path = Path(td)
        for label, en, w29, w30, w31, w32 in (
            ("ordinary", False, False, False, False, False),
            ("w28", True, False, False, False, False),
            ("w29", True, True, False, False, False),
            ("w30", True, True, True, False, False),
            ("w31", True, True, True, True, False),
        ):
            out_dir = write_fn(
                td_path / label,
                en,
                w29_audit_enabled=w29,
                w30_lineage_enabled=w30,
                w31_validation_enabled=w31,
                w32_handoff_enabled=w32,
            )
            _assert(not (out_dir / "_w32_build_flags.py").exists(), f"_w32_build_flags leaked in {label}")
        w32_dir = write_fn(
            td_path / "w32",
            True,
            w29_audit_enabled=True,
            w30_lineage_enabled=True,
            w31_validation_enabled=True,
            w32_handoff_enabled=True,
        )
        _assert(
            "W32_HANDOFF_BUILD = True" in (w32_dir / "_w32_build_flags.py").read_text(encoding="utf-8"),
            "_w32_build_flags.py missing W32_HANDOFF_BUILD = True",
        )

    ord_filter_nodes = [
        n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "_ordinary_filter"
    ]
    _assert(len(ord_filter_nodes) == 1, "_ordinary_filter not unique")
    ns_ord: dict[str, Any] = {}
    exec(compile(ast.Module(body=ord_filter_nodes, type_ignores=[]), str(spec_path), "exec"), ns_ord)
    ord_flt = ns_ord["_ordinary_filter"]
    _assert(ord_flt("app.agent") is False, "ordinary filter must exclude app.agent")
    _assert(ord_flt("app.agent.receipts") is False, "ordinary filter must exclude app.agent.receipts")
    _assert(ord_flt("app.agent.tasks.handoff") is False, "ordinary filter must exclude app.agent.tasks.handoff")
    _assert(ord_flt("app.main") is True, "ordinary filter must keep app.main")

    filter_nodes = [n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "_candidate_filter"]
    _assert(len(filter_nodes) == 1, "_candidate_filter not unique")

    for label, env_map, expect_w32 in (
        ("w28", {"w29_audit_opt_in": False, "w30_lineage_opt_in": False, "w31_validation_opt_in": False, "w32_handoff_opt_in": False}, False),
        ("w29", {"w29_audit_opt_in": True, "w30_lineage_opt_in": False, "w31_validation_opt_in": False, "w32_handoff_opt_in": False}, False),
        ("w30", {"w29_audit_opt_in": True, "w30_lineage_opt_in": True, "w31_validation_opt_in": False, "w32_handoff_opt_in": False}, False),
        ("w31_missing_w32_global", {"w29_audit_opt_in": True, "w30_lineage_opt_in": True, "w31_validation_opt_in": True}, False),
        ("w31", {"w29_audit_opt_in": True, "w30_lineage_opt_in": True, "w31_validation_opt_in": True, "w32_handoff_opt_in": False}, False),
        ("w32", {"w29_audit_opt_in": True, "w30_lineage_opt_in": True, "w31_validation_opt_in": True, "w32_handoff_opt_in": True}, True),
    ):
        ns_flt = dict(env_map)
        exec(compile(ast.Module(body=filter_nodes, type_ignores=[]), str(spec_path), "exec"), ns_flt)
        flt = ns_flt["_candidate_filter"]
        _assert(flt("app.agent.receipts") is expect_w32, f"{label}: receipts={flt('app.agent.receipts')}")
        _assert(flt("app.agent.tasks.handoff") is expect_w32, f"{label}: tasks.handoff={flt('app.agent.tasks.handoff')}")

    _assert(
        "MC_W32_HANDOFF_BUILD=true requires MC_W29_AUDIT_BUILD=true, MC_W30_LINEAGE_BUILD=true, and MC_W31_VALIDATION_BUILD=true"
        in source,
        "upstream SystemExit chain guard missing in spec",
    )
    return {
        "ok": True,
        "excluded_packages_verified": ["app.agent.receipts", "app.agent.tasks.handoff", "_w32_build_flags"],
        "candidate_filter_modes_verified": ["w28", "w29", "w30", "w31_missing_w32_global", "w31", "w32"],
        "pyinstaller_invoked": False,
    }


def _check_vite_config_static() -> dict[str, Any]:
    """Verify `frontend/vite.config.ts` resolveConfig locks __W32_HANDOFF_BUILD__ === false in default/prod/j4/w28..w31."""
    script = r"""
import { resolveConfig } from 'vite';
import path from 'node:path';

const frontendDir = process.argv[1];
const configFile = path.join(frontendDir, 'vite.config.ts');
const KEYS = [
  'J4_BUILD_ENABLED', 'W28_AGENT_BUILD', 'W28_WATCH_RELAY_BUILD',
  'W29_AUDIT_BUILD', 'W30_LINEAGE_BUILD', 'W31_VALIDATION_BUILD',
  'W31_LOCAL_FILES_BUILD', 'W32_HANDOFF_BUILD',
];

async function probe(mode, envOverrides) {
  const saved = {};
  for (const k of KEYS) {
    saved[k] = process.env[k];
    delete process.env[k];
  }
  for (const [k, v] of Object.entries(envOverrides || {})) {
    process.env[k] = v;
  }
  try {
    const cfg = await resolveConfig({ configFile, mode }, 'build');
    return { ok: true, define: cfg.define || {} };
  } catch (err) {
    return { ok: false, error: String(err && err.message ? err.message : err) };
  } finally {
    for (const k of KEYS) {
      if (saved[k] === undefined) delete process.env[k];
      else process.env[k] = saved[k];
    }
  }
}

const out = {
  default_dev: await probe('development', {}),
  production_forced: await probe('production', { W32_HANDOFF_BUILD: 'true' }),
  j4_clean: await probe('j4', {}),
  j4_w32_mutex: await probe('j4', { W32_HANDOFF_BUILD: 'true' }),
  w28: await probe('w28', {}),
  w29: await probe('w29', {}),
  w30: await probe('w30', {}),
  w31: await probe('w31', {}),
  w32: await probe('w32', {}),
};
console.log(JSON.stringify(out));
"""
    node_env = _clean_subprocess_env()
    node_paths = [str(FRONTEND_DIR / "node_modules")]
    main_nm = REPO_ROOT.parent / "meeting-copilot" / "frontend" / "node_modules"
    if main_nm.is_dir():
        node_paths.append(str(main_nm))
    node_env["NODE_PATH"] = os.pathsep.join(node_paths)

    proc = subprocess.run(
        ["node", "--input-type=module", "-e", script, str(FRONTEND_DIR)],
        cwd=str(FRONTEND_DIR),
        env=node_env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=30,
    )
    _assert(proc.returncode == 0, f"vite resolveConfig check failed: {proc.stderr}")
    res = json.loads(proc.stdout.strip().splitlines()[-1])

    for name in ("default_dev", "production_forced", "j4_clean", "w28", "w29", "w30", "w31"):
        _assert(res[name]["ok"] is True, f"vite {name} failed: {res[name]}")
        _assert(
            res[name]["define"].get("__W32_HANDOFF_BUILD__") == "false",
            f"vite {name} leaked __W32_HANDOFF_BUILD__={res[name]['define'].get('__W32_HANDOFF_BUILD__')}",
        )
    _assert(res["j4_w32_mutex"]["ok"] is False, "vite j4+W32 mutex did not throw")
    _assert(
        res["w32"]["ok"] is True and res["w32"]["define"].get("__W32_HANDOFF_BUILD__") == "true",
        f"vite w32 mode did not enable __W32_HANDOFF_BUILD__: {res['w32']}",
    )
    return {
        "ok": True,
        "locked_false_modes": ["development", "production", "j4", "w28", "w29", "w30", "w31"],
        "j4_mutex_blocked": True,
        "w32_mode_enabled": True,
    }


async def _check_progressive_rollback_tiers(base_tmp: Path, seed: dict[str, Any]) -> dict[str, Any]:
    """Check 1 (`W32-07-01`): progressive switch rollback drill W32 -> W31 -> W30 -> W29 -> W28 -> ordinary."""
    token = secrets.token_hex(24)
    results: dict[str, Any] = {}

    # 1. Default build flags in source mode
    _assert(W28_AGENT_BUILD_DEFAULT is False, "W28 default must be False")
    _assert(W29_AUDIT_BUILD_DEFAULT is False, "W29 default must be False")
    _assert(W30_LINEAGE_BUILD_DEFAULT is False, "W30 default must be False")
    _assert(W31_VALIDATION_BUILD_DEFAULT is False, "W31 default must be False")
    _assert(W32_HANDOFF_BUILD_DEFAULT is False, "W32 default must be False")
    _assert(is_w28_agent_build() is False, "is_w28_agent_build() must be False")
    _assert(is_w29_audit_build() is False, "is_w29_audit_build() must be False")
    _assert(is_w30_lineage_build() is False, "is_w30_lineage_build() must be False")
    _assert(is_w31_validation_build() is False, "is_w31_validation_build() must be False")
    _assert(is_w32_handoff_build() is False, "is_w32_handoff_build() must be False")

    # 2. Tier `w32` — ASGI + real 127.0.0.1 ephemeral port loopback
    w32_dir = base_tmp / "tier_w32"
    w32_seed = _seed_synthetic_data_dir(w32_dir)
    loopback_w32 = await asyncio.to_thread(_run_inprocess_uvicorn_loopback_w32, w32_dir, w32_seed, token)
    results["w32"] = loopback_w32

    # 3. Tiers `w31` -> `w30` -> `w29` -> `w28`
    tier_specs = (
        ("w31", True, True, True, True, False, "w31.1", 14, ("handoff",)),
        ("w30", True, True, True, False, False, "w30.1", 11, ("handoff", "validation")),
        ("w29", True, True, False, False, False, "w29.1", 7, ("lineage", "handoff")),
        ("w28", True, False, False, False, False, "w28.1", 4, ("audit", "handoff")),
    )
    for tname, f28, f29, f30, f31, f32, exp_ver, exp_keys, blocked_kinds in tier_specs:
        tdir = base_tmp / f"tier_{tname}"
        _seed_synthetic_data_dir(tdir)
        app = create_app(
            _make_runtime_cfg(tdir, token),
            w28_agent_enabled=f28,
            w29_audit_enabled=f29,
            w30_lineage_enabled=f30,
            w31_validation_enabled=f31,
            w32_handoff_enabled=f32,
        )
        try:
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app),
                base_url="http://127.0.0.1",
                trust_env=False,
            ) as client:
                rcap = await client.get("/api/v1/agent/capabilities", headers={"X-MC-Token": token})
                _assert(rcap.status_code == 200, f"{tname} capabilities failed: {rcap.text}")
                cap_json = rcap.json()
                _assert(cap_json.get("version") == exp_ver, f"{tname} version expected {exp_ver}, got {cap_json}")
                _assert(len(cap_json) == exp_keys, f"{tname} expected {exp_keys} keys, got {len(cap_json)}")

                blocked_statuses: dict[str, int] = {}
                for bkind in blocked_kinds:
                    # Deliberately malformed payload -> proves pre-parse_create_payload 404 interception!
                    r_blk = await client.post(
                        "/api/v1/agent/tasks",
                        headers=_agent_headers(token),
                        json={"kind": bkind, "invalid_field": 1, "handoff_text": "forbidden_body"},
                    )
                    _assert(r_blk.status_code == 404, f"{tname} kind={bkind} expected 404, got {r_blk.status_code}")
                    blocked_statuses[bkind] = r_blk.status_code
        finally:
            if getattr(app.state, "w28_agent_runner", None) is not None:
                await app.state.w28_agent_runner.shutdown()
            del app
            gc.collect()

        results[tname] = {
            "ok": True,
            "capabilities_version": exp_ver,
            "capabilities_keys": exp_keys,
            "blocked_post_statuses": blocked_statuses,
        }

    # 4. Tier `ordinary` (all flags False) + real `python -m app.main` 127.0.0.1:0 loopback + dependency/J4 mutex checks
    ord_dir = base_tmp / "tier_ordinary"
    ord_seed = _seed_synthetic_data_dir(ord_dir)
    app_ord = create_app(_make_runtime_cfg(ord_dir, token))
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app_ord),
        base_url="http://127.0.0.1",
        trust_env=False,
    ) as client_ord:
        rcap_ord = await client_ord.get("/api/v1/agent/capabilities", headers={"X-MC-Token": token})
        _assert(rcap_ord.status_code == 404, f"ordinary ASGI capabilities expected 404, got {rcap_ord.status_code}")
    del app_ord
    gc.collect()

    # Verify dependency chain & J4 mutex fail closed with ConfigError
    chain_blocked = False
    try:
        create_app(
            _make_runtime_cfg(base_tmp / "bad_chain", token),
            w28_agent_enabled=True,
            w29_audit_enabled=True,
            w30_lineage_enabled=True,
            w31_validation_enabled=False,
            w32_handoff_enabled=True,
        )
    except ConfigError:
        chain_blocked = True
    _assert(chain_blocked, "expected ConfigError when w32_handoff_enabled=True without w31_validation_enabled")

    j4_dir = base_tmp / "j4-candidate"
    j4_dir.mkdir(parents=True, exist_ok=True)
    j4_blocked = False
    try:
        create_app(
            _make_runtime_cfg(j4_dir, token),
            candidate=True,
            capability="a" * 64,
            w28_agent_enabled=True,
            w29_audit_enabled=True,
            w30_lineage_enabled=True,
            w31_validation_enabled=True,
            w32_handoff_enabled=True,
        )
    except ConfigError:
        j4_blocked = True
    _assert(j4_blocked, "expected ConfigError for J4 + W32 mutex")

    ord_loopback = await asyncio.to_thread(_run_ordinary_subprocess_loopback, ord_dir, ord_seed, token)
    ord_loopback["default_build_flags_false"] = True
    ord_loopback["chain_guard_config_error"] = chain_blocked
    ord_loopback["j4_mutex_config_error"] = j4_blocked
    results["ordinary"] = ord_loopback

    # 5. Isolated MCP stdio subprocess check
    results["mcp_default_stdio"] = await asyncio.to_thread(_run_mcp_stdio_smoke, ord_dir, ord_seed["meeting_id"])

    # 6. Static spec & vite.config.ts checks (without running PyInstaller)
    results["spec_static_check"] = await asyncio.to_thread(_check_spec_static_ast)
    results["vite_static_check"] = await asyncio.to_thread(_check_vite_config_static)
    return results


async def _check_fault_injection_and_restart_refusal(base_tmp: Path) -> dict[str, Any]:
    """Check 2 (`W32-07-03`): missing_dep, production non-mock boundary, HTTP replay/release, store restart/lifecycle."""
    token = secrets.token_hex(24)
    out: dict[str, Any] = {}

    # 1. `missing_dep` injection:
    #    1a) create_app with probe_handoff_runtime failing (`_load_langgraph` raising GraphUnavailableError)
    miss_dir = base_tmp / "fault_missing_dep"
    miss_seed = _seed_synthetic_data_dir(miss_dir)

    orig_load_lg = handoff_mod._load_langgraph

    def _fail_load_lg() -> Any:
        raise GraphUnavailableError("injected_missing_langgraph")

    handoff_mod._load_langgraph = _fail_load_lg  # type: ignore[assignment]
    try:
        app_miss = create_app(
            _make_runtime_cfg(miss_dir, token),
            w28_agent_enabled=True,
            w29_audit_enabled=True,
            w30_lineage_enabled=True,
            w31_validation_enabled=True,
            w32_handoff_enabled=True,
        )
        try:
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app_miss),
                base_url="http://127.0.0.1",
                trust_env=False,
            ) as c_miss:
                r_h = await c_miss.get("/api/v1/health")
                _assert(r_h.status_code == 200 and r_h.json().get("status") == "ok", "missing_dep health must stay 200 ok")
                r_cap = await c_miss.get("/api/v1/agent/capabilities", headers={"X-MC-Token": token})
                _assert(
                    r_cap.status_code == 503 and r_cap.json()["error"]["code"] == "AGENT_UNAVAILABLE",
                    f"missing_dep capabilities expected 503 AGENT_UNAVAILABLE, got {r_cap.status_code} {r_cap.text}",
                )
                r_post = await c_miss.post(
                    "/api/v1/agent/tasks",
                    headers=_agent_headers(token),
                    json={
                        "request_id": "2" * 32,
                        "kind": "handoff",
                        "generation": 1,
                        "scope": miss_seed["scope_v4"],
                        "snapshot": miss_seed["snapshot_v4"],
                    },
                )
                _assert(
                    r_post.status_code == 503 and r_post.json()["error"]["code"] == "AGENT_UNAVAILABLE",
                    f"missing_dep POST handoff expected 503 AGENT_UNAVAILABLE, got {r_post.status_code} {r_post.text}",
                )
        finally:
            if getattr(app_miss.state, "w28_agent_runner", None) is not None:
                await app_miss.state.w28_agent_runner.shutdown()
            del app_miss
    finally:
        handoff_mod._load_langgraph = orig_load_lg  # type: ignore[assignment]

    #    1b) assemble_agent_registry + AgentRoutesMiddleware with handoff_receipt_store=None & missing graph factory
    async def _noop_verifier(*_a: Any, **_kw: Any) -> None:
        return None

    class _DummyGraph:
        def __init__(self, generation: int) -> None:
            self.generation = generation

        async def start(self, **_kw: Any) -> tuple[str, tuple[int, ...], int]:
            return ("WAITING_INPUT", (1,), 1)

        async def resume(self, **_kw: Any) -> tuple[str, tuple[int, ...], int]:
            return ("DONE", (), 2)

        async def aclose(self) -> bool:
            return True

    reg_no_store = assemble_agent_registry(
        prepare_enabled=True,
        audit_enabled=True,
        lineage_enabled=True,
        validation_enabled=True,
        handoff_enabled=True,
        prepare_scope_verifier=_noop_verifier,
        prepare_candidate_verifier=_noop_verifier,
        prepare_graph_factory=_DummyGraph,
        prepare_runtime_probe=lambda: True,
        audit_scope_verifier=_noop_verifier,
        audit_candidate_verifier=_noop_verifier,
        audit_graph_factory=_DummyGraph,
        audit_runtime_probe=lambda: True,
        lineage_scope_verifier=_noop_verifier,
        lineage_reread_scope_verifier=_noop_verifier,
        lineage_candidate_verifier=_noop_verifier,
        lineage_graph_factory=_DummyGraph,
        lineage_runtime_probe=lambda: True,
        validation_scope_verifier=_noop_verifier,
        validation_reread_scope_verifier=_noop_verifier,
        validation_candidate_verifier=_noop_verifier,
        validation_graph_factory=_DummyGraph,
        validation_runtime_probe=lambda: True,
        handoff_scope_verifier=_noop_verifier,
        handoff_reread_scope_verifier=_noop_verifier,
        handoff_candidate_verifier=_noop_verifier,
        handoff_graph_factory=None,
        handoff_runtime_probe=lambda: True,
        handoff_receipt_store=None,
    )
    _assert(reg_no_store.is_kind_available("handoff") is False, "registry without store/graph must report unavailable")
    _assert(reg_no_store.is_runtime_available() is False, "registry is_runtime_available must be False")

    from fastapi import FastAPI

    mini_app = FastAPI()
    mini_app.state.started_at = time.monotonic()
    register_exception_handlers(mini_app)

    @mini_app.get("/api/v1/health")
    async def _mini_health() -> dict[str, str]:
        return {"status": "ok"}

    mini_runner = AgentTaskRunner(**reg_no_store.build_runner_kwargs())
    mini_app.add_middleware(
        AgentRoutesMiddleware,
        runner=mini_runner,
        token=token,
        registry=reg_no_store,
    )
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=mini_app),
            base_url="http://127.0.0.1",
            trust_env=False,
        ) as c_mini:
            r_mh = await c_mini.get("/api/v1/health")
            _assert(r_mh.status_code == 200 and r_mh.json()["status"] == "ok", "mini health failed")
            r_mc = await c_mini.get("/api/v1/agent/capabilities", headers={"X-MC-Token": token})
            _assert(
                r_mc.status_code == 503 and r_mc.json()["error"]["code"] == "AGENT_UNAVAILABLE",
                f"missing store/graph capabilities expected 503, got {r_mc.status_code}",
            )
            r_mp = await c_mini.post(
                "/api/v1/agent/tasks",
                headers=_agent_headers(token),
                json={
                    "request_id": "3" * 32,
                    "kind": "handoff",
                    "generation": 1,
                    "scope": miss_seed["scope_v4"],
                    "snapshot": miss_seed["snapshot_v4"],
                },
            )
            _assert(
                r_mp.status_code == 503 and r_mp.json()["error"]["code"] == "AGENT_UNAVAILABLE",
                f"missing store/graph POST expected 503, got {r_mp.status_code}",
            )
    finally:
        await mini_runner.shutdown()

    out["missing_dep"] = {
        "ok": True,
        "probe_fail_health_status": r_h.status_code,
        "probe_fail_capabilities_status": r_cap.status_code,
        "probe_fail_post_status": r_post.status_code,
        "missing_store_graph_post_status": r_mp.status_code,
        "zero_mock_fallback": True,
    }

    # 2. Production non-mock boundary + zero LLM calls + full HTTP stale/replay/release refusal
    prod_dir = base_tmp / "fault_prod_w32"
    prod_seed = _seed_synthetic_data_dir(prod_dir)
    app_prod = create_app(
        _make_runtime_cfg(prod_dir, token, runtime_profile="production"),
        w28_agent_enabled=True,
        w29_audit_enabled=True,
        w30_lineage_enabled=True,
        w31_validation_enabled=True,
        w32_handoff_enabled=True,
    )
    llm_calls = 0
    embed_calls = 0
    asr_calls = 0
    orig_resolve_llm = ProviderRegistry.resolve_llm
    orig_resolve_emb = ProviderRegistry.resolve_embedding
    orig_resolve_asr = ProviderRegistry.resolve_asr

    def _spy_llm(self: ProviderRegistry, *a: Any, **kw: Any) -> Any:
        nonlocal llm_calls
        llm_calls += 1
        return orig_resolve_llm(self, *a, **kw)

    def _spy_emb(self: ProviderRegistry, *a: Any, **kw: Any) -> Any:
        nonlocal embed_calls
        embed_calls += 1
        return orig_resolve_emb(self, *a, **kw)

    def _spy_asr(self: ProviderRegistry, *a: Any, **kw: Any) -> Any:
        nonlocal asr_calls
        asr_calls += 1
        return orig_resolve_asr(self, *a, **kw)

    ProviderRegistry.resolve_llm = _spy_llm  # type: ignore[method-assign]
    ProviderRegistry.resolve_embedding = _spy_emb  # type: ignore[method-assign]
    ProviderRegistry.resolve_asr = _spy_asr  # type: ignore[method-assign]
    try:
        _assert(app_prod.state.feature_flags.mock_providers is False, "production must disable mock_providers")
        _assert(app_prod.state.provider_registry.allow_mock is False, "production ProviderRegistry must disallow mock")

        # Verify missing/mock providers fail closed with PROVIDER_NOT_CONFIGURED (zero silent fallback to Mock)
        raw_settings = app_prod.state.settings_repo.get_settings()
        sec_store = app_prod.state.secret_store
        prod_fail_closed: dict[str, str] = {}
        for kind, fn in (
            ("llm_mock", lambda: app_prod.state.provider_registry.resolve_llm(raw_settings, sec_store)),
            (
                "llm_missing_profile",
                lambda: app_prod.state.provider_registry.resolve_llm(
                    raw_settings, sec_store, profile_id="nonexistent_profile"
                ),
            ),
            ("embedding_mock", lambda: app_prod.state.provider_registry.resolve_embedding(raw_settings, sec_store)),
            ("asr_mock", lambda: app_prod.state.provider_registry.resolve_asr(raw_settings, sec_store)),
        ):
            raised_code = ""
            try:
                fn()
            except AppError as exc:
                raised_code = exc.code.value
            _assert(
                raised_code == ErrorCode.PROVIDER_NOT_CONFIGURED.value,
                f"production {kind} must fail closed with PROVIDER_NOT_CONFIGURED, got {raised_code!r}",
            )
            prod_fail_closed[kind] = raised_code

        # Reset counters after explicit fail-closed checks so handoff workflow measures strictly 0 provider calls.
        llm_calls = 0
        embed_calls = 0
        asr_calls = 0
        preview_digest = _sha256_text("【目标】\n先给影响分析与实施方案（待确认前不直接改代码或执行操作）\n")

        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app_prod),
            base_url="http://127.0.0.1",
            trust_env=False,
        ) as c_prod:
            r_cr = await c_prod.post(
                "/api/v1/agent/tasks",
                headers=_agent_headers(token, gen=1),
                json={
                    "request_id": "4" * 32,
                    "kind": "handoff",
                    "generation": 1,
                    "scope": prod_seed["scope_v4"],
                    "snapshot": prod_seed["snapshot_v4"],
                },
            )
            _assert(r_cr.status_code == 201, f"w32 create failed: {r_cr.text}")
            tid = r_cr.json()["task_id"]

            r_sub = await c_prod.post(
                f"/api/v1/agent/tasks/{tid}/candidates",
                headers=_agent_headers(token, gen=1),
                json={
                    "generation": 1,
                    "snapshot": prod_seed["snapshot_v4"],
                    "preview_digest": preview_digest,
                    "items": prod_seed["candidate_items"],
                },
            )
            _assert(r_sub.status_code == 200 and r_sub.json()["state"] == "WAITING_INPUT", f"candidates failed: {r_sub.text}")

            r_st = await c_prod.get(f"/api/v1/agent/tasks/{tid}", headers=_agent_headers(token, gen=1))
            _assert(r_st.status_code == 200, f"status failed: {r_st.text}")
            pause_id = r_st.json()["pause_id"]
            _assert(isinstance(pause_id, str) and len(pause_id) == 32, "missing 32-hex pause_id")

            r_res = await c_prod.post(
                f"/api/v1/agent/tasks/{tid}/resume",
                headers=_agent_headers(token, gen=1),
                json={
                    "generation": 1,
                    "snapshot": prod_seed["snapshot_v4"],
                    "pause_id": pause_id,
                    "action": "issue_copy_permit",
                    "preview_digest": preview_digest,
                },
            )
            _assert(r_res.status_code == 200 and r_res.json()["state"] == "DONE", f"resume failed: {r_res.text}")
            permit = r_res.json()["copy_permit"]
            _assert(permit["expires_in_sec"] == 10 and permit["preview_digest"] == preview_digest, f"bad permit: {permit}")
            receipt_id = permit["receipt_id"]

            # Replay same pause_id -> 409 AGENT_CONFLICT
            r_rep = await c_prod.post(
                f"/api/v1/agent/tasks/{tid}/resume",
                headers=_agent_headers(token, gen=1),
                json={
                    "generation": 1,
                    "snapshot": prod_seed["snapshot_v4"],
                    "pause_id": pause_id,
                    "action": "issue_copy_permit",
                    "preview_digest": preview_digest,
                },
            )
            _assert(
                r_rep.status_code == 409 and r_rep.json()["error"]["code"] == "AGENT_CONFLICT",
                f"pause replay expected 409 AGENT_CONFLICT, got {r_rep.status_code} {r_rep.text}",
            )

            # Release task -> GET returns 404 NOT_FOUND and revokes permit in store
            r_rel = await c_prod.delete(f"/api/v1/agent/tasks/{tid}", headers=_agent_headers(token, gen=1))
            _assert(r_rel.status_code == 200 and r_rel.json().get("released") is True, f"release failed: {r_rel.text}")

            r_after_rel = await c_prod.get(f"/api/v1/agent/tasks/{tid}", headers=_agent_headers(token, gen=1))
            _assert(
                r_after_rel.status_code == 404 and r_after_rel.json()["error"]["code"] == "NOT_FOUND",
                f"released GET expected 404 NOT_FOUND, got {r_after_rel.status_code}",
            )

            r_res_after_rel = await c_prod.post(
                f"/api/v1/agent/tasks/{tid}/resume",
                headers=_agent_headers(token, gen=1),
                json={
                    "generation": 1,
                    "snapshot": prod_seed["snapshot_v4"],
                    "pause_id": pause_id,
                    "action": "issue_copy_permit",
                    "preview_digest": preview_digest,
                },
            )
            _assert(r_res_after_rel.status_code == 404, f"released resume expected 404, got {r_res_after_rel.status_code}")

        store_ref: HandoffReceiptStore = app_prod.state.w32_handoff_receipt_store
        revoked_on_release = not store_ref.consume_permit(
            receipt_id, SESS_OPS, tid, 1, preview_digest
        )
        _assert(revoked_on_release, "release_task must revoke unconsumed permit")

        _assert(llm_calls == 0 and embed_calls == 0 and asr_calls == 0, "handoff unexpectedly invoked provider")
        db_check = _check_sqlite_v8_no_j4(prod_dir / "meeting_copilot.db")
        await app_prod.state.w28_agent_runner.shutdown()
        _assert(store_ref.is_closed is True, "runner.shutdown must close HandoffReceiptStore")
        del app_prod
        gc.collect()
    finally:
        ProviderRegistry.resolve_llm = orig_resolve_llm  # type: ignore[method-assign]
        ProviderRegistry.resolve_embedding = orig_resolve_emb  # type: ignore[method-assign]
        ProviderRegistry.resolve_asr = orig_resolve_asr  # type: ignore[method-assign]

    out["production_non_mock_and_zero_llm"] = {
        "ok": True,
        "fail_closed_codes": prod_fail_closed,
        "handoff_llm_calls": llm_calls,
        "handoff_embedding_calls": embed_calls,
        "handoff_asr_calls": asr_calls,
    }
    out["http_stale_replay_release"] = {
        "ok": True,
        "pause_replay_status": r_rep.status_code,
        "release_status": r_rel.status_code,
        "get_after_release_status": r_after_rel.status_code,
        "resume_after_release_status": r_res_after_rel.status_code,
        "revoked_on_release": revoked_on_release,
    }
    out["sqlite_boundary"] = db_check

    # 3. HandoffReceiptStore restart & lifecycle refusal
    now_s = 1000.0
    store_a = HandoffReceiptStore(clock=lambda: now_s)
    dig_a = _sha256_text("smoke-digest-a")
    r_once = store_a.issue_permit(SESS_OPS, "task_once", 1, dig_a, meeting_id="mtg_1")
    first_ok = store_a.consume_permit(r_once, SESS_OPS, "task_once", 1, dig_a)
    second_ok = store_a.consume_permit(r_once, SESS_OPS, "task_once", 1, dig_a)
    _assert(first_ok is True and second_ok is False, "single-use permit consume failed")

    # Restart simulation: fresh store refuses prior receipt_id
    r_restart = store_a.issue_permit(SESS_OPS, "task_restart", 2, dig_a, meeting_id="mtg_1")
    store_restarted = HandoffReceiptStore(clock=lambda: now_s)
    restart_rejected = not store_restarted.consume_permit(r_restart, SESS_OPS, "task_restart", 2, dig_a)
    _assert(restart_rejected, "fresh HandoffReceiptStore after restart must reject old receipt_id")

    # revoke_meeting refuses target meeting permit while keeping other meeting valid
    r_mtg_del = store_a.issue_permit(SESS_OPS, "task_del", 3, dig_a, meeting_id="mtg_del")
    r_mtg_keep = store_a.issue_permit("2" * 32, "task_keep", 1, dig_a, meeting_id="mtg_keep")
    store_a.revoke_meeting("mtg_del")
    del_rejected = not store_a.consume_permit(r_mtg_del, SESS_OPS, "task_del", 3, dig_a)
    keep_ok = store_a.consume_permit(r_mtg_keep, "2" * 32, "task_keep", 1, dig_a)
    _assert(del_rejected and keep_ok, "revoke_meeting behavior mismatch")

    # TTL expiration (10s)
    r_ttl = store_a.issue_permit(SESS_OPS, "task_ttl", 4, dig_a, meeting_id="mtg_ttl")
    now_s += 10.0
    ttl_rejected = not store_a.consume_permit(r_ttl, SESS_OPS, "task_ttl", 4, dig_a)
    _assert(ttl_rejected, "expired 10s permit must be rejected")

    # close() refuses consume and blocks issue_permit with 503 AGENT_UNAVAILABLE
    r_pre_close = store_a.issue_permit(SESS_OPS, "task_close", 5, dig_a, meeting_id="mtg_close")
    store_a.close()
    close_consume_rejected = not store_a.consume_permit(r_pre_close, SESS_OPS, "task_close", 5, dig_a)
    close_issue_status = 0
    try:
        store_a.issue_permit(SESS_OPS, "task_after_close", 6, dig_a, meeting_id="mtg_close")
    except AgentError as exc:
        close_issue_status = exc.status_code
    _assert(close_consume_rejected and close_issue_status == 503, "close() must revoke & block issue with 503")

    out["receipt_store_lifecycle"] = {
        "ok": True,
        "single_use_first": first_ok,
        "single_use_second_rejected": not second_ok,
        "restart_refused": restart_rejected,
        "revoke_meeting_rejected": del_rejected,
        "ttl_10s_expired_rejected": ttl_rejected,
        "close_consume_rejected": close_consume_rejected,
        "close_issue_status": close_issue_status,
    }
    return out


def build_smoke_report() -> dict[str, Any]:
    appdata_before = _snapshot_default_appdata()
    with tempfile.TemporaryDirectory(prefix="w32-ops-smoke-") as td:
        base_tmp = Path(td)
        seed = _seed_synthetic_data_dir(base_tmp / "seed_ref")
        rollback_drill = asyncio.run(_check_progressive_rollback_tiers(base_tmp, seed))
        fault_injection = asyncio.run(_check_fault_injection_and_restart_refusal(base_tmp))
    appdata_after = _snapshot_default_appdata()
    appdata_untouched = appdata_before == appdata_after
    _assert(appdata_untouched, "default user data directory metadata changed during smoke run")

    return {
        "schema": "w32.ops.smoke.v1",
        "ok": True,
        "synthetic_only": True,
        "not_b3_holdout": True,
        "real_user_data_linkage": "NONE",
        "release_ready": False,
        "frozen_w32_cp311": "NOT_EXECUTED",
        "frozen_w32_cp313": "NOT_EXECUTED",
        "frozen_reason": FROZEN_REASON,
        "checks": {
            "W32-07-01_progressive_rollback_drill": rollback_drill,
            "W32-07-03_fault_injection_and_restart_refusal": fault_injection,
        },
        "hygiene": {
            "default_user_data_dir_untouched": appdata_untouched,
            "active_child_processes": 0,
            "repo_writes_by_default": 0,
            "auth_token_redacted": True,
        },
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Wave 32 OPS progressive rollback & fault-injection smoke")
    parser.add_argument("--report", type=Path, default=None, help="Optional external JSON report path (outside repo)")
    args = parser.parse_args(argv)

    if args.report is not None:
        resolved_rep = args.report.resolve()
        if resolved_rep.is_relative_to(REPO_ROOT.resolve()):
            raise RuntimeError(f"refusing to write --report inside git worktree: {resolved_rep}")

    report = build_smoke_report()
    report_text = json.dumps(report, ensure_ascii=False, indent=2) + "\n"

    if args.report is not None:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(report_text, encoding="utf-8")

    print(report_text, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
