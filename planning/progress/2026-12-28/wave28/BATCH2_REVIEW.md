# Wave 28 Batch II Independent Review (`BATCH2_REVIEW.md`)

- **Scope**: `M28-BE-002`, `M28-BE-003`, `M28-FE-001` (`W28-05-01 ~ W28-07-04`)
- **Worktree / Branch**: `F:/chongwu-projects/meeting-copilot-w28-b2` (`feat/wave28-batch2`)
- **Base / Commits**: `develop@abc486e` → `5733620`, `0fb46b2`, `696599b` (plus `7c98425` timeout adjustment in `frontend/tests/m28-fe-001.test.tsx`)
- **Verdict**: **`APPROVE_WITH_NOTES`**
- **Findings**: **0 Blocker / 1 High / 3 Medium / 6 Low**

> Batch II is cleanly isolated, strictly within whitelist, and fails closed across all default/production/J4 paths. **However, `H-01` must be fixed before Batch IV candidate re-freeze (`M28-INT-001`)** because `create_app()` currently imports `is_w28_agent_build` from `app.agent.registry` (hardcoded `return False`) instead of `app.agent` (which reads the PYZ-baked `_w28_build_flags.W28_AGENT_BUILD` module from Batch I).

---

## 1. Whitelist & File-by-File Audit

### Whitelist Check (`git diff --name-status abc486e..HEAD`)
- **Total changed files**: **23** (`20` code/test/config files + `3` progress verification reports)
- **Working tree**: Clean (`git status --short` returned empty)
- **Batch I files untouched**: `backend/meeting_copilot_backend.spec`, `backend/app/agent/__init__.py`, `backend/app/agent/runtime.py`, `backend/app/agent/probe.py`, `backend/locks/*`, `backend/pyproject.toml`, `scripts/*`, `e2e/fixtures/w28/*`, `tools/eval/w28/*`, `planning/ccr/CCR-035/*`
- **Batch III/IV files untouched**: zero files from `M28-FE-002 ~ M28-QA-002` created or modified (`frontend/src/App.tsx` also untouched).
- **Per-commit boundary**: Every commit strictly stayed within its own card's whitelist:
  - `5733620` (`M28-BE-002`): **3 / 3** whitelist files + `planning/progress/2026-12-28/wave28/M28-BE-002/verification.md`
  - `0fb46b2` (`M28-BE-003`): **7 / 7** whitelist files + `planning/progress/2026-12-28/wave28/M28-BE-003/verification.md`
  - `696599b` (`M28-FE-001`): **10 / 11** whitelist files (`frontend/src/App.tsx` intentionally untouched) + `planning/progress/2026-12-28/wave28/M28-FE-001/verification.md`

### Architecture Gate (executed read-only)
- `python -B "F:/chongwu-projects/meeting-copilot-w28-b2/tools/check-architecture.py"` → **PASSED** (`5 checked rule(s), 0 skipped, 0 violations`: `NO_WILDCARD_BIND`, `NO_CROSS_DOMAIN_IMPORT`, `NO_API_DIRECT_SQLITE`, `NO_PROVIDER_IMPORT_API`, `NO_RENDERER_NODE_IMPORT`).

### File-by-File Summary

| File | Commit | Status | Audit Summary |
|---|---|---|---|
| `backend/app/agent/state.py` | `5733620` | A | Exact 11 error codes, fixed short safe messages (`details={}`), constants match `HTTP.md`/`openapi.json`. |
| `backend/app/agent/runner.py` | `5733620` | A | Short-lock discipline respected (zero I/O or awaits while holding `_lock`); 429 never consumes pause ticket; concurrent identical `create_task` awaits `create_done`; failed cleanup retains slot & disables runner (`503`). See `M-01`, `M-02`, `L-01`. |
| `backend/tests/test_m28_be_002.py` | `5733620` | A | 11 tests covering concurrency, ownership, caps, TTL, exact deadlines, sleep overshoot, cancel/stale races, 100 rounds, step cap, cleanup failure, concurrent create, restart isolation. |
| `backend/app/agent/prepare.py` | `0fb46b2` | A | Real async `StateGraph` + pure `interrupt()` + `Command(resume=...)` + per-task `InMemorySaver`; `disable_tracing_env()` called on init/start/resume; state stores only opaque slot indices/status/gen/steps; missing `langgraph` fails closed `503`. |
| `backend/app/agent/registry.py` | `0fb46b2` | A | Exact `CAPABILITIES_PAYLOAD`; only `kind="prepare"` registered; **but** duplicates `is_w28_agent_build()` hardcoded to `False` (see `H-01`). |
| `backend/app/agent/scope.py` | `0fb46b2` | A | Exact canonical JSON + SHA-256 projection; lone-surrogate & safe-int checks; single-page `limit=50` read twice with no cross-page scan; metadata pre-checked before `list_meeting_utterances`; bounded `asyncio.to_thread` timeout. See `M-03`. |
| `backend/app/api/agent_schemas.py` | `0fb46b2` | A | Streaming 65,536-byte cap (`413`), rejects `Content-Encoding`, requires exact `application/json[; charset=utf-8]`, rejects UTF-8 BOM, dup keys, `NaN`/`Infinity`, lone surrogates, extra keys, coercion; rejects non-empty GET/DELETE bodies. |
| `backend/app/api/routes_agent.py` | `0fb46b2` | A | Auth (`X-MC-Token`) runs first; uniform `404` (no `307`/`405`/body read) on unmatched path, wrong method, query string, encoded slash, trailing slash; `Cache-Control: no-store` on every response; `AgentAccessLogFilter` redacts task IDs, invalid paths, and queries. |
| `backend/app/main.py` | `0fb46b2` | M | Mutual exclusivity with J4 `candidate`/`official`; zero eager imports when disabled; `CORSMiddleware` outermost, `AgentRoutesMiddleware` immediately inside; CORS `allow_headers` extended only when `w28_enabled`; Origins/methods unchanged; lifespan calls `w28_runner.shutdown()`. **See `H-01`.** |
| `backend/tests/test_m28_be_003.py` | `0fb46b2` | A | 15 tests (13 passed + 2 skipped in `.venv` without `langgraph`). Covers default isolation, J4 exclusivity, all 7 ops auth/method/slash/zero-reads, 34 wire samples, 8 source vectors, live SQLite mutations, limits, blocking reader timeout, log redaction, real LangGraph lifecycle. See `L-05`. |
| `frontend/vite.config.ts` | `696599b` | M | Locks `__W28_AGENT_BUILD__` to `false` for `production`/`j4`/default and `true` only for `w28`; `__W28_WATCH_RELAY_BUILD__` hardcoded `false`; no env override. |
| `frontend/desktop.build.mjs` | `696599b` | M | Asserts `preload`, `decisionMemoryPreload`, `decisionMemoryDialogPreload`, and `main.js` contain no `w28:watch-` or `W28_AGENT_BUILD=true`. |
| `frontend/src/agent/session.ts` | `696599b` | A | CSPRNG 32-hex session ID in memory only; monotonic generation `1..2_147_483_647` with session rotation on wrap; 30s `AbortController` deadline; `invalidate()`/`resetSession()`. |
| `frontend/src/agent/api.ts` | `696599b` | A | Strict runtime validation for all 7 OpenAPI response schemas; recovery mapping for `401/404/409/410/413/422/429/503/504/0/default/AgentContractError`. See `L-02`. |
| `frontend/src/agent/registry.ts` | `696599b` | A | Dual-gate mutually exclusive with J4 `memoryBuild`; zero HTTP probe when build flag is off; watch relay gated on agent build flag. See `L-03`. |
| `frontend/src/agent/Workspace.tsx` | `696599b` | A | Minimal Batch II shell, zero Batch III imports; focuses heading on mount; `Escape`/close restores focus to trigger; resets session on unmount. See `L-04`. |
| `frontend/src/agent/agent.css` | `696599b` | A | Scoped CSS using theme variables (`--border`, `--surface`, `--ink`, `--ink-secondary`). |
| `frontend/src/review/ReviewWorkspace.tsx` | `696599b` | M | Probes capabilities only when `isW28BuildEnabled()`; entry button shown only when `!result && agentCaps`; closes shell on `selectedId` change. See `L-04`. |
| `frontend/src/services/apiClient.ts` | `696599b` | M | Reuses private `request()` (`X-MC-Token`, `cache: 'no-store'`); adds only named `agentSession`/`agentGeneration` options (no arbitrary header bag); validates hex32/gen locally before send and all 7 response shapes on return; converts `SyntaxError` to `AgentContractError`. |
| `frontend/tests/m28-fe-001.test.tsx` | `696599b` | A | 11 tests covering 4-cell gate matrix, `vite.resolveConfig`, response validators, error mapping, session wrap/abort, `LocalCoreApiClient` headers/no-store/non-JSON, and `Escape` focus restoration. See `L-06`. |
| `planning/progress/2026-12-28/wave28/M28-*/verification.md` | all | A | Consistent with audited code and clearly label Mock vs Real boundaries. |

---

## 2. Acceptance Criteria Matrix (`W28-05-01 ~ W28-07-04`)

> **Legend**: **PASS** = verified in code & test assertions; **PASS (notes)** = verified in code with minor test gap or non-blocking edge case noted. All test run counts below are as recorded in the card `verification.md` files (not re-executed in this read-only audit).

| ID | Task | Status | Evidence (Code / Tests) | Mock vs Real Boundary |
|---|---|---|---|---|
| `W28-05-01` | M28-BE-002 | **PASS** | `runner.py:851-969` (atomic claim, 429 leaves `pause_id` intact), `runner.py:384-388` (cross-session `404`); `test_m28_be_002.py:161-265, 294-358`. | Fake clock + `FakeGraph` double (not real LangGraph). |
| `W28-05-02` | M28-BE-002 | **PASS** | `runner.py:775-822` (stable `pause_id`, decreasing `remaining_ms`, `1..120_000`), `prepare.py:30-37, 117-149` (no candidate text); `test_m28_be_002.py:360-383`. | Fake clock + `FakeGraph`; real LangGraph pure-node checkpoint checked in `test_m28_be_003.py:907-911`. |
| `W28-05-03` | M28-BE-002 | **PASS** | `runner.py:437-526` (dedup key, `create_done.wait()`, diff-params/dup-gen/stale-gen `409`); `test_m28_be_002.py:385-438, 691-778`. | In-memory runner; restart simulated by constructing fresh `AgentTaskRunner`. |
| `W28-05-04` | M28-BE-002 | **PASS** | `runner.py:132-136, 297-304, 797-802, 866-869` (`now_ms >= deadline_ms` inclusive, no auto-renew); `test_m28_be_002.py:440-499`. | Fake monotonic clock (`-1ms / 0ms / +1ms / +50s overshoot`). |
| `W28-05-05` | M28-BE-002 | **PASS (notes)** | `runner.py:270-288` (mutually exclusive terminal transition, `cancel_fence`); `test_m28_be_002.py:501-569`. See `M-01` (unused `inflight_tasks`). | Fake clock + gated `FakeGraph`; restart simulated. |
| `W28-05-06` | M28-BE-002 | **PASS (notes)** | `runner.py:215-268` (cleanup fail keeps slot & sets `_disabled=True` → `503`), `runner.py:459-460` (cap 64), `runner.py:715-720, 995-1000` (`>16` steps → `500`); `test_m28_be_002.py:571-689`. See `M-02`, `L-01`. | Fake clock + `FakeGraph`; `aclose()` failure injected via double. |
| `W28-06-01` | M28-BE-003 | **PASS (notes)** | `routes_agent.py:153-166` (auth first, uniform `404`, `no-store`), `main.py:399-413` (disabled build registers no agent middleware); `test_m28_be_003.py:242-320, 665-725`. **See `H-01` for frozen PYZ activation.** | FastAPI `TestClient` (synthetic config/DB); `H-01` only affects frozen binary when `w28_agent_enabled=None`. |
| `W28-06-02` | M28-BE-003 | **PASS (notes)** | `main.py:398-423` (CORS headers extended only when `w28_enabled`; origins/methods unchanged); `test_m28_be_003.py:257-267, 308-320, 610-616`. Minor test gap: untrusted `Origin` rejection not explicitly asserted (`L-05`). | FastAPI `TestClient`. |
| `W28-06-03` | M28-BE-003 | **PASS (notes)** | `agent_schemas.py:118-303` (64 KiB stream cap, dup keys, BOM, `Content-Encoding`, `NaN`, lone surrogates, GET/DELETE body, zero echo); `test_m28_be_003.py:322-414, 836-845`. See `L-05` (response samples checked with local helper). | FastAPI `TestClient` + contract JSON files. |
| `W28-06-04` | M28-BE-003 | **PASS (notes)** | `prepare.py:61-233`, `routes_agent.py:192-261`; `test_m28_be_003.py:553-663, 848-943`. Minor test gap: selects `[1]` and `[]` (not `[1, 2]`). | Real async LangGraph in `cp311-candidate`/`cp313-candidate`; skipped/503-verified in `.venv`. Synthetic SQLite DB. |
| `W28-06-05` | M28-BE-003 | **PASS (notes)** | `scope.py:114-123, 223-250`; `test_m28_be_003.py:416-423, 945-981`. Minor test gap: wrong `meeting_id` inside utterance row enforced at `scope.py:192` but not HTTP-tested (`L-05`). | Vector JSON + real LangGraph + synthetic SQLite DB. |
| `W28-06-06` | M28-BE-003 | **PASS** | `scope.py:289-328` (double read of same `offset`, no cross-page scan); `test_m28_be_003.py:426-440, 982-1081`. | Synthetic SQLite DB with direct SQL mutations. |
| `W28-06-07` | M28-BE-003 | **PASS** | `scope.py:126-220, 304-305` (6000/6001, 240000/240001 UTF-16, future, `replay`, explicit `is_mock=True`, pre-check before reading utterances); `test_m28_be_003.py:441-480, 1083-1112`. | Synthetic dataclass fixtures (`FakeMeeting`/`FakeUtterance`). |
| `W28-06-08` | M28-BE-003 | **PASS** | `scope.py:278-287` (`wait_for(to_thread(...))` → `504`), `routes_agent.py:48-99, 147-148` (log redaction & safe 500), `main.py:353-354` (lifespan shutdown); `test_m28_be_003.py:483-551, 925-942, 1115-1143`. | Blocking thread double + `caplog` + `AgentAccessLogFilter` unit test. |
| `W28-07-01` | M28-FE-001 | **PASS** | `registry.ts:20-74`, `ReviewWorkspace.tsx:64-77`; `m28-fe-001.test.tsx:49-87, 152-205`. | Mock transport (unit). |
| `W28-07-02` | M28-FE-001 | **PASS (notes)** | `vite.config.ts:4-16`, `desktop.build.mjs:23-38`, `registry.ts:21`; `m28-fe-001.test.tsx:89-112, 209-276`. See `L-02`, `L-06`. | Real `vite.resolveConfig` + `desktop.build.mjs` build check. |
| `W28-07-03` | M28-FE-001 | **PASS (notes)** | `api.ts:369-473`, `apiClient.ts:1300-1516`; `m28-fe-001.test.tsx:114-135, 278-290, 327-347`. Minor test gap: `404` mapping not asserted (`L-06`). | Mock `fetchFn` (no real backend E2E). |
| `W28-07-04` | M28-FE-001 | **PASS (notes)** | `session.ts:82-146`, `Workspace.tsx:42-67`, `ReviewWorkspace.tsx:78-81`; `m28-fe-001.test.tsx:137-148, 294-325, 349-374`. See `L-04`, `L-06`. | Vitest + Testing Library + fake timers. |

---

## 3. Concrete Findings

### High (1)

- **`H-01` — `create_app()` bypasses Batch I's frozen PYZ build flag**
  - **Where**: `backend/app/main.py:183-186` and `backend/app/agent/registry.py:23-30` (vs. `backend/app/agent/__init__.py:19-31` and `backend/meeting_copilot_backend.spec:96-100`).
  - **Issue**: When `w28_agent_enabled is None`, `main.py` imports `is_w28_agent_build` from `app.agent.registry`, which unconditionally returns `False`. It ignores `app.agent.is_w28_agent_build()`, which inspects the PYZ-embedded `_w28_build_flags.W28_AGENT_BUILD` module generated by Batch I's PyInstaller spec. It fails closed safely right now, so Batch II unit tests (which pass `w28_agent_enabled=True`) still pass, **but a real frozen candidate binary will silently have zero `/api/v1/agent/*` routes**.
  - **Fix**: In `backend/app/main.py:184`, import `from app.agent import is_w28_agent_build` (and delegate or remove the duplicate stub in `backend/app/agent/registry.py`). Must be fixed before Batch IV re-freeze (`M28-INT-001`).

### Medium (3)

- **`M-01` — Unused `inflight_tasks`; cancellation/cleanup can race with in-flight `scope_verifier` or `graph.ainvoke()`**
  - **Where**: `backend/app/agent/runner.py:105, 530-555, 701-702, 978-982, 1052-1061`.
  - **Issue**: `_TaskRecord.inflight_tasks` is declared but never populated or cancelled. If `cancel_task()` / `release_task()` runs while `create_task`'s `scope_verifier` is running, `rec.graph` is `None` so `_run_cleanup_sync` immediately frees `active_slot_kind = None` before the verifier exits. If it runs while `graph.start()` or `graph.resume()` is awaiting `ainvoke()`, `graph.aclose()` (`adelete_thread`) executes concurrently with the in-flight `ainvoke()`. Per-task `InMemorySaver` and `cancel_fence` prevent cross-task corruption and result exposure, so this does not break isolation, but slot accounting and thread deletion timing are imprecise.
  - **Fix**: Either track and cancel/await in-flight coroutine tasks on cancel/release (or defer clearing `active_slot_kind` until the in-flight coroutine exits its `finally` block).

- **`M-02` — `resume_task` Phase 3 does not re-check `self._disabled`**
  - **Where**: `backend/app/agent/runner.py:926-965`.
  - **Issue**: After Phase 2's unlocked `scope_verifier` returns, Phase 3 checks `cancel_fence`, `TERMINAL_STATES`, `wait_deadline_ms`, and `sess_running`, but does not re-call `self._check_enabled()`. If another task fails cleanup and sets `self._disabled = True` during Phase 2, `resume_task` can still claim the ticket and call `graph.resume()`.
  - **Fix**: Add `if self._disabled or self._shutting_down: claim_err = AgentError(503, AgentErrorCode.AGENT_UNAVAILABLE)` in Phase 3 (leaving the ticket unconsumed / cleaned up cleanly).

- **`M-03` — Broad `except Exception` in `ReadOnlyScopeAdapter` maps unexpected utterance read errors to `409 AGENT_STALE`**
  - **Where**: `backend/app/agent/scope.py:308-316`.
  - **Issue**: Unexpected DB/runtime exceptions from `list_meeting_utterances()` (e.g., `sqlite3.OperationalError`, `RuntimeError`) are converted to `409 AGENT_STALE`, masking real backend failures as "data changed" (unlike `list_meetings()` at lines 299/319, which propagate as `500 INTERNAL_ERROR`).
  - **Fix**: Catch only the expected missing-meeting error (`AppError` with `status_code == 404` / `MEETING_NOT_FOUND`) and map that to `409 AGENT_STALE`; let unexpected exceptions propagate as `500 INTERNAL_ERROR` (sanitized by `AgentRoutesMiddleware`).

### Low (6)

- **`L-01` — Unbounded `_session_max_gen` dict & `AGENT_TOO_LARGE` handling in `resume_task` Phase 2**:
  `runner.py:459-500, 1112-1115`: `_session_max_gen` is cleared only on `shutdown()`, never pruned when sessions have zero retained tasks. `runner.py:905-919`: if `scope_verifier` raises `413 AGENT_TOO_LARGE` during resume, the task stays in `WAITING_INPUT` rather than transitioning to `STALE`.
- **`L-02` — String coercion in `validateStatus` / `validateTerminal`**:
  `frontend/src/agent/api.ts:276, 330`: `TERMINAL_STATES.has(String(raw.state))` coerces non-strings; prefer `typeof raw.state === 'string' && TERMINAL_STATES.has(raw.state)`.
- **`L-03` — `probeAgentCapabilities` collapses all rejections to `reason: 'mismatch'`**:
  `frontend/src/agent/registry.ts:71-73`: 404/503/network/abort errors return `'mismatch'` instead of `'unavailable'`. Still fail-closed (`available: false`).
- **`L-04` — Global `Escape` listener & `agentOpen` state across `start()`/`clear()`**:
  `frontend/src/agent/Workspace.tsx:50-61`: `window` `keydown` closes the shell even if an overlay modal is open. `frontend/src/review/ReviewWorkspace.tsx:109-123`: `start()` hides `<AgentPrepareWorkspace>` when `result` is set without resetting `agentOpen = false`, so clearing results can reopen it unexpectedly.
- **`L-05` — Backend test gaps (`backend/tests/test_m28_be_003.py`)**:
  - `test_w28_06_03_all_34_wire_examples_exact_match` (`lines 727-845`) checks response schemas with a local helper `_validate_wire_sample()` rather than `state.py` `.to_dict()` / `.to_payload()` outputs.
  - `test_w28_06_02` does not assert that untrusted `Origin` headers receive no `Access-Control-Allow-Origin` (verified safe by code inspection of `main.py:415-422`).
  - `test_w28_06_04` tests selecting `[1]` and `[]` (not `[1, 2]`).
  - `test_w28_06_05` does not HTTP-test wrong `meeting_id` inside an utterance row (unit-guarded at `scope.py:192`).
- **`L-06` — Frontend test gaps (`frontend/tests/m28-fe-001.test.tsx`)**:
  - `classifyAgentError` assertions (`lines 278-290`) omit explicit `404` (`'not_found'`) check (`api.ts:387-393` verified by inspection).
  - `memoryBuild === true` forcing `isW28BuildEnabled(true) === false` and `VITE_W28_AGENT_BUILD=true` env override are not directly asserted.
  - `<ReviewWorkspace>` closing `<AgentPrepareWorkspace>` on `selectedId` change is not covered by a mounted component test.

---

## 4. What Was NOT Verified

- **Test/build re-execution**: This was a strict read-only audit. Aside from running `python -B tools/check-architecture.py`, `pytest`, `vitest`, `tsc`, and `npm run build` were **not** re-run; pass counts are taken from the three card `verification.md` files and cross-checked statically against the test source code.
- **Real user SQLite database / real meetings**: All scope/DB verification uses synthetic SQLite fixtures or dataclass doubles.
- **Real Electron GUI runtime & live backend E2E**: Frontend tests use mocked `fetchFn` and Testing Library; no Electron window, preload sandbox runtime, or live Chromium CORS round-trip was executed.
- **Batch II packaging / PyInstaller re-freeze**: Deferred to Batch IV (`M28-INT-001`); note that `H-01` must be resolved before that re-freeze.
- **Batch III/IV capabilities**: Watch worker, topic extraction, floating overlay relay, and wrap-up dialog are out of scope and absent from this diff.

---

## 5. Post-Review Resolution Addendum

- **Fix Commit**: `4774343` (`fix(w28): resolve Batch II review findings H-01, M-02, M-03, L-02`)
- **Resolved Findings**:
  - **`H-01` (RESOLVED)**: `backend/app/main.py` now imports `is_w28_agent_build` from `app.agent` (reading frozen PYZ `_w28_build_flags.W28_AGENT_BUILD`). `backend/app/agent/registry.py` delegates directly to `app.agent.is_w28_agent_build()`. Covered by `test_h01_create_app_follows_pkg_is_w28_agent_build`.
  - **`M-02` (RESOLVED)**: `AgentTaskRunner.resume_task` Phase 3 now checks `self._disabled or self._shutting_down` first and returns `503 AGENT_UNAVAILABLE` without calling `graph.resume`. Covered by `test_m28_be_002_resume_phase3_rechecks_disabled`.
  - **`M-03` (RESOLVED)**: `ReadOnlyScopeAdapter.read_and_verify` now maps only missing-meeting errors (`status_code == 404`) from `list_meeting_utterances` to `409 AGENT_STALE`; unexpected DB/runtime exceptions propagate to sanitized `500 INTERNAL_ERROR`. Covered by `test_m03_unexpected_utterance_read_error_returns_500_without_leak`.
  - **`L-02` (RESOLVED)**: `validateStatus` and `validateTerminal` in `frontend/src/agent/api.ts` now check `typeof raw.state === 'string' && TERMINAL_STATES.has(raw.state)` (zero non-string coercion).
- **Remaining Open Notes (deferred as non-blocking follow-ups)**: `M-01` (track/await in-flight tasks on cancel/release), `L-01`, `L-03`, `L-04`, `L-05`, `L-06`.
- **Post-Fix Re-Verification Results**:
  - `python -X utf8 tools/check-architecture.py`: **5/5 PASS, 0 skipped, 0 violations** (`rc=0`)
  - `cp311-candidate`: `pytest -q backend/tests/test_m28_be_001.py backend/tests/test_m28_be_002.py backend/tests/test_m28_be_003.py` → **`35 passed in 17.97s` (`0 skipped`, `rc=0`)**
  - `cp313-candidate`: `pytest -q backend/tests/test_m28_be_001.py backend/tests/test_m28_be_002.py backend/tests/test_m28_be_003.py` → **`35 passed in 11.36s` (`0 skipped`, `rc=0`)**
  - main `.venv`: `pytest -q backend/tests/test_m28_be_002.py backend/tests/test_m28_be_003.py` → **`27 passed, 2 skipped in 2.00s` (`rc=0`)**
  - `npm --prefix frontend test -- tests/m28-fe-001.test.tsx`: **`11 passed (11)` (`rc=0`)**
  - `npm --prefix frontend run typecheck`: **`rc=0`**
  - `npm --prefix frontend run build` (renderer + Electron + `desktop.build.mjs`): **`rc=0`**
