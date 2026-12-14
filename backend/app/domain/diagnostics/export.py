"""Diagnostics bundle assembly (CCR-014 / SSOT §4.5).

Architectural boundary:
- Must NEVER import `app.domain.kb`, `app.domain.realtime`, `app.domain.explain`,
  `app.domain.session_state`, or `app.api.*`.
- Pure local assembly from caller-provided data: no database access, no network.

Whitelist by construction: the bundle is assembled only from version/environment info,
provider + model names, WebSocket event names, recent error summaries, a redacted
settings snapshot, and daily backend log files. Audio, transcript text, knowledge-base
text, secrets, and voiceprint vectors are never read here, so they cannot enter a bundle.
Every string is passed through the existing `redact_text` with the runtime secret values.
"""

from __future__ import annotations

import io
import json
import platform
import zipfile
from collections.abc import Iterable, Mapping, Sequence
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit, urlunsplit

from app.core.logging import (
    ELECTRON_LOG_FILE_PREFIX,
    LOG_FILE_PREFIXES,
    LOG_MAX_TOTAL_BYTES,
    LOG_RETENTION_DAYS,
    is_known_daily_log_file_name,
    iter_dated_log_files,
    redact_text,
)

DIAGNOSTICS_ENTRY = "diagnostics.json"
SETTINGS_ENTRY = "settings.json"
LOGS_DIR_ENTRY = "logs"

MAX_RECENT_ERRORS = 20
MAX_ERROR_MESSAGE_CHARS = 1000
# Hard ceiling for a single log file copied into a bundle (defensive; pruning caps the total).
MAX_LOG_FILE_BYTES = 64 * 1024 * 1024

# Whitelisted settings keys per section (Contract 01 §3.2). Unknown keys are dropped.
_SETTINGS_SECTION_KEYS: dict[str, tuple[str, ...]] = {
    "audio": (
        "output_device_id",
        "input_device_id",
        "mic_enabled",
        "remote_diarization_enabled",
        "diarization_match_threshold",
        "asr_max_sentence_silence_ms",
    ),
    "asr": ("provider", "app_id", "engine", "hotwords_enabled"),
    "llm": ("primary_profile_id", "fallback_profile_id", "profiles"),
    "embedding": ("provider", "base_url", "model"),
    "explain": ("verbosity", "explain_self", "pause_seconds", "max_chars", "max_seconds"),
    "network": ("mode", "proxy_url", "proxy_username", "no_proxy"),
}
_LLM_PROFILE_KEYS: tuple[str, ...] = ("id", "name", "provider", "base_url", "model")
_URL_KEYS = frozenset({"base_url", "proxy_url"})
# Defense in depth: any key whose name hints at a credential is dropped even if whitelisted.
_SENSITIVE_KEY_TOKENS: tuple[str, ...] = (
    "key",
    "secret",
    "password",
    "token",
    "credential",
    "authorization",
)


def _secret_list(runtime_secrets: Iterable[str]) -> list[str]:
    return [s for s in runtime_secrets if isinstance(s, str) and s]


def _is_sensitive_key(key: str) -> bool:
    lowered = key.lower()
    return any(token in lowered for token in _SENSITIVE_KEY_TOKENS)


def _strip_url_credentials(raw: str) -> str:
    """Remove `user[:password]@` userinfo from a URL; other parts are kept as-is."""
    try:
        parts = urlsplit(raw)
    except ValueError:
        return raw
    if not parts.scheme or not parts.netloc:
        return raw
    if parts.username is None and parts.password is None and "@" not in parts.netloc:
        return raw
    try:
        host = parts.hostname or ""
        port = parts.port
    except ValueError:
        return ""
    host_part = f"[{host}]" if ":" in host and not host.startswith("[") else host
    netloc = f"{host_part}:{port}" if port is not None else host_part
    return urlunsplit((parts.scheme, netloc, parts.path, parts.query, parts.fragment))


def _clean_text(value: str, *, key: str | None, secrets: Sequence[str]) -> str:
    text = _strip_url_credentials(value) if key in _URL_KEYS else value
    return redact_text(text, secrets)


def _clean_scalars(
    raw: Mapping[str, Any],
    allowed_keys: Sequence[str],
    secrets: Sequence[str],
) -> dict[str, Any]:
    cleaned: dict[str, Any] = {}
    for key in allowed_keys:
        if key not in raw or _is_sensitive_key(key):
            continue
        value = raw[key]
        if value is None or isinstance(value, (bool, int, float)):
            cleaned[key] = value
        elif isinstance(value, str):
            cleaned[key] = _clean_text(value, key=key, secrets=secrets)
    return cleaned


def build_settings_snapshot(
    settings: Mapping[str, Any],
    *,
    runtime_secrets: Iterable[str] = (),
) -> dict[str, Any]:
    """Return a whitelisted, redacted copy of the non-sensitive settings."""
    secrets = _secret_list(runtime_secrets)
    snapshot: dict[str, Any] = {}
    for section, allowed_keys in _SETTINGS_SECTION_KEYS.items():
        raw = settings.get(section)
        if not isinstance(raw, Mapping):
            continue
        cleaned = _clean_scalars(raw, allowed_keys, secrets)
        if section == "llm":
            raw_profiles = raw.get("profiles")
            if isinstance(raw_profiles, list):
                profiles = [
                    _clean_scalars(item, _LLM_PROFILE_KEYS, secrets)
                    for item in raw_profiles
                    if isinstance(item, Mapping)
                ]
                cleaned["profiles"] = [p for p in profiles if p]
        if cleaned:
            snapshot[section] = cleaned
    return snapshot


def _provider_summary(snapshot: Mapping[str, Any]) -> dict[str, Any]:
    asr = snapshot.get("asr") if isinstance(snapshot.get("asr"), Mapping) else {}
    llm = snapshot.get("llm") if isinstance(snapshot.get("llm"), Mapping) else {}
    embedding = (
        snapshot.get("embedding") if isinstance(snapshot.get("embedding"), Mapping) else {}
    )
    profiles = llm.get("profiles") if isinstance(llm.get("profiles"), list) else []
    by_id = {
        str(p.get("id")): p for p in profiles if isinstance(p, Mapping) and p.get("id")
    }

    def _profile(profile_id: Any) -> dict[str, Any] | None:
        key = str(profile_id) if profile_id else ""
        profile = by_id.get(key)
        if profile is None:
            return None
        return {
            "profile_id": key,
            "name": profile.get("name", ""),
            "provider": profile.get("provider", ""),
            "model": profile.get("model", ""),
            "base_url": profile.get("base_url", ""),
        }

    return {
        "asr": {
            "provider": asr.get("provider", ""),
            "model": asr.get("engine", ""),
            "hotwords_enabled": bool(asr.get("hotwords_enabled", False)),
        },
        "llm": {
            "primary": _profile(llm.get("primary_profile_id")),
            "fallback": _profile(llm.get("fallback_profile_id")),
            "profile_count": len(by_id),
        },
        "embedding": {
            "provider": embedding.get("provider", ""),
            "model": embedding.get("model", ""),
            "base_url": embedding.get("base_url", ""),
        },
    }


def _clean_recent_errors(
    recent_errors: Sequence[Mapping[str, Any]],
    secrets: Sequence[str],
) -> list[dict[str, str]]:
    cleaned: list[dict[str, str]] = []
    for item in list(recent_errors)[-MAX_RECENT_ERRORS:]:
        if not isinstance(item, Mapping):
            continue
        entry: dict[str, str] = {}
        for key in ("ts", "level", "logger", "message"):
            value = item.get(key, "")
            text = value if isinstance(value, str) else str(value)
            entry[key] = _clean_text(text, key=None, secrets=secrets)
        entry["message"] = entry["message"][:MAX_ERROR_MESSAGE_CHARS]
        cleaned.append(entry)
    return cleaned


def build_diagnostics_payload(
    *,
    app_version: str,
    schema_version: int,
    runtime_profile: str,
    feature_flags: Mapping[str, Any],
    settings_snapshot: Mapping[str, Any],
    ws_event_counts: Mapping[str, Any],
    recent_errors: Sequence[Mapping[str, Any]],
    log_file_enabled: bool,
    log_files: Sequence[Mapping[str, Any]],
    logs_included: bool | None = None,
    generated_at: datetime | None = None,
    uptime_ms: int | None = None,
    runtime_secrets: Iterable[str] = (),
    log_retention_days: int = LOG_RETENTION_DAYS,
    log_max_total_bytes: int = LOG_MAX_TOTAL_BYTES,
) -> dict[str, Any]:
    """Build the `diagnostics.json` payload from already-sanitized inputs.

    `logs_included` defaults to `log_file_enabled` (fail-closed): when file logging is
    switched off, no log file is listed even if the caller passed some.
    """
    secrets = _secret_list(runtime_secrets)
    moment = generated_at or datetime.now().astimezone()

    counts = {
        str(name): int(count)
        for name, count in sorted(ws_event_counts.items())
        if isinstance(count, int) and not isinstance(count, bool)
    }
    include_logs = bool(log_file_enabled) if logs_included is None else bool(logs_included)
    files = (
        [
            {
                "name": str(item.get("name", "")),
                "source": log_file_source(str(item.get("name", ""))),
                "bytes": int(item.get("bytes", 0)),
            }
            for item in log_files
        ]
        if include_logs
        else []
    )

    runtime: dict[str, Any] = {
        "uptime_ms": max(0, int(uptime_ms)) if uptime_ms is not None else None,
        "log_file_enabled": bool(log_file_enabled),
        "logs_included": include_logs,
        "log_retention_days": int(log_retention_days),
        "log_max_total_bytes": int(log_max_total_bytes),
    }

    return {
        "generated_at": moment.isoformat(timespec="seconds"),
        "app": {
            "version": _clean_text(str(app_version), key=None, secrets=secrets),
            "schema_version": int(schema_version),
        },
        "environment": {
            "os": platform.platform(),
            "system": platform.system(),
            "release": platform.release(),
            "machine": platform.machine(),
            "python_version": platform.python_version(),
            "python_implementation": platform.python_implementation(),
            "runtime_profile": _clean_text(
                str(runtime_profile), key=None, secrets=secrets
            ),
        },
        "runtime": runtime,
        "feature_flags": {
            str(name): bool(value) for name, value in sorted(feature_flags.items())
        },
        "providers": _provider_summary(settings_snapshot),
        "ws_events": {"total": sum(counts.values()), "counts": counts},
        "recent_errors": _clean_recent_errors(recent_errors, secrets),
        "logs": {
            "included": include_logs,
            "files": files,
            "count": len(files),
            "total_bytes": sum(item["bytes"] for item in files),
        },
    }


def log_file_source(name: str) -> str:
    """Classify a daily log file name as the backend or the Electron main process."""
    return "electron" if name.startswith(f"{ELECTRON_LOG_FILE_PREFIX}-") else "backend"


def collect_log_files(
    log_dir: str | Path,
    *,
    prefixes: Sequence[str] = LOG_FILE_PREFIXES,
    retention_days: int = LOG_RETENTION_DAYS,
    today: date | None = None,
) -> list[Path]:
    """Return `<prefix>-YYYY-MM-DD.log` files dated within the retention window.

    `prefixes` defaults to every known log writer (backend and Electron main process).
    The result is sorted by file name, i.e. grouped by prefix and oldest first inside each
    prefix group.
    """
    current_day = today or datetime.now().date()
    keep_from = current_day - timedelta(days=max(1, retention_days) - 1)
    found: list[Path] = []
    for prefix in prefixes:
        found.extend(
            path
            for day, path in iter_dated_log_files(log_dir, prefix=prefix)
            if keep_from <= day <= current_day
        )
    return sorted(found, key=lambda path: path.name)


def load_log_file(
    path: str | Path,
    *,
    runtime_secrets: Iterable[str] = (),
    max_bytes: int = MAX_LOG_FILE_BYTES,
) -> bytes:
    """Read a log file and re-apply secret redaction before it leaves the process.

    Logs are already redacted at write time by `SecretRedactingFilter`; this second pass
    also covers values that were written before a secret was synced into memory.
    """
    file_path = Path(path)
    try:
        size = file_path.stat().st_size
        with file_path.open("rb") as handle:
            truncated = size > max_bytes
            if truncated:
                handle.seek(size - max_bytes)
            raw = handle.read()
    except OSError:
        return b""
    text = raw.decode("utf-8", errors="replace")
    if truncated:
        text = f"[truncated: last {max_bytes} bytes of {size} bytes]\n{text}"
    return redact_text(text, _secret_list(runtime_secrets)).encode("utf-8")


def _json_bytes(payload: Mapping[str, Any]) -> bytes:
    return (json.dumps(payload, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def _write_entry(archive: zipfile.ZipFile, arcname: str, data: bytes) -> None:
    info = zipfile.ZipInfo(arcname, date_time=datetime.now().timetuple()[:6])
    info.compress_type = zipfile.ZIP_DEFLATED
    info.external_attr = 0o644 << 16
    archive.writestr(info, data)


def build_diagnostics_zip(
    *,
    diagnostics: Mapping[str, Any],
    settings_snapshot: Mapping[str, Any],
    log_files: Sequence[tuple[str, bytes]],
    include_logs: bool = True,
) -> bytes:
    """Assemble the diagnostics zip: `diagnostics.json`, `settings.json`, `logs/*`.

    Only log file names matching a known `<prefix>-YYYY-MM-DD.log` (backend / electron) are
    accepted; anything else is dropped so a caller cannot smuggle non-whitelisted files into
    the bundle. With `include_logs=False` (file logging switched off) no `logs/` entry is
    written at all.
    """
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, mode="w", compression=zipfile.ZIP_DEFLATED) as archive:
        _write_entry(archive, DIAGNOSTICS_ENTRY, _json_bytes(diagnostics))
        _write_entry(archive, SETTINGS_ENTRY, _json_bytes(settings_snapshot))
        if include_logs:
            for name, data in log_files:
                if not is_known_daily_log_file_name(name):
                    continue
                _write_entry(archive, f"{LOGS_DIR_ENTRY}/{name}", data)
    return buffer.getvalue()
