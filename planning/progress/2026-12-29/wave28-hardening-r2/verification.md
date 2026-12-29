# Wave 28 补强二至四轮综合验收报告（`fix/wave28-hardening-round2`）

- **日期**：2026-12-29
- **基线**：`origin/develop@dba30fe59cca2aa2c0028902cf806cc190b447aa`（`dba30fe`）
- **冻结后端代码 SHA（`target_sha`）**：`dd816c03f38191a7176ff1fd48cbbfbeeb0470da`（`backend/` 与最新代码提交 `591de31f6fa3fa8b224f2e8aa223dc810bbc0d25` 严格零差异）
- **最新门禁与前端代码 SHA（`gate_code_sha`）**：`591de31f6fa3fa8b224f2e8aa223dc810bbc0d25`
- **默认开关状态**：`W28_AGENT_BUILD=false`、`W28_WATCH_RELAY_BUILD=false`（与 J4 互斥，零 Schema 迁移）

## 1. 历轮独立复核缺陷关闭清单

| 来源轮次 | 复核问题 | 修复措施 | 验证结论 |
|---|---|---|---|
| R1 | 浮窗联动实际应用构建开关硬编码关闭 | `vite.config.ts` 新增 opt-in `w28-relay` / `W28_WATCH_RELAY_BUILD=true`；新增 `w28WatchBridge.ts` 注入 `preload.ts`（`window.copilotBridge.watch`）并构建隔离 `w28Main.js`；普通构建强清候选产物 | `PASS`（4 包零泄漏 + Electron 3 窗 E2E） |
| R2 | 同一会议隐藏再打开浮窗失效；`open_topic` 未按题定位 | `watchRelay.ts` `invalidateFloating()` 同步向浮窗发送 `cleared`；`watchChannel.ts` 增 `isJoined()` 与竞态序列号；`FloatingOverlayView.tsx` 监听可见性与焦点自动清空/重连；`MeetingPage.tsx` + `TrackingPanel.tsx` 切回全部筛选、高亮并聚焦目标题 | `PASS`（`m28-watch-reopen.test.tsx` + 扩展 Electron E2E） |
| R2 | 双版本冒烟缺少 `sherpa_onnx` 模型失败却未阻断汇总 | 补齐真实 `sherpa_onnx` ONNX 模型并重冻；`e2e/w28_gate.py` `W28-13-03` 强校 `smoke["ok"]` 与 `ordinary_legacy_smoke.returncode == 0` | `PASS`（`cp311` / `cp313` 原生 `rc=0`） |
| R2 | 评分器 4 类盲区（SHA、并发峰值、停录子命令失败/非零） | `check_results.py` 强校 `target_sha`、`backlog_3/4_peak_streams`、`stop_unblocked_vitest.ok/returncode` 等全部子项 | `PASS`（**17/17** 变异全检出） |
| R3 (P0) | 验收报告混用（ABI/`target_sha`/`run_id`）及 `prepare` 失败/缺项放行、缺少 `gate_code_sha` 校验 | `e2e/w28_gate.py` 强校 `smoke` 与 `prepare` 三元组身份、`prepare.ok` 及全部 `W28-12-01..06`；`check_results.py` 强校 40 位 `gate_code_sha`（支持 `--expected-gate-sha`）与上述身份/完整性字段 | `PASS`（`REPRO.md` 全部 **12/12** 负例拦截） |
| R3 (P1) | 浮窗折叠后仍接收新快照 | `FloatingOverlayView.tsx` 将 `collapsed` 纳入订阅 effect 依赖与早退，折叠立即 `clear`（主窗收 `detached`、旧 `link` 拒收新快照），展开重新 `join` 获新 `link` | `PASS`（`m28-watch-reopen.test.tsx`） |
| R3 (P1) | 浮窗提前打开、主窗稍后绑定时无法自动恢复订阅 | `FloatingOverlayView.tsx` 增加有界重试（最多 8 次 × 150 ms ≈ 1.2 s），成功/隐藏/折叠/切会/卸载立即停止 | `PASS`（`m28-watch-reopen.test.tsx`） |
| R3 (P2) | 定位后新版 Worker 投影反复重置筛选并抢回焦点 | `TrackingPanel.tsx` 以 `${watchId}:${seq}:${topicId}` 单次消费 `focusTopicRequest`，切会/清空重置 | `PASS`（`m28-watch-reopen.test.tsx`） |
| R3 | 停录测试手动 `resetAll()` | `m28-fe-005.test.tsx` `W28-11-02` 改为调用应用通过 `registerWatchTap` 注册的真实 `onStatus({ state: 'idle' })` 回调验证清空 | `PASS`（`m28-fe-005.test.tsx`） |

## 2. 双版本（Python 3.11 + 3.13）严格验收实测数据

| 指标 | `cp311`（`w28-r3-cp311-run1`） | `cp313`（`w28-r3-cp313-run1`） |
|---|---|---|
| `smoke_ok` / `ordinary_legacy_smoke`（含 `sherpa_onnx`） | `true` / `true`（`rc=0`） | `true` / `true`（`rc=0`） |
| 预检负例（`--run-negatives`） | **7/7 PASS** | **7/7 PASS** |
| `missing_dep` 原生不含 `_internal/langgraph/checkpoint/memory` | `true`（零手工剔除） | `true`（零手工剔除） |
| `W28-12-01..06`（含 `404`/`503` 降级） | **6/6 PASS** | **6/6 PASS** |
| 体积增量（≤ 50 MiB） | `+10.83 MiB` | `+10.79 MiB` |
| 冷启动中位（ord / cand，≤ +10%） | `3266.18 / 3308.93 ms`（**`+1.31%`**） | `3054.11 / 3008.19 ms`（**`-1.50%`**） |
| `W28-13-01` 3 轮 p95（≤ 500 ms） | `0.2117 / 0.2207 / 0.2441 ms` | `0.2292 / 0.2395 / 0.2314 ms` |
| `W28-13-02` 真实 `ExplainService` + 并发 `watchReducer`（并发/3段/4段/标记） | `2 / false / true / 合并解释` | `2 / false / true / 合并解释` |
| `W28-13-02` 投影事件 / 重复过滤 | `132` / `66` | `132` / `66` |
| `W28-13-02` 首帧 TTFT p95（off / on，≤ +10%） | `175.57 / 174.97 ms`（**`-0.34%`**） | `173.12 / 169.72 ms`（**`-1.97%`**） |
| `W28-13-04` 真实 24 组 DOM 矩阵（全控件可聚焦） | **24/24 PASS** | **24/24 PASS** |
| `W28-13-05` 故障注入与真实 `onStatus(idle)` 停录回归 | `PASS` | `PASS` |
| `check_results.py --mutations --expected-gate-sha` | `ok: true`（**17/17** 检出） | `ok: true`（**17/17** 检出） |
| 第三轮 `REPRO.md` 报告混用/缺项/删 SHA 负例 | **12/12 拦截** | **12/12 拦截** |
| `check_distribution.py` | `ok: true` | `ok: true` |

> **归档证据**：[smoke_cp311.json](smoke_cp311.json) · [smoke_cp313.json](smoke_cp313.json) · [prepare_cp311.json](prepare_cp311.json) · [prepare_cp313.json](prepare_cp313.json) · [results_cp311.json](results_cp311.json) · [results_cp313.json](results_cp313.json) · [check_results_cp311.json](check_results_cp311.json) · [check_results_cp313.json](check_results_cp313.json) · [distribution_cp311.json](distribution_cp311.json) · [distribution_cp313.json](distribution_cp313.json) · [electron_e2e.json](electron_e2e.json)

## 3. 常规回归与诚实边界

- **本地通过**：`check-architecture.py`（5/5）、`tools` 单测（50/50）、`typecheck`、M28 前端全部 **9/9 文件（69/69 用例）**、`frontend run build`、`electron-e2e`（含隐藏/重开换新 `link` + 普通构建还原 4 包零泄漏）。
- **并发抖动说明**：在机器并行运行 `vite build` / Electron E2E 时背压与冷启动尾延迟会受 Windows NTFS/调度抖动影响；本报告全部性能与冷启动数据均在空闲状态实测采集（并发 `watchReducer` 额外 3 次连续空闲复测结果为 `-1.38%` / `-32.12%` / `-3.81%`）。
- **诚实边界**：`W28-13-02` 使用确定性异步假流式 LLM（非真实云端计费模型）；`W28-13-04` 为 jsdom 组件渲染（未做真实 OS DPI 截图与窗口遮挡目检）；未触碰真实用户 SQLite 数据库、真实 WASAPI/ASR 实况会议、生产开关开启或签名发行。
