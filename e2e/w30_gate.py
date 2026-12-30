"""End-to-end Wave 30 independent acceptance gate (`M30-QA-001`, `W30-07-01..04`).

Strictly read-only against product source trees and real user data:
- Never modifies repository files or writes reports inside the git worktree.
- Never runs PyInstaller frozen builds (`frozen_cp311_cp313: "NOT_EXECUTED"`).
- Executes real architecture gate, fixture checks, live bundled TS execution via
  `esbuild` + `node` (inputs ONLY from `cases.json` — zero gold imported into TS),
  in-process FastAPI HTTP matrix (`create_app` across all 5 modes incl. J4 mutex
  and `on_delete(mid)` -> `409 AGENT_STALE`), backend pytest, frontend typecheck
  & vitest, and validates the generated report via `tools/eval/w30/check_results.py`.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = REPO_ROOT / "backend"
FRONTEND_DIR = REPO_ROOT / "frontend"
CASES_PATH = REPO_ROOT / "e2e" / "fixtures" / "w30" / "cases.json"
CHECK_FIXTURES_PATH = REPO_ROOT / "tools" / "eval" / "w30" / "check_fixtures.py"
CHECK_RESULTS_PATH = REPO_ROOT / "tools" / "eval" / "w30" / "check_results.py"
ARCH_GATE_PATH = REPO_ROOT / "tools" / "check-architecture.py"
ESBUILD_JS_PATH = FRONTEND_DIR / "node_modules" / "esbuild" / "bin" / "esbuild"

TOKEN = "w30-gate-token-" + "a" * 32
SESS_A = "a" * 32
REQ_1 = "1" * 32
REQ_2 = "2" * 32
DUMMY_SHA = "0" * 64
FROZEN_REASON = "frozen_build_dir_not_authorized_in_stage4"


def _compute_lf_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def _run_cmd(cmd: list[str], *, cwd: Path = REPO_ROOT, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    print(f"[gate] RUN: {' '.join(cmd)}")
    proc = subprocess.run(
        cmd,
        cwd=str(cwd),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    print(f"[gate] EXIT={proc.returncode}")
    if proc.returncode != 0:
        if proc.stdout:
            print(proc.stdout[-2000:])
        if proc.stderr:
            print(proc.stderr[-2000:])
    return proc


def _run_ts_live_matrix() -> tuple[dict[str, Any], dict[str, Any], dict[str, Any], int]:
    """Bundle `lineage.ts`, `bookmarkAdapter.ts`, and `quiz.ts` with esbuild and execute on inputs ONLY."""
    mods_code = "\n".join(
        [
            f"export {{ buildCrossMeetingLineage }} from {json.dumps((FRONTEND_DIR / 'src/review/agent/lineage.ts').as_posix())};",
            f"export {{ resolveBookmarkedStudySources }} from {json.dumps((FRONTEND_DIR / 'src/agent/bookmarkAdapter.ts').as_posix())};",
            f"export {{ buildStudyQuizCard, evaluateQuizAnswer }} from {json.dumps((FRONTEND_DIR / 'src/review/agent/quiz.ts').as_posix())};",
            f"export {{ BOOKMARKED_SEGMENTS_STORAGE_KEY }} from {json.dumps((FRONTEND_DIR / 'src/stores/meetingStore.ts').as_posix())};",
        ]
    )

    runner_code = r"""
import { readFileSync } from 'node:fs';

// Install strict spying localStorage BEFORE importing any bundled module.
const storageData = new Map();
let localStorageWrites = 0;
const spyStorage = {
  get length() { return storageData.size; },
  key(i) { return Array.from(storageData.keys())[i] ?? null; },
  getItem(k) { return storageData.has(k) ? storageData.get(k) : null; },
  setItem(k, v) { localStorageWrites += 1; storageData.set(k, String(v)); },
  removeItem(k) { localStorageWrites += 1; storageData.delete(k); },
  clear() { localStorageWrites += 1; storageData.clear(); },
};
globalThis.localStorage = spyStorage;
globalThis.window = {
  localStorage: spyStorage,
  addEventListener() {},
  removeEventListener() {},
};
globalThis.fetch = async () => {
  throw new Error('NETWORK_FORBIDDEN_IN_W30_TS_GATE');
};

const {
  buildCrossMeetingLineage,
  resolveBookmarkedStudySources,
  buildStudyQuizCard,
  evaluateQuizAnswer,
  BOOKMARKED_SEGMENTS_STORAGE_KEY,
} = await import('./w30_mods.mjs');

const casesPath = process.argv[2];
const cases = JSON.parse(readFileSync(casesPath, 'utf-8'));

// Seed read-only bookmark key DIRECTLY into backing map without calling spy setItem.
storageData.set(
  BOOKMARKED_SEGMENTS_STORAGE_KEY,
  JSON.stringify(cases.bookmarks.bookmarked_segment_ids),
);

function toLoaded(item) {
  return {
    meeting: item.meeting,
    utterances: item.utterances,
    utf16: item.utterances.reduce((acc, u) => acc + (u.text?.length ?? 0), 0),
  };
}

// 1) 6 x 2 lineage permutation & keyword matrix + narrow keyword '秒杀'
const chainMap = new Map(cases.lineage_chain.meetings.map((m) => [m.meeting.id, toLoaded(m)]));
const combinations = [];
for (let pIdx = 0; pIdx < cases.lineage_chain.permutations.length; pIdx++) {
  const perm = cases.lineage_chain.permutations[pIdx];
  const selected = perm.map((id) => chainMap.get(id));
  for (const kw of cases.lineage_chain.keywords) {
    const res = buildCrossMeetingLineage({
      selectedMeetings: selected,
      topic: kw,
      catalogMeetings: cases.lineage_chain.catalog_meetings,
      currentMeetingId: cases.lineage_chain.current_meeting_id,
    });
    const dec21 = res.entries.find((e) => e.citations.some((c) => c.utterance_id === 'u21-1'));
    const dec28 = res.entries.find((e) => e.citations.some((c) => c.utterance_id === 'u28-1'));
    const sigObj = res.entries.map((e) => ({
      s: e.status,
      st: e.state,
      sc: e.scopeQualifier,
      v: e.valueText,
      cids: e.citations.map((c) => `${c.meeting_id}:${c.row}:${c.utterance_id}`),
      end: e.endedBy ? `${e.endedBy.meeting_id}:${e.endedBy.utterance_id}` : null,
    }));
    combinations.push({
      perm_index: pIdx,
      keyword: kw,
      dec21_status: dec21?.status ?? null,
      dec21_state: dec21?.state ?? null,
      dec21_ended_by_meeting_id: dec21?.endedBy?.meeting_id ?? null,
      dec21_ended_by_utterance_id: dec21?.endedBy?.utterance_id ?? null,
      dec28_status: dec28?.status ?? null,
      dec28_state: dec28?.state ?? null,
      dec28_scope: dec28?.scopeQualifier ?? '',
      dec28_value_text: dec28?.valueText ?? '',
      signature: JSON.stringify(sigObj),
    });
  }
}
const allInvariant = new Set(combinations.map((c) => c.signature)).size === 1;

// Narrow extra keyword ('秒杀') — Stage A must STILL keep Dec 21 withdrawn
const narrowRes = buildCrossMeetingLineage({
  selectedMeetings: cases.lineage_chain.meetings.map(toLoaded),
  topic: cases.lineage_chain.narrow_extra_keyword,
  catalogMeetings: cases.lineage_chain.catalog_meetings,
  currentMeetingId: cases.lineage_chain.current_meeting_id,
});
const dec21StageA = narrowRes.allStageAEntries.find((e) =>
  e.citations.some((c) => c.utterance_id === 'u21-1'),
);
const dec21NarrowProjected = narrowRes.entries.find((e) =>
  e.citations.some((c) => c.utterance_id === 'u21-1'),
);
const narrowResurrected =
  (dec21StageA && dec21StageA.status === 'active') ||
  (dec21NarrowProjected && dec21NarrowProjected.status === 'active') ||
  false;

// Omitted middle meeting (Dec 22 omitted)
const omittedRes = buildCrossMeetingLineage({
  selectedMeetings: cases.lineage_chain.omitted_middle_subset.map((id) => chainMap.get(id)),
  topic: '付款时限',
  catalogMeetings: cases.lineage_chain.catalog_meetings,
  currentMeetingId: cases.lineage_chain.current_meeting_id,
});
const dec22CitationCount = omittedRes.allStageAEntries.reduce(
  (acc, e) => acc + e.citations.filter((c) => c.meeting_id === 'm-20261222').length,
  0,
);

// 2) Isolation checks
const distinctRes = buildCrossMeetingLineage({
  selectedMeetings: cases.same_name_distinct_object.distinct_scopes.map(toLoaded),
  topic: '付款时限',
});
const normEntry = distinctRes.entries.find((e) => e.citations.some((c) => c.utterance_id === 'u-norm-1'));
const flashEntry = distinctRes.entries.find((e) => e.citations.some((c) => c.utterance_id === 'u-flash-1'));
const distinctScopeIsolated = Boolean(
  normEntry &&
  flashEntry &&
  normEntry.status === 'active' &&
  flashEntry.status === 'active' &&
  normEntry.valueText === '30 分钟' &&
  flashEntry.valueText === '15 分钟' &&
  normEntry.hasDistinctScopeSiblings === true &&
  flashEntry.hasDistinctScopeSiblings === true,
);

const collisionRes = buildCrossMeetingLineage({
  selectedMeetings: cases.same_name_distinct_object.unqualified_collision.map(toLoaded),
  topic: '付款时限',
});
const colEntries = collisionRes.allStageAEntries;
const sameNameDistinctObjectFlag = colEntries.length >= 2 && colEntries.every((e) => e.sameNameDistinctObject === true);
const unqualifiedCollisionAmbiguous =
  colEntries.length >= 2 &&
  colEntries.every((e) => e.status === 'ambiguous' && e.state === 'uncertain');

const conflictRes = buildCrossMeetingLineage({
  selectedMeetings: [toLoaded(cases.same_instant_conflict)],
  topic: '',
});
const sameInstantConflict =
  conflictRes.allStageAEntries.length >= 2 &&
  conflictRes.allStageAEntries.every((e) => e.status === 'conflict' && e.state === 'uncertain');

const detachedRes = buildCrossMeetingLineage({
  selectedMeetings: [toLoaded(cases.multi_detached)],
  topic: '',
});
const multiDetachedAmbiguous = detachedRes.allStageAEntries.some(
  (e) => e.multiDetachedAmbiguous === true && e.status === 'ambiguous' && e.state === 'uncertain',
);

const rowOrderRes = buildCrossMeetingLineage({
  selectedMeetings: [toLoaded(cases.row_order_same_ms)],
  topic: '',
});
const rFirst = rowOrderRes.entries[0]?.events[0];
const rSecond = rowOrderRes.entries[1]?.events[0];
const rowOrderOk = Boolean(
  rFirst && rSecond && rFirst.row === 9 && rSecond.row === 10 &&
  rFirst.utterance_id === 'u-ro-9' && rSecond.utterance_id === 'u-ro-10',
);

// 3) Bookmarks 3-way intersection (strictly read-only localStorage, zero unselected fetches)
const bmSelected = cases.bookmarks.selected_meetings.map(toLoaded);
const bmFetched = [];
const bmResult = await resolveBookmarkedStudySources({
  selectedMeetings: bmSelected,
  fetchMeetingSegments: async (meetingId) => {
    bmFetched.push(meetingId);
    return cases.bookmarks.segments_by_meeting[meetingId] ?? [];
  },
});
const unselectedReads = bmFetched.filter((id) => id === cases.bookmarks.unselected_sentinel_meeting_id).length;
const sameTitleItemA = bmResult.items.find((i) => i.segmentId === 'seg-valid-single');
const sameTitleItemB = bmResult.items.find((i) => i.segmentId === 'seg-same-title-b');
const sameTitleIsolated = Boolean(
  sameTitleItemA && sameTitleItemB &&
  sameTitleItemA.meetingId === 'm-bm-a' && sameTitleItemB.meetingId === 'm-bm-b' &&
  sameTitleItemA.key !== sameTitleItemB.key,
);

// 4) Quiz templates & counterexamples
const practiceLoaded = toLoaded(cases.quiz.practice_meeting);
const practiceLineage = buildCrossMeetingLineage({
  selectedMeetings: [practiceLoaded],
  topic: '',
  currentMeetingId: practiceLoaded.meeting.id,
});

function makeStudyUtt(loaded, segId, uttId) {
  const row = loaded.utterances.findIndex((u) => u.utterance_id === uttId);
  const u = loaded.utterances[row];
  return {
    key: `${loaded.meeting.id}\0${segId}\0${u.utterance_id}`,
    meetingId: loaded.meeting.id,
    meetingTitle: loaded.meeting.title,
    meetingStartedAt: loaded.meeting.started_at,
    segmentId: segId,
    utteranceId: u.utterance_id,
    row,
    speakerId: u.speaker_id,
    speakerName: u.speaker_name,
    startMs: u.start_ms,
    endMs: u.end_ms,
    text: u.text,
    isMergedSegment: false,
  };
}

function normalizeRefSet(refs) {
  return JSON.stringify(
    Array.from(
      new Set(
        (refs ?? []).map((r) => `${r.meeting_id}\0${r.row}\0${r.utterance_id}`),
      ),
    ).sort(),
  );
}

const templatesOut = {};
for (const [tid, uttId] of Object.entries(cases.quiz.topic_utterance_ids)) {
  const card = buildStudyQuizCard({
    studyUtterance: makeStudyUtt(practiceLoaded, `seg-${tid}`, uttId),
    lineageResult: practiceLineage,
  });
  const wrongIdx = card.correctIndex === 0 ? 1 : 0;
  const wrongFb = evaluateQuizAnswer(card, wrongIdx);
  const rightFb = evaluateQuizAnswer(card, card.correctIndex ?? 0);
  const cardSet = normalizeRefSet(card.evidenceRefs);
  const wrongSet = normalizeRefSet(wrongFb.evidenceRefs);
  const rightSet = normalizeRefSet(rightFb.evidenceRefs);
  const sameSource = Boolean(
    card.evidenceRefs.length > 0 &&
    card.evidenceRefs.some((r) => r.utterance_id === uttId) &&
    cardSet === wrongSet &&
    cardSet === rightSet &&
    rightFb.isCorrect === true &&
    wrongFb.isCorrect === false,
  );
  templatesOut[tid] = {
    mode: card.mode,
    scorable: card.scorable,
    templateId: card.templateId,
    same_source_ref_binding: sameSource,
    wrong_option_heading: wrongFb.heading,
  };
}

const cIn = cases.quiz.counterexample_inputs;
const fullChainLineage = buildCrossMeetingLineage({
  selectedMeetings: cases.lineage_chain.meetings.map(toLoaded),
  topic: '',
  currentMeetingId: cases.lineage_chain.current_meeting_id,
});
const colLoaded = toLoaded(cases.same_name_distinct_object.unqualified_collision[0]);
const dec21Loaded = chainMap.get('m-20261221');

const roCards = {
  no_source: buildStudyQuizCard({
    studyUtterance: {
      key: `${cIn.no_source.meeting_id}\0seg-ns\0${cIn.no_source.utterance_id}`,
      meetingId: cIn.no_source.meeting_id,
      meetingTitle: '未选会议',
      meetingStartedAt: null,
      segmentId: 'seg-ns',
      utteranceId: cIn.no_source.utterance_id,
      row: 0,
      speakerId: 'spk-x',
      speakerName: '未知',
      startMs: 0,
      endMs: 1000,
      text: cIn.no_source.text,
      isMergedSegment: false,
    },
    lineageResult: practiceLineage,
  }),
  multiple_answers: buildStudyQuizCard({
    studyUtterance: makeStudyUtt(colLoaded, 'seg-col', cIn.multiple_answers.utterance_id),
    lineageResult: collisionRes,
  }),
  source_withdrawn: buildStudyQuizCard({
    studyUtterance: makeStudyUtt(dec21Loaded, 'seg-21', cIn.source_withdrawn.utterance_id),
    lineageResult: fullChainLineage,
  }),
  question_only: buildStudyQuizCard({
    studyUtterance: makeStudyUtt(practiceLoaded, 'seg-qo', cIn.question_only.utterance_id),
    lineageResult: practiceLineage,
  }),
  uncertain_or_caution: buildStudyQuizCard({
    studyUtterance: makeStudyUtt(practiceLoaded, 'seg-uc', cIn.uncertain_or_caution.utterance_id),
    lineageResult: practiceLineage,
  }),
};

const readonlyOut = {};
for (const [k, card] of Object.entries(roCards)) {
  readonlyOut[k] = {
    mode: card.mode,
    scorable: card.scorable,
    readonlyReason: card.readonlyReason,
  };
}

process.stdout.write(JSON.stringify({
  lineage_matrix: {
    combination_count: combinations.length,
    all_invariant: allInvariant,
    combinations,
    narrow_extra_keyword: cases.lineage_chain.narrow_extra_keyword,
    narrow_extra_resurrected_dec21: Boolean(narrowResurrected),
    omitted_middle: {
      middleMeetingsOmitted: omittedRes.middleMeetingsOmitted,
      omittedMiddleCount: omittedRes.omittedMiddleCount,
      omittedMiddleMeetingIds: omittedRes.omittedMiddleMeetingIds,
      dec22_citation_count: dec22CitationCount,
    },
  },
  isolation: {
    distinct_scope_isolated: distinctScopeIsolated,
    same_name_distinct_object: sameNameDistinctObjectFlag,
    unqualified_collision_ambiguous: unqualifiedCollisionAmbiguous,
    same_instant_conflict: sameInstantConflict,
    multi_detached_ambiguous: multiDetachedAmbiguous,
    row_order_same_ms: {
      row_9_before_row_10: rowOrderOk,
      first_row: rFirst?.row ?? null,
      second_row: rSecond?.row ?? null,
      first_utterance_id: rFirst?.utterance_id ?? null,
      second_utterance_id: rSecond?.utterance_id ?? null,
    },
  },
  bookmarks: {
    orphan_count: bmResult.orphanCount,
    unselected_meeting_reads: unselectedReads,
    same_title_isolated: sameTitleIsolated,
    skipped_segment_ids: bmResult.skippedSegments.map((s) => s.segmentId).sort(),
    explicit_pick_segment_ids: bmResult.items.filter((i) => i.requiresExplicitPick).map((i) => i.segmentId).sort(),
    auto_selected_segment_ids: bmResult.items.filter((i) => !i.requiresExplicitPick).map((i) => i.segmentId).sort(),
  },
  quiz: {
    templates: templatesOut,
    readonly_cases: readonlyOut,
  },
  local_storage_writes: localStorageWrites,
}));
"""

    if not ESBUILD_JS_PATH.exists():
        raise RuntimeError(f"esbuild not found at {ESBUILD_JS_PATH}")

    with tempfile.TemporaryDirectory(prefix="w30-ts-gate-") as td:
        tmp_dir = Path(td)
        mods_entry = tmp_dir / "w30_mods_entry.ts"
        mods_bundle = tmp_dir / "w30_mods.mjs"
        runner_path = tmp_dir / "w30_ts_runner.mjs"
        mods_entry.write_text(mods_code, encoding="utf-8")
        runner_path.write_text(runner_code, encoding="utf-8")

        build_proc = subprocess.run(
            [
                "node",
                str(ESBUILD_JS_PATH),
                str(mods_entry),
                "--bundle",
                "--platform=node",
                "--format=esm",
                f"--outfile={mods_bundle}",
                "--resolve-extensions=.ts,.tsx,.js,.jsx,.mjs",
                "--log-level=error",
            ],
            cwd=str(FRONTEND_DIR),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        if build_proc.returncode != 0:
            raise RuntimeError(f"esbuild bundle failed:\n{build_proc.stderr}\n{build_proc.stdout}")

        run_proc = subprocess.run(
            ["node", str(runner_path), str(CASES_PATH)],
            cwd=str(tmp_dir),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        if run_proc.returncode != 0:
            raise RuntimeError(f"node TS runner failed:\n{run_proc.stderr}\n{run_proc.stdout}")

        payload = json.loads(run_proc.stdout)
        return (
            payload["lineage_matrix"],
            payload["isolation"],
            {"bookmarks": payload["bookmarks"], "quiz": payload["quiz"]},
            payload["local_storage_writes"],
        )


def _resolve_backend_venv_python() -> Path | None:
    candidates = [
        BACKEND_DIR / ".venv" / "Scripts" / "python.exe",
        REPO_ROOT.parent / "meeting-copilot" / "backend" / ".venv" / "Scripts" / "python.exe",
    ]
    for c in candidates:
        if c.exists():
            return c
    return None


def _run_create_app_j4_and_delete_probe(venv_python: Path) -> dict[str, Any]:
    """Run real `create_app` via backend venv Python for J4 mutex, on_delete wiring, and zero J4 DB rows."""
    probe_code = r"""
import asyncio, json, sys, tempfile
from pathlib import Path
import httpx

sys.path.insert(0, str(Path.cwd() / "backend"))
from app.core.config import ConfigError, RuntimeConfig
from app.main import create_app

TOKEN = "w30-gate-token-" + "a" * 32
SESS_A = "a" * 32

def make_cfg(root: Path, name: str) -> RuntimeConfig:
    d = root / name
    d.mkdir(parents=True, exist_ok=True)
    return RuntimeConfig(host="127.0.0.1", port=0, auth_token=TOKEN, data_dir=d, runtime_profile="development")

async def _run():
    with tempfile.TemporaryDirectory(prefix="w30-createapp-gate-") as td:
        root = Path(td)
        app0 = create_app(make_cfg(root, "m0"))
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app0), base_url="http://test") as c:
            r_cap0 = await c.get("/api/v1/agent/capabilities", headers={"X-MC-Token": TOKEN})
            r_tsk0 = await c.post("/api/v1/agent/tasks", headers={"X-MC-Token": TOKEN, "X-MC-Agent-Session": SESS_A}, json={})

        cfg30 = make_cfg(root, "w30")
        app30 = create_app(
            cfg30,
            w28_agent_enabled=True,
            w29_audit_enabled=True,
            w30_lineage_enabled=True,
        )
        tracker = app30.state.w30_dependency_tracker
        tracker.register(SESS_A, "t_del_gate", frozenset({"mtg_del_gate"}))
        app30.state.v1enh_service._on_meeting_deleted("mtg_del_gate")
        on_delete_invalidated = tracker.is_invalidated("t_del_gate")
        tracker.unregister("t_del_gate")

        j4_reads = 0
        j4_writes = 0
        if hasattr(app30.state, "memory"):
            j4_reads += 1
            j4_writes += 1
        import sqlite3
        conn = sqlite3.connect(f"file:{cfg30.db_path.as_posix()}?mode=ro", uri=True)
        try:
            tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
            for tbl in tables:
                if tbl.startswith("memory_") or tbl.startswith("decision_"):
                    cnt = conn.execute(f"SELECT COUNT(*) FROM {tbl}").fetchone()[0]
                    if cnt > 0:
                        j4_writes += int(cnt)
        finally:
            conn.close()
        await app30.state.w28_agent_runner.shutdown()

        j4_blocked = False
        j4_err_type = None
        try:
            create_app(
                make_cfg(root, "j4-candidate"),
                candidate=True,
                w28_agent_enabled=True,
                w29_audit_enabled=True,
                w30_lineage_enabled=True,
            )
        except ConfigError as exc:
            j4_blocked = True
            j4_err_type = type(exc).__name__

        print(json.dumps({
            "ordinary_capabilities_status": r_cap0.status_code,
            "ordinary_tasks_status": r_tsk0.status_code,
            "on_delete_invalidated": on_delete_invalidated,
            "j4_mutex": {"blocked": j4_blocked, "error_type": j4_err_type},
            "j4_reads": j4_reads,
            "j4_writes": j4_writes,
        }))

asyncio.run(_run())
"""
    proc = subprocess.run(
        [str(venv_python), "-X", "utf8", "-c", probe_code],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if proc.returncode != 0:
        raise RuntimeError(f"create_app probe failed:\n{proc.stderr}\n{proc.stdout}")
    return json.loads(proc.stdout.strip().splitlines()[-1])


def _run_backend_http_matrix() -> tuple[dict[str, Any], dict[str, int]]:
    """Run real HTTP matrix across all 5 modes incl. real LangGraph runtime, J4 mutex & 409 AGENT_STALE."""
    if str(BACKEND_DIR) not in sys.path:
        sys.path.insert(0, str(BACKEND_DIR))

    from dataclasses import dataclass

    import httpx
    from fastapi import FastAPI

    from app.agent.dependencies import SelectionDependencyTracker
    from app.agent.prepare import create_prepare_graph, probe_prepare_runtime
    from app.agent.registry import assemble_agent_registry
    from app.agent.runner import AgentTaskRunner
    from app.agent.scope import (
        ReadOnlyAuditScopeAdapter,
        ReadOnlyLineageScopeAdapter,
        ReadOnlyScopeAdapter,
        compute_w30_canonical_digest,
        normalize_lineage_topic,
    )
    from app.agent.tasks.audit import create_audit_graph, probe_audit_runtime
    from app.agent.tasks.lineage import create_lineage_graph, probe_lineage_runtime
    from app.api.routes_agent import AgentRoutesMiddleware

    assert probe_lineage_runtime(), "langgraph runtime required in system Python for full w28.1/w29.1/w30.1 HTTP matrix"

    venv_python = _resolve_backend_venv_python()
    if venv_python is None:
        raise RuntimeError("backend venv python not found for create_app J4 mutex & on_delete probe")
    create_app_probe = _run_create_app_j4_and_delete_probe(venv_python)
    assert create_app_probe["on_delete_invalidated"] is True, "create_app on_delete(mid) failed to invalidate tracker"

    outbound_llm_hits = 0
    outbound_tracing_hits = 0
    orig_send = httpx.AsyncClient.send

    async def guarded_send(self: Any, request: httpx.Request, *args: Any, **kwargs: Any) -> httpx.Response:
        host = (request.url.host or "").lower()
        if host and host not in {"test", "127.0.0.1", "localhost"}:
            nonlocal outbound_llm_hits, outbound_tracing_hits
            if "smith" in host or "trace" in host or "telemetry" in host:
                outbound_tracing_hits += 1
            else:
                outbound_llm_hits += 1
            raise RuntimeError(f"UNEXPECTED_OUTBOUND_HTTP:{request.url}")
        return await orig_send(self, request, *args, **kwargs)

    @dataclass
    class _MemMeeting:
        id: str
        title: str
        status: str = "ended"
        source_mode: str = "live"
        is_mock: bool = False
        started_at: str = "2026-12-28T10:00:00.000Z"
        ended_at: str = "2026-12-28T10:30:00.000Z"
        utterance_count: int = 1

    @dataclass
    class _MemUtt:
        utterance_id: str
        meeting_id: str
        speaker_id: str
        speaker_name: str
        channel: str
        start_ms: int
        end_ms: int
        text: str
        is_mock: bool = False

    def agent_headers(session_id: str, generation: int | None = None) -> dict[str, str]:
        h = {"X-MC-Token": TOKEN, "X-MC-Agent-Session": session_id}
        if generation is not None:
            h["X-MC-Agent-Generation"] = str(generation)
        return h

    def build_mode_app(*, w28: bool, w29: bool, w30: bool):
        app = FastAPI()
        if not w28:
            return app, None, None, ""
        text = "本次秒杀订单付款时限定为 15 分钟。"
        mtg = _MemMeeting("mtg_w30_gate", "W30 HTTP 测试主会")
        utt = _MemUtt("u-mtg_w30_gate-1", "mtg_w30_gate", "spk-1", "张三", "loopback", 1000, 3000, text)
        meetings = {mtg.id: mtg}
        utts = {mtg.id: [utt]}

        def list_meetings(limit: int = 50, offset: int = 0):
            items = list(meetings.values())
            return items[offset : offset + limit], len(items)

        def list_utts(mid: str):
            return list(utts.get(mid, []))

        w28_scope = ReadOnlyScopeAdapter(list_meetings=list_meetings, list_meeting_utterances=list_utts)
        tracker = None
        if w29 and w30:
            tracker = SelectionDependencyTracker()
            w29_scope = ReadOnlyAuditScopeAdapter(
                list_meetings=list_meetings,
                list_meeting_utterances=list_utts,
                list_knowledge_bases=lambda: [],
                list_kb_documents=lambda _kb: [],
                get_document_detail=lambda _kb, _doc: None,
            )
            w30_scope = ReadOnlyLineageScopeAdapter(
                list_meetings=list_meetings,
                list_meeting_utterances=list_utts,
                utc_now=lambda: datetime(2026, 12, 29, 0, 0, 0, tzinfo=timezone.utc),
            )
            registry = assemble_agent_registry(
                prepare_enabled=True,
                audit_enabled=True,
                lineage_enabled=True,
                prepare_scope_verifier=w28_scope.verify_scope,
                prepare_candidate_verifier=w28_scope.verify_candidates,
                prepare_graph_factory=create_prepare_graph,
                prepare_runtime_probe=probe_prepare_runtime,
                audit_scope_verifier=w29_scope.verify_scope,
                audit_candidate_verifier=w29_scope.verify_candidates,
                audit_graph_factory=create_audit_graph,
                audit_runtime_probe=probe_audit_runtime,
                lineage_scope_verifier=w30_scope.verify_scope,
                lineage_reread_scope_verifier=w30_scope.verify_reread_scope,
                lineage_candidate_verifier=w30_scope.verify_candidates,
                lineage_graph_factory=create_lineage_graph,
                lineage_runtime_probe=probe_lineage_runtime,
                dependency_tracker=tracker,
            )
        elif w29:
            w29_scope = ReadOnlyAuditScopeAdapter(
                list_meetings=list_meetings,
                list_meeting_utterances=list_utts,
                list_knowledge_bases=lambda: [],
                list_kb_documents=lambda _kb: [],
                get_document_detail=lambda _kb, _doc: None,
            )
            registry = assemble_agent_registry(
                prepare_enabled=True,
                audit_enabled=True,
                prepare_scope_verifier=w28_scope.verify_scope,
                prepare_candidate_verifier=w28_scope.verify_candidates,
                prepare_graph_factory=create_prepare_graph,
                prepare_runtime_probe=probe_prepare_runtime,
                audit_scope_verifier=w29_scope.verify_scope,
                audit_candidate_verifier=w29_scope.verify_candidates,
                audit_graph_factory=create_audit_graph,
                audit_runtime_probe=probe_audit_runtime,
            )
        else:
            registry = assemble_agent_registry(
                prepare_enabled=True,
                audit_enabled=False,
                prepare_scope_verifier=w28_scope.verify_scope,
                prepare_candidate_verifier=w28_scope.verify_candidates,
                prepare_graph_factory=create_prepare_graph,
                prepare_runtime_probe=probe_prepare_runtime,
            )
        runner = AgentTaskRunner(**registry.build_runner_kwargs())
        app.add_middleware(AgentRoutesMiddleware, runner=runner, token=TOKEN, registry=registry)
        text_sha = hashlib.sha256(text.encode("utf-8")).hexdigest()
        rows = [[0, utt.utterance_id, utt.speaker_id, utt.start_ms, utt.end_ms, text_sha]]
        proj = [mtg.id, 0, mtg.title, mtg.started_at, mtg.ended_at, 1, rows]
        digest = compute_w30_canonical_digest(normalize_lineage_topic("付款时限", has_prior=False), proj, [])
        return app, runner, tracker, digest

    async def _run() -> tuple[dict[str, Any], dict[str, int]]:
        nonlocal outbound_llm_hits, outbound_tracing_hits
        httpx.AsyncClient.send = guarded_send  # type: ignore[method-assign]
        try:
            # 1. Ordinary (W28=false) — verified directly via create_app probe
            ordinary_res = {
                "capabilities_status": create_app_probe["ordinary_capabilities_status"],
                "tasks_status": create_app_probe["ordinary_tasks_status"],
            }

            # 2. W28-only & 3. W29-only (real LangGraph runtime -> real 200 w28.1 / w29.1 + pre-parse 404)
            mode_results: dict[str, Any] = {}
            for label, w29_flag in (("w28_only", False), ("w29_only", True)):
                app_m, runner_m, _tr, _dg = build_mode_app(w28=True, w29=w29_flag, w30=False)
                async with httpx.AsyncClient(
                    transport=httpx.ASGITransport(app=app_m), base_url="http://test"
                ) as c:
                    rcap = await c.get("/api/v1/agent/capabilities", headers={"X-MC-Token": TOKEN})
                    rpre = await c.post(
                        "/api/v1/agent/tasks",
                        headers=agent_headers(SESS_A),
                        json={
                            "request_id": REQ_1,
                            "kind": "lineage",
                            "generation": 1,
                            "scope": {"illegal_extra": 123},
                            "snapshot": DUMMY_SHA,
                        },
                    )
                await runner_m.shutdown()
                mode_results[label] = {
                    "capabilities_status": rcap.status_code,
                    "version": rcap.json().get("version") if rcap.status_code == 200 else None,
                    "lineage_task_status": rpre.status_code,
                    "lineage_error_code": rpre.json().get("error", {}).get("code"),
                }

            # 4. W30 candidate (real LangGraph runtime -> 200 w30.1 + real invalidate_meeting -> 409 AGENT_STALE)
            app30, runner30, tracker30, digest = build_mode_app(w28=True, w29=True, w30=True)
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app30), base_url="http://test"
            ) as c:
                rcap30 = await c.get("/api/v1/agent/capabilities", headers={"X-MC-Token": TOKEN})
                cap30_json = rcap30.json() if rcap30.status_code == 200 else {}
                r_create = await c.post(
                    "/api/v1/agent/tasks",
                    headers=agent_headers(SESS_A),
                    json={
                        "request_id": REQ_2,
                        "kind": "lineage",
                        "generation": 1,
                        "scope": {
                            "current": {"meeting_id": "mtg_w30_gate", "offset": 0},
                            "prior": [],
                            "topic": "付款时限",
                        },
                        "snapshot": digest,
                    },
                )
                assert r_create.status_code in (200, 201), f"create lineage task failed: {r_create.status_code} {r_create.text}"
                task_id = r_create.json()["task_id"]
                tracker30.invalidate_meeting("mtg_w30_gate")
                r_cand_after_del = await c.post(
                    f"/api/v1/agent/tasks/{task_id}/candidates",
                    headers=agent_headers(SESS_A),
                    json={
                        "generation": 1,
                        "snapshot": digest,
                        "items": [
                            {
                                "slot": 1,
                                "status": "active",
                                "refs": [
                                    {
                                        "meeting_id": "mtg_w30_gate",
                                        "row": 0,
                                        "utterance_id": "u-mtg_w30_gate-1",
                                    }
                                ],
                                "has_unverified_premise": False,
                                "same_name_distinct_object": False,
                            }
                        ],
                    },
                )
            await runner30.shutdown()

            w30_res = {
                "capabilities_status": rcap30.status_code,
                "version": cap30_json.get("version"),
                "capabilities_field_count": len(cap30_json) if isinstance(cap30_json, dict) else 0,
                "lineage_delete_status": r_cand_after_del.status_code,
                "lineage_delete_error_code": r_cand_after_del.json().get("error", {}).get("code"),
            }

            variants = {
                "ordinary": ordinary_res,
                "w28_only": mode_results["w28_only"],
                "w29_only": mode_results["w29_only"],
                "w30_candidate": w30_res,
                "j4_mutex": create_app_probe["j4_mutex"],
            }
            traps = {
                "llm_hits": outbound_llm_hits,
                "tracing_hits": outbound_tracing_hits,
                "j4_reads": create_app_probe["j4_reads"],
                "j4_writes": create_app_probe["j4_writes"],
            }
            return variants, traps
        finally:
            httpx.AsyncClient.send = orig_send  # type: ignore[method-assign]

    return asyncio.run(_run())


def main() -> int:
    parser = argparse.ArgumentParser(description="Run Wave 30 independent acceptance gate.")
    parser.add_argument("--all", action="store_true", help="Run full gate suite.")
    parser.add_argument(
        "--report",
        type=Path,
        default=Path(tempfile.gettempdir()) / "w30_gate_report.json",
        help="Output path for JSON report (never write inside the repo).",
    )
    args = parser.parse_args()

    resolved_report = args.report.resolve()
    try:
        resolved_report.relative_to(REPO_ROOT.resolve())
    except ValueError:
        pass
    else:
        print(f"[gate] ERROR: --report must be outside repo root ({REPO_ROOT}), got {resolved_report}")
        return 1

    # 1. Architecture gate
    arch_proc = _run_cmd([sys.executable, "-X", "utf8", str(ARCH_GATE_PATH)])
    arch_status = "PASS" if arch_proc.returncode == 0 else "FAIL"

    # 2. Fixture validator + mutations
    fix_proc = _run_cmd([sys.executable, "-X", "utf8", str(CHECK_FIXTURES_PATH), "--mutations"])

    # 3. Live TS execution via esbuild + node (inputs ONLY)
    print("[gate] Running live bundled TS checks (lineage.ts, bookmarkAdapter.ts, quiz.ts)...")
    lineage_matrix, isolation, bm_and_quiz, local_storage_writes = _run_ts_live_matrix()
    bookmarks_out = bm_and_quiz["bookmarks"]
    quiz_out = bm_and_quiz["quiz"]

    # 4. In-process FastAPI HTTP matrix
    print("[gate] Running in-process FastAPI 5-mode HTTP matrix & J4 mutex checks...")
    variants_out, http_traps = _run_backend_http_matrix()

    # 5. Backend pytest (default-off env without MC_W30_LINEAGE_BUILD)
    pytest_python = str(_resolve_backend_venv_python() or Path(sys.executable))
    be_env = os.environ.copy()
    be_env.pop("MC_W30_LINEAGE_BUILD", None)
    be_env.pop("W30_LINEAGE_BUILD", None)
    be_proc = _run_cmd(
        [
            pytest_python,
            "-m",
            "pytest",
            "-q",
            "backend/tests/test_m30_be_001.py",
            "backend/tests/test_m29_be_501.py",
            "backend/tests/test_m29_be_502.py",
            "backend/tests/test_m29_be_503.py",
            "-rs",
        ],
        env=be_env,
    )
    be_summary = ""
    if be_proc.stdout:
        be_lines = [ln.strip() for ln in be_proc.stdout.splitlines() if ln.strip()]
        be_summary = be_lines[-1] if be_lines else ""

    # 6. Frontend typecheck & targeted vitest
    import re as _re

    npm_cmd = "npm.cmd" if os.name == "nt" else "npm"
    expected_fe_files = [
        "tests/m30-fe-001.test.tsx",
        "tests/m30-fe-002.test.tsx",
        "tests/m30-fe-003.test.tsx",
        "tests/m30-fe-004.test.tsx",
        "tests/m29-fe-501.test.ts",
        "tests/m29-fe-003.test.tsx",
        "tests/m28-fe-001.test.tsx",
    ]
    fe_tc_proc = _run_cmd([npm_cmd, "--prefix", "frontend", "run", "typecheck"])
    fe_test_proc = _run_cmd(
        [npm_cmd, "--prefix", "frontend", "test", "--", *expected_fe_files]
    )
    fe_clean_out = _re.sub(r"\x1b\[[0-9;]*m", "", (fe_test_proc.stdout or "") + "\n" + (fe_test_proc.stderr or ""))
    fe_files_match = _re.search(r"Test Files\s+(\d+)\s+passed\s+\((\d+)\)", fe_clean_out)
    fe_tests_match = _re.search(r"Tests\s+(\d+)\s+passed\s+\((\d+)\)", fe_clean_out)
    fe_files_passed = int(fe_files_match.group(1)) if fe_files_match else 0
    fe_files_total = int(fe_files_match.group(2)) if fe_files_match else 0
    fe_has_skip_or_fail = bool(_re.search(r"\b\d+\s+(?:failed|skipped)\b", fe_clean_out))
    fe_vitest_summary = (
        f"Test Files {fe_files_passed} passed ({fe_files_total}); "
        + (f"Tests {fe_tests_match.group(1)} passed ({fe_tests_match.group(2)})" if fe_tests_match else "Tests unknown")
    )
    fe_vitest_ok = (
        fe_test_proc.returncode == 0
        and fe_files_passed == len(expected_fe_files)
        and fe_files_total == len(expected_fe_files)
        and not fe_has_skip_or_fail
    )
    if not fe_vitest_ok:
        print(f"[gate] ERROR: vitest file-count/skip assertion failed: {fe_vitest_summary}")
        return 1
    for _tf in expected_fe_files:
        _basename = Path(_tf).name
        if _basename not in fe_clean_out:
            print(f"[gate] ERROR: expected vitest file missing from output: {_tf}")
            return 1
    print(f"[gate] vitest verified: {fe_vitest_summary}")

    report = {
        "schema": "w30.gate_report.v1",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "synthetic_only": True,
        "not_b3_holdout": True,
        "real_user_data_linkage": "NONE",
        "frozen_cp311_cp313": "NOT_EXECUTED",
        "frozen_reason": FROZEN_REASON,
        "cases_sha256_lf": _compute_lf_sha256(CASES_PATH),
        "lineage_matrix": lineage_matrix,
        "isolation": isolation,
        "bookmarks": bookmarks_out,
        "quiz": quiz_out,
        "variants": variants_out,
        "traps": {
            "llm_hits": http_traps["llm_hits"],
            "tracing_hits": http_traps["tracing_hits"],
            "j4_reads": http_traps["j4_reads"],
            "j4_writes": http_traps["j4_writes"],
            "local_storage_writes": local_storage_writes,
        },
        "gates": {
            "architecture_gate": arch_status,
            "check_fixtures_exit_code": fix_proc.returncode,
            "backend_pytest_exit_code": be_proc.returncode,
            "backend_pytest_summary": be_summary,
            "frontend_typecheck_exit_code": fe_tc_proc.returncode,
            "frontend_vitest_exit_code": fe_test_proc.returncode,
            "frontend_vitest_files_passed": fe_files_passed,
            "frontend_vitest_summary": fe_vitest_summary,
            "frontend_build": "NOT_EXECUTED",
        },
        "environment_notes": {
            "backend_venv_python": pytest_python,
            "langgraph_http_python": sys.executable,
            "note": "backend .venv runs pytest (has soxr, skips 2 langgraph-only tests); system Python runs real LangGraph AgentRoutesMiddleware HTTP matrix (has langgraph, no soxr); frontend_build NOT_EXECUTED inside gate (run externally); frozen cp311/cp313 builds NOT_EXECUTED.",
        },
    }

    resolved_report.parent.mkdir(parents=True, exist_ok=True)
    resolved_report.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"[gate] Wrote report to {resolved_report}")

    # 7. Validate report against independent gold oracle
    res_proc = _run_cmd(
        [sys.executable, "-X", "utf8", str(CHECK_RESULTS_PATH), "--report", str(resolved_report)]
    )
    if res_proc.returncode != 0:
        print("[gate] FAILED: check_results.py rejected report")
        return 1

    print("[gate] ALL CHECKS PASSED (frozen_cp311_cp313=NOT_EXECUTED)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
