"""Windows WASAPI dual-channel audio capture provider with cross-platform mock fallback.

Lazily imports `pyaudiowpatch` only on `win32` so Linux CI and headless environments
never fail on import and explicitly report `backend="mock", is_mock=True`.
"""

from __future__ import annotations

import logging
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal

from app.core.errors import AppError, ErrorCode
from app.providers.audio_resampler import PCMResamplerFramer, compute_pcm_rms
from app.providers.base import AudioCaptureProvider, AudioDeviceInfo, AudioDeviceInventory

logger = logging.getLogger(__name__)

AudioChannel = Literal["loopback", "mic"]

DEFAULT_MOCK_OUTPUT = AudioDeviceInfo(
    id="default",
    name="跟随系统默认输出设备",
    is_default=True,
    is_loopback=True,
    sample_rate=48000,
    channels=2,
)
DEFAULT_MOCK_INPUT = AudioDeviceInfo(
    id="default",
    name="跟随系统默认麦克风",
    is_default=True,
    is_loopback=False,
    sample_rate=48000,
    channels=1,
)


def _mock_inventory() -> AudioDeviceInventory:
    return AudioDeviceInventory(
        outputs=[DEFAULT_MOCK_OUTPUT],
        inputs=[DEFAULT_MOCK_INPUT],
        backend="mock",
        is_mock=True,
    )


def _load_pyaudiowpatch() -> Any | None:
    """Lazy import of `pyaudiowpatch` restricted to Windows."""
    if sys.platform != "win32":
        return None
    try:
        import pyaudiowpatch as pyaudio  # type: ignore[import-not-found]
    except Exception:
        return None
    return pyaudio


@dataclass
class _OpenedAudioStream:
    """Handle wrapping a blocking audio read loop (real PyAudio stream or injected test stub)."""

    sample_rate: int
    channels: int
    sample_width: int
    read_chunk: Callable[[], bytes]
    close: Callable[[], None]
    is_float: bool = False


class DeviceCaptureWorker:
    """Background capture loop for a single channel with 3-attempt fault retry."""

    def __init__(
        self,
        *,
        channel: AudioChannel,
        device_id: str,
        opener: Callable[[AudioChannel, str], _OpenedAudioStream],
        on_frame: Callable[[AudioChannel, bytes, float], None],
        on_error: Callable[[AudioChannel, str, str], None],
        max_retries: int = 3,
        retry_delay_s: float = 0.25,
    ) -> None:
        self.channel = channel
        self.device_id = device_id
        self._opener = opener
        self._on_frame = on_frame
        self._on_error = on_error
        self._max_retries = max(1, int(max_retries))
        self._retry_delay_s = max(0.0, float(retry_delay_s))

        self._stop_event = threading.Event()
        self._pause_event = threading.Event()
        self._thread: threading.Thread | None = None
        self.attempts_made = 0
        self.failed_permanently = False

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._pause_event.clear()
        self.failed_permanently = False
        self._thread = threading.Thread(
            target=self._run_loop,
            name=f"mc-audio-{self.channel}",
            daemon=True,
        )
        self._thread.start()

    def pause(self) -> None:
        self._pause_event.set()

    def resume(self) -> None:
        self._pause_event.clear()

    def stop(self, *, timeout: float = 2.0) -> None:
        self._stop_event.set()
        self._pause_event.clear()
        if self._thread is not None:
            self._thread.join(timeout=timeout)
            self._thread = None

    def _run_loop(self) -> None:
        consecutive_failures = 0
        while not self._stop_event.is_set():
            stream: _OpenedAudioStream | None = None
            try:
                self.attempts_made += 1
                stream = self._opener(self.channel, self.device_id)
                framer = PCMResamplerFramer(
                    input_sample_rate=stream.sample_rate,
                    input_channels=stream.channels,
                    sample_width=stream.sample_width,
                    is_float=stream.is_float,
                )
                consecutive_failures = 0
                while not self._stop_event.is_set():
                    raw = stream.read_chunk()
                    if self._stop_event.is_set():
                        break
                    if not raw:
                        self._stop_event.wait(0.01)
                        continue
                    if self._pause_event.is_set():
                        continue
                    for pcm_frame in framer.push(raw):
                        rms = compute_pcm_rms(pcm_frame)
                        self._on_frame(self.channel, pcm_frame, rms)
            except Exception as exc:
                if self._stop_event.is_set():
                    break
                consecutive_failures += 1
                logger.warning(
                    "Audio capture error on channel=%s (attempt %d/%d): %s",
                    self.channel,
                    consecutive_failures,
                    self._max_retries,
                    type(exc).__name__,
                )
                if consecutive_failures >= self._max_retries:
                    self.failed_permanently = True
                    self._on_error(
                        self.channel,
                        "AUDIO_DEVICE_UNAVAILABLE",
                        f"Audio capture on {self.channel} failed after {self._max_retries} retries: {exc}",
                    )
                    return
                if self._retry_delay_s > 0:
                    self._stop_event.wait(self._retry_delay_s)
            finally:
                if stream is not None:
                    try:
                        stream.close()
                    except Exception:
                        pass


class WasapiAudioCaptureProvider(AudioCaptureProvider):
    """Real Windows WASAPI Loopback + Microphone capture provider with graceful mock fallback."""

    def __init__(
        self,
        *,
        pyaudio_module_loader: Callable[[], Any | None] | None = None,
        stream_opener: Callable[[AudioChannel, str], _OpenedAudioStream] | None = None,
        retry_delay_s: float = 0.25,
    ) -> None:
        self._loader = pyaudio_module_loader or _load_pyaudiowpatch
        self._custom_opener = stream_opener
        self._retry_delay_s = retry_delay_s
        self._last_is_mock = True
        self._has_real_outputs = False
        self._has_real_inputs = False
        self._pyaudio_module: Any | None = None
        self._pa: Any | None = None
        self._pa_lock = threading.RLock()
        self._open_streams: set[Any] = set()

    @property
    def is_mock(self) -> bool:
        return self._last_is_mock

    def _ensure_pyaudio(self) -> tuple[Any, Any]:
        with self._pa_lock:
            if self._pa is None:
                pyaudio = self._pyaudio_module or self._loader()
                if pyaudio is None:
                    raise RuntimeError("WASAPI audio capture unavailable on this platform")
                self._pyaudio_module = pyaudio
                self._pa = pyaudio.PyAudio()
            return self._pyaudio_module, self._pa

    def prepare_live_capture(self) -> None:
        self._ensure_pyaudio()

    def shutdown(self) -> None:
        with self._pa_lock:
            streams = list(self._open_streams)
            self._open_streams.clear()
            for stream in streams:
                try:
                    stream.stop_stream()
                except Exception:
                    pass
                try:
                    stream.close()
                except Exception:
                    pass
            pa = self._pa
            self._pa = None
            self._pyaudio_module = None
            if pa is not None:
                try:
                    pa.terminate()
                except Exception:
                    pass

    def _release_stream(self, stream: Any) -> None:
        with self._pa_lock:
            self._open_streams.discard(stream)
            try:
                stream.stop_stream()
            except Exception:
                pass
            try:
                stream.close()
            except Exception:
                pass

    def list_device_inventory(self) -> AudioDeviceInventory:
        try:
            with self._pa_lock:
                pyaudio, pa = self._ensure_pyaudio()
                wasapi_info = pa.get_host_api_info_by_type(pyaudio.paWASAPI)
                wasapi_index = int(wasapi_info["index"])
                default_output_idx = int(wasapi_info.get("defaultOutputDevice", -1))
                default_input_idx = int(wasapi_info.get("defaultInputDevice", -1))

                default_speaker_name = ""
                if default_output_idx >= 0:
                    try:
                        default_speaker = pa.get_device_info_by_index(default_output_idx)
                        default_speaker_name = str(default_speaker.get("name", ""))
                    except Exception:
                        default_speaker_name = ""

                outputs: list[AudioDeviceInfo] = []
                inputs: list[AudioDeviceInfo] = []

                device_count = int(pa.get_device_count())
                default_loopback_info: AudioDeviceInfo | None = None
                default_mic_info: AudioDeviceInfo | None = None

                for idx in range(device_count):
                    try:
                        dev = pa.get_device_info_by_index(idx)
                    except Exception:
                        continue
                    if int(dev.get("hostApi", -1)) != wasapi_index:
                        continue

                    max_in = int(dev.get("maxInputChannels", 0))
                    if max_in <= 0:
                        continue

                    dev_name = str(dev.get("name", f"WASAPI Device {idx}")).strip()
                    sample_rate = max(8000, int(round(float(dev.get("defaultSampleRate", 48000)))))
                    channels = max(1, min(8, max_in))
                    is_loopback = bool(dev.get("isLoopbackDevice", False))

                    if is_loopback:
                        is_def = bool(
                            default_speaker_name and default_speaker_name in dev_name
                        )
                        info = AudioDeviceInfo(
                            id=f"wasapi-loopback-{idx}",
                            name=dev_name,
                            is_default=is_def,
                            is_loopback=True,
                            sample_rate=sample_rate,
                            channels=channels,
                        )
                        outputs.append(info)
                        if is_def and default_loopback_info is None:
                            default_loopback_info = info
                    else:
                        is_def = idx == default_input_idx
                        info = AudioDeviceInfo(
                            id=f"wasapi-mic-{idx}",
                            name=dev_name,
                            is_default=is_def,
                            is_loopback=False,
                            sample_rate=sample_rate,
                            channels=channels,
                        )
                        inputs.append(info)
                        if is_def and default_mic_info is None:
                            default_mic_info = info

            if not outputs and not inputs:
                self._last_is_mock = True
                self._has_real_outputs = False
                self._has_real_inputs = False
                return _mock_inventory()

            self._has_real_outputs = len(outputs) > 0
            self._has_real_inputs = len(inputs) > 0

            # Prepend canonical "default" alias entries so settings.audio.*="default" always resolves
            resolved_outputs: list[AudioDeviceInfo] = [
                AudioDeviceInfo(
                    id="default",
                    name=(
                        f"跟随系统默认输出设备 ({default_loopback_info.name})"
                        if default_loopback_info is not None
                        else "跟随系统默认输出设备"
                    ),
                    is_default=True,
                    is_loopback=True,
                    sample_rate=(
                        default_loopback_info.sample_rate
                        if default_loopback_info is not None
                        else (outputs[0].sample_rate if outputs else 48000)
                    ),
                    channels=(
                        default_loopback_info.channels
                        if default_loopback_info is not None
                        else (outputs[0].channels if outputs else 2)
                    ),
                ),
                *[
                    AudioDeviceInfo(
                        id=d.id,
                        name=d.name,
                        is_default=False,
                        is_loopback=True,
                        sample_rate=d.sample_rate,
                        channels=d.channels,
                    )
                    for d in outputs
                ],
            ]

            resolved_inputs: list[AudioDeviceInfo] = [
                AudioDeviceInfo(
                    id="default",
                    name=(
                        f"跟随系统默认麦克风 ({default_mic_info.name})"
                        if default_mic_info is not None
                        else "跟随系统默认麦克风"
                    ),
                    is_default=True,
                    is_loopback=False,
                    sample_rate=(
                        default_mic_info.sample_rate
                        if default_mic_info is not None
                        else (inputs[0].sample_rate if inputs else 48000)
                    ),
                    channels=(
                        default_mic_info.channels
                        if default_mic_info is not None
                        else (inputs[0].channels if inputs else 1)
                    ),
                ),
                *[
                    AudioDeviceInfo(
                        id=d.id,
                        name=d.name,
                        is_default=False,
                        is_loopback=False,
                        sample_rate=d.sample_rate,
                        channels=d.channels,
                    )
                    for d in inputs
                ],
            ]

            self._last_is_mock = False
            return AudioDeviceInventory(
                outputs=resolved_outputs,
                inputs=resolved_inputs,
                backend="wasapi",
                is_mock=False,
            )
        except Exception as exc:
            logger.warning("WASAPI device enumeration failed (%s); falling back to mock", exc)
            self._last_is_mock = True
            self._has_real_outputs = False
            self._has_real_inputs = False
            return _mock_inventory()

    def list_devices(self) -> list[dict[str, str]]:
        inv = self.list_device_inventory()
        result: list[dict[str, str]] = []
        for out in inv.outputs:
            result.append({"id": out.id, "name": out.name, "kind": "output"})
        for inp in inv.inputs:
            result.append({"id": inp.id, "name": inp.name, "kind": "input"})
        return result

    def create_capture_worker(
        self,
        *,
        channel: AudioChannel,
        device_id: str,
        on_frame: Callable[[AudioChannel, bytes, float], None],
        on_error: Callable[[AudioChannel, str, str], None],
        max_retries: int = 3,
    ) -> DeviceCaptureWorker:
        opener = self._custom_opener or self._open_wasapi_stream
        return DeviceCaptureWorker(
            channel=channel,
            device_id=device_id,
            opener=opener,
            on_frame=on_frame,
            on_error=on_error,
            max_retries=max_retries,
            retry_delay_s=self._retry_delay_s,
        )

    def probe_live_device(
        self,
        channel: AudioChannel,
        device_id: str = "default",
    ) -> AudioDeviceInfo:
        target_id = (device_id or "default").strip() or "default"
        matched = super().probe_live_device(channel, target_id)
        if channel == "loopback" and not self._has_real_outputs:
            raise AppError(
                code=ErrorCode.AUDIO_DEVICE_UNAVAILABLE,
                status_code=503,
                message="当前系统未检测到可用的 WASAPI 扬声器输出回采（Loopback）设备",
                details={"channel": channel, "device_id": target_id},
            )
        if channel == "mic" and not self._has_real_inputs:
            raise AppError(
                code=ErrorCode.AUDIO_DEVICE_UNAVAILABLE,
                status_code=503,
                message="当前系统未检测到可用的 WASAPI 麦克风输入设备（也可在会前关闭麦克风采集）",
                details={"channel": channel, "device_id": target_id},
            )

        opener = self._custom_opener or self._open_wasapi_stream
        stream: _OpenedAudioStream | None = None
        try:
            stream = opener(channel, target_id)
        except AppError:
            raise
        except Exception as exc:
            label = "系统输出回采" if channel == "loopback" else "麦克风输入"
            raise AppError(
                code=ErrorCode.AUDIO_DEVICE_UNAVAILABLE,
                status_code=503,
                message=f"无法打开{label}设备「{matched.name}」：{exc}",
                details={"channel": channel, "device_id": target_id},
            ) from exc
        finally:
            if stream is not None:
                try:
                    stream.close()
                except Exception:
                    pass
        return matched

    def _open_wasapi_stream(self, channel: AudioChannel, device_id: str) -> _OpenedAudioStream:
        with self._pa_lock:
            pyaudio, pa = self._ensure_pyaudio()
            wasapi_info = pa.get_host_api_info_by_type(pyaudio.paWASAPI)
            wasapi_index = int(wasapi_info["index"])
            target_dev: dict[str, Any] | None = None
            normalized_id = (device_id or "default").strip() or "default"

            if normalized_id != "default":
                prefix = "wasapi-loopback-" if channel == "loopback" else "wasapi-mic-"
                if not normalized_id.startswith(prefix):
                    raise RuntimeError(
                        f"Invalid WASAPI {channel} device identifier: {normalized_id!r}"
                    )
                idx_str = normalized_id[len(prefix) :]
                if not idx_str.isdigit():
                    raise RuntimeError(
                        f"Invalid WASAPI {channel} device index: {normalized_id!r}"
                    )
                try:
                    candidate = pa.get_device_info_by_index(int(idx_str))
                except Exception as exc:
                    raise RuntimeError(
                        f"WASAPI {channel} device {normalized_id!r} not found"
                    ) from exc
                if int(candidate.get("hostApi", -1)) != wasapi_index:
                    raise RuntimeError(
                        f"Device {normalized_id!r} does not belong to Windows WASAPI host API"
                    )
                if int(candidate.get("maxInputChannels", 0)) <= 0:
                    raise RuntimeError(
                        f"WASAPI {channel} device {normalized_id!r} has no capture channels"
                    )
                is_loopback = bool(candidate.get("isLoopbackDevice", False))
                if (channel == "loopback") != is_loopback:
                    raise RuntimeError(
                        f"WASAPI device {normalized_id!r} channel mismatch for {channel}"
                    )
                target_dev = candidate
            else:
                if channel == "loopback":
                    if hasattr(pa, "get_default_wasapi_loopback"):
                        target_dev = pa.get_default_wasapi_loopback()
                    else:
                        default_out = pa.get_device_info_by_index(
                            int(wasapi_info["defaultOutputDevice"])
                        )
                        if not default_out.get("isLoopbackDevice"):
                            for lb in pa.get_loopback_device_info_generator():
                                if default_out["name"] in lb["name"]:
                                    target_dev = lb
                                    break
                        else:
                            target_dev = default_out
                else:
                    default_in_idx = int(wasapi_info["defaultInputDevice"])
                    if default_in_idx < 0:
                        raise RuntimeError("No default WASAPI microphone available")
                    target_dev = pa.get_device_info_by_index(default_in_idx)

            if target_dev is None:
                raise RuntimeError(f"No WASAPI {channel} device available for {normalized_id!r}")

            sample_rate = max(8000, int(round(float(target_dev["defaultSampleRate"]))))
            channels = max(1, int(target_dev["maxInputChannels"]))
            frames_per_buffer = max(256, int(sample_rate * 0.04))

            stream = pa.open(
                format=pyaudio.paInt16,
                channels=channels,
                rate=sample_rate,
                frames_per_buffer=frames_per_buffer,
                input=True,
                input_device_index=int(target_dev["index"]),
            )
            self._open_streams.add(stream)

        closed = False

        def _read() -> bytes:
            return bytes(stream.read(frames_per_buffer, exception_on_overflow=False))

        def _close() -> None:
            nonlocal closed
            if closed:
                return
            closed = True
            self._release_stream(stream)

        return _OpenedAudioStream(
            sample_rate=sample_rate,
            channels=channels,
            sample_width=2,
            read_chunk=_read,
            close=_close,
            is_float=False,
        )
