"""Cross-process M7 Wave 7 Meeting KB Scope E2E smoke tests.

Spawns a real `python -m app.main` subprocess bound to 127.0.0.1 with an OS-assigned port
(MC_PORT=0) and isolated temporary MC_DATA_DIR.

Anti-Fake scope note:
- Verifies PUT /api/v1/meetings/{meeting_id}/kb-scope, mid-meeting RAG scope switching
  for subsequent explain-now & follow-up ask, non-rewriting of completed explanations,
  empty-array = all-enabled-KBs semantics, error contracts (404/422), disabling default KB,
  and non-blocking replay across real OS process boundaries.
- Runs with deterministic Mock LLM & Mock Embedding providers (no real cloud API calls,
  no real Windows WASAPI capture, no real Electron desktop rendering).
"""

from __future__ import annotations

import json
import os
import secrets
import subprocess
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
BACKEND_DIR = REPO_ROOT / "backend"
BACKEND_MAIN = BACKEND_DIR / "app" / "main.py"

_NO_PROXY_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _http_json(
    method: str,
    url: str,
    *,
    headers: dict[str, str] | None = None,
    body: dict[str, Any] | None = None,
    timeout: float = 10.0,
) -> tuple[int, dict[str, Any]]:
    req_headers = dict(headers or {})
    data: bytes | None = None
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        req_headers.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(url, data=data, headers=req_headers, method=method)
    try:
        with _NO_PROXY_OPENER.open(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8")
            return resp.status, json.loads(raw) if raw else {}
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8")
        return exc.code, json.loads(raw) if raw else {}


def _http_multipart(
    url: str,
    *,
    headers: dict[str, str],
    field_name: str,
    filename: str,
    file_bytes: bytes,
    content_type: str,
    extra_fields: dict[str, str] | None = None,
    timeout: float = 15.0,
) -> tuple[int, dict[str, Any]]:
    boundary = f"----MCBoundary{secrets.token_hex(8)}"
    parts: list[bytes] = []
    for key, val in (extra_fields or {}).items():
        parts.append(
            (
                f"--{boundary}\r\n"
                f'Content-Disposition: form-data; name="{key}"\r\n\r\n'
                f"{val}\r\n"
            ).encode("utf-8")
        )
    parts.append(
        (
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="{field_name}"; filename="{filename}"\r\n'
            f"Content-Type: {content_type}\r\n\r\n"
        ).encode("utf-8")
        + file_bytes
        + b"\r\n"
    )
    parts.append(f"--{boundary}--\r\n".encode("utf-8"))
    payload = b"".join(parts)

    req_headers = dict(headers)
    req_headers["Content-Type"] = f"multipart/form-data; boundary={boundary}"
    req = urllib.request.Request(url, data=payload, headers=req_headers, method="POST")
    try:
        with _NO_PROXY_OPENER.open(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8")
            return resp.status, json.loads(raw) if raw else {}
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8")
        return exc.code, json.loads(raw) if raw else {}


@pytest.fixture()
def live_backend(tmp_path: Path) -> Iterator[tuple[str, dict[str, str]]]:
    assert BACKEND_MAIN.is_file(), "backend/app/main.py must exist"
    token = secrets.token_hex(24)
    env = os.environ.copy()
    env.update(
        {
            "MC_HOST": "127.0.0.1",
            "MC_PORT": "0",
            "MC_AUTH_TOKEN": token,
            "MC_DATA_DIR": str(tmp_path / "mc_data"),
            "PYTHONUNBUFFERED": "1",
        }
    )

    stderr_path = tmp_path / "backend_stderr.log"
    stderr_file = stderr_path.open("w+", encoding="utf-8")
    proc = subprocess.Popen(
        [sys.executable, "-m", "app.main"],
        cwd=str(BACKEND_DIR),
        env=env,
        stdout=subprocess.PIPE,
        stderr=stderr_file,
        text=True,
    )
    try:
        assert proc.stdout is not None
        base_url: str | None = None
        deadline = time.monotonic() + 20.0
        while time.monotonic() < deadline:
            line = proc.stdout.readline()
            if not line:
                if proc.poll() is not None:
                    stderr_file.flush()
                    err = stderr_path.read_text(encoding="utf-8", errors="replace")
                    raise RuntimeError(f"Backend exited early ({proc.returncode}): {err}")
                time.sleep(0.05)
                continue
            line = line.strip()
            if line.startswith("{") and '"server.ready"' in line:
                handshake = json.loads(line)
                base_url = f"http://{handshake['host']}:{handshake['port']}"
                break
        assert base_url is not None, "Did not receive server.ready handshake"
        yield base_url, {"X-MC-Token": token}
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
        stderr_file.close()


def _wait_segment_done(
    base_url: str,
    headers: dict[str, str],
    meeting_id: str,
    segment_id: str,
    timeout_s: float = 10.0,
) -> dict[str, Any]:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        code, body = _http_json(
            "GET", f"{base_url}/api/v1/meetings/{meeting_id}/segments", headers=headers
        )
        assert code == 200
        for item in body.get("items", []):
            if item["segment_id"] == segment_id and item["status"] in ("done", "failed"):
                return item
        time.sleep(0.08)
    raise AssertionError(f"Segment {segment_id} did not finish within {timeout_s}s")


def _wait_qa_done(
    base_url: str,
    headers: dict[str, str],
    meeting_id: str,
    ask_id: str,
    timeout_s: float = 10.0,
) -> dict[str, Any]:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        code, body = _http_json(
            "GET", f"{base_url}/api/v1/meetings/{meeting_id}/qas", headers=headers
        )
        assert code == 200
        for item in body.get("items", []):
            if item["ask_id"] == ask_id and item["status"] in ("done", "failed"):
                return item
        time.sleep(0.08)
    raise AssertionError(f"QA {ask_id} did not finish within {timeout_s}s")


def test_m7_mid_meeting_kb_scope_switch_and_clear_e2e_mock(
    live_backend: tuple[str, dict[str, str]],
) -> None:
    base_url, headers = live_backend

    # Create KB A & KB B and upload distinct domain PRDs
    code, kb_a_res = _http_json(
        "POST", f"{base_url}/api/v1/kbs", headers=headers, body={"name": "订单域PRD"}
    )
    assert code == 201
    kb_a = kb_a_res["id"]

    code, kb_b_res = _http_json(
        "POST", f"{base_url}/api/v1/kbs", headers=headers, body={"name": "风控域PRD"}
    )
    assert code == 201
    kb_b = kb_b_res["id"]

    code, _ = _http_multipart(
        f"{base_url}/api/v1/kbs/{kb_a}/documents/upload",
        headers=headers,
        field_name="file",
        filename="order.md",
        file_bytes="# 订单取消\n\n未支付订单 30 分钟后自动释放库存。\n".encode("utf-8"),
        content_type="text/markdown",
        extra_fields={"conflict_policy": "overwrite"},
    )
    assert code in (200, 201)

    code, _ = _http_multipart(
        f"{base_url}/api/v1/kbs/{kb_b}/documents/upload",
        headers=headers,
        field_name="file",
        filename="risk.md",
        file_bytes="# 蓝鲸反欺诈风控\n\n蓝鲸反欺诈风控在单日异常退款超 5 次时触发人工冻结。\n".encode(
            "utf-8"
        ),
        content_type="text/markdown",
        extra_fields={"conflict_policy": "overwrite"},
    )
    assert code in (200, 201)

    # Start a replay meeting (verifies replay is not blocked by KB selection)
    script = json.dumps(
        [{"channel": "loopback", "text": "好的", "duration_ms": 120}],
        ensure_ascii=False,
    ).encode("utf-8")
    code, replay_res = _http_multipart(
        f"{base_url}/api/v1/meetings/replay",
        headers=headers,
        field_name="file",
        filename="m7-scope.json",
        file_bytes=script,
        content_type="application/json",
        extra_fields={"meeting_title": "M7会中切库E2E", "speed": "20.0"},
    )
    assert code == 202
    meeting_id = replay_res["meeting_id"]

    # Scope meeting strictly to kb_a
    code, scope1 = _http_json(
        "PUT",
        f"{base_url}/api/v1/meetings/{meeting_id}/kb-scope",
        headers=headers,
        body={"kb_ids": [kb_a]},
    )
    assert code == 200
    assert scope1 == {"meeting_id": meeting_id, "kb_ids": [kb_a]}

    # Explain #1: scoped to kb_a only -> must NOT cite kb_b
    code, exp1 = _http_json(
        "POST",
        f"{base_url}/api/v1/meetings/{meeting_id}/explain-now",
        headers=headers,
        body={"text": "蓝鲸反欺诈风控在单日异常退款超 5 次时触发人工冻结。"},
    )
    assert code == 202
    seg1 = _wait_segment_done(base_url, headers, meeting_id, exp1["segment_id"])
    assert seg1["status"] == "done"
    assert kb_b not in {c["kb_id"] for c in seg1["explanation"]["citations"]}
    seg1_md = seg1["explanation"]["content_md"]

    # Mid-meeting switch: add kb_b (with duplicate kb_a to verify dedup order)
    code, scope2 = _http_json(
        "PUT",
        f"{base_url}/api/v1/meetings/{meeting_id}/kb-scope",
        headers=headers,
        body={"kb_ids": [kb_a, kb_b, kb_a]},
    )
    assert code == 200
    assert scope2 == {"meeting_id": meeting_id, "kb_ids": [kb_a, kb_b]}

    # Explain #2: now cites kb_b; seg1 remains untouched
    code, exp2 = _http_json(
        "POST",
        f"{base_url}/api/v1/meetings/{meeting_id}/explain-now",
        headers=headers,
        body={"text": "蓝鲸反欺诈风控在单日异常退款超 5 次时触发人工冻结。"},
    )
    assert code == 202
    seg2 = _wait_segment_done(base_url, headers, meeting_id, exp2["segment_id"])
    assert seg2["status"] == "done"
    assert kb_b in {c["kb_id"] for c in seg2["explanation"]["citations"]}

    code, all_segs = _http_json(
        "GET", f"{base_url}/api/v1/meetings/{meeting_id}/segments", headers=headers
    )
    assert code == 200
    seg1_after = next(s for s in all_segs["items"] if s["segment_id"] == seg1["segment_id"])
    assert seg1_after["explanation"]["content_md"] == seg1_md

    # Follow-up ask reads updated scope (kb_a + kb_b)
    code, ask1 = _http_json(
        "POST",
        f"{base_url}/api/v1/meetings/{meeting_id}/ask",
        headers=headers,
        body={"question": "蓝鲸反欺诈风控触发人工冻结的阈值是多少？"},
    )
    assert code == 202
    qa1 = _wait_qa_done(base_url, headers, meeting_id, ask1["ask_id"])
    assert qa1["status"] == "done"
    assert kb_b in {c["kb_id"] for c in qa1["citations"]}

    # Clear scope to [] -> searches all enabled KBs (still cites kb_b)
    code, scope3 = _http_json(
        "PUT",
        f"{base_url}/api/v1/meetings/{meeting_id}/kb-scope",
        headers=headers,
        body={"kb_ids": []},
    )
    assert code == 200
    assert scope3 == {"meeting_id": meeting_id, "kb_ids": []}

    code, ask2 = _http_json(
        "POST",
        f"{base_url}/api/v1/meetings/{meeting_id}/ask",
        headers=headers,
        body={"question": "蓝鲸反欺诈风控异常退款规则"},
    )
    assert code == 202
    qa2 = _wait_qa_done(base_url, headers, meeting_id, ask2["ask_id"])
    assert qa2["status"] == "done"
    assert kb_b in {c["kb_id"] for c in qa2["citations"]}


def test_m7_kb_scope_error_codes_and_non_goals_e2e_mock(
    live_backend: tuple[str, dict[str, str]],
) -> None:
    base_url, headers = live_backend

    # Disabling default KB is explicitly allowed
    code, patch_res = _http_json(
        "PATCH",
        f"{base_url}/api/v1/kbs/default",
        headers=headers,
        body={"enabled": False},
    )
    assert code == 200
    assert patch_res["enabled"] is False

    # Replay works with zero enabled KBs (no KB_SCOPE_REQUIRED)
    script = json.dumps(
        [{"channel": "loopback", "text": "没有启用知识库也可以正常开始回放会议。", "duration_ms": 150}],
        ensure_ascii=False,
    ).encode("utf-8")
    code, replay_res = _http_multipart(
        f"{base_url}/api/v1/meetings/replay",
        headers=headers,
        field_name="file",
        filename="no-kb.json",
        file_bytes=script,
        content_type="application/json",
        extra_fields={"speed": "20.0"},
    )
    assert code == 202
    meeting_id = replay_res["meeting_id"]

    # 404 MEETING_NOT_FOUND
    code, err1 = _http_json(
        "PUT",
        f"{base_url}/api/v1/meetings/mtg_missing_e2e/kb-scope",
        headers=headers,
        body={"kb_ids": []},
    )
    assert code == 404
    assert err1["error"]["code"] == "MEETING_NOT_FOUND"

    # 404 KB_NOT_FOUND
    code, err2 = _http_json(
        "PUT",
        f"{base_url}/api/v1/meetings/{meeting_id}/kb-scope",
        headers=headers,
        body={"kb_ids": ["kb_missing_e2e"]},
    )
    assert code == 404
    assert err2["error"]["code"] == "KB_NOT_FOUND"
    assert err2["error"]["details"]["kb_id"] == "kb_missing_e2e"

    # 422 VALIDATION_ERROR for disabled default KB
    code, err3 = _http_json(
        "PUT",
        f"{base_url}/api/v1/meetings/{meeting_id}/kb-scope",
        headers=headers,
        body={"kb_ids": ["default"]},
    )
    assert code == 422
    assert err3["error"]["code"] == "VALIDATION_ERROR"
    assert err3["error"]["details"]["disabled_kb_ids"] == ["default"]
