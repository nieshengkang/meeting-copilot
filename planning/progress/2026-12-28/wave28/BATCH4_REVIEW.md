# Wave 28 Batch IV — Independent Review Report (`e6b96d2..c314864`)

- **Worktree**: `F:/chongwu-projects/meeting-copilot-w28-b4` (branch `feat/wave28-batch4`)
- **Range**: `e6b96d2..c314864` (PR whitelist check against `origin/develop..c314864`)
- **Commits audited**: `02003e6`, `6ef399b`, `c314864`
- **Reviewer**: `Independent Batch IV Reviewer` (subagent `7343fabf-c2b1-41c1-9c48-61a378ccc74d`)
- **Method**: Read-only source & diff inspection (`git status` clean, zero real DBs/secrets/logs touched)
- **Whitelist check**: **PASS** — `64/64` changed files in `origin/develop..c314864` are strictly within `FILES.csv` + `planning/progress/2026-12-28/wave28/**` (`extra: []`).

## Overall Verdict: `CHANGES_REQUESTED`

Zero **Blockers**, clean cross-batch fixes (`02003e6`), strict opaque-slot submission, strong whitelist hygiene, and honest Mock/Real disclosures. However, **`PrepareFlow.tsx`** has one High race/guard defect (`handleConfirmArm` missing `op.isCurrent()` / unmount cancellation before `armTopics`), one Medium silent draft-loss defect (`slice(0, maxSlots)` drops existing `typed` drafts), and no dedicated component test file.

---

## Findings by Severity

### Blocker
- None.

### High
- **H1 — Missing `op.isCurrent()` / `AbortSignal` / unmount guard in `handleConfirmArm()`** (`frontend/src/agent/PrepareFlow.tsx:340-419`):
  - `recheckPrepareSource(...)` and `api.resumeAgentTask(...)` received no `AbortSignal` and were not tracked via `sessionController.beginOperation()`.
  - After either `await`, there was no `op.isCurrent()` / mounted check before mutating `activeTaskRef.current`, calling `armTopics(...)`, or firing `onArmed?.()`.
  - Related minor defect in `handlePrepareFromHistory()` `finally`: dead `if/else` cleared `busy` unconditionally.

### Medium
- **M1 — Candidate extraction silently drops existing `typed` drafts** (`frontend/src/agent/PrepareFlow.tsx:249-259`):
  - `[...preparedItems, ...typedOnly].slice(0, maxSlots)` put `preparedItems` first and could truncate `typedOnly`.
- **M2 — Zero dedicated tests for `PrepareFlow.tsx`** (`frontend/tests/`):
  - No standalone test file added (Batch II `m28-fe-001.test.tsx` tests `AgentPrepareWorkspace` Escape/focus only).
- **M3 — Gate evidence strength limitations (honestly labeled in reports)** (`e2e/w28_gate.py:176-250, 253-276, 344`):
  - `W28-13-02` runs a local Python `_simulate()` toy model with `+10.0 ms` floor (`synthetic_ab_model`), not real `ExplainService`.
  - `W28-13-04` emits 24 structured records (`synthetic_dom_audit`), not live Electron screenshots.
  - `W28-13-05` sets `"stop_unblocked_verified_in_vitest": True` without invoking vitest inside `w28_gate.py`.
- **M4 — Residual `missing_dep` spec datas leak requires temp-copy stripping** (`backend/meeting_copilot_backend.spec:65-72, 84-89`, `e2e/w28_prepare.py:637-643`):
  - `collect_all("langgraph_checkpoint")` copies `.py` files into `_internal/langgraph/checkpoint/memory/`, so `e2e/w28_prepare.py` strips that folder in a temp copy and logs `missing_dep_data_dir_stripped_for_test: true`.

### Low
- **L1 (`PrepareFlow.tsx`)**: `handleLoadMeetings()` `AbortController` never aborted on unmount / lacked mounted guard.
- **L2 (`PrepareFlow.tsx`)**: prior task cleanup is fire-and-forget before `createAgentTask`.
- **L3 (`e2e/w28_prepare.py`)**: sub-case task creation doesn't assert `status_code == 201`; `W28-12-06` checks row counts only.
- **L4 (`e2e/w28_gate.py`)**: `W28-13-01` places all 50 `speaker_updated` after the 100 duplicates.
- **L5 (`check_results.py`)**: empty `evidence_mode` (`""`) bypassed `FORBIDDEN_FAKE_REAL_MODES`.
- **L6 (`check_distribution.py`)**: silently passed if `CArchiveReader` failed or Electron bundles missing; ordinary leak scan omitted `xxhash`/`orjson`/`ormsgpack`.

---

## Post-Review Resolution Addendum (2026-12-29)

| Finding | Status | Resolution |
|---|---|---|
| `H1` | **FIXED** | `PrepareFlow.tsx` wraps `handleConfirmArm()` in `sessionController.beginOperation()`, passes `op.signal` to `recheckPrepareSource` and `resumeAgentTask`, checks `op.isCurrent() && mountedRef.current` before mutating refs / calling `armTopics` / `onArmed`, and guards `setBusy(false)` in both `finally` blocks. |
| `M1` | **FIXED** | `PrepareFlow.tsx` preserves existing `typedOnly` drafts first and caps `preparedItems` to `Math.max(0, maxSlots - typedOnly.length)`. |
| `L1` | **FIXED** | `PrepareFlow.tsx` stores `listAbortRef`, aborts on unmount, and checks `ac.signal.aborted || !mountedRef.current`. |
| `L5` | **FIXED** | `tools/eval/w28/check_results.py` rejects empty/blank `evidence_mode` with `MISSING_EVIDENCE_MODE`. |
| `L6` | **FIXED** | `tools/eval/w28/check_distribution.py` requires `pyz_reader_available` and all 4 ordinary Electron bundles present, and adds `xxhash`/`orjson`/`ormsgpack` to ordinary leak checks. |
| `M2` | **DEFERRED** | Dedicated `PrepareFlow.tsx` component test file is outside the 7-file Batch IV whitelist (`FILES.csv`); recommended as immediate follow-up PR. |
| `M3`, `M4` | **DISCLOSED** | Explicitly disclosed in `M28-INT-001/verification.md`, `M28-QA-002/verification.md`, `EXECUTION.csv`, and PR description. `M4` (`meeting_copilot_backend.spec` `lg_datas` filter) requires modifying Batch I spec file in a follow-up PR. |
| `L2–L4` | **DEFERRED** | Non-blocking polish notes documented for follow-up hardening. |

### Post-Fix Verification Results
- Verified via `typecheck`, `tests/m28-fe-001.test.tsx` + `tests/m28-fe-002.test.tsx`, `npm --prefix frontend run build`, and dual-ABI (`cp311`/`cp313`) `check_results.py --mutations` + `check_distribution.py`. (See task output and PR body for exact exit codes.)
