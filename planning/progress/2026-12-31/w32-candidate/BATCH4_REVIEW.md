# Wave 32 Batch IV Independent Adversarial Review (`BATCH4_REVIEW`)

- **Review Date**: 2026-12-31
- **Target Worktree / Branch**: `F:/chongwu-projects/meeting-copilot-w32-b4` (`feat/wave32-batch4`, base `origin/develop`, HEAD `6ca4aea`)
- **Review Scope**: OD-067 / CCR-040 Stage 4 (`M32-QA-001` + `M32-OPS-001`)
- **Reviewer Role**: Independent Adversarial Reviewer (Batch IV, 100% read-only audit; zero files created/edited/deleted)
- **Verdict**: **`APPROVE_WITH_NOTES`** (**0 Blocking / 0 High / 2 Medium / 2 Low**)

> **Honest Boundary Summary**: All Batch IV checks passed against isolated synthetic fixtures, JSDOM component renders (`jsdom_component_render`), `ASGI` / `127.0.0.1` loopback servers, and isolated stdio MCP subprocesses (`synthetic_only: true`, `not_b3_holdout: true`, `real_user_data_linkage: "NONE"`, `release_ready: false`). `FROZEN-W32` (`cp311` / `cp313`), real Windows WASAPI hardware, real cloud LLM/Embedding/ASR keys, real logged-in external MCP clients, `CCR-030 B3` real holdout data, `S14`, and default-flag enablement remain **`NOT_EXECUTED`**.

---

## 1. Findings by Severity

### Blocking (0)
- None.

### High (0)
- None.

### Medium (2)

1. **`[M-1]` Hardcoded LLM/tracing trap counters & missing tracing env lock in `e2e/w32_gate.py`**
   - **Location**: `e2e/w32_gate.py:91-120`, `e2e/w32_gate.py:2339-2340`
   - **Observation**: In `build_gate_report()`, `zero_tolerance_traps.unauthorized_llm_calls` (`line 2339`) and `zero_tolerance_traps.unauthorized_tracing_calls` (`line 2340`) are emitted as literal `0` constants without wrapping `ProviderRegistry` inside `_run_backend_variant_matrix()` or explicitly setting `LANGSMITH_TRACING=false` / `LANGCHAIN_TRACING_V2=false` inside `_build_clean_env()`.
   - **Mitigation / Why Non-Blocking**: `scripts/acceptance/w32_agent_smoke.py:55-90,1226-1251,1385,1399-1401` dynamically spies on `ProviderRegistry.resolve_llm`, `resolve_embedding`, and `resolve_asr` (verifying `0` calls during the full `handoff` workflow in `production` mode) and explicitly scrubs/disables all `LANGSMITH_*` / `LANGCHAIN_*` tracing env vars, while `HandoffGraphSession` (`backend/app/agent/tasks/handoff.py:158,310,353`) enforces `disable_tracing_env()` and `callbacks=[]`.
   - **Recommendation**: In a future hardening pass, mirror `w32_agent_smoke.py`'s `ProviderRegistry` spy and tracing env scrub directly inside `e2e/w32_gate.py`.

2. **`[M-2]` Minor UI scenario realism & JSDOM layout limitations in `e2e/w32_gate.py`**
   - **Location**: `e2e/w32_gate.py:813-845`, `e2e/w32_gate.py:989-1000`, `e2e/w32_gate.py:1158-1171`
   - **Observation**:
     - `s09_handoff_edit_invalidation` (`lines 989-1000`) clicks `handoff-back-edit-btn` (which already invokes Trigger 1 to return `stage` to `'editing'`) *before* issuing `fireEvent.change` on `handoff-draft-editor`, rather than directly editing the still-mounted textarea while `stage === 'preview'` (`frontend/src/agent/HandoffPreview.tsx:981-994,1493-1511`).
     - `s17_handoff_stale_materials_after_delete` (`lines 1158-1171`) triggers `invalidationNonce: 1 -> 2` (Trigger 3b tab/workspace leave) rather than `initialMaterials: null` (`HandoffPreview.tsx:807-836`) or a frontend `409 AGENT_STALE` error response.
     - `applyResolution(res)` (`lines 813-819`) updates `innerWidth`/`innerHeight` inside JSDOM, which does not compute real CSS layout/bounding-box overflow.
   - **Mitigation / Why Non-Blocking**: Trigger 2 direct edit invalidation and `initialMaterials: null` deletion are covered by `frontend/tests/m32-fe-002.test.tsx`; backend `DELETE /api/v1/meetings/{id}` -> `409 AGENT_STALE` + `DONE` permit revocation is directly executed in `e2e/w32_gate.py:2121-2138`; and `ACCEPTANCE_REPORT.md:57` plus `UNEXECUTED_MATRIX.md:14` explicitly disclose `evidence_mode: "jsdom_component_render"`.

### Low (2)

1. **`[L-1]` Static regex extraction for `mcp_compat.max_observed_prompt_chars` in `e2e/w32_gate.py`**
   - **Location**: `e2e/w32_gate.py:2248-2249` vs `e2e/w32_mcp_compat.py:1055`
   - **Observation**: `_run_mcp_compat` extracts `max_observed_prompt_chars` via `re.search(r"<=\s*(\d+)\s*chars", str(b05.get("detail", "")))`, reading `4000` from `B-05`'s static summary label rather than the actual maximum serialized JSON-RPC character length observed during `w32_mcp_compat.py`. (`w32_mcp_compat.py:419-422` still enforces `len(raw) <= 4000` on every `prompts/get` reply.)

2. **`[L-2]` Minor schema strictness gaps in `tools/eval/w32/check_results.py` & cross-worktree fallback paths**
   - **Location**: `tools/eval/w32/check_results.py:194-229,249-256`; `e2e/w32_gate.py:59,72,83,1296,1402`; `scripts/acceptance/w32_agent_smoke.py:42`
   - **Observation**:
     - `check_results.py` validates all 51 `(scenario_id, resolution)` pairs in `ui_matrix.records` and checks `sample_outputs` is a non-empty `dict` free of forbidden claims, without explicitly checking top-level `ui_matrix.resolutions` / `ui_matrix.scenario_ids` arrays or requiring `default_goal` / `ui_status` / `acceptance_badge` keys.
     - Both `w32_gate.py` and `w32_agent_smoke.py` include `REPO_ROOT.parent / "meeting-copilot" / ...` fallback lookups for `.venv` / `node_modules` in bare worktrees (note `ACCEPTANCE_REPORT.md:39` also mentions the shared system Python site-packages path `E:\softWare\Python313\Lib\site-packages`).

---

## 2. Audit Checklist Verification

| Audit Dimension | Status | Verified Evidence |
|---|---|---|
| **Scope & Diff Whitelist** | **PASS** | `git diff --stat` empty (`0` tracked modifications across `backend/**`, `frontend/**`, `docs/**`, `.github/**`, `planning/ccr/**`, `planning/WAVE_*`, `WORK_STATE.md`, `ISSUE_CATALOG.csv`, `OPEN_DECISIONS.md`, `APPROVALS.csv`, `ACCEPTANCE.csv`). `git status --short -uall` shows strictly the 12 authorized Batch IV untracked files (`6` `M32-QA-001` files + `scripts/acceptance/w32_agent_smoke.py` + `5` `planning/progress/2026-12-31/w32-candidate/*` artifacts). |
| **Fail-Closed & Paused Items** | **PASS** | `backend/app/agent/__init__.py:19-23,71-79` keeps `W32_HANDOFF_BUILD_DEFAULT = False` and requires frozen PYZ `_w32_build_flags` + `is_w31_validation_build()`; `frontend/vite.config.ts:23-26,39-42,70-75,86` locks `__W32_HANDOFF_BUILD__ = false` for `development`/`production`/`j4`/`w28`..`w31` and throws on `j4` + `w32`. `FROZEN-W32` (`cp311`/`cp313`) was NOT built (`pyinstaller_invoked: false`) and is honestly marked `NOT_EXECUTED`. |
| **Zero Gold Leakage & Real Module Coverage** | **PASS** | `e2e/fixtures/w32/cases.json` contains zero oracle keys/answers (`check_fixtures.py` `_walk_check_no_oracle_leak` verified). `e2e/w32_gate.py` reads only `cases.json`, runs `check_fixtures.py --mutations` in a subprocess (discarding stdout), bundles & executes real TS/React modules via `esbuild` + JSDOM + `@testing-library/react`, probes real `vite.config.ts`, boots real FastAPI `create_app` across 7 variants (`ordinary`, `w28_only`, `w29_only`, `w30_only`, `w31_only`, `j4_mutex`, `w32`), verifies TS/Python canonical digest parity, exercises real `DELETE /api/v1/meetings/{id}` -> `409 AGENT_STALE` + `DONE` permit revocation, runs `e2e/w32_mcp_compat.py`, and scores with `check_results.py` only after report generation. (See `M-1` for hardcoded LLM/tracing fields in `w32_gate.py`.) |
| **51 UI Matrix (`17 x 3`)** | **PASS** | `ui_matrix` executes all 17 scenarios (`s01`..`s17`) across `1280x720`, `1440x900`, `1920x1080` (`51/51` `ok: true`, `controls_reachable: true`, `focus_visible: true`, `status_text_present: true`, `forbidden_claim_count: 0`, `evidence_mode: "jsdom_component_render"`). See `M-2` for `s09`/`s17`/JSDOM notes. |
| **Mutations (`check_fixtures` & `check_results`)** | **PASS** | `check_fixtures.py --mutations` catches `14/14` (`1.0`); `check_results.py --mutations` catches `39/39` (`1.0`), including duplicate JSON keys, double-click 2 writes, reject/blur/TTL/edit/sentinel/stale bypass, copy failure swallowing draft, blank lines dropped, 10 sentinels, forbidden claims, old draft resurrection, cross-meeting mis-citation, backend receiving body, unauthorized storage/network/LLM/J4 writes, default/prod leaks, J4 mutex bypass, MCP 9th tool/prompt leakage/>4000 chars, <51 UI records / missing resolution tier, provenance tampering, `cases_sha256_lf` mismatch, and forged frozen `PASS`. |
| **Ops Rollback & Fault Injection (`M32-OPS-001`)** | **PASS** | `scripts/acceptance/w32_agent_smoke.py` verifies progressive rollback across all 6 tiers (`w32` -> `w31` -> `w30` -> `w29` -> `w28` -> `ordinary` via real `python -m app.main` `127.0.0.1:0` subprocess), legacy 9-endpoint parity, isolated MCP stdio 8 tools + `-32601`, static AST checks on `meeting_copilot_backend.spec`, `vite.config.ts` checks, `missing_dep` `503` (keeping `/health = 200` and zero mock fallback), `production` `PROVIDER_NOT_CONFIGURED` + `0` LLM/Embedding/ASR calls during handoff, HTTP pause replay `409` & release `404`, `HandoffReceiptStore` single-use / restart / `revoke_meeting` / `10s` TTL / `close()` (`503`), SQLite `schema_version = 8` with `j4_tables_count = 0`, and untouched `%APPDATA%\Meeting Copilot`. |
| **CI Compatibility (`architecture-gate` & `contract-smoke`)** | **PASS** | `tools/test_w32_results.py` uses Python stdlib + `unittest` only (Python 3.11-compatible, 0 `pytest`/3rd-party imports). `tools/eval/w32/check_fixtures.py` and `check_results.py` use stdlib only. `e2e/w32_gate.py` and `e2e/w32_mcp_compat.py` do not match `test_*.py`; `pytest --collect-only -q e2e/` collects `162 tests` cleanly (`rc=0`) when backend deps are on `PYTHONPATH`. |
| **Sanitization & Honest Boundaries** | **PASS** | Regex scan across all 5 files in `planning/progress/2026-12-31/w32-candidate/*` found zero secrets/tokens (`MC_AUTH_TOKEN=`, `sk-proj-`, `w32-qa-gate-token`, `Bearer`), zero `C:\Users\...` paths, and zero `release_ready: true` claims. All 51 UI numbers, mutation counts (`14/14`, `39/39`), architecture counts (`111/38/17/12/155`), `unittest` count (`63`), `test_w32_results.py` count (`7`), `w32_mcp_compat` count (`10/10`), and JSON report schemas match independent re-execution. |

---

## 3. Independent Re-Execution Log

All commands below were executed independently in `F:/chongwu-projects/meeting-copilot-w32-b4` with proxy env vars (`HTTP_PROXY`, `HTTPS_PROXY`, `ALL_PROXY`, lowercase equivalents) cleared and without modifying any file:

| # | Command | Exit Code | Observed Result |
|---|---|---:|---|
| 1 | `git -C F:/chongwu-projects/meeting-copilot-w32-b4 diff --stat` | `0` | Empty diff (0 tracked files modified) |
| 2 | `git -C F:/chongwu-projects/meeting-copilot-w32-b4 status --short -uall` | `0` | Strictly 12 `??` untracked files (`6` QA + `1` OPS + `5` `w32-candidate` evidence files) |
| 3 | `python -X utf8 tools/check-architecture.py` | `0` | `5 checked rule(s), 0 skipped, 0 violations` (`NO_WILDCARD_BIND`: 111, `NO_CROSS_DOMAIN_IMPORT`: 38, `NO_API_DIRECT_SQLITE`: 17, `NO_PROVIDER_IMPORT_API`: 12, `NO_RENDERER_NODE_IMPORT`: 155) |
| 4 | `python -X utf8 tools/eval/w32/check_fixtures.py --mutations` | `0` | `ok: true`, `ui_scenarios: 17`, `cases_sha256_lf: "cdb9e5923eaacaf4a3fccb9b21f26a2fc71afe6b47801811fa367ed969a34ee8"`, `mutations`: `14/14` (`catch_rate: 1.0`, `missed_mutations: []`) |
| 5 | `python -X utf8 tools/eval/w32/check_results.py --mutations` | `0` | `ok: true`, `baseline_validation.ok: true` (`ui_records_checked: 51`, `sentinel_categories_checked: 10`, `backend_variants_checked: 7`, `frozen_cp311: "NOT_EXECUTED"`, `frozen_cp313: "NOT_EXECUTED"`), `mutations`: `39/39` (`catch_rate: 1.0`) |
| 6 | `python -X utf8 -m unittest discover -s tools -p "test_*.py" -v` | `0` | `Ran 63 tests in 6.860s`, `OK` |
| 7 | `python -X utf8 -m pytest -q tools/test_w32_results.py` | `0` | `7 passed in 1.21s` |
| 8 | `python -X utf8 e2e/w32_mcp_compat.py` | `0` | `status: "PASS"`, `total_checks: 10`, `passed_checks: 10`, `db_unchanged: true` |
| 9 | `python -X utf8 e2e/w32_gate.py --all` *(no `--report`)* | `0` | `ok: true`, `gate: "w32_gate"`, `scorer.ok: true`, `ui_records_checked: 51`, `sentinel_categories_checked: 10`, `backend_variants_checked: 7`, `mutations`: `39/39` (`catch_rate: 1.0`) |
| 10 | `python -X utf8 scripts/acceptance/w32_agent_smoke.py` *(no `--report`)* | `0` | `schema: "w32.ops.smoke.v1"`, `ok: true`, `release_ready: false`, `frozen_w32_cp311: "NOT_EXECUTED"`, `frozen_w32_cp313: "NOT_EXECUTED"`, `default_user_data_dir_untouched: true`, `active_child_processes: 0`, `repo_writes_by_default: 0`, `auth_token_redacted: true` |
| 11 | `python -X utf8 tools/eval/w32/check_results.py --report planning/progress/2026-12-31/w32-candidate/w32_gate_summary.json --mutations` | `0` | `ok: true`, `report_validation.ok: true`, `mutations`: `39/39` (`catch_rate: 1.0`) |
| 12 | `python -X utf8 -m pytest --collect-only -q e2e/` *(with `PYTHONPATH=backend;../meeting-copilot/backend/.venv/Lib/site-packages`)* | `0` | `162 tests collected in 5.55s` (`w32_gate.py` & `w32_mcp_compat.py` excluded from collection; bare system Python without `soxr` errors only on pre-existing `test_j4_contract.py` & `test_wave23_summary_evidence.py`) |
| 13 | `git -C F:/chongwu-projects/meeting-copilot-w32-b4 status --short -uall` *(post-run)* | `0` | Identical 12 untracked files; 0 files created/modified/deleted by any verification command |

> **Scope Note**: The full `backend/tests` (`1769` tests) and `frontend` (`vitest` / `typecheck` / `build`) suites were not re-executed in this Batch IV read-only audit because `git diff --stat` confirmed zero modifications to `backend/**` and `frontend/**` beyond merged PR #195 (`6ca4aea`).
