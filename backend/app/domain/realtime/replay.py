"""Replay file parser and validator for `.wav` audio and `.json` mock scripts.

Guarantees zero persistent raw audio storage on disk: any temporary staging file
used during decoding is deleted immediately in a `finally` block.
"""

from __future__ import annotations

import json
import os
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from app.core.errors import AppError, ErrorCode
from app.providers.audio_resampler import (
    FRAME_DURATION_MS,
    resample_wav_bytes_to_frames,
    synthesize_test_wave_frames,
)
from app.providers.base import AudioChannel

MAX_REPLAY_BYTES = 50 * 1024 * 1024  # 50 MB
VALID_CHANNELS = frozenset({"loopback", "mic"})


@dataclass(frozen=True)
class ScriptUtterance:
    channel: AudioChannel
    text: str
    start_ms: int
    end_ms: int
    partials: list[str]


@dataclass(frozen=True)
class PreparedReplay:
    kind: Literal["wav", "json"]
    title: str
    frames: list[bytes]
    duration_ms: int
    default_channel: AudioChannel
    utterances: list[ScriptUtterance]


def _auto_partials(text: str) -> list[str]:
    """Generate at least one progressive prefix partial from final text."""
    stripped = text.strip()
    if len(stripped) <= 1:
        return [stripped]
    cut = max(1, len(stripped) // 2)
    return [stripped[:cut]]


def _parse_json_script(
    raw_bytes: bytes,
    *,
    fallback_title: str,
    meeting_title: str | None,
    default_channel: AudioChannel,
) -> PreparedReplay:
    try:
        decoded = raw_bytes.decode("utf-8-sig")
        data = json.loads(decoded)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise AppError(
            code=ErrorCode.UNSUPPORTED_AUDIO_FORMAT,
            status_code=400,
            message=f"Invalid JSON replay script: {exc}",
        ) from exc

    script_title = ""
    raw_utterances: Any
    if isinstance(data, dict):
        script_title = str(data.get("title", "")).strip()
        raw_utterances = data.get("utterances")
    elif isinstance(data, list):
        raw_utterances = data
    else:
        raise AppError(
            code=ErrorCode.UNSUPPORTED_AUDIO_FORMAT,
            status_code=400,
            message="JSON replay script must be an object with 'utterances' or a JSON array",
        )

    if not isinstance(raw_utterances, list) or len(raw_utterances) == 0:
        raise AppError(
            code=ErrorCode.UNSUPPORTED_AUDIO_FORMAT,
            status_code=400,
            message="JSON replay script must contain at least one utterance",
        )

    utterances: list[ScriptUtterance] = []
    cursor_ms = 0

    for idx, item in enumerate(raw_utterances):
        if not isinstance(item, dict):
            raise AppError(
                code=ErrorCode.UNSUPPORTED_AUDIO_FORMAT,
                status_code=400,
                message=f"Utterance entry at index {idx} must be a JSON object",
            )

        text = str(item.get("text", "")).strip()
        if not text:
            raise AppError(
                code=ErrorCode.UNSUPPORTED_AUDIO_FORMAT,
                status_code=400,
                message=f"Utterance entry at index {idx} has empty text",
            )

        raw_ch = str(item.get("channel") or default_channel).strip().lower()
        if raw_ch not in VALID_CHANNELS:
            raise AppError(
                code=ErrorCode.UNSUPPORTED_AUDIO_FORMAT,
                status_code=400,
                message=f"Utterance entry at index {idx} has invalid channel {raw_ch!r}",
            )
        channel: AudioChannel = "mic" if raw_ch == "mic" else "loopback"

        raw_start = item.get("start_ms")
        raw_end = item.get("end_ms")
        try:
            start_ms = int(raw_start) if raw_start is not None else cursor_ms
            end_ms = int(raw_end) if raw_end is not None else (start_ms + 1200)
        except (TypeError, ValueError) as exc:
            raise AppError(
                code=ErrorCode.UNSUPPORTED_AUDIO_FORMAT,
                status_code=400,
                message=f"Utterance entry at index {idx} has invalid start_ms/end_ms",
            ) from exc

        if start_ms < 0:
            start_ms = 0
        if end_ms <= start_ms:
            end_ms = start_ms + 400
        cursor_ms = end_ms + 200

        raw_partials = item.get("partials")
        partials: list[str] = []
        if isinstance(raw_partials, list):
            partials = [str(p).strip() for p in raw_partials if str(p).strip()]
        if not partials:
            partials = _auto_partials(text)

        utterances.append(
            ScriptUtterance(
                channel=channel,
                text=text,
                start_ms=start_ms,
                end_ms=end_ms,
                partials=partials,
            )
        )

    total_target_ms = max(FRAME_DURATION_MS, max(u.end_ms for u in utterances))
    # Route synthetic audio through the real soxr + numpy resampler so audio_levels bounce > 0
    frames = synthesize_test_wave_frames(
        total_target_ms,
        freq_hz=440.0,
        amplitude=0.30,
        source_sample_rate=48000,
        source_channels=2,
    )
    duration_ms = len(frames) * FRAME_DURATION_MS

    resolved_title = (
        (meeting_title or "").strip()
        or script_title
        or fallback_title
        or "模拟回放会议"
    )
    return PreparedReplay(
        kind="json",
        title=resolved_title,
        frames=frames,
        duration_ms=duration_ms,
        default_channel=default_channel,
        utterances=utterances,
    )


def parse_replay_upload(
    *,
    raw_filename: str | None,
    file_bytes: bytes,
    meeting_title: str | None = None,
    default_channel: str = "loopback",
) -> PreparedReplay:
    """Validate and decode an uploaded `.wav` or `.json` replay file, leaving zero temp files."""
    if len(file_bytes) > MAX_REPLAY_BYTES:
        raise AppError(
            code=ErrorCode.FILE_TOO_LARGE,
            status_code=413,
            message="Replay file exceeds the 50 MB size limit",
            details={"max_bytes": MAX_REPLAY_BYTES, "actual_bytes": len(file_bytes)},
        )

    norm_channel = default_channel.strip().lower()
    if norm_channel not in VALID_CHANNELS:
        raise AppError(
            code=ErrorCode.VALIDATION_ERROR,
            status_code=422,
            message=f"Invalid channel {default_channel!r}; must be 'loopback' or 'mic'",
        )
    resolved_channel: AudioChannel = "mic" if norm_channel == "mic" else "loopback"

    if not raw_filename:
        raise AppError(
            code=ErrorCode.UNSUPPORTED_AUDIO_FORMAT,
            status_code=400,
            message="Replay filename is missing; upload a .wav or .json file",
        )

    basename = Path(raw_filename.replace("\\", "/")).name
    ext = Path(basename).suffix.lower()
    stem = Path(basename).stem.strip() or "模拟回放会议"

    if ext not in {".wav", ".json"}:
        raise AppError(
            code=ErrorCode.UNSUPPORTED_AUDIO_FORMAT,
            status_code=400,
            message=f"Unsupported replay format {ext or '(none)'!r}; only PCM .wav or .json scripts are supported",
            details={"supported_formats": [".json", ".wav"]},
        )

    # Stage in an ephemeral OS temp file and unlink immediately after decoding so raw audio never persists
    tmp_path: str | None = None
    try:
        with tempfile.NamedTemporaryFile(prefix="mc_replay_", suffix=ext, delete=False) as tf:
            tmp_path = tf.name
            tf.write(file_bytes)

        staged_bytes = Path(tmp_path).read_bytes()
        if ext == ".wav":
            decoded = resample_wav_bytes_to_frames(staged_bytes)
            resolved_title = (meeting_title or "").strip() or stem
            return PreparedReplay(
                kind="wav",
                title=resolved_title,
                frames=decoded.frames,
                duration_ms=decoded.duration_ms,
                default_channel=resolved_channel,
                utterances=[],
            )
        return _parse_json_script(
            staged_bytes,
            fallback_title=stem,
            meeting_title=meeting_title,
            default_channel=resolved_channel,
        )
    finally:
        if tmp_path is not None:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
