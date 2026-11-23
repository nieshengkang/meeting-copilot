"""Unauthenticated health check endpoint (Contract 01 Section 3.1)."""

from __future__ import annotations

import time

from fastapi import APIRouter, Request

from app import APP_VERSION
from app.api.schemas import HealthResponse

router = APIRouter(prefix="/api/v1", tags=["health"])


@router.get("/health", response_model=HealthResponse)
async def get_health(request: Request) -> HealthResponse:
    started_at: float = request.app.state.started_at
    uptime_ms = max(0, int((time.monotonic() - started_at) * 1000))
    return HealthResponse(
        status="ok",
        version=APP_VERSION,
        uptime_ms=uptime_ms,
    )
