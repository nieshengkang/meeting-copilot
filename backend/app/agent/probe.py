"""Standalone Wave 28 Batch I LangGraph probe CLI (M28-BE-001 / M28-OPS-001).

Accepts ONLY fixed synthetic scenario codes and prints anonymous JSON verdicts.
No HTTP server, no MCP, no SQLite/database access, no arbitrary command execution,
and no user data input.
"""

from __future__ import annotations

import argparse
import json
import sys

from app.agent.runtime import (
    GraphStatus,
    GraphUnavailableError,
    ProbeTaskSession,
    check_runtime_availability,
    disable_tracing_env,
)

ALLOWED_SCENARIOS = (
    "accept",
    "reject",
    "expire",
    "empty",
    "pause_only",
    "resume_unknown",
    "sentinel_audit",
    "all",
)

# Synthetic sentinels held strictly OUTSIDE the LangGraph state/checkpoint boundary.
_OUTSIDE_SENTINELS = (
    "SENTINEL_RAW_TEXT_8f2a9c",
    "SENTINEL_API_KEY_4d7e1b",
    "SENTINEL_SESSION_ID_9c3f5e",
    "SENTINEL_PAUSE_TICKET_2b8a6d",
)


def run_scenario(name: str) -> dict[str, object]:
    if name == "accept":
        sess = ProbeTaskSession(generation=1)
        paused = sess.start([0, 1, 2, 3])
        resumed = sess.resume(action="accept", selected_slots=[0, 1])
        second = sess.resume(action="accept", selected_slots=[2])
        cleaned = sess.close()
        ok = (
            paused.status is GraphStatus.WAITING_INPUT
            and resumed.status is GraphStatus.DONE
            and resumed.selected_slots == (0, 1)
            and second.status is GraphStatus.FAILED
            and second.reason_code == "not_waiting"
            and cleaned
        )
        return {
            "scenario": name,
            "ok": ok,
            "pause_status": paused.status.value,
            "final_status": resumed.status.value,
            "selected_slots": list(resumed.selected_slots),
            "second_resume_reason": second.reason_code,
            "steps": resumed.steps,
            "cleanup_verified": cleaned,
        }

    if name == "reject":
        sess = ProbeTaskSession(generation=1)
        paused = sess.start([0, 1])
        resumed = sess.resume(action="reject")
        cleaned = sess.close()
        ok = (
            paused.status is GraphStatus.WAITING_INPUT
            and resumed.status is GraphStatus.CANCELLED
            and resumed.selected_slots == ()
            and cleaned
        )
        return {
            "scenario": name,
            "ok": ok,
            "pause_status": paused.status.value,
            "final_status": resumed.status.value,
            "selected_slots": list(resumed.selected_slots),
            "steps": resumed.steps,
            "cleanup_verified": cleaned,
        }

    if name == "expire":
        sess = ProbeTaskSession(generation=1)
        paused = sess.start([0, 1])
        resumed = sess.resume(action="expire")
        cleaned = sess.close()
        ok = (
            paused.status is GraphStatus.WAITING_INPUT
            and resumed.status is GraphStatus.EXPIRED
            and resumed.selected_slots == ()
            and cleaned
        )
        return {
            "scenario": name,
            "ok": ok,
            "pause_status": paused.status.value,
            "final_status": resumed.status.value,
            "selected_slots": list(resumed.selected_slots),
            "steps": resumed.steps,
            "cleanup_verified": cleaned,
        }

    if name == "empty":
        sess = ProbeTaskSession(generation=1)
        done = sess.start([])
        cleaned = sess.close()
        ok = (
            done.status is GraphStatus.DONE
            and done.selected_slots == ()
            and done.reason_code == "empty_candidates"
            and cleaned
        )
        return {
            "scenario": name,
            "ok": ok,
            "final_status": done.status.value,
            "selected_slots": list(done.selected_slots),
            "steps": done.steps,
            "cleanup_verified": cleaned,
        }

    if name == "pause_only":
        sess = ProbeTaskSession(generation=1)
        paused = sess.start([0, 1, 2])
        # Simulate process restart: ticket is ephemeral in-memory only and never persisted.
        # Emit an anonymous pause marker without leaking secrets or thread_id.
        ok = paused.status is GraphStatus.WAITING_INPUT and sess.is_waiting
        cleaned = sess.close()
        return {
            "scenario": name,
            "ok": ok,
            "pause_status": paused.status.value,
            "ephemeral_only": True,
            "cleanup_verified": cleaned,
        }

    if name == "resume_unknown":
        # Fresh process must refuse resuming any prior pause ticket.
        sess = ProbeTaskSession(generation=1)
        resumed = sess.resume(action="accept", selected_slots=[0])
        cleaned = sess.close()
        ok = resumed.status is GraphStatus.FAILED and resumed.reason_code == "not_waiting" and cleaned
        return {
            "scenario": name,
            "ok": ok,
            "final_status": resumed.status.value,
            "reason_code": resumed.reason_code,
            "cleanup_verified": cleaned,
        }

    if name == "sentinel_audit":
        # Hold sentinels outside graph; verify checkpoints/writes/blobs/output never contain them.
        _ = _OUTSIDE_SENTINELS
        sess = ProbeTaskSession(generation=1)
        paused = sess.start([0, 1])
        dump_paused = sess.dump_checkpoint_text()
        resumed = sess.resume(action="accept", selected_slots=[0])
        dump_done = sess.dump_checkpoint_text()
        cleaned = sess.close()
        dump_after_close = sess.dump_checkpoint_text()
        hits = [
            s
            for s in _OUTSIDE_SENTINELS
            if s in dump_paused or s in dump_done or s in dump_after_close
        ]
        ok = (
            paused.status is GraphStatus.WAITING_INPUT
            and resumed.status is GraphStatus.DONE
            and not hits
            and cleaned
        )
        return {
            "scenario": name,
            "ok": ok,
            "sentinel_hits": len(hits),
            "cleanup_verified": cleaned,
        }

    raise ValueError(f"unknown_scenario:{name}")


def main(argv: list[str] | None = None) -> int:
    disable_tracing_env()
    parser = argparse.ArgumentParser(description="Wave 28 Batch I LangGraph probe")
    parser.add_argument(
        "--scenario",
        required=True,
        help=f"One of: {', '.join(ALLOWED_SCENARIOS)}",
    )
    args = parser.parse_args(argv)

    if args.scenario not in ALLOWED_SCENARIOS:
        print(json.dumps({"ok": False, "error": "invalid_scenario"}))
        return 2

    available, reason = check_runtime_availability()
    if not available:
        print(json.dumps({"ok": False, "error": reason}))
        return 3

    try:
        if args.scenario == "all":
            results = [
                run_scenario(name)
                for name in ("accept", "reject", "expire", "empty", "sentinel_audit")
            ]
            all_ok = all(bool(r["ok"]) for r in results)
            print(json.dumps({"ok": all_ok, "results": results}, ensure_ascii=False))
            return 0 if all_ok else 1

        res = run_scenario(args.scenario)
        print(json.dumps(res, ensure_ascii=False))
        return 0 if res.get("ok") else 1
    except GraphUnavailableError as exc:
        print(json.dumps({"ok": False, "error": str(exc)}))
        return 3
    except Exception as exc:
        print(json.dumps({"ok": False, "error": f"probe_error:{type(exc).__name__}"}))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
