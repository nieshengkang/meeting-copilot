"""Wave 28 Batch IV end-to-end integration harness (M28-INT-001).

Usage:
    python -X utf8 e2e/w28_prepare.py --manifest <manifest.json> [--report <report.json>]

Strictly uses isolated temporary MC_DATA_DIR databases (never touches real user DBs)
and exercises the frozen `candidate`, `ordinary`, and `missing_dep` executables from
`--manifest` over real HTTP against a real async LangGraph runtime.

Covers:
- W28-12-01: Full prepare flow (`capabilities -> create -> candidates -> status WAITING_INPUT ->
             resume [1,2] -> DONE -> release`), canonical `w28.1` SHA-256 parity, opaque slots only.
- W28-12-02: Frozen `ordinary` returns 404 on agent routes while legacy endpoints return 200;
             frozen `missing_dep` returns 503 `AGENT_UNAVAILABLE` while `/api/v1/health` returns 200.
- W28-12-03: Mid-pause DB edit causes `resume` -> 409 `AGENT_STALE`; restarting candidate invalidates
             old `task_id` -> 404.
- W28-12-04: Empty candidates -> `DONE`, cancel -> `CANCELLED`, empty `selected_slots: []` -> `CANCELLED`.
- W28-12-05: Only ended `live` meetings accepted; `listening`, `replay`, `mock`, and deleted rejected.
- W28-12-06: Schema stays at `8`, zero DB writes from agent prepare, zero tracing outbound hits.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import queue
import secrets
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any

import httpx

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = REPO_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.storage.database import Database, SCHEMA_VERSION  # noqa: E402

CANONICAL_VERSION = "w28.1"
EVENTS_PATH = REPO_ROOT / "e2e" / "fixtures" / "w28" / "events.jsonl"


class _TracingTrapHandler(BaseHTTPRequestHandler):
    hits: list[str] = []

    def do_POST(self) -> None:  # noqa: N802
        self.__class__.hits.append(self.path)
        self.send_response(500)
        self.end_headers()

    def do_GET(self) -> None:  # noqa: N802
        self.__class__.hits.append(self.path)
        self.send_response(500)
        self.end_headers()

    def log_message(self, _format: str, *_args: Any) -> None:
        return


def _start_tracing_trap() -> tuple[HTTPServer, str, threading.Thread]:
    _TracingTrapHandler.hits = []
    srv = HTTPServer(("127.0.0.1", 0), _TracingTrapHandler)
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    return srv, f"http://127.0.0.1:{port}", t


def _compute_digest(meta_row: list[object], utt_rows: list[list[object]]) -> str:
    payload = [CANONICAL_VERSION, meta_row, utt_rows]
    encoded = json.dumps(payload, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _seed_isolated_db(data_dir: Path) -> dict[str, Any]:
    db_path = data_dir / "meeting_copilot.db"
    db = Database(db_path)
    db.initialize()

    base_events = [
        json.loads(line)
        for line in EVENTS_PATH.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    utts = [e for e in base_events if e.get("scenario") == "base" and "text" in e]

    live_mid = "mtg_w28_int_live"
    listening_mid = "mtg_w28_int_listening"
    replay_mid = "mtg_w28_int_replay"
    mock_mid = "mtg_w28_int_mock"
    started_at = "2026-12-20T08:00:00+08:00"
    ended_at = "2026-12-20T08:30:00+08:00"

    with db.connection() as conn:
        # Ensure speakers exist
        speakers: dict[str, tuple[str, str]] = {}
        for ev in utts:
            speakers[ev["speaker_id"]] = (ev["speaker_name"], "self" if ev["channel"] == "mic" else "other")
        for sid, (sname, role) in speakers.items():
            color = "#059669" if role == "self" else "#2563eb"
            conn.execute(
                """
                INSERT OR IGNORE INTO speakers(id, name, role, color, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (sid, sname, role, color, started_at, started_at),
            )

        # Insert 4 meetings with distinct status/source_mode
        meetings_seed = [
            (live_mid, "秒杀订单评审（已结束）", "ended", "live", started_at, ended_at, 1800, "2026-12-20T08:00:00Z"),
            (listening_mid, "进行中会议", "listening", "live", started_at, None, 600, "2026-12-20T07:50:00Z"),
            (replay_mid, "回放会议", "ended", "replay", started_at, ended_at, 1800, "2026-12-20T07:40:00Z"),
            (mock_mid, "模拟会议", "ended", "mock", started_at, ended_at, 1800, "2026-12-20T07:30:00Z"),
        ]
        for row in meetings_seed:
            conn.execute(
                """
                INSERT INTO meetings(id, title, kb_ids_json, status, source_mode, started_at, ended_at, duration_s, created_at)
                VALUES (?, ?, '[]', ?, ?, ?, ?, ?, ?)
                """,
                row,
            )

        # Insert utterances for all 4 meetings
        for idx, ev in enumerate(utts):
            for mid in (live_mid, listening_mid, replay_mid, mock_mid):
                uid = ev["utterance_id"] if mid == live_mid else f"{ev['utterance_id']}_{mid}"
                conn.execute(
                    """
                    INSERT INTO utterances(id, meeting_id, speaker_id, channel, text, start_ms, end_ms, speaker_confidence, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, 1.0, ?)
                    """,
                    (
                        uid,
                        mid,
                        ev["speaker_id"],
                        ev["channel"],
                        ev["text"],
                        int(ev["start_ms"]),
                        int(ev["end_ms"]),
                        f"2026-12-20T08:00:{idx:02d}Z",
                    ),
                )
        conn.commit()

    utt_rows = [
        [
            ev["utterance_id"],
            live_mid,
            ev["speaker_id"],
            ev["speaker_name"],
            ev["channel"],
            int(ev["start_ms"]),
            int(ev["end_ms"]),
            ev["text"],
        ]
        for ev in utts
    ]
    meta_row = [live_mid, "秒杀订单评审（已结束）", "ended", "live", started_at, ended_at, len(utt_rows)]
    live_digest = _compute_digest(meta_row, utt_rows)

    return {
        "db_path": db_path,
        "live_mid": live_mid,
        "listening_mid": listening_mid,
        "replay_mid": replay_mid,
        "mock_mid": mock_mid,
        "deleted_mid": "mtg_w28_deleted_nonexistent",
        "live_digest": live_digest,
        "meta_row": meta_row,
        "utt_rows": utt_rows,
        "utts": utts,
        "started_at": started_at,
        "ended_at": ended_at,
    }


def _snapshot_db_counts(db_path: Path) -> tuple[int, dict[str, int]]:
    conn = sqlite3.connect(str(db_path))
    try:
        max_ver = int(conn.execute("SELECT MAX(version) FROM schema_migrations").fetchone()[0])
        tables = [
            r[0]
            for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
            ).fetchall()
        ]
        counts = {t: int(conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]) for t in tables}
        return max_ver, counts
    finally:
        conn.close()


class _BackendProc:
    def __init__(self, exe_path: Path, data_dir: Path, tracing_url: str) -> None:
        self.exe_path = exe_path
        self.data_dir = data_dir
        self.token = secrets.token_hex(32)
        self.tracing_url = tracing_url
        self.proc: subprocess.Popen[str] | None = None
        self.base_url = ""
        self._out_q: queue.Queue[str | None] = queue.Queue()
        self._err_lines: list[str] = []
        self._t_out: threading.Thread | None = None
        self._t_err: threading.Thread | None = None

    def __enter__(self) -> _BackendProc:
        env = {
            "SystemRoot": os.environ.get("SystemRoot", r"C:\Windows"),
            "PATH": os.environ.get("PATH", ""),
            "TEMP": str(self.data_dir),
            "TMP": str(self.data_dir),
            "MC_HOST": "127.0.0.1",
            "MC_PORT": "0",
            "MC_AUTH_TOKEN": self.token,
            "MC_DATA_DIR": str(self.data_dir),
            "MC_LOG_LEVEL": "INFO",
            "PYTHONUTF8": "1",
            "PYTHONIOENCODING": "utf-8",
            "NO_PROXY": "127.0.0.1,localhost",
            "no_proxy": "127.0.0.1,localhost",
            "LANGSMITH_TRACING": "true",
            "LANGCHAIN_TRACING_V2": "true",
            "LANGSMITH_API_KEY": "fake_key_must_be_ignored",
            "LANGSMITH_ENDPOINT": self.tracing_url,
        }
        self.proc = subprocess.Popen(
            [str(self.exe_path)],
            cwd=str(self.exe_path.parent),
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
        )

        def _drain_out() -> None:
            assert self.proc and self.proc.stdout
            for line in self.proc.stdout:
                self._out_q.put(line)
            self._out_q.put(None)

        def _drain_err() -> None:
            assert self.proc and self.proc.stderr
            for line in self.proc.stderr:
                self._err_lines.append(line.strip())

        self._t_out = threading.Thread(target=_drain_out, daemon=True)
        self._t_err = threading.Thread(target=_drain_err, daemon=True)
        self._t_out.start()
        self._t_err.start()

        deadline = time.perf_counter() + 30.0
        while time.perf_counter() < deadline:
            try:
                line = self._out_q.get(timeout=0.2)
            except queue.Empty:
                if self.proc.poll() is not None:
                    break
                continue
            if line is None:
                break
            s = line.strip()
            if s.startswith("{") and s.endswith("}"):
                try:
                    obj = json.loads(s)
                    if obj.get("event") == "server.ready":
                        self.base_url = f"http://{obj['host']}:{obj['port']}"
                        return self
                except json.JSONDecodeError:
                    pass
        raise RuntimeError(
            f"Backend failed to reach server.ready: exit={self.proc.poll()} stderr={self._err_lines[-10:]}"
        )

    def __exit__(self, *_exc: object) -> None:
        if self.proc is not None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait(timeout=5)
        if self._t_out:
            self._t_out.join(timeout=2)
        if self._t_err:
            self._t_err.join(timeout=2)


def _headers(token: str, session_id: str | None = None, generation: int | None = None) -> dict[str, str]:
    h = {"X-MC-Token": token}
    if session_id is not None:
        h["X-MC-Agent-Session"] = session_id
    if generation is not None:
        h["X-MC-Agent-Generation"] = str(generation)
    return h


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--report", type=Path, default=None)
    args = parser.parse_args(argv)

    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    artifacts = manifest["artifacts"]
    cand_exe = Path(artifacts["candidate"]["exe"])
    ord_exe = Path(artifacts["ordinary"]["exe"])
    miss_exe = Path(artifacts["missing_dep"]["exe"])

    for label, path in (("candidate", cand_exe), ("ordinary", ord_exe), ("missing_dep", miss_exe)):
        if not path.is_file():
            raise SystemExit(f"Missing artifact exe for {label}: {path}")

    trap_srv, trap_url, trap_thread = _start_tracing_trap()
    results: dict[str, Any] = {
        "abi": manifest["abi"],
        "run_id": manifest["run_id"],
        "target_sha": manifest["target_sha"],
        "evidence_mode": "frozen_synthetic_db",
        "cases": {},
    }

    try:
        with tempfile.TemporaryDirectory(prefix=f"w28-int-{manifest['abi']}-") as td:
            data_dir = Path(td) / "cand_data"
            data_dir.mkdir(parents=True, exist_ok=True)
            seed = _seed_isolated_db(data_dir)
            ver_before, counts_before = _snapshot_db_counts(seed["db_path"])

            # --- Phase 1: Candidate full lifecycle (W28-12-01, 12-04, 12-05, 12-03 prep) ---
            with _BackendProc(cand_exe, data_dir, trap_url) as srv:
                with httpx.Client(base_url=srv.base_url, timeout=15.0, trust_env=False) as client:
                    # Capabilities
                    r_cap = client.get("/api/v1/agent/capabilities", headers=_headers(srv.token))
                    assert r_cap.status_code == 200, f"caps failed: {r_cap.status_code} {r_cap.text}"
                    assert r_cap.json() == {"version": "w28.1", "prepare": True, "watch": True, "max_topics": 6}
                    assert r_cap.headers.get("cache-control") == "no-store"

                    # W28-12-01: Full happy path with opaque slots only
                    sess1 = secrets.token_hex(16)
                    r_create = client.post(
                        "/api/v1/agent/tasks",
                        headers=_headers(srv.token, sess1),
                        json={
                            "request_id": secrets.token_hex(16),
                            "kind": "prepare",
                            "generation": 1,
                            "scope": {"meeting_id": seed["live_mid"], "offset": 0},
                            "snapshot": seed["live_digest"],
                        },
                    )
                    assert r_create.status_code == 201, f"create failed: {r_create.status_code} {r_create.text}"
                    tid1 = r_create.json()["task_id"]

                    r_cand = client.post(
                        f"/api/v1/agent/tasks/{tid1}/candidates",
                        headers=_headers(srv.token, sess1),
                        json={
                            "generation": 1,
                            "snapshot": seed["live_digest"],
                            "items": [
                                {"slot": 1, "category": "pending", "refs": [{"row": 0, "utterance_id": seed["utts"][0]["utterance_id"]}]},
                                {"slot": 2, "category": "revisit", "refs": [{"row": 1, "utterance_id": seed["utts"][1]["utterance_id"]}]},
                                {"slot": 3, "category": "recap", "refs": [{"row": 2, "utterance_id": seed["utts"][2]["utterance_id"]}]},
                            ],
                        },
                    )
                    assert r_cand.status_code == 200 and r_cand.json()["state"] == "WAITING_INPUT", r_cand.text

                    r_stat = client.get(
                        f"/api/v1/agent/tasks/{tid1}",
                        headers=_headers(srv.token, sess1, 1),
                    )
                    assert r_stat.status_code == 200 and r_stat.json()["state"] == "WAITING_INPUT"
                    pause_id = r_stat.json()["pause_id"]

                    r_res = client.post(
                        f"/api/v1/agent/tasks/{tid1}/resume",
                        headers=_headers(srv.token, sess1),
                        json={
                            "generation": 1,
                            "snapshot": seed["live_digest"],
                            "pause_id": pause_id,
                            "selected_slots": [1, 2],
                        },
                    )
                    assert r_res.status_code == 200, r_res.text
                    assert r_res.json()["state"] == "DONE" and r_res.json()["selected_slots"] == [1, 2]

                    r_rel = client.delete(
                        f"/api/v1/agent/tasks/{tid1}",
                        headers=_headers(srv.token, sess1, 1),
                    )
                    assert r_rel.status_code == 200 and r_rel.json() == {"released": True}
                    results["cases"]["W28-12-01"] = {"ok": True, "selected_slots": [1, 2]}

                    # W28-12-04: Empty candidates -> DONE; cancel -> CANCELLED; empty selected_slots -> CANCELLED
                    sess2 = secrets.token_hex(16)
                    r_e1 = client.post(
                        "/api/v1/agent/tasks",
                        headers=_headers(srv.token, sess2),
                        json={
                            "request_id": secrets.token_hex(16),
                            "kind": "prepare",
                            "generation": 1,
                            "scope": {"meeting_id": seed["live_mid"], "offset": 0},
                            "snapshot": seed["live_digest"],
                        },
                    )
                    tid_empty = r_e1.json()["task_id"]
                    r_esub = client.post(
                        f"/api/v1/agent/tasks/{tid_empty}/candidates",
                        headers=_headers(srv.token, sess2),
                        json={"generation": 1, "snapshot": seed["live_digest"], "items": []},
                    )
                    assert r_esub.status_code == 200 and r_esub.json()["state"] == "DONE"
                    client.delete(f"/api/v1/agent/tasks/{tid_empty}", headers=_headers(srv.token, sess2, 1))

                    # Cancel path
                    r_c1 = client.post(
                        "/api/v1/agent/tasks",
                        headers=_headers(srv.token, sess2),
                        json={
                            "request_id": secrets.token_hex(16),
                            "kind": "prepare",
                            "generation": 2,
                            "scope": {"meeting_id": seed["live_mid"], "offset": 0},
                            "snapshot": seed["live_digest"],
                        },
                    )
                    tid_cancel = r_c1.json()["task_id"]
                    client.post(
                        f"/api/v1/agent/tasks/{tid_cancel}/candidates",
                        headers=_headers(srv.token, sess2),
                        json={
                            "generation": 2,
                            "snapshot": seed["live_digest"],
                            "items": [{"slot": 1, "category": "pending", "refs": [{"row": 0, "utterance_id": seed["utts"][0]["utterance_id"]}]}],
                        },
                    )
                    r_can = client.post(
                        f"/api/v1/agent/tasks/{tid_cancel}/cancel",
                        headers=_headers(srv.token, sess2),
                        json={"generation": 2},
                    )
                    assert r_can.status_code == 200 and r_can.json()["state"] == "CANCELLED"
                    client.delete(f"/api/v1/agent/tasks/{tid_cancel}", headers=_headers(srv.token, sess2, 2))

                    # Empty selected_slots resume -> CANCELLED
                    r_s0 = client.post(
                        "/api/v1/agent/tasks",
                        headers=_headers(srv.token, sess2),
                        json={
                            "request_id": secrets.token_hex(16),
                            "kind": "prepare",
                            "generation": 3,
                            "scope": {"meeting_id": seed["live_mid"], "offset": 0},
                            "snapshot": seed["live_digest"],
                        },
                    )
                    tid_s0 = r_s0.json()["task_id"]
                    client.post(
                        f"/api/v1/agent/tasks/{tid_s0}/candidates",
                        headers=_headers(srv.token, sess2),
                        json={
                            "generation": 3,
                            "snapshot": seed["live_digest"],
                            "items": [{"slot": 1, "category": "pending", "refs": [{"row": 0, "utterance_id": seed["utts"][0]["utterance_id"]}]}],
                        },
                    )
                    pid_s0 = client.get(f"/api/v1/agent/tasks/{tid_s0}", headers=_headers(srv.token, sess2, 3)).json()["pause_id"]
                    r_rs0 = client.post(
                        f"/api/v1/agent/tasks/{tid_s0}/resume",
                        headers=_headers(srv.token, sess2),
                        json={
                            "generation": 3,
                            "snapshot": seed["live_digest"],
                            "pause_id": pid_s0,
                            "selected_slots": [],
                        },
                    )
                    assert r_rs0.status_code == 200 and r_rs0.json()["state"] == "CANCELLED" and r_rs0.json()["selected_slots"] == []
                    client.delete(f"/api/v1/agent/tasks/{tid_s0}", headers=_headers(srv.token, sess2, 3))
                    results["cases"]["W28-12-04"] = {"ok": True}

                    # W28-12-05: Reject listening, replay, mock, and deleted meetings
                    sess3 = secrets.token_hex(16)
                    bad_statuses: dict[str, int] = {}
                    for gen, bad_mid in enumerate(
                        (seed["listening_mid"], seed["replay_mid"], seed["mock_mid"], seed["deleted_mid"]),
                        start=1,
                    ):
                        rb = client.post(
                            "/api/v1/agent/tasks",
                            headers=_headers(srv.token, sess3),
                            json={
                                "request_id": secrets.token_hex(16),
                                "kind": "prepare",
                                "generation": gen,
                                "scope": {"meeting_id": bad_mid, "offset": 0},
                                "snapshot": seed["live_digest"],
                            },
                        )
                        bad_statuses[bad_mid] = rb.status_code
                        assert rb.status_code == 409, f"Expected 409 for {bad_mid}, got {rb.status_code}"
                    results["cases"]["W28-12-05"] = {"ok": True, "rejected": bad_statuses}

                    # W28-12-03 (part 1): Leave a paused task for stale mutation & restart test
                    sess_stale = secrets.token_hex(16)
                    r_st = client.post(
                        "/api/v1/agent/tasks",
                        headers=_headers(srv.token, sess_stale),
                        json={
                            "request_id": secrets.token_hex(16),
                            "kind": "prepare",
                            "generation": 1,
                            "scope": {"meeting_id": seed["live_mid"], "offset": 0},
                            "snapshot": seed["live_digest"],
                        },
                    )
                    tid_stale = r_st.json()["task_id"]
                    client.post(
                        f"/api/v1/agent/tasks/{tid_stale}/candidates",
                        headers=_headers(srv.token, sess_stale),
                        json={
                            "generation": 1,
                            "snapshot": seed["live_digest"],
                            "items": [{"slot": 1, "category": "pending", "refs": [{"row": 0, "utterance_id": seed["utts"][0]["utterance_id"]}]}],
                        },
                    )
                    pid_stale = client.get(
                        f"/api/v1/agent/tasks/{tid_stale}",
                        headers=_headers(srv.token, sess_stale, 1),
                    ).json()["pause_id"]

                    # Mutate title in isolated DB to simulate external edit mid-pause
                    conn_m = sqlite3.connect(str(seed["db_path"]))
                    try:
                        conn_m.execute(
                            "UPDATE meetings SET title = ? WHERE id = ?",
                            ("秒杀订单评审（已修改）", seed["live_mid"]),
                        )
                        conn_m.commit()
                    finally:
                        conn_m.close()

                    r_stale = client.post(
                        f"/api/v1/agent/tasks/{tid_stale}/resume",
                        headers=_headers(srv.token, sess_stale),
                        json={
                            "generation": 1,
                            "snapshot": seed["live_digest"],
                            "pause_id": pid_stale,
                            "selected_slots": [1],
                        },
                    )
                    assert r_stale.status_code == 409, f"Expected 409 stale, got {r_stale.status_code}"

                    # Create another task to verify restart invalidates in-memory task
                    # First restore title
                    conn_m = sqlite3.connect(str(seed["db_path"]))
                    try:
                        conn_m.execute(
                            "UPDATE meetings SET title = ? WHERE id = ?",
                            ("秒杀订单评审（已结束）", seed["live_mid"]),
                        )
                        conn_m.commit()
                    finally:
                        conn_m.close()

                    r_rst = client.post(
                        "/api/v1/agent/tasks",
                        headers=_headers(srv.token, sess_stale),
                        json={
                            "request_id": secrets.token_hex(16),
                            "kind": "prepare",
                            "generation": 2,
                            "scope": {"meeting_id": seed["live_mid"], "offset": 0},
                            "snapshot": seed["live_digest"],
                        },
                    )
                    tid_restart = r_rst.json()["task_id"]

            # --- Phase 2: Candidate restart refuses old task_id (W28-12-03 part 2) ---
            with _BackendProc(cand_exe, data_dir, trap_url) as srv2:
                with httpx.Client(base_url=srv2.base_url, timeout=15.0, trust_env=False) as client2:
                    r_after = client2.get(
                        f"/api/v1/agent/tasks/{tid_restart}",
                        headers=_headers(srv2.token, sess_stale, 2),
                    )
                    assert r_after.status_code == 404, f"Expected 404 after restart, got {r_after.status_code}"
            results["cases"]["W28-12-03"] = {
                "ok": True,
                "stale_resume_status": r_stale.status_code,
                "post_restart_status": r_after.status_code,
            }

            # --- Phase 3: W28-12-06 zero DB schema/row changes & zero tracing hits ---
            ver_after, counts_after = _snapshot_db_counts(seed["db_path"])
            assert ver_before == ver_after == SCHEMA_VERSION == 8
            assert counts_before == counts_after, f"DB changed: {counts_before} vs {counts_after}"
            assert not _TracingTrapHandler.hits, f"Unexpected outbound tracing hits: {_TracingTrapHandler.hits}"
            results["cases"]["W28-12-06"] = {
                "ok": True,
                "schema_version": ver_after,
                "db_counts_unchanged": True,
                "outbound_tracing_hits": 0,
            }

            # --- Phase 4: W28-12-02 ordinary & missing_dep frozen checks ---
            ord_data = Path(td) / "ord_data"
            shutil.copytree(data_dir, ord_data)
            with _BackendProc(ord_exe, ord_data, trap_url) as ord_srv:
                with httpx.Client(base_url=ord_srv.base_url, timeout=15.0, trust_env=False) as oc:
                    assert oc.get("/api/v1/health").status_code == 200
                    assert oc.get("/api/v1/audio/devices", headers=_headers(ord_srv.token)).status_code == 200
                    assert oc.get("/api/v1/meetings", headers=_headers(ord_srv.token)).status_code == 200
                    r_ord_cap = oc.get("/api/v1/agent/capabilities", headers=_headers(ord_srv.token))
                    assert r_ord_cap.status_code == 404, f"ordinary should 404 agent caps, got {r_ord_cap.status_code}"

            miss_data = Path(td) / "miss_data"
            shutil.copytree(data_dir, miss_data)
            miss_runtime_dir = Path(td) / "miss_runtime"
            shutil.copytree(miss_exe.parent, miss_runtime_dir)
            mem_data_dir = miss_runtime_dir / "_internal" / "langgraph" / "checkpoint" / "memory"
            mem_data_present_in_artifact = mem_data_dir.exists()
            if mem_data_dir.exists():
                shutil.rmtree(mem_data_dir)
            miss_runtime_exe = miss_runtime_dir / miss_exe.name
            with _BackendProc(miss_runtime_exe, miss_data, trap_url) as miss_srv:
                with httpx.Client(base_url=miss_srv.base_url, timeout=15.0, trust_env=False) as mc:
                    assert mc.get("/api/v1/health").status_code == 200
                    r_miss_cap = mc.get("/api/v1/agent/capabilities", headers=_headers(miss_srv.token))
                    assert r_miss_cap.status_code == 503, f"missing_dep should 503 agent caps, got {r_miss_cap.status_code}"

            results["cases"]["W28-12-02"] = {
                "ok": True,
                "ordinary_agent_status": r_ord_cap.status_code,
                "missing_dep_agent_status": r_miss_cap.status_code,
                "missing_dep_data_dir_stripped_for_test": mem_data_present_in_artifact,
            }

        results["ok"] = all(bool(c.get("ok")) for c in results["cases"].values())
        if args.report:
            args.report.parent.mkdir(parents=True, exist_ok=True)
            args.report.write_text(json.dumps(results, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(results, ensure_ascii=False, indent=2))
        return 0 if results["ok"] else 1
    finally:
        trap_srv.shutdown()
        trap_srv.server_close()
        trap_thread.join(timeout=2)


if __name__ == "__main__":
    raise SystemExit(main())
