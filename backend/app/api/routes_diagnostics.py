"""Redacted diagnostics bundle export (Contract 01 §3.7 / CCR-014).

`GET /api/v1/diagnostics/export` returns an `application/zip` assembled from a whitelist:
`diagnostics.json`, `settings.json`, and `logs/{backend,electron}-YYYY-MM-DD.log` (last 7
days; backend logs and Electron main-process logs). Audio, transcript text, knowledge-base
text, secrets, and voiceprint vectors are never read. The export is read-only: no meeting,
knowledge-base, or settings data is modified. With `MC_LOG_FILE_ENABLED=false` the bundle
carries no `logs/` entry at all (fail-closed).
"""

from __future__ import annotations

import asyncio
import time
from dataclasses import asdict, is_dataclass
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, Request, Response

from app import APP_VERSION
from app.core.config import RuntimeConfig
from app.core.logging import (
    LOG_FILE_PREFIXES,
    LOG_MAX_TOTAL_BYTES,
    LOG_RETENTION_DAYS,
    RecentErrorBufferHandler,
)
from app.core.secrets import InMemorySecretStore
from app.core.security import require_auth_token
from app.domain.diagnostics.export import (
    build_diagnostics_payload,
    build_diagnostics_zip,
    build_settings_snapshot,
    collect_log_files,
    load_log_file,
    log_file_source,
)
from app.domain.diagnostics.ws_counter import WSEventCounter
from app.storage.database import SCHEMA_VERSION
from app.storage.settings_repo import SettingsRepository

router = APIRouter(
    prefix="/api/v1",
    tags=["diagnostics"],
    dependencies=[Depends(require_auth_token)],
)

DIAGNOSTICS_ZIP_MEDIA_TYPE = "application/zip"
DIAGNOSTICS_FILENAME_PREFIX = "meeting-copilot-diagnostics"


def build_diagnostics_filename(now: datetime | None = None) -> str:
    """Return the ASCII download filename `meeting-copilot-diagnostics-YYYY-MM-DD.zip`."""
    moment = now or datetime.now()
    return f"{DIAGNOSTICS_FILENAME_PREFIX}-{moment.date().isoformat()}.zip"


def _log_source(name: str) -> str:
    """Classify a daily log file name as the backend or the Electron main process."""
    return log_file_source(name)


@router.get("/diagnostics/export")
async def export_diagnostics(request: Request) -> Response:
    """Export the redacted diagnostics bundle (requires `X-MC-Token`)."""
    state = request.app.state
    config: RuntimeConfig = state.config
    secret_store: InMemorySecretStore = state.secret_store
    settings_repo: SettingsRepository = state.settings_repo
    ws_counter: WSEventCounter = state.ws_event_counter
    error_buffer: RecentErrorBufferHandler = state.error_buffer
    flags = state.feature_flags
    started_at = state.started_at

    runtime_secrets = [config.auth_token, *secret_store.iter_secret_values()]

    # Fail-closed: with file logging switched off the bundle carries no logs/ at all,
    # not even log files left on disk from before the switch was turned off.
    include_logs = bool(config.log_file_enabled)

    def _assemble() -> bytes:
        settings_snapshot = build_settings_snapshot(
            settings_repo.get_settings(),
            runtime_secrets=runtime_secrets,
        )

        log_entries: list[tuple[str, bytes]] = []
        log_manifest: list[dict[str, Any]] = []
        if include_logs:
            for path in collect_log_files(
                config.logs_dir,
                prefixes=LOG_FILE_PREFIXES,
                retention_days=LOG_RETENTION_DAYS,
            ):
                data = load_log_file(path, runtime_secrets=runtime_secrets)
                log_entries.append((path.name, data))
                log_manifest.append(
                    {
                        "name": path.name,
                        "source": _log_source(path.name),
                        "bytes": len(data),
                    }
                )

        feature_flags = asdict(flags) if is_dataclass(flags) else {}
        uptime_ms = int((time.monotonic() - started_at) * 1000)

        diagnostics = build_diagnostics_payload(
            app_version=APP_VERSION,
            schema_version=SCHEMA_VERSION,
            runtime_profile=config.runtime_profile,
            feature_flags=feature_flags,
            settings_snapshot=settings_snapshot,
            ws_event_counts=ws_counter.snapshot(),
            recent_errors=error_buffer.snapshot(),
            log_file_enabled=config.log_file_enabled,
            log_files=log_manifest,
            logs_included=include_logs,
            uptime_ms=uptime_ms,
            runtime_secrets=runtime_secrets,
            log_retention_days=LOG_RETENTION_DAYS,
            log_max_total_bytes=LOG_MAX_TOTAL_BYTES,
        )

        return build_diagnostics_zip(
            diagnostics=diagnostics,
            settings_snapshot=settings_snapshot,
            log_files=log_entries,
            include_logs=include_logs,
        )

    # Log reads (up to 50 MB) and zip compression run off the event loop so ASR / WebSocket
    # traffic is not blocked while a bundle is being assembled.
    content = await asyncio.to_thread(_assemble)
    return Response(
        content=content,
        media_type=DIAGNOSTICS_ZIP_MEDIA_TYPE,
        headers={
            "Content-Disposition": f'attachment; filename="{build_diagnostics_filename()}"',
            "Cache-Control": "no-store",
        },
    )
