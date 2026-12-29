# Wave 28 补强二轮验收报告（`fix/wave28-hardening-round2`）

- **日期**：2026-12-29
- **基线**：`origin/develop@dba30fe59cca2aa2c0028902cf806cc190b447aa`（`dba30fe`）
- **分支**：`fix/wave28-hardening-round2`（独立 worktree `.wt-w28-r2`，主工作区未触碰）
- **目标**：关闭独立评审指出的 Wave 28 三项问题——① 浮窗联动实际构建接线；② 验收可信度与评分器加固；③ Python 3.11 + 3.13 双版本重新冻结验证。

## 1. 浮窗联动实际应用构建接线（默认/生产/J4 保持关闭零泄漏）

- `frontend/vite.config.ts`：保持 `production`、`j4` 与默认 `w28` 的 `__W28_WATCH_RELAY_BUILD__` 严格为 `false`；仅在显式 `mode === 'w28-relay'` 或 `mode === 'w28' && W28_WATCH_RELAY_BUILD === 'true'` 时同置 `__W28_AGENT_BUILD__` 与 `__W28_WATCH_RELAY_BUILD__` 为 `true`，与 J4 严格互斥（冲突直接抛错）。
- `frontend/electron/w28WatchBridge.ts`（新增，移除旧双轨 `w28WatchPreload.ts`）+ `frontend/desktop.build.mjs` + `frontend/electron/main.ts`：
  - 仅在 `W28_WATCH_RELAY_BUILD=true` 时注入 `preload.ts` 产出隔离候选 `dist-electron/w28WatchPreload.js`（暴露 `window.copilotBridge.watch`，仅 `require('electron')`、零 J4 引用、含 6 个 `w28:watch-*` 通道）以及隔离候选主进程 `dist-electron/w28Main.js`（`createMainWindow` 与 `createFloatingWindow` 在候选且非 J4 下选择 `w28WatchPreload.js`）。
  - 普通构建（默认）强清 `w28WatchBridge.js`、`w28WatchPreload.js`、`w28Main.js` 及其 `.map`，并扫描 `main.js` / `preload.js` / `decisionMemoryPreload.js` / `decisionMemoryDialogPreload.js` 零泄漏。
- **实测证据（[electron_e2e.json](electron_e2e.json)）**：
  - `node e2e/w28_watch_windows.cjs --electron-e2e`：`PASS`（`W28-10-06`，`bridge_namespace: "window.copilotBridge.watch"`，第三方冒充窗全拒、定向快照送达、意图回主窗、清退失活、浮窗销毁失活，随后还原普通构建并通过 4 包零泄漏检查）。
  - `node e2e/w28_watch_windows.cjs`：`PASS`（`channels=6/6, bundles_checked=4, candidate_preload_absent=true`）。

## 2. 验收可信度与评分器加固

- **`W28-13-02`（真实 `ExplainService` 背压 A/B）**：移除玩具 `_simulate()`，改为驱动真实 `backend/app/domain/explain/service.py` `ExplainService`（配确定性异步假流式 LLM、`max_concurrent_explains=2`、`backpressure_merge_threshold=3`、同库复用 + 2 轮预热 + 20 轮交错 AB/BA 配对测量真实 `explain.delta` 首帧 TTFT，`evidence_mode: "real_explain_service_mock_llm"`）。
- **`W28-13-04`（真实 24 组组件/DOM 矩阵）**：新增 `frontend/tests/m28-ui-matrix.test.tsx`，在 jsdom 中真实渲染 `PreparePanel` / `TrackingPanel` / `WrapDialog` / 深色 `TrackingPanel` × `1280x720 / 1440x900 / 1920x1080` × `100% / 125%` 共 24 组独立断言（交互控件可达、焦点可落、状态文案存在、深色 `.dark` 类生效），`e2e/w28_gate.py` 真实调用 Vitest 读取实测 JSON，零预填。
- **`W28-13-05`（停录回归）**：`stop_unblocked_verified_in_vitest` 改为真实执行 `npx vitest run tests/m28-fe-005.test.tsx` 按退出码判定。
- **评分器 `tools/eval/w28/check_results.py` 与单测 `tools/test_w28_check_results.py`**：
  - 补齐顶层 `ok` / `run_id` / `abi` 一致性、`W28-13-01`（轮数/样本/唯一条目/复算 p95）、`W28-13-02`（禁玩具模式、并发 `1..2`、`backlog_3_merged=false`、`backlog_4_merged=true`、`merge_label="合并解释"`、复算比率）、`W28-13-03`（`ordinary_ok=10`、`candidate_ok=10`、复算中位数与体积增量）、`W28-13-04`（禁预填模式、24 唯一 `(scene,viewport,scale)` 组合、逐条断言 `ok/controls/focus/status/dark`）、`W28-13-05` 与 `W28-13-06` 全部子项校验。
  - 负例变异由 3 类扩至 **9 类**（均须检出）。

## 3. 双版本（Python 3.11 + 3.13）重新冻结与全链路实测

| 指标 | `cp311`（`w28-r2-cp311-run1`） | `cp313`（`w28-r2-cp313-run1`） |
|---|---|---|
| `missing_dep` 原生不含 `_internal/langgraph/checkpoint/memory` | `true`（零手工剔除） | `true`（零手工剔除） |
| `W28-12-02`（ordinary / missing_dep） | `404` / `503` | `404` / `503` |
| `ordinary` 清洁度 / `pyz_reader_available` | `true` / `true` | `true` / `true` |
| 体积增量（阈值 ≤ 50 MiB） | `+10.83 MiB` | `+10.79 MiB` |
| 冷启动中位（ord / cand，阈值 ≤ +10%） | `4526.3 / 4820.66 ms`（`+6.50%`） | `3536.71 / 3419.91 ms`（`-3.30%`） |
| `W28-13-01` 3 轮 p95（阈值 ≤ 500 ms） | `0.2581 / 0.2444 / 0.3403 ms` | `0.2055 / 0.2035 / 0.2092 ms` |
| `W28-13-02` 真实 `ExplainService`（并发 / 3段 / 4段 / 标记） | `2 / false / true / 合并解释` | `2 / false / true / 合并解释` |
| `W28-13-02` 首帧 TTFT p95（off / on，阈值 ≤ +10%） | `146.34 / 153.86 ms`（`+5.14%`） | `140.44 / 129.95 ms`（`-7.47%`） |
| `W28-13-04` 真实 24 组 DOM 矩阵 | `24/24 PASS` | `24/24 PASS` |
| `W28-13-05` 故障注入与 Vitest 停录回归 | `PASS` | `PASS` |
| `check_results.py --mutations` | `ok: true`（**9/9 变异检出**） | `ok: true`（**9/9 变异检出**） |
| `check_distribution.py` | `ok: true` | `ok: true` |

> **报告文件**：[smoke_cp311.json](smoke_cp311.json) · [smoke_cp313.json](smoke_cp313.json) · [prepare_cp311.json](prepare_cp311.json) · [prepare_cp313.json](prepare_cp313.json) · [results_cp311.json](results_cp311.json) · [results_cp313.json](results_cp313.json) · [check_results_cp311.json](check_results_cp311.json) · [check_results_cp313.json](check_results_cp313.json) · [distribution_cp311.json](distribution_cp311.json) · [distribution_cp313.json](distribution_cp313.json) · [electron_e2e.json](electron_e2e.json)

## 4. 全仓回归验证

- `python -X utf8 tools/check-architecture.py`：`PASSED`（5 规则，0 违规）
- `python -m unittest discover -s tools -p "test_*.py"`：**50 passed**
- `cp311-candidate` / `cp313-candidate` M28 后端测试：各 **38 passed**（含 `test_m28_spec_missing_dep.py`）
- 主 `.venv` 全量 `pytest backend/tests`：**1698 passed, 4 skipped, 1 warning**
- `npm --prefix frontend run typecheck`：`PASS`
- `npm --prefix frontend run build`：`PASS`（产出 `watch.worker-D7Hk56vO.js`）
- `npm --prefix frontend test`：首轮并行 99/103 文件（1225/1232 用例）通过，4 个因并发争用 PyInstaller CPU 超时的无关页面测试（`lingGuide` / `m6Phase1ShellAndTheme` / `m6Phase3KbAndHistory` / `wave27HistoryReview`）串行复跑 **4/4 文件（42/42 用例）全部通过**（汇总 103/103 文件、1232/1232 用例通过）

## 5. 诚实边界说明（Mock vs Real）

- **已真实验证**：Python 3.11 / 3.13 双 ABI 真实 PyInstaller `--onedir` 四变体冻结与原生 `missing_dep` 隔离、真实 3 窗沙盒 Electron `window.copilotBridge.watch` IPC 闭环、真实 `ExplainService` 队列/并发/合并路径、真实 jsdom 24 组组件渲染矩阵、真实 Vitest 停录回归。
- **模拟/合成边界**：`W28-13-02` 采用确定性异步假流式 LLM（非云端真实计费 API）；`W28-13-04` 为 jsdom 组件渲染（非真实 DPI 截图）；`w28_graph_smoke.py` 的旧版 `ordinary_legacy_smoke` 第 5 项因隔离 worktree 不含 gitignored 的 `backend/models/diarization/` ONNX 模型文件而断言 `diarization_backend == "sherpa_onnx"` 失败（其余 `bundle_checks` / `probe_checks` / `missing_dep_health` / `cold_start` 全部 `true`）。
- **未执行项**：真实 WASAPI/ASR 实况会议录制、真实用户 SQLite 数据库操作、生产开关开启、安装包签名与 NSIS 发行。
