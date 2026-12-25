"""Cross-process M5 V1.0 Summary, History Search, Glossary & Local Usage contract smoke tests.

Verifies Contract 05 (docs/04-api/05-Summary-History-Glossary-Usage-Contract-v0.1.md) against
a real Python backend subprocess bound to 127.0.0.1 with an OS-assigned port (MC_PORT=0)
and an isolated temporary MC_DATA_DIR.

Anti-Fake scope note:
- Exercises the full M5 V1.0 enhancement pipeline across process boundaries:
  1. Glossary auto-extraction from an uploaded Chinese PRD Markdown document
     (POST /api/v1/kbs/default/terms/extract, is_mock == True, extracted_count >= 1),
     manual term CRUD (POST/PATCH/DELETE), duplicate 409 TERM_CONFLICT, and active
     hotwords lookup (GET /api/v1/terms/active).
  2. Meeting script replay producing transcripts & 4-section RAG explanations ->
     post-meeting 7-section summary generation (POST /api/v1/meetings/{id}/summary,
     is_mock == True) -> manual edit save (PUT /api/v1/meetings/{id}/summary) ->
     Markdown file export (GET /api/v1/meetings/{id}/summary/export with text/markdown
     and Content-Disposition attachment).
  3. History list (GET /api/v1/meetings with has_summary == True), cross-meeting
     full-text search (GET /api/v1/meetings/search?q=滚动12个月 matching utterance/explanation
     with meeting_id/start_ms/snippet), local usage estimation
     (GET /api/v1/usage/summary?meeting_id=... with has_mock_usage == True and
     estimated_cost_cny == 0.0), and cascade deletion (DELETE /api/v1/meetings/{id}
     followed by 404 on utterances/segments/summary).
- Runs with deterministic Mock LLM, 64-dim Mock Embedding & Replay providers (asserting
  is_mock == True / has_mock_usage == True / estimated_cost_cny == 0.0).
- Does NOT exercise real remote cloud LLM/Embedding/ASR API keys, real Windows WASAPI
  hardware capture, or Electron desktop UI interaction.
- If GET /api/v1/usage/summary returns 404 (meaning M5-BE-001 has not been merged into
  the current branch yet), all tests explicitly pytest.skip rather than faking a pass.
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

_M5_NOT_MERGED_SKIP_REASON = (
    "M5 V1.0 endpoints not merged on this branch yet — runs full on develop/M5-BE-001"
)

_SUMMARY_SEVEN_HEADINGS = (
    "1. 会议信息",
    "2. 议题列表",
    "3. 核心结论",
    "4. 需求变更点",
    "5. 待确认问题",
    "6. Action Items",
    "7. 风险与依赖",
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
        except BaseException as exc:  # pragma: no cover - surfaced on wait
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
    boundary = f"----MeetingCopilotM5Smoke{secrets.token_hex(8)}"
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
        # Cached state across M5 tests when run sequentially
        self.seeded_prd_doc_id: str | None = None
        self.seeded_meeting_id: str | None = None
        self.seeded_summary_generated: bool = False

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


def _extract_error_code(body: Any) -> str | None:
    if isinstance(body, dict) and isinstance(body.get("error"), dict):
        code = body["error"].get("code")
        return str(code) if code is not None else None
    return None


def _parse_srt_timestamp_ms(value: str) -> int:
    hours, minutes, rest = value.split(":")
    seconds, millis = rest.split(",")
    return ((int(hours) * 3600 + int(minutes) * 60 + int(seconds)) * 1000) + int(millis)


def _parse_srt_cues(text: str) -> list[tuple[int, int, int, str]]:
    """Parse SRT text into `(index, start_ms, end_ms, cue_text)` tuples."""
    cues: list[tuple[int, int, int, str]] = []
    for block in text.strip().split("\n\n"):
        lines = block.splitlines()
        start_ts, end_ts = lines[1].split(" --> ")
        cues.append(
            (
                int(lines[0]),
                _parse_srt_timestamp_ms(start_ts),
                _parse_srt_timestamp_ms(end_ts),
                "\n".join(lines[2:]),
            )
        )
    return cues


def _utf8_filename_from_disposition(disposition: str) -> str:
    encoded = disposition.split("filename*=UTF-8''", 1)[1]
    return urllib.parse.unquote(encoded)


def _replay_custom_script_meeting(
    backend: _BackendSubprocess,
    *,
    title: str,
    utterances: list[dict[str, Any]],
    filename: str = "m5_export_custom_script.json",
) -> str:
    """Replay an arbitrary JSON script meeting and wait until it has ended."""
    script_payload = {"title": title, "utterances": utterances}
    script_bytes = json.dumps(script_payload, ensure_ascii=False).encode("utf-8")

    ws = _open_authenticated_ws(backend)
    try:
        with _WSEventCollector(ws) as collector:
            status, replay_resp, raw = _http_multipart_upload(
                f"{backend.base_url}/api/v1/meetings/replay",
                token=backend.token,
                filename=filename,
                file_bytes=script_bytes,
                content_type="application/json; charset=utf-8",
                fields={"meeting_title": title, "speed": "20.0"},
            )
            assert status == 202, f"POST /api/v1/meetings/replay failed: {status} {raw}"
            assert isinstance(replay_resp, dict), raw
            meeting_id = str(replay_resp["meeting_id"])

            _wait_for_replay_and_explain_done(
                backend,
                collector,
                meeting_id,
                min_finals=len(utterances),
                min_explain_done=0,
                timeout=25.0,
            )
    finally:
        _ensure_session_idle(backend)

    return meeting_id


def _sample_points_v2_prd_markdown() -> str:
    return (
        "# 积分体系 PRD V2\n\n"
        "## 3. 积分规则\n\n"
        "### 3.2 过期策略\n\n"
        "- **滚动12个月**（按笔顺延过期机制）：每笔积分自获得起满 12 个自然月自动过期。\n"
        "- **自然年清零**（年度集中失效策略）：V2 积分按自然年每年 12 月 31 日统一清零，"
        "不支持跨年滚动顺延。\n"
        "- **积分抵扣口径**：积分商城消费抵扣比例固定为 100 积分抵扣人民币 1 元。\n"
    )


def _ensure_prd_uploaded(backend: _BackendSubprocess) -> str:
    if backend.seeded_prd_doc_id:
        return backend.seeded_prd_doc_id

    prd_bytes = _sample_points_v2_prd_markdown().encode("utf-8")
    status, uploaded_doc, raw = _http_multipart_upload(
        f"{backend.base_url}/api/v1/kbs/default/documents/upload",
        token=backend.token,
        filename="积分体系PRD-V2.0.md",
        file_bytes=prd_bytes,
        content_type="text/markdown; charset=utf-8",
        fields={"conflict_policy": "overwrite"},
    )
    assert status == 201, f"Upload Points V2 PRD failed: {status} {raw}"
    assert isinstance(uploaded_doc, dict) and uploaded_doc.get("status") == "ready", uploaded_doc
    doc_id = str(uploaded_doc["id"])
    backend.seeded_prd_doc_id = doc_id
    return doc_id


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
        f"M5 replay+explain for meeting_id={meeting_id!r} did not complete within {timeout}s "
        f"(expected >= {min_finals} finals and >= {min_explain_done} explain.done).\n"
        f"Captured WS events ({len(events)}): {events}\n"
        f"Backend stderr:\n{backend.stderr_text()}"
    )


def _replay_points_review_meeting(backend: _BackendSubprocess) -> str:
    """Ensure PRD is uploaded and replay a points review meeting with transcript + explanation."""
    _ensure_prd_uploaded(backend)

    script_payload = {
        "title": "会员积分V3评审",
        "utterances": [
            {
                "channel": "loopback",
                "text": "这次积分过期改成滚动12个月，和V2的自然年清零不一样，商城抵扣口径保持100积分抵1元不变。",
                "start_ms": 0,
                "end_ms": 2600,
            },
            {
                "channel": "mic",
                "text": "我这边确认一下，滚动12个月对存量老积分是否需要灰度迁移方案？",
                "start_ms": 3200,
                "end_ms": 5400,
            },
        ],
    }
    script_bytes = json.dumps(script_payload, ensure_ascii=False).encode("utf-8")

    ws = _open_authenticated_ws(backend)
    try:
        with _WSEventCollector(ws) as collector:
            status, replay_resp, raw = _http_multipart_upload(
                f"{backend.base_url}/api/v1/meetings/replay",
                token=backend.token,
                filename="m5_points_v3_review.json",
                file_bytes=script_bytes,
                content_type="application/json; charset=utf-8",
                fields={
                    "meeting_title": "会员积分V3评审",
                    "speed": "20.0",
                },
            )
            assert status == 202, f"POST /api/v1/meetings/replay failed: {status} {raw}"
            assert isinstance(replay_resp, dict), raw
            meeting_id = str(replay_resp["meeting_id"])

            deadline = time.monotonic() + 20.0
            while time.monotonic() < deadline:
                snap = collector.snapshot()
                finals = [
                    ev
                    for ev in snap
                    if ev.get("type") == "transcript.final"
                    and isinstance(ev.get("payload"), dict)
                    and ev["payload"].get("meeting_id") == meeting_id
                ]
                saw_idle = any(
                    ev.get("type") == "status"
                    and isinstance(ev.get("payload"), dict)
                    and ev["payload"].get("state") == "idle"
                    for ev in snap
                )
                if len(finals) >= 2 and saw_idle:
                    break
                collector.wait_for_event(timeout=0.1)

            # CCR-023: auto_explain defaults to false; trigger explain-now explicitly.
            st_exp, _, raw_exp = _http_json(
                f"{backend.base_url}/api/v1/meetings/{meeting_id}/explain-now",
                method="POST",
                token=backend.token,
                payload={},
            )
            assert st_exp == 202, f"POST explain-now failed: {st_exp} {raw_exp}"

            _wait_for_replay_and_explain_done(
                backend,
                collector,
                meeting_id,
                min_finals=2,
                min_explain_done=1,
                timeout=25.0,
            )
    finally:
        _ensure_session_idle(backend)

    backend.seeded_meeting_id = meeting_id
    backend.seeded_summary_generated = False
    return meeting_id


@pytest.fixture(scope="module")
def m5_backend(tmp_path_factory: pytest.TempPathFactory) -> Iterator[_BackendSubprocess]:
    data_dir = tmp_path_factory.mktemp("m5_v1_enhancements_smoke_data")
    backend = _BackendSubprocess(data_dir).start()
    try:
        status, _body, raw = _http_json(
            f"{backend.base_url}/api/v1/usage/summary",
            token=backend.token,
        )
        # Anti-Fake guard: when M5-BE-001 is not merged yet, /api/v1/usage/summary returns 404.
        if status == 404:
            backend.stop()
            pytest.skip(_M5_NOT_MERGED_SKIP_REASON)
        assert status == 200, (
            f"Unexpected status probing GET /api/v1/usage/summary: {status} {raw}"
        )
        yield backend
    finally:
        backend.stop()


def test_m5_glossary_extract_crud_and_active_hotwords(
    m5_backend: _BackendSubprocess,
) -> None:
    """Verify PRD glossary auto-extraction, manual CRUD, 409 TERM_CONFLICT, and active hotwords."""
    _ensure_prd_uploaded(m5_backend)

    # 1. Auto-extract glossary terms from uploaded PRD document
    status, extract_resp, raw = _http_json(
        f"{m5_backend.base_url}/api/v1/kbs/default/terms/extract",
        method="POST",
        token=m5_backend.token,
        payload={},
    )
    assert status == 200, f"POST /api/v1/kbs/default/terms/extract failed: {status} {raw}"
    assert isinstance(extract_resp, dict), raw
    assert extract_resp.get("kb_id") == "default", extract_resp
    assert extract_resp.get("is_mock") is True, extract_resp
    assert isinstance(extract_resp.get("extracted_count"), int), extract_resp
    assert extract_resp["extracted_count"] >= 1, (
        f"Expected extracted_count >= 1 from PRD, got: {extract_resp}"
    )
    extracted_items = extract_resp.get("items")
    assert isinstance(extracted_items, list) and len(extracted_items) >= 1, extract_resp

    # 2. Manual create term + verify 409 TERM_CONFLICT on duplicate name
    manual_term = "阶梯抵扣上限"
    initial_def = "单笔订单积分抵扣金额不超过实付金额的30%"
    status, created_term, raw = _http_json(
        f"{m5_backend.base_url}/api/v1/kbs/default/terms",
        method="POST",
        token=m5_backend.token,
        payload={"term": manual_term, "definition": initial_def},
    )
    assert status == 201, f"POST /api/v1/kbs/default/terms failed: {status} {raw}"
    assert isinstance(created_term, dict), raw
    term_id = created_term.get("id")
    assert isinstance(term_id, str) and term_id, created_term
    assert created_term.get("kb_id") == "default", created_term
    assert created_term.get("term") == manual_term, created_term
    assert created_term.get("definition") == initial_def, created_term

    dup_status, dup_body, dup_raw = _http_json(
        f"{m5_backend.base_url}/api/v1/kbs/default/terms",
        method="POST",
        token=m5_backend.token,
        payload={"term": manual_term, "definition": "重复术语应触发冲突"},
    )
    assert dup_status == 409, f"Expected 409 TERM_CONFLICT on duplicate term, got: {dup_status} {dup_raw}"
    assert _extract_error_code(dup_body) == "TERM_CONFLICT", (
        f"Expected error.code == 'TERM_CONFLICT', got: {dup_body}"
    )

    # 3. PATCH update term definition
    updated_def = "单笔订单积分抵扣金额上限为实付金额的30%（不含运费）"
    status, patched_term, raw = _http_json(
        f"{m5_backend.base_url}/api/v1/terms/{term_id}",
        method="PATCH",
        token=m5_backend.token,
        payload={"definition": updated_def},
    )
    assert status == 200, f"PATCH /api/v1/terms/{term_id} failed: {status} {raw}"
    assert isinstance(patched_term, dict), raw
    assert patched_term.get("id") == term_id, patched_term
    assert patched_term.get("definition") == updated_def, patched_term

    # 4. GET /api/v1/terms/active returns active items + hotwords list
    status, active_resp, raw = _http_json(
        f"{m5_backend.base_url}/api/v1/terms/active",
        token=m5_backend.token,
    )
    assert status == 200, f"GET /api/v1/terms/active failed: {status} {raw}"
    assert isinstance(active_resp, dict), raw
    active_items = active_resp.get("items")
    hotwords = active_resp.get("hotwords")
    assert isinstance(active_items, list) and len(active_items) >= 1, active_resp
    assert isinstance(hotwords, list) and len(hotwords) >= 1, active_resp
    matched_active = [t for t in active_items if t.get("id") == term_id]
    assert len(matched_active) == 1, f"Term {term_id!r} missing from active items: {active_items}"
    assert matched_active[0].get("definition") == updated_def, matched_active[0]
    assert manual_term in hotwords, f"Expected {manual_term!r} in hotwords, got: {hotwords}"

    # 5. DELETE cleanup and verify removal
    status, del_resp, raw = _http_json(
        f"{m5_backend.base_url}/api/v1/terms/{term_id}",
        method="DELETE",
        token=m5_backend.token,
    )
    assert status == 200, f"DELETE /api/v1/terms/{term_id} failed: {status} {raw}"
    assert isinstance(del_resp, dict), raw
    assert del_resp.get("deleted") is True, del_resp
    assert del_resp.get("term_id") == term_id, del_resp

    status, list_after_del, raw = _http_json(
        f"{m5_backend.base_url}/api/v1/kbs/default/terms",
        token=m5_backend.token,
    )
    assert status == 200, raw
    remaining_ids = {t.get("id") for t in _extract_items(list_after_del)}
    assert term_id not in remaining_ids, f"Deleted term {term_id!r} still listed: {list_after_del}"


def test_m5_summary_generate_edit_and_markdown_export(
    m5_backend: _BackendSubprocess,
) -> None:
    """Verify 7-section summary generation, manual PUT edit, and .md attachment export."""
    meeting_id = _replay_points_review_meeting(m5_backend)

    # 0. Before generation, GET summary returns 404 SUMMARY_NOT_FOUND
    pre_status, pre_body, pre_raw = _http_json(
        f"{m5_backend.base_url}/api/v1/meetings/{meeting_id}/summary",
        token=m5_backend.token,
    )
    assert pre_status == 404, f"Expected 404 before summary generation, got: {pre_status} {pre_raw}"
    assert _extract_error_code(pre_body) == "SUMMARY_NOT_FOUND", pre_body

    # 1. POST /api/v1/meetings/{id}/summary -> 7-section Markdown with is_mock == True
    status, summary_resp, raw = _http_json(
        f"{m5_backend.base_url}/api/v1/meetings/{meeting_id}/summary",
        method="POST",
        token=m5_backend.token,
        payload={},
    )
    assert status == 200, f"POST /api/v1/meetings/{meeting_id}/summary failed: {status} {raw}"
    assert isinstance(summary_resp, dict), raw
    assert summary_resp.get("meeting_id") == meeting_id, summary_resp
    assert summary_resp.get("is_mock") is True, summary_resp
    assert summary_resp.get("template_id") == "prd_review", summary_resp
    initial_revision = summary_resp.get("revision")
    assert isinstance(initial_revision, int) and initial_revision >= 1, summary_resp
    content_md = summary_resp.get("content_md")
    assert isinstance(content_md, str) and content_md.strip() != "", summary_resp
    for heading in _SUMMARY_SEVEN_HEADINGS:
        assert heading in content_md, (
            f"Summary content_md missing required section heading {heading!r}:\n{content_md}"
        )

    m5_backend.seeded_summary_generated = True

    # 2. PUT /api/v1/meetings/{id}/summary -> append manual remark and persist (versioned CAS per D-9)
    manual_note = "> 人工备注：会后已与风控团队复核滚动12个月边界。"
    edited_md = f"{content_md.rstrip()}\n\n{manual_note}\n"
    status, put_resp, raw = _http_json(
        f"{m5_backend.base_url}/api/v1/meetings/{meeting_id}/summary",
        method="PUT",
        token=m5_backend.token,
        payload={"content_md": edited_md, "expected_revision": initial_revision},
    )
    assert status == 200, f"PUT /api/v1/meetings/{meeting_id}/summary failed: {status} {raw}"
    assert isinstance(put_resp, dict), raw
    assert manual_note in str(put_resp.get("content_md", "")), put_resp
    assert put_resp.get("revision") == initial_revision + 1, put_resp

    # Verify persisted via GET
    status, get_resp, raw = _http_json(
        f"{m5_backend.base_url}/api/v1/meetings/{meeting_id}/summary",
        token=m5_backend.token,
    )
    assert status == 200, f"GET /api/v1/meetings/{meeting_id}/summary failed: {status} {raw}"
    assert isinstance(get_resp, dict), raw
    assert manual_note in str(get_resp.get("content_md", "")), get_resp

    # 3. GET /api/v1/meetings/{id}/summary/export -> 200 text/markdown attachment with edited text
    export_status, export_headers, _parsed, export_text = _http_request(
        f"{m5_backend.base_url}/api/v1/meetings/{meeting_id}/summary/export",
        method="GET",
        token=m5_backend.token,
        headers={"Accept": "text/markdown, */*"},
    )
    assert export_status == 200, (
        f"GET /api/v1/meetings/{meeting_id}/summary/export failed: {export_status} {export_text}"
    )
    content_type = export_headers.get("content-type", "")
    content_disposition = export_headers.get("content-disposition", "")
    assert "text/markdown" in content_type.lower(), (
        f"Expected Content-Type containing 'text/markdown', got: {content_type!r}"
    )
    assert "attachment" in content_disposition.lower(), (
        f"Expected Content-Disposition containing 'attachment', got: {content_disposition!r}"
    )
    assert manual_note in export_text, (
        f"Exported Markdown missing edited manual note {manual_note!r}:\n{export_text}"
    )
    for heading in _SUMMARY_SEVEN_HEADINGS:
        assert heading in export_text, (
            f"Exported Markdown missing section heading {heading!r}:\n{export_text}"
        )


def test_m5_transcript_and_summary_multi_format_export(
    m5_backend: _BackendSubprocess,
) -> None:
    """Verify transcript (srt/vtt/txt/md) and summary (md/docx/html) exports.

    Covers: per-format 200 + Content-Type + Content-Disposition, SRT timeline parity with
    `GET /utterances`, `channel` filtering, summary HTML escaping / self-containment, and
    error codes (401 / 400 / 404 MEETING_NOT_FOUND / 404 TRANSCRIPT_NOT_FOUND).
    """
    if not m5_backend.seeded_meeting_id:
        _replay_points_review_meeting(m5_backend)
    assert m5_backend.seeded_meeting_id is not None
    meeting_id = m5_backend.seeded_meeting_id

    if not m5_backend.seeded_summary_generated:
        status, _summary, raw = _http_json(
            f"{m5_backend.base_url}/api/v1/meetings/{meeting_id}/summary",
            method="POST",
            token=m5_backend.token,
            payload={},
        )
        assert status == 200, f"Fallback summary generation failed: {status} {raw}"
        m5_backend.seeded_summary_generated = True

    # 0. Reference transcript rows
    status, utts_body, raw = _http_json(
        f"{m5_backend.base_url}/api/v1/meetings/{meeting_id}/utterances",
        token=m5_backend.token,
    )
    assert status == 200, f"GET /api/v1/meetings/{meeting_id}/utterances failed: {status} {raw}"
    items = sorted(_extract_items(utts_body), key=lambda item: int(item.get("start_ms", 0)))
    assert len(items) >= 2, items
    loopback_items = [item for item in items if item.get("channel") == "loopback"]
    mic_items = [item for item in items if item.get("channel") == "mic"]

    # 1. Transcript exports: all four formats are downloadable attachments
    for fmt, expected_media in (
        ("srt", "text/plain"),
        ("vtt", "text/vtt"),
        ("txt", "text/plain"),
        ("md", "text/plain"),
    ):
        export_status, export_headers, _parsed, export_text = _http_request(
            f"{m5_backend.base_url}/api/v1/meetings/{meeting_id}/transcript/export?format={fmt}",
            method="GET",
            token=m5_backend.token,
            headers={"Accept": "*/*"},
        )
        assert export_status == 200, (
            f"GET transcript/export?format={fmt} failed: {export_status} {export_text}"
        )
        content_type = export_headers.get("content-type", "").lower()
        assert expected_media in content_type, f"Unexpected Content-Type for {fmt}: {content_type!r}"
        assert "charset=utf-8" in content_type, content_type
        disposition = export_headers.get("content-disposition", "")
        assert "attachment" in disposition.lower(), disposition
        assert f'filename="{meeting_id}-transcript.{fmt}"' in disposition, disposition
        assert _utf8_filename_from_disposition(disposition) == f"会员积分V3评审-会议转写.{fmt}"

    # 2. SRT timeline parity with persisted utterances (one cue per utterance, end > start)
    srt_status, _srt_headers, _srt_parsed, srt_text = _http_request(
        f"{m5_backend.base_url}/api/v1/meetings/{meeting_id}/transcript/export?format=srt",
        method="GET",
        token=m5_backend.token,
        headers={"Accept": "*/*"},
    )
    assert srt_status == 200, srt_text
    cues = _parse_srt_cues(srt_text)
    assert len(cues) == len(items), (cues, items)
    for expected_index, (cue, item) in enumerate(zip(cues, items), start=1):
        cue_index, cue_start, cue_end, cue_text = cue
        assert cue_index == expected_index, cue
        assert cue_start == int(item["start_ms"]), (cue, item)
        assert cue_end == max(int(item["end_ms"]), int(item["start_ms"]) + 1), (cue, item)
        assert cue_end > cue_start, cue
        assert str(item["text"]) in cue_text, (cue, item)

    # 3. channel filter
    for channel, expected_items in (("loopback", loopback_items), ("mic", mic_items)):
        if not expected_items:
            continue
        ch_status, _ch_headers, _ch_parsed, ch_text = _http_request(
            f"{m5_backend.base_url}/api/v1/meetings/{meeting_id}/transcript/export"
            f"?format=srt&channel={channel}",
            method="GET",
            token=m5_backend.token,
            headers={"Accept": "*/*"},
        )
        assert ch_status == 200, ch_text
        ch_cues = _parse_srt_cues(ch_text)
        assert len(ch_cues) == len(expected_items), (channel, ch_cues, expected_items)
        for cue, item in zip(ch_cues, expected_items):
            assert str(item["text"]) in cue[3], (channel, cue, item)

    # 4. Summary exports: md (default) / docx / html
    md_status, md_headers, _md_parsed, md_text = _http_request(
        f"{m5_backend.base_url}/api/v1/meetings/{meeting_id}/summary/export",
        method="GET",
        token=m5_backend.token,
        headers={"Accept": "*/*"},
    )
    assert md_status == 200, md_text
    assert "text/markdown" in md_headers.get("content-type", "").lower(), md_headers
    assert f'filename="{meeting_id}-summary.md"' in md_headers.get("content-disposition", "")
    for heading in _SUMMARY_SEVEN_HEADINGS:
        assert heading in md_text, f"Exported Markdown missing heading {heading!r}"

    docx_status, docx_headers, _docx_parsed, docx_raw = _http_request(
        f"{m5_backend.base_url}/api/v1/meetings/{meeting_id}/summary/export?format=docx",
        method="GET",
        token=m5_backend.token,
        headers={"Accept": "*/*"},
    )
    assert docx_status == 200, docx_raw
    assert "officedocument.wordprocessingml.document" in docx_headers.get("content-type", "").lower()
    assert docx_raw.startswith("PK"), "DOCX export is not a ZIP/OOXML payload"
    assert f'filename="{meeting_id}-summary.docx"' in docx_headers.get("content-disposition", "")
    assert _utf8_filename_from_disposition(
        docx_headers.get("content-disposition", "")
    ) == "会员积分V3评审-会议纪要.docx"

    html_status, html_headers, _html_parsed, html_text = _http_request(
        f"{m5_backend.base_url}/api/v1/meetings/{meeting_id}/summary/export?format=html",
        method="GET",
        token=m5_backend.token,
        headers={"Accept": "*/*"},
    )
    assert html_status == 200, html_text
    assert "text/html" in html_headers.get("content-type", "").lower(), html_headers
    assert html_text.startswith("<!DOCTYPE html>"), html_text[:120]
    assert "<h2>1. 会议信息</h2>" in html_text
    for forbidden in ("http://", "https://", "<link", "<script", "@import", "url("):
        assert forbidden not in html_text, f"HTML export must be self-contained ({forbidden!r})"

    # 5. Error codes: 400 (format / channel), 404 MEETING_NOT_FOUND, 401 without token
    bad_format_status, _bf_headers, bad_format_body, bad_format_raw = _http_request(
        f"{m5_backend.base_url}/api/v1/meetings/{meeting_id}/transcript/export?format=xml",
        method="GET",
        token=m5_backend.token,
    )
    assert bad_format_status == 400, f"Expected 400 for invalid format, got: {bad_format_status} {bad_format_raw}"
    assert _extract_error_code(bad_format_body) == "VALIDATION_ERROR", bad_format_body

    bad_channel_status, _bc_headers, bad_channel_body, bad_channel_raw = _http_request(
        f"{m5_backend.base_url}/api/v1/meetings/{meeting_id}/transcript/export"
        "?format=srt&channel=both",
        method="GET",
        token=m5_backend.token,
    )
    assert bad_channel_status == 400, (
        f"Expected 400 for invalid channel, got: {bad_channel_status} {bad_channel_raw}"
    )
    assert _extract_error_code(bad_channel_body) == "VALIDATION_ERROR", bad_channel_body

    bad_summary_status, _bs_headers, bad_summary_body, bad_summary_raw = _http_request(
        f"{m5_backend.base_url}/api/v1/meetings/{meeting_id}/summary/export?format=pdf",
        method="GET",
        token=m5_backend.token,
    )
    assert bad_summary_status == 400, (
        f"Expected 400 for invalid summary format, got: {bad_summary_status} {bad_summary_raw}"
    )
    assert _extract_error_code(bad_summary_body) == "VALIDATION_ERROR", bad_summary_body

    missing_status, _m_headers, missing_body, missing_raw = _http_request(
        f"{m5_backend.base_url}/api/v1/meetings/mtg_does_not_exist/transcript/export?format=srt",
        method="GET",
        token=m5_backend.token,
    )
    assert missing_status == 404, f"Expected 404 for unknown meeting, got: {missing_status} {missing_raw}"
    assert _extract_error_code(missing_body) == "MEETING_NOT_FOUND", missing_body

    unauth_status, _u_headers, unauth_body, unauth_raw = _http_request(
        f"{m5_backend.base_url}/api/v1/meetings/{meeting_id}/transcript/export?format=srt",
        method="GET",
        token=None,
    )
    assert unauth_status == 401, f"Expected 401 without token, got: {unauth_status} {unauth_raw}"
    assert _extract_error_code(unauth_body) == "UNAUTHORIZED", unauth_body

    # 6. 404 TRANSCRIPT_NOT_FOUND: loopback-only meeting exported with channel=mic
    loopback_only_id = _replay_custom_script_meeting(
        m5_backend,
        title="导出渠道过滤会议",
        utterances=[
            {
                "channel": "loopback",
                "text": "这一场只有远端发言，用于验证渠道过滤后的空转写。",
                "start_ms": 0,
                "end_ms": 1800,
            }
        ],
        filename="m5_export_loopback_only.json",
    )
    ok_status, _ok_headers, _ok_parsed, ok_text = _http_request(
        f"{m5_backend.base_url}/api/v1/meetings/{loopback_only_id}/transcript/export"
        "?format=srt&channel=loopback",
        method="GET",
        token=m5_backend.token,
        headers={"Accept": "*/*"},
    )
    assert ok_status == 200, ok_text
    assert len(_parse_srt_cues(ok_text)) == 1

    empty_status, _e_headers, empty_body, empty_raw = _http_request(
        f"{m5_backend.base_url}/api/v1/meetings/{loopback_only_id}/transcript/export"
        "?format=srt&channel=mic",
        method="GET",
        token=m5_backend.token,
    )
    assert empty_status == 404, f"Expected 404 TRANSCRIPT_NOT_FOUND, got: {empty_status} {empty_raw}"
    assert _extract_error_code(empty_body) == "TRANSCRIPT_NOT_FOUND", empty_body


def test_m5_history_list_fulltext_search_usage_and_cascade_delete(
    m5_backend: _BackendSubprocess,
) -> None:
    """Verify history list, cross-meeting fulltext search, local usage summary, and cascade delete."""
    if not m5_backend.seeded_meeting_id:
        _replay_points_review_meeting(m5_backend)
    assert m5_backend.seeded_meeting_id is not None
    meeting_id = m5_backend.seeded_meeting_id

    if not m5_backend.seeded_summary_generated:
        status, _summary, raw = _http_json(
            f"{m5_backend.base_url}/api/v1/meetings/{meeting_id}/summary",
            method="POST",
            token=m5_backend.token,
            payload={},
        )
        assert status == 200, f"Fallback summary generation failed: {status} {raw}"
        m5_backend.seeded_summary_generated = True

    # 1. GET /api/v1/meetings contains the meeting with has_summary == True
    status, meetings_resp, raw = _http_json(
        f"{m5_backend.base_url}/api/v1/meetings",
        token=m5_backend.token,
    )
    assert status == 200, f"GET /api/v1/meetings failed: {status} {raw}"
    assert isinstance(meetings_resp, dict), raw
    meeting_items = _extract_items(meetings_resp)
    matched_meetings = [m for m in meeting_items if m.get("id") == meeting_id]
    assert len(matched_meetings) == 1, (
        f"Expected meeting_id={meeting_id!r} in GET /api/v1/meetings, got: {meetings_resp}"
    )
    meeting_row = matched_meetings[0]
    assert meeting_row.get("has_summary") is True, meeting_row
    assert isinstance(meeting_row.get("utterance_count"), int) and meeting_row["utterance_count"] >= 1, (
        meeting_row
    )
    assert isinstance(meeting_row.get("segment_count"), int) and meeting_row["segment_count"] >= 1, (
        meeting_row
    )

    # 2. GET /api/v1/meetings/search?q=滚动12个月 hits utterance and/or explanation
    search_qs = urllib.parse.urlencode({"q": "滚动12个月"})
    status, search_resp, raw = _http_json(
        f"{m5_backend.base_url}/api/v1/meetings/search?{search_qs}",
        token=m5_backend.token,
    )
    assert status == 200, f"GET /api/v1/meetings/search failed: {status} {raw}"
    assert isinstance(search_resp, dict), raw
    assert search_resp.get("query") == "滚动12个月", search_resp
    search_items = _extract_items(search_resp)
    meeting_hits = [item for item in search_items if item.get("meeting_id") == meeting_id]
    assert len(meeting_hits) >= 1, (
        f"Expected >= 1 full-text search hit for meeting_id={meeting_id!r}, got: {search_resp}"
    )
    hit_types: set[str] = set()
    for hit in meeting_hits:
        hit_type = hit.get("hit_type")
        assert hit_type in {"utterance", "explanation"}, hit
        hit_types.add(hit_type)
        assert hit.get("meeting_id") == meeting_id, hit
        assert isinstance(hit.get("start_ms"), int), hit
        assert isinstance(hit.get("snippet"), str) and hit["snippet"].strip() != "", hit
    assert hit_types & {"utterance", "explanation"}, meeting_hits

    # 3. GET /api/v1/usage/summary?meeting_id=... returns non-zero mock usage with 0.0 CNY cost
    usage_qs = urllib.parse.urlencode({"meeting_id": meeting_id})
    status, usage_resp, raw = _http_json(
        f"{m5_backend.base_url}/api/v1/usage/summary?{usage_qs}",
        token=m5_backend.token,
    )
    assert status == 200, f"GET /api/v1/usage/summary failed: {status} {raw}"
    assert isinstance(usage_resp, dict), raw
    meeting_usage = usage_resp.get("meeting")
    total_usage = usage_resp.get("total")
    assert isinstance(meeting_usage, dict), usage_resp
    assert isinstance(total_usage, dict), usage_resp
    assert meeting_usage.get("meeting_id") == meeting_id, meeting_usage
    assert meeting_usage.get("has_mock_usage") is True, meeting_usage
    assert float(meeting_usage.get("estimated_cost_cny", -1)) == 0.0, meeting_usage
    non_zero_usage = (
        float(meeting_usage.get("asr_duration_s", 0) or 0) > 0
        or int(meeting_usage.get("llm_input_tokens", 0) or 0) > 0
        or int(meeting_usage.get("llm_output_tokens", 0) or 0) > 0
        or int(meeting_usage.get("embedding_tokens", 0) or 0) > 0
    )
    assert non_zero_usage, f"Expected non-zero estimated usage for meeting, got: {meeting_usage}"
    assert total_usage.get("has_mock_usage") is True, total_usage
    assert float(total_usage.get("estimated_cost_cny", -1)) == 0.0, total_usage
    assert int(total_usage.get("meeting_count", 0)) >= 1, total_usage

    # 4. DELETE /api/v1/meetings/{id} cascades across utterances, segments & summary
    status, del_resp, raw = _http_json(
        f"{m5_backend.base_url}/api/v1/meetings/{meeting_id}",
        method="DELETE",
        token=m5_backend.token,
    )
    assert status == 200, f"DELETE /api/v1/meetings/{meeting_id} failed: {status} {raw}"
    assert isinstance(del_resp, dict), raw
    assert del_resp.get("deleted") is True, del_resp
    assert del_resp.get("meeting_id") == meeting_id, del_resp

    m5_backend.seeded_meeting_id = None
    m5_backend.seeded_summary_generated = False

    for suffix in ("utterances", "segments", "summary"):
        c_status, _c_body, c_raw = _http_json(
            f"{m5_backend.base_url}/api/v1/meetings/{meeting_id}/{suffix}",
            token=m5_backend.token,
        )
        assert c_status == 404, (
            f"Expected 404 after cascade delete on /api/v1/meetings/{meeting_id}/{suffix}, "
            f"got: {c_status} {c_raw}"
        )

    status, meetings_after_del, raw = _http_json(
        f"{m5_backend.base_url}/api/v1/meetings",
        token=m5_backend.token,
    )
    assert status == 200, raw
    remaining_meeting_ids = {m.get("id") for m in _extract_items(meetings_after_del)}
    assert meeting_id not in remaining_meeting_ids, (
        f"Deleted meeting {meeting_id!r} still listed in GET /api/v1/meetings: {meetings_after_del}"
    )
