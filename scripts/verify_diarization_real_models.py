"""Real ONNX verification for Pyannote segmentation + CAM++ speaker embeddings.

Run after `scripts/download_diarization_models.py`:

    backend\\.venv\\Scripts\\python.exe scripts\\verify_diarization_real_models.py

The script uses the public sherpa-onnx four-speaker Chinese sample and constructs
an A -> B -> A clip from clean single-speaker regions. It prints segmentation,
cosine similarity and CPU latency evidence; it never writes meeting audio.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import time
from urllib.request import Request, urlopen
import wave

import numpy as np

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = REPO_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.providers.diarization import (  # noqa: E402
    EMBEDDING_MODEL_FILENAME,
    EMBEDDING_MODEL_SHA256,
    SEGMENTATION_MODEL_FILENAME,
    SEGMENTATION_MODEL_SHA256,
    SherpaOnnxDiarizationProvider,
)

SAMPLE_URL = (
    "https://github.com/k2-fsa/sherpa-onnx/releases/download/"
    "speaker-segmentation-models/0-four-speakers-zh.wav"
)
SAMPLE_SHA256 = "bedf036caed208386c67b4ef4b11f83d74dd0d420b102163a1c33cd09cde7010"

# Clean single-speaker regions in the official sample (seconds).
CLIP_A = (0.32, 3.99)
CLIP_B = (7.02, 10.74)
CLIP_A2 = (52.53, 55.50)
SHORT_CLIPS = ((0.32, 2.05), (7.02, 8.14), (52.53, 54.60))


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _download_sample(destination: Path) -> None:
    request = Request(SAMPLE_URL, headers={"User-Agent": "meeting-copilot-verifier/1.0"})
    with urlopen(request, timeout=120) as response, destination.open("wb") as out:
        while True:
            chunk = response.read(1024 * 1024)
            if not chunk:
                break
            out.write(chunk)


def _load_pcm(path: Path) -> tuple[bytes, int, int, int]:
    with wave.open(str(path), "rb") as wav:
        channels = wav.getnchannels()
        sample_width = wav.getsampwidth()
        sample_rate = wav.getframerate()
        pcm = wav.readframes(wav.getnframes())
    if channels != 1 or sample_width != 2 or sample_rate != 16000:
        raise SystemExit(
            f"Expected 16kHz/16bit/mono WAV, got {sample_rate}Hz/{sample_width*8}bit/{channels}ch"
        )
    return pcm, sample_rate, channels, sample_width


def _slice(pcm: bytes, start_s: float, end_s: float) -> bytes:
    start = max(0, int(round(start_s * 16000))) * 2
    end = max(0, int(round(end_s * 16000))) * 2
    return pcm[start:end]


def _cosine(left: np.ndarray, right: np.ndarray) -> float:
    return float(np.clip(np.dot(left, right), -1.0, 1.0))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--models-dir",
        type=Path,
        default=BACKEND_DIR / "models" / "diarization",
    )
    parser.add_argument(
        "--wav",
        type=Path,
        default=None,
        help="Optional 16k/16bit/mono 4-speaker sample; otherwise auto-download.",
    )
    args = parser.parse_args(argv)

    models_dir: Path = args.models_dir.resolve()
    model_hashes = {
        SEGMENTATION_MODEL_FILENAME: _sha256(models_dir / SEGMENTATION_MODEL_FILENAME)
        if (models_dir / SEGMENTATION_MODEL_FILENAME).is_file()
        else "",
        EMBEDDING_MODEL_FILENAME: _sha256(models_dir / EMBEDDING_MODEL_FILENAME)
        if (models_dir / EMBEDDING_MODEL_FILENAME).is_file()
        else "",
    }
    if model_hashes[SEGMENTATION_MODEL_FILENAME] != SEGMENTATION_MODEL_SHA256:
        raise SystemExit("Pyannote segmentation model missing or SHA-256 mismatch.")
    if model_hashes[EMBEDDING_MODEL_FILENAME] != EMBEDDING_MODEL_SHA256:
        raise SystemExit("CAM++ embedding model missing or SHA-256 mismatch.")

    with tempfile.TemporaryDirectory(prefix="mc-diarization-verify-") as tmp:
        wav_path = args.wav
        if wav_path is None:
            wav_path = Path(tmp) / "four-speakers-zh.wav"
            print("[INFO] downloading official four-speaker sample…", file=sys.stderr)
            _download_sample(wav_path)
        else:
            wav_path = wav_path.resolve()
        if wav_path.name == "four-speakers-zh.wav" and _sha256(wav_path) != SAMPLE_SHA256:
            raise SystemExit("Sample WAV SHA-256 mismatch.")
        pcm, sample_rate, channels, sample_width = _load_pcm(wav_path)

        clip_a = _slice(pcm, *CLIP_A)
        clip_b = _slice(pcm, *CLIP_B)
        clip_a2 = _slice(pcm, *CLIP_A2)
        combined = clip_a + clip_b + clip_a2
        short_combined = b"".join(_slice(pcm, start, end) for start, end in SHORT_CLIPS)

        provider = SherpaOnnxDiarizationProvider(models_dir=models_dir)
        if not provider.is_available:
            raise SystemExit("Diarization provider reports unavailable.")

        cold_start = time.perf_counter()
        first_embedding = provider.extract_embedding(clip_a)
        cold_ms = (time.perf_counter() - cold_start) * 1000.0
        if first_embedding is None:
            raise SystemExit("First embedding extraction failed.")

        emb_a = first_embedding
        start = time.perf_counter()
        emb_b = provider.extract_embedding(clip_b)
        emb_b_ms = (time.perf_counter() - start) * 1000.0
        start = time.perf_counter()
        emb_a2 = provider.extract_embedding(clip_a2)
        emb_a2_ms = (time.perf_counter() - start) * 1000.0
        if emb_b is None or emb_a2 is None:
            raise SystemExit("Embedding extraction failed on one clip.")

        start = time.perf_counter()
        turns = provider.segment_turns(combined)
        segmentation_ms = (time.perf_counter() - start) * 1000.0
        start = time.perf_counter()
        short_turns = provider.segment_turns(short_combined)
        short_segmentation_ms = (time.perf_counter() - start) * 1000.0

        labels_without_adjacent_duplicate = [
            turns[index][2]
            for index in range(len(turns))
            if index == 0 or turns[index][2] != turns[index - 1][2]
        ]
        aba_ok = (
            len(labels_without_adjacent_duplicate) >= 3
            and labels_without_adjacent_duplicate[0] == labels_without_adjacent_duplicate[2]
            and labels_without_adjacent_duplicate[0] != labels_without_adjacent_duplicate[1]
        )
        short_labels = [
            short_turns[index][2]
            for index in range(len(short_turns))
            if index == 0 or short_turns[index][2] != short_turns[index - 1][2]
        ]
        short_aba_ok = (
            len(short_labels) >= 3
            and short_labels[0] == short_labels[2]
            and short_labels[0] != short_labels[1]
        )

        evidence = {
            "models": {
                SEGMENTATION_MODEL_FILENAME: model_hashes[SEGMENTATION_MODEL_FILENAME],
                EMBEDDING_MODEL_FILENAME: model_hashes[EMBEDDING_MODEL_FILENAME],
                "embedding_dim": int(emb_a.size),
            },
            "sample": {
                "path": str(wav_path),
                "sample_rate": sample_rate,
                "channels": channels,
                "sample_width_bits": sample_width * 8,
                "duration_s": round(len(pcm) / 2 / 16000, 3),
                "aba_duration_s": round(len(combined) / 2 / 16000, 3),
                "short_aba_duration_s": round(len(short_combined) / 2 / 16000, 3),
            },
            "aba_segmentation": {
                "turns_ms_label": turns,
                "distinct_label_sequence": labels_without_adjacent_duplicate,
                "aba_detected": aba_ok,
            },
            "short_aba_segmentation": {
                "turns_ms_label": short_turns,
                "distinct_label_sequence": short_labels,
                "aba_detected": short_aba_ok,
            },
            "cosine_similarity": {
                "A_vs_A2": round(_cosine(emb_a, emb_a2), 6),
                "A_vs_B": round(_cosine(emb_a, emb_b), 6),
                "A2_vs_B": round(_cosine(emb_a2, emb_b), 6),
            },
            "cpu_latency_ms": {
                "cold_first_embedding_includes_model_load": round(cold_ms, 1),
                "embedding_B": round(emb_b_ms, 1),
                "embedding_A2": round(emb_a2_ms, 1),
                "segment_turns_on_aba": round(segmentation_ms, 1),
                "segment_turns_on_short_aba": round(short_segmentation_ms, 1),
            },
        }
        print(json.dumps(evidence, ensure_ascii=False, indent=2))
        if not aba_ok:
            print("[WARN] A->B->A sequence was not detected as 3 alternating labels.", file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
