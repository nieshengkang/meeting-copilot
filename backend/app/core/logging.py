"""Logging setup and automatic secret redaction filter."""

from __future__ import annotations

import logging
import re
import sys
import traceback
from collections.abc import Callable, Iterable
from typing import Any

REDACTED = "***"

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


def configure_logging(
    level: str = "INFO",
    secret_filter: SecretRedactingFilter | None = None,
) -> SecretRedactingFilter:
    """Configure application logging to stderr with mandatory secret redaction."""
    active_filter = secret_filter or SecretRedactingFilter()
    numeric_level = getattr(logging, level.upper(), logging.INFO)

    handler = logging.StreamHandler(sys.stderr)
    handler.setLevel(numeric_level)
    handler.setFormatter(
        logging.Formatter(
            fmt="%(asctime)s %(levelname)s [%(name)s] %(message)s",
            datefmt="%Y-%m-%dT%H:%M:%S",
        )
    )
    handler.addFilter(active_filter)

    root_logger = logging.getLogger()
    root_logger.setLevel(numeric_level)
    root_logger.handlers.clear()
    root_logger.addHandler(handler)

    for logger_name in ("uvicorn", "uvicorn.error", "uvicorn.access", "fastapi", "httpx"):
        target = logging.getLogger(logger_name)
        target.handlers.clear()
        target.propagate = True
        target.setLevel(numeric_level)

    return active_filter
