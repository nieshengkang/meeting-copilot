"""Independent distribution isolation checker for Wave 28 Batch IV (M28-QA-002).

Usage:
    python -X utf8 tools/eval/w28/check_distribution.py --manifest <manifest.json> [--frontend-dist frontend/dist-electron]

Verifies:
- Frozen `ordinary` backend has ZERO `app.agent`, `langgraph`, `langchain_core`, `langsmith`, `_w28_build_flags`.
- Frozen `candidate` backend bundles `_w28_build_flags` (inside PYZ only) & runtime, excludes `app.agent.probe`.
- Frozen `missing_dep` backend omits `langgraph.checkpoint.memory`.
- Candidate-minus-ordinary onedir delta <= 50 MiB.
- Ordinary Electron bundles (`main.js`, `preload.js`, `decisionMemoryPreload.js`, `decisionMemoryDialogPreload.js`)
  contain ZERO `w28:watch-` or `W28_AGENT_BUILD=true` strings.
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
from typing import Any

SIZE_DELTA_LIMIT_BYTES = 50 * 1024 * 1024
ORDINARY_ELECTRON_BUNDLES = (
    "main.js",
    "preload.js",
    "decisionMemoryPreload.js",
    "decisionMemoryDialogPreload.js",
)


def _dir_size(directory: Path) -> int:
    total = 0
    for root, _dirs, files in os.walk(directory):
        for name in files:
            total += (Path(root) / name).stat().st_size
    return total


def _list_files(directory: Path) -> list[str]:
    out: list[str] = []
    for root, _dirs, files in os.walk(directory):
        for name in files:
            out.append((Path(root) / name).relative_to(directory).as_posix().lower())
    return out


def _pyz_toc(exe_path: Path) -> list[str]:
    try:
        from PyInstaller.utils.cliutils.archive_viewer import CArchiveReader
    except Exception:
        return []
    names: list[str] = []
    try:
        arch = CArchiveReader(str(exe_path))
        for entry in arch.toc:
            if isinstance(entry, str) and entry.endswith(".pyz"):
                pyz = arch.open_embedded_archive(entry)
                names.extend(str(k) for k in pyz.toc.keys())
    except Exception:
        return []
    return names


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--frontend-dist", type=Path, default=Path("frontend/dist-electron"))
    args = parser.parse_args(argv)

    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    artifacts = manifest["artifacts"]

    ord_dir = Path(artifacts["ordinary"]["dir"])
    ord_exe = Path(artifacts["ordinary"]["exe"])
    cand_dir = Path(artifacts["candidate"]["dir"])
    cand_exe = Path(artifacts["candidate"]["exe"])
    miss_exe = Path(artifacts["missing_dep"]["exe"])

    ord_toc = _pyz_toc(ord_exe)
    cand_toc = _pyz_toc(cand_exe)
    miss_toc = _pyz_toc(miss_exe)
    ord_files = _list_files(ord_dir)
    cand_files = _list_files(cand_dir)

    ord_leaks_toc = [
        m
        for m in ord_toc
        if m in ("app.agent", "_w28_build_flags", "meteorjson", "xxhash", "orjson", "ormsgpack")
        or m.startswith(("app.agent.", "langgraph", "langchain_core", "langsmith", "meteorjson.", "xxhash.", "orjson.", "ormsgpack."))
    ]
    ord_leaks_files = [
        f
        for f in ord_files
        if not f.startswith("_internal/pyarrow/include/")
        and any(tok in f for tok in ("langgraph", "langchain_core", "langsmith", "meteorjson", "/xxhash/", "xxhash-", "/orjson/", "orjson-", "/ormsgpack/", "ormsgpack-", "_w28_build_flags", "app/agent/"))
    ]
    cand_has_flags = "_w28_build_flags" in cand_toc
    cand_has_loose_flags = any("_w28_build_flags.py" in f for f in cand_files)
    cand_has_probe = any(m == "app.agent.probe" or m.startswith("app.agent.probe.") for m in cand_toc)
    miss_has_mem = any(m == "langgraph.checkpoint.memory" or m.startswith("langgraph.checkpoint.memory.") for m in miss_toc)

    ord_size = _dir_size(ord_dir)
    cand_size = _dir_size(cand_dir)
    delta = cand_size - ord_size

    electron_checked: list[str] = []
    electron_leaks: list[str] = []
    for rel in ORDINARY_ELECTRON_BUNDLES:
        p = args.frontend_dist / rel
        if p.is_file():
            electron_checked.append(rel)
            txt = p.read_text(encoding="utf-8", errors="ignore")
            if "w28:watch-" in txt:
                electron_leaks.append(f"{rel}:w28:watch-")
            if "W28_AGENT_BUILD=true" in txt:
                electron_leaks.append(f"{rel}:W28_AGENT_BUILD=true")

    checks: dict[str, Any] = {
        "ordinary_clean": (not ord_leaks_toc) and (not ord_leaks_files),
        "ordinary_leaks_toc": ord_leaks_toc[:10],
        "ordinary_leaks_files": ord_leaks_files[:10],
        "candidate_has_flags_in_pyz_only": cand_has_flags and (not cand_has_loose_flags),
        "candidate_excludes_probe": not cand_has_probe,
        "missing_dep_omits_checkpoint_memory": not miss_has_mem,
        "size_delta_bytes": delta,
        "size_delta_mib": round(delta / (1024 * 1024), 2),
        "size_delta_within_50mib": delta <= SIZE_DELTA_LIMIT_BYTES,
        "electron_bundles_checked": electron_checked,
        "electron_bundle_leaks": electron_leaks,
        "pyz_reader_available": bool(ord_toc or cand_toc),
    }
    ok = (
        checks["ordinary_clean"]
        and checks["candidate_excludes_probe"]
        and checks["missing_dep_omits_checkpoint_memory"]
        and checks["size_delta_within_50mib"]
        and checks["pyz_reader_available"]
        and len(electron_checked) == len(ORDINARY_ELECTRON_BUNDLES)
        and (not electron_leaks)
    )
    ok = ok and checks["candidate_has_flags_in_pyz_only"]

    payload = {"ok": ok, "abi": manifest["abi"], "checks": checks}
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
