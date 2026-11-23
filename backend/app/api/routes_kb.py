"""Knowledge Base, Document, and Hybrid Search REST routes (Contract 02 Section 4)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, File, Form, Request, UploadFile, status

from app.api.schemas import (
    ActiveEmbeddingResponse,
    KBChunkResponse,
    KBCreateRequest,
    KBDeleteResponse,
    KBDocumentDeleteResponse,
    KBDocumentListResponse,
    KBDocumentPreviewResponse,
    KBDocumentResponse,
    KBDocumentUpdateRequest,
    KBDocumentUploadResponse,
    KBListResponse,
    KBReindexResponse,
    KBSearchHitResponse,
    KBSearchRequest,
    KBSearchResponse,
    KBSummaryResponse,
    KBUpdateRequest,
)
from app.core.errors import AppError, ErrorCode
from app.core.security import require_auth_token
from app.domain.kb.parser import MAX_UPLOAD_BYTES
from app.domain.kb.service import KBService, KBSummaryView
from app.storage.kb_repo import KBDocumentRecord

router = APIRouter(
    prefix="/api/v1",
    tags=["kb"],
    dependencies=[Depends(require_auth_token)],
)

_UPLOAD_READ_CHUNK_SIZE = 1024 * 1024  # 1 MiB


def _get_kb_service(request: Request) -> KBService:
    return request.app.state.kb_service


def _to_kb_response(view: KBSummaryView) -> KBSummaryResponse:
    kb = view.kb
    return KBSummaryResponse(
        id=kb.id,
        name=kb.name,
        description=kb.description,
        enabled=kb.enabled,
        doc_count=kb.doc_count,
        chunk_count=kb.chunk_count,
        embedding_provider=kb.embedding_provider,
        embedding_model=kb.embedding_model,
        embedding_dim=kb.embedding_dim,
        needs_reindex=view.needs_reindex,
        created_at=kb.created_at,
        updated_at=kb.updated_at,
    )


def _to_doc_response(doc: KBDocumentRecord) -> KBDocumentResponse:
    return KBDocumentResponse(
        id=doc.id,
        kb_id=doc.kb_id,
        filename=doc.filename,
        version=doc.version,
        file_ext=doc.file_ext,
        file_size=doc.file_size,
        status=doc.status,  # type: ignore[arg-type]
        error_message=doc.error_message,
        chunk_count=doc.chunk_count,
        enabled=doc.enabled,
        created_at=doc.created_at,
        updated_at=doc.updated_at,
    )


def _to_doc_upload_response(doc: KBDocumentRecord, *, is_mock: bool) -> KBDocumentUploadResponse:
    return KBDocumentUploadResponse(
        id=doc.id,
        kb_id=doc.kb_id,
        filename=doc.filename,
        version=doc.version,
        file_ext=doc.file_ext,
        file_size=doc.file_size,
        status=doc.status,  # type: ignore[arg-type]
        error_message=doc.error_message,
        chunk_count=doc.chunk_count,
        enabled=doc.enabled,
        created_at=doc.created_at,
        updated_at=doc.updated_at,
        is_mock=is_mock,
    )


async def _read_upload_bounded(upload: UploadFile) -> bytes:
    """Read uploaded bytes in chunks, failing fast with 413 if file exceeds 50 MB."""
    chunks: list[bytes] = []
    total = 0
    while True:
        piece = await upload.read(_UPLOAD_READ_CHUNK_SIZE)
        if not piece:
            break
        total += len(piece)
        if total > MAX_UPLOAD_BYTES:
            raise AppError(
                code=ErrorCode.FILE_TOO_LARGE,
                status_code=413,
                message="Uploaded file exceeds the 50 MB size limit",
                details={"max_bytes": MAX_UPLOAD_BYTES},
            )
        chunks.append(piece)
    return b"".join(chunks)


# ---------------------------------------------------------------------------
# 4.1 Knowledge Base Management
# ---------------------------------------------------------------------------


@router.get("/kbs", response_model=KBListResponse)
async def list_kbs(request: Request) -> KBListResponse:
    service = _get_kb_service(request)
    views, active = service.list_kbs()
    return KBListResponse(
        items=[_to_kb_response(view) for view in views],
        active_embedding=ActiveEmbeddingResponse(
            provider=active.provider,
            model=active.model,
            is_mock=active.is_mock,
        ),
    )


@router.post("/kbs", response_model=KBSummaryResponse, status_code=status.HTTP_201_CREATED)
async def create_kb(payload: KBCreateRequest, request: Request) -> KBSummaryResponse:
    service = _get_kb_service(request)
    created = service.create_kb(name=payload.name, description=payload.description)
    return _to_kb_response(created)


@router.patch("/kbs/{kb_id}", response_model=KBSummaryResponse)
async def update_kb(kb_id: str, payload: KBUpdateRequest, request: Request) -> KBSummaryResponse:
    service = _get_kb_service(request)
    updated = service.update_kb(
        kb_id,
        name=payload.name,
        description=payload.description,
        enabled=payload.enabled,
    )
    return _to_kb_response(updated)


@router.delete("/kbs/{kb_id}", response_model=KBDeleteResponse)
async def delete_kb(kb_id: str, request: Request) -> KBDeleteResponse:
    service = _get_kb_service(request)
    await service.delete_kb(kb_id)
    return KBDeleteResponse(deleted=True, kb_id=kb_id)


@router.post("/kbs/{kb_id}/reindex", response_model=KBReindexResponse)
async def reindex_kb(kb_id: str, request: Request) -> KBReindexResponse:
    service = _get_kb_service(request)
    result = await service.reindex_kb(kb_id)
    return KBReindexResponse(
        kb_id=result.kb_id,
        reindexed_docs=result.reindexed_docs,
        reindexed_chunks=result.reindexed_chunks,
        embedding_dim=result.embedding_dim,
        is_mock=result.is_mock,
    )


# ---------------------------------------------------------------------------
# 4.2 Document Upload & Lifecycle
# ---------------------------------------------------------------------------


@router.get("/kbs/{kb_id}/documents", response_model=KBDocumentListResponse)
async def list_documents(kb_id: str, request: Request) -> KBDocumentListResponse:
    service = _get_kb_service(request)
    docs = service.list_documents(kb_id)
    return KBDocumentListResponse(items=[_to_doc_response(doc) for doc in docs])


@router.post(
    "/kbs/{kb_id}/documents/upload",
    response_model=KBDocumentUploadResponse,
    status_code=status.HTTP_201_CREATED,
)
async def upload_document(
    kb_id: str,
    request: Request,
    file: UploadFile = File(...),
    conflict_policy: str = Form("ask"),
) -> KBDocumentUploadResponse:
    service = _get_kb_service(request)
    try:
        file_bytes = await _read_upload_bounded(file)
    finally:
        await file.close()

    result = await service.upload_document(
        kb_id=kb_id,
        raw_filename=file.filename,
        file_bytes=file_bytes,
        conflict_policy=conflict_policy,
    )
    return _to_doc_upload_response(result.document, is_mock=result.is_mock)


@router.get("/documents/{doc_id}", response_model=KBDocumentPreviewResponse)
async def get_document_preview(doc_id: str, request: Request) -> KBDocumentPreviewResponse:
    service = _get_kb_service(request)
    preview = service.get_document_preview(doc_id)
    return KBDocumentPreviewResponse(
        document=_to_doc_response(preview.document),
        content_md=preview.content_md,
        chunks=[
            KBChunkResponse(
                id=c.id,
                chunk_index=c.chunk_index,
                heading_path=c.heading_path,
                content=c.content,
                char_count=c.char_count,
            )
            for c in preview.chunks
        ],
    )


@router.patch("/documents/{doc_id}", response_model=KBDocumentResponse)
async def update_document(
    doc_id: str,
    payload: KBDocumentUpdateRequest,
    request: Request,
) -> KBDocumentResponse:
    service = _get_kb_service(request)
    updated = service.update_document(
        doc_id,
        enabled=payload.enabled,
        version=payload.version,
    )
    return _to_doc_response(updated)


@router.post("/documents/{doc_id}/reparse", response_model=KBDocumentUploadResponse)
async def reparse_document(doc_id: str, request: Request) -> KBDocumentUploadResponse:
    service = _get_kb_service(request)
    result = await service.reparse_document(doc_id)
    return _to_doc_upload_response(result.document, is_mock=result.is_mock)


@router.delete("/documents/{doc_id}", response_model=KBDocumentDeleteResponse)
async def delete_document(doc_id: str, request: Request) -> KBDocumentDeleteResponse:
    service = _get_kb_service(request)
    service.delete_document(doc_id)
    return KBDocumentDeleteResponse(deleted=True, doc_id=doc_id)


# ---------------------------------------------------------------------------
# 4.3 Hybrid Search
# ---------------------------------------------------------------------------


@router.post("/kb/search", response_model=KBSearchResponse)
async def search_kb(payload: KBSearchRequest, request: Request) -> KBSearchResponse:
    service = _get_kb_service(request)
    result = await service.search(
        query=payload.query,
        kb_ids=payload.kb_ids,
        top_k=payload.top_k,
        meeting_topic=payload.meeting_topic,
        terms=payload.terms,
    )
    return KBSearchResponse(
        query=result.query,
        effective_query=result.effective_query,
        latency_ms=result.latency_ms,
        is_mock=result.is_mock,
        embedding_provider=result.embedding_provider,
        embedding_model=result.embedding_model,
        hits=[
            KBSearchHitResponse(
                chunk_id=h.chunk_id,
                doc_id=h.doc_id,
                kb_id=h.kb_id,
                doc_name=h.doc_name,
                version=h.version,
                heading_path=h.heading_path,
                content=h.content,
                score=h.score,
                vector_score=h.vector_score,
                bm25_score=h.bm25_score,
            )
            for h in result.hits
        ],
    )
