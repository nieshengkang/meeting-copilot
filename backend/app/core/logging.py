"""Logging setup, daily file rotation, and automatic secret redaction filter."""

from __future__ import annotations

import logging
import re
import sys
import traceback
from collections import deque
from collections.abc import Callable, Iterable
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

REDACTED = "***"

# Daily file logging (CCR-014): `<MC_DATA_DIR>/logs/backend-YYYY-MM-DD.log`
LOG_FILE_PREFIX = "backend"
# Electron main-process logs live in the same directory with their own prefix (CCR-014).
ELECTRON_LOG_FILE_PREFIX = "electron"
LOG_FILE_PREFIXES: tuple[str, ...] = (LOG_FILE_PREFIX, ELECTRON_LOG_FILE_PREFIX)
LOG_RETENTION_DAYS = 7
LOG_MAX_TOTAL_BYTES = 50 * 1024 * 1024
# Re-run size pruning after this many bytes were written to the active file.
_PRUNE_CHECK_INTERVAL_BYTES = 1 * 1024 * 1024

# Patterns covering JSON fields, key=value pairs, HTTP headers, query tokens, and Bearer/sk- keys
_SECRET_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    # JSON style: "api_key": "value" / 'secret_key': 'value'
    (
        re.compile(
            r"""(["']?(?:api_key|secret_id|secret_key|embedding_api_key|proxy_password|mc_auth_token|auth_token|x-mc-token|password|access_token)["']?\s*[:=]\s*["'])([^"'\r\n]+)(["'])""",
            re.IGNORECASE,
        ),
        rf"\1{REDACTED}\3",
    ),
    # Unquoted key=value or header: value
    (
        re.compile(
            r"""(\b(?:api_key|secret_id|secret_key|embedding_api_key|proxy_password|mc_auth_token|auth_token|x-mc-token|password|access_token)\s*[:=]\s*)([^\s,;'"&}\]]+)""",
            re.IGNORECASE,
        ),
        rf"\1{REDACTED}",
    ),
    # Query string ?token=... or &token=...
    (
        re.compile(r"""([?&]token=)([^&\s]+)""", re.IGNORECASE),
        rf"\1{REDACTED}",
    ),
    # Authorization: Bearer <token>
    (
        re.compile(r"""(\bBearer\s+)([^\s,;'"}\]]+)""", re.IGNORECASE),
        rf"\1{REDACTED}",
    ),
    # OpenAI-style secret keys (sk-...)
    (
        re.compile(r"""\bsk-[A-Za-z0-9_\-]{8,}\b"""),
        REDACTED,
    ),
    # Wave 22 (REV-H-04 / NEW-L-02): strip complete query strings from action-items routes
    # across all HTTP status codes and all three logging sinks (covers optional trailing slash,
    # subpaths such as /export and /{item_id}, and /meetings/{id}/action-items*).
    (
        re.compile(
            r"""(/api/v1/(?:action-items|meetings/[^\s/"'?#]+/action-items)(?:/[^\s?"'#]*)?)\?[^\s"'#]+"""
        ),
        r"\1",
    ),
)


def redact_text(text: str, runtime_secrets: Iterable[str] = ()) -> str:
    """Redact known secret patterns and explicit runtime secret values from a string."""
    result = text
    # Scrub longest runtime secret values first to prevent partial leaks
    unique_secrets = sorted(
        {s for s in runtime_secrets if isinstance(s, str) and len(s) >= 4},
        key=len,
        reverse=True,
    )
    for secret_val in unique_secrets:
        if secret_val in result:
            result = result.replace(secret_val, REDACTED)

    for pattern, replacement in _SECRET_PATTERNS:
        result = pattern.sub(replacement, result)

    return result


class SecretRedactingFilter(logging.Filter):
    """Logging filter that redacts secrets from log messages, args, and tracebacks."""

    def __init__(
        self,
        secret_values_provider: Callable[[], Iterable[str]] | None = None,
    ) -> None:
        super().__init__()
        self._secret_values_provider = secret_values_provider

    def _current_secrets(self) -> list[str]:
        if self._secret_values_provider is None:
            return []
        try:
            return [s for s in self._secret_values_provider() if isinstance(s, str) and s]
        except Exception:
            return []

    def redact_value(self, value: Any, secrets: list[str]) -> Any:
        if isinstance(value, str):
            return redact_text(value, secrets)
        if isinstance(value, dict):
            return {k: self.redact_value(v, secrets) for k, v in value.items()}
        if isinstance(value, tuple):
            return tuple(self.redact_value(v, secrets) for v in value)
        if isinstance(value, list):
            return [self.redact_value(v, secrets) for v in value]
        return value

    def filter(self, record: logging.LogRecord) -> bool:
        secrets = self._current_secrets()
        try:
            # Render the full formatted message first, then redact it so even `%s` with a
            # secret argument or combined `key=%s` gets caught reliably.
            rendered = record.getMessage()
            record.msg = redact_text(rendered, secrets)
            record.args = None
        except Exception:
            record.msg = redact_text(str(record.msg), secrets)
            if record.args is not None:
                record.args = self.redact_value(record.args, secrets)

        if (
            isinstance(record.exc_info, tuple)
            and len(record.exc_info) == 3
            and record.exc_info[0] is not None
        ):
            formatted_exc = "".join(traceback.format_exception(*record.exc_info))
            record.exc_text = redact_text(formatted_exc, secrets).rstrip("\n")
            record.exc_info = None
        elif record.exc_text:
            record.exc_text = redact_text(record.exc_text, secrets)

        if record.stack_info:
            record.stack_info = redact_text(record.stack_info, secrets)

        return True


# ---------------------------------------------------------------------------
# Daily rotating file logging (CCR-014)
# ---------------------------------------------------------------------------


def _log_file_pattern(prefix: str) -> re.Pattern[str]:
    return re.compile(rf"^{re.escape(prefix)}-(\d{{4}}-\d{{2}}-\d{{2}})\.log$")


def is_daily_log_file_name(name: str, *, prefix: str = LOG_FILE_PREFIX) -> bool:
    """Return True when `name` is a `<prefix>-YYYY-MM-DD.log` daily log file name."""
    match = _log_file_pattern(prefix).match(name)
    if match is None:
        return False
    try:
        date.fromisoformat(match.group(1))
    except ValueError:
        return False
    return True


def is_known_daily_log_file_name(name: str) -> bool:
    """Return True for daily logs written by the backend or the Electron main process."""
    return any(is_daily_log_file_name(name, prefix=prefix) for prefix in LOG_FILE_PREFIXES)


def iter_dated_log_files(
    log_dir: str | Path,
    *,
    prefix: str = LOG_FILE_PREFIX,
) -> list[tuple[date, Path]]:
    """Return `(day, path)` for every `<prefix>-YYYY-MM-DD.log` file, oldest first."""
    pattern = _log_file_pattern(prefix)
    try:
        entries = list(Path(log_dir).iterdir())
    except OSError:
        return []
    found: list[tuple[date, Path]] = []
    for path in entries:
        match = pattern.match(path.name)
        if match is None or not path.is_file():
            continue
        try:
            day = date.fromisoformat(match.group(1))
        except ValueError:
            continue
        found.append((day, path))
    found.sort(key=lambda item: (item[0], item[1].name))
    return found


def _unlink_quietly(path: Path) -> bool:
    try:
        path.unlink()
    except OSError:
        return False
    return True


def prune_log_files(
    log_dir: str | Path,
    *,
    prefix: str = LOG_FILE_PREFIX,
    retention_days: int = LOG_RETENTION_DAYS,
    max_total_bytes: int = LOG_MAX_TOTAL_BYTES,
    today: date | None = None,
) -> list[Path]:
    """Delete expired and over-budget daily log files; return the deleted paths.

    - Files older than `retention_days` (counting `today`) are always deleted.
    - While the remaining total exceeds `max_total_bytes`, the oldest files are deleted.
    - The file for `today` is never deleted: it is the active log.
    - Files that do not match `<prefix>-YYYY-MM-DD.log` are never touched.
    """
    current_day = today or datetime.now().date()
    keep_from = current_day - timedelta(days=max(1, retention_days) - 1)

    deleted: list[Path] = []
    kept: list[tuple[date, Path, int]] = []
    for day, path in iter_dated_log_files(log_dir, prefix=prefix):
        if day < keep_from:
            if _unlink_quietly(path):
                deleted.append(path)
            continue
        try:
            size = path.stat().st_size
        except OSError:
            size = 0
        kept.append((day, path, size))

    total = sum(size for _, _, size in kept)
    for day, path, size in kept:
        if total <= max_total_bytes:
            break
        if day == current_day:
            continue
        if _unlink_quietly(path):
            deleted.append(path)
            total -= size
    return deleted


class DailyRotatingFileHandler(logging.Handler):
    """Append-only handler writing `<prefix>-YYYY-MM-DD.log` and rotating at local midnight.

    Expired and over-budget files are pruned on every rotation and after every
    `_PRUNE_CHECK_INTERVAL_BYTES` written. The file is opened lazily on the first record,
    so a process that logs nothing never creates the log directory.
    """

    terminator = "\n"

    def __init__(
        self,
        log_dir: str | Path,
        *,
        prefix: str = LOG_FILE_PREFIX,
        retention_days: int = LOG_RETENTION_DAYS,
        max_total_bytes: int = LOG_MAX_TOTAL_BYTES,
        encoding: str = "utf-8",
        now_fn: Callable[[], datetime] | None = None,
    ) -> None:
        super().__init__()
        self.log_dir = Path(log_dir)
        self.prefix = prefix
        self.retention_days = retention_days
        self.max_total_bytes = max_total_bytes
        self.encoding = encoding
        self._now_fn = now_fn or datetime.now
        self._stream: Any = None
        self._stream_day: date | None = None
        self._bytes_since_prune = 0
        self._consecutive_failures = 0

    def path_for_day(self, day: date) -> Path:
        return self.log_dir / f"{self.prefix}-{day.isoformat()}.log"

    def _close_stream(self) -> None:
        stream = self._stream
        self._stream = None
        self._stream_day = None
        if stream is not None:
            try:
                stream.close()
            except OSError:
                pass

    def _prune(self, day: date) -> None:
        try:
            prune_log_files(
                self.log_dir,
                prefix=self.prefix,
                retention_days=self.retention_days,
                max_total_bytes=self.max_total_bytes,
                today=day,
            )
        except OSError:
            pass

    def _rotate(self, day: date) -> None:
        self._close_stream()
        self.log_dir.mkdir(parents=True, exist_ok=True)
        self._stream = self.path_for_day(day).open(
            "a",
            encoding=self.encoding,
            errors="backslashreplace",
        )
        self._stream_day = day
        self._bytes_since_prune = 0
        self._prune(day)

    def emit(self, record: logging.LogRecord) -> None:
        try:
            day = self._now_fn().date()
            if self._stream is None or self._stream_day != day:
                self._rotate(day)
            message = self.format(record) + self.terminator
            self._stream.write(message)
            self._stream.flush()
            self._bytes_since_prune += len(
                message.encode(self.encoding, errors="backslashreplace")
            )
            self._consecutive_failures = 0
            if self._bytes_since_prune >= _PRUNE_CHECK_INTERVAL_BYTES:
                self._bytes_since_prune = 0
                self._prune(day)
        except Exception:
            # Never let logging break the app. Report only the first failure of a streak
            # so an unwritable disk does not flood stderr on every record.
            self._close_stream()
            self._consecutive_failures += 1
            if self._consecutive_failures == 1:
                self.handleError(record)

    def close(self) -> None:
        try:
            self._close_stream()
        finally:
            super().close()


class RecentErrorBufferHandler(logging.Handler):
    """In-memory ring buffer of the most recent WARNING+ records for diagnostics export.

    Attach a `SecretRedactingFilter` so buffered messages never hold secrets in memory.
    Nothing is written to disk by this handler.
    """

    def __init__(
        self,
        maxlen: int = 50,
        level: int = logging.WARNING,
        max_message_chars: int = 1000,
    ) -> None:
        super().__init__(level=level)
        self._entries: deque[dict[str, str]] = deque(maxlen=max(1, maxlen))
        self._max_message_chars = max(1, max_message_chars)
        self.setFormatter(logging.Formatter("%(message)s"))

    def emit(self, record: logging.LogRecord) -> None:
        try:
            message = self.format(record)
        except Exception:
            return
        entry = {
            "ts": datetime.fromtimestamp(record.created).astimezone().isoformat(timespec="seconds"),
            "level": record.levelname,
            "logger": record.name,
            "message": message[: self._max_message_chars],
        }
        with self.lock:
            self._entries.append(entry)

    def snapshot(self, limit: int | None = None) -> list[dict[str, str]]:
        """Return buffered entries oldest first (optionally only the last `limit`)."""
        with self.lock:
            entries = list(self._entries)
        if limit is not None and limit >= 0:
            entries = entries[-limit:]
        return entries

    def clear(self) -> None:
        with self.lock:
            self._entries.clear()


def attach_handler_to_root(handler: logging.Handler) -> None:
    """Attach `handler` to the root logger unless it is already attached."""
    root_logger = logging.getLogger()
    if handler not in root_logger.handlers:
        root_logger.addHandler(handler)


def _default_formatter() -> logging.Formatter:
    return logging.Formatter(
        fmt="%(asctime)s %(levelname)s [%(name)s] %(message)s",
        datefmt="%Y-%m-%dT%H:%M:%S",
    )


def configure_logging(
    level: str = "INFO",
    secret_filter: SecretRedactingFilter | None = None,
    *,
    file_enabled: bool = False,
    log_dir: str | Path | None = None,
    retention_days: int = LOG_RETENTION_DAYS,
    max_total_bytes: int = LOG_MAX_TOTAL_BYTES,
    extra_handlers: Iterable[logging.Handler] = (),
) -> SecretRedactingFilter:
    """Configure application logging to stderr (plus optional daily file) with redaction.

    `file_enabled` defaults to `False` so existing callers keep the stderr-only behavior;
    the server entrypoint passes `RuntimeConfig.log_file_enabled` explicitly.
    """
    active_filter = secret_filter or SecretRedactingFilter()
    numeric_level = getattr(logging, level.upper(), logging.INFO)

    handler = logging.StreamHandler(sys.stderr)
    handler.setLevel(numeric_level)
    handler.setFormatter(_default_formatter())
    handler.addFilter(active_filter)

    root_logger = logging.getLogger()
    root_logger.setLevel(numeric_level)
    root_logger.handlers.clear()
    root_logger.addHandler(handler)

    if file_enabled:
        if log_dir is None:
            sys.stderr.write("File logging requested without a log directory; stderr only\n")
            sys.stderr.flush()
        else:
            try:
                file_handler = DailyRotatingFileHandler(
                    log_dir,
                    retention_days=retention_days,
                    max_total_bytes=max_total_bytes,
                )
                file_handler.setLevel(numeric_level)
                file_handler.setFormatter(_default_formatter())
                file_handler.addFilter(active_filter)
                root_logger.addHandler(file_handler)
            except Exception as exc:  # logging must never prevent startup
                sys.stderr.write(f"File logging disabled ({type(exc).__name__}); stderr only\n")
                sys.stderr.flush()

    for extra in extra_handlers:
        attach_handler_to_root(extra)

    for logger_name in ("uvicorn", "uvicorn.error", "uvicorn.access", "fastapi", "httpx", "httpcore"):
        target = logging.getLogger(logger_name)
        target.handlers.clear()
        target.propagate = True
        # Transport INFO includes full request URLs. DEBUG can include headers.
        # Keep the application's structured error categories instead.
        target.setLevel(max(numeric_level, logging.WARNING)
                        if logger_name in {"httpx", "httpcore"} else numeric_level)

    return active_filter
