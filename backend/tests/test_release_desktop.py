"""Exercise the installed launch protocol with temporary profiles and no device access."""

import io
import secrets
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import entry_packaged
from app import release_desktop
from app.core.config import RuntimeConfig
from app.main import create_app
from app.storage import release_memory
from app.storage.database import Database


@pytest.fixture
def profile(tmp_path, monkeypatch):
    directory = tmp_path / "Roaming" / "Meeting Copilot" / "data"
    monkeypatch.setenv("APPDATA", str(directory.parent.parent))
    monkeypatch.setenv("MC_DATA_DIR", str(directory))
    monkeypatch.setenv("MC_AUTH_TOKEN", secrets.token_hex(32))
    monkeypatch.setenv("MC_RUNTIME_PROFILE", "production")
    monkeypatch.setenv("MC_PORT", "0")
    monkeypatch.setenv("MC_LOG_FILE_ENABLED", "0")
    return RuntimeConfig.from_env()


def grant(capability):
    return io.BytesIO(f"J4/1 {capability}\n".encode())


@pytest.mark.parametrize("args", [
    ["--j4-official"], ["--j4-rollback"], ["--j4-official", "--j4-rollback"],
    ["--j4-official", "--db", "other"], ["--j4-candidate"],
])
def test_no_grant_no_creation(args, profile):
    for frame in (b"", b"J4/1 " + b"a" * 64 + b"\nextra", b"J4/1 abc\n"):
        assert release_desktop.dispatch(args, io.BytesIO(frame)) == 2
    assert not profile.db_path.exists()


@pytest.mark.parametrize(("key", "value"), [
    ("MC_PORT", "8320"), ("MC_AUTH_TOKEN", "short"),
    ("MC_RUNTIME_PROFILE", "development"), ("MC_DATA_DIR", "other"),
])
def test_invalid_environment_does_not_upgrade(profile, key, value, monkeypatch):
    Database(profile.db_path).initialize()
    monkeypatch.setenv(key, value)
    assert release_desktop.dispatch(["--j4-official"], grant(secrets.token_hex(32))) == 2
    assert not release_memory.ready(profile.db_path)


@pytest.mark.parametrize("fresh", [True, False])
def test_desktop_opt_in_then_restart_and_rollback(profile, monkeypatch, fresh):
    if not fresh:
        ordinary = create_app(profile)
        assert not ordinary.state.database.decision_memory
    cap = secrets.token_hex(32)
    calls = []

    def stub_server(config, *, desktop_grant):
        assert config == profile and desktop_grant == cap
        calls.append(create_app(config, official=True, capability=desktop_grant))

    monkeypatch.setattr(release_desktop, "run_server", stub_server)
    assert release_desktop.dispatch(["--j4-official"], grant(cap)) == 0
    assert release_memory.ready(profile.db_path)
    assert calls[0].state.database.sign_sources
    route = "/api/v1/decision-memory/list"
    token = {"X-MC-Token": profile.auth_token}
    auth = {**token, "X-MC-J4-Capability": cap}
    cleanup = {"selection": {"mode": "cleanup", "cleanup_id": secrets.token_hex(16)}, "view": "cleanup"}
    with TestClient(calls[0]) as client:
        assert client.post(route, headers=token, json=cleanup).status_code == 403
        assert client.post(route, headers={**auth, "Origin": "null"}, json=cleanup).status_code == 403
        assert client.post(route, headers=auth, json=cleanup).json()["items"] == []
    # Already upgraded v9 without consent stays protected but loses the private routes.
    dormant = create_app(profile)
    assert dormant.state.database.decision_memory and not dormant.state.database.sign_sources
    with TestClient(dormant) as client:
        assert client.post(route, headers=auth, json=cleanup).status_code == 404
    assert release_desktop.dispatch(["--j4-official"], grant(cap)) == 0
    assert len(calls) == 2
    assert release_desktop.dispatch(["--j4-rollback"], io.BytesIO()) == 2
    assert release_memory.ready(profile.db_path)
    assert release_desktop.dispatch(["--j4-rollback"], grant(secrets.token_hex(32))) == 0
    assert not release_memory.ready(profile.db_path)
    Database(profile.db_path).initialize()


def test_packaged_review_requires_exact_opt_in(monkeypatch):
    import app.review_mcp

    calls = []
    monkeypatch.setattr(app.review_mcp, "main", lambda argv: calls.append(argv) or 0)
    for extra, expected in [([], 0), (["--db", str(Path("other.db"))], 2)]:
        monkeypatch.setattr(sys, "argv", ["backend", "--mcp", "--enable-review", *extra])
        with pytest.raises(SystemExit) as err:
            entry_packaged.main()
        assert err.value.code == expected
    assert calls == [["--enable-review"]]


def test_isolated_candidate_keeps_its_own_entry(monkeypatch):
    import app.main

    calls = []
    monkeypatch.setattr(app.main, "main", lambda: calls.append(sys.argv[1:]))
    monkeypatch.setattr(sys, "argv", ["backend", "--j4-candidate"])
    entry_packaged.main()
    assert calls == [["--j4-candidate"]]


def test_default_restart_validates_each_initialization_once_and_rejects_damage(profile, monkeypatch):
    from app.storage import decision_memory_schema as schema
    from contextlib import closing

    Database(profile.db_path).initialize()
    release_memory.upgrade(profile.db_path)
    checks = []
    original = schema._verify

    def checked(c, version, **kwargs):
        assert c.in_transaction
        checks.append(version)
        return original(c, version, **kwargs)

    monkeypatch.setattr(schema, "_verify", checked)
    with TestClient(create_app(profile)) as client:
        assert client.get("/api/v1/health").status_code == 200
    assert checks == [9, 9]
    with closing(schema._open(profile.db_path, "rw")) as c:
        c.execute("DROP TABLE dm_receipts")
        c.execute("DELETE FROM schema_migrations WHERE version = 9")
    with pytest.raises(RuntimeError):
        create_app(profile)
    with closing(schema._open(profile.db_path, "ro")) as c:
        assert c.execute("SELECT max(version) FROM schema_migrations").fetchone()[0] == 8
        assert not c.execute("SELECT 1 FROM sqlite_schema WHERE name='dm_receipts'").fetchone()
