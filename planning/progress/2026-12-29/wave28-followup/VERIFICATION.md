# Wave 28 Follow-up Hardening Verification (`M2` / `M4` / `M5` / `W28-10-06`)

- **Date**: 2026-12-29
- **Branch**: `fix/wave28-followup-hardening` (based on `origin/develop@3a2a16f4d29431b3d3f13f476cd9de6cf574c293`)
- **Schema / Default Flags**: Zero Schema migration (`SCHEMA_VERSION = 8`), `W28_AGENT_BUILD=false`, `W28_WATCH_RELAY_BUILD=false` (`fail-closed`).

## 1. Scope of Changes

| Item | Files | Summary |
|---|---|---|
| `M2` | `frontend/tests/m28-prepare-flow.test.tsx`, `frontend/src/agent/PrepareFlow.tsx` | Added 8 dedicated component tests covering `L1` abort, opaque-only `submitAgentCandidates`, sorted `selected_slots` resume, `M1` manual-draft priority, edit detach, `PrepareSourceError`/`409 AGENT_STALE` cleanup preserving typed drafts, `H1` generation/unmount race guard, 0-topic/manual-only start, and slot-mismatch reject. Fixed 1-line real bug caught by the new test: `PrepareFlow.tsx` now excludes `is_mock === true` meetings from the selectable history list to match `prepareSources.ts`. |
| `M4` | `backend/meeting_copilot_backend.spec`, `e2e/w28_prepare.py`, `backend/tests/test_m28_spec_missing_dep.py` | Added `_is_checkpoint_memory_path()` and filtered `langgraph/checkpoint/memory` entries out of `lg_datas`, `lg_bins`, and `lg_hidden` when `omit_checkpoint_memory=True`. Removed temp-copy manual deletion workaround in `e2e/w28_prepare.py` and directly asserted `_internal/langgraph/checkpoint/memory` is absent in the `missing_dep` artifact. Added 3 AST-based unit tests runnable without PyInstaller. |
| `M5` / `W28-10-06` | `frontend/electron/w28WatchPreload.ts`, `frontend/desktop.build.mjs`, `e2e/w28_watch_electron_main.cjs`, `e2e/w28_watch_windows.cjs` | Added opt-in `w28WatchPreload.ts` bundled only when `W28_WATCH_RELAY_BUILD=true` (mutually exclusive with `J4_BUILD_ENABLED=true`, strictly `require('electron')` only, all 6 `w28:watch-*` channels, zero J4 references). Default builds scrub any leftover `w28WatchPreload.js(.map)`. Added real 3-window sandboxed Electron E2E (`--electron-e2e`) verifying unauthorized third-window rejection, bind/join, directed snapshot delivery, open_topic intent routing, clear invalidation, and floating close detach, with ordinary build restored in `finally`. |

## 2. Exact Verification Commands & Results

| Command | Result |
|---|---|
| `python -X utf8 tools/check-architecture.py --root F:/chongwu-projects/meeting-copilot-w28-followup` | **PASS** — 5 checked rules, 0 skipped, 0 violations |
| `pytest backend/tests/test_m28_spec_missing_dep.py backend/tests/test_m28_be_001.py -v` | **PASS** — 7 passed, 2 skipped (LangGraph optional not installed in main `.venv`) |
| `pytest backend/tests -q` | **PASS** — `1698 passed, 4 skipped, 1 warning in 328.03s` (exit 0) |
| `npm --prefix frontend run typecheck` | **PASS** (exit 0) |
| `npm --prefix frontend test -- tests/m28-prepare-flow.test.tsx tests/m28-fe-001.test.tsx tests/m28-fe-004.test.tsx tests/m28-watch-relay.test.ts` | **PASS** — 4 files, 25/25 passed |
| `npm --prefix frontend run build` | **PASS** (exit 0) |
| `node e2e/w28_watch_windows.cjs --electron-e2e` | **PASS** — `case=W28-10-06, bundles_checked=4` (real 3-window sandboxed Electron IPC + ordinary restore) |
| `node e2e/w28_watch_windows.cjs` | **PASS** — `channels=6/6, bundles_checked=4, candidate_preload_absent=true` |
| `npm --prefix frontend test` (full parallel run) | 100/102 files (`1204 passed, 3 skipped`); 2 parallel CPU-contention timeouts (`releaseReview.test.tsx` `beforeAll` 10s, `wave27HistoryReview.test.tsx` 5s) |
| `npm --prefix frontend test -- tests/releaseReview.test.tsx tests/wave27HistoryReview.test.tsx` (standalone) | **PASS** — 2/2 files, 12/12 passed (exit 0) |

## 3. Honest Boundaries (Mock vs Real)

- **Verified Real**: `W28-10-06` real 3-window sandboxed Electron multi-process IPC using compiled `watchRelay.js` and opt-in `w28WatchPreload.js`, plus ordinary build restoration check.
- **Verified Unit / Synthetic**: `M2` `PrepareFlow.tsx` component tests (mock API + real `watchStore`/`prepareSources`/`briefAdapter`), `M4` spec filter AST unit tests.
- **NOT_EXECUTED in this PR**: Full dual-ABI (`cp311`/`cp313`) PyInstaller refreeze confirming `missing_dep` artifact directory layout, real WASAPI/ASR audio capture, real cloud LLM/Embedding API keys, real user SQLite databases, and `main` release packaging.
