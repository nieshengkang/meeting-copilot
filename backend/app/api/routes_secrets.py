"""Runtime in-memory secret synchronization endpoint (Contract 01 Section 3.4)."""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, Request

from app.api.schemas import RuntimeSecretsRequest, RuntimeSecretsResponse
from app.core.secrets import InMemorySecretStore
from app.core.security import require_auth_token

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/api/v1",
    tags=["runtime"],
    dependencies=[Depends(require_auth_token)],
)


@router.put("/runtime/secrets", response_model=RuntimeSecretsResponse)
async def sync_runtime_secrets(
    payload: RuntimeSecretsRequest,
    request: Request,
) -> RuntimeSecretsResponse:
    secrets: InMemorySecretStore = request.app.state.secret_store
    fields_set = payload.model_fields_set

    summary = secrets.sync(
        update_asr="asr" in fields_set,
        asr_secret_id=payload.asr.secret_id if payload.asr is not None else None,
        asr_secret_key=payload.asr.secret_key if payload.asr is not None else None,
        update_llm_keys="llm_keys" in fields_set,
        llm_keys=payload.llm_keys,
        update_embedding_key="embedding_api_key" in fields_set,
        embedding_api_key=payload.embedding_api_key,
        update_proxy_password="proxy_password" in fields_set,
        proxy_password=payload.proxy_password,
    )

    logger.info(
        "Runtime secrets synced to memory (asr_configured=%s, llm_key_count=%d, "
        "embedding_configured=%s, proxy_configured=%s)",
        summary.asr_configured,
        summary.llm_key_count,
        summary.embedding_configured,
        summary.proxy_configured,
    )

    return RuntimeSecretsResponse(
        synced=summary.synced,
        asr_configured=summary.asr_configured,
        llm_key_count=summary.llm_key_count,
        embedding_configured=summary.embedding_configured,
        proxy_configured=summary.proxy_configured,
    )
