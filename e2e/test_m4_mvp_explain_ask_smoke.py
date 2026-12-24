"""Cross-process M4 MVP Semantic Segment, RAG Explain & Follow-up Ask contract smoke tests.

Verifies Contract 04 (docs/04-api/04-Semantic-Explain-Ask-Overlay-Contract-v0.1.md) against
a real Python backend subprocess bound to 127.0.0.1 with an OS-assigned port (MC_PORT=0)
and an isolated temporary MC_DATA_DIR.

Anti-Fake scope note:
- Exercises the full M4 MVP pipeline across process boundaries:
  1. Empty KB anti-hallucination rule ("知识库中未找到相关内容", citations == []) + short
     greeting filtering ("好的" kept in transcript but not segmented for explanation).
  2. Chinese PRD Markdown upload into default KB -> meeting script replay -> automatic
     semantic segmentation -> streaming 4-section RAG explanation (talk/logic/relation/questions)
     -> real chunk_id citation lookup against GET /api/v1/documents/{doc_id} -> SQLite v4
     persistence check via GET /api/v1/meetings/{meeting_id}/segments.
  3. Card feedback persistence (PATCH /api/v1/segments/{segment_id}/feedback) and concise
     verbosity regeneration (POST /api/v1/segments/{segment_id}/regenerate with verbosity="concise"
     yielding non-empty talk & questions and empty logic & relation).
  4. In-meeting follow-up Q&A streaming (POST /api/v1/meetings/{meeting_id}/ask -> WS ask.delta
     + ask.done with citations) and SQLite v4 persistence via GET /api/v1/meetings/{meeting_id}/qas.
- Runs with deterministic Mock LLM & 64-dim Mock Embedding providers (asserting is_mock == True).
- Does NOT exercise real remote cloud LLM/Embedding/ASR API keys, real Windows WASAPI hardware
  capture, or Electron desktop floating-window UI interaction.
- M4 explain/ask routes are landed on develop: GET /api/v1/meetings/probe_m4/segments is
  strictly asserted to return 200 or 404 with error.code == "MEETING_NOT_FOUND" (no 404
  auto-skip) so any accidental route removal fails immediately.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import queue
import secrets
import select
import socket
import struct
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
BACKEND_DIR = REPO_ROOT / "backend"
BACKEND_MAIN = BACKEND_DIR / "app" / "main.py"

pytestmark = pytest.mark.skipif(
    not BACKEND_MAIN.is_file(),
    reason=(
        "backend/app/main.py not present in this branch yet "
        "(Anti-Fake: backend skeleton missing; skipping real subprocess smoke)"
    ),
)

_WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"

# Bypass Windows system HTTP_PROXY / HTTPS_PROXY when talking to 127.0.0.1
_NO_PROXY_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


class _WSClosed(Exception):
    def __init__(self, code: int | None, reason: str = "") -> None:
        super().__init__(f"WebSocket closed (code={code}, reason={reason!r})")
        self.code = code
        self.reason = reason


class _WSHandshakeRejected(Exception):
    def __init__(self, status_code: int, header_text: str) -> None:
        super().__init__(f"WebSocket handshake rejected with HTTP {status_code}")
        self.status_code = status_code
        self.header_text = header_text


class _SimpleWSClient:
    """Minimal stdlib-only RFC 6455 client for local 127.0.0.1 contract tests."""

    def __init__(self, host: str, port: int, path: str, timeout: float = 5.0) -> None:
        self._sock = socket.create_connection((host, port), timeout=timeout)
        self._sock.settimeout(timeout)
        self._buf = bytearray()
        self._send_lock = threading.Lock()
        self._handshake(host, port, path)

    def _handshake(self, host: str, port: int, path: str) -> None:
        ws_key = base64.b64encode(os.urandom(16)).decode("ascii")
        request = (
            f"GET {path} HTTP/1.1\r\n"
            f"Host: {host}:{port}\r\n"
            "Upgrade: websocket\r\n"
            "Connection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {ws_key}\r\n"
            "Sec-WebSocket-Version: 13\r\n"
            "\r\n"
        ).encode("ascii")
        self._sock.sendall(request)

        while b"\r\n\r\n" not in self._buf:
            chunk = self._sock.recv(4096)
            if not chunk:
                self.close_socket()
                raise EOFError("Connection closed during WebSocket handshake")
            self._buf.extend(chunk)

        sep = self._buf.index(b"\r\n\r\n")
        raw_headers = bytes(self._buf[:sep]).decode("latin-1")
        del self._buf[: sep + 4]

        lines = raw_headers.split("\r\n")
        status_parts = lines[0].split(" ", 2)
        status_code = int(status_parts[1]) if len(status_parts) >= 2 else 0
        if status_code != 101:
            self.close_socket()
            raise _WSHandshakeRejected(status_code, raw_headers)

        headers: dict[str, str] = {}
        for line in lines[1:]:
            if ":" in line:
                k, v = line.split(":", 1)
                headers[k.strip().lower()] = v.strip()

        expected_accept = base64.b64encode(
            hashlib.sha1((ws_key + _WS_GUID).encode("ascii")).digest()
        ).decode("ascii")
        actual_accept = headers.get("sec-websocket-accept", "")
        if actual_accept != expected_accept:
            self.close_socket()
            raise ValueError(
                f"Invalid Sec-WebSocket-Accept: got {actual_accept!r}, expected {expected_accept!r}"
            )

    def has_data_ready(self, wait_s: float = 0.1) -> bool:
        if len(self._buf) > 0:
            return True
        if self._sock.fileno() < 0:
            return False
        readable, _, _ = select.select([self._sock], [], [], wait_s)
        return bool(readable)

    def _read_exact(self, n: int) -> bytes:
        while len(self._buf) < n:
            chunk = self._sock.recv(max(4096, n - len(self._buf)))
            if not chunk:
                raise EOFError("WebSocket stream closed unexpectedly")
            self._buf.extend(chunk)
        data = bytes(self._buf[:n])
        del self._buf[:n]
        return data

    def _send_frame(self, opcode: int, payload: bytes) -> None:
        header = bytearray()
        header.append(0x80 | (opcode & 0x0F))
        length = len(payload)
        if length < 126:
            header.append(0x80 | length)
        elif length < 65536:
            header.append(0x80 | 126)
            header.extend(struct.pack("!H", length))
        else:
            header.append(0x80 | 127)
            header.extend(struct.pack("!Q", length))

        mask_key = os.urandom(4)
        header.extend(mask_key)
        masked = bytes(b ^ mask_key[i % 4] for i, b in enumerate(payload))
        with self._send_lock:
            self._sock.sendall(bytes(header) + masked)

    def send_json(self, obj: dict[str, Any]) -> None:
        self._send_frame(0x1, json.dumps(obj, ensure_ascii=False).encode("utf-8"))

    def recv_json(self, timeout: float = 5.0) -> dict[str, Any]:
        self._sock.settimeout(timeout)
        fragments: list[bytes] = []
        while True:
            b0, b1 = self._read_exact(2)
            fin = (b0 >> 7) & 1
            opcode = b0 & 0x0F
            masked = (b1 >> 7) & 1
            length = b1 & 0x7F

            if length == 126:
                length = struct.unpack("!H", self._read_exact(2))[0]
            elif length == 127:
                length = struct.unpack("!Q", self._read_exact(8))[0]

            mask_key = self._read_exact(4) if masked else b""
            payload = self._read_exact(length)
            if masked:
                payload = bytes(b ^ mask_key[i % 4] for i, b in enumerate(payload))

            if opcode == 0x8:
                code = struct.unpack("!H", payload[:2])[0] if len(payload) >= 2 else None
                reason = payload[2:].decode("utf-8", errors="replace") if len(payload) > 2 else ""
                self.close_socket()
                raise _WSClosed(code, reason)
            if opcode == 0x9:
                self._send_frame(0xA, payload)
                continue
            if opcode == 0xA:
                continue

            if opcode in (0x1, 0x0):
                fragments.append(payload)
                if fin:
                    text = b"".join(fragments).decode("utf-8")
                    return json.loads(text)
            else:
                raise ValueError(f"Unexpected WebSocket opcode: {opcode}")

    def close(self, code: int = 1000) -> None:
        try:
            self._send_frame(0x8, struct.pack("!H", code))
        except OSError:
            pass
        finally:
            self.close_socket()

    def close_socket(self) -> None:
        try:
            self._sock.close()
        except OSError:
            pass


class _WSEventCollector:
    """Background WebSocket frame collector so fast replays (speed=20.0) never miss events."""

    def __init__(self, ws: _SimpleWSClient) -> None:
        self.ws = ws
        self._events: list[dict[str, Any]] = []
        self._error: BaseException | None = None
        self._stop = threading.Event()
        self._cond = threading.Condition()
        self._thread = threading.Thread(target=self._run, daemon=True)

    def start(self) -> _WSEventCollector:
        self._thread.start()
        return self

    def _run(self) -> None:
        try:
            while not self._stop.is_set():
                if not self.ws.has_data_ready(wait_s=0.05):
                    continue
                msg = self.ws.recv_json(timeout=5.0)
                with self._cond:
                    self._events.append(msg)
                    self._cond.notify_all()
        except (_WSClosed, EOFError, OSError):
            if not self._stop.is_set():
                with self._cond:
                    self._cond.notify_all()
        except BaseException as exc:  # pragma: no cover - surfaced on snapshot/wait
            self._error = exc
            with self._cond:
                self._cond.notify_all()

    def snapshot(self) -> list[dict[str, Any]]:
        with self._cond:
            return list(self._events)

    def wait_for_event(self, timeout: float = 0.1) -> None:
        with self._cond:
            self._cond.wait(timeout=timeout)

    def stop(self) -> None:
        self._stop.set()
        self.ws.close()
        self._thread.join(timeout=2.0)

    def __enter__(self) -> _WSEventCollector:
        return self.start()

    def __exit__(self, *_exc: object) -> None:
        self.stop()


def _http_request(
    url: str,
    *,
    method: str = "GET",
    token: str | None = None,
    headers: dict[str, str] | None = None,
    data: bytes | None = None,
    timeout: float = 15.0,
) -> tuple[int, dict[str, str], Any, str]:
    req_headers: dict[str, str] = {"Accept": "application/json"}
    if token is not None:
        req_headers["X-MC-Token"] = token
    if headers:
        req_headers.update(headers)

    req = urllib.request.Request(url, data=data, headers=req_headers, method=method)
    try:
        with _NO_PROXY_OPENER.open(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            resp_headers = {k.lower(): v for k, v in resp.headers.items()}
            try:
                parsed = json.loads(raw) if raw.strip() else None
            except json.JSONDecodeError:
                parsed = None
            return resp.status, resp_headers, parsed, raw
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        resp_headers = {k.lower(): v for k, v in exc.headers.items()} if exc.headers else {}
        try:
            parsed = json.loads(raw) if raw.strip() else None
        except json.JSONDecodeError:
            parsed = None
        return exc.code, resp_headers, parsed, raw


def _http_json(
    url: str,
    *,
    method: str = "GET",
    token: str | None = None,
    payload: dict[str, Any] | None = None,
    timeout: float = 15.0,
) -> tuple[int, Any, str]:
    headers: dict[str, str] = {}
    data: bytes | None = None
    if payload is not None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    status, _resp_headers, parsed, raw = _http_request(
        url,
        method=method,
        token=token,
        headers=headers,
        data=data,
        timeout=timeout,
    )
    return status, parsed, raw


def _http_multipart_upload(
    url: str,
    *,
    token: str,
    filename: str,
    file_bytes: bytes,
    content_type: str,
    fields: dict[str, str] | None = None,
    timeout: float = 20.0,
) -> tuple[int, Any, str]:
    boundary = f"----MeetingCopilotM4Smoke{secrets.token_hex(8)}"
    parts: list[bytes] = []

    if fields:
        for key, value in fields.items():
            parts.append(
                (
                    f"--{boundary}\r\n"
                    f'Content-Disposition: form-data; name="{key}"\r\n'
                    "\r\n"
                    f"{value}\r\n"
                ).encode("utf-8")
            )

    safe_filename = filename.replace('"', "")
    parts.append(
        (
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="file"; filename="{safe_filename}"\r\n'
            f"Content-Type: {content_type}\r\n"
            "\r\n"
        ).encode("utf-8")
        + file_bytes
        + b"\r\n"
    )
    parts.append(f"--{boundary}--\r\n".encode("utf-8"))
    body = b"".join(parts)

    status, _resp_headers, parsed, raw = _http_request(
        url,
        method="POST",
        token=token,
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
        data=body,
        timeout=timeout,
    )
    return status, parsed, raw


class _BackendSubprocess:
    """Launch backend/app/main.py with MC_PORT=0 and await server.ready JSON handshake."""

    def __init__(self, data_dir: Path, token: str | None = None, startup_timeout: float = 20.0) -> None:
        self.data_dir = data_dir
        self.token = token or secrets.token_hex(32)
        self.startup_timeout = startup_timeout
        self.proc: subprocess.Popen[str] | None = None
        self.handshake: dict[str, Any] = {}
        self.host: str = ""
        self.port: int = 0
        self.version: str = ""
        self._stdout_lines: list[str] = []
        self._stderr_lines: list[str] = []
        self._stdout_queue: queue.Queue[str | None] = queue.Queue()
        self._threads: list[threading.Thread] = []
        # Cached state across M4 tests when run sequentially
        self.seeded_prd_doc_id: str | None = None
        self.seeded_meeting_id: str | None = None
        self.seeded_segment_id: str | None = None

    @property
    def base_url(self) -> str:
        return f"http://{self.host}:{self.port}"

    def stdout_text(self) -> str:
        return "".join(self._stdout_lines)

    def stderr_text(self) -> str:
        return "".join(self._stderr_lines)

    def _drain_stdout(self, stream: Any) -> None:
        try:
            for line in stream:
                self._stdout_lines.append(line)
                self._stdout_queue.put(line)
        finally:
            self._stdout_queue.put(None)

    def _drain_stderr(self, stream: Any) -> None:
        for line in stream:
            self._stderr_lines.append(line)

    def start(self) -> _BackendSubprocess:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        env = os.environ.copy()
        existing_pypath = env.get("PYTHONPATH", "")
        pypath_parts = [str(BACKEND_DIR)]
        if existing_pypath:
            pypath_parts.append(existing_pypath)
        env.update(
            {
                "MC_HOST": "127.0.0.1",
                "MC_PORT": "0",
                "MC_AUTH_TOKEN": self.token,
                "MC_DATA_DIR": str(self.data_dir),
                "MC_LOG_LEVEL": "INFO",
                "PYTHONUNBUFFERED": "1",
                "PYTHONPATH": os.pathsep.join(pypath_parts),
            }
        )

        self.proc = subprocess.Popen(
            [sys.executable, "-m", "app.main"],
            cwd=str(BACKEND_DIR),
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        assert self.proc.stdout is not None
        assert self.proc.stderr is not None

        t_out = threading.Thread(target=self._drain_stdout, args=(self.proc.stdout,), daemon=True)
        t_err = threading.Thread(target=self._drain_stderr, args=(self.proc.stderr,), daemon=True)
        t_out.start()
        t_err.start()
        self._threads = [t_out, t_err]

        deadline = time.monotonic() + self.startup_timeout
        while time.monotonic() < deadline:
            remaining = max(0.05, deadline - time.monotonic())
            try:
                line = self._stdout_queue.get(timeout=min(0.25, remaining))
            except queue.Empty:
                if self.proc.poll() is not None:
                    break
                continue

            if line is None:
                break

            stripped = line.strip()
            if not stripped.startswith("{"):
                continue
            try:
                candidate = json.loads(stripped)
            except json.JSONDecodeError:
                continue

            if isinstance(candidate, dict) and candidate.get("event") == "server.ready":
                self.handshake = candidate
                self.host = str(candidate["host"])
                self.port = int(candidate["port"])
                self.version = str(candidate.get("version", ""))
                return self

        self.stop()
        raise AssertionError(
            "Backend failed to emit server.ready handshake within timeout.\n"
            f"exit_code={self.proc.returncode if self.proc else None}\n"
            f"stdout:\n{self.stdout_text()}\n"
            f"stderr:\n{self.stderr_text()}"
        )

    def stop(self) -> None:
        if self.proc is None:
            return
        if self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=5.0)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait(timeout=5.0)
        for thread in self._threads:
            thread.join(timeout=1.0)


def _open_authenticated_ws(backend: _BackendSubprocess) -> _SimpleWSClient:
    """Connect /ws/events with auth token and consume the initial status handshake."""
    query = urllib.parse.urlencode({"token": backend.token})
    ws = _SimpleWSClient(backend.host, backend.port, f"/ws/events?{query}", timeout=5.0)
    try:
        initial = ws.recv_json(timeout=5.0)
        assert initial.get("type") == "status", f"Expected initial status event, got: {initial}"
        return ws
    except Exception:
        ws.close()
        raise


def _is_meeting_ended(backend: _BackendSubprocess, meeting_id: str) -> bool:
    status, body, _raw = _http_json(
        f"{backend.base_url}/api/v1/meetings/current", token=backend.token
    )
    if status != 200 or not isinstance(body, dict):
        return False
    meeting = body.get("meeting") if "meeting" in body else body
    if meeting is None:
        return True
    if not isinstance(meeting, dict):
        return False
    if meeting.get("id") and meeting.get("id") != meeting_id:
        return True
    return meeting.get("status") == "ended"


def _ensure_session_idle(backend: _BackendSubprocess) -> None:
    """Best-effort stop if a meeting remained active so subsequent tests avoid 409."""
    status, body, _raw = _http_json(
        f"{backend.base_url}/api/v1/meetings/current", token=backend.token
    )
    if status != 200 or not isinstance(body, dict):
        return
    meeting = body.get("meeting") if "meeting" in body else body
    if not isinstance(meeting, dict) or meeting.get("status") not in {"active", "paused"}:
        return

    ws = _open_authenticated_ws(backend)
    try:
        ws.send_json(
            {
                "type": "control",
                "ts_ms": int(time.time() * 1000),
                "seq": 1,
                "payload": {"action": "stop"},
            }
        )
        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline:
            if ws.has_data_ready(wait_s=0.1):
                msg = ws.recv_json(timeout=2.0)
                if msg.get("type") == "status" and msg.get("payload", {}).get("state") == "idle":
                    break
    finally:
        ws.close()


def _extract_items(body: Any) -> list[dict[str, Any]]:
    if isinstance(body, dict) and isinstance(body.get("items"), list):
        return body["items"]
    if isinstance(body, list):
        return body
    raise AssertionError(f"Unexpected list payload shape: {body!r}")


def _clear_default_kb_documents(backend: _BackendSubprocess) -> None:
    status, body, raw = _http_json(
        f"{backend.base_url}/api/v1/kbs/default/documents",
        token=backend.token,
    )
    assert status == 200, f"GET /api/v1/kbs/default/documents failed: {status} {raw}"
    for doc in _extract_items(body):
        doc_id = doc.get("id")
        if isinstance(doc_id, str) and doc_id:
            del_status, _del_body, del_raw = _http_json(
                f"{backend.base_url}/api/v1/documents/{doc_id}",
                method="DELETE",
                token=backend.token,
            )
            assert del_status in {200, 404}, f"DELETE /api/v1/documents/{doc_id} failed: {del_status} {del_raw}"


def _sample_points_v2_prd_markdown() -> str:
    return (
        "# 积分体系 PRD V2\n\n"
        "## 3. 积分规则\n\n"
        "### 3.2 过期策略\n\n"
        "V2 积分按自然年每年 12 月 31 日统一清零，商城抵扣按 100 积分抵 1 元。\n"
        "所有在自然年度内发放的会员积分均于当年 12 月 31 日 23:59:59 集中过期清零，"
        "不支持跨年滚动顺延；积分商城消费抵扣比例固定为 100 积分抵扣人民币 1 元。\n"
    )


def _wait_for_replay_and_explain_done(
    backend: _BackendSubprocess,
    collector: _WSEventCollector,
    meeting_id: str,
    *,
    min_finals: int = 1,
    min_explain_done: int = 1,
    timeout: float = 25.0,
) -> list[dict[str, Any]]:
    """Wait until replay finishes and expected explain.done events arrive on WS."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if collector._error is not None:
            raise AssertionError(f"WS collector error: {collector._error}") from collector._error

        events = collector.snapshot()
        finals = [
            e
            for e in events
            if e.get("type") == "transcript.final"
            and isinstance(e.get("payload"), dict)
            and e["payload"].get("meeting_id") == meeting_id
        ]
        explain_dones = [
            e
            for e in events
            if e.get("type") == "explain.done"
            and isinstance(e.get("payload"), dict)
            and e["payload"].get("meeting_id") == meeting_id
        ]

        if (
            len(finals) >= min_finals
            and len(explain_dones) >= min_explain_done
            and _is_meeting_ended(backend, meeting_id)
        ):
            time.sleep(0.15)
            return collector.snapshot()

        collector.wait_for_event(timeout=0.1)

    events = collector.snapshot()
    raise AssertionError(
        f"M4 replay+explain for meeting_id={meeting_id!r} did not complete within {timeout}s "
        f"(expected >= {min_finals} finals and >= {min_explain_done} explain.done).\n"
        f"Captured WS events ({len(events)}): {events}\n"
        f"Backend stderr:\n{backend.stderr_text()}"
    )


@pytest.fixture(scope="module")
def m4_backend(tmp_path_factory: pytest.TempPathFactory) -> Iterator[_BackendSubprocess]:
    data_dir = tmp_path_factory.mktemp("m4_mvp_explain_ask_smoke_data")
    backend = _BackendSubprocess(data_dir).start()
    try:
        status, body, raw = _http_json(
            f"{backend.base_url}/api/v1/meetings/probe_m4/segments",
            token=backend.token,
        )
        err_code = (
            body.get("error", {}).get("code")
            if isinstance(body, dict) and isinstance(body.get("error"), dict)
            else None
        )
        # M4-BE-001 is landed on develop: require M4 segments route to be mounted
        # (200 or domain 404 MEETING_NOT_FOUND). Missing route fails immediately.
        assert status == 200 or (status == 404 and err_code == "MEETING_NOT_FOUND"), (
            "M4 explain/ask routes must be online on develop; unexpected status probing "
            f"GET /api/v1/meetings/probe_m4/segments: {status} {raw}"
        )
        yield backend
    finally:
        backend.stop()


def _set_auto_explain(backend: _BackendSubprocess, enabled: bool) -> None:
    status, settings, raw = _http_json(
        f"{backend.base_url}/api/v1/settings",
        token=backend.token,
    )
    assert status == 200 and isinstance(settings, dict), raw
    settings.setdefault("explain", {})["auto_explain"] = enabled
    put_status, _, put_raw = _http_json(
        f"{backend.base_url}/api/v1/settings",
        method="PUT",
        token=backend.token,
        payload=settings,
    )
    assert put_status == 200, put_raw


def test_m4_default_paused_auto_explain_and_manual_explain_now(
    m4_backend: _BackendSubprocess,
) -> None:
    """CCR-023: auto_explain defaults to false; manual explain-now explains all new utterances."""
    _clear_default_kb_documents(m4_backend)
    _set_auto_explain(m4_backend, False)

    script_payload = {
        "title": "默认暂停自动解释E2E验证",
        "utterances": [
            {
                "channel": "loopback",
                "text": "本次评审第一条：积分过期从自然年清零改成滚动12个月。",
                "start_ms": 0,
                "end_ms": 1500,
            },
            {
                "channel": "loopback",
                "text": "第二条：过期前30天通过站内信和短信提前通知用户。",
                "start_ms": 4200,
                "end_ms": 6000,
            },
        ],
    }
    script_bytes = json.dumps(script_payload, ensure_ascii=False).encode("utf-8")

    ws = _open_authenticated_ws(m4_backend)
    try:
        with _WSEventCollector(ws) as collector:
            status, replay_resp, raw = _http_multipart_upload(
                f"{m4_backend.base_url}/api/v1/meetings/replay",
                token=m4_backend.token,
                filename="m4_default_paused.json",
                file_bytes=script_bytes,
                content_type="application/json; charset=utf-8",
                fields={"meeting_title": "默认暂停自动解释E2E验证", "speed": "20.0"},
            )
            assert status == 202 and isinstance(replay_resp, dict), raw
            meeting_id = str(replay_resp["meeting_id"])

            deadline = time.monotonic() + 20.0
            while time.monotonic() < deadline:
                snap = collector.snapshot()
                finals = [
                    e
                    for e in snap
                    if e.get("type") == "transcript.final"
                    and isinstance(e.get("payload"), dict)
                    and e["payload"].get("meeting_id") == meeting_id
                ]
                saw_idle = any(
                    e.get("type") == "status"
                    and isinstance(e.get("payload"), dict)
                    and e["payload"].get("state") == "idle"
                    for e in snap
                )
                if len(finals) >= 2 and saw_idle:
                    break
                collector.wait_for_event(timeout=0.1)

            snap = collector.snapshot()
            assert [
                e
                for e in snap
                if e.get("type") in {"segment.created", "explain.delta", "explain.done"}
                and isinstance(e.get("payload"), dict)
                and e["payload"].get("meeting_id") == meeting_id
            ] == []

            # Explicit manual explain-now generates 1 card with empty-KB anti-hallucination
            st_exp, exp_body, raw_exp = _http_json(
                f"{m4_backend.base_url}/api/v1/meetings/{meeting_id}/explain-now",
                method="POST",
                token=m4_backend.token,
                payload={},
            )
            assert st_exp == 202 and isinstance(exp_body, dict), raw_exp
            events = _wait_for_replay_and_explain_done(
                m4_backend,
                collector,
                meeting_id,
                min_finals=2,
                min_explain_done=1,
                timeout=20.0,
            )
            done = [
                e["payload"]
                for e in events
                if e.get("type") == "explain.done"
                and isinstance(e.get("payload"), dict)
                and e["payload"].get("meeting_id") == meeting_id
            ][0]
            assert "知识库中未找到相关内容" in done["sections"]["relation"]
            assert done["citations"] == []

            # Second explain-now with no new utterances returns 400 NO_UTTERANCE_TO_EXPLAIN
            st_rep, rep_body, _ = _http_json(
                f"{m4_backend.base_url}/api/v1/meetings/{meeting_id}/explain-now",
                method="POST",
                token=m4_backend.token,
                payload={},
            )
            assert st_rep == 400
            assert rep_body["error"]["code"] == "NO_UTTERANCE_TO_EXPLAIN"
    finally:
        _ensure_session_idle(m4_backend)


def test_m4_empty_kb_anti_hallucination_and_greeting_filter(
    m4_backend: _BackendSubprocess,
) -> None:
    """Verify short greetings are filtered and empty KB enforces anti-hallucination rule."""
    _clear_default_kb_documents(m4_backend)
    _set_auto_explain(m4_backend, True)

    status, docs_body, raw = _http_json(
        f"{m4_backend.base_url}/api/v1/kbs/default/documents",
        token=m4_backend.token,
    )
    assert status == 200, raw
    assert _extract_items(docs_body) == [], f"Expected empty default KB, got: {docs_body}"

    greeting_text = "好的"
    business_text = "这次积分过期改成滚动12个月，和V2的自然年清零不一样，商城那边抵扣口径不变。"
    script_payload = {
        "title": "积分体系V3空知识库评审",
        "utterances": [
            {
                "channel": "loopback",
                "text": greeting_text,
                "start_ms": 0,
                "end_ms": 300,
            },
            {
                "channel": "loopback",
                "text": business_text,
                "start_ms": 400,
                "end_ms": 2600,
            },
        ],
    }
    script_bytes = json.dumps(script_payload, ensure_ascii=False).encode("utf-8")

    ws = _open_authenticated_ws(m4_backend)
    try:
        with _WSEventCollector(ws) as collector:
            status, replay_resp, raw = _http_multipart_upload(
                f"{m4_backend.base_url}/api/v1/meetings/replay",
                token=m4_backend.token,
                filename="m4_empty_kb_greeting_and_business.json",
                file_bytes=script_bytes,
                content_type="application/json; charset=utf-8",
                fields={
                    "meeting_title": "积分体系V3空知识库评审",
                    "speed": "20.0",
                },
            )
            assert status == 202, f"POST /api/v1/meetings/replay failed: {status} {raw}"
            assert isinstance(replay_resp, dict), raw
            meeting_id = replay_resp.get("meeting_id")
            assert isinstance(meeting_id, str) and meeting_id, replay_resp

            events = _wait_for_replay_and_explain_done(
                m4_backend,
                collector,
                meeting_id,
                min_finals=2,
                min_explain_done=1,
                timeout=25.0,
            )
    finally:
        _ensure_session_idle(m4_backend)

    # 1. Both utterances (greeting + business statement) must remain in transcript.final
    finals = [
        ev["payload"]
        for ev in events
        if ev.get("type") == "transcript.final"
        and isinstance(ev.get("payload"), dict)
        and ev["payload"].get("meeting_id") == meeting_id
    ]
    assert len(finals) == 2, f"Expected 2 transcript.final events, got: {finals}"

    # 2. Short greeting "好的" must NOT produce its own standalone explanation segment
    seg_created = [
        ev
        for ev in events
        if ev.get("type") == "segment.created"
        and isinstance(ev.get("payload"), dict)
        and ev["payload"].get("meeting_id") == meeting_id
    ]
    assert len(seg_created) == 1, (
        f"Expected exactly 1 segment.created (greeting filtered, business utterance segmented), "
        f"got {len(seg_created)}: {seg_created}"
    )
    seg_payload = seg_created[0]["payload"]
    segment_id = seg_payload.get("segment_id")
    assert isinstance(segment_id, str) and segment_id, seg_payload
    assert seg_payload.get("raw_text", "").strip() != greeting_text, seg_payload
    assert "滚动12个月" in seg_payload.get("raw_text", ""), seg_payload

    # 3. Verify WS streaming sequence: segment.created -> explain.delta -> explain.done
    deltas = [
        ev
        for ev in events
        if ev.get("type") == "explain.delta"
        and isinstance(ev.get("payload"), dict)
        and ev["payload"].get("segment_id") == segment_id
    ]
    dones = [
        ev
        for ev in events
        if ev.get("type") == "explain.done"
        and isinstance(ev.get("payload"), dict)
        and ev["payload"].get("segment_id") == segment_id
    ]
    assert len(deltas) >= 1, f"Expected >= 1 explain.delta for {segment_id}; events={events}"
    assert len(dones) == 1, f"Expected 1 explain.done for {segment_id}; dones={dones}"
    assert seg_created[0]["seq"] < deltas[0]["seq"] < dones[0]["seq"], (
        f"Expected seq order segment.created < explain.delta < explain.done: "
        f"created={seg_created[0]['seq']}, delta={deltas[0]['seq']}, done={dones[0]['seq']}"
    )

    # 3b. M16-BE-001 (CCR-009): deltas are provisional; `explain.done` is the authoritative final.
    # 3c. M17-BE-001 (CCR-015): every explain.delta / explain.done carries `attempt` (primary = 1).
    assert all(d["payload"].get("attempt") == 1 for d in deltas), deltas
    assert dones[0]["payload"].get("attempt") == 1, dones[0]["payload"]
    assert deltas[0]["ts_ms"] <= dones[0]["ts_ms"], (
        f"Expected first explain.delta ts_ms <= explain.done ts_ms: "
        f"delta={deltas[0]['ts_ms']}, done={dones[0]['ts_ms']}"
    )

    # 4. Anti-hallucination red line on empty KB
    done_payload = dones[0]["payload"]
    sections = done_payload.get("sections")
    assert isinstance(sections, dict), done_payload
    for section_key in ("talk", "logic", "relation", "questions"):
        joined = "".join(
            d["payload"]["delta"] for d in deltas if d["payload"]["section"] == section_key
        )
        assert joined == sections.get(section_key), (
            f"Mock LLM deltas must concatenate to done section {section_key!r}: "
            f"deltas={joined!r}, done={sections.get(section_key)!r}"
        )
    assert "知识库中未找到相关内容" in sections.get("relation", ""), (
        f"Anti-hallucination violation: empty KB relation section must contain "
        f"'知识库中未找到相关内容', got: {sections}"
    )
    assert done_payload.get("citations") == [], (
        f"Anti-hallucination violation: empty KB citations must be [], got: {done_payload}"
    )
    assert done_payload.get("is_mock") is True, done_payload

    # 5. Cross-check SQLite v4 persistence via GET /api/v1/meetings/{meeting_id}/segments
    status, segs_body, raw = _http_json(
        f"{m4_backend.base_url}/api/v1/meetings/{meeting_id}/segments",
        token=m4_backend.token,
    )
    assert status == 200, f"GET /api/v1/meetings/{meeting_id}/segments failed: {status} {raw}"
    persisted_segs = _extract_items(segs_body)
    assert len(persisted_segs) == 1, persisted_segs
    persisted_exp = persisted_segs[0].get("explanation")
    assert isinstance(persisted_exp, dict), persisted_segs[0]
    assert "知识库中未找到相关内容" in persisted_exp.get("sections", {}).get("relation", ""), (
        persisted_exp
    )
    assert persisted_exp.get("citations") == [], persisted_exp
    assert persisted_exp.get("is_mock") is True, persisted_exp


def _ensure_prd_uploaded_and_replayed(
    m4_backend: _BackendSubprocess,
) -> tuple[str, str, str, list[dict[str, Any]]]:
    """Upload Points V2 PRD into default KB and replay V3 review utterance once."""
    _clear_default_kb_documents(m4_backend)
    _set_auto_explain(m4_backend, True)

    prd_bytes = _sample_points_v2_prd_markdown().encode("utf-8")
    status, uploaded_doc, raw = _http_multipart_upload(
        f"{m4_backend.base_url}/api/v1/kbs/default/documents/upload",
        token=m4_backend.token,
        filename="积分体系PRD-V2.0.md",
        file_bytes=prd_bytes,
        content_type="text/markdown; charset=utf-8",
        fields={"conflict_policy": "overwrite"},
    )
    assert status == 201, f"Upload Points V2 PRD failed: {status} {raw}"
    assert isinstance(uploaded_doc, dict) and uploaded_doc.get("status") == "ready", uploaded_doc
    doc_id = str(uploaded_doc["id"])

    script_payload = {
        "title": "积分体系V3需求评审",
        "utterances": [
            {
                "channel": "loopback",
                "text": "这次积分过期改成滚动12个月，和V2的自然年清零不一样，商城那边抵扣口径不变。",
                "start_ms": 0,
                "end_ms": 2500,
            }
        ],
    }
    script_bytes = json.dumps(script_payload, ensure_ascii=False).encode("utf-8")

    ws = _open_authenticated_ws(m4_backend)
    try:
        with _WSEventCollector(ws) as collector:
            status, replay_resp, raw = _http_multipart_upload(
                f"{m4_backend.base_url}/api/v1/meetings/replay",
                token=m4_backend.token,
                filename="m4_points_v3_review.json",
                file_bytes=script_bytes,
                content_type="application/json; charset=utf-8",
                fields={
                    "meeting_title": "积分体系V3需求评审",
                    "speed": "20.0",
                },
            )
            assert status == 202, f"POST /api/v1/meetings/replay failed: {status} {raw}"
            assert isinstance(replay_resp, dict), raw
            meeting_id = str(replay_resp["meeting_id"])

            events = _wait_for_replay_and_explain_done(
                m4_backend,
                collector,
                meeting_id,
                min_finals=1,
                min_explain_done=1,
                timeout=25.0,
            )
    finally:
        _ensure_session_idle(m4_backend)

    seg_created = [
        ev
        for ev in events
        if ev.get("type") == "segment.created"
        and isinstance(ev.get("payload"), dict)
        and ev["payload"].get("meeting_id") == meeting_id
    ]
    assert len(seg_created) >= 1, f"Expected segment.created for {meeting_id}; events={events}"
    segment_id = str(seg_created[0]["payload"]["segment_id"])

    m4_backend.seeded_prd_doc_id = doc_id
    m4_backend.seeded_meeting_id = meeting_id
    m4_backend.seeded_segment_id = segment_id
    return doc_id, meeting_id, segment_id, events


def test_m4_rag_explain_with_prd_citations_and_chunk_lookup(
    m4_backend: _BackendSubprocess,
) -> None:
    """Verify 4-section RAG explanation streaming, real chunk_id citation lookup, and DB persistence."""
    _set_auto_explain(m4_backend, True)
    doc_id, meeting_id, segment_id, events = _ensure_prd_uploaded_and_replayed(m4_backend)

    # 1. Verify WS events: segment.created -> explain.delta (4 sections) -> explain.done
    deltas = [
        ev["payload"]
        for ev in events
        if ev.get("type") == "explain.delta"
        and isinstance(ev.get("payload"), dict)
        and ev["payload"].get("segment_id") == segment_id
    ]
    assert len(deltas) >= 4, f"Expected explain.delta across 4 sections, got: {deltas}"
    delta_sections = {d.get("section") for d in deltas}
    assert {"talk", "logic", "relation", "questions"}.issubset(delta_sections), (
        f"Expected explain.delta to cover talk/logic/relation/questions, got: {delta_sections}"
    )
    assert all(d.get("is_mock") is True for d in deltas), deltas

    dones = [
        ev["payload"]
        for ev in events
        if ev.get("type") == "explain.done"
        and isinstance(ev.get("payload"), dict)
        and ev["payload"].get("segment_id") == segment_id
    ]
    assert len(dones) == 1, f"Expected 1 explain.done for {segment_id}, got: {dones}"
    done_payload = dones[0]
    assert done_payload.get("is_mock") is True, done_payload
    assert done_payload.get("verbosity") == "standard", done_payload
    # 1a. M17-BE-001 (CCR-015): attempt sequence — primary attempt = 1 for all deltas and `done`.
    assert all(d.get("attempt") == 1 for d in deltas), deltas
    assert done_payload.get("attempt") == 1, done_payload

    sections = done_payload.get("sections")
    assert isinstance(sections, dict), done_payload

    # 1b. M16-BE-001 (CCR-009): provisional deltas precede `done` and concatenate to its sections.
    delta_envelopes = [
        ev
        for ev in events
        if ev.get("type") == "explain.delta"
        and isinstance(ev.get("payload"), dict)
        and ev["payload"].get("segment_id") == segment_id
    ]
    done_envelopes = [
        ev
        for ev in events
        if ev.get("type") == "explain.done"
        and isinstance(ev.get("payload"), dict)
        and ev["payload"].get("segment_id") == segment_id
    ]
    assert delta_envelopes and done_envelopes
    assert delta_envelopes[0]["seq"] < done_envelopes[0]["seq"]
    assert delta_envelopes[0]["ts_ms"] <= done_envelopes[0]["ts_ms"]
    for section_key in ("talk", "logic", "relation", "questions"):
        joined = "".join(
            ev["payload"]["delta"]
            for ev in delta_envelopes
            if ev["payload"]["section"] == section_key
        )
        assert joined == sections.get(section_key), section_key

    for section_key in ("talk", "logic", "relation", "questions"):
        val = sections.get(section_key)
        assert isinstance(val, str) and val.strip() != "", (
            f"Expected non-empty section {section_key!r} in explain.done, got: {sections}"
        )

    # 2. Verify citations non-empty and chunk_id exists in GET /api/v1/documents/{doc_id}
    citations = done_payload.get("citations")
    assert isinstance(citations, list) and len(citations) >= 1, (
        f"Expected >= 1 PRD citation in explain.done, got: {done_payload}"
    )
    top_cit = citations[0]
    cit_doc_id = top_cit.get("doc_id")
    cit_chunk_id = top_cit.get("chunk_id")
    assert cit_doc_id == doc_id, f"Expected citation doc_id={doc_id!r}, got: {top_cit}"
    assert isinstance(cit_chunk_id, str) and cit_chunk_id, top_cit
    assert top_cit.get("kb_id") == "default", top_cit
    assert isinstance(top_cit.get("heading_path"), str) and top_cit["heading_path"], top_cit

    status, doc_preview, raw = _http_json(
        f"{m4_backend.base_url}/api/v1/documents/{cit_doc_id}",
        token=m4_backend.token,
    )
    assert status == 200, f"GET /api/v1/documents/{cit_doc_id} failed: {status} {raw}"
    doc_chunks = doc_preview.get("chunks", [])
    matched_chunks = [
        c for c in doc_chunks if (c.get("id") or c.get("chunk_id")) == cit_chunk_id
    ]
    assert len(matched_chunks) == 1, (
        f"Cited chunk_id {cit_chunk_id!r} not found in document chunks: {doc_chunks}"
    )
    assert "自然年" in matched_chunks[0].get("content", ""), matched_chunks[0]

    # 3. Verify SQLite v4 persistence via GET /api/v1/meetings/{meeting_id}/segments
    status, segs_body, raw = _http_json(
        f"{m4_backend.base_url}/api/v1/meetings/{meeting_id}/segments",
        token=m4_backend.token,
    )
    assert status == 200, f"GET /api/v1/meetings/{meeting_id}/segments failed: {status} {raw}"
    items = _extract_items(segs_body)
    matched_segs = [s for s in items if s.get("segment_id") == segment_id]
    assert len(matched_segs) == 1, f"Segment {segment_id!r} not found in {items}"
    persisted_seg = matched_segs[0]
    assert persisted_seg.get("status") == "done", persisted_seg
    persisted_exp = persisted_seg.get("explanation")
    assert isinstance(persisted_exp, dict), persisted_seg
    assert persisted_exp.get("sections") == sections, (
        f"Persisted sections mismatch WS explain.done: db={persisted_exp}, ws={done_payload}"
    )
    assert len(persisted_exp.get("citations", [])) >= 1, persisted_exp
    assert persisted_exp["citations"][0].get("chunk_id") == cit_chunk_id, persisted_exp


def test_m4_feedback_and_concise_regenerate(
    m4_backend: _BackendSubprocess,
) -> None:
    """Verify PATCH feedback persistence and POST regenerate with verbosity='concise'."""
    if not m4_backend.seeded_meeting_id or not m4_backend.seeded_segment_id:
        _ensure_prd_uploaded_and_replayed(m4_backend)
    assert m4_backend.seeded_meeting_id is not None
    assert m4_backend.seeded_segment_id is not None
    meeting_id = m4_backend.seeded_meeting_id
    segment_id = m4_backend.seeded_segment_id

    # 1. PATCH /api/v1/segments/{segment_id}/feedback -> 200 and persisted in SQLite v4
    status, fb_resp, raw = _http_json(
        f"{m4_backend.base_url}/api/v1/segments/{segment_id}/feedback",
        method="PATCH",
        token=m4_backend.token,
        payload={"feedback": 1},
    )
    assert status == 200, f"PATCH /api/v1/segments/{segment_id}/feedback failed: {status} {raw}"
    assert isinstance(fb_resp, dict), raw
    assert fb_resp.get("segment_id") == segment_id, fb_resp
    assert fb_resp.get("feedback") == 1, fb_resp

    status, segs_after_fb, raw = _http_json(
        f"{m4_backend.base_url}/api/v1/meetings/{meeting_id}/segments",
        token=m4_backend.token,
    )
    assert status == 200, raw
    seg_item = next(
        s for s in _extract_items(segs_after_fb) if s.get("segment_id") == segment_id
    )
    assert seg_item["explanation"]["feedback"] == 1, seg_item

    # 2. POST /api/v1/segments/{segment_id}/regenerate with {"verbosity": "concise"} -> 202
    ws = _open_authenticated_ws(m4_backend)
    try:
        with _WSEventCollector(ws) as collector:
            status, regen_resp, raw = _http_json(
                f"{m4_backend.base_url}/api/v1/segments/{segment_id}/regenerate",
                method="POST",
                token=m4_backend.token,
                payload={"verbosity": "concise"},
            )
            assert status == 202, (
                f"POST /api/v1/segments/{segment_id}/regenerate failed: {status} {raw}"
            )
            assert isinstance(regen_resp, dict), raw
            assert regen_resp.get("segment_id") == segment_id, regen_resp

            # Wait for WS explain.done or persisted segments to reflect verbosity == "concise"
            concise_explanation: dict[str, Any] | None = None
            deadline = time.monotonic() + 20.0
            while time.monotonic() < deadline:
                ws_dones = [
                    ev["payload"]
                    for ev in collector.snapshot()
                    if ev.get("type") == "explain.done"
                    and isinstance(ev.get("payload"), dict)
                    and ev["payload"].get("segment_id") == segment_id
                    and ev["payload"].get("verbosity") == "concise"
                ]
                poll_status, poll_body, _poll_raw = _http_json(
                    f"{m4_backend.base_url}/api/v1/meetings/{meeting_id}/segments",
                    token=m4_backend.token,
                )
                if poll_status == 200:
                    matched = [
                        s
                        for s in _extract_items(poll_body)
                        if s.get("segment_id") == segment_id
                    ]
                    if (
                        matched
                        and matched[0].get("status") == "done"
                        and isinstance(matched[0].get("explanation"), dict)
                        and matched[0]["explanation"].get("verbosity") == "concise"
                    ):
                        concise_explanation = matched[0]["explanation"]
                        if ws_dones:
                            break
                collector.wait_for_event(timeout=0.1)
    finally:
        pass

    assert concise_explanation is not None, (
        f"Concise regeneration for segment {segment_id!r} did not complete within timeout"
    )
    assert concise_explanation.get("verbosity") == "concise", concise_explanation
    concise_sections = concise_explanation.get("sections")
    assert isinstance(concise_sections, dict), concise_explanation
    assert isinstance(concise_sections.get("talk"), str) and concise_sections["talk"].strip() != "", (
        concise_sections
    )
    assert (
        isinstance(concise_sections.get("questions"), str)
        and concise_sections["questions"].strip() != ""
    ), concise_sections
    assert concise_sections.get("logic") == "", (
        f"Expected logic == '' in concise verbosity, got: {concise_sections}"
    )
    assert concise_sections.get("relation") == "", (
        f"Expected relation == '' in concise verbosity, got: {concise_sections}"
    )

    # 3. M16-BE-001 (CCR-009): concise regeneration streams only talk/questions deltas,
    #    and the authoritative `done` sections match the concatenated provisional deltas.
    regen_deltas = [
        ev["payload"]
        for ev in collector.snapshot()
        if ev.get("type") == "explain.delta"
        and isinstance(ev.get("payload"), dict)
        and ev["payload"].get("segment_id") == segment_id
    ]
    assert regen_deltas, "Expected explain.delta events for the concise regeneration"
    assert {d["section"] for d in regen_deltas} == {"talk", "questions"}
    # 3b. M17-BE-001 (CCR-015): `regenerate` starts a fresh run, so attempt restarts at 1.
    assert all(d.get("attempt") == 1 for d in regen_deltas), regen_deltas
    concise_dones = [
        ev["payload"]
        for ev in collector.snapshot()
        if ev.get("type") == "explain.done"
        and isinstance(ev.get("payload"), dict)
        and ev["payload"].get("segment_id") == segment_id
        and ev["payload"].get("verbosity") == "concise"
    ]
    assert concise_dones, "Expected explain.done for the concise regeneration"
    assert all(p.get("attempt") == 1 for p in concise_dones), concise_dones
    for section_key in ("talk", "questions"):
        joined = "".join(d["delta"] for d in regen_deltas if d["section"] == section_key)
        assert joined == concise_sections.get(section_key), section_key


def test_m4_regenerate_failure_preserves_previous_explanation(
    m4_backend: _BackendSubprocess,
) -> None:
    """M17-BE-001 (Reviewer H2): a failed `regenerate` keeps the persisted previous explanation."""
    if not m4_backend.seeded_meeting_id or not m4_backend.seeded_segment_id:
        _ensure_prd_uploaded_and_replayed(m4_backend)
    assert m4_backend.seeded_meeting_id is not None
    assert m4_backend.seeded_segment_id is not None
    meeting_id = m4_backend.seeded_meeting_id
    segment_id = m4_backend.seeded_segment_id

    status, before_body, raw = _http_json(
        f"{m4_backend.base_url}/api/v1/meetings/{meeting_id}/segments",
        token=m4_backend.token,
    )
    assert status == 200, raw
    before = next(
        (s for s in _extract_items(before_body) if s.get("segment_id") == segment_id), None
    )
    assert isinstance(before, dict), before_body
    assert before.get("status") == "done", before
    before_exp = before.get("explanation")
    assert isinstance(before_exp, dict), before
    assert before_exp.get("sections", {}).get("talk"), before_exp

    status, original_settings, raw = _http_json(
        f"{m4_backend.base_url}/api/v1/settings",
        token=m4_backend.token,
    )
    assert status == 200, raw
    assert isinstance(original_settings, dict), raw

    # Point the only LLM profile at a provider without a runtime key so the regenerate fails
    # for real; the original settings are restored afterwards.
    broken_settings = json.loads(json.dumps(original_settings))
    broken_settings["llm"] = {
        "primary_profile_id": "e2e_no_key",
        "fallback_profile_id": None,
        "profiles": [
            {
                "id": "e2e_no_key",
                "name": "No Key",
                "provider": "openai",
                "base_url": "http://127.0.0.1:9/v1",
                "model": "no-key-model",
            }
        ],
    }
    error_payload: dict[str, Any] | None = None
    events: list[dict[str, Any]] = []
    try:
        status, _body, raw = _http_json(
            f"{m4_backend.base_url}/api/v1/settings",
            method="PUT",
            token=m4_backend.token,
            payload=broken_settings,
        )
        assert status == 200, f"PUT /api/v1/settings (no-key LLM) failed: {status} {raw}"

        ws = _open_authenticated_ws(m4_backend)
        with _WSEventCollector(ws) as collector:
            status, regen_resp, raw = _http_json(
                f"{m4_backend.base_url}/api/v1/segments/{segment_id}/regenerate",
                method="POST",
                token=m4_backend.token,
                payload={},
            )
            assert status == 202, f"POST regenerate failed: {status} {raw}"

            deadline = time.monotonic() + 20.0
            while time.monotonic() < deadline:
                if collector._error is not None:
                    raise AssertionError(
                        f"WS collector error: {collector._error}"
                    ) from collector._error
                errors = [
                    ev["payload"]
                    for ev in collector.snapshot()
                    if ev.get("type") == "error"
                    and isinstance(ev.get("payload"), dict)
                    and ev["payload"].get("segment_id") == segment_id
                ]
                if errors:
                    error_payload = errors[0]
                    break
                collector.wait_for_event(timeout=0.1)
            events = collector.snapshot()
    finally:
        status, _body, raw = _http_json(
            f"{m4_backend.base_url}/api/v1/settings",
            method="PUT",
            token=m4_backend.token,
            payload=original_settings,
        )
        assert status == 200, f"Restoring /api/v1/settings failed: {status} {raw}"

    assert error_payload is not None, (
        f"Did not receive WS error for segment {segment_id!r} within timeout; events={events}"
    )
    # `error` carries `attempt` (only the primary was configured -> attempt 1); no `explain.done`.
    assert error_payload.get("attempt") == 1, error_payload
    assert not [
        ev
        for ev in events
        if ev.get("type") == "explain.done"
        and isinstance(ev.get("payload"), dict)
        and ev["payload"].get("segment_id") == segment_id
    ], events

    status, after_body, raw = _http_json(
        f"{m4_backend.base_url}/api/v1/meetings/{meeting_id}/segments",
        token=m4_backend.token,
    )
    assert status == 200, raw
    after = next(
        (s for s in _extract_items(after_body) if s.get("segment_id") == segment_id), None
    )
    assert isinstance(after, dict), after_body
    assert after.get("status") == "done", after
    after_exp = after.get("explanation")
    assert isinstance(after_exp, dict), after
    for key in (
        "sections",
        "content_md",
        "citations",
        "model",
        "provider",
        "is_mock",
        "used_fallback",
        "latency_ms",
        "feedback",
        "verbosity",
        "error_message",
    ):
        assert after_exp.get(key) == before_exp.get(key), (
            key,
            after_exp.get(key),
            before_exp.get(key),
        )


def test_m4_followup_ask_streaming_and_persistence(
    m4_backend: _BackendSubprocess,
) -> None:
    """Verify POST /api/v1/meetings/{id}/ask streaming (ask.delta -> ask.done) and qas persistence."""
    if not m4_backend.seeded_meeting_id or not m4_backend.seeded_segment_id:
        _ensure_prd_uploaded_and_replayed(m4_backend)
    assert m4_backend.seeded_meeting_id is not None
    assert m4_backend.seeded_segment_id is not None
    meeting_id = m4_backend.seeded_meeting_id
    segment_id = m4_backend.seeded_segment_id

    question_text = "和老逻辑有啥区别？对开发意味着什么？"
    selected_text = "滚动12个月"

    ws = _open_authenticated_ws(m4_backend)
    with _WSEventCollector(ws) as collector:
        status, ask_resp, raw = _http_json(
            f"{m4_backend.base_url}/api/v1/meetings/{meeting_id}/ask",
            method="POST",
            token=m4_backend.token,
            payload={
                "question": question_text,
                "selected_text": selected_text,
                "segment_id": segment_id,
            },
        )
        assert status == 202, f"POST /api/v1/meetings/{meeting_id}/ask failed: {status} {raw}"
        assert isinstance(ask_resp, dict), raw
        ask_id = ask_resp.get("ask_id")
        assert isinstance(ask_id, str) and ask_id, ask_resp
        assert ask_resp.get("meeting_id") == meeting_id, ask_resp
        assert ask_resp.get("segment_id") == segment_id, ask_resp
        assert ask_resp.get("selected_text") == selected_text, ask_resp
        assert ask_resp.get("is_mock") is True, ask_resp

        deadline = time.monotonic() + 20.0
        ask_done_payload: dict[str, Any] | None = None
        while time.monotonic() < deadline:
            if collector._error is not None:
                raise AssertionError(f"WS collector error: {collector._error}") from collector._error
            dones = [
                ev["payload"]
                for ev in collector.snapshot()
                if ev.get("type") == "ask.done"
                and isinstance(ev.get("payload"), dict)
                and ev["payload"].get("ask_id") == ask_id
            ]
            if dones:
                ask_done_payload = dones[0]
                break
            collector.wait_for_event(timeout=0.1)

        events = collector.snapshot()

    assert ask_done_payload is not None, (
        f"Did not receive WS ask.done for ask_id={ask_id!r} within timeout; events={events}"
    )

    # 1. Verify WS ask.delta and ask.done payloads
    ask_deltas = [
        ev["payload"]
        for ev in events
        if ev.get("type") == "ask.delta"
        and isinstance(ev.get("payload"), dict)
        and ev["payload"].get("ask_id") == ask_id
    ]
    assert len(ask_deltas) >= 1, f"Expected >= 1 WS ask.delta for {ask_id!r}; events={events}"
    assert any(
        isinstance(d.get("delta"), str) and d["delta"].strip() != "" for d in ask_deltas
    ), ask_deltas
    assert all(d.get("is_mock") is True for d in ask_deltas), ask_deltas

    answer_md = ask_done_payload.get("answer_md")
    assert isinstance(answer_md, str) and answer_md.strip() != "", ask_done_payload
    ask_citations = ask_done_payload.get("citations")
    assert isinstance(ask_citations, list) and len(ask_citations) >= 1, (
        f"Expected non-empty citations in ask.done, got: {ask_done_payload}"
    )
    assert ask_done_payload.get("is_mock") is True, ask_done_payload

    # 2. Verify SQLite v4 persistence via GET /api/v1/meetings/{meeting_id}/qas
    status, qas_body, raw = _http_json(
        f"{m4_backend.base_url}/api/v1/meetings/{meeting_id}/qas",
        token=m4_backend.token,
    )
    assert status == 200, f"GET /api/v1/meetings/{meeting_id}/qas failed: {status} {raw}"
    qa_items = _extract_items(qas_body)
    matched_qas = [
        q for q in qa_items if (q.get("ask_id") or q.get("id")) == ask_id
    ]
    assert len(matched_qas) == 1, f"ask_id {ask_id!r} not found in persisted qas: {qa_items}"
    persisted_qa = matched_qas[0]
    assert persisted_qa.get("meeting_id") == meeting_id, persisted_qa
    assert persisted_qa.get("segment_id") == segment_id, persisted_qa
    assert persisted_qa.get("selected_text") == selected_text, persisted_qa
    assert persisted_qa.get("question") == question_text, persisted_qa
    assert persisted_qa.get("answer_md") == answer_md, persisted_qa
    assert isinstance(persisted_qa.get("citations"), list) and len(persisted_qa["citations"]) >= 1, (
        persisted_qa
    )
    assert persisted_qa.get("is_mock") is True, persisted_qa
    assert persisted_qa.get("status") == "done", persisted_qa
