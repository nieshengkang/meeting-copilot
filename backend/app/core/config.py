"""Runtime configuration and startup security validation."""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

ALLOWED_HOST = "127.0.0.1"
VALID_LOG_LEVELS = frozenset({"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"})


class ConfigError(ValueError):
    """Raised when runtime configuration is missing or violates security rules."""


@dataclass(frozen=True)
class RuntimeConfig:
    """Validated runtime configuration for the local backend service."""

    host: str
    port: int
    auth_token: str
    data_dir: Path
    log_level: str = "INFO"

    def __post_init__(self) -> None:
        if self.host != ALLOWED_HOST:
            raise ConfigError(
                f"Refusing to start on non-loopback host {self.host!r}; "
                f"MC_HOST must be strictly {ALLOWED_HOST!r}"
            )
        if not isinstance(self.port, int) or isinstance(self.port, bool) or not (0 <= self.port <= 65535):
            raise ConfigError(f"MC_PORT must be an integer between 0 and 65535, got {self.port!r}")
        if not self.auth_token or not self.auth_token.strip():
            raise ConfigError("MC_AUTH_TOKEN must be set and non-empty")
        if not str(self.data_dir).strip():
            raise ConfigError("MC_DATA_DIR must be set and non-empty")
        normalized_level = self.log_level.upper()
        if normalized_level not in VALID_LOG_LEVELS:
            raise ConfigError(
                f"MC_LOG_LEVEL must be one of {sorted(VALID_LOG_LEVELS)}, got {self.log_level!r}"
            )

    def __repr__(self) -> str:
        return (
            f"RuntimeConfig(host={self.host!r}, port={self.port!r}, "
            f"auth_token='***', data_dir={self.data_dir!r}, log_level={self.log_level!r})"
        )

    @property
    def db_path(self) -> Path:
        return self.data_dir / "meeting_copilot.db"

    @property
    def kb_files_dir(self) -> Path:
        return self.data_dir / "kb_files"

    @property
    def lancedb_dir(self) -> Path:
        return self.data_dir / "lancedb"

    @classmethod
    def from_env(cls, environ: Mapping[str, str] | None = None) -> RuntimeConfig:
        env = os.environ if environ is None else environ

        raw_host = env["MC_HOST"].strip() if "MC_HOST" in env else ALLOWED_HOST
        if raw_host != ALLOWED_HOST:
            raise ConfigError(
                f"Refusing to start on non-loopback host {raw_host!r}; "
                f"MC_HOST must be strictly {ALLOWED_HOST!r}"
            )

        raw_port = env.get("MC_PORT", "0").strip()
        try:
            port = int(raw_port)
        except ValueError as exc:
            raise ConfigError(f"MC_PORT must be a valid integer, got {raw_port!r}") from exc

        auth_token = env.get("MC_AUTH_TOKEN", "").strip()
        if not auth_token:
            raise ConfigError("MC_AUTH_TOKEN is required and must be non-empty")

        raw_data_dir = env.get("MC_DATA_DIR", "").strip()
        if not raw_data_dir:
            raise ConfigError("MC_DATA_DIR is required and must be non-empty")

        log_level = env.get("MC_LOG_LEVEL", "INFO").strip().upper() or "INFO"

        return cls(
            host=raw_host,
            port=port,
            auth_token=auth_token,
            data_dir=Path(raw_data_dir),
            log_level=log_level,
        )
