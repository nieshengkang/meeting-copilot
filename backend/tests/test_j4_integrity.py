"""Independent review counterexamples for K2, K6 and startup."""

import asyncio
from types import SimpleNamespace

from app.domain.realtime.service import RealtimeService


def test_capture_stop_requires_worker_exit():
    service = object.__new__(RealtimeService)
    service._trusted_capture = True
    service._captured_channels = {"mic"}
    worker = SimpleNamespace(
        channel="mic",
        attempts_made=1,
        failed_permanently=False,
        _thread=SimpleNamespace(is_alive=lambda: True),
    )
    worker.stop = lambda: setattr(worker, "_thread", None)
    asyncio.run(service._stop_capture(worker))
    assert not service._trusted_capture


def test_resume_failure_disqualifies_capture():
    async def broken():
        raise OSError("synthetic")

    service = object.__new__(RealtimeService)
    service._trusted_capture = True
    service._asr_sessions = {"mic": SimpleNamespace(resume=broken)}
    service._replay_resume_event = asyncio.Event()
    service._capture_workers = {}
    service._ensure_audio_ingress = lambda _: None
    service._meeting_id = None
    asyncio.run(service._resume_locked())
    assert not service._trusted_capture
