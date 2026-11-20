"""Cross-process M3 Realtime Audio, ASR & Replay contract smoke tests.

Verifies Contract 03 (docs/04-api/03-Realtime-Audio-ASR-Contract-v0.1.md) against a real
Python backend subprocess bound to 127.0.0.1 with an OS-assigned port (MC_PORT=0)
and an isolated temporary MC_DATA_DIR.

Anti-Fake scope note:
- Exercises real 48kHz / 16-bit / 2-channel PCM .wav resampling (soxr -> 16kHz / 40ms mono),
  real WebSocket /ws/events streaming (status + audio_levels + transcript.partial/final),
  JSON simulation script echo deduplication, SQLite utterance persistence, speaker rename,
  and disk-wide zero .wav/.pcm raw audio residue checks.
- Runs in Mock/Replay ASR mode (asserting is_mock == True on replay and WS transcripts).
- Does NOT exercise real Windows WASAPI hardware audio capture, real Tencent Cloud ASR
  WebSocket v2 keys, or Electron DPAPI safeStorage.
- If GET /api/v1/audio/devices returns 404 (meaning M3-BE-001 has not been merged into
  the current branch yet), all tests explicitly pytest.skip rather than faking a pass.
"""

from __future__ import annotations

import base64
import hashlib
import io
import json
import math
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
import wave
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

_M3_NOT_MERGED_SKIP_REASON = (
    "M3 realtime endpoints not merged on this branch yet — runs full on develop/M3-BE-001"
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
    boundary = f"----MeetingCopilotM3Smoke{secrets.token_hex(8)}"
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


def _extract_utterances(body: Any) -> list[dict[str, Any]]:
    if isinstance(body, dict):
        if isinstance(body.get("items"), list):
            return body["items"]
        if isinstance(body.get("utterances"), list):
            return body["utterances"]
    if isinstance(body, list):
        return body
    raise AssertionError(f"Unexpected utterances list payload shape: {body!r}")


def _build_48k_stereo_sine_wav(
    *,
    duration_s: float = 1.0,
    sample_rate: int = 48000,
    freq_hz: float = 440.0,
    amplitude: int = 16000,
) -> bytes:
    """Construct a real 48kHz / 16-bit signed PCM / 2-channel sine-wave .wav file."""
    num_frames = int(round(sample_rate * duration_s))
    samples: list[int] = []
    phase_step = 2.0 * math.pi * freq_hz / sample_rate
    for i in range(num_frames):
        val = int(round(amplitude * math.sin(phase_step * i)))
        # Identical L/R phase ensures mono downmix preserves full RMS energy
        samples.append(val)
        samples.append(val)

    pcm_bytes = struct.pack(f"<{len(samples)}h", *samples)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm_bytes)
    return buf.getvalue()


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


def _wait_for_replay_completion(
    backend: _BackendSubprocess,
    collector: _WSEventCollector,
    meeting_id: str,
    *,
    min_finals: int = 1,
    timeout: float = 20.0,
) -> list[dict[str, Any]]:
    """Wait until replay emits expected finals and transitions back to idle/ended."""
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

        saw_active = False
        saw_idle_after_active = False
        for ev in events:
            ev_type = ev.get("type")
            payload = ev.get("payload") if isinstance(ev.get("payload"), dict) else {}
            if ev_type == "status" and payload.get("state") == "listening":
                saw_active = True
            elif ev_type in {"transcript.partial", "transcript.final"} and (
                payload.get("meeting_id") == meeting_id
            ):
                saw_active = True
            elif saw_active and ev_type == "status" and payload.get("state") == "idle":
                saw_idle_after_active = True

        if len(finals) >= min_finals and (
            saw_idle_after_active or _is_meeting_ended(backend, meeting_id)
        ):
            # Brief settle window to drain any trailing in-flight frames
            time.sleep(0.15)
            return collector.snapshot()

        collector.wait_for_event(timeout=0.1)

    events = collector.snapshot()
    raise AssertionError(
        f"Replay for meeting_id={meeting_id!r} did not complete within {timeout}s "
        f"(expected >= {min_finals} finals and idle/ended state).\n"
        f"Captured WS events ({len(events)}): {events}\n"
        f"Backend stderr:\n{backend.stderr_text()}"
    )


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


@pytest.fixture(scope="module")
def realtime_backend(tmp_path_factory: pytest.TempPathFactory) -> Iterator[_BackendSubprocess]:
    data_dir = tmp_path_factory.mktemp("m3_realtime_smoke_data")
    backend = _BackendSubprocess(data_dir).start()
    try:
        status, _body, raw = _http_json(
            f"{backend.base_url}/api/v1/audio/devices", token=backend.token
        )
        if status == 404:
            backend.stop()
            pytest.skip(_M3_NOT_MERGED_SKIP_REASON)
        assert status == 200, f"Unexpected status probing GET /api/v1/audio/devices: {status} {raw}"
        yield backend
    finally:
        backend.stop()


def test_m3_audio_devices_auth_and_schema(realtime_backend: _BackendSubprocess) -> None:
    # 1. Missing token -> 401 UNAUTHORIZED
    status, body, raw = _http_json(f"{realtime_backend.base_url}/api/v1/audio/devices")
    assert status == 401, f"Expected 401 without token on /api/v1/audio/devices, got {status}: {raw}"
    assert isinstance(body, dict) and body.get("error", {}).get("code") == "UNAUTHORIZED", raw

    # 2. Invalid token -> 401 UNAUTHORIZED
    status, body, raw = _http_json(
        f"{realtime_backend.base_url}/api/v1/audio/devices",
        token="invalid-m3-smoke-token",
    )
    assert status == 401, f"Expected 401 with wrong token, got {status}: {raw}"
    assert isinstance(body, dict) and body.get("error", {}).get("code") == "UNAUTHORIZED", raw

    # 3. Valid token -> 200 with outputs, inputs, backend, is_mock
    status, devices, raw = _http_json(
        f"{realtime_backend.base_url}/api/v1/audio/devices",
        token=realtime_backend.token,
    )
    assert status == 200, f"GET /api/v1/audio/devices failed: {status} {raw}"
    assert isinstance(devices, dict), raw
    assert isinstance(devices.get("outputs"), list) and len(devices["outputs"]) >= 1, devices
    assert isinstance(devices.get("inputs"), list) and len(devices["inputs"]) >= 1, devices
    assert devices.get("backend") in {"wasapi", "mock"}, devices
    assert isinstance(devices.get("is_mock"), bool), devices
    if devices["backend"] == "mock":
        assert devices["is_mock"] is True, devices

    for group_name in ("outputs", "inputs"):
        for item in devices[group_name]:
            for required_key in ("id", "name", "is_default", "is_loopback", "sample_rate", "channels"):
                assert required_key in item, f"Missing {required_key!r} in {group_name} item: {item}"


def test_m3_wav_48k_stereo_replay_resampling_and_ws_stream(
    realtime_backend: _BackendSubprocess,
) -> None:
    wav_bytes = _build_48k_stereo_sine_wav(duration_s=1.0, sample_rate=48000, freq_hz=440.0)
    # Sanity-check generated WAV header (48kHz / 16-bit / 2-ch / 48000 stereo frames)
    with wave.open(io.BytesIO(wav_bytes), "rb") as wf:
        assert wf.getnchannels() == 2
        assert wf.getsampwidth() == 2
        assert wf.getframerate() == 48000
        assert wf.getnframes() == 48000

    ws = _open_authenticated_ws(realtime_backend)
    try:
        with _WSEventCollector(ws) as collector:
            status, replay_resp, raw = _http_multipart_upload(
                f"{realtime_backend.base_url}/api/v1/meetings/replay",
                token=realtime_backend.token,
                filename="sine_48k_stereo_1s.wav",
                file_bytes=wav_bytes,
                content_type="audio/wav",
                fields={
                    "meeting_title": "M3 WAV 重采样冒烟",
                    "channel": "loopback",
                    "speed": "20.0",
                },
            )
            assert status == 202, f"POST /api/v1/meetings/replay (.wav) failed: {status} {raw}"
            assert isinstance(replay_resp, dict), raw
            meeting_id = replay_resp.get("meeting_id")
            assert isinstance(meeting_id, str) and meeting_id, replay_resp
            assert replay_resp.get("source_mode") == "replay", replay_resp
            assert replay_resp.get("is_mock") is True, replay_resp

            frame_count = replay_resp.get("frame_count")
            assert isinstance(frame_count, int), replay_resp
            # 1.0s audio resampled to 16kHz / 40ms frames = 25 frames (tolerance ±2 frames)
            assert 23 <= frame_count <= 27, (
                f"Expected ~25 frames (23..27) for 1s 48kHz->16kHz/40ms WAV, got {frame_count}: "
                f"{replay_resp}"
            )

            events = _wait_for_replay_completion(
                realtime_backend, collector, meeting_id, min_finals=1, timeout=20.0
            )
    finally:
        _ensure_session_idle(realtime_backend)

    # 1. Verify status events include state=="listening" and audio_levels.loopback > 0
    listening_statuses = [
        ev
        for ev in events
        if ev.get("type") == "status"
        and isinstance(ev.get("payload"), dict)
        and ev["payload"].get("state") == "listening"
    ]
    assert len(listening_statuses) >= 1, f"Missing listening status event; events={events}"
    assert any(
        isinstance(ev["payload"].get("audio_levels"), dict)
        and float(ev["payload"]["audio_levels"].get("loopback", 0.0)) > 0.0
        for ev in listening_statuses
    ), f"Expected >=1 listening status with audio_levels.loopback > 0; statuses={listening_statuses}"

    # 2. Verify transcript.partial received on WS
    partials = [
        ev
        for ev in events
        if ev.get("type") == "transcript.partial"
        and isinstance(ev.get("payload"), dict)
        and ev["payload"].get("meeting_id") == meeting_id
    ]
    assert len(partials) >= 1, f"Expected >=1 transcript.partial for {meeting_id}; events={events}"
    assert any(
        isinstance(ev["payload"].get("text"), str) and ev["payload"]["text"].strip() != ""
        for ev in partials
    ), f"Expected non-empty text in transcript.partial; partials={partials}"

    # 3. Verify transcript.final received on WS
    finals = [
        ev
        for ev in events
        if ev.get("type") == "transcript.final"
        and isinstance(ev.get("payload"), dict)
        and ev["payload"].get("meeting_id") == meeting_id
    ]
    assert len(finals) >= 1, f"Expected >=1 transcript.final for {meeting_id}; events={events}"
    for ev in finals:
        assert isinstance(ev.get("ts_ms"), int), ev
        assert isinstance(ev.get("seq"), int), ev
        payload = ev["payload"]
        assert payload.get("channel") == "loopback", ev
        assert isinstance(payload.get("utterance_id"), str) and payload["utterance_id"], ev
        assert isinstance(payload.get("text"), str) and payload["text"].strip() != "", ev
        assert payload.get("is_mock") is True, ev

    # 4. Cross-check GET /api/v1/meetings/{meeting_id}/utterances matches WS finals
    status, utts_body, raw = _http_json(
        f"{realtime_backend.base_url}/api/v1/meetings/{meeting_id}/utterances",
        token=realtime_backend.token,
    )
    assert status == 200, f"GET utterances failed: {status} {raw}"
    persisted = _extract_utterances(utts_body)
    assert [u["utterance_id"] for u in persisted] == [
        ev["payload"]["utterance_id"] for ev in finals
    ], f"Persisted utterances mismatch WS finals: persisted={persisted}, finals={finals}"


def test_m3_json_replay_echo_dedup_persistence_and_speaker_rename(
    realtime_backend: _BackendSubprocess,
) -> None:
    mic_text = "我们这次把积分过期规则改成滚动十二个月清零。"
    echo_loopback_text = "我们这次把积分过期规则改成滚动十二个月清零"
    normal_loopback_text = "明白，老用户在过期前三十天需要通过短信和站内信提醒。"

    script_payload = {
        "title": "M3回声去重冒烟",
        "utterances": [
            {
                "channel": "mic",
                "text": mic_text,
                "start_ms": 0,
                "end_ms": 360,
            },
            {
                "channel": "loopback",
                "text": echo_loopback_text,
                "start_ms": 480,
                "end_ms": 840,
            },
            {
                "channel": "loopback",
                "text": normal_loopback_text,
                "start_ms": 1200,
                "end_ms": 1600,
            },
        ],
    }
    script_bytes = json.dumps(script_payload, ensure_ascii=False).encode("utf-8")

    ws = _open_authenticated_ws(realtime_backend)
    try:
        with _WSEventCollector(ws) as collector:
            status, replay_resp, raw = _http_multipart_upload(
                f"{realtime_backend.base_url}/api/v1/meetings/replay",
                token=realtime_backend.token,
                filename="m3_echo_dedup_smoke.json",
                file_bytes=script_bytes,
                content_type="application/json; charset=utf-8",
                fields={
                    "meeting_title": "M3回声去重冒烟",
                    "speed": "20.0",
                },
            )
            assert status == 202, f"POST /api/v1/meetings/replay (.json) failed: {status} {raw}"
            assert isinstance(replay_resp, dict), raw
            meeting_id = replay_resp.get("meeting_id")
            assert isinstance(meeting_id, str) and meeting_id, replay_resp
            assert replay_resp.get("source_mode") == "replay", replay_resp
            assert replay_resp.get("is_mock") is True, replay_resp

            events = _wait_for_replay_completion(
                realtime_backend, collector, meeting_id, min_finals=2, timeout=20.0
            )
    finally:
        _ensure_session_idle(realtime_backend)

    # 1. Verify persisted utterances: mic + normal loopback kept, echo loopback deduplicated
    status, utts_body, raw = _http_json(
        f"{realtime_backend.base_url}/api/v1/meetings/{meeting_id}/utterances",
        token=realtime_backend.token,
    )
    assert status == 200, f"GET /api/v1/meetings/{meeting_id}/utterances failed: {status} {raw}"
    utterances = _extract_utterances(utts_body)

    assert len(utterances) == 2, (
        f"Expected exactly 2 utterances after echo deduplication (1 mic + 1 normal loopback), "
        f"got {len(utterances)}: {utterances}"
    )
    start_times = [u["start_ms"] for u in utterances]
    assert start_times == sorted(start_times), f"Utterances not sorted by start_ms: {utterances}"

    mic_utts = [u for u in utterances if u.get("channel") == "mic"]
    loopback_utts = [u for u in utterances if u.get("channel") == "loopback"]
    assert len(mic_utts) == 1, f"Expected 1 mic utterance, got: {utterances}"
    assert len(loopback_utts) == 1, f"Expected 1 non-echo loopback utterance, got: {utterances}"

    assert "滚动十二个月清零" in mic_utts[0]["text"], mic_utts[0]
    assert mic_utts[0].get("speaker_id") == "spk_self", mic_utts[0]

    assert "短信和站内信提醒" in loopback_utts[0]["text"], loopback_utts[0]
    assert "滚动十二个月清零" not in loopback_utts[0]["text"], (
        f"Echo loopback utterance was NOT deduplicated: {loopback_utts}"
    )
    assert loopback_utts[0].get("speaker_id") == "spk_other", loopback_utts[0]

    # 2. Verify WS transcript.final list matches persisted utterances
    ws_finals = [
        ev["payload"]
        for ev in events
        if ev.get("type") == "transcript.final"
        and isinstance(ev.get("payload"), dict)
        and ev["payload"].get("meeting_id") == meeting_id
    ]
    assert [f["utterance_id"] for f in ws_finals] == [
        u["utterance_id"] for u in utterances
    ], f"WS finals mismatch persisted utterances: ws={ws_finals}, db={utterances}"
    assert [f["text"] for f in ws_finals] == [
        u["text"] for u in utterances
    ], f"WS final texts mismatch persisted utterances: ws={ws_finals}, db={utterances}"

    # 3. Rename spk_other -> "产品-张三" and verify persistence on utterances query
    status, patched_speaker, raw = _http_json(
        f"{realtime_backend.base_url}/api/v1/speakers/spk_other",
        method="PATCH",
        token=realtime_backend.token,
        payload={"name": "产品-张三"},
    )
    assert status == 200, f"PATCH /api/v1/speakers/spk_other failed: {status} {raw}"
    assert isinstance(patched_speaker, dict), raw
    assert patched_speaker.get("name") == "产品-张三", patched_speaker

    status, utts_after_rename_body, raw = _http_json(
        f"{realtime_backend.base_url}/api/v1/meetings/{meeting_id}/utterances",
        token=realtime_backend.token,
    )
    assert status == 200, f"GET utterances after speaker rename failed: {status} {raw}"
    utts_after_rename = _extract_utterances(utts_after_rename_body)

    renamed_other = [u for u in utts_after_rename if u.get("speaker_id") == "spk_other"]
    unchanged_self = [u for u in utts_after_rename if u.get("speaker_id") == "spk_self"]
    assert len(renamed_other) == 1, utts_after_rename
    assert renamed_other[0].get("speaker_name") == "产品-张三", renamed_other[0]
    assert len(unchanged_self) == 1, utts_after_rename
    assert unchanged_self[0].get("speaker_name") != "产品-张三", unchanged_self[0]


def test_m3_zero_raw_audio_residue_under_data_dir(
    realtime_backend: _BackendSubprocess,
) -> None:
    """Privacy red line: no .wav or .pcm raw audio files may remain anywhere under MC_DATA_DIR."""
    assert realtime_backend.data_dir.is_dir(), f"MC_DATA_DIR missing: {realtime_backend.data_dir}"
    all_files = [p for p in sorted(realtime_backend.data_dir.rglob("*")) if p.is_file()]
    assert len(all_files) >= 1, (
        f"MC_DATA_DIR unexpectedly empty (expected SQLite persistence files): {realtime_backend.data_dir}"
    )

    forbidden_audio_files = [
        p.relative_to(realtime_backend.data_dir).as_posix()
        for p in all_files
        if p.suffix.lower() in {".wav", ".pcm"}
    ]
    assert forbidden_audio_files == [], (
        "Privacy violation: raw audio residue (.wav/.pcm) found under MC_DATA_DIR: "
        f"{forbidden_audio_files}"
    )
