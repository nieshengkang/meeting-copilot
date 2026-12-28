"""Tests for Wave 28 Batch I LangGraph feasibility spike (M28-BE-001).

Covers:
- W28-03-01: Dual-ABI lock files exist, are cleanly split into COMMON / W28 DELTA,
             pin exact versions & SHA-256 hashes, and ordinary env stays free of w28.
- W28-03-02: Real LangGraph accept / reject / expire / empty scenarios yield
             DONE / CANCELLED / EXPIRED / DONE with selected slots only on accept.
- W28-03-03: Tracing env pollution causes zero DNS/socket/model outbound attempts.
- W28-03-04: Sentinel audit finds zero leakage in checkpoints/writes/blobs/debug,
             and importing `app.main` / `app.agent` does NOT import `langgraph`.
"""

from __future__ import annotations

import json
import os
import re
import socket
import subprocess
import sys
from pathlib import Path

import pytest

BACKEND_DIR = Path(__file__).resolve().parents[1]
LOCKS_DIR = BACKEND_DIR / "locks"


def _has_real_langgraph() -> bool:
    try:
        import langgraph.checkpoint.memory  # noqa: F401
        import langgraph.graph  # noqa: F401
        import langgraph.types  # noqa: F401

        return True
    except Exception:
        return False


def test_lock_files_structure_and_isolation() -> None:
    """Both cp311 and cp313 locks must separate COMMON from W28 DELTA with hashes."""
    for name in ("w28-cp311-win_amd64.txt", "w28-cp313-win_amd64.txt"):
        lock_path = LOCKS_DIR / name
        assert lock_path.is_file(), f"missing lock file: {lock_path}"
        text = lock_path.read_text(encoding="utf-8")
        assert "# === COMMON ===" in text
        assert "# === W28 DELTA ===" in text
        common_part, delta_part = text.split("# === W28 DELTA ===", 1)

        # Common segment MUST NOT pull in orchestration/tracing packages.
        for forbidden in ("langgraph==", "langchain-core==", "langsmith==", "xxhash=="):
            assert forbidden not in common_part.lower(), f"{forbidden} leaked into COMMON of {name}"

        # Delta segment MUST pin langgraph and require sha256 hashes.
        assert "langgraph==" in delta_part.lower()
        for segment_name, seg in (("COMMON", common_part), ("DELTA", delta_part)):
            req_lines = [
                line.strip()
                for line in seg.splitlines()
                if line.strip() and not line.strip().startswith("#") and "==" in line
            ]
            assert req_lines, f"{name} {segment_name} has no pinned packages"
            for req in req_lines:
                assert re.match(r"^[A-Za-z0-9_.\-]+==[^\s\\]+", req), req
            assert "--hash=sha256:" in seg, f"{name} {segment_name} missing sha256 hashes"


def test_default_build_flag_and_no_eager_langgraph_import() -> None:
    """Importing `app.agent` and `app.main` must not eagerly import `langgraph`."""
    script = (
        "import json, sys; "
        "import app.agent; "
        "flag = app.agent.is_w28_agent_build(); "
        "loaded_after_agent = [m for m in sys.modules if m == 'langgraph' or m.startswith('langgraph.') or m == 'langsmith']; "
        "import app.main; "
        "loaded_after_main = [m for m in sys.modules if m == 'langgraph' or m.startswith('langgraph.') or m == 'langsmith']; "
        "print(json.dumps({'flag': flag, 'after_agent': loaded_after_agent, 'after_main': loaded_after_main}))"
    )
    env = os.environ.copy()
    # Runtime env vars MUST NOT flip is_w28_agent_build() to True.
    env["W28_AGENT_BUILD"] = "true"
    env["MC_W28_AGENT_BUILD"] = "1"
    proc = subprocess.run(
        [sys.executable, "-c", script],
        cwd=str(BACKEND_DIR),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    payload = json.loads(proc.stdout.strip().splitlines()[-1])
    # Runtime env vars AND a loose external _w28_build_flags.py MUST NOT flip the flag.
    assert payload["flag"] is False
    assert payload["after_agent"] == []
    assert payload["after_main"] == []


def test_external_build_flags_file_cannot_enable_w28(tmp_path: Path) -> None:
    """Placing a fake `_w28_build_flags.py` in cwd/sys.path must not enable the flag."""
    (tmp_path / "_w28_build_flags.py").write_text("W28_AGENT_BUILD = True\n", encoding="utf-8")
    script = (
        "import json, sys; "
        f"sys.path.insert(0, {str(tmp_path)!r}); "
        f"sys.path.insert(0, {str(BACKEND_DIR)!r}); "
        "import app.agent; "
        "print(json.dumps({'flag': app.agent.is_w28_agent_build()}))"
    )
    proc = subprocess.run(
        [sys.executable, "-c", script],
        cwd=str(tmp_path),
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    assert json.loads(proc.stdout.strip().splitlines()[-1])["flag"] is False


def test_missing_langgraph_fails_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    """When optional langgraph modules are unavailable, runtime fails closed with zero mock."""
    from app.agent import runtime

    def _boom(name: str):
        raise ImportError(f"blocked:{name}")

    monkeypatch.setattr(runtime.importlib, "import_module", _boom)
    available, reason = runtime.check_runtime_availability()
    assert available is False
    assert reason.startswith("langgraph_unavailable:")
    with pytest.raises(runtime.GraphUnavailableError):
        runtime.ProbeTaskSession(generation=1)


@pytest.mark.skipif(not _has_real_langgraph(), reason="Requires candidate venv with w28 optional extra")
def test_real_langgraph_probe_scenarios_and_cleanup() -> None:
    """W28-03-02: accept -> DONE, reject -> CANCELLED, expire -> EXPIRED, empty -> DONE."""
    from app.agent.probe import run_scenario

    accept = run_scenario("accept")
    assert accept["ok"] is True
    assert accept["pause_status"] == "WAITING_INPUT"
    assert accept["final_status"] == "DONE"
    assert accept["selected_slots"] == [0, 1]
    assert accept["second_resume_reason"] == "not_waiting"
    assert accept["cleanup_verified"] is True

    reject = run_scenario("reject")
    assert reject["ok"] is True
    assert reject["final_status"] == "CANCELLED"
    assert reject["selected_slots"] == []
    assert reject["cleanup_verified"] is True

    expire = run_scenario("expire")
    assert expire["ok"] is True
    assert expire["final_status"] == "EXPIRED"
    assert expire["selected_slots"] == []
    assert expire["cleanup_verified"] is True

    empty = run_scenario("empty")
    assert empty["ok"] is True
    assert empty["final_status"] == "DONE"
    assert empty["selected_slots"] == []
    assert empty["cleanup_verified"] is True


@pytest.mark.skipif(not _has_real_langgraph(), reason="Requires candidate venv with w28 optional extra")
def test_tracing_pollution_produces_zero_outbound_and_zero_sentinels() -> None:
    """W28-03-03 & W28-03-04: poisoned tracing env makes zero DNS/socket calls and leaks no sentinels."""
    script = r"""
import json, os, socket, sys

attempts = []
orig_getaddrinfo = socket.getaddrinfo
orig_create_conn = socket.create_connection

def blocked_getaddrinfo(*args, **kwargs):
    attempts.append(("dns", str(args[0] if args else "")))
    raise OSError("network_blocked_dns")

def blocked_create_conn(*args, **kwargs):
    attempts.append(("connect", str(args[0] if args else "")))
    raise OSError("network_blocked_connect")

socket.getaddrinfo = blocked_getaddrinfo
socket.create_connection = blocked_create_conn

from app.agent.probe import run_scenario
results = [run_scenario(s) for s in ("accept", "reject", "expire", "empty", "sentinel_audit")]
print(json.dumps({
    "all_ok": all(r["ok"] for r in results),
    "outbound_attempts": attempts,
    "tracing_after": os.environ.get("LANGSMITH_TRACING"),
    "langchain_tracing_v2_after": os.environ.get("LANGCHAIN_TRACING_V2"),
    "api_key_after": os.environ.get("LANGSMITH_API_KEY"),
    "sentinel_hits": next(r["sentinel_hits"] for r in results if r["scenario"] == "sentinel_audit"),
}))
"""
    env = os.environ.copy()
    env.update(
        {
            "LANGSMITH_TRACING": "true",
            "LANGCHAIN_TRACING_V2": "true",
            "LANGCHAIN_TRACING": "true",
            "LANGSMITH_ENDPOINT": "http://127.0.0.1:9",
            "LANGCHAIN_ENDPOINT": "http://127.0.0.1:9",
            "LANGSMITH_API_KEY": "fake_key_should_be_cleared",
            "LANGCHAIN_API_KEY": "fake_key_should_be_cleared",
        }
    )
    proc = subprocess.run(
        [sys.executable, "-c", script],
        cwd=str(BACKEND_DIR),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    data = json.loads(proc.stdout.strip().splitlines()[-1])
    assert data["all_ok"] is True
    assert data["outbound_attempts"] == [], data["outbound_attempts"]
    assert data["tracing_after"] == "false"
    assert data["langchain_tracing_v2_after"] == "false"
    assert data["api_key_after"] is None
    assert data["sentinel_hits"] == 0
    # Keep import used for static checks
    assert callable(socket.getaddrinfo)
