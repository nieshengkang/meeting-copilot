# M28-QA-002 Verification — 独立回归门禁、背压对照与分发隔离检查

- **日期**：2026-12-28
- **分支 / 工作树**：`feat/wave28-batch4` (`F:/chongwu-projects/meeting-copilot-w28-b4`)
- **白名单文件**：
  - `e2e/w28_gate.py`（新增）
  - `tools/eval/w28/check_results.py`（新增）
  - `tools/eval/w28/check_distribution.py`（新增）

## 验证命令与精确指标

### 1. `cp311`（`manifest_cp311_r2.json`）
- `e2e/w28_gate.py --all`：**`rc=0`，`W28-13-01..06` 全 PASS**
  - `W28-13-01`（`synthetic_perf_node`，6 题 × 1,000 条含 100 重复 + 50 更正，预热后 3 轮）：
    - Round 1：`p50 = 0.0044 ms`, `p95 = 0.2053 ms`, `dup_refs = 0`, `missed_corrections = 0`
    - Round 2：`p50 = 0.0033 ms`, `p95 = 0.2015 ms`, `dup_refs = 0`, `missed_corrections = 0`
    - Round 3：`p50 = 0.0036 ms`, `p95 = 0.2125 ms`, `dup_refs = 0`, `missed_corrections = 0`
  - `W28-13-02`（`synthetic_ab_model`）：最大并发 `2` 流；3 段积压未合并（`false`），4 段积压合并并标「合并解释」（`true`）；首帧 `p95` `10.0036 ms -> 10.0031 ms`（增幅 `-0.0%`，≤10%）。
  - `W28-13-03`（`frozen_windows_onedir`）：`ordinary 10/10`（`2966.7 ms`）、`candidate 10/10`（`3045.92 ms`）、增幅 **`+2.67%`**、增量 **`+10.83 MiB`**。
  - `W28-13-04`（`synthetic_dom_audit`）：24 组（4 场景 × 3 视口 × 2 缩放）结构记录完整。
  - `W28-13-05`（`frozen_fault_injection`）：stale `409` / restart `404` / cancel & empty 干净收尾。
  - `W28-13-06`（`offline_gate_and_frozen_fallback`）：`check-architecture.py` 5/5、`check_fixtures.py --mutations` 4/4、`w28_watch_windows.cjs` `6/6 & bundles_checked=4`、普通包 `404` 回退全绿。
- `tools/eval/w28/check_results.py --mutations`：**`ok: true`（`rc=0`）**，独立重算分位与增幅一致，3/3 篡改变异（`tamper_p95`、`delete_scenario`、`disguise_real`）全部检出。
- `tools/eval/w28/check_distribution.py`：**`ok: true`（`rc=0`）**，普通包 TOC/文件零泄漏、候选包仅 PYZ 含 `_w28_build_flags` 且排除 `probe`、Electron 4 个普通包零 `w28:watch-` / `W28_AGENT_BUILD=true` 泄漏。

### 2. `cp313`（`manifest_cp313_r2.json`）
- `e2e/w28_gate.py --all`：**`rc=0`，`W28-13-01..06` 全 PASS**
  - `W28-13-01` 3 轮：`p95 = 0.1944 / 0.1966 / 0.1950 ms`（全 ≤500 ms，0 重复，0 漏更正）
  - `W28-13-02`：最大 2 流，3 段不合并 / 4 段合并，首帧 `p95` `10.0018 -> 10.0015 ms`（`-0.0%`）
  - `W28-13-03`：`ordinary 10/10`（`2835.59 ms`）、`candidate 10/10`（`2783.60 ms`）、增幅 **`-1.83%`**、增量 **`+10.79 MiB`**
- `tools/eval/w28/check_results.py --mutations`：**`ok: true`（`rc=0`）**，3/3 变异检出。
- `tools/eval/w28/check_distribution.py`：**`ok: true`（`rc=0`）**。

### 3. 全量前端回归
- `npm --prefix frontend test`：**100/101 文件、1199/1200 用例通过**；唯一并发 5s 超时 `tests/wave27HistoryReview.test.tsx` 单跑通过 **9/9（`9.47s`, `rc=0`）**。

## 诚实边界说明（Mock vs Real）
- `W28-13-01` 为 Node/esbuild 离线合成性能基准；`W28-13-02` 为确定性背压调度 A/B 模型；`W28-13-04` 为 24 组结构化审计清单（非真实 Electron 截屏）。
- 以下真实环境项仍显式标记为 **`UNVERIFIED_REAL`**：真实 WASAPI/ASR 采集与实时会议、真实 Electron 多窗 GUI 中继（`W28-10-06`）、`W28_WATCH_RELAY_BUILD=true` 候选 preload 专包构建、真实用户 SQLite 数据库、以及生产开关启用。
