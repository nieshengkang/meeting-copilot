"""M5 Summary, History Search, Glossary & Usage REST routes (Contract 05 §3)."""

from __future__ import annotations

import asyncio
import re
import urllib.parse
from typing import Literal

from fastapi import APIRouter, Depends, Query, Request, Response, status

from app.api.schemas import (
    ActiveTermsResponse,
    DailyUsageItemResponse,
    KBTermCreateRequest,
    KBTermDeleteResponse,
    KBTermExtractResponse,
    KBTermItemResponse,
    KBTermListResponse,
    KBTermUpdateRequest,
    MeetingDeleteResponse,
    MeetingHistoryItemResponse,
    MeetingHistoryListResponse,
    MeetingSearchHitResponse,
    MeetingSearchResponse,
    MeetingUsageSummaryResponse,
    ProviderUsageItemResponse,
    ProviderUsageTotalResponse,
    SummaryGenerateRequest,
    SummaryResponse,
    SummaryUpdateRequest,
    TotalUsageSummaryResponse,
    UnitPriceRefResponse,
    UsageByProviderResponse,
    UsageDailyResponse,
    UsageSummaryResponse,
    UsageWindowResponse,
)
from app.core.security import require_auth_token
from app.domain.v1enh.export import ExportArtifact
from app.domain.v1enh.service import V1EnhService
from app.storage.v1enh_repo import KBTermRecord, SummaryRecord

router = APIRouter(
    prefix="/api/v1",
    tags=["v1enh"],
    dependencies=[Depends(require_auth_token)],
)

_UNSAFE_FILENAME_CHARS_RE = re.compile(r"[^A-Za-z0-9._-]+")


def _get_v1enh_service(request: Request) -> V1EnhService:
    return request.app.state.v1enh_service


def _attachment_response(artifact: ExportArtifact, *, ascii_stem: str) -> Response:
    """Build an attachment Response using the ASCII fallback + `filename*=UTF-8''` pattern."""
    safe_stem = _UNSAFE_FILENAME_CHARS_RE.sub("_", ascii_stem).strip("._") or "export"
    ascii_fallback = f"{safe_stem}{artifact.extension}"
    encoded_filename = urllib.parse.quote(artifact.filename, safe="")
    headers = {
        "Content-Disposition": (
            f'attachment; filename="{ascii_fallback}"; filename*=UTF-8\'\'{encoded_filename}'
        )
    }
    return Response(
        content=artifact.content,
        media_type=artifact.media_type,
        headers=headers,
    )


def _to_summary_response(rec: SummaryRecord) -> SummaryResponse:
    return SummaryResponse(
        meeting_id=rec.meeting_id,
        content_md=rec.content_md,
        model=rec.model,
        provider=rec.provider,
        is_mock=rec.is_mock,
        used_map_reduce=rec.used_map_reduce,
        created_at=rec.created_at,
        updated_at=rec.updated_at,
    )


def _to_term_response(rec: KBTermRecord) -> KBTermItemResponse:
    return KBTermItemResponse(
        id=rec.id,
        kb_id=rec.kb_id,
        term=rec.term,
        definition=rec.definition,
        source_chunk_id=rec.source_chunk_id,
        source_doc_id=rec.source_doc_id,
        source_doc_name=rec.source_doc_name,
        source_heading_path=rec.source_heading_path,
        created_at=rec.created_at,
        updated_at=rec.updated_at,
    )


# ---------------------------------------------------------------------------
# 3.2 History Meetings & Full-Text Search
# IMPORTANT: `/meetings/search` MUST be registered before `/meetings/{meeting_id}`!
# ---------------------------------------------------------------------------


@router.get("/meetings", response_model=MeetingHistoryListResponse)
async def list_meetings(
    request: Request,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> MeetingHistoryListResponse:
    service = _get_v1enh_service(request)
    items, total = service.list_meetings(limit=limit, offset=offset)
    return MeetingHistoryListResponse(
        items=[
            MeetingHistoryItemResponse(
                id=item.id,
                title=item.title,
                status=item.status,
                source_mode=item.source_mode,
                started_at=item.started_at,
                ended_at=item.ended_at,
                duration_s=item.duration_s,
                speaker_count=item.speaker_count,
                utterance_count=item.utterance_count,
                segment_count=item.segment_count,
                has_summary=item.has_summary,
            )
            for item in items
        ],
        total=total,
    )


@router.get("/meetings/search", response_model=MeetingSearchResponse)
async def search_meetings(
    request: Request,
    q: str = Query(default="", max_length=200),
    limit: int = Query(default=30, ge=1, le=100),
) -> MeetingSearchResponse:
    service = _get_v1enh_service(request)
    hits = service.search_meetings(q, limit=limit)
    return MeetingSearchResponse(
        query=q.strip(),
        items=[
            MeetingSearchHitResponse(
                meeting_id=h.meeting_id,
                meeting_title=h.meeting_title,
                started_at=h.started_at,
                hit_type=h.hit_type,  # type: ignore[arg-type]
                utterance_id=h.utterance_id,
                segment_id=h.segment_id,
                speaker_name=h.speaker_name,
                start_ms=h.start_ms,
                snippet=h.snippet,
            )
            for h in hits
        ],
    )


@router.delete("/meetings/{meeting_id}", response_model=MeetingDeleteResponse)
async def delete_meeting(
    meeting_id: str,
    request: Request,
) -> MeetingDeleteResponse:
    service = _get_v1enh_service(request)
    service.delete_meeting(meeting_id)
    return MeetingDeleteResponse(deleted=True, meeting_id=meeting_id)


# ---------------------------------------------------------------------------
# 3.1 Post-Meeting Summary & Multi-Format Export (md / docx / html)
# ---------------------------------------------------------------------------


@router.post("/meetings/{meeting_id}/summary", response_model=SummaryResponse)
async def generate_meeting_summary_route(
    meeting_id: str,
    request: Request,
    payload: SummaryGenerateRequest | None = None,
) -> SummaryResponse:
    service = _get_v1enh_service(request)
    force = payload.force_regenerate if payload is not None else False
    rec = await service.generate_summary(meeting_id, force_regenerate=force)
    return _to_summary_response(rec)


@router.get("/meetings/{meeting_id}/summary", response_model=SummaryResponse)
async def get_meeting_summary_route(
    meeting_id: str,
    request: Request,
) -> SummaryResponse:
    service = _get_v1enh_service(request)
    rec = service.get_summary(meeting_id)
    return _to_summary_response(rec)


@router.put("/meetings/{meeting_id}/summary", response_model=SummaryResponse)
async def update_meeting_summary_route(
    meeting_id: str,
    payload: SummaryUpdateRequest,
    request: Request,
) -> SummaryResponse:
    service = _get_v1enh_service(request)
    rec = service.update_summary(meeting_id, content_md=payload.content_md)
    return _to_summary_response(rec)


@router.get("/meetings/{meeting_id}/summary/export")
async def export_meeting_summary_route(
    meeting_id: str,
    request: Request,
    format: str = Query(default="md"),
) -> Response:
    service = _get_v1enh_service(request)
    # Rendering (especially DOCX) is CPU-bound: keep it off the event loop so live audio
    # ingestion and WS pushes are not stalled while a summary is exported.
    artifact = await asyncio.to_thread(service.export_summary, meeting_id, format=format)
    return _attachment_response(artifact, ascii_stem=f"{meeting_id}-summary")


@router.get("/meetings/{meeting_id}/transcript/export")
async def export_meeting_transcript_route(
    meeting_id: str,
    request: Request,
    format: str = Query(...),
    channel: str = Query(default="all"),
) -> Response:
    service = _get_v1enh_service(request)
    artifact = await asyncio.to_thread(
        service.export_transcript, meeting_id, format=format, channel=channel
    )
    return _attachment_response(artifact, ascii_stem=f"{meeting_id}-transcript")


# ---------------------------------------------------------------------------
# 3.3 Glossary Terms & Active Hotwords
# IMPORTANT: `/terms/active` MUST be registered before `/terms/{term_id}`!
# ---------------------------------------------------------------------------


@router.get("/terms/active", response_model=ActiveTermsResponse)
async def get_active_terms_route(
    request: Request,
    kb_ids: str | None = Query(default=None),
) -> ActiveTermsResponse:
    service = _get_v1enh_service(request)
    parsed_kb_ids: list[str] | None = None
    if kb_ids is not None and kb_ids.strip():
        parsed_kb_ids = [part.strip() for part in kb_ids.split(",") if part.strip()]
    result = service.get_active_terms(parsed_kb_ids)
    return ActiveTermsResponse(
        items=[_to_term_response(item) for item in result.items],
        hotwords=result.hotwords,
    )


@router.get("/kbs/{kb_id}/terms", response_model=KBTermListResponse)
async def list_kb_terms_route(
    kb_id: str,
    request: Request,
) -> KBTermListResponse:
    service = _get_v1enh_service(request)
    items = service.list_kb_terms(kb_id)
    return KBTermListResponse(
        kb_id=kb_id,
        items=[_to_term_response(item) for item in items],
    )


@router.post(
    "/kbs/{kb_id}/terms",
    response_model=KBTermItemResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_kb_term_route(
    kb_id: str,
    payload: KBTermCreateRequest,
    request: Request,
) -> KBTermItemResponse:
    service = _get_v1enh_service(request)
    created = service.create_kb_term(
        kb_id,
        term=payload.term,
        definition=payload.definition,
        source_chunk_id=payload.source_chunk_id,
    )
    return _to_term_response(created)


@router.post("/kbs/{kb_id}/terms/extract", response_model=KBTermExtractResponse)
async def extract_kb_terms_route(
    kb_id: str,
    request: Request,
) -> KBTermExtractResponse:
    service = _get_v1enh_service(request)
    result = await service.extract_kb_terms(kb_id)
    return KBTermExtractResponse(
        kb_id=result.kb_id,
        extracted_count=result.extracted_count,
        skipped_count=result.skipped_count,
        is_mock=result.is_mock,
        items=[_to_term_response(item) for item in result.items],
    )


@router.patch("/terms/{term_id}", response_model=KBTermItemResponse)
async def update_term_route(
    term_id: str,
    payload: KBTermUpdateRequest,
    request: Request,
) -> KBTermItemResponse:
    service = _get_v1enh_service(request)
    updated = service.update_term(
        term_id,
        term=payload.term,
        definition=payload.definition,
    )
    return _to_term_response(updated)


@router.delete("/terms/{term_id}", response_model=KBTermDeleteResponse)
async def delete_term_route(
    term_id: str,
    request: Request,
) -> KBTermDeleteResponse:
    service = _get_v1enh_service(request)
    service.delete_term(term_id)
    return KBTermDeleteResponse(deleted=True, term_id=term_id)


# ---------------------------------------------------------------------------
# 3.4 Local Usage & Cost Estimation
# ---------------------------------------------------------------------------


@router.get("/usage/summary", response_model=UsageSummaryResponse)
async def get_usage_summary_route(
    request: Request,
    meeting_id: str | None = Query(default=None),
) -> UsageSummaryResponse:
    service = _get_v1enh_service(request)
    result = service.get_usage_summary(meeting_id=meeting_id)
    return UsageSummaryResponse(
        meeting=(
            MeetingUsageSummaryResponse(
                meeting_id=result.meeting.meeting_id,
                asr_duration_s=result.meeting.asr_duration_s,
                llm_input_tokens=result.meeting.llm_input_tokens,
                llm_output_tokens=result.meeting.llm_output_tokens,
                embedding_tokens=result.meeting.embedding_tokens,
                estimated_cost_cny=result.meeting.estimated_cost_cny,
                has_mock_usage=result.meeting.has_mock_usage,
            )
            if result.meeting is not None
            else None
        ),
        total=TotalUsageSummaryResponse(
            meeting_count=result.total.meeting_count,
            asr_duration_s=result.total.asr_duration_s,
            llm_input_tokens=result.total.llm_input_tokens,
            llm_output_tokens=result.total.llm_output_tokens,
            embedding_tokens=result.total.embedding_tokens,
            estimated_cost_cny=result.total.estimated_cost_cny,
            has_mock_usage=result.total.has_mock_usage,
        ),
    )


@router.get("/usage/by-provider", response_model=UsageByProviderResponse)
async def get_usage_by_provider_route(
    request: Request,
    range_key: Literal["30d", "month", "all"] = Query(default="30d", alias="range"),
    tz_offset_minutes: int = Query(default=0, ge=-720, le=840),
    include_mock: bool = Query(default=False),
) -> UsageByProviderResponse:
    service = _get_v1enh_service(request)
    result = service.get_usage_by_provider(
        range_key=range_key,
        tz_offset_minutes=tz_offset_minutes,
        include_mock=include_mock,
    )
    return UsageByProviderResponse(
        window=UsageWindowResponse(
            range=result.window.range,
            from_=result.window.start_iso,
            to=result.window.end_iso,
            tz_offset_minutes=result.window.tz_offset_minutes,
        ),
        pricing_updated_at=result.pricing_updated_at,
        items=[
            ProviderUsageItemResponse(
                kind=item.kind,  # type: ignore[arg-type]
                provider=item.provider,
                model=item.model,
                is_mock=item.is_mock,
                record_count=item.record_count,
                audio_s=item.audio_s,
                input_tokens=item.input_tokens,
                output_tokens=item.output_tokens,
                estimated_cost_cny=item.estimated_cost_cny,
                unit_price_ref=UnitPriceRefResponse(
                    basis=item.unit_price_ref.basis,
                    label=item.unit_price_ref.label,
                    unit=item.unit_price_ref.unit,
                    cny_per_unit=item.unit_price_ref.cny_per_unit,
                    input_cny_per_1k=item.unit_price_ref.input_cny_per_1k,
                    output_cny_per_1k=item.unit_price_ref.output_cny_per_1k,
                    updated_at=item.unit_price_ref.updated_at,
                ),
            )
            for item in result.items
        ],
        total=ProviderUsageTotalResponse(
            record_count=result.total.record_count,
            asr_duration_s=result.total.asr_duration_s,
            llm_input_tokens=result.total.llm_input_tokens,
            llm_output_tokens=result.total.llm_output_tokens,
            embedding_tokens=result.total.embedding_tokens,
            estimated_cost_cny=result.total.estimated_cost_cny,
            has_mock_usage=result.total.has_mock_usage,
        ),
    )


@router.get("/usage/daily", response_model=UsageDailyResponse)
async def get_usage_daily_route(
    request: Request,
    range_key: Literal["7d", "30d", "month"] = Query(default="7d", alias="range"),
    tz_offset_minutes: int = Query(default=0, ge=-720, le=840),
    include_mock: bool = Query(default=False),
) -> UsageDailyResponse:
    service = _get_v1enh_service(request)
    result = service.get_daily_usage(
        range_key=range_key,
        tz_offset_minutes=tz_offset_minutes,
        include_mock=include_mock,
    )
    return UsageDailyResponse(
        window=UsageWindowResponse(
            range=result.window.range,
            from_=result.window.start_iso,
            to=result.window.end_iso,
            tz_offset_minutes=result.window.tz_offset_minutes,
        ),
        days=[
            DailyUsageItemResponse(
                date=day.date,
                asr_audio_s=day.asr_audio_s,
                llm_input_tokens=day.llm_input_tokens,
                llm_output_tokens=day.llm_output_tokens,
                embedding_tokens=day.embedding_tokens,
                estimated_cost_cny=day.estimated_cost_cny,
                has_mock_usage=day.has_mock_usage,
            )
            for day in result.days
        ],
    )
