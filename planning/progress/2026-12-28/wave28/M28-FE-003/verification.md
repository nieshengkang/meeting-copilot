# M28-FE-003 Verification Summary

- **Worktree**: `F:/chongwu-projects/meeting-copilot-w28-b3` (`feat/wave28-batch3`, base `feat/wave28-batch2@a9ab0e0`)
- **Files (5/5 whitelist)**:
  - `frontend/src/agent/watchReducer.ts`
  - `frontend/src/agent/watch.worker.ts`
  - `frontend/src/agent/liveAdapter.ts`
  - `frontend/src/stores/connectionStore.ts`
  - `frontend/tests/m28-fe-003.test.tsx`
- **Acceptance Criteria Covered**: `W28-09-01 ~ W28-09-06`
  - All `32` matrix cases (`S00..S15 × self_on/self_off`) × `7` steps from `e2e/fixtures/w28/gold.json` match exact states, counts, wrap IDs, and UTF-16 `from16`/`to16` refs
  - Duplicate finals idempotent; speaker reassignment bumps `rev`; explicit retraction reverts only target topic; bare `"好"` never settles or fills gaps; `coverage_gap` marks all topics `incomplete`; irreversible `revoke_self` drops `mic` text and `clear` count `2 -> 0`
  - Rejects mock/cross-meeting events & drops unauthorized `mic` text; 6000-utterance and 240,000-UTF-16 overflow stop cleanly without truncation (64-bucket persistent immutable hash map keeps 6,001 inserts in ~20ms); stale worker projection dropped by `watchStore`
  - Incremental === full recompute verified across all 32 cases
- **Test Run (Synthetic fixtures / unit; NOT real live ASR or WS server)**:
  - `npm --prefix frontend test -- tests/m28-fe-003.test.tsx`: **`3 passed (3)` in `235ms` (`rc=0`)**
