"""Provider connectivity test endpoint (Contract 01 Section 3.5)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request

from app.api.schemas import ConnectivityTestRequest, ConnectivityTestResponse
from app.core.secrets import InMemorySecretStore
from app.core.security import require_auth_token
from app.providers.registry import ProviderRegistry
from app.storage.settings_repo import SettingsRepository

router = APIRouter(
    prefix="/api/v1",
    tags=["connectivity"],
    dependencies=[Depends(require_auth_token)],
)


@router.post("/connectivity/test", response_model=ConnectivityTestResponse)
async def test_connectivity(
    payload: ConnectivityTestRequest,
    request: Request,
) -> ConnectivityTestResponse:
    repo: SettingsRepository = request.app.state.settings_repo
    secrets: InMemorySecretStore = request.app.state.secret_store
    registry: ProviderRegistry = request.app.state.provider_registry

    settings = repo.get_settings()

    if payload.target == "asr":
        provider = registry.resolve_asr(settings, secrets)
    elif payload.target == "llm":
        provider = registry.resolve_llm(settings, secrets, profile_id=payload.profile_id)
    else:
        provider = registry.resolve_embedding(settings, secrets)

    result = await provider.test_connectivity(timeout_ms=payload.timeout_ms)
    return ConnectivityTestResponse(
        target=result.target,
        provider=result.provider,
        ok=result.ok,
        latency_ms=result.latency_ms,
        message=result.message,
        is_mock=result.is_mock,
    )
