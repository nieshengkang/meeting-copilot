"""M3 Realtime Audio, Meetings, Speakers, Utterances, and Replay REST routes (Contract 03)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, File, Form, Request, UploadFile, status

from app.api.schemas import (
    AudioDeviceResponse,
    AudioDevicesResponse,
    CurrentMeetingResponse,
    MeetingKbScopeResponse,
    MeetingKbScopeUpdateRequest,
    MeetingSummaryResponse,
    ReclusterApplyRequest,
    ReclusterApplyResponse,
    ReclusterSuggestResponse,
    ReclusterSuggestionResponse,
    ReplayAcceptedResponse,
    SpeakerRenameRequest,
    SpeakerListResponse,
    SpeakerResponse,
    UtteranceSpeakerUpdateRequest,
    UtteranceListResponse,
    UtteranceResponse,
    VoiceprintClearResponse,
)
from app.core.errors import AppError, ErrorCode
from app.core.security import require_auth_token
from app.domain.realtime.replay import MAX_REPLAY_BYTES
from app.domain.realtime.service import RealtimeService
from app.storage.meeting_repo import MeetingRecord

router = APIRouter(
    prefix="/api/v1",
    tags=["realtime"],
    dependencies=[Depends(require_auth_token)],
)

_UPLOAD_READ_CHUNK_SIZE = 1024 * 1024  # 1 MiB


def _get_realtime_service(request: Request) -> RealtimeService:
    return request.app.state.realtime_service


def _to_meeting_response(meeting: MeetingRecord) -> MeetingSummaryResponse:
    return MeetingSummaryResponse(
        id=meeting.id,
        title=meeting.title,
        kb_ids=meeting.kb_ids,
        status=meeting.status,
        source_mode=meeting.source_mode,
        started_at=meeting.started_at,
        ended_at=meeting.ended_at,
        duration_s=meeting.duration_s,
        created_at=meeting.created_at,
    )


async def _read_replay_bounded(upload: UploadFile) -> bytes:
    """Read uploaded replay file in chunks, failing fast with 413 if > 50 MB."""
    chunks: list[bytes] = []
    total = 0
    while True:
        piece = await upload.read(_UPLOAD_READ_CHUNK_SIZE)
        if not piece:
            break
        total += len(piece)
        if total > MAX_REPLAY_BYTES:
            raise AppError(
                code=ErrorCode.FILE_TOO_LARGE,
                status_code=413,
                message="Replay file exceeds the 50 MB size limit",
                details={"max_bytes": MAX_REPLAY_BYTES},
            )
        chunks.append(piece)
    return b"".join(chunks)


# ---------------------------------------------------------------------------
# 4.1 Audio Device Enumeration
# ---------------------------------------------------------------------------


@router.get("/audio/devices", response_model=AudioDevicesResponse)
async def get_audio_devices(request: Request) -> AudioDevicesResponse:
    service = _get_realtime_service(request)
    inventory = service.list_audio_devices()
    return AudioDevicesResponse(
        outputs=[
            AudioDeviceResponse(
                id=d.id,
                name=d.name,
                is_default=d.is_default,
                is_loopback=d.is_loopback,
                sample_rate=d.sample_rate,
                channels=d.channels,
            )
            for d in inventory.outputs
        ],
        inputs=[
            AudioDeviceResponse(
                id=d.id,
                name=d.name,
                is_default=d.is_default,
                is_loopback=d.is_loopback,
                sample_rate=d.sample_rate,
                channels=d.channels,
            )
            for d in inventory.inputs
        ],
        backend=inventory.backend,
        is_mock=inventory.is_mock,
    )


# ---------------------------------------------------------------------------
# 4.2 Current/History Meetings, Utterances & Speaker Rename
# ---------------------------------------------------------------------------


@router.get("/meetings/current", response_model=CurrentMeetingResponse)
async def get_current_meeting(request: Request) -> CurrentMeetingResponse:
    service = _get_realtime_service(request)
    meeting = service.get_current_meeting()
    return CurrentMeetingResponse(
        meeting=_to_meeting_response(meeting) if meeting is not None else None
    )


@router.put("/meetings/{meeting_id}/kb-scope", response_model=MeetingKbScopeResponse)
async def update_meeting_kb_scope(
    meeting_id: str,
    payload: MeetingKbScopeUpdateRequest,
    request: Request,
) -> MeetingKbScopeResponse:
    service = _get_realtime_service(request)
    updated = service.update_meeting_kb_scope(meeting_id, payload.kb_ids)
    return MeetingKbScopeResponse(
        meeting_id=updated.id,
        kb_ids=updated.kb_ids,
    )


@router.get("/meetings/{meeting_id}/utterances", response_model=UtteranceListResponse)
async def list_meeting_utterances(
    meeting_id: str,
    request: Request,
) -> UtteranceListResponse:
    service = _get_realtime_service(request)
    items = service.list_meeting_utterances(meeting_id)
    return UtteranceListResponse(
        meeting_id=meeting_id,
        items=[
            UtteranceResponse(
                utterance_id=u.utterance_id,
                meeting_id=u.meeting_id,
                speaker_id=u.speaker_id,
                speaker_name=u.speaker_name,
                speaker_color=u.speaker_color,
                channel=u.channel,  # type: ignore[arg-type]
                text=u.text,
                start_ms=u.start_ms,
                end_ms=u.end_ms,
                speaker_confidence=u.speaker_confidence,
                created_at=u.created_at,
            )
            for u in items
        ],
    )


@router.patch("/speakers/{speaker_id}", response_model=SpeakerResponse)
async def rename_speaker(
    speaker_id: str,
    payload: SpeakerRenameRequest,
    request: Request,
) -> SpeakerResponse:
    service = _get_realtime_service(request)
    updated = await service.rename_speaker(speaker_id, payload.name)
    return _to_speaker_response(updated)


def _to_speaker_response(speaker) -> SpeakerResponse:
    return SpeakerResponse(
        id=speaker.id,
        name=speaker.name,
        role=speaker.role,
        color=speaker.color,
        created_at=speaker.created_at,
        updated_at=speaker.updated_at,
        meeting_id=speaker.meeting_id,
        is_persistent=speaker.is_persistent,
        has_voiceprint=speaker.has_voiceprint,
        sample_duration_ms=speaker.sample_duration_ms,
    )


def _to_utterance_response(item) -> UtteranceResponse:
    return UtteranceResponse(
        utterance_id=item.utterance_id,
        meeting_id=item.meeting_id,
        speaker_id=item.speaker_id,
        speaker_name=item.speaker_name,
        speaker_color=item.speaker_color,
        channel=item.channel,  # type: ignore[arg-type]
        text=item.text,
        start_ms=item.start_ms,
        end_ms=item.end_ms,
        speaker_confidence=item.speaker_confidence,
        created_at=item.created_at,
    )


@router.patch(
    "/meetings/{meeting_id}/utterances/{utterance_id}/speaker",
    response_model=UtteranceResponse,
)
async def update_utterance_speaker(
    meeting_id: str,
    utterance_id: str,
    payload: UtteranceSpeakerUpdateRequest,
    request: Request,
) -> UtteranceResponse:
    service = _get_realtime_service(request)
    updated = await service.update_utterance_speaker(
        meeting_id=meeting_id,
        utterance_id=utterance_id,
        target_speaker_id=payload.target_speaker_id,
        new_speaker_name=payload.new_speaker_name,
        rebind_voiceprint=payload.rebind_voiceprint,
    )
    return _to_utterance_response(updated)


@router.get("/speakers", response_model=SpeakerListResponse)
async def list_speakers(
    request: Request,
    scope: str | None = None,
    meeting_id: str | None = None,
) -> SpeakerListResponse:
    service = _get_realtime_service(request)
    items = service.list_speakers(scope=scope, meeting_id=meeting_id)
    return SpeakerListResponse(items=[_to_speaker_response(item) for item in items])


@router.delete("/speakers/voiceprints", response_model=VoiceprintClearResponse)
async def clear_all_voiceprints(request: Request) -> VoiceprintClearResponse:
    service = _get_realtime_service(request)
    outcome = await service.clear_all_speaker_voiceprints()
    return VoiceprintClearResponse(
        cleared=True,
        speaker_id=None,
        cleared_count=outcome.cleared_count,
        utterance_voiceprint_count=outcome.utterance_voiceprint_count,
    )


@router.delete(
    "/speakers/{speaker_id}/voiceprint",
    response_model=VoiceprintClearResponse,
)
async def clear_speaker_voiceprint(
    speaker_id: str,
    request: Request,
) -> VoiceprintClearResponse:
    service = _get_realtime_service(request)
    outcome = await service.clear_speaker_voiceprint(speaker_id)
    return VoiceprintClearResponse(
        cleared=True,
        speaker_id=speaker_id,
        cleared_count=outcome.cleared_count,
        utterance_voiceprint_count=outcome.utterance_voiceprint_count,
    )


# ---------------------------------------------------------------------------
# 4.2.1 Global Re-clustering Suggestions & Apply (Wave 18 / CCR-018)
# ---------------------------------------------------------------------------


@router.post(
    "/meetings/{meeting_id}/speakers/recluster",
    response_model=ReclusterSuggestResponse,
)
async def suggest_meeting_recluster(
    meeting_id: str,
    request: Request,
) -> ReclusterSuggestResponse:
    service = _get_realtime_service(request)
    result = await service.suggest_recluster(meeting_id)
    return ReclusterSuggestResponse(
        meeting_id=meeting_id,
        cluster_count=result.cluster_count,
        utterance_count=result.utterance_count,
        match_threshold=result.match_threshold,
        suggestions=[
            ReclusterSuggestionResponse(
                utterance_id=item.utterance_id,
                current_speaker_id=item.current_speaker_id,
                current_speaker_name=item.current_speaker_name,
                suggested_speaker_id=item.suggested_speaker_id,
                suggested_speaker_name=item.suggested_speaker_name,
                is_new_speaker=item.is_new_speaker,
                confidence=item.confidence,
                text_snippet=item.text_snippet,
            )
            for item in result.suggestions
        ],
    )


@router.post(
    "/meetings/{meeting_id}/speakers/recluster/apply",
    response_model=ReclusterApplyResponse,
)
async def apply_meeting_recluster(
    meeting_id: str,
    payload: ReclusterApplyRequest,
    request: Request,
) -> ReclusterApplyResponse:
    service = _get_realtime_service(request)
    outcome = await service.apply_recluster(
        meeting_id,
        [(item.utterance_id, item.speaker_id) for item in payload.assignments],
    )
    created = [_to_speaker_response(speaker) for speaker in outcome.created_speakers]
    updated = [_to_speaker_response(speaker) for speaker in outcome.updated_speakers]
    return ReclusterApplyResponse(
        meeting_id=meeting_id,
        applied=True,
        updated_count=outcome.updated_count,
        created_speakers=created,
        removed_speaker_ids=outcome.removed_speaker_ids,
        speakers=[*created, *updated],
    )


# ---------------------------------------------------------------------------
# 4.3 Audio / Script Replay Meeting Simulation
# ---------------------------------------------------------------------------


@router.post(
    "/meetings/replay",
    response_model=ReplayAcceptedResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def start_meeting_replay(
    request: Request,
    file: UploadFile = File(...),
    meeting_title: str | None = Form(None),
    channel: str = Form("loopback"),
    speed: float = Form(1.0),
) -> ReplayAcceptedResponse:
    service = _get_realtime_service(request)
    try:
        file_bytes = await _read_replay_bounded(file)
    finally:
        await file.close()

    result = await service.start_replay(
        raw_filename=file.filename,
        file_bytes=file_bytes,
        meeting_title=meeting_title,
        channel=channel,
        speed=speed,
    )
    return ReplayAcceptedResponse(
        meeting_id=result.meeting_id,
        source_mode=result.source_mode,
        is_mock=result.is_mock,
        frame_count=result.frame_count,
        duration_ms=result.duration_ms,
    )
