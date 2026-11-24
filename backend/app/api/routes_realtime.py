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
    ReplayAcceptedResponse,
    SpeakerRenameRequest,
    SpeakerResponse,
    UtteranceListResponse,
    UtteranceResponse,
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
    updated = service.rename_speaker(speaker_id, payload.name)
    return SpeakerResponse(
        id=updated.id,
        name=updated.name,
        role=updated.role,
        color=updated.color,
        created_at=updated.created_at,
        updated_at=updated.updated_at,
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
