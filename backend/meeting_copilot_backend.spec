# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for Meeting Copilot Windows standalone backend sidecar (`--onedir`).

Notes:
- Uses `console=True` so Electron (`windowsHide: true`, piped stdout/stderr) reliably receives
  the `server.ready` JSON handshake without popping up a visible console window.
- Uses `--onedir` (COLLECT) for fast cold start and lower antivirus false-positive risk.
"""

from __future__ import annotations

from pathlib import Path
from PyInstaller.utils.hooks import collect_all, collect_data_files, collect_dynamic_libs, collect_submodules

BACKEND_DIR = Path(SPECPATH).resolve()

datas: list[tuple[str, str]] = []
binaries: list[tuple[str, str]] = []
hiddenimports: list[str] = [
    # Uvicorn dynamic runtime imports
    "uvicorn.logging",
    "uvicorn.loops",
    "uvicorn.loops.auto",
    "uvicorn.loops.asyncio",
    "uvicorn.protocols",
    "uvicorn.protocols.http",
    "uvicorn.protocols.http.auto",
    "uvicorn.protocols.http.h11_impl",
    "uvicorn.protocols.http.httptools_impl",
    "uvicorn.protocols.websockets",
    "uvicorn.protocols.websockets.auto",
    "uvicorn.protocols.websockets.websockets_impl",
    "uvicorn.protocols.websockets.wsproto_impl",
    "uvicorn.lifespan",
    "uvicorn.lifespan.on",
    "uvicorn.lifespan.off",
    # FastAPI / HTTP / Proxy / Doc parsing / Audio / RAG
    "multipart",
    "python_multipart",
    "socksio",
    "python_socks",
    "python_socks.async_",
    "python_socks.async_.asyncio",
    "httpx",
    "httpcore",
    "h11",
    "websockets",
    "rank_bm25",
    "mammoth",
    "docx",
    "pdfplumber",
    "pdfminer",
    "pypdfium2",
    "python_calamine",
    "pydantic",
    "pydantic_core",
    "tzdata",
    "numpy",
]

# Packages with essential non-Python data files (dictionaries, CA certs, docx templates)
for pkg in ("jieba", "certifi", "docx", "pdfplumber"):
    datas += collect_data_files(pkg)

# Native / complex packages requiring full binary + data + submodule collection
def _is_test_artifact(path_or_mod: str) -> bool:
    norm = path_or_mod.replace("\\", "/").lower()
    return (
        "/tests/" in norm
        or norm.endswith("/tests")
        or norm.endswith(".tests")
        or ".tests." in norm
    )


for pkg in ("lancedb", "pyarrow", "lxml", "pyaudiowpatch", "pdfplumber", "pdfminer", "pypdfium2", "python_calamine"):
    pkg_datas, pkg_bins, pkg_hidden = collect_all(pkg)
    datas += [d for d in pkg_datas if not _is_test_artifact(d[0]) and not _is_test_artifact(d[1])]
    binaries += pkg_bins
    hiddenimports += [m for m in pkg_hidden if not _is_test_artifact(m)]

# sherpa-onnx ships native ONNX Runtime libraries and Python extension modules.
for pkg in ("sherpa_onnx", "sherpa_onnx_core"):
    try:
        pkg_datas, pkg_bins, pkg_hidden = collect_all(pkg)
    except Exception:
        continue
    datas += [d for d in pkg_datas if not _is_test_artifact(d[0]) and not _is_test_artifact(d[1])]
    binaries += pkg_bins
    hiddenimports += [m for m in pkg_hidden if not _is_test_artifact(m)]

_diarization_models_dir = BACKEND_DIR / "models" / "diarization"
for _model_name in (
    "pyannote-segmentation-3.0.onnx",
    "3dspeaker_speech_campplus_sv_zh-cn_16k-common.onnx",
):
    _model_path = _diarization_models_dir / _model_name
    if _model_path.is_file():
        datas.append((str(_model_path), "models/diarization"))

binaries += collect_dynamic_libs("soxr")
hiddenimports += collect_submodules("soxr")
hiddenimports += [m for m in collect_submodules("lance_namespace") if not _is_test_artifact(m)]
hiddenimports += collect_submodules("mammoth")
hiddenimports += [m for m in collect_submodules("python_socks") if not _is_test_artifact(m)]
hiddenimports += collect_submodules("app")

# Deduplicate hiddenimports while preserving order
hiddenimports = list(dict.fromkeys(hiddenimports))

a = Analysis(
    [str(BACKEND_DIR / "entry_packaged.py")],
    pathex=[str(BACKEND_DIR)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        "pytest",
        "_pytest",
        "pyarrow.tests",
        "lancedb.tests",
        "lance_namespace.tests",
        "tkinter",
        "matplotlib",
        "scipy",
        "PIL.ImageTk",
    ],
    noarchive=False,
    optimize=0,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="meeting-copilot-backend",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="meeting-copilot-backend",
)
