# M28-INT-001 Verification — 历史选题与本场绑定集成、双 ABI 候选复冻

- **日期**：2026-12-28
- **分支 / 工作树**：`feat/wave28-batch4` (`F:/chongwu-projects/meeting-copilot-w28-b4`)
- **白名单文件**：
  - `frontend/src/agent/PrepareFlow.tsx`（新增）
  - `frontend/src/agent/Workspace.tsx`（`M28-FE-001 → M28-INT-001` 交接修改）
  - `frontend/src/components/meeting/MeetingLobby.tsx`（`M28-FE-002 → M28-INT-001` 交接修改）
  - `e2e/w28_prepare.py`（新增）
- **跨批回归修复（已在 PR 内显式披露）**：
  - `backend/app/main.py`（Batch II 白名单）：双 ABI 真实冻结烟雾测试捕获普通冻结包（刻意排除 `app.agent`）在 `create_app()` 启动时抛出 `ModuleNotFoundError: No module named 'app.agent'`。已修复为仅捕获 `exc.name == "app.agent"` 并 fail-closed 置 `w28_enabled = False`，避免掩盖候选包内其他传递依赖缺失。
  - `frontend/src/agent/watchReducer.ts`（Batch III 白名单）：第 4 行注释含字面量 `gold.json` 触发 `check_fixtures.py` 静态隔离误报，已改为中性描述后 `check_fixtures.py --mutations` 4/4 全绿。

## 关键验证结果

### 1. 前端集成与回归
- `npm --prefix frontend run typecheck`：`rc=0`
- `npm --prefix frontend test -- tests/m28-fe-001.test.tsx tests/m28-fe-002.test.tsx tests/m28-fe-003.test.tsx tests/m28-fe-004.test.tsx tests/m28-fe-005.test.tsx tests/m28-watch-relay.test.ts`：**6/6 文件，32/32 用例通过**（`rc=0`）
- `npm --prefix frontend run build`：`rc=0`（产出 `dist/assets/watch.worker-D7Hk56vO.js` `10.79 kB`）
- `node e2e/w28_watch_windows.cjs`：**`[PASS] w28_watch_windows: channels=6/6, bundles_checked=4`**（`rc=0`）

### 2. 后端回归
- `cp311-candidate` `pytest -q backend/tests/test_m28_be_00{1,2,3}.py`：**35 passed**（`rc=0`）
- `cp313-candidate` `pytest -q backend/tests/test_m28_be_00{1,2,3}.py`：**35 passed**（`rc=0`）
- 主 `.venv` 全量 `pytest -q backend/tests`：**1695 passed, 4 skipped, 1 warning**（`rc=0`）

### 3. 双 ABI 重冻与实装端到端（`freeze_r2`）
- **说明**：因 `scripts/acceptance/w28_graph_smoke.py` 属 Batch I 文件不在本批白名单内，本批以 `--stage probe` + `e2e/w28_prepare.py` 联合完成重冻候选产物的实图端到端验证。
- **`cp311`（`w28-b4-cp311-r2`）**：
  - `w28_graph_smoke.py`：`bundle_checks` / `probe_checks` / `missing_dep_health` 全部 `true`；`cold_start` `ordinary=10/10`（中位 `2966.7 ms`）、`candidate=10/10`（中位 `3045.92 ms`），增幅 **`+2.67%`（≤10%）**；体积增量 **`+10.83 MiB`（≤50 MiB）**。
  - `e2e/w28_prepare.py`：**`ok: true`（`rc=0`）**，`W28-12-01`（`selected_slots: [1, 2]`）、`12-02`（ordinary `404` / missing_dep `503`）、`12-03`（stale `409` / restart `404`）、`12-04`（空集 `DONE`/取消 `CANCELLED`/空选 `CANCELLED`）、`12-05`（4 类非法会议全 `409`）、`12-06`（Schema `8` 未变、库表零写入、外连追踪 `0`）。
- **`cp313`（`w28-b4-cp313-r2`）**：
  - `w28_graph_smoke.py`：`bundle_checks` / `probe_checks` / `missing_dep_health` 全部 `true`；`cold_start` `ordinary=10/10`（中位 `2835.59 ms`）、`candidate=10/10`（中位 `2783.60 ms`），增幅 **`-1.83%`（≤10%）**；体积增量 **`+10.79 MiB`（≤50 MiB）**。
  - `e2e/w28_prepare.py`：**`ok: true`（`rc=0`）**，`W28-12-01..06` 全通过。

## 诚实边界说明（Mock vs Real）
- `ordinary_legacy_smoke` 中 `smoke_frozen_backend.py` 前 4 项（`server.ready`、`health 200`、`audio/devices 200`、`speakers 200`）均通过，仅第 5 项 `diarization_backend == "sherpa_onnx"` 因隔离 worktree 未拷贝 gitignored 的 `backend/models/diarization/` ONNX 模型文件而报 `unavailable`。
- `missing_dep` 产物中 `PYZ` 已排除 `langgraph.checkpoint.memory`，但 `meeting_copilot_backend.spec` 的 `collect_all("langgraph_checkpoint")` 仍将该目录 `.py` 复制进了 `_internal/langgraph/checkpoint/memory/`；`e2e/w28_prepare.py` 在临时副本中移除该目录后实测返回 `503 AGENT_UNAVAILABLE`（`missing_dep_data_dir_stripped_for_test: true`），后续应在 `meeting_copilot_backend.spec` 收紧 `datas` 过滤。
- 未触碰真实用户 SQLite 数据库、未执行真实 WASAPI/ASR 会议录制、未开启生产开关、未执行签名或 NSIS 打包。
