# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for Meeting Copilot Windows standalone backend sidecar (`--onedir`).

Notes:
- Uses `console=True` so Electron (`windowsHide: true`, piped stdout/stderr) reliably receives
  the `server.ready` JSON handshake without popping up a visible console window.
- Uses `--onedir` (COLLECT) for fast cold start and lower antivirus false-positive risk.
- Wave 28 Batch I (`MC_W28_FREEZE_VARIANT`):
  - `ordinary` (default): excludes `app.agent` and all LangGraph/LangChain/LangSmith/xxhash modules.
  - `candidate`: generates isolated `_build_flags.py` (`W28_AGENT_BUILD = True`) inside workpath
    (never mutates source tree), excludes `app.agent.probe`, explicitly collects LangGraph runtime.
  - `probe`: standalone `app/agent/probe.py` -> `w28-graph-probe.exe` without FastAPI/Uvicorn/MCP.
  - `missing_dep`: fault-injection negative build omitting `langgraph.checkpoint.memory`.
"""

from __future__ import annotations

import os
from pathlib import Path
from PyInstaller.utils.hooks import collect_all, collect_data_files, collect_dynamic_libs, collect_submodules

BACKEND_DIR = Path(SPECPATH).resolve()

_ALLOWED_W28_VARIANTS = ("ordinary", "candidate", "probe", "missing_dep")
W28_VARIANT = os.environ.get("MC_W28_FREEZE_VARIANT", "ordinary").strip() or "ordinary"
if W28_VARIANT not in _ALLOWED_W28_VARIANTS:
    raise SystemExit(f"Invalid MC_W28_FREEZE_VARIANT={W28_VARIANT!r}; expected one of {_ALLOWED_W28_VARIANTS}")

_W28_EXCLUDED_PACKAGES = [
    "app.agent",
    "app.agent.runtime",
    "app.agent.probe",
    "app.agent.audit",
    "app.agent.dependencies",
    "app.agent.guards",
    "app.agent.receipts",
    "app.agent.tasks",
    "app.agent.tasks.audit",
    "app.agent.tasks.lineage",
    "app.agent.tasks.validation",
    "app.agent.tasks.handoff",
    "_w28_build_flags",
    "_w29_build_flags",
    "_w30_build_flags",
    "_w31_build_flags",
    "_w32_build_flags",
    "app.api.routes_agent",
    "app.api.agent_schemas",
    "langgraph",
    "langgraph_checkpoint",
    "langgraph_prebuilt",
    "langgraph_sdk",
    "langchain_core",
    "langsmith",
    "meteorjson",
    "xxhash",
    "orjson",
    "ormsgpack",
]


def _is_test_artifact(path_or_mod: str) -> bool:
    norm = path_or_mod.replace("\\", "/").lower()
    return (
        "/tests/" in norm
        or norm.endswith("/tests")
        or norm.endswith(".tests")
        or ".tests." in norm
    )


def _is_checkpoint_memory_path(path_or_mod: str) -> bool:
    norm = path_or_mod.replace("\\", "/").lower()
    return (
        norm == "langgraph/checkpoint/memory"
        or norm.startswith("langgraph/checkpoint/memory/")
        or "/langgraph/checkpoint/memory/" in norm
        or norm.endswith("/langgraph/checkpoint/memory")
    )


def _collect_w28_langgraph(*, omit_checkpoint_memory: bool = False) -> tuple[list, list, list]:
    """Explicitly collect minimal LangGraph runtime modules, metadata, and native extensions."""
    lg_datas: list = []
    lg_bins: list = []
    lg_hidden: list = []

    for pkg in ("langgraph", "langgraph_checkpoint", "langchain_core", "meteorjson", "xxhash", "ormsgpack", "orjson"):
        try:
            p_datas, p_bins, p_hidden = collect_all(pkg)
        except Exception:
            continue
        lg_datas += [d for d in p_datas if not _is_test_artifact(d[0]) and not _is_test_artifact(d[1])]
        lg_bins += p_bins
        lg_hidden += [m for m in p_hidden if not _is_test_artifact(m)]

    # Required explicit imports for pure graph + InMemorySaver
    lg_hidden += [
        "app.agent",
        "app.agent.runtime",
        "langgraph.graph",
        "langgraph.types",
        "langgraph.constants",
        "langgraph.pregel",
        "langgraph.channels",
    ]
    if omit_checkpoint_memory:
        lg_datas = [
            d
            for d in lg_datas
            if not _is_checkpoint_memory_path(str(d[0])) and not _is_checkpoint_memory_path(str(d[1]))
        ]
        lg_bins = [
            b
            for b in lg_bins
            if not _is_checkpoint_memory_path(str(b[0])) and not _is_checkpoint_memory_path(str(b[1]))
        ]
        lg_hidden = [
            m
            for m in lg_hidden
            if m != "langgraph.checkpoint.memory" and not m.startswith("langgraph.checkpoint.memory.")
        ]
    else:
        lg_hidden.append("langgraph.checkpoint.memory")

    return lg_datas, lg_bins, list(dict.fromkeys(lg_hidden))


def _write_isolated_build_flags(
    work_dir: Path,
    enabled: bool,
    *,
    w29_audit_enabled: bool = False,
    w30_lineage_enabled: bool = False,
    w31_validation_enabled: bool = False,
    w32_handoff_enabled: bool = False,
) -> Path:
    """Create generated top-level `_w28_build_flags.py`..`_w32_build_flags.py` strictly inside PyInstaller workpath."""
    overlay_dir = work_dir / "w28_flags_overlay"
    overlay_dir.mkdir(parents=True, exist_ok=True)
    flag_file = overlay_dir / "_w28_build_flags.py"
    flag_file.write_text(
        f'"""Generated by meeting_copilot_backend.spec."""\nW28_AGENT_BUILD = {bool(enabled)!r}\n',
        encoding="utf-8",
    )
    if w29_audit_enabled:
        w29_flag_file = overlay_dir / "_w29_build_flags.py"
        w29_flag_file.write_text(
            f'"""Generated by meeting_copilot_backend.spec."""\nW29_AUDIT_BUILD = {bool(enabled and w29_audit_enabled)!r}\n',
            encoding="utf-8",
        )
    if w30_lineage_enabled:
        w30_flag_file = overlay_dir / "_w30_build_flags.py"
        w30_flag_file.write_text(
            f'"""Generated by meeting_copilot_backend.spec."""\nW30_LINEAGE_BUILD = {bool(enabled and w29_audit_enabled and w30_lineage_enabled)!r}\n',
            encoding="utf-8",
        )
    if enabled and w29_audit_enabled and w30_lineage_enabled and w31_validation_enabled:
        w31_flag_file = overlay_dir / "_w31_build_flags.py"
        w31_flag_file.write_text(
            '"""Generated by meeting_copilot_backend.spec."""\nW31_VALIDATION_BUILD = True\n',
            encoding="utf-8",
        )
    if (
        enabled
        and w29_audit_enabled
        and w30_lineage_enabled
        and w31_validation_enabled
        and w32_handoff_enabled
    ):
        w32_flag_file = overlay_dir / "_w32_build_flags.py"
        w32_flag_file.write_text(
            '"""Generated by meeting_copilot_backend.spec."""\nW32_HANDOFF_BUILD = True\n',
            encoding="utf-8",
        )
    return overlay_dir


if W28_VARIANT == "probe":
    # Standalone minimal probe executable: NO FastAPI / Uvicorn / audio / DB / MCP.
    lg_datas, lg_bins, lg_hidden = _collect_w28_langgraph(omit_checkpoint_memory=False)
    lg_hidden.append("app.agent.probe")
    lg_hidden = list(dict.fromkeys(lg_hidden))

    a = Analysis(
        [str(BACKEND_DIR / "app" / "agent" / "probe.py")],
        pathex=[str(BACKEND_DIR)],
        binaries=lg_bins,
        datas=lg_datas,
        hiddenimports=lg_hidden,
        hookspath=[],
        hooksconfig={},
        runtime_hooks=[],
        excludes=[
            "pytest",
            "_pytest",
            "fastapi",
            "uvicorn",
            "lancedb",
            "pyarrow",
            "sherpa_onnx",
            "pyaudiowpatch",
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
        name="w28-graph-probe",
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
        name="w28-graph-probe",
    )
else:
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

    excludes = [
        "pytest",
        "_pytest",
        "pyarrow.tests",
        "lancedb.tests",
        "lance_namespace.tests",
        "tkinter",
        "matplotlib",
        "scipy",
        "PIL.ImageTk",
    ]
    extra_pathex: list[str] = [str(BACKEND_DIR)]

    if W28_VARIANT == "ordinary":
        def _ordinary_filter(name: str) -> bool:
            return not (
                name == "app.agent"
                or name.startswith("app.agent.")
                or name in ("app.api.routes_agent", "app.api.agent_schemas")
            )

        hiddenimports += collect_submodules("app", filter=_ordinary_filter)
        excludes += _W28_EXCLUDED_PACKAGES
    else:
        # candidate or missing_dep: NEVER bundle app.agent.probe.
        # Wave 29 `audit` stays excluded unless MC_W29_AUDIT_BUILD=true explicitly opts in.
        # Wave 30 `lineage` stays excluded unless MC_W30_LINEAGE_BUILD=true AND MC_W29_AUDIT_BUILD=true.
        # Wave 31 `validation` stays excluded unless MC_W31_VALIDATION_BUILD=true AND W29 AND W30.
        # Wave 32 `handoff` stays excluded unless MC_W32_HANDOFF_BUILD=true AND W29 AND W30 AND W31.
        w29_audit_opt_in = os.environ.get("MC_W29_AUDIT_BUILD", "").strip().lower() == "true"
        w30_lineage_opt_in = os.environ.get("MC_W30_LINEAGE_BUILD", "").strip().lower() == "true"
        w31_validation_opt_in = os.environ.get("MC_W31_VALIDATION_BUILD", "").strip().lower() == "true"
        w32_handoff_opt_in = os.environ.get("MC_W32_HANDOFF_BUILD", "").strip().lower() == "true"
        if w30_lineage_opt_in and not w29_audit_opt_in:
            raise SystemExit("MC_W30_LINEAGE_BUILD=true requires MC_W29_AUDIT_BUILD=true")
        if w31_validation_opt_in and not (w29_audit_opt_in and w30_lineage_opt_in):
            raise SystemExit(
                "MC_W31_VALIDATION_BUILD=true requires MC_W29_AUDIT_BUILD=true and MC_W30_LINEAGE_BUILD=true"
            )
        if w32_handoff_opt_in and not (w29_audit_opt_in and w30_lineage_opt_in and w31_validation_opt_in):
            raise SystemExit(
                "MC_W32_HANDOFF_BUILD=true requires MC_W29_AUDIT_BUILD=true, MC_W30_LINEAGE_BUILD=true, and MC_W31_VALIDATION_BUILD=true"
            )

        def _candidate_filter(name: str) -> bool:
            w31_opt = bool(globals().get("w31_validation_opt_in", False))
            w32_opt = bool(globals().get("w32_handoff_opt_in", False))
            if name == "app.agent.probe" or name.startswith("app.agent.probe."):
                return False
            if not w29_audit_opt_in and (
                name == "app.agent.audit"
                or name.startswith("app.agent.audit.")
                or name == "app.agent.tasks"
                or name.startswith("app.agent.tasks.")
            ):
                return False
            if not w30_lineage_opt_in and (
                name == "app.agent.dependencies"
                or name.startswith("app.agent.dependencies.")
                or name == "app.agent.tasks.lineage"
                or name.startswith("app.agent.tasks.lineage.")
            ):
                return False
            if not w31_opt and (
                name == "app.agent.guards"
                or name.startswith("app.agent.guards.")
                or name == "app.agent.tasks.validation"
                or name.startswith("app.agent.tasks.validation.")
            ):
                return False
            if not w32_opt and (
                name == "app.agent.receipts"
                or name.startswith("app.agent.receipts.")
                or name == "app.agent.tasks.handoff"
                or name.startswith("app.agent.tasks.handoff.")
            ):
                return False
            if name.startswith("app.agent.tasks."):
                if name == "app.agent.tasks.audit" or name.startswith("app.agent.tasks.audit."):
                    return w29_audit_opt_in
                if name == "app.agent.tasks.lineage" or name.startswith("app.agent.tasks.lineage."):
                    return w30_lineage_opt_in
                if name == "app.agent.tasks.validation" or name.startswith("app.agent.tasks.validation."):
                    return w31_opt
                if name == "app.agent.tasks.handoff" or name.startswith("app.agent.tasks.handoff."):
                    return w32_opt
                return False
            return True

        hiddenimports += collect_submodules("app", filter=_candidate_filter)
        omit_mem = W28_VARIANT == "missing_dep"
        lg_datas, lg_bins, lg_hidden = _collect_w28_langgraph(omit_checkpoint_memory=omit_mem)
        datas += lg_datas
        binaries += lg_bins
        hiddenimports += lg_hidden

        # Bake `_w28_build_flags` (and opt-in `_w29`/`_w30`/`_w31`/`_w32_build_flags`) into PYZ only — never copy loose .py into datas.
        flags_overlay = _write_isolated_build_flags(
            Path(workpath).resolve(),
            enabled=True,
            w29_audit_enabled=w29_audit_opt_in,
            w30_lineage_enabled=w30_lineage_opt_in,
            w31_validation_enabled=w31_validation_opt_in,
            w32_handoff_enabled=w32_handoff_opt_in,
        )
        hiddenimports.append("_w28_build_flags")
        if w29_audit_opt_in:
            hiddenimports.append("app.agent.audit")
            hiddenimports.append("app.agent.tasks.audit")
            hiddenimports.append("_w29_build_flags")
        else:
            excludes += ["app.agent.audit", "app.agent.tasks", "app.agent.tasks.audit", "_w29_build_flags"]
        if w30_lineage_opt_in:
            hiddenimports.append("app.agent.dependencies")
            hiddenimports.append("app.agent.tasks.lineage")
            hiddenimports.append("_w30_build_flags")
        else:
            excludes += ["app.agent.dependencies", "app.agent.tasks.lineage", "_w30_build_flags"]
        if w31_validation_opt_in:
            hiddenimports.append("app.agent.guards")
            hiddenimports.append("app.agent.tasks.validation")
            hiddenimports.append("_w31_build_flags")
        else:
            excludes += ["app.agent.guards", "app.agent.tasks.validation", "_w31_build_flags"]
        if w32_handoff_opt_in:
            hiddenimports.append("app.agent.receipts")
            hiddenimports.append("app.agent.tasks.handoff")
            hiddenimports.append("_w32_build_flags")
        else:
            excludes += ["app.agent.receipts", "app.agent.tasks.handoff", "_w32_build_flags"]
        extra_pathex.append(str(flags_overlay))
        excludes += ["app.agent.probe"]
        if omit_mem:
            excludes += [
                "langgraph.checkpoint.memory",
                "langgraph_checkpoint.memory",
            ]

    # Deduplicate hiddenimports while preserving order
    hiddenimports = list(dict.fromkeys(hiddenimports))

    a = Analysis(
        [str(BACKEND_DIR / "entry_packaged.py")],
        pathex=extra_pathex,
        binaries=binaries,
        datas=datas,
        hiddenimports=hiddenimports,
        hookspath=[],
        hooksconfig={},
        runtime_hooks=[],
        excludes=excludes,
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
