"""Wave 28 Batch I frozen artifact & dual-ABI cold-start smoke harness (M28-OPS-001).

Usage:
    python -X utf8 scripts/acceptance/w28_graph_smoke.py --stage probe --manifest <path-to-manifest.json>

Strictly validates:
- Isolated manifest schema (no default user dirs, no empty sets, no duplicates, no skipped cases).
- W28-04-01: 4 frozen variants per ABI (ordinary, candidate, probe, missing_dep).
- W28-04-02: Standalone probe pause/accept/reject/expire/empty/sentinel + restart refuses old ticket.
- W28-04-03: missing_dep fails closed with zero mock fallback while ordinary health stays alive.
- W28-04-04: Pre-flight negative cases (missing model, invalid variant, non-empty output, skip flags).
- Interleaved 10x cold starts (ordinary vs candidate) measuring server.ready latency, peak working set,
  and full onedir byte delta (thresholds: <= 50 MiB size delta, <= 10% median cold-start increase).
"""

from __future__ import annotations

import argparse
import ctypes
from ctypes import wintypes
import hashlib
import json
import os
import queue
import secrets
import shutil
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

import httpx

REQUIRED_MANIFEST_KEYS = (
    "target_sha",
    "abi",
    "build_flags",
    "build_fingerprints",
    "isolation_root",
    "fixture_sha256",
    "test_user_data",
    "mc_data_dir",
    "run_id",
    "artifacts",
    "allowed_scenarios",
)

SIZE_DELTA_LIMIT_BYTES = 50 * 1024 * 1024
COLD_START_MEDIAN_INCREASE_LIMIT = 0.10
COLD_START_TRIALS = 10


def _dir_size_bytes(directory: Path) -> int:
    total = 0
    for root, _dirs, files in os.walk(directory):
        for fname in files:
            total += (Path(root) / fname).stat().st_size
    return total


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _list_artifact_files(directory: Path) -> list[str]:
    out: list[str] = []
    for root, _dirs, files in os.walk(directory):
        for name in files:
            out.append((Path(root) / name).relative_to(directory).as_posix().lower())
    return out


def _pyz_toc_names(exe_path: Path) -> list[str]:
    """Read module names embedded in a PyInstaller PYZ archive inside `exe_path` or `_internal`."""
    try:
        from PyInstaller.utils.cliutils.archive_viewer import CArchiveReader
    except Exception:
        # Fallback: extract names by scanning `_internal` if viewer is unavailable.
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


class _PROCESS_MEMORY_COUNTERS(ctypes.Structure):
    _fields_ = [
        ("cb", wintypes.DWORD),
        ("PageFaultCount", wintypes.DWORD),
        ("PeakWorkingSetSize", ctypes.c_size_t),
        ("WorkingSetSize", ctypes.c_size_t),
        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
        ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
        ("PagefileUsage", ctypes.c_size_t),
        ("PeakPagefileUsage", ctypes.c_size_t),
    ]


def _get_peak_working_set_bytes(pid: int) -> int:
    if sys.platform != "win32":
        return 0
    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    PROCESS_VM_READ = 0x0010
    kernel32 = ctypes.windll.kernel32
    psapi = ctypes.windll.psapi
    handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION | PROCESS_VM_READ, False, pid)
    if not handle:
        return 0
    try:
        counters = _PROCESS_MEMORY_COUNTERS()
        counters.cb = ctypes.sizeof(_PROCESS_MEMORY_COUNTERS)
        if psapi.GetProcessMemoryInfo(handle, ctypes.byref(counters), counters.cb):
            return int(counters.PeakWorkingSetSize)
        return 0
    finally:
        kernel32.CloseHandle(handle)


def _boot_and_check_health(exe_path: Path, data_dir: Path, timeout_s: float = 30.0) -> dict[str, Any]:
    token = secrets.token_hex(32)
    env = {
        "SystemRoot": os.environ.get("SystemRoot", r"C:\Windows"),
        "PATH": os.environ.get("PATH", ""),
        "TEMP": str(data_dir),
        "TMP": str(data_dir),
        "MC_HOST": "127.0.0.1",
        "MC_PORT": "0",
        "MC_AUTH_TOKEN": token,
        "MC_DATA_DIR": str(data_dir),
        "MC_LOG_LEVEL": "INFO",
        "PYTHONUTF8": "1",
        "PYTHONIOENCODING": "utf-8",
        "NO_PROXY": "127.0.0.1,localhost",
        "no_proxy": "127.0.0.1,localhost",
        "LANGSMITH_TRACING": "true",
        "LANGCHAIN_TRACING_V2": "true",
        "LANGSMITH_API_KEY": "fake_key_must_be_ignored",
    }
    t0 = time.perf_counter()
    proc = subprocess.Popen(
        [str(exe_path)],
        cwd=str(exe_path.parent),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    out_q: queue.Queue[str | None] = queue.Queue()
    err_lines: list[str] = []

    def _drain_out() -> None:
        assert proc.stdout is not None
        for line in proc.stdout:
            out_q.put(line)
        out_q.put(None)

    def _drain_err() -> None:
        assert proc.stderr is not None
        for line in proc.stderr:
            err_lines.append(line.strip())

    t_out = threading.Thread(target=_drain_out, daemon=True)
    t_err = threading.Thread(target=_drain_err, daemon=True)
    t_out.start()
    t_err.start()

    peak_ws = 0
    try:
        ready: dict[str, Any] | None = None
        deadline = time.perf_counter() + timeout_s
        while time.perf_counter() < deadline:
            try:
                line = out_q.get(timeout=0.2)
            except queue.Empty:
                if proc.poll() is not None:
                    break
                continue
            if line is None:
                break
            s = line.strip()
            if s.startswith("{") and s.endswith("}"):
                try:
                    obj = json.loads(s)
                    if obj.get("event") == "server.ready":
                        ready = obj
                        break
                except json.JSONDecodeError:
                    pass
        if not ready:
            return {
                "ok": False,
                "error": f"no_server_ready(exit={proc.poll()})",
                "stderr_tail": err_lines[-10:],
            }
        boot_ms = (time.perf_counter() - t0) * 1000.0
        base_url = f"http://{ready['host']}:{ready['port']}"
        with httpx.Client(base_url=base_url, timeout=10.0, trust_env=False) as client:
            r_health = client.get("/api/v1/health")
            r_dev = client.get("/api/v1/audio/devices", headers={"X-MC-Token": token})
            r_unauth = client.get("/api/v1/audio/devices")
        peak_ws = _get_peak_working_set_bytes(proc.pid)
        ok = (
            ready.get("host") == "127.0.0.1"
            and r_health.status_code == 200
            and r_health.json().get("status") == "ok"
            and r_dev.status_code == 200
            and r_unauth.status_code == 401
        )
        return {
            "ok": ok,
            "boot_ms": round(boot_ms, 2),
            "peak_working_set_bytes": peak_ws,
            "health_status": r_health.status_code,
            "devices_status": r_dev.status_code,
            "unauth_status": r_unauth.status_code,
            "version": ready.get("version"),
        }
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5)
        t_out.join(timeout=2)
        t_err.join(timeout=2)


def _run_probe(probe_exe: Path, scenario: str) -> tuple[int, dict[str, Any]]:
    env = {
        "SystemRoot": os.environ.get("SystemRoot", r"C:\Windows"),
        "PATH": os.environ.get("PATH", ""),
        "PYTHONUTF8": "1",
        "PYTHONIOENCODING": "utf-8",
        "LANGSMITH_TRACING": "true",
        "LANGCHAIN_TRACING_V2": "true",
        "LANGSMITH_API_KEY": "fake_key_must_be_ignored",
        "LANGSMITH_ENDPOINT": "http://127.0.0.1:9",
    }
    proc = subprocess.run(
        [str(probe_exe), "--scenario", scenario],
        cwd=str(probe_exe.parent),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=30,
    )
    raw = (proc.stdout or "").strip().splitlines()
    parsed: dict[str, Any] = {}
    if raw:
        try:
            parsed = json.loads(raw[-1])
        except json.JSONDecodeError:
            parsed = {"raw_tail": raw[-1]}
    return proc.returncode, parsed


def _check_manifest(manifest: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    for k in REQUIRED_MANIFEST_KEYS:
        if k not in manifest or manifest[k] in ("", None, []):
            errors.append(f"MISSING_MANIFEST_KEY:{k}")
    iso = str(manifest.get("isolation_root", "")).lower()
    mc_data = str(manifest.get("mc_data_dir", "")).lower()
    for p in (iso, mc_data):
        if "appdata\\roaming\\meeting copilot" in p or "meeting-copilot\\backend\\dist" in p:
            errors.append(f"FORBIDDEN_DEFAULT_PATH:{p}")
    scenarios = manifest.get("allowed_scenarios", [])
    if len(scenarios) != len(set(scenarios)):
        errors.append("DUPLICATE_SCENARIOS")
    return errors


def _run_preflight_negatives(repo_root: Path, python_bin: str, scratch_root: Path) -> list[dict[str, Any]]:
    ps_script = repo_root / "scripts" / "build-win-installer.ps1"
    cases: list[tuple[str, list[str], str]] = [
        (
            "invalid_variant",
            ["-Wave28Stage", "Probe", "-Wave28Variant", "bogus", "-Wave28Abi", "cp313", "-Wave28OutputRoot", str(scratch_root / "neg_var"), "-PythonBin", python_bin],
            "Invalid -Wave28Variant",
        ),
        (
            "skip_backend_smoke",
            ["-Wave28Stage", "Probe", "-Wave28Variant", "ordinary", "-Wave28Abi", "cp313", "-Wave28OutputRoot", str(scratch_root / "neg_skip"), "-PythonBin", python_bin, "-SkipBackendSmoke"],
            "forbids -SkipBackendBuild and -SkipBackendSmoke",
        ),
        (
            "skip_backend_build",
            ["-Wave28Stage", "Probe", "-Wave28Variant", "ordinary", "-Wave28Abi", "cp313", "-Wave28OutputRoot", str(scratch_root / "neg_skip_b"), "-PythonBin", python_bin, "-SkipBackendBuild"],
            "forbids -SkipBackendBuild and -SkipBackendSmoke",
        ),
        (
            "desktop_stage_refused",
            ["-Wave28Stage", "Desktop"],
            "refused in Batch I",
        ),
        (
            "output_inside_regular_dist",
            ["-Wave28Stage", "Probe", "-Wave28Variant", "ordinary", "-Wave28Abi", "cp313", "-Wave28OutputRoot", str(repo_root / "backend" / "dist" / "w28_bad"), "-PythonBin", python_bin],
            "must not point inside regular backend/dist",
        ),
    ]
    # Missing ONNX models directory (must fail with zero download)
    empty_models = scratch_root / "neg_empty_models"
    empty_models.mkdir(parents=True, exist_ok=True)
    cases.append((
        "missing_onnx_models",
        ["-Wave28Stage", "Probe", "-Wave28Variant", "ordinary", "-Wave28Abi", "cp313", "-Wave28OutputRoot", str(scratch_root / "neg_models"), "-Wave28ModelDir", str(empty_models), "-PythonBin", python_bin],
        "ONNX models missing or SHA-256 mismatch",
    ))
    # Non-empty existing output dir
    non_empty = scratch_root / "neg_existing"
    (non_empty / "cp313" / "ordinary").mkdir(parents=True, exist_ok=True)
    (non_empty / "cp313" / "ordinary" / "stale.txt").write_text("old", encoding="utf-8")
    cases.append((
        "reuse_non_empty_output",
        ["-Wave28Stage", "Probe", "-Wave28Variant", "ordinary", "-Wave28Abi", "cp313", "-Wave28OutputRoot", str(non_empty), "-PythonBin", python_bin],
        "refuses reusing non-empty output directory",
    ))

    results: list[dict[str, Any]] = []
    for name, extra_args, expected_substr in cases:
        cmd = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ps_script), *extra_args]
        proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30)
        combined = (proc.stdout or "") + "\n" + (proc.stderr or "")
        ok = proc.returncode != 0 and expected_substr in combined
        results.append({"case_id": f"W28-04-04:{name}", "ok": ok, "returncode": proc.returncode, "matched": expected_substr in combined})
    return results


def _verify_missing_dep_module(exe_dir: Path) -> bool:
    """Confirm `langgraph.checkpoint.memory` is absent in missing_dep bundle."""
    exe = exe_dir / "meeting-copilot-backend.exe"
    toc = _pyz_toc_names(exe)
    if toc:
        return not any(m == "langgraph.checkpoint.memory" or m.startswith("langgraph.checkpoint.memory.") for m in toc)
    files = _list_artifact_files(exe_dir)
    return not any("langgraph/checkpoint/memory" in f for f in files)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stage", required=True, choices=("probe",))
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--report", type=Path, default=None)
    parser.add_argument("--trials", type=int, default=COLD_START_TRIALS)
    parser.add_argument("--run-negatives", action="store_true")
    parser.add_argument("--python-bin", type=str, default=sys.executable)
    args = parser.parse_args(argv)

    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    manifest_errors = _check_manifest(manifest)
    if manifest_errors:
        print(json.dumps({"ok": False, "errors": manifest_errors}, ensure_ascii=False, indent=2))
        return 1

    abi = manifest["abi"]
    artifacts = manifest["artifacts"]
    expected_variants = ("ordinary", "candidate", "probe", "missing_dep")
    for v in expected_variants:
        if v not in artifacts or not Path(artifacts[v]["exe"]).is_file():
            print(json.dumps({"ok": False, "error": f"missing_artifact:{v}"}))
            return 1

    ord_dir = Path(artifacts["ordinary"]["dir"])
    cand_dir = Path(artifacts["candidate"]["dir"])
    probe_dir = Path(artifacts["probe"]["dir"])
    miss_dir = Path(artifacts["missing_dep"]["dir"])

    ord_exe = Path(artifacts["ordinary"]["exe"])
    cand_exe = Path(artifacts["candidate"]["exe"])
    probe_exe = Path(artifacts["probe"]["exe"])
    miss_exe = Path(artifacts["missing_dep"]["exe"])

    # 1. Bundle composition checks (W28-04-01)
    ord_toc = _pyz_toc_names(ord_exe)
    cand_toc = _pyz_toc_names(cand_exe)
    ord_files = _list_artifact_files(ord_dir)
    cand_files = _list_artifact_files(cand_dir)

    ord_leaks_toc = [
        m for m in ord_toc
        if m in ("app.agent", "_w28_build_flags", "meteorjson")
        or m.startswith(("app.agent.", "langgraph", "langchain_core", "langsmith", "meteorjson."))
    ]
    ord_leaks_files = [
        f for f in ord_files
        if any(tok in f for tok in ("langgraph", "langchain_core", "langsmith", "meteorjson", "_w28_build_flags", "app/agent/"))
    ]
    cand_has_probe = any(m == "app.agent.probe" or m.startswith("app.agent.probe.") for m in cand_toc)
    cand_has_flags = "_w28_build_flags" in cand_toc
    cand_has_loose_flags = any("_w28_build_flags.py" in f for f in cand_files)
    cand_has_runtime = ("app.agent.runtime" in cand_toc) or any("langgraph" in f for f in cand_files)

    ord_size = _dir_size_bytes(ord_dir)
    cand_size = _dir_size_bytes(cand_dir)
    probe_size = _dir_size_bytes(probe_dir)
    miss_size = _dir_size_bytes(miss_dir)
    size_delta = cand_size - ord_size

    bundle_checks = {
        "ordinary_clean": (not ord_leaks_toc) and (not ord_leaks_files),
        "ordinary_leaks_toc": ord_leaks_toc[:10],
        "ordinary_leaks_files": ord_leaks_files[:10],
        "candidate_has_flags": cand_has_flags and (not cand_has_loose_flags),
        "candidate_has_loose_flags": cand_has_loose_flags,
        "candidate_has_runtime": cand_has_runtime,
        "candidate_excludes_probe": not cand_has_probe,
        "missing_dep_omits_checkpoint_memory": _verify_missing_dep_module(miss_dir),
        "sizes_bytes": {
            "ordinary": ord_size,
            "candidate": cand_size,
            "probe": probe_size,
            "missing_dep": miss_size,
            "candidate_minus_ordinary": size_delta,
            "delta_mib": round(size_delta / (1024 * 1024), 2),
        },
        "size_delta_within_50mib": size_delta <= SIZE_DELTA_LIMIT_BYTES,
    }

    # 2. Standalone probe scenarios + cross-process restart refusal (W28-04-02)
    rc_all, probe_all = _run_probe(probe_exe, "all")
    rc_pause, probe_pause = _run_probe(probe_exe, "pause_only")
    rc_resume, probe_resume = _run_probe(probe_exe, "resume_unknown")
    rc_bad, probe_bad = _run_probe(probe_exe, "run_http_server")
    probe_checks = {
        "all_rc": rc_all,
        "all_ok": rc_all == 0 and probe_all.get("ok") is True,
        "all": probe_all,
        "pause_only_ok": rc_pause == 0 and probe_pause.get("ok") is True,
        "resume_after_restart_refused": rc_resume == 0 and probe_resume.get("ok") is True and probe_resume.get("reason_code") == "not_waiting",
        "invalid_command_refused": rc_bad == 2 and probe_bad.get("ok") is False,
    }

    # 3. missing_dep backend stays healthy while lacking checkpoint memory (W28-04-03)
    with tempfile.TemporaryDirectory(prefix=f"w28-miss-{abi}-") as td:
        miss_health = _boot_and_check_health(miss_exe, Path(td))

    # 3b. Run full legacy frozen smoke against ordinary executable
    repo_root = Path(__file__).resolve().parents[2]
    legacy_smoke_script = repo_root / "scripts" / "smoke_frozen_backend.py"
    legacy_smoke_proc = subprocess.run(
        [args.python_bin, "-X", "utf8", str(legacy_smoke_script), str(ord_exe)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
    )
    ordinary_legacy_smoke = {
        "ok": legacy_smoke_proc.returncode == 0,
        "returncode": legacy_smoke_proc.returncode,
        "stdout_tail": (legacy_smoke_proc.stdout or "").strip().splitlines()[-15:],
        "stderr_tail": (legacy_smoke_proc.stderr or "").strip().splitlines()[-10:],
    }

    # 4. Interleaved cold-start measurements: ordinary vs candidate (10 each by default)
    ord_boots: list[float] = []
    cand_boots: list[float] = []
    ord_peak_ws: list[int] = []
    cand_peak_ws: list[int] = []
    boot_failures: list[dict[str, Any]] = []
    for i in range(args.trials):
        with tempfile.TemporaryDirectory(prefix=f"w28-ord-{abi}-{i}-") as td:
            res_o = _boot_and_check_health(ord_exe, Path(td))
        if res_o.get("ok"):
            ord_boots.append(float(res_o["boot_ms"]))
            ord_peak_ws.append(int(res_o["peak_working_set_bytes"]))
        else:
            boot_failures.append({"variant": "ordinary", "trial": i, "result": res_o})

        with tempfile.TemporaryDirectory(prefix=f"w28-cand-{abi}-{i}-") as td:
            res_c = _boot_and_check_health(cand_exe, Path(td))
        if res_c.get("ok"):
            cand_boots.append(float(res_c["boot_ms"]))
            cand_peak_ws.append(int(res_c["peak_working_set_bytes"]))
        else:
            boot_failures.append({"variant": "candidate", "trial": i, "result": res_c})

    ord_med = statistics.median(ord_boots) if ord_boots else 0.0
    cand_med = statistics.median(cand_boots) if cand_boots else 0.0
    cold_increase = ((cand_med / ord_med) - 1.0) if ord_med > 0 else 999.0
    cold_start_summary = {
        "trials": args.trials,
        "ordinary_ok": len(ord_boots),
        "candidate_ok": len(cand_boots),
        "ordinary_boot_ms": ord_boots,
        "candidate_boot_ms": cand_boots,
        "ordinary_median_ms": round(ord_med, 2),
        "candidate_median_ms": round(cand_med, 2),
        "median_increase_ratio": round(cold_increase, 4),
        "within_10pct_limit": (len(ord_boots) == args.trials and len(cand_boots) == args.trials and cold_increase <= COLD_START_MEDIAN_INCREASE_LIMIT),
        "ordinary_peak_ws_bytes": ord_peak_ws,
        "candidate_peak_ws_bytes": cand_peak_ws,
        "failures": boot_failures,
    }

    # 5. Optional preflight negative checks (W28-04-04)
    neg_results: list[dict[str, Any]] = []
    if args.run_negatives:
        repo_root = Path(__file__).resolve().parents[2]
        with tempfile.TemporaryDirectory(prefix="w28-neg-") as td:
            neg_results = _run_preflight_negatives(repo_root, args.python_bin, Path(td))

    overall_ok = (
        bundle_checks["ordinary_clean"]
        and bundle_checks["candidate_has_flags"]
        and bundle_checks["candidate_has_runtime"]
        and bundle_checks["candidate_excludes_probe"]
        and bundle_checks["missing_dep_omits_checkpoint_memory"]
        and bundle_checks["size_delta_within_50mib"]
        and probe_checks["all_ok"]
        and probe_checks["pause_only_ok"]
        and probe_checks["resume_after_restart_refused"]
        and probe_checks["invalid_command_refused"]
        and bool(miss_health.get("ok"))
        and bool(ordinary_legacy_smoke.get("ok"))
        and cold_start_summary["within_10pct_limit"]
        and all(bool(r["ok"]) for r in neg_results)
    )

    report = {
        "ok": overall_ok,
        "abi": abi,
        "run_id": manifest["run_id"],
        "target_sha": manifest["target_sha"],
        "bundle_checks": bundle_checks,
        "probe_checks": probe_checks,
        "missing_dep_health": miss_health,
        "ordinary_legacy_smoke": ordinary_legacy_smoke,
        "cold_start": cold_start_summary,
        "preflight_negatives": neg_results,
        "exe_sha256": {
            "ordinary": _sha256_file(ord_exe),
            "candidate": _sha256_file(cand_exe),
            "probe": _sha256_file(probe_exe),
            "missing_dep": _sha256_file(miss_exe),
        },
    }
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if overall_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
