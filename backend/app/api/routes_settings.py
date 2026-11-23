"""Non-sensitive settings GET/PUT endpoints (Contract 01 Sections 3.2 & 3.3)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Request

from app.api.schemas import (
    ASRSettingsResponse,
    AudioSettings,
    EmbeddingSettingsResponse,
    ExplainSettings,
    LLMProfileResponse,
    LLMSettingsResponse,
    SettingsResponse,
    SettingsUpdateRequest,
)
from app.core.secrets import InMemorySecretStore
from app.core.security import require_auth_token
from app.storage.settings_repo import SettingsRepository

router = APIRouter(
    prefix="/api/v1",
    tags=["settings"],
    dependencies=[Depends(require_auth_token)],
)


def _build_settings_response(
    raw: dict[str, Any],
    secrets: InMemorySecretStore,
) -> SettingsResponse:
    asr_raw = raw["asr"]
    llm_raw = raw["llm"]
    embed_raw = raw["embedding"]

    profiles = [
        LLMProfileResponse(
            id=p["id"],
            name=p["name"],
            provider=p["provider"],
            base_url=p.get("base_url", ""),
            model=p.get("model", ""),
            has_api_key=secrets.has_llm_key(p["id"]),
        )
        for p in llm_raw["profiles"]
    ]

    return SettingsResponse(
        audio=AudioSettings(**raw["audio"]),
        asr=ASRSettingsResponse(
            provider=asr_raw["provider"],
            app_id=asr_raw.get("app_id", ""),
            engine=asr_raw["engine"],
            hotwords_enabled=asr_raw["hotwords_enabled"],
            has_credentials=secrets.has_asr_credentials(),
        ),
        llm=LLMSettingsResponse(
            primary_profile_id=llm_raw["primary_profile_id"],
            fallback_profile_id=llm_raw.get("fallback_profile_id"),
            profiles=profiles,
        ),
        embedding=EmbeddingSettingsResponse(
            provider=embed_raw["provider"],
            base_url=embed_raw.get("base_url", ""),
            model=embed_raw.get("model", ""),
            has_api_key=secrets.has_embedding_key(),
        ),
        explain=ExplainSettings(**raw["explain"]),
    )


@router.get("/settings", response_model=SettingsResponse)
async def get_settings(request: Request) -> SettingsResponse:
    repo: SettingsRepository = request.app.state.settings_repo
    secrets: InMemorySecretStore = request.app.state.secret_store
    stored = repo.get_settings()
    return _build_settings_response(stored, secrets)


@router.put("/settings", response_model=SettingsResponse)
async def update_settings(
    payload: SettingsUpdateRequest,
    request: Request,
) -> SettingsResponse:
    repo: SettingsRepository = request.app.state.settings_repo
    secrets: InMemorySecretStore = request.app.state.secret_store
    saved = repo.save_settings(payload.model_dump())
    return _build_settings_response(saved, secrets)
