"""M18-BE-001 unit tests: daily log rotation, retention/size pruning, and error buffer.

Covers AC-1 (`backend-YYYY-MM-DD.log` daily rotation, 7-day retention, 50 MB cap,
`MC_LOG_FILE_ENABLED=false` writes nothing) and the redaction guarantees reused by the
diagnostics bundle (AC-2).
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Iterator

import pytest

from app.core.config import ConfigError, RuntimeConfig
from app.core.logging import (
    LOG_MAX_TOTAL_BYTES,
    LOG_RETENTION_DAYS,
    DailyRotatingFileHandler,
    RecentErrorBufferHandler,
    SecretRedactingFilter,
    configure_logging,
    is_daily_log_file_name,
    prune_log_files,
)
from app.core.secrets import InMemorySecretStore

_NAMED_LOGGERS = ("uvicorn", "uvicorn.error", "uvicorn.access", "fastapi", "httpx")


@pytest.fixture()
def restore_logging() -> Iterator[None]:
    """Restore root / named logger state after tests that call `configure_logging`."""
    root = logging.getLogger()
    saved_root = (root.handlers[:], root.level)
    saved_named = {
        name: (
            logging.getLogger(name).handlers[:],
            logging.getLogger(name).level,
            logging.getLogger(name).propagate,
        )
        for name in _NAMED_LOGGERS
    }
    yield
    for handler in root.handlers:
        if isinstance(handler, DailyRotatingFileHandler):
            handler.close()
    root.handlers[:] = saved_root[0]
    root.setLevel(saved_root[1])
    for name, (handlers, level, propagate) in saved_named.items():
        target = logging.getLogger(name)
        target.handlers[:] = handlers
        target.setLevel(level)
        target.propagate = propagate


def _standalone_logger(name: str, handler: logging.Handler) -> logging.Logger:
    logger = logging.getLogger(name)
    logger.handlers.clear()
    logger.propagate = False
    logger.setLevel(logging.DEBUG)
    logger.addHandler(handler)
    return logger


def _seed_log(log_dir: Path, day: date, size: int, *, prefix: str = "backend") -> Path:
    log_dir.mkdir(parents=True, exist_ok=True)
    path = log_dir / f"{prefix}-{day.isoformat()}.log"
    path.write_bytes(b"x" * size)
    return path


# ---------------------------------------------------------------------------
# RuntimeConfig switch
# ---------------------------------------------------------------------------


def test_config_log_file_enabled_defaults_to_true_and_reads_env(tmp_path: Path) -> None:
    base = {
        "MC_HOST": "127.0.0.1",
        "MC_PORT": "0",
        "MC_AUTH_TOKEN": "a" * 40,
        "MC_DATA_DIR": str(tmp_path / "data"),
    }
    assert RuntimeConfig.from_env(base).log_file_enabled is True
    assert RuntimeConfig.from_env({**base, "MC_LOG_FILE_ENABLED": "false"}).log_file_enabled is False
    assert RuntimeConfig.from_env({**base, "MC_LOG_FILE_ENABLED": "TRUE"}).log_file_enabled is True
    assert RuntimeConfig.from_env({**base, "MC_LOG_FILE_ENABLED": ""}).log_file_enabled is True
    assert RuntimeConfig.from_env(base).logs_dir == tmp_path / "data" / "logs"

    with pytest.raises(ConfigError):
        RuntimeConfig.from_env({**base, "MC_LOG_FILE_ENABLED": "maybe"})

    with pytest.raises(ConfigError):
        RuntimeConfig(
            host="127.0.0.1",
            port=0,
            auth_token="a" * 40,
            data_dir=tmp_path / "data",
            log_file_enabled="yes",  # type: ignore[arg-type]
        )


# ---------------------------------------------------------------------------
# Retention & size pruning
# ---------------------------------------------------------------------------


def test_prune_log_files_removes_files_older_than_retention_window(tmp_path: Path) -> None:
    today = date(2026, 12, 14)
    for offset in range(0, 10):  # today .. today-9
        _seed_log(tmp_path, today - timedelta(days=offset), 10)

    deleted = prune_log_files(tmp_path, today=today)

    assert sorted(p.name for p in deleted) == sorted(
        f"backend-{(today - timedelta(days=offset)).isoformat()}.log" for offset in (7, 8, 9)
    )
    assert sorted(p.name for p in tmp_path.iterdir()) == sorted(
        f"backend-{(today - timedelta(days=offset)).isoformat()}.log" for offset in range(0, 7)
    )


def test_prune_log_files_deletes_oldest_until_total_within_budget(tmp_path: Path) -> None:
    today = date(2026, 12, 14)
    for offset in range(0, 5):  # 5 × 400 = 2000 bytes
        _seed_log(tmp_path, today - timedelta(days=offset), 400)

    deleted = prune_log_files(tmp_path, max_total_bytes=1000, retention_days=30, today=today)

    assert [p.name for p in deleted] == [
        f"backend-{(today - timedelta(days=offset)).isoformat()}.log" for offset in (4, 3, 2)
    ]
    remaining = sorted(p.name for p in tmp_path.iterdir())
    assert remaining == [
        f"backend-{(today - timedelta(days=offset)).isoformat()}.log" for offset in (1, 0)
    ]
    assert sum(p.stat().st_size for p in tmp_path.iterdir()) == 800


def test_prune_log_files_never_deletes_active_file_or_foreign_files(tmp_path: Path) -> None:
    today = date(2026, 12, 14)
    active = _seed_log(tmp_path, today, 500)
    expired = _seed_log(tmp_path, date(2020, 1, 1), 10)
    foreign = {
        "main-2020-01-01.log": "electron main log",
        "backend-not-a-date.log": "malformed",
        "backend-2026-12-13.log.bak": "backup",
        "notes.txt": "free text",
    }
    for name, content in foreign.items():
        (tmp_path / name).write_text(content, encoding="utf-8")
    (tmp_path / "backend-2026-12-10.log").mkdir()  # directory with a log-like name

    deleted = prune_log_files(tmp_path, max_total_bytes=100, today=today)

    assert deleted == [expired]
    assert active.exists()
    for name in foreign:
        assert (tmp_path / name).exists()
    assert (tmp_path / "backend-2026-12-10.log").is_dir()


def test_default_retention_and_budget_match_contract() -> None:
    assert LOG_RETENTION_DAYS == 7
    assert LOG_MAX_TOTAL_BYTES == 50 * 1024 * 1024
    assert is_daily_log_file_name("backend-2026-12-14.log")
    assert not is_daily_log_file_name("backend-2026-13-40.log")
    assert not is_daily_log_file_name("main-2026-12-14.log")
    assert not is_daily_log_file_name("../backend-2026-12-14.log")


# ---------------------------------------------------------------------------
# DailyRotatingFileHandler
# ---------------------------------------------------------------------------


def test_daily_rotating_handler_writes_one_file_per_day(tmp_path: Path) -> None:
    clock = {"now": datetime(2026, 12, 14, 23, 59, 58)}
    handler = DailyRotatingFileHandler(tmp_path / "logs", now_fn=lambda: clock["now"])
    handler.setFormatter(logging.Formatter("%(message)s"))
    logger = _standalone_logger("mc.test.rotate", handler)

    logger.info("before midnight")
    clock["now"] = datetime(2026, 12, 15, 0, 0, 1)
    logger.info("after midnight")
    handler.close()

    day_one = tmp_path / "logs" / "backend-2026-12-14.log"
    day_two = tmp_path / "logs" / "backend-2026-12-15.log"
    assert "before midnight" in day_one.read_text(encoding="utf-8")
    assert "after midnight" not in day_one.read_text(encoding="utf-8")
    assert "after midnight" in day_two.read_text(encoding="utf-8")
    assert sorted(p.name for p in (tmp_path / "logs").iterdir()) == [
        "backend-2026-12-14.log",
        "backend-2026-12-15.log",
    ]


def test_daily_rotating_handler_prunes_expired_and_over_budget_files_on_rotation(
    tmp_path: Path,
) -> None:
    log_dir = tmp_path / "logs"
    expired = _seed_log(log_dir, date(2026, 12, 1), 150)
    older = _seed_log(log_dir, date(2026, 12, 12), 150)
    recent = _seed_log(log_dir, date(2026, 12, 13), 150)

    handler = DailyRotatingFileHandler(
        log_dir,
        max_total_bytes=200,
        now_fn=lambda: datetime(2026, 12, 14, 9, 0, 0),
    )
    handler.setFormatter(logging.Formatter("%(message)s"))
    logger = _standalone_logger("mc.test.prune", handler)
    logger.info("hello")
    handler.close()

    assert not expired.exists()
    assert not older.exists()
    assert recent.exists()
    assert (log_dir / "backend-2026-12-14.log").exists()
    assert sum(p.stat().st_size for p in log_dir.iterdir()) <= 200


def test_daily_rotating_handler_redacts_secrets_through_filter(tmp_path: Path) -> None:
    store = InMemorySecretStore()
    store.sync(
        update_asr=True,
        asr_secret_id="AKID_SENSITIVE_123456",
        asr_secret_key="TENCENT_SECRET_KEY_999999",
        update_llm_keys=True,
        llm_keys={"p1": "sk-proj-supersecretkeyvalue123456"},
        update_embedding_key=True,
        embedding_api_key="embed-raw-secret-abcdefg",
        update_proxy_password=True,
        proxy_password="proxy-pass-raw-777",
    )
    handler = DailyRotatingFileHandler(
        tmp_path / "logs", now_fn=lambda: datetime(2026, 12, 14, 9, 0, 0)
    )
    handler.setFormatter(logging.Formatter("%(levelname)s %(message)s"))
    handler.addFilter(SecretRedactingFilter(secret_values_provider=store.iter_secret_values))
    logger = _standalone_logger("mc.test.redact", handler)

    logger.warning(
        "probe api_key=%s secret_key=%s Authorization: Bearer bearer_xyz999 "
        "url=ws://127.0.0.1:9000/ws/events?token=query_tok_777 raw=%s %s",
        "sk-proj-supersecretkeyvalue123456",
        "TENCENT_SECRET_KEY_999999",
        "embed-raw-secret-abcdefg",
        "proxy-pass-raw-777",
    )
    try:
        raise RuntimeError("boom sk-secret-999999 ?token=tok-xyz")
    except RuntimeError:
        logger.exception("failed with traceback")
    handler.close()

    content = (tmp_path / "logs" / "backend-2026-12-14.log").read_text(encoding="utf-8")
    for leaked in (
        "sk-proj-supersecretkeyvalue123456",
        "TENCENT_SECRET_KEY_999999",
        "AKID_SENSITIVE_123456",
        "embed-raw-secret-abcdefg",
        "proxy-pass-raw-777",
        "bearer_xyz999",
        "query_tok_777",
        "sk-secret-999999",
        "tok-xyz",
    ):
        assert leaked not in content
    assert "***" in content
    assert "RuntimeError" in content


def test_daily_rotating_handler_creates_no_directory_before_first_record(tmp_path: Path) -> None:
    handler = DailyRotatingFileHandler(tmp_path / "logs")
    assert not (tmp_path / "logs").exists()
    _standalone_logger("mc.test.lazy", handler).info("first record")
    handler.close()
    assert (tmp_path / "logs" / f"backend-{datetime.now().date().isoformat()}.log").exists()


def test_daily_rotating_handler_survives_unwritable_log_dir(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    blocker = tmp_path / "logs"
    blocker.write_text("not a directory", encoding="utf-8")
    handler = DailyRotatingFileHandler(blocker)
    handler.setFormatter(logging.Formatter("%(message)s"))
    logger = _standalone_logger("mc.test.unwritable", handler)

    for index in range(5):
        logger.error("record %d", index)  # must never raise
    handler.close()

    stderr = capsys.readouterr().err
    assert stderr.count("Logging error") == 1  # only the first failure of the streak is reported


# ---------------------------------------------------------------------------
# configure_logging wiring
# ---------------------------------------------------------------------------


def test_configure_logging_file_disabled_writes_nothing_and_keeps_stderr(
    tmp_path: Path,
    restore_logging: None,
    capsys: pytest.CaptureFixture[str],
) -> None:
    log_dir = tmp_path / "logs"
    configure_logging(level="INFO", file_enabled=False, log_dir=log_dir)

    logging.getLogger("mc.test.stderr").info("hello stderr only")

    assert "hello stderr only" in capsys.readouterr().err
    assert not log_dir.exists()
    root = logging.getLogger()
    assert not any(isinstance(h, DailyRotatingFileHandler) for h in root.handlers)
    assert any(type(h) is logging.StreamHandler for h in root.handlers)


def test_configure_logging_file_enabled_writes_redacted_file_and_keeps_stderr(
    tmp_path: Path,
    restore_logging: None,
    capsys: pytest.CaptureFixture[str],
) -> None:
    log_dir = tmp_path / "logs"
    configure_logging(
        level="INFO",
        secret_filter=SecretRedactingFilter(secret_values_provider=lambda: ["runtime-secret-abc"]),
        file_enabled=True,
        log_dir=log_dir,
    )

    logging.getLogger("mc.test.file").warning("stored api_key=sk-proj-abcdefgh12345 raw=%s", "runtime-secret-abc")

    assert "stored" in capsys.readouterr().err
    content = (log_dir / f"backend-{datetime.now().date().isoformat()}.log").read_text(encoding="utf-8")
    assert "stored" in content
    assert "sk-proj-abcdefgh12345" not in content
    assert "runtime-secret-abc" not in content
    assert "***" in content


def test_configure_logging_keeps_extra_handlers(tmp_path: Path, restore_logging: None) -> None:
    buffer = RecentErrorBufferHandler()
    configure_logging(level="INFO", file_enabled=False, log_dir=tmp_path / "logs", extra_handlers=[buffer])

    logging.getLogger("mc.test.extra").error("boom %d", 7)

    entries = buffer.snapshot()
    assert entries[-1]["logger"] == "mc.test.extra"
    assert entries[-1]["message"] == "boom 7"
    assert entries[-1]["level"] == "ERROR"


def test_run_server_wires_file_logging_switch(
    tmp_path: Path,
    restore_logging: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import app.main as main_module

    captured: dict[str, Any] = {}

    class _FakeUvicornConfig:
        def __init__(self, **kwargs: Any) -> None:
            captured["uvicorn"] = kwargs

    class _FakeServer:
        def __init__(self, config: object, *, on_ready: Callable[..., None]) -> None:
            captured["server"] = config

        def run(self) -> None:
            captured["ran"] = True

    monkeypatch.setattr(main_module.uvicorn, "Config", _FakeUvicornConfig)
    monkeypatch.setattr(main_module, "_ReadySignalingServer", _FakeServer)

    disabled = RuntimeConfig(
        host="127.0.0.1",
        port=0,
        auth_token="x" * 40,
        data_dir=tmp_path / "disabled",
        log_file_enabled=False,
    )
    main_module.run_server(disabled)
    root = logging.getLogger()
    assert captured["ran"] is True
    assert not any(isinstance(h, DailyRotatingFileHandler) for h in root.handlers)
    assert not disabled.logs_dir.exists()
    assert any(type(h) is logging.StreamHandler for h in root.handlers)

    enabled = RuntimeConfig(
        host="127.0.0.1",
        port=0,
        auth_token="y" * 40,
        data_dir=tmp_path / "enabled",
        log_file_enabled=True,
    )
    main_module.run_server(enabled)
    file_handlers = [h for h in root.handlers if isinstance(h, DailyRotatingFileHandler)]
    assert len(file_handlers) == 1
    assert file_handlers[0].log_dir == enabled.logs_dir
    logging.getLogger("mc.test.run_server").info("to file")
    assert (enabled.logs_dir / f"backend-{datetime.now().date().isoformat()}.log").exists()


# ---------------------------------------------------------------------------
# RecentErrorBufferHandler
# ---------------------------------------------------------------------------


def test_recent_error_buffer_keeps_redacted_warnings_and_errors_only() -> None:
    store = InMemorySecretStore()
    store.sync(update_embedding_key=True, embedding_api_key="embed-secret-value-123")
    buffer = RecentErrorBufferHandler(maxlen=3)
    buffer.addFilter(SecretRedactingFilter(secret_values_provider=store.iter_secret_values))
    logger = _standalone_logger("mc.test.buffer", buffer)

    logger.info("info noise")
    logger.warning("warn api_key=sk-proj-abcdefgh12345")
    logger.error("error raw=%s", "embed-secret-value-123")
    logger.error("latest error")

    entries = buffer.snapshot()
    assert [entry["level"] for entry in entries] == ["WARNING", "ERROR", "ERROR"]
    assert entries[0]["logger"] == "mc.test.buffer"
    assert "sk-proj-abcdefgh12345" not in entries[0]["message"]
    assert "embed-secret-value-123" not in entries[1]["message"]
    assert entries[2]["message"] == "latest error"
    assert [entry["message"] for entry in buffer.snapshot(limit=1)] == ["latest error"]
    assert all(entry["ts"] for entry in entries)

    buffer.clear()
    assert buffer.snapshot() == []
