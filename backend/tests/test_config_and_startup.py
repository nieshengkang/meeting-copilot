"""AC-1 tests: RuntimeConfig security validation & real subprocess startup handshake."""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
from pathlib import Path

import httpx
import pytest
import websockets
from websockets.exceptions import ConnectionClosedError

from app import APP_VERSION
from app.core.config import ConfigError, RuntimeConfig
from app.main import build_ready_line


@pytest.mark.parametrize(
    "bad_host",
    ["0.0.0.0", "::", "localhost", "192.168.1.10", "", "127.0.0.2"],
)
def test_config_rejects_non_loopback_host(tmp_path: Path, bad_host: str) -> None:
    env = {
        "MC_HOST": bad_host,
        "MC_PORT": "0",
        "MC_AUTH_TOKEN": "a" * 40,
        "MC_DATA_DIR": str(tmp_path),
    }
    with pytest.raises(ConfigError):
        RuntimeConfig.from_env(env)


def test_config_accepts_valid_env_and_redacts_repr(tmp_path: Path) -> None:
    token = "super-secret-auth-token-98765432109876543210"
    cfg = RuntimeConfig.from_env(
        {
            "MC_HOST": "127.0.0.1",
            "MC_PORT": "0",
            "MC_AUTH_TOKEN": token,
            "MC_DATA_DIR": str(tmp_path / "app-data"),
            "MC_LOG_LEVEL": "debug",
        }
    )
    assert cfg.host == "127.0.0.1"
    assert cfg.port == 0
    assert cfg.log_level == "DEBUG"
    assert token not in repr(cfg)
    assert "***" in repr(cfg)


@pytest.mark.parametrize(
    "overrides",
    [
        {"MC_AUTH_TOKEN": ""},
        {"MC_DATA_DIR": ""},
        {"MC_PORT": "-1"},
        {"MC_PORT": "70000"},
        {"MC_PORT": "not-a-port"},
        {"MC_LOG_LEVEL": "VERBOSE"},
    ],
)
def test_config_rejects_invalid_values(tmp_path: Path, overrides: dict[str, str]) -> None:
    env = {
        "MC_HOST": "127.0.0.1",
        "MC_PORT": "0",
        "MC_AUTH_TOKEN": "a" * 40,
        "MC_DATA_DIR": str(tmp_path),
        "MC_LOG_LEVEL": "INFO",
    }
    env.update(overrides)
    with pytest.raises(ConfigError):
        RuntimeConfig.from_env(env)


def test_build_ready_line_format() -> None:
    line = build_ready_line("127.0.0.1", 54321)
    parsed = json.loads(line)
    assert parsed == {
        "event": "server.ready",
        "host": "127.0.0.1",
        "port": 54321,
        "version": APP_VERSION,
    }


def test_subprocess_refuses_0_0_0_0(tmp_path: Path) -> None:
    backend_dir = Path(__file__).resolve().parents[1]
    env = os.environ.copy()
    env.update(
        {
            "MC_HOST": "0.0.0.0",
            "MC_PORT": "0",
            "MC_AUTH_TOKEN": "x" * 40,
            "MC_DATA_DIR": str(tmp_path / "data"),
            "PYTHONPATH": str(backend_dir),
        }
    )
    proc = subprocess.run(
        [sys.executable, "-m", "app.main"],
        cwd=str(backend_dir),
        env=env,
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert proc.returncode != 0
    assert proc.stdout.strip() == ""
    assert "127.0.0.1" in proc.stderr


def test_subprocess_random_port_ready_handshake_and_real_ws(tmp_path: Path) -> None:
    backend_dir = Path(__file__).resolve().parents[1]
    token = "subprocess-live-token-0123456789abcdef0123456789"
    env = os.environ.copy()
    env.update(
        {
            "MC_HOST": "127.0.0.1",
            "MC_PORT": "0",
            "MC_AUTH_TOKEN": token,
            "MC_DATA_DIR": str(tmp_path / "live-data"),
            "MC_LOG_LEVEL": "INFO",
            "PYTHONPATH": str(backend_dir),
        }
    )
    proc = subprocess.Popen(
        [sys.executable, "-m", "app.main"],
        cwd=str(backend_dir),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        assert proc.stdout is not None
        ready_line = proc.stdout.readline()
        assert ready_line, f"Server exited without ready line; stderr={proc.stderr.read() if proc.stderr else ''}"
        payload = json.loads(ready_line.strip())
        assert payload["event"] == "server.ready"
        assert payload["host"] == "127.0.0.1"
        assert isinstance(payload["port"], int) and payload["port"] > 0
        assert payload["version"] == APP_VERSION

        port = payload["port"]
        # Health check works immediately after server.ready (bypass system HTTP_PROXY for loopback)
        with httpx.Client(trust_env=False, timeout=5.0) as http_client:
            resp = http_client.get(f"http://127.0.0.1:{port}/api/v1/health")
        assert resp.status_code == 200
        health = resp.json()
        assert health["status"] == "ok"
        assert health["version"] == APP_VERSION
        assert health["uptime_ms"] >= 0

        # Real WebSocket check: wrong token closes with 4401; valid token receives status
        async def _verify_ws() -> None:
            ws_url = f"ws://127.0.0.1:{port}/ws/events"
            async with websockets.connect(f"{ws_url}?token=wrong-token", proxy=None) as ws:
                with pytest.raises(ConnectionClosedError) as exc_info:
                    await ws.recv()
                assert exc_info.value.rcvd is not None
                assert exc_info.value.rcvd.code == 4401

            async with websockets.connect(f"{ws_url}?token={token}", proxy=None) as ws:
                raw_msg = await asyncio.wait_for(ws.recv(), timeout=5.0)
                msg = json.loads(raw_msg)
                assert msg["type"] == "status"
                assert msg["seq"] == 1
                assert msg["payload"]["state"] == "idle"
                assert msg["payload"]["backend_ready"] is True

        asyncio.run(_verify_ws())
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5)
