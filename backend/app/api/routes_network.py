"""Authenticated read-only network diagnostics endpoint."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request

from app.api.schemas import NetworkDiagnoseRequest, NetworkDiagnoseResponse
from app.core.security import require_auth_token
from app.core.secrets import InMemorySecretStore
from app.providers.network_diagnostics import diagnose_network
from app.providers.registry import ProviderRegistry
from app.storage.settings_repo import SettingsRepository

router = APIRouter(
    prefix="/api/v1",
    tags=["network"],
    dependencies=[Depends(require_auth_token)],
)


@router.post("/network/diagnose", response_model=NetworkDiagnoseResponse)
async def diagnose(
    payload: NetworkDiagnoseRequest,
    request: Request,
) -> NetworkDiagnoseResponse:
    repo: SettingsRepository = request.app.state.settings_repo
    secrets: InMemorySecretStore = request.app.state.secret_store
    registry: ProviderRegistry = request.app.state.provider_registry

    result = await diagnose_network(
        settings=repo.get_settings(),
        secrets=secrets,
        registry=registry,
        timeout_ms=payload.timeout_ms,
    )
    return NetworkDiagnoseResponse(**result)
