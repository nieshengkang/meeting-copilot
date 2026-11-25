"""Regression tests for the process-wide WASAPI/PortAudio lifecycle."""

from __future__ import annotations

import threading
import time
from typing import Any

from app.providers.audio_wasapi import WasapiAudioCaptureProvider


class _FakeStream:
    def __init__(self, module: _FakePyAudioModule) -> None:
        self._module = module
        self.closed = False

    def read(self, frame_count: int, exception_on_overflow: bool = False) -> bytes:
        return b"\x00\x00" * max(1, frame_count)

    def stop_stream(self) -> None:
        self._module.stop_calls += 1

    def close(self) -> None:
        self.closed = True
        self._module.close_calls += 1


class _FakePyAudioModule:
    paWASAPI = 13
    paInt16 = 8

    def __init__(self) -> None:
        self.init_calls = 0
        self.open_calls = 0
        self.terminate_calls = 0
        self.stop_calls = 0
        self.close_calls = 0
        self.concurrent_init = False
        self._init_active = False

    def PyAudio(self) -> _FakePyAudio:
        if self._init_active:
            self.concurrent_init = True
        self._init_active = True
        try:
            time.sleep(0.03)
            self.init_calls += 1
            return _FakePyAudio(self)
        finally:
            self._init_active = False


class _FakePyAudio:
    def __init__(self, module: _FakePyAudioModule) -> None:
        self._module = module
        self.streams: list[_FakeStream] = []

    def get_host_api_info_by_type(self, _api_type: int) -> dict[str, Any]:
        return {
            "index": 2,
            "defaultOutputDevice": 2,
            "defaultInputDevice": 3,
        }

    def get_default_wasapi_loopback(self) -> dict[str, Any]:
        return self.get_device_info_by_index(2)

    def get_device_count(self) -> int:
        return 4

    def get_device_info_by_index(self, index: int) -> dict[str, Any]:
        devices = {
            0: {"index": 0, "hostApi": 0, "name": "MME Mic", "maxInputChannels": 1},
            1: {"index": 1, "hostApi": 2, "name": "Speakers", "maxInputChannels": 0},
            2: {
                "index": 2,
                "hostApi": 2,
                "name": "Speakers [Loopback]",
                "maxInputChannels": 2,
                "defaultSampleRate": 48000.0,
                "isLoopbackDevice": True,
            },
            3: {
                "index": 3,
                "hostApi": 2,
                "name": "Microphone",
                "maxInputChannels": 1,
                "defaultSampleRate": 48000.0,
                "isLoopbackDevice": False,
            },
        }
        return devices[index]

    def open(self, **_kwargs: Any) -> _FakeStream:
        self._module.open_calls += 1
        stream = _FakeStream(self._module)
        self.streams.append(stream)
        return stream

    def terminate(self) -> None:
        self._module.terminate_calls += 1


def test_shared_pyaudio_lifecycle_serializes_two_channel_capture() -> None:
    module = _FakePyAudioModule()
    provider = WasapiAudioCaptureProvider(pyaudio_module_loader=lambda: module)

    provider.prepare_live_capture()
    provider.list_device_inventory()

    streams: list[Any] = []
    errors: list[BaseException] = []

    def open_channel(channel: str) -> None:
        try:
            streams.append(provider._open_wasapi_stream(channel, "default"))
        except BaseException as exc:  # pragma: no cover - failure path assertion
            errors.append(exc)

    first = threading.Thread(target=open_channel, args=("loopback",))
    second = threading.Thread(target=open_channel, args=("mic",))
    first.start()
    second.start()
    first.join(timeout=2)
    second.join(timeout=2)

    assert not errors
    assert module.concurrent_init is False
    assert module.init_calls == 1
    assert module.open_calls == 2
    assert module.terminate_calls == 0

    for stream in streams:
        stream.close()
    assert module.close_calls == 2
    assert module.terminate_calls == 0

    provider.shutdown()
    assert module.terminate_calls == 1
    provider.shutdown()
    assert module.terminate_calls == 1


def test_shutdown_closes_active_streams_before_single_terminate() -> None:
    module = _FakePyAudioModule()
    provider = WasapiAudioCaptureProvider(pyaudio_module_loader=lambda: module)

    provider._open_wasapi_stream("loopback", "default")
    provider._open_wasapi_stream("mic", "default")
    assert module.open_calls == 2
    assert module.terminate_calls == 0

    provider.shutdown()
    assert module.stop_calls == 2
    assert module.close_calls == 2
    assert module.terminate_calls == 1
