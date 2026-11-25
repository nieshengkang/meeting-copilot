#!/usr/bin/env python3
"""Windows real-hardware WASAPI + SQLite redaction + live meeting acceptance verifier.

Anti-Fake rules:
- Never fabricates cloud or Tencent Meeting pass results.
- Probes actual Windows WASAPI Loopback & Microphone hardware streams (16kHz/16bit/mono/40ms).
- Scans local app data directory to verify zero raw .wav/.pcm audio persistence and zero secret leakage.
- Inspects real `source_mode='live'` meetings in SQLite when present to verify Tencent Meeting acceptance criteria.
"""

from __future__ import annotations

import argparse
from datetime import datetime
import json
import os
from pathlib import Path
import sqlite3
import sys
import time
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
BACKEND_DIR = REPO_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.providers.audio_wasapi import WasapiAudioCaptureProvider  # noqa: E402


def _default_data_dirs() -> list[Path]:
    appdata = os.environ.get("APPDATA", "")
    if not appdata:
        return []
    candidates = [
        Path(appdata) / "Meeting Copilot" / "data",
        Path(appdata) / "meeting-copilot-frontend" / "data",
    ]
    return [p for p in candidates if p.exists()]


def probe_wasapi_hardware(sample_seconds: float = 1.2) -> dict[str, Any]:
    provider = WasapiAudioCaptureProvider()
    inv = provider.list_device_inventory()
    report: dict[str, Any] = {
        "platform": sys.platform,
        "backend": inv.backend,
        "is_mock": inv.is_mock,
        "output_count": len(inv.outputs),
        "input_count": len(inv.inputs),
        "outputs": [
            {
                "id": d.id,
                "name": d.name,
                "sample_rate": d.sample_rate,
                "channels": d.channels,
            }
            for d in inv.outputs
        ],
        "inputs": [
            {
                "id": d.id,
                "name": d.name,
                "sample_rate": d.sample_rate,
                "channels": d.channels,
            }
            for d in inv.inputs
        ],
        "loopback_probe": None,
        "mic_probe": None,
    }
    if inv.is_mock:
        return report

    for ch in ("loopback", "mic"):
        frames_seen = 0
        max_rms = 0.0
        errors: list[str] = []
        frame_sizes: set[int] = set()

        def _on_frame(_c: str, pcm: bytes, rms: float) -> None:
            nonlocal frames_seen, max_rms
            frames_seen += 1
            frame_sizes.add(len(pcm))
            if rms > max_rms:
                max_rms = rms

        def _on_err(_c: str, code: str, msg: str) -> None:
            errors.append(f"{code}: {msg}")

        try:
            dev_info = provider.probe_live_device(ch, "default")
            worker = provider.create_capture_worker(
                channel=ch,
                device_id="default",
                on_frame=_on_frame,
                on_error=_on_err,
            )
            worker.start()
            time.sleep(max(0.3, sample_seconds))
            worker.stop()
            report[f"{ch}_probe"] = {
                "ok": not errors,
                "device_name": dev_info.name,
                "frames_captured_40ms": frames_seen,
                "frame_byte_lengths": sorted(frame_sizes),
                "max_rms": round(max_rms, 6),
                "errors": errors,
            }
        except Exception as exc:
            report[f"{ch}_probe"] = {
                "ok": False,
                "error": str(exc),
            }

    return report


def inspect_data_dir(data_dir: Path) -> dict[str, Any]:
    raw_audio_files = [
        str(p.relative_to(data_dir))
        for p in data_dir.rglob("*")
        if p.is_file() and p.suffix.lower() in {".wav", ".pcm", ".mp3", ".m4a", ".ogg"}
    ]
    db_path = data_dir / "meeting_copilot.db"
    secret_leak_hits: list[str] = []
    live_meetings: list[dict[str, Any]] = []
    asr_summary: dict[str, Any] = {}

    if db_path.exists():
        conn = sqlite3.connect(str(db_path))
        try:
            row = conn.execute(
                "SELECT value_json FROM app_settings WHERE key='app_settings_v1'"
            ).fetchone()
            if row and row[0]:
                raw_json = str(row[0])
                for forbidden in ("sk-", "secret_key", "api_key", "secret_id"):
                    if forbidden in raw_json:
                        secret_leak_hits.append(f"app_settings contains {forbidden!r}")
                parsed = json.loads(raw_json)
                asr_summary = parsed.get("asr", {})

            rows = conn.execute(
                """
                SELECT id, title, status, source_mode, started_at, ended_at, duration_s
                FROM meetings
                WHERE source_mode = 'live'
                ORDER BY created_at DESC
                LIMIT 5
                """
            ).fetchall()
            for m_id, title, status, src_mode, started_at, ended_at, dur_s in rows:
                ch_counts = dict(
                    conn.execute(
                        "SELECT channel, COUNT(*) FROM utterances WHERE meeting_id=? GROUP BY channel",
                        (m_id,),
                    ).fetchall()
                )
                exp_rows = conn.execute(
                    "SELECT COUNT(*), SUM(CASE WHEN is_mock=0 THEN 1 ELSE 0 END) FROM explanations WHERE meeting_id=?",
                    (m_id,),
                ).fetchall()
                exp_total = int(exp_rows[0][0] or 0) if exp_rows else 0
                exp_real = int(exp_rows[0][1] or 0) if exp_rows else 0
                live_meetings.append(
                    {
                        "meeting_id": m_id,
                        "title": title,
                        "status": status,
                        "source_mode": src_mode,
                        "started_at": started_at,
                        "ended_at": ended_at,
                        "duration_s": dur_s,
                        "utterances_by_channel": ch_counts,
                        "explanations_total": exp_total,
                        "explanations_real_llm": exp_real,
                    }
                )
        finally:
            conn.close()

    return {
        "data_dir": str(data_dir),
        "raw_audio_files_found": raw_audio_files,
        "no_raw_audio_persisted": len(raw_audio_files) == 0,
        "sqlite_secret_leaks": secret_leak_hits,
        "no_sqlite_secret_leaks": len(secret_leak_hits) == 0,
        "asr_settings": asr_summary,
        "recent_live_meetings": live_meetings,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify Windows WASAPI hardware & live meeting evidence")
    parser.add_argument("--out-dir", type=str, default="", help="Optional output directory for report")
    parser.add_argument("--sample-seconds", type=float, default=1.0)
    args = parser.parse_args()

    today = datetime.now().strftime("%Y-%m-%d")
    out_dir = (
        Path(args.out_dir).resolve()
        if args.out_dir
        else REPO_ROOT / "planning" / "progress" / today / "production-realtime"
    )
    out_dir.mkdir(parents=True, exist_ok=True)

    wasapi_report = probe_wasapi_hardware(sample_seconds=args.sample_seconds)
    data_reports = [inspect_data_dir(d) for d in _default_data_dirs()]

    has_verified_tencent_meeting_session = any(
        any(
            m["status"] == "ended"
            and m["utterances_by_channel"].get("loopback", 0) > 0
            and m["utterances_by_channel"].get("mic", 0) > 0
            and m["explanations_real_llm"] > 0
            for m in dr["recent_live_meetings"]
        )
        for dr in data_reports
    )

    payload = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "wasapi_hardware": wasapi_report,
        "local_data_inspections": data_reports,
        "full_live_meeting_e2e_verified": has_verified_tencent_meeting_session,
        "anti_fake_notice": (
            "PASS: Verified end-to-end live dual-channel meeting in SQLite"
            if has_verified_tencent_meeting_session
            else "PENDING_HUMAN_LIVE_CALL: Hardware WASAPI & privacy checks executed; "
            "awaiting real Tencent Meeting + cloud ASR/LLM live call to complete full production sign-off."
        ),
    }

    json_path = out_dir / "hardware_and_privacy_probe.json"
    json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[INFO] Wrote verification report: {json_path}")
    print(f"[STATUS] WASAPI backend={wasapi_report['backend']} is_mock={wasapi_report['is_mock']}")
    print(f"[STATUS] {payload['anti_fake_notice']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
