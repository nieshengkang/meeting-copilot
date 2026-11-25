"""Startup recovery for meetings orphaned by a previous backend process."""

from __future__ import annotations

from collections.abc import Callable

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.storage.database import DEFAULT_SPEAKER_OTHER_ID


def test_startup_finalizes_orphaned_active_and_paused_meetings(
    app_factory: Callable[..., FastAPI],
    auth_headers: dict[str, str],
) -> None:
    app = app_factory()
    repo = app.state.meeting_repo
    active = repo.create_meeting(
        meeting_id="mtg_orphan_active",
        title="上次进程遗留的进行中会议",
        status="active",
    )
    paused = repo.create_meeting(
        meeting_id="mtg_orphan_paused",
        title="上次进程遗留的暂停会议",
        status="paused",
    )
    short_orphan = repo.create_meeting(
        meeting_id="mtg_orphan_subsecond",
        title="短于一秒的遗留会议",
        status="active",
    )
    already_ended = repo.create_meeting(
        meeting_id="mtg_already_ended",
        title="已正常结束的历史会议",
        status="active",
    )
    repo.update_meeting_status(
        already_ended.id,
        status="ended",
        ended_at="2026-11-24T10:00:00Z",
        duration_s=640,
    )

    repo.create_utterance(
        utterance_id="utt_paused_1",
        meeting_id=paused.id,
        speaker_id=DEFAULT_SPEAKER_OTHER_ID,
        channel="system",
        text="第一句转写",
        start_ms=1000,
        end_ms=125_400,
    )
    repo.create_utterance(
        utterance_id="utt_short_1",
        meeting_id=short_orphan.id,
        speaker_id=DEFAULT_SPEAKER_OTHER_ID,
        channel="system",
        text="你好",
        start_ms=0,
        end_ms=450,
    )

    with TestClient(app) as client:
        recovered_active = repo.get_meeting(active.id)
        assert recovered_active is not None
        assert recovered_active.status == "ended"
        assert recovered_active.ended_at is not None
        assert recovered_active.duration_s == 0

        recovered_paused = repo.get_meeting(paused.id)
        assert recovered_paused is not None
        assert recovered_paused.status == "ended"
        assert recovered_paused.ended_at is not None
        assert recovered_paused.duration_s == 125

        recovered_short = repo.get_meeting(short_orphan.id)
        assert recovered_short is not None
        assert recovered_short.status == "ended"
        assert recovered_short.ended_at is not None
        assert recovered_short.duration_s == 1

        untouched = repo.get_meeting(already_ended.id)
        assert untouched is not None
        assert untouched.status == "ended"
        assert untouched.ended_at == "2026-11-24T10:00:00Z"
        assert untouched.duration_s == 640

        for meeting in (active, paused, short_orphan):
            resp = client.delete(f"/api/v1/meetings/{meeting.id}", headers=auth_headers)
            assert resp.status_code == 200
            assert resp.json() == {"deleted": True, "meeting_id": meeting.id}

        # Newly active meeting created after startup must still reject deletion with 409
        live = repo.create_meeting(
            meeting_id="mtg_live_after_startup",
            title="启动后新开始的会议",
            status="active",
        )
        conflict = client.delete(f"/api/v1/meetings/{live.id}", headers=auth_headers)
        assert conflict.status_code == 409
        assert conflict.json()["error"]["code"] == "MEETING_ALREADY_ACTIVE"
