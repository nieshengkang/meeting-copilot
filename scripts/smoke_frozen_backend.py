"""Real end-to-end smoke verification for frozen PyInstaller `meeting-copilot-backend.exe`."""

from __future__ import annotations

from collections import deque
import io
import json
import os
import queue
import secrets
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import docx
import httpx
import websockets.sync.client


def _make_sample_docx_bytes() -> bytes:
    doc = docx.Document()
    doc.add_heading("融资融券盯市模块", level=1)
    table = doc.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "需求类型"
    table.cell(0, 1).text = "业务需求"
    table.cell(1, 0).text = "需求具体描述"
    table.cell(1, 1).text = "每日默认在15:00之前（包含15:00）选择“盘中口径”，15:00之后选择“盘后口径”。"
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def main() -> int:
    if len(sys.argv) < 2 or not sys.argv[1].strip():
        print("Usage: python scripts/smoke_frozen_backend.py <path-to-meeting-copilot-backend.exe>", file=sys.stderr)
        return 2

    exe_path = Path(sys.argv[1]).resolve()
    if not exe_path.is_file():
        print(f"[FAIL] Backend executable not found: {exe_path}", file=sys.stderr)
        return 1

    token = secrets.token_hex(32)
    with tempfile.TemporaryDirectory(prefix="mc-frozen-smoke-") as tmp_dir:
        env = os.environ.copy()
        env.update(
            {
                "MC_HOST": "127.0.0.1",
                "MC_PORT": "0",
                "MC_AUTH_TOKEN": token,
                "MC_DATA_DIR": tmp_dir,
                "MC_LOG_LEVEL": "INFO",
                "PYTHONUTF8": "1",
                "PYTHONIOENCODING": "utf-8",
                "NO_PROXY": "127.0.0.1,localhost",
                "no_proxy": "127.0.0.1,localhost",
            }
        )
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

        # Continuously drain stdout & stderr on daemon threads so Windows 4KB pipe buffers
        # never stall the child process and readline() never defeats the startup timeout.
        stdout_q: queue.Queue[str | None] = queue.Queue()
        stderr_ring: deque[str] = deque(maxlen=80)
        stderr_lock = threading.Lock()

        def _drain_stdout() -> None:
            assert proc.stdout is not None
            try:
                for line in proc.stdout:
                    stdout_q.put(line)
            finally:
                stdout_q.put(None)

        def _drain_stderr() -> None:
            assert proc.stderr is not None
            for line in proc.stderr:
                cleaned = line.strip()
                if cleaned:
                    with stderr_lock:
                        stderr_ring.append(cleaned)

        t_out = threading.Thread(target=_drain_stdout, daemon=True)
        t_err = threading.Thread(target=_drain_stderr, daemon=True)
        t_out.start()
        t_err.start()

        def _format_stderr() -> str:
            with stderr_lock:
                return "\n".join(stderr_ring)

        try:
            ready_info = None
            deadline = time.perf_counter() + 25.0
            while time.perf_counter() < deadline:
                remaining = max(0.05, deadline - time.perf_counter())
                try:
                    line = stdout_q.get(timeout=min(0.25, remaining))
                except queue.Empty:
                    if proc.poll() is not None:
                        break
                    continue
                if line is None:
                    break
                stripped = line.strip()
                if stripped.startswith("{") and stripped.endswith("}"):
                    try:
                        obj = json.loads(stripped)
                        if obj.get("event") == "server.ready":
                            ready_info = obj
                            break
                    except json.JSONDecodeError:
                        pass

            if not ready_info:
                err_text = _format_stderr()
                code = proc.poll()
                print(
                    f"[FAIL] Did not receive server.ready handshake (exit_code={code}).\n"
                    f"Recent stderr:\n{err_text}",
                    file=sys.stderr,
                )
                return 1

            if ready_info.get("host") != "127.0.0.1":
                print(
                    f"[FAIL] Security violation: non-loopback host in server.ready: {ready_info.get('host')!r}",
                    file=sys.stderr,
                )
                return 1

            boot_s = time.perf_counter() - t0
            base_url = f"http://{ready_info['host']}:{ready_info['port']}"
            headers = {"X-MC-Token": token}
            print(f"[PASS] server.ready in {boot_s:.2f}s -> {base_url} (version={ready_info.get('version')})")

            with httpx.Client(base_url=base_url, timeout=15.0, trust_env=False) as client:
                # 1. Health check
                r_health = client.get("/api/v1/health")
                assert r_health.status_code == 200 and r_health.json().get("status") == "ok", r_health.text
                print("[PASS] GET /api/v1/health -> 200 ok")

                # 2. Audio devices (verifies pyaudiowpatch / soxr imports cleanly)
                r_dev = client.get("/api/v1/audio/devices", headers=headers)
                assert r_dev.status_code == 200, r_dev.text
                print(f"[PASS] GET /api/v1/audio/devices -> 200 (backend={r_dev.json().get('backend')})")

                # 2.1 Speaker/voiceprint API + WS diarization backend status
                r_speakers = client.get("/api/v1/speakers", headers=headers)
                assert r_speakers.status_code == 200, r_speakers.text
                assert isinstance(r_speakers.json().get("items"), list), r_speakers.json()
                print(
                    f"[PASS] GET /api/v1/speakers -> 200 (items={len(r_speakers.json()['items'])})"
                )

                ws_url = (
                    f"ws://{ready_info['host']}:{ready_info['port']}"
                    f"/ws/events?token={token}"
                )
                with websockets.sync.client.connect(ws_url, open_timeout=10) as ws:
                    first = json.loads(ws.recv(timeout=10))
                assert first.get("type") == "status", first
                diarization_backend = first["payload"].get("diarization_backend")
                assert diarization_backend == "sherpa_onnx", first["payload"]
                print("[PASS] WS status.diarization_backend -> sherpa_onnx")

                # 3. Upload real .docx -> exercises python-docx, lxml, jieba, numpy, lancedb, pyarrow
                docx_bytes = _make_sample_docx_bytes()
                r_up = client.post(
                    "/api/v1/kbs/default/documents/upload",
                    headers=headers,
                    files={
                        "file": (
                            "smoke_prd_V2.3.docx",
                            docx_bytes,
                            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                        )
                    },
                )
                assert r_up.status_code in (200, 201), r_up.text
                doc_info = r_up.json()
                assert doc_info.get("status") == "ready" and doc_info.get("chunk_count", 0) >= 1, doc_info
                print(f"[PASS] POST .docx upload -> status=ready, chunks={doc_info.get('chunk_count')}")

                # 4. Hybrid search (BM25 + LanceDB vector)
                r_search = client.post(
                    "/api/v1/kb/search",
                    headers=headers,
                    json={"query": "15:00 盘中口径 盘后口径", "kb_ids": ["default"], "top_k": 3},
                )
                assert r_search.status_code == 200, r_search.text
                hits = r_search.json().get("hits", [])
                assert hits and "15:00" in hits[0].get("content", ""), hits
                print(f"[PASS] POST /api/v1/kb/search -> {len(hits)} hit(s), Top-1 contains 15:00 rule")

            print("[OK] Frozen PyInstaller backend passed all smoke checks!")
            return 0
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=5)
            t_out.join(timeout=2)
            t_err.join(timeout=2)


if __name__ == "__main__":
    raise SystemExit(main())
