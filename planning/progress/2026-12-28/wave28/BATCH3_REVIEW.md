# Independent Review Report — Wave 28 Batch III (`a9ab0e0..ba68ab5`)

- **Worktree**: `F:/chongwu-projects/meeting-copilot-w28-b3` (`feat/wave28-batch3`)
- **Commits audited**: `b1f2bab` (M28-FE-002), `19fe520` (M28-FE-003), `3a31e3c` (M28-FE-004), `e95b0fb` (M28-FE-005), `ba68ab5` (strict TS fixes)
- **Reviewer**: `Independent Batch III Reviewer` (subagent `163289c7-80d3-4741-b750-003b73064187`)
- **Method**: Read-only static audit of git diff, source files, compiled `dist-electron/` artifacts, and test files (tests were NOT re-executed to preserve read-only discipline; reported test counts are from `verification.md`).

---

## Overall Verdict: **`CHANGES_REQUESTED`**

The whitelist discipline, ordinary/J4 bundle isolation, `traceDecisions` backward compatibility, canonical SHA-256 digester, 64-bucket immutable map in `watchReducer.ts`, passive `connectionStore.ts` tap, `TrackingPanel`/`TranscriptPanel` exact UTF-16 highlighting, and `WrapDialog` non-blocking stop-confirm wiring are all cleanly implemented.

However, **3 High-severity defects/gaps** should be resolved before promoting Batch III into Batch IV / candidate builds:
1. `LiveWatchAdapter.revokeSelf()` wipes retained `loopback` entries and permanently desyncs `policyGeneration` on repeat or direct store revokes.
2. `watch.worker.ts` is completely unwired — `LiveWatchAdapter` executes synchronously on the main thread (30s watchdog & 128-item queue cap are unreachable, and Worker isolation/termination on `revokeSelf` is absent despite comments).
3. `main.ts` discards the `WatchRelayHost` returned by `registerWatchRelay()` and never calls `invalidateMain()` / `invalidateFloating()` on window close, hide, navigation, or renderer crash.

---

## Whitelist & Bundle-Isolation Audit Summary

- **Worktree status**: clean (`git status --short` empty).
- **Changed files (`a9ab0e0..ba68ab5`)**: **32 files** = **28 exact whitelist files** (`FILES.csv` lines 39–66) + **4** `planning/progress/2026-12-28/wave28/M28-FE-00{2,3,4,5}/verification.md`.
- **Forbidden modules untouched**: `frontend/src/stores/meetingStore.ts`, `backend/**`, Batch I/II files (`vite.config.ts`, `desktop.build.mjs`, `Workspace.tsx`, `api.ts`, `registry.ts`, `session.ts`), and Batch IV files (`PrepareFlow.tsx`, `e2e/w28_prepare.py`, `e2e/w28_gate.py`) have zero changes.
- **IPC channel literal isolation**: All 6 `w28:watch-*` literals reside exclusively in `frontend/electron/watchRelay.ts`.
- **Compiled `dist-electron/` inspection**:
  - `main.js:64–65, 775–777`: guarded by `typeof W28_WATCH_RELAY_BUILD !== 'undefined' && W28_WATCH_RELAY_BUILD` (runtime `undefined` → never loads `watchRelay.js`). Zero `w28:watch-` literals.
  - `preload.js:112` & `decisionMemoryPreload.js:209`: zero `w28:watch-` literals, zero `watchBridge` injection (dead `typeof W28_WATCH_RELAY_BUILD < "u"` check remains — see Medium #8 / M5).
  - `decisionMemoryDialogPreload.js`: zero matches.
  - `watchRelay.js` exists in `dist-electron/` as a `tsc`-emitted module (unused at runtime unless `W28_WATCH_RELAY_BUILD` is enabled, analogous to `decisionMemoryDesktop.js`).
- **Floating URL parity**: `main.ts:1693–1695` loads `dist/index.html` with `query: { window: 'floating' }`, matching `watchRelay.ts:150` (`${options.distIndexUrl}?window=floating`).

---

## Findings by Severity

### Blocker
None.

### High

#### H1. `LiveWatchAdapter.revokeSelf()` wipes all `loopback` entries and permanently desyncs `policyGeneration` on repeat/direct revoke
- **Files**: `frontend/src/agent/liveAdapter.ts:104–122, 282–286`; wired by `frontend/src/pages/MeetingPage.tsx:1642–1648`
- **Evidence**:
  - `revokeSelf()` calls `useWatchStore.getState().revokeIncludeSelf()` (bumping `active.policyGeneration` `1 → 2` and clearing projections), then sets `this.syncState = null`, then calls `this.applyEvent({ type: 'revoke_self' })`.
  - Because `this.syncState` was nulled, `ensureSessionSynced()` calls `createInitialWatchReducerState(...)`, which starts with **empty `entryBuckets`** (dropping all prior `loopback` utterances, contradicting `watchReducer.ts:529–552` which intentionally retains `loopback` and purges only `mic`) and hard-codes `policyGeneration: 1`.
  - For a first revoke, `reduceWatch` happens to bump `1 → 2` (matching `active.policyGeneration === 2`), silently losing all prior `loopback` evidence.
  - If `revokeIncludeSelf()` is ever invoked directly on `useWatchStore` (without `liveAdapter.revokeSelf()`) or invoked a second time, `active.policyGeneration` becomes `>= 2` while `ensureSessionSynced()` resets `this.syncState` to `policyGeneration: 1` on **every** utterance, causing `applyWorkerProjection` (`watchStore.ts:316`) to silently drop every projection update for the remainder of the meeting.
- **Minimal fix**: In `LiveWatchAdapter.revokeSelf()`, keep `this.syncState` intact before calling `applyEvent({ type: 'revoke_self' })` so `watchReducer` purges `mic` while retaining `loopback` (or, once Worker is wired, terminate the Worker and replay only retained `loopback` entries with the new `policyGeneration`). Sync `policyGeneration` explicitly when initializing reducer/Worker state.

#### H2. `watch.worker.ts` is unwired; `LiveWatchAdapter` runs synchronously on the main thread (watchdog & 128-queue cap unreachable)
- **Files**: `frontend/src/agent/liveAdapter.ts:8–10, 35–38, 124–168, 282–286`; `frontend/src/agent/watch.worker.ts:42–72`
- **Evidence**:
  - Comments in `liveAdapter.ts:8, 10` state that it runs a sequential Worker (with sync fallback) and terminates/recreates the Worker on `revokeIncludeSelf`.
  - In reality, `liveAdapter.ts` never imports or references `watch.worker.ts`, never constructs `new Worker(...)`, never posts messages, and never terminates a Worker; it invokes `reduceWatch(current, event)` synchronously on the main thread.
  - Consequently:
    - The 30s `watchdogTimer` (`liveAdapter.ts:140–144`) is always cleared synchronously in `finally` (`line 166`) and can never fire if computation hangs.
    - `pendingCount` (`lines 129, 138, 165`) is always `0` or `1`, so the `WATCH_MAX_PENDING_QUEUE` (`128`) cap is unreachable.
    - `revokeSelf()` cannot terminate an isolated Worker heap to reclaim `mic` text.
    - `watch.worker.ts` itself ignores `msg.policyGeneration` and does not initialize `policyGeneration` or verify `msg.watchId` staleness.
  - `M28-FE-003/verification.md` does not explicitly disclose that `watch.worker.ts` is unwired.
- **Minimal fix**: Wire a real sequential `Worker` (with `typeof Worker === 'undefined'` sync fallback for jsdom/Node), send `policyGeneration` on `init`, implement `terminate()` + clean recreate on `revokeSelf()`/`stop()`, and keep the watchdog/queue cap governing pending in-flight Worker requests — OR formally declare Worker offloading deferred to Batch IV and update `liveAdapter.ts` comments + `verification.md` honestly.

#### H3. `main.ts` discards `registerWatchRelay()` return value and never invalidates relay state on window lifecycle events
- **Files**: `frontend/electron/main.ts:878–887`; `frontend/electron/watchRelay.ts:178–203`
- **Evidence**:
  - `WatchRelayHost` provides `invalidateMain()` / `invalidateFloating()` (and `RelayWindowLike` declares optional `on?`/`once?` hooks) to revoke bindings/links and notify the opposite window (`cleared` / `detached`).
  - `main.ts:881` calls `watchRelayDesktop.registerWatchRelay(...)` without saving its return value or attaching window listeners (`closed`, `hide`, `did-start-navigation`, `render-process-gone`).
  - In a relay-enabled candidate build, if the floating window closes/hides/crashes/reloads without calling `clear({ link })`, `activeLink` remains alive and main never receives `detached`; if the main window reloads/crashes, `activeBinding`/`activeLink` remain stale until the next `bind()`.
- **Minimal fix**: Store the returned `WatchRelayHost` in `main.ts` and invoke `invalidateMain()` / `invalidateFloating()` on main/floating `closed`, `did-start-navigation`, `render-process-gone`, and floating `hide`.

---

### Medium

#### M1. `createMainWatchPublisher().bind()` unmount race can leave an orphaned binding in Electron main
- **Files**: `frontend/src/agent/watchChannel.ts:42–74`; `frontend/src/pages/MeetingPage.tsx:438–445`
- **Evidence**: If the React effect cleans up before `await bridge.bind(...)` resolves, `clear()` sees `currentBinding === null` and returns early; when `bind()` later resolves, it sets `currentBinding = res.value.binding`, leaving an active binding orphaned in `watchRelay.ts`.
- **Minimal fix**: Track a `disposed` / `bindSeq` guard in `createMainWatchPublisher`; if cleared while `bind()` is in flight, immediately call `bridge.clear({ binding: res.value.binding })` instead of storing it.

#### M2. `handleLocateWatchEvidence` does not verify `ref.rev`/text against reducer snapshot; `TranscriptPanel` omits `channel` match
- **Files**: `frontend/src/pages/MeetingPage.tsx:1380–1412`; `frontend/src/components/meeting/TranscriptPanel.tsx:85–94`
- **Evidence**:
  - `handleLocateWatchEvidence` copies `text: matched.text` straight from `utterances` without verifying `ref.rev` or the text snapshot used when `watchReducer` computed `[from16, to16)`. If `utterances` and `watchReducer` diverge while remaining `>= ref.to16`, the wrong substring of the new text will be highlighted.
  - `TranscriptPanel`'s `renderUtteranceBody` checks `utteranceId === item.utterance_id && text === item.text`, without checking `item.channel`.
- **Minimal fix**: Verify exact source text (or `rev`) from the adapter/ledger when locating, and include `channel` in `watchHighlight` matching in `TranscriptPanel.tsx`.

#### M3. `Prepare.tsx` skips `recheckPrepareSource` when `loadedSource` or `api` is absent despite `hasPrepared === true`
- **File**: `frontend/src/agent/Prepare.tsx:127–132`
- **Evidence**: `if (hasPrepared && loadedSource && api)` silently bypasses freshness re-verification if either prop is missing while still arming `sourceKind: 'prepared'` items.
- **Minimal fix**: Fail closed — when `hasPrepared && (!loadedSource || !api)`, show an error and refuse to arm `prepared` items.

#### M4. `liveAdapter.ts` `handleSpeakerUpdated` lacks session/epoch/sourceMode guards & topic sync is split
- **File**: `frontend/src/agent/liveAdapter.ts:104–122, 249–263`
- **Evidence**: Unlike `handleTranscriptFinal` (`lines 223–227`), `handleSpeakerUpdated` does not check `meeting.activeMeetingId === active.meetingId`, `meeting.meetingEpoch === active.meetingEpoch`, or `meeting.sourceMode === 'live'`. Also `ensureSessionSynced()` does not reconcile `active.topics` if a topic is added via `watchStore` without calling `liveAdapter.addTopic()`.
- **Minimal fix**: Mirror `handleTranscriptFinal`'s session/epoch/sourceMode guards in `handleSpeakerUpdated`, and ensure topic additions cannot silently diverge between store and adapter.

#### M5. Dead `W28_WATCH_RELAY_BUILD` check remains in `dist-electron/preload.js` & `decisionMemoryPreload.js`
- **Files**: `frontend/electron/preload.ts:237–242`; `frontend/desktop.build.mjs:9–16`; `dist-electron/preload.js:112`; `dist-electron/decisionMemoryPreload.js:209`
- **Evidence**: Unlike `J4_BUILD_ENABLED`, `desktop.build.mjs` (out of Batch III scope) does not define `W28_WATCH_RELAY_BUILD: 'false'`, so esbuild leaves the harmless dead runtime check `typeof W28_WATCH_RELAY_BUILD < "u" && ...`. **Zero `w28:watch-` literals and zero `watchBridge` injection confirmed.**
- **Minimal fix**: In Batch IV (when `desktop.build.mjs` is in scope), define `W28_WATCH_RELAY_BUILD: 'false'` for ordinary and J4 preloads and `true` + `inject` only for the dedicated candidate relay preload build.

---

### Low

- **L1 (`watchReducer.ts:374–375`)**: Sorting uses `localeCompare` instead of deterministic UTF-16 code-unit comparison (`a < b ? -1 : a > b ? 1 : 0`).
- **L2 (`watchReducer.ts:503–505`)**: `entryKey` joins with `|`; `JSON.stringify([meetingId, channel, utteranceId])` is delimiter-collision-proof for arbitrary strings (current IDs match `ID_RE`).
- **L3 (`watchReducer.ts:437–455`)**: `isQualifiedAffirmativeReply` is evaluated per-topic independently; if two timeout topics simultaneously hold a `pendingQuestion` within 30s, a single qualified reply could settle both instead of treating it as ambiguous.
- **L4 (`briefAdapter.ts:156`)**: Reads `utteranceRows[ref.row]?.text` (assumes contiguous 0-based `row` indexing) rather than reusing the matched object from `bySourceId.get(sid)`. `SENTINEL_RE` (`line 114`) inspects `item.rawSubject` and `refTexts` (not `speaker_name`), though allowlist templates prevent speaker names from entering `question`.
- **L5 (`watchRelay.ts:303`)**: Validates `question` non-empty trimmed and `length <= 160`, without rejecting control chars / lone surrogates (unlike `validateTopicQuestion`).
- **L6 (`FloatingOverlayView.tsx:598–627`)**: Only renders `open_topic` buttons in `floating-w28-watch-strip`; there is no UI trigger in the floating window yet to send `propose_mark` (though the relay/channel/main-window handler and unit tests cover `propose_mark`).
- **L7 (`MeetingPage.tsx:1380–1412`)**: `handleLocateWatchEvidence` highlights the exact span cleanly but does not scroll the target utterance into view if off-screen.
- **L8 (`e2e/w28_watch_windows.cjs`)**: Static source/bundle check only; does not launch real multi-window Electron processes.

---

## Per-Criterion Status Table (`W28-08-01 ~ W28-11-04`, pre-fix snapshot)

| Criterion | Task | Status | Notes / Evidence |
|---|---|---|---|
| `W28-08-01` | M28-FE-002 | PASS (static/unit) | `decisions.ts` preserves `traceDecisions`; `traceDecisionsStructured` attaches categories; cap-6 in `briefAdapter.ts:194`. |
| `W28-08-02` | M28-FE-002 | PASS (static/unit) | 16 subsets in `m28-fe-002.test.tsx`; typed topics skip history fetch; 0-topic start allowed. |
| `W28-08-03` | M28-FE-002 | PASS_WITH_NOTE | All 8 `source-vectors.json` SHA-256 & UTF-16 counts tested; allowlist, >32 refs, sentinel, raw-eq, ambiguous rejected. Minor M3/L4. |
| `W28-08-04` | M28-FE-002 | PASS (static/unit) | `validateTopicQuestion` & `mergeTopicList` enforce 1..160 UTF-16, control/surrogate rejection, dedup, cap 6. |
| `W28-08-05` | M28-FE-002 | PASS_WITH_NOTE | Edit permanently detaches (`sourceKind: 'typed'`); stale recheck preserves typed drafts; single-use bind. Minor M3 (`!loadedSource`). |
| `W28-09-01` | M28-FE-003 | PASS (static/unit) | Conservative Q/A pairing, explicit retraction, bare `"好"` & future-promise rejection verified in `watchReducer.ts`. |
| `W28-09-02` | M28-FE-003 | PASS_WITH_NOTE | Duplicate final idempotent, `rev` bump on updates/speaker changes, cross-channel ID collision → `coverage_gap`. Minor L1/L3. |
| `W28-09-03` | M28-FE-003 | PASS (static/unit) | `connectionStore` taps only `final` + status + speaker events; `mic` dropped when `includeSelf=false`; mock/non-live rejected. |
| `W28-09-04` | M28-FE-003 | **FAIL (H1)** | Fixed in post-review addendum below. |
| `W28-09-05` | M28-FE-003 | **PARTIAL / FAIL (H2)** | Fixed in post-review addendum below. |
| `W28-09-06` | M28-FE-003 | **PARTIAL (H2)** | Fixed in post-review addendum below. |
| `W28-10-01` | M28-FE-004 | PASS_WITH_NOTE | Bookmark proposal never auto-copies raw text; dedup by `segmentId`/question. Floating UI currently lacks `propose_mark` button (L6). |
| `W28-10-02` | M28-FE-004 | PASS (unit) | `WatchRelayHost` enforces sender/mainFrame/URL/visibility/plain-object/8KiB/64-intent/revision/binding/link checks; minor L5. |
| `W28-10-03` | M28-FE-004 | **PARTIAL (H3, M1)** | Fixed in post-review addendum below. |
| `W28-10-04` | M28-FE-004 | PASS_WITH_NOTE | Fixed M2 in post-review addendum below; L7 scroll-into-view remains optional note. |
| `W28-10-05` | M28-FE-004 | PASS (static/unit) | Full-list counts across 4 filters, light/dark dual badges, disabled relay leaves `watchChannel` inert. |
| `W28-10-06` | M28-FE-004 | UNVERIFIED_REAL | Zero content logs & zero `w28:watch-` literals in ordinary/J4 bundles confirmed; real multi-window Electron E2E NOT executed (`w28_watch_windows.cjs` is static-only). Dead check noted in M5. |
| `W28-11-01` | M28-FE-005 | PASS (static/unit) | Shows only `review`/`unseen`/`incomplete`; Esc restores focus; non-empty draft preserved; empty draft fills without calling `askQuestion`; gate-off hides UI. |
| `W28-11-02` | M28-FE-005 | PASS (static/unit) | Handles no-watch, `workerError`, cautious all-clear copy, `incomplete` separated from `unseen`; never blocks stop. |
| `W28-11-03` | M28-FE-005 | PASS (static/unit) | WrapDialog closes before `setStopConfirmOpen(true)`; existing stop button, modal, `Alt+Shift+R`, `Enter`/`Space`, tray untouched. |
| `W28-11-04` | M28-FE-005 | PASS (static/unit) | Cancel preserves meeting; duplicate confirms emit one `stop`; `stopConfirmOpen` closes `wrapOpen`. |

---

## Post-Review Resolution Addendum (2026-12-28)

All **High (`H1`, `H2`, `H3`)** and in-scope **Medium (`M1`, `M2`, `M3`, `M4`)** findings were fixed strictly within the 28 Batch III whitelist files:

| Finding | Status | Fix Applied |
|---|---|---|
| `H1` | **FIXED** | `watchReducer.ts` accepts optional `includeSelfRevoked` & `policyGeneration` on init and guards repeat `revoke_self`. `liveAdapter.ts` keeps retained `loopback` entries intact on `revokeSelf()` (and reconciles external store revokes), purges `mic` entries only, and keeps `policyGeneration` strictly synchronized. Verified by new regression test in `tests/m28-fe-003.test.tsx`. |
| `H2` | **FIXED** | `watch.worker.ts` initializes `policyGeneration` / `includeSelfRevoked`, verifies `watchId` / `meetingEpoch`, and echoes `requestId`. `liveAdapter.ts` wires real sequential `new Worker(new URL('./watch.worker.ts', import.meta.url), { type: 'module' })` (emitted as `dist/assets/watch.worker-D7Hk56vO.js`, `10.79 kB`), falls back synchronously only when `Worker` is unavailable, terminates & recreates the Worker replaying ONLY `loopback` events on `revokeSelf()`, enforces the 30s watchdog timeout and 128 pending queue cap across async Worker replies. Verified by injectable fake-Worker regression test in `tests/m28-fe-003.test.tsx`. |
| `H3` | **FIXED** | `frontend/electron/main.ts` retains the `WatchRelayHost` returned by `registerWatchRelay()` and invokes `invalidateMain()` on main `closed`/`did-start-navigation`/`render-process-gone` and `invalidateFloating()` on floating `hide`/`closed`/`did-start-navigation`/`render-process-gone`. Ordinary bundles remain clean (`bundles_checked=4`). |
| `M1` | **FIXED** | `frontend/src/agent/watchChannel.ts` adds `disposed`/`bindSeq` guards to `createMainWatchPublisher().bind()` so a binding resolving after `clear()` is immediately released via `bridge.clear({ binding })`. Verified by new regression test in `tests/m28-fe-004.test.tsx`. |
| `M2` | **FIXED** | `frontend/src/components/meeting/TranscriptPanel.tsx` matches optional `channel` in `watchHighlight`; `frontend/src/pages/MeetingPage.tsx` verifies `liveWatchAdapterRef.current.verifyEvidenceRef(ref, matched.text)` (checking exact `rev` & source text snapshot, bumped on speaker updates/renames) and passes `channel: ref.channel`. Verified by new regression test in `tests/m28-fe-004.test.tsx`. |
| `M3` | **FIXED** | `frontend/src/agent/Prepare.tsx` fails closed when `hasPrepared && (!loadedSource || !api)`, displaying an error and refusing to arm `prepared` items. Verified by new regression test in `tests/m28-fe-002.test.tsx`. |
| `M4` | **FIXED** | `frontend/src/agent/liveAdapter.ts` mirrors `handleTranscriptFinal` session/epoch/`sourceMode === 'live'` guards in `handleSpeakerUpdated` and reconciles externally added `active.topics` in `ensureSessionSynced()`. Verified in `tests/m28-fe-003.test.tsx`. |
| `M5` | **DEFERRED (Batch IV)** | Requires `frontend/desktop.build.mjs` (Batch II file, outside Batch III whitelist). Ordinary & J4 bundles already contain zero `w28:watch-` literals and zero `watchBridge` injection. |
| `L1–L8` | **DEFERRED (Non-blocking notes)** | Documented for Batch IV polish (`L1` code-unit sort, `L2` JSON key, `L3` ambiguous multi-timeout affirmative reply, `L4` `bySourceId` reuse, `L5` control-char check in `watchRelay`, `L6` floating `propose_mark` button, `L7` locate scroll-into-view, `L8` live multi-window Electron E2E). |

### Post-Fix Verification Results
- `python -X utf8 tools/check-architecture.py`: **5/5 PASS** (`ARCH_RC=0`, 0 skipped, 0 violations)
- `npm --prefix frontend run typecheck`: **PASS** (`TC_RC=0`)
- Batch III Vitest suite (`m28-fe-002`, `m28-fe-003`, `m28-fe-004`, `m28-fe-005`, `m28-watch-relay`): **5/5 files, 21/21 tests passed** (`2.42s`, `VT_RC=0`)
- `npm --prefix frontend run build`: **PASS** (`BUILD_RC=0`, emitted `dist/assets/watch.worker-D7Hk56vO.js 10.79 kB` + `desktop.build.mjs` passed)
- `node e2e/w28_watch_windows.cjs`: **`[PASS] w28_watch_windows: channels=6/6, bundles_checked=4`** (`WW_RC=0`)
- Pre-fix full Vitest suite (`task-779`): **100/101 files, 1196/1197 tests passed** (sole flake `tests/wave27HistoryReview.test.tsx` timed out at 5s under parallel load; re-run solo passed **9/9 in 9.27s**, `W27_RC=0`).

### Honest Mock vs Real Boundaries
- All verification above used synthetic fixtures (`events.jsonl`, `gold.json`, `scope.json`, `source-vectors.json`), jsdom, in-memory Zustand stores, fake window/Worker doubles, and static bundle scanning.
- **Not verified in real environments**: live multi-window Electron GUI relay send/revoke/close/reload/crash (`W28-10-06`), dedicated candidate preload build with `W28_WATCH_RELAY_BUILD=true` (Batch IV), real WASAPI/ASR streaming, native tray interactions, and full end-to-end backend REST recheck (`M28-INT-001`).
