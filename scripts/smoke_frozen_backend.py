"""Real end-to-end smoke verification for frozen PyInstaller `meeting-copilot-backend.exe`."""

from __future__ import annotations

import io
import json
import os
import secrets
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import docx
import httpx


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
        try:
            ready_info = None
            deadline = time.perf_counter() + 25.0
            assert proc.stdout is not None
            while time.perf_counter() < deadline:
                if proc.poll() is not None:
                    err_out = proc.stderr.read() if proc.stderr else ""
                    print(f"[FAIL] Frozen backend exited prematurely ({proc.returncode}): {err_out}", file=sys.stderr)
                    return 1
                line = proc.stdout.readline()
                if not line:
                    time.sleep(0.05)
                    continue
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
                print("[FAIL] Timed out waiting for server.ready handshake", file=sys.stderr)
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


if __name__ == "__main__":
    raise SystemExit(main())
