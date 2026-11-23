"""Cross-process M1 Local Core Contract smoke tests.

Verifies Contract 01 (docs/04-api/01-Local-Core-Contract-v0.1.md) against a real
Python backend subprocess bound to 127.0.0.1 with an OS-assigned port (MC_PORT=0).

Anti-Fake scope note:
- Uses Mock providers for connectivity checks (asserting is_mock == True).
- Does NOT exercise real Windows WASAPI audio capture, Electron DPAPI safeStorage,
  or real remote cloud API keys.
- When backend/app/main.py is not yet present in the branch, all tests are
  explicitly skipped via pytest.mark.skipif rather than reporting a fake pass.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import queue
import secrets
import socket
import struct
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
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
        "(Anti-Fake: M1-BE-001 not merged; skipping real subprocess contract smoke "
        "rather than faking a pass)"
    ),
)

_WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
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
        self._sock.sendall(bytes(header) + masked)

    def send_json(self, obj: dict[str, Any]) -> None:
        self._send_frame(0x1, json.dumps(obj).encode("utf-8"))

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

    def __enter__(self) -> _SimpleWSClient:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()


def _http_json(
    url: str,
    *,
    method: str = "GET",
    token: str | None = None,
    payload: dict[str, Any] | None = None,
    timeout: float = 5.0,
) -> tuple[int, Any, str]:
    headers: dict[str, str] = {"Accept": "application/json"}
    if token is not None:
        headers["X-MC-Token"] = token
    data: bytes | None = None
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"

    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with _NO_PROXY_OPENER.open(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8")
            parsed = json.loads(raw) if raw.strip() else None
            return resp.status, parsed, raw
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        try:
            parsed = json.loads(raw) if raw.strip() else None
        except json.JSONDecodeError:
            parsed = None
        return exc.code, parsed, raw


class _BackendSubprocess:
    """Launch backend/app/main.py with MC_PORT=0 and await server.ready JSON handshake."""

    def __init__(self, data_dir: Path, token: str | None = None, startup_timeout: float = 15.0) -> None:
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

    def __enter__(self) -> _BackendSubprocess:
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

    def __exit__(self, *_exc: object) -> None:
        self.stop()


def _scan_dir_for_plaintext_secrets(data_dir: Path, forbidden_secrets: list[str]) -> list[str]:
    leaks: list[str] = []
    needles = [(s, s.encode("utf-8")) for s in forbidden_secrets]
    for path in sorted(data_dir.rglob("*")):
        if not path.is_file():
            continue
        raw_bytes = path.read_bytes()
        for label, needle in needles:
            if needle in raw_bytes:
                leaks.append(f"{path.relative_to(data_dir).as_posix()} leaked secret {label[:16]}...")
    return leaks


def _recv_until_type(
    ws: _SimpleWSClient, expected_type: str, timeout: float = 5.0
) -> dict[str, Any]:
    deadline = time.monotonic() + timeout
    seen: list[dict[str, Any]] = []
    while time.monotonic() < deadline:
        remaining = max(0.1, deadline - time.monotonic())
        msg = ws.recv_json(timeout=remaining)
        seen.append(msg)
        if msg.get("type") == expected_type:
            return msg
    raise AssertionError(
        f"Did not receive WebSocket event type={expected_type!r} within {timeout}s; seen={seen}"
    )


def test_handshake_health_and_unauthorized_rejection(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    with _BackendSubprocess(data_dir) as backend:
        assert backend.handshake["event"] == "server.ready"
        assert backend.host == "127.0.0.1"
        assert backend.port > 0
        assert backend.version != ""

        # 1. GET /api/v1/health requires no auth token
        status, body, raw = _http_json(f"{backend.base_url}/api/v1/health")
        assert status == 200, f"Expected 200 on health, got {status}: {raw}"
        assert body["status"] == "ok"
        assert isinstance(body["version"], str) and body["version"]
        assert isinstance(body["uptime_ms"], (int, float)) and body["uptime_ms"] >= 0

        # 2. GET /api/v1/settings without token returns 401 + UNAUTHORIZED
        status, body, raw = _http_json(f"{backend.base_url}/api/v1/settings")
        assert status == 401, f"Expected 401 without token, got {status}: {raw}"
        assert isinstance(body, dict) and isinstance(body.get("error"), dict), raw
        assert body["error"]["code"] == "UNAUTHORIZED"

        # Wrong token must also return 401 + UNAUTHORIZED
        status, body, raw = _http_json(
            f"{backend.base_url}/api/v1/settings", token="wrong-token-value"
        )
        assert status == 401, f"Expected 401 with wrong token, got {status}: {raw}"
        assert body["error"]["code"] == "UNAUTHORIZED"


def test_settings_put_and_restart_persistence(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    with _BackendSubprocess(data_dir) as backend:
        status, current, raw = _http_json(
            f"{backend.base_url}/api/v1/settings", token=backend.token
        )
        assert status == 200, f"GET /api/v1/settings failed: {status} {raw}"
        for section in ("audio", "asr", "llm", "embedding", "explain"):
            assert section in current, f"Missing section {section!r} in settings: {current}"

        updated = json.loads(json.dumps(current))
        updated["audio"]["mic_enabled"] = False
        updated["asr"]["hotwords_enabled"] = True
        updated["explain"]["explain_self"] = True
        updated["explain"]["max_chars"] = 180
        updated["explain"]["pause_seconds"] = 3.0

        status, put_resp, raw = _http_json(
            f"{backend.base_url}/api/v1/settings",
            method="PUT",
            token=backend.token,
            payload=updated,
        )
        assert status == 200, f"PUT /api/v1/settings failed: {status} {raw}"
        assert put_resp["audio"]["mic_enabled"] is False
        assert put_resp["asr"]["hotwords_enabled"] is True
        assert put_resp["explain"]["explain_self"] is True
        assert put_resp["explain"]["max_chars"] == 180
        assert put_resp["explain"]["pause_seconds"] == pytest.approx(3.0)

        # Immediate re-read
        status, reread, raw = _http_json(
            f"{backend.base_url}/api/v1/settings", token=backend.token
        )
        assert status == 200, raw
        assert reread["audio"]["mic_enabled"] is False
        assert reread["asr"]["hotwords_enabled"] is True
        assert reread["explain"]["explain_self"] is True
        assert reread["explain"]["max_chars"] == 180

    # Restart backend pointing at the same MC_DATA_DIR and verify persistence
    with _BackendSubprocess(data_dir) as restarted:
        status, persisted, raw = _http_json(
            f"{restarted.base_url}/api/v1/settings", token=restarted.token
        )
        assert status == 200, f"GET after restart failed: {status} {raw}"
        assert persisted["audio"]["mic_enabled"] is False
        assert persisted["asr"]["hotwords_enabled"] is True
        assert persisted["explain"]["explain_self"] is True
        assert persisted["explain"]["max_chars"] == 180
        assert persisted["explain"]["pause_seconds"] == pytest.approx(3.0)


def test_runtime_secrets_zero_plaintext_on_disk_and_logs(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    fake_asr_id = f"MC_SMOKE_ASR_ID_{secrets.token_hex(8)}"
    fake_asr_key = f"MC_SMOKE_ASR_KEY_{secrets.token_hex(8)}"
    fake_llm_key = f"sk-mc-smoke-llm-{secrets.token_hex(8)}"
    fake_emb_key = f"sk-mc-smoke-emb-{secrets.token_hex(8)}"
    all_secrets = [fake_asr_id, fake_asr_key, fake_llm_key, fake_emb_key]

    with _BackendSubprocess(data_dir) as backend:
        status, current, raw = _http_json(
            f"{backend.base_url}/api/v1/settings", token=backend.token
        )
        assert status == 200, raw
        profile_id = current["llm"].get("primary_profile_id") or "default-mock"

        status, sync_resp, raw = _http_json(
            f"{backend.base_url}/api/v1/runtime/secrets",
            method="PUT",
            token=backend.token,
            payload={
                "asr": {"secret_id": fake_asr_id, "secret_key": fake_asr_key},
                "llm_keys": {profile_id: fake_llm_key},
                "embedding_api_key": fake_emb_key,
            },
        )
        assert status == 200, f"PUT /api/v1/runtime/secrets failed: {status} {raw}"
        assert sync_resp["synced"] is True
        assert sync_resp["asr_configured"] is True
        assert sync_resp["llm_key_count"] >= 1
        assert sync_resp["embedding_configured"] is True

        # Settings API must reflect boolean flags without exposing plaintext secrets
        status, settings_after, raw_settings = _http_json(
            f"{backend.base_url}/api/v1/settings", token=backend.token
        )
        assert status == 200, raw_settings
        for secret_val in all_secrets:
            assert secret_val not in raw_settings, "Plaintext secret leaked in GET /api/v1/settings!"
        assert settings_after["asr"]["has_credentials"] is True
        assert settings_after["embedding"]["has_api_key"] is True
        matching_profiles = [
            p for p in settings_after["llm"]["profiles"] if p["id"] == profile_id
        ]
        if matching_profiles:
            assert matching_profiles[0]["has_api_key"] is True

        # Scan all files under MC_DATA_DIR while process is running
        leaks_live = _scan_dir_for_plaintext_secrets(data_dir, all_secrets)
        assert leaks_live == [], f"Plaintext secret found on disk while running: {leaks_live}"

    # Re-scan after process shutdown (ensures flushed SQLite WAL and logs are checked)
    leaks_post = _scan_dir_for_plaintext_secrets(data_dir, all_secrets)
    assert leaks_post == [], f"Plaintext secret found on disk after shutdown: {leaks_post}"

    combined_output = backend.stdout_text() + "\n" + backend.stderr_text()
    for secret_val in all_secrets:
        assert secret_val not in combined_output, "Plaintext secret leaked in backend stdout/stderr!"


def test_connectivity_test_mock_llm_returns_is_mock_true(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    with _BackendSubprocess(data_dir) as backend:
        status, current, raw = _http_json(
            f"{backend.base_url}/api/v1/settings", token=backend.token
        )
        assert status == 200, raw
        profile_id = current["llm"].get("primary_profile_id") or "default-mock"

        status, body, raw = _http_json(
            f"{backend.base_url}/api/v1/connectivity/test",
            method="POST",
            token=backend.token,
            payload={
                "target": "llm",
                "profile_id": profile_id,
                "timeout_ms": 5000,
            },
        )
        assert status == 200, f"POST /api/v1/connectivity/test failed: {status} {raw}"
        assert body["target"] == "llm"
        assert body["ok"] is True
        assert body["is_mock"] is True
        assert body["provider"] == "mock"
        assert isinstance(body["latency_ms"], (int, float))
        assert isinstance(body["message"], str) and len(body["message"]) > 0


def test_ws_events_auth_status_ping_and_control(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    with _BackendSubprocess(data_dir) as backend:
        # 1. WS connection without token must be rejected with close code 4401
        with pytest.raises(_WSClosed) as exc_no_token:
            with _SimpleWSClient(backend.host, backend.port, "/ws/events") as ws:
                ws.recv_json(timeout=3.0)
        assert exc_no_token.value.code == 4401, f"Expected 4401, got {exc_no_token.value}"

        # 2. WS connection with invalid token must also be rejected with close code 4401
        with pytest.raises(_WSClosed) as exc_bad_token:
            with _SimpleWSClient(
                backend.host, backend.port, "/ws/events?token=invalid-smoke-token"
            ) as ws:
                ws.recv_json(timeout=3.0)
        assert exc_bad_token.value.code == 4401, f"Expected 4401, got {exc_bad_token.value}"

        # 3. Authenticated WS connection: initial status -> ping/pong -> control(start)
        query = urllib.parse.urlencode({"token": backend.token})
        with _SimpleWSClient(backend.host, backend.port, f"/ws/events?{query}") as ws:
            initial = _recv_until_type(ws, "status", timeout=5.0)
            assert isinstance(initial.get("ts_ms"), int)
            assert isinstance(initial.get("seq"), int)
            assert initial["payload"]["backend_ready"] is True
            assert initial["payload"]["ws_connected"] is True
            assert initial["payload"]["state"] in {"idle", "listening", "paused"}

            client_ts = int(time.time() * 1000)
            ws.send_json(
                {
                    "type": "ping",
                    "ts_ms": client_ts,
                    "seq": 1,
                    "payload": {"client_ts_ms": client_ts},
                }
            )
            pong = _recv_until_type(ws, "pong", timeout=5.0)
            assert pong["type"] == "pong"
            if isinstance(pong.get("payload"), dict) and "client_ts_ms" in pong["payload"]:
                assert pong["payload"]["client_ts_ms"] == client_ts

            ws.send_json(
                {
                    "type": "control",
                    "ts_ms": int(time.time() * 1000),
                    "seq": 2,
                    "payload": {"action": "start", "meeting_title": "M1 Contract Smoke"},
                }
            )
            updated_status = _recv_until_type(ws, "status", timeout=5.0)
            assert updated_status["payload"]["state"] == "listening"
