"""Runtime configuration and startup security validation."""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Literal
from urllib.parse import urlparse

ALLOWED_HOST = "127.0.0.1"
VALID_LOG_LEVELS = frozenset({"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"})
RuntimeProfileLiteral = Literal["production", "development"]
SystemProxyStateLiteral = Literal["unavailable", "direct", "proxy"]
VALID_RUNTIME_PROFILES = frozenset({"production", "development"})
VALID_SYSTEM_PROXY_STATES = frozenset({"unavailable", "direct", "proxy"})
_TRUTHY_ENV_VALUES = frozenset({"1", "true", "yes", "on"})
_FALSY_ENV_VALUES = frozenset({"0", "false", "no", "off"})


class ConfigError(ValueError):
    """Raised when runtime configuration is missing or violates security rules."""


def _parse_optional_bool_env(raw: str | None, env_name: str) -> bool | None:
    if raw is None:
        return None
    cleaned = raw.strip().lower()
    if not cleaned:
        return None
    if cleaned in _TRUTHY_ENV_VALUES:
        return True
    if cleaned in _FALSY_ENV_VALUES:
        return False
    raise ConfigError(
        f"{env_name} must be a boolean ('true' or 'false'), got {raw!r}"
    )


@dataclass(frozen=True)
class RuntimeConfig:
    """Validated runtime configuration for the local backend service."""

    host: str
    port: int
    auth_token: str
    data_dir: Path
    log_level: str = "INFO"
    runtime_profile: RuntimeProfileLiteral = "development"
    real_audio_capture_override: bool | None = None
    system_proxy_state: SystemProxyStateLiteral = "unavailable"
    system_proxy_url: str | None = None
    log_file_enabled: bool = True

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
        if self.runtime_profile not in VALID_RUNTIME_PROFILES:
            raise ConfigError(
                f"MC_RUNTIME_PROFILE must be one of {sorted(VALID_RUNTIME_PROFILES)}, "
                f"got {self.runtime_profile!r}"
            )
        if self.real_audio_capture_override is not None and not isinstance(
            self.real_audio_capture_override, bool
        ):
            raise ConfigError("real_audio_capture_override must be bool or None")
        if not isinstance(self.log_file_enabled, bool):
            raise ConfigError("log_file_enabled must be bool")
        if self.system_proxy_state not in VALID_SYSTEM_PROXY_STATES:
            raise ConfigError(
                f"MC_SYSTEM_PROXY_STATE must be one of {sorted(VALID_SYSTEM_PROXY_STATES)}, "
                f"got {self.system_proxy_state!r}"
            )
        if self.system_proxy_state == "proxy":
            cleaned = (self.system_proxy_url or "").strip()
            parsed = urlparse(cleaned)
            if not cleaned or parsed.scheme.lower() not in {"http", "https", "socks5", "socks5h"} or not parsed.hostname:
                raise ConfigError(
                    "MC_SYSTEM_PROXY_URL must be a valid proxy URL when "
                    "MC_SYSTEM_PROXY_STATE='proxy'"
                )
            if parsed.username is not None or parsed.password is not None or "@" in parsed.netloc:
                raise ConfigError("MC_SYSTEM_PROXY_URL must not contain credentials")
        elif self.system_proxy_url:
            raise ConfigError("MC_SYSTEM_PROXY_URL is only valid when MC_SYSTEM_PROXY_STATE='proxy'")

    @property
    def is_production(self) -> bool:
        return self.runtime_profile == "production"

    def __repr__(self) -> str:
        return (
            f"RuntimeConfig(host={self.host!r}, port={self.port!r}, "
            f"auth_token='***', data_dir={self.data_dir!r}, log_level={self.log_level!r}, "
            f"runtime_profile={self.runtime_profile!r}, "
            f"real_audio_capture_override={self.real_audio_capture_override!r}, "
            f"system_proxy_state={self.system_proxy_state!r}, "
            f"system_proxy_url={self.system_proxy_url!r}, "
            f"log_file_enabled={self.log_file_enabled!r})"
        )

    @property
    def db_path(self) -> Path:
        return self.data_dir / "meeting_copilot.db"

    @property
    def logs_dir(self) -> Path:
        """Directory for daily-rotated backend log files (CCR-014)."""
        return self.data_dir / "logs"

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

        raw_profile = env.get("MC_RUNTIME_PROFILE", "development").strip().lower() or "development"
        if raw_profile not in VALID_RUNTIME_PROFILES:
            raise ConfigError(
                f"MC_RUNTIME_PROFILE must be one of {sorted(VALID_RUNTIME_PROFILES)}, got {raw_profile!r}"
            )
        runtime_profile: RuntimeProfileLiteral = (
            "production" if raw_profile == "production" else "development"
        )

        real_audio_override = _parse_optional_bool_env(
            env.get("MC_REAL_AUDIO_CAPTURE"),
            "MC_REAL_AUDIO_CAPTURE",
        )

        raw_log_file_enabled = _parse_optional_bool_env(
            env.get("MC_LOG_FILE_ENABLED"),
            "MC_LOG_FILE_ENABLED",
        )
        log_file_enabled = True if raw_log_file_enabled is None else raw_log_file_enabled

        raw_system_proxy_state = env.get("MC_SYSTEM_PROXY_STATE", "unavailable").strip().lower()
        if raw_system_proxy_state not in VALID_SYSTEM_PROXY_STATES:
            raise ConfigError(
                f"MC_SYSTEM_PROXY_STATE must be one of {sorted(VALID_SYSTEM_PROXY_STATES)}, "
                f"got {raw_system_proxy_state!r}"
            )
        system_proxy_state: SystemProxyStateLiteral = (
            "proxy"
            if raw_system_proxy_state == "proxy"
            else "direct"
            if raw_system_proxy_state == "direct"
            else "unavailable"
        )
        raw_system_proxy_url = env.get("MC_SYSTEM_PROXY_URL", "").strip() or None

        return cls(
            host=raw_host,
            port=port,
            auth_token=auth_token,
            data_dir=Path(raw_data_dir),
            log_level=log_level,
            runtime_profile=runtime_profile,
            real_audio_capture_override=real_audio_override,
            system_proxy_state=system_proxy_state,
            system_proxy_url=raw_system_proxy_url,
            log_file_enabled=log_file_enabled,
        )
