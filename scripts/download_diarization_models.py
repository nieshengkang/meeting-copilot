"""Download and SHA-256 verify local speaker-diarization ONNX models.

The model binaries are intentionally NOT stored in Git. This script prefers
ModelScope/HuggingFace mirrors for mainland-China access and falls back to the
official GitHub release. Every downloaded byte is verified before use.
"""

from __future__ import annotations

import argparse
import hashlib
import os
from pathlib import Path
import shutil
import sys
import tarfile
import tempfile
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

SEGMENTATION_MODEL = "pyannote-segmentation-3.0.onnx"
EMBEDDING_MODEL = "3dspeaker_speech_campplus_sv_zh-cn_16k-common.onnx"

SEGMENTATION_SHA256 = "220ad67ca923bef2fa91f2390c786097bf305bceb5e261d4af67b38e938e1079"
EMBEDDING_SHA256 = "e6af4d4c444f3dab01d991bb9b7d5af98eb979e329f6c8880a19d5553561ed25"

SEGMENTATION_SOURCES: tuple[str, ...] = (
    "https://modelscope.cn/models/k2-fsa/sherpa-onnx-pyannote-segmentation-3-0/resolve/master/model.onnx",
    "https://hf-mirror.com/csukuangfj/sherpa-onnx-pyannote-segmentation-3-0/resolve/main/model.onnx",
    "https://huggingface.co/csukuangfj/sherpa-onnx-pyannote-segmentation-3-0/resolve/main/model.onnx",
    "https://github.com/k2-fsa/sherpa-onnx/releases/download/speaker-segmentation-models/sherpa-onnx-pyannote-segmentation-3-0.tar.bz2",
)

EMBEDDING_SOURCES: tuple[str, ...] = (
    "https://modelscope.cn/models/iic/speech_campplus_sv_zh-cn_16k-common/resolve/master/3dspeaker_speech_campplus_sv_zh-cn_16k-common.onnx",
    "https://hf-mirror.com/csukuangfj/sherpa-onnx-campplus-zh/resolve/main/3dspeaker_speech_campplus_sv_zh-cn_16k-common.onnx",
    "https://github.com/k2-fsa/sherpa-onnx/releases/download/speaker-recongition-models/3dspeaker_speech_campplus_sv_zh-cn_16k-common.onnx",
)


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[1]


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _download(url: str, destination: Path, *, timeout_s: float = 60.0) -> None:
    request = Request(url, headers={"User-Agent": "meeting-copilot-model-downloader/1.0"})
    with urlopen(request, timeout=timeout_s) as response:
        total = int(response.headers.get("Content-Length") or 0)
        downloaded = 0
        last_report = time.monotonic()
        with destination.open("wb") as out:
            while True:
                chunk = response.read(1024 * 1024)
                if not chunk:
                    break
                out.write(chunk)
                downloaded += len(chunk)
                now = time.monotonic()
                if now - last_report >= 1.0:
                    last_report = now
                    if total > 0:
                        pct = downloaded * 100.0 / total
                        sys.stderr.write(
                            f"\r    {downloaded / 1048576:.1f}/{total / 1048576:.1f} MB ({pct:5.1f}%)"
                        )
                    else:
                        sys.stderr.write(f"\r    {downloaded / 1048576:.1f} MB")
                    sys.stderr.flush()
        sys.stderr.write("\n")


def _extract_model_from_archive(archive: Path, destination: Path) -> None:
    with tarfile.open(archive, "r:*") as tar:
        member = next(
            (
                item
                for item in tar.getmembers()
                if item.isfile() and item.name.endswith("/model.onnx")
            ),
            None,
        )
        if member is None:
            raise RuntimeError(f"No model.onnx found inside archive: {archive}")
        extracted = tar.extractfile(member)
        if extracted is None:
            raise RuntimeError(f"Failed to extract model.onnx from {archive}")
        with destination.open("wb") as out:
            shutil.copyfileobj(extracted, out)


def _install_model(
    *,
    label: str,
    filename: str,
    expected_sha256: str,
    sources: tuple[str, ...],
    models_dir: Path,
    force: bool,
) -> Path:
    destination = models_dir / filename
    if destination.is_file() and not force:
        actual = _sha256(destination)
        if actual == expected_sha256:
            print(f"[OK] {label}: {destination} (SHA-256 verified, {destination.stat().st_size} bytes)")
            return destination
        print(f"[WARN] {label}: existing file hash mismatch, re-downloading")
        destination.unlink()

    models_dir.mkdir(parents=True, exist_ok=True)
    errors: list[str] = []
    for index, url in enumerate(sources, start=1):
        print(f"[{index}/{len(sources)}] {label}: {url}")
        temp_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                prefix=f".{filename}.",
                suffix=".part",
                dir=models_dir,
                delete=False,
            ) as tmp:
                temp_path = Path(tmp.name)
            _download(url, temp_path)
            if url.endswith((".tar.bz2", ".tar.gz", ".tgz")):
                extracted_path = temp_path.with_suffix(".extracted.onnx")
                _extract_model_from_archive(temp_path, extracted_path)
                temp_path.unlink(missing_ok=True)
                temp_path = extracted_path
            actual = _sha256(temp_path)
            if actual != expected_sha256:
                raise RuntimeError(
                    f"SHA-256 mismatch (expected {expected_sha256}, got {actual})"
                )
            os.replace(temp_path, destination)
            print(
                f"[OK] {label}: {destination} (SHA-256 verified, {destination.stat().st_size} bytes)"
            )
            return destination
        except (HTTPError, URLError, TimeoutError, OSError, RuntimeError) as exc:
            errors.append(f"{url} -> {exc}")
            print(f"[WARN] source failed: {exc}")
        finally:
            if temp_path is not None:
                temp_path.unlink(missing_ok=True)

    raise SystemExit(
        f"[FAIL] Unable to obtain {label}. Tried {len(sources)} source(s):\n  "
        + "\n  ".join(errors)
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--models-dir",
        type=Path,
        default=_repo_root() / "backend" / "models" / "diarization",
        help="Destination directory for ONNX models.",
    )
    parser.add_argument("--force", action="store_true", help="Re-download even if verified.")
    parser.add_argument(
        "--check",
        action="store_true",
        help="Only verify existing files; never download.",
    )
    args = parser.parse_args(argv)

    models_dir: Path = args.models_dir.resolve()
    if args.check:
        missing: list[str] = []
        for label, filename, expected in (
            ("Pyannote segmentation", SEGMENTATION_MODEL, SEGMENTATION_SHA256),
            ("CAM++ embedding", EMBEDDING_MODEL, EMBEDDING_SHA256),
        ):
            path = models_dir / filename
            if not path.is_file():
                missing.append(f"{label}: missing {path}")
                continue
            actual = _sha256(path)
            if actual != expected:
                missing.append(f"{label}: SHA-256 mismatch ({actual})")
            else:
                print(f"[OK] {label}: {path} ({path.stat().st_size} bytes)")
        if missing:
            print("[FAIL] " + "; ".join(missing), file=sys.stderr)
            return 1
        return 0

    _install_model(
        label="Pyannote segmentation 3.0",
        filename=SEGMENTATION_MODEL,
        expected_sha256=SEGMENTATION_SHA256,
        sources=SEGMENTATION_SOURCES,
        models_dir=models_dir,
        force=args.force,
    )
    _install_model(
        label="3D-Speaker CAM++ zh-cn 16k",
        filename=EMBEDDING_MODEL,
        expected_sha256=EMBEDDING_SHA256,
        sources=EMBEDDING_SOURCES,
        models_dir=models_dir,
        force=args.force,
    )
    print(f"[DONE] Models ready in {models_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
