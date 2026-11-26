"""Local CPU speaker diarization and CAM++ embedding provider (sherpa-onnx).

Architectural boundary:
- This module owns every `sherpa_onnx` call. Domain code only sees the
  `SpeakerDiarizationProvider` interface and must invoke it via `asyncio.to_thread`.
- No raw audio is ever written to disk by this module.
"""

from __future__ import annotations

import os
from pathlib import Path
import importlib.util
import sys
import threading
from typing import Any, Literal

import numpy as np

from app.providers.base import SpeakerDiarizationProvider

SEGMENTATION_MODEL_FILENAME = "pyannote-segmentation-3.0.onnx"
EMBEDDING_MODEL_FILENAME = "3dspeaker_speech_campplus_sv_zh-cn_16k-common.onnx"

SEGMENTATION_MODEL_SHA256 = "220ad67ca923bef2fa91f2390c786097bf305bceb5e261d4af67b38e938e1079"
EMBEDDING_MODEL_SHA256 = "e6af4d4c444f3dab01d991bb9b7d5af98eb979e329f6c8880a19d5553561ed25"

SAMPLE_RATE = 16000
BYTES_PER_SAMPLE = 2


def resolve_default_models_dir() -> Path:
    """Resolve bundled/development model directory for both source and PyInstaller modes."""
    override = os.environ.get("MC_DIARIZATION_MODELS_DIR", "").strip()
    if override:
        return Path(override)
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(str(getattr(sys, "_MEIPASS"))) / "models" / "diarization"
    return Path(__file__).resolve().parents[2] / "models" / "diarization"


def _pcm_bytes_to_float32(pcm_16k_mono: bytes) -> np.ndarray:
    if not pcm_16k_mono:
        return np.zeros(0, dtype=np.float32)
    usable = len(pcm_16k_mono) - (len(pcm_16k_mono) % BYTES_PER_SAMPLE)
    if usable <= 0:
        return np.zeros(0, dtype=np.float32)
    samples = np.frombuffer(pcm_16k_mono[:usable], dtype="<i2").astype(np.float32)
    return samples / 32768.0


def _l2_normalize(vector: np.ndarray) -> np.ndarray | None:
    arr = np.asarray(vector, dtype=np.float32).reshape(-1)
    if arr.size == 0 or not np.all(np.isfinite(arr)):
        return None
    norm = float(np.linalg.norm(arr))
    if norm <= 1e-8:
        return None
    return (arr / norm).astype(np.float32)


class SherpaOnnxDiarizationProvider(SpeakerDiarizationProvider):
    """Pyannote segmentation + 3D-Speaker CAM++ embedding on CPU ONNX Runtime."""

    def __init__(
        self,
        *,
        models_dir: Path | None = None,
        num_threads: int = 2,
        clustering_threshold: float = 0.5,
    ) -> None:
        self._models_dir = (models_dir or resolve_default_models_dir()).resolve()
        self._num_threads = max(1, int(num_threads))
        self._clustering_threshold = float(clustering_threshold)
        self._lock = threading.RLock()
        self._diarizer: Any = None
        self._extractor: Any = None
        self._load_error: str | None = None
        self._runtime_present = importlib.util.find_spec("sherpa_onnx") is not None

    @property
    def backend_name(self) -> Literal["sherpa_onnx", "unavailable"]:
        return "sherpa_onnx" if self.is_available else "unavailable"

    @property
    def models_dir(self) -> Path:
        return self._models_dir

    @property
    def segmentation_model_path(self) -> Path:
        return self._models_dir / SEGMENTATION_MODEL_FILENAME

    @property
    def embedding_model_path(self) -> Path:
        return self._models_dir / EMBEDDING_MODEL_FILENAME

    @property
    def is_available(self) -> bool:
        return (
            self._runtime_present
            and self.segmentation_model_path.is_file()
            and self.segmentation_model_path.stat().st_size > 0
            and self.embedding_model_path.is_file()
            and self.embedding_model_path.stat().st_size > 0
        )

    def _ensure_loaded(self) -> None:
        if self._diarizer is not None and self._extractor is not None:
            return
        if not self.is_available:
            raise RuntimeError(
                "声纹模型未就绪：请先运行 scripts/download_diarization_models.py"
            )
        try:
            import sherpa_onnx
        except ImportError as exc:  # pragma: no cover - exercised only on broken installs
            raise RuntimeError("sherpa-onnx 未安装，无法启用本地声纹分离") from exc

        segmentation = sherpa_onnx.OfflineSpeakerSegmentationModelConfig(
            pyannote=sherpa_onnx.OfflineSpeakerSegmentationPyannoteModelConfig(
                model=str(self.segmentation_model_path)
            ),
            num_threads=self._num_threads,
            provider="cpu",
        )
        embedding = sherpa_onnx.SpeakerEmbeddingExtractorConfig(
            model=str(self.embedding_model_path),
            num_threads=self._num_threads,
            provider="cpu",
        )
        clustering = sherpa_onnx.FastClusteringConfig(
            num_clusters=-1,
            threshold=self._clustering_threshold,
        )
        cfg = sherpa_onnx.OfflineSpeakerDiarizationConfig(
            segmentation=segmentation,
            embedding=embedding,
            clustering=clustering,
            min_duration_on=0.12,
            min_duration_off=0.18,
        )
        if not cfg.validate():
            raise RuntimeError("声纹分离模型配置校验失败，请检查 ONNX 模型文件")

        self._extractor = sherpa_onnx.SpeakerEmbeddingExtractor(embedding)
        self._diarizer = sherpa_onnx.OfflineSpeakerDiarization(cfg)

    def segment_turns(self, pcm_16k_mono: bytes) -> list[tuple[int, int, int]]:
        samples = _pcm_bytes_to_float32(pcm_16k_mono)
        min_samples = int(0.35 * SAMPLE_RATE)
        if samples.size < min_samples:
            return []
        with self._lock:
            self._ensure_loaded()
            result = self._diarizer.process(samples)
            turns: list[tuple[int, int, int]] = []
            for seg in result.sort_by_start_time():
                start_ms = max(0, int(round(float(seg.start) * 1000.0)))
                end_ms = max(start_ms, int(round(float(seg.end) * 1000.0)))
                if end_ms <= start_ms:
                    continue
                turns.append((start_ms, end_ms, int(seg.speaker)))
            return turns

    def extract_embedding(self, pcm_16k_mono: bytes) -> np.ndarray | None:
        samples = _pcm_bytes_to_float32(pcm_16k_mono)
        min_samples = int(0.30 * SAMPLE_RATE)
        if samples.size < min_samples:
            return None
        with self._lock:
            self._ensure_loaded()
            stream = self._extractor.create_stream()
            stream.accept_waveform(SAMPLE_RATE, samples)
            stream.input_finished()
            if not self._extractor.is_ready(stream):
                return None
            vector = self._extractor.compute(stream)
        normalized = _l2_normalize(np.asarray(vector, dtype=np.float32))
        if normalized is None or normalized.size != 192:
            return None
        return normalized
