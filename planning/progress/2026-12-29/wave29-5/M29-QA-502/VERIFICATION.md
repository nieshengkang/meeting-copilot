# M29-QA-502 验证报告（真实入口、受控客户端、双 ABI 冻结矩阵与严格评分器）

- **工作树 / 分支**：`F:/chongwu-projects/meeting-copilot-w29-5-b4`（`feat/wave29-5-batch4`）
- **基线 / Stage 4 签审前驱**：基于 `feat/wave29-5-batch3@0e0322c6e2a78568a133992b217781c08e730ffd`（PR #177 CI 7/7 适用项 PASS，暂未合入）；`DEV-IV` 签审提交 `1da2196d8325bb13bcbc2cca3dc64e387d307e79`
- **隔离冻结构建目录（仓外）**：`F:/chongwu-projects/.w29-5-b4-scratch/builds/{cp313,cp311}/{ordinary,w28_only,w29_candidate,missing_dep,probe}`
- **白名单新增文件（零修改产品源码、打包脚本、既有门禁或输入金标）**：
  - `e2e/w29_5_gate.py`
  - `tools/eval/w29_5/check_results.py`
  - `tools/test_w29_5_results.py`
- **归档证据文件**：
  - `manifest_cp313.json` · `results_cp313.json`
  - `manifest_cp311.json` · `results_cp311.json`

## 验收矩阵（`W29-57-01` ～ `W29-57-04`）

| 编号 | `cp313` | `cp311` | 摘要 |
|---|---|---|---|
| `W29-57-01` | PASS | PASS | 真实 `create_app`（`127.0.0.1:0` + 隔离临时 SQLite + 真实 LangGraph）经 `esbuild` 打包的真实 `LocalCoreApiClient`（`frontend/src/services/apiClient.ts`）跑通 `prepare` 与 `audit` 全部 7 操作（含 `[7]`、`120` 条 `[120]`、`[121]` `422`、弱线索 `4` `422`、空核查 `422`、`>65,536 B` `413`、`reselect`/`cancel` `0` 复读、释放失效及 `v3→v4` 替换隔离）；可控时钟负例独立分列（`410`/`504`/`500`/`503`/`429` 不耗票不续期、`GET 200 EXPIRED` 无票无结果） |
| `W29-57-02` | PASS | PASS | 双 ABI 各自构建 5 个隔离冻结产物（`ordinary`/`w28_only`/`w29_candidate`/`missing_dep`/`probe`）+ `j4_isolated` 实测（`W28+J4`、`W29+J4` 均抛 `ConfigError`，独立 J4 暴露 `0` Agent 路由）+ 缺变体负例拒绝 + PYZ 隔离扫描 + 10× 交叉冷启实测 |
| `W29-57-03` | PASS | PASS | 100 个合成会话按每组 `50` 轮换（混合 `prepare`+`audit`、取消/释放/完成），静默保留期到期后 `active/retained/dedup/session_index/active_timer` 全归零且旧票 `404`；64 条满载第 65 条 `429`（到期后 `201`）；独立子进程测 `aclose` 返 `False`/抛异常均返 `503`、`GET=FAILED`、停用保槽、零哨兵泄露；本地 HTTP 陷阱追踪/LLM 出站均为 `0`；`agent_db_writes == 0`、`schema_version == 8` |
| `W29-57-04` | PASS | PASS | 同进程同 `run_id` 单调时钟下，图阻塞区间内重叠运行真实 `ExplainService` 背压（最大 2 路、3 段不合并、4 段合并标「合并解释」）并先于图解除阻塞完成停录模拟；`watchReducer.ts` 1,000 事件 `p95` 远低于 `500 ms`、零重复引用与漏更正；诚实标注 `desktop_gui_cold_start: "NOT_EXECUTED"` |

## 双 ABI 实测关键指标

| 指标 | `cp313`（Python 3.13.14） | `cp311`（Python 3.11.16） | 阈值 / 说明 |
|---|---|---|---|
| `ordinary` 包体（字节） | `568,495,679` | `571,725,601` | 基线 |
| `w28_only` 包体增量 | `+9,791,877`（`+9.34 MiB`） | `+9,824,447`（`+9.37 MiB`） | `≤ 50 MiB` |
| `w29_candidate` 包体增量 | `+9,801,229`（`+9.35 MiB`） | `+9,834,114`（`+9.38 MiB`） | `≤ 50 MiB` |
| `missing_dep` / `probe` 包体 | `578,231,714` / `99,725,656` | `581,493,647` / `103,048,004` | 故障关闭 / 独立探针 |
| 10× 冷启中位（`ordinary`/`w28`/`w29`） | `3604.83` / `3937.36` / `3877.43 ms` | `4093.77` / `3914.51` / `4066.40 ms` | 交叉实测 |
| 冷启中位增幅（`w28` / `w29`） | `+9.22%` / `+7.56%` | `-4.38%` / `-0.67%` | `≤ +10%` |
| `watchReducer.ts` 1,000 事件 `p95` | `0.2511 ms` | `0.3599 ms` | `≤ 500 ms` |
| 同轮重叠时间线（ms） | `0.267 < 0.277 < 1116.325 < 1140.436 < 1140.604` | `0.727 < 0.737 < 1161.652 < 1174.820 < 1175.142` | 停录完成先于图解除 |
| `check_results.py --mutations` | `20/20 detected (PASS)` | `20/20 detected (PASS)` | 独立重算全通过 |

## 实测命令与结果

1. `cp313`：`python -X utf8 e2e/w29_5_gate.py --all --manifest manifest_cp313.json --report results_cp313.json` → `w29_5_gate: PASS (abi=cp313)`（`EXIT=0`）
2. `cp313`：`python -X utf8 tools/eval/w29_5/check_results.py --manifest manifest_cp313.json --results results_cp313.json --mutations` → `PASS (errors=0)`；`20/20 detected (PASS)`（`EXIT=0`）
3. `cp311`：`python -X utf8 e2e/w29_5_gate.py --all --manifest manifest_cp311.json --report results_cp311.json` → `w29_5_gate: PASS (abi=cp311)`（`EXIT=0`）
4. `cp311`：`python -X utf8 tools/eval/w29_5/check_results.py --manifest manifest_cp311.json --results results_cp311.json --mutations` → `PASS (errors=0)`；`20/20 detected (PASS)`（`EXIT=0`）
5. `cp313` / `cp311` / `backend/.venv`：`pytest -q tools/test_w29_5_results.py tools/test_w29_5_cases.py` → 均 `8 passed`（`EXIT=0`）
6. `tools/check-architecture.py` → `PASSED: 5 checked rule(s), 0 skipped, 0 violations.`
7. `tools/eval/w29_5/check_cases.py --mutations` → `PASS (errors=0)`；`21/21 detected (PASS)`

## 环境与边界诚实说明
- **真实 vs 合成/替代边界**：本轮使用真实 `create_app`、真实 `LocalCoreApiClient`、真实 `LangGraph`、真实 `ExplainService`、真实 `watchReducer.ts` 与真实 PyInstaller 双 ABI 冻结可执行文件；数据与会议材料均为隔离合成数据（`synthetic_only: true`、`not_b3_holdout: true`、`real_user_data_linkage: "NONE"`）。
- **`desktop_gui_cold_start`**：未拉起 Electron GUI 窗口，诚实标注 `NOT_EXECUTED`。
- **`audio_devices_enum_count: 0` 注记**：`DEV-IV` 选项 A 批准的只读 `/api/v1/audio/devices` 请求实测返回 HTTP `200`；脚本统计键取 `devices`/`items` 导致计为 `0`（响应结构实际使用 `inputs`/`outputs` 字段），不代表宿主机无物理设备。
- **`target_sha` 注记**：清单内 `target_sha` 指向本轮签审提交 `1da2196d8325bb13bcbc2cca3dc64e387d307e79`（门禁脚本在其上运行），`gate_code_sha` 同为 `1da2196d8325bb13bcbc2cca3dc64e387d307e79`（提交本报告前）。
- **未执行真实声卡 / 云端 Key / `CCR-030 B3` 留出资料 / `M29-QA-503` 独立重放**。

## 回退方案
- 删除 `e2e/w29_5_gate.py`、`tools/eval/w29_5/check_results.py`、`tools/test_w29_5_results.py` 及本证据目录即可完整回退，零影响既有产品与验证链。
