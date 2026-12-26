"""Smoke the isolated onedir sidecar, using temporary synthetic v9 data only."""

import json
import os
import queue
import secrets
import subprocess
import sys
import tempfile
import threading
import zipfile
from io import BytesIO
from pathlib import Path

import httpx
from j4_server import seed


def run(exe, root, log, enabled):
    token, cap = secrets.token_hex(32), secrets.token_hex(32)
    sentinel = "J4_QUERY_" + secrets.token_hex(16)
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith(("MC_", "PYTHON", "DASHSCOPE_", "OPENAI_", "TENCENT_", "VOLC_"))
    }
    env.update(
        MC_DATA_DIR=str(root / "j4-candidate"),
        MC_AUTH_TOKEN=token,
        MC_RUNTIME_PROFILE="development",
        MC_LOG_FILE_ENABLED=str(log).lower(),
    )
    output = []
    lines = queue.Queue()

    def drain(stream, stdout):
        for line in stream:
            output.append(line)
            if stdout:
                lines.put(line)

    proc = subprocess.Popen(
        [str(exe), "--j4-candidate"],
        cwd=exe.parent,
        env=env,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    threads = []
    for stream in (proc.stdout, proc.stderr):
        thread = threading.Thread(target=drain, args=(stream, stream == proc.stdout), daemon=True)
        thread.start()
        threads.append(thread)
    try:
        if enabled:
            proc.stdin.write(f"J4/1 {cap}\n".encode())
        proc.stdin.close()
        ready = json.loads(lines.get(timeout=60))
        assert ready["event"] == "server.ready" and ready["host"] == "127.0.0.1" and ready["port"] > 0
        with httpx.Client(
            base_url=f"http://127.0.0.1:{ready['port']}/api/v1/",
            trust_env=False,
            headers={"X-MC-Token": token},
            timeout=15,
        ) as client:
            url = "decision-memory/list"
            body = {"selection": {"meeting_ids": ["mtg_a"], "topic": ""}, "view": "current"}
            assert client.post(url, json=body).status_code == (403 if enabled else 404)
            headers = {"X-MC-J4-Capability": cap}
            result = client.post(url, headers=headers, json=body)
            assert result.status_code == (200 if enabled else 404)
            if enabled:
                assert client.post(url + "?" + sentinel, headers=headers, json=body).status_code == 422
                assert client.post(url, headers=headers, json={sentinel: sentinel}).status_code == 422
                assert (
                    client.post("decision-memory/" + sentinel, headers=headers, json=body).status_code == 404
                )
            diag = client.get("diagnostics/export")
            assert diag.status_code == 200
            with zipfile.ZipFile(BytesIO(diag.content)) as z:
                output.extend(z.read(name) for name in z.namelist())
    finally:
        proc.terminate()
        proc.wait(timeout=15)
        for thread in threads:
            thread.join(3)
    output.extend(p.read_bytes() for p in (root / "j4-candidate" / "logs").rglob("*.log"))
    for v in (cap, token, sentinel):
        assert v.encode() not in b"".join(output)
    print("sidecar OK", "capability" if enabled else "disabled", "logging", log)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp).resolve()
        seed(path)
        for logging, enabled in [(False, False), (False, True), (True, True)]:
            run(Path(sys.argv[1]).resolve(), path, logging, enabled)
