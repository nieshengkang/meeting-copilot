"""M4 Semantic Segments, RAG Explanations, and Follow-up Ask REST routes (Contract 04 §3)."""

from __future__ import annotations

from fastapi import APIRouter, Body, Depends, Request, status

from app.api.schemas import (
    CitationItemResponse,
    ExplainNowAcceptedResponse,
    ExplainNowRequest,
    ExplanationItemResponse,
    ExplanationSectionsResponse,
    MeetingAskAcceptedResponse,
    MeetingAskRequest,
    MeetingQAItemResponse,
    MeetingQAListResponse,
    SegmentFeedbackRequest,
    SegmentFeedbackResponse,
    SegmentItemResponse,
    SegmentListResponse,
    SegmentRegenerateAcceptedResponse,
    SegmentRegenerateRequest,
)
from app.core.security import require_auth_token
from app.domain.explain.service import ExplainService
from app.storage.explain_repo import (
    CitationRecord,
    ExplanationRecord,
    MeetingQARecord,
    SegmentRecord,
)

router = APIRouter(
    prefix="/api/v1",
    tags=["explain"],
    dependencies=[Depends(require_auth_token)],
)


def _get_explain_service(request: Request) -> ExplainService:
    return request.app.state.explain_service


def _to_citation_response(c: CitationRecord) -> CitationItemResponse:
    return CitationItemResponse(
        citation_index=c.citation_index,
        chunk_id=c.chunk_id,
        doc_id=c.doc_id,
        kb_id=c.kb_id,
        doc_name=c.doc_name,
        version=c.version,
        heading_path=c.heading_path,
        snippet=c.snippet,
        score=c.score,
    )


def _to_explanation_response(exp: ExplanationRecord) -> ExplanationItemResponse:
    verbosity = (
        exp.verbosity
        if exp.verbosity in {"concise", "standard", "detailed"}
        else "standard"
    )
    return ExplanationItemResponse(
        segment_id=exp.segment_id,
        verbosity=verbosity,  # type: ignore[arg-type]
        sections=ExplanationSectionsResponse(
            talk=exp.talk_md,
            logic=exp.logic_md,
            relation=exp.relation_md,
            questions=exp.questions_md,
        ),
        content_md=exp.content_md,
        citations=[_to_citation_response(c) for c in exp.citations],
        model=exp.model,
        provider=exp.provider,
        is_mock=exp.is_mock,
        used_fallback=exp.used_fallback,
        latency_ms=exp.latency_ms,
        feedback=exp.feedback,
        error_message=exp.error_message,
    )


def _to_segment_response(seg: SegmentRecord) -> SegmentItemResponse:
    status_val = (
        seg.status
        if seg.status in {"pending", "streaming", "done", "failed"}
        else "pending"
    )
    return SegmentItemResponse(
        segment_id=seg.segment_id,
        meeting_id=seg.meeting_id,
        seq_num=seg.seq_num,
        speaker_id=seg.speaker_id,
        speaker_name=seg.speaker_name,
        speaker_color=seg.speaker_color,
        start_ms=seg.start_ms,
        end_ms=seg.end_ms,
        raw_text=seg.raw_text,
        utterance_ids=seg.utterance_ids,
        is_merged=seg.is_merged,
        status=status_val,  # type: ignore[arg-type]
        explanation=(
            _to_explanation_response(seg.explanation)
            if seg.explanation is not None
            else None
        ),
    )


def _to_qa_response(qa: MeetingQARecord) -> MeetingQAItemResponse:
    status_val = (
        qa.status
        if qa.status in {"streaming", "done", "failed"}
        else "streaming"
    )
    return MeetingQAItemResponse(
        ask_id=qa.ask_id,
        meeting_id=qa.meeting_id,
        segment_id=qa.segment_id,
        selected_text=qa.selected_text,
        question=qa.question,
        answer_md=qa.answer_md,
        citations=[_to_citation_response(c) for c in qa.citations],
        model=qa.model,
        provider=qa.provider,
        is_mock=qa.is_mock,
        status=status_val,  # type: ignore[arg-type]
        error_message=qa.error_message,
        created_at=qa.created_at,
    )


# ---------------------------------------------------------------------------
# 3.1 List Semantic Segments & Explanations for a Meeting
# ---------------------------------------------------------------------------


@router.get("/meetings/{meeting_id}/segments", response_model=SegmentListResponse)
async def list_meeting_segments(
    meeting_id: str,
    request: Request,
) -> SegmentListResponse:
    service = _get_explain_service(request)
    items = service.list_meeting_segments(meeting_id)
    return SegmentListResponse(
        meeting_id=meeting_id,
        items=[_to_segment_response(seg) for seg in items],
    )


# ---------------------------------------------------------------------------
# 3.2 Manual Immediate Segment & Explain (`explain-now`)
# ---------------------------------------------------------------------------


@router.post(
    "/meetings/{meeting_id}/explain-now",
    response_model=ExplainNowAcceptedResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def trigger_explain_now(
    meeting_id: str,
    request: Request,
    payload: ExplainNowRequest | None = Body(default=None),
) -> ExplainNowAcceptedResponse:
    service = _get_explain_service(request)
    seg = await service.explain_now(
        meeting_id,
        utterance_id=payload.utterance_id if payload is not None else None,
        text=payload.text if payload is not None else None,
    )
    return ExplainNowAcceptedResponse(
        segment_id=seg.segment_id,
        meeting_id=seg.meeting_id,
        is_merged=seg.is_merged,
        status="pending",
    )


# ---------------------------------------------------------------------------
# 3.3 Regenerate Explanation for a Segment
# ---------------------------------------------------------------------------


@router.post(
    "/segments/{segment_id}/regenerate",
    response_model=SegmentRegenerateAcceptedResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def regenerate_segment_explanation(
    segment_id: str,
    request: Request,
    payload: SegmentRegenerateRequest | None = Body(default=None),
) -> SegmentRegenerateAcceptedResponse:
    service = _get_explain_service(request)
    seg = await service.regenerate_segment(
        segment_id,
        verbosity=payload.verbosity if payload is not None else None,
    )
    return SegmentRegenerateAcceptedResponse(
        segment_id=seg.segment_id,
        status="streaming",
    )


# ---------------------------------------------------------------------------
# 3.4 Explanation Card Thumbs-up / Thumbs-down Feedback
# ---------------------------------------------------------------------------


@router.patch(
    "/segments/{segment_id}/feedback",
    response_model=SegmentFeedbackResponse,
)
async def patch_segment_feedback(
    segment_id: str,
    payload: SegmentFeedbackRequest,
    request: Request,
) -> SegmentFeedbackResponse:
    service = _get_explain_service(request)
    updated_feedback = service.update_segment_feedback(
        segment_id,
        feedback=payload.feedback,
    )
    return SegmentFeedbackResponse(
        segment_id=segment_id,
        feedback=updated_feedback,  # type: ignore[arg-type]
    )


# ---------------------------------------------------------------------------
# 3.5 In-Meeting Follow-up Ask & List Q&As
# ---------------------------------------------------------------------------


@router.post(
    "/meetings/{meeting_id}/ask",
    response_model=MeetingAskAcceptedResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def create_meeting_ask(
    meeting_id: str,
    payload: MeetingAskRequest,
    request: Request,
) -> MeetingAskAcceptedResponse:
    service = _get_explain_service(request)
    qa = await service.ask_question(
        meeting_id,
        question=payload.question,
        selected_text=payload.selected_text,
        segment_id=payload.segment_id,
    )
    return MeetingAskAcceptedResponse(
        ask_id=qa.ask_id,
        meeting_id=qa.meeting_id,
        segment_id=qa.segment_id,
        selected_text=qa.selected_text,
        question=qa.question,
        status="streaming",
        is_mock=qa.is_mock,
    )


@router.get("/meetings/{meeting_id}/qas", response_model=MeetingQAListResponse)
async def list_meeting_qas(
    meeting_id: str,
    request: Request,
) -> MeetingQAListResponse:
    service = _get_explain_service(request)
    items = service.list_meeting_qas(meeting_id)
    return MeetingQAListResponse(
        meeting_id=meeting_id,
        items=[_to_qa_response(item) for item in items],
    )
