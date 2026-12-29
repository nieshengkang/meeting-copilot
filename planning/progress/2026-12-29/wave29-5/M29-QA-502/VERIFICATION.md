# M29-QA-502 验证报告（Round 2 加固版：真实入口、受控客户端、双 ABI 冻结矩阵与严格评分器）

- **工作树 / 分支**：`F:/chongwu-projects/meeting-copilot-w29-5-b4`（`feat/wave29-5-batch4`）
- **基线 / Stage 4 签审前驱**：基于 `feat/wave29-5-batch3@0e0322c6e2a78568a133992b217781c08e730ffd`（PR #177 CI 7/7 适用项 PASS，暂未合入）；`DEV-IV` 签审提交（`target_sha`）为 `1da2196d8325bb13bcbc2cca3dc64e387d307e79`
- **门禁代码提交（干净树实跑）**：`af3ebee6e502d13592842507676a3079220f39e4`（Round 2 加固 `B1–B4`/`H1–H3`/Medium 1–7）→ `9d364126ebf4119d26069a548c79813b958090a2`（修复 `schema_migrations` `MAX(version)` 与 `meeting/ExplainCardStream.tsx` 路径）；双 ABI 报告内记录的 `gate_code_sha` 均为 **`9d364126ebf4119d26069a548c79813b958090a2`**（与 `HEAD` 一致，非脏树运行）
- **隔离冻结构建目录（仓外）**：`F:/chongwu-projects/.w29-5-b4-scratch/builds/{cp313,cp311}/{ordinary,w28_only,w29_candidate,missing_dep,probe}`（沿用已构建 10 份产物，零重编、零污染仓内目录）
- **白名单新增文件（零修改产品源码、打包脚本、既有门禁或输入金标）**：
  - `e2e/w29_5_gate.py`
  - `tools/eval/w29_5/check_results.py`
  - `tools/test_w29_5_results.py`
- **归档证据文件**：
  - `manifest_cp313.json` · `results_cp313.json`
  - `manifest_cp311.json` · `results_cp311.json`
- **输入 / 金标哈希（LF 归一化 SHA-256）**：
  - `cases_sha256`：`71cf13b0658450d0a0ff63dd830443c507cbdf0009872d73e4a12f223f402bfe`
  - `expected_sha256`：`d38f1f396ce701234ba21ee0f68f4c16667e866281f48d2f33e0873c990aaf07`

## 验收矩阵（`W29-57-01` ～ `W29-57-04`）

| 编号 | `cp313` | `cp311` | `evidence_mode` & 摘要 |
|---|---|---|---|
| `W29-57-01` | PASS | PASS | `real_create_app_real_client_real_langgraph_synthetic_db`：真实 `create_app`（`127.0.0.1:0` + 隔离临时 SQLite + 真实 LangGraph）经 `esbuild` 打包的真实 `LocalCoreApiClient`（包装 `fetchFn` 记录真实 HTTP 状态、`Cache-Control` 与操作集合）跑通 `prepare` 与 `audit` 全部 7 操作（含 `[7]`、`120` 条 `[120]`、`[121]` `422`、弱线索 `4` `422`、空核查 `422`、`>65,536 B` `413`）；在 `_audit_scope_verifier` 挂载非侵入计数器并通过 `/__gate_audit_reads` 实测 `reselect`/`cancel` 均 `0` 复读；获取真实 `pause_id` 后经 `cancel`→`release`→`POST .../resume` 实测返回 `404 NOT_FOUND`；延迟 `v3` 响应在 `v4` 进入 `WAITING_INPUT` 后才释放，实测 `v3_v4_race_isolated: true`；可控时钟负例独立分列（`410`/`504`/`500`/`503`/`429` 不耗票不续期、`GET 200 EXPIRED` 无票无结果） |
| `W29-57-02` | PASS | PASS | `frozen_onedir_dual_abi_matrix`：双 ABI 各自验证 5 个隔离冻结产物（启动前校验 manifest 与各变体 `exe_sha256` 互异、`isolation_root` 不在仓内）+ `j4_isolated`（传入 `forbidden_roots=[REPO_ROOT]`，实测 `W28+J4`/`W29+J4` 均抛 `ConfigError`，独立 J4 暴露 `0` Agent 路由）+ 缺变体负例拒绝 + 严格 fail-closed PYZ TOC 扫描（`ordinary` 扫 `app.agent`/`langgraph`，`w28_only` 扫 `app.agent.audit`/`app.agent.tasks.audit`/`app.agent.tasks`，均记录 `pyz_toc_count > 0`）+ 10× 交叉冷启实测（`check_results.py` 独立重算中位数与增幅） |
| `W29-57-03` | PASS | PASS | `real_runner_silent_eviction_and_isolated_fault_subprocess`：100 个合成会话按每组 `50` 轮换，末会话获取真实 `pause_id` 后取消并静默逐出，`active/retained/dedup/session_index/active_timer` 全归零且真实 `resume_audit_task`/`release_task` 均返 `404 NOT_FOUND`；64 条满载第 65 条 `429 AGENT_CAPACITY`，TTL 后实测创建返回 `201`；**两个独立**隔离故障子进程分别验证 `aclose` 返 `False` 与抛异常均返 `503`、`GET=FAILED`、`disabled=true`、`active_count=1`、后续 `create_task` 仍返 `503`、零哨兵泄露；双本地 HTTP 陷阱（追踪 + LLM）均为 `0`；全表行级 + `data_dir` 文件指纹零写入（`agent_db_writes: 0`），真实 `schema_migrations MAX(version) == 8` |
| `W29-57-04` | PASS | PASS | `same_run_overlapping_real_realtime_stop_explain_service_and_watch_reducer_mock_llm`：同进程同 `run_id` 自然单调时钟（零篡改时间戳），`create_app(..., feature_flags=FeatureFlags(mock_providers=True))` 启动真实 `RealtimeService.handle_control(action="start", source_mode="mock")`，图阻塞区间内重叠运行真实 `ExplainService` 背压（最大 2 路、3 段不合并、4 段合并并校验 `frontend/src/components/meeting/ExplainCardStream.tsx` 含「合并解释」）并先于图解除阻塞完成真实 `handle_control(action="stop")`（`stop_recording_final_state: "idle"`）；`watchReducer.ts` 1,000 事件 `p95` 远低于 `500 ms`、零重复引用与漏更正；诚实标注 `desktop_gui_cold_start: "NOT_EXECUTED"` |

## 双 ABI 实测关键指标

| 指标 | `cp313`（Python 3.13.14） | `cp311`（Python 3.11.16） | 阈值 / 说明 |
|---|---|---|---|
| `audio_devices_enum_count` | `6` | `6` | 只读 `/api/v1/audio/devices`（`inputs`+`outputs`） |
| `ordinary` PYZ TOC 模块数 / 污染 | `2419` / `agent=false, lg=false` | `2443` / `agent=false, lg=false` | fail-closed 扫描 |
| `w28_only` PYZ TOC 模块数 / 污染 | `3392` / `audit=false` | `3416` / `audit=false` | 含 `app.agent.tasks.audit` |
| `w28_only` `/capabilities` `Cache-Control` | `no-store` | `no-store` | 真实响应头记录并校验 |
| `ordinary` 包体（字节） | `568,495,679` | `571,725,601` | 基线 |
| `w28_only` 包体增量 | `+9,791,877`（`+9.34 MiB`） | `+9,824,447`（`+9.37 MiB`） | `≤ 50 MiB` |
| `w29_candidate` 包体增量 | `+9,801,229`（`+9.35 MiB`） | `+9,834,114`（`+9.38 MiB`） | `≤ 50 MiB` |
| `missing_dep` / `probe` 包体 | `578,231,714` / `99,725,656` | `581,493,647` / `103,048,004` | 故障关闭 / 独立探针 |
| 10× 冷启中位（`ordinary`/`w28`/`w29`） | `3913.02` / `3893.39` / `3838.34 ms` | `4403.66` / `4273.20` / `4231.28 ms` | 交叉实测，评分器独立重算 |
| 冷启中位增幅（`w28` / `w29`） | `-0.50%` / `-1.91%` | `-2.96%` / `-3.91%` | `≤ +10%` |
| `reselect`/`cancel` 源复读数 | `0` / `0` | `0` / `0` | `_audit_scope_verifier` 实测计数 |
| `tracing_outbound_hits` / `llm_outbound_hits` | `0` / `0` | `0` / `0` | 双独立本地 HTTP 陷阱 |
| `agent_db_writes` / `schema_version` | `0` / `8` | `0` / `8` | 全表行指纹 + `schema_migrations MAX(version)` |
| `stop_recording_final_state` | `idle` | `idle` | 真实 `RealtimeService.handle_control("stop")` |
| `explain_backpressure` | `max=2, b3=false, b4=true, "合并解释"` | `max=2, b3=false, b4=true, "合并解释"` | 真实 `ExplainService` + 源码标签校验 |
| 同轮重叠时间线（ms） | `369.034 < 379.928 < 1795.646 < 1874.646 < 1888.509` | `365.82 < 380.153 < 1488.895 < 1555.786 < 1567.424` | 自然单调时钟，停录完成先于图解除 |
| `watchReducer.ts` 1,000 事件 `p95` | `0.2244 ms`（`dup=0, missed=0`） | `0.4130 ms`（`dup=0, missed=0`） | `≤ 500 ms` |
| `legacy_cold_start_ms` | `2031.22 ms` | `451.67 ms` | 无 Agent 模式实测 |
| `check_results.py --mutations` | `30/30 detected (PASS)` | `30/30 detected (PASS)` | 含重复键/精确路径泄漏/SHA 绑定/冷启重算 |

## Round 1 评审问题闭环对照

- **`B1`**：改用真实 `create_app(..., feature_flags=FeatureFlags(mock_providers=True))` + `RealtimeService.handle_control("start"/"stop")`，`merge_label` 由真实 `ExplainService` 的 `m4` 与 `frontend/src/components/meeting/ExplainCardStream.tsx` 检查导出，移除所有 `+0.01 ms` 人为时间改写（改用自然 `asyncio.sleep(0.005)`）。
- **`B2`**：`_pyz_toc_names` 出错或空 TOC 立即抛错，输出 `pyz_toc_count`，`w28_only` 增扫 `app.agent.tasks.audit` / `app.agent.tasks`。
- **`B3`**：移除所有硬编码结果；真实记录 `reselect`/`cancel` verifier 计数、双 HTTP 陷阱（追踪 + LLM）、客户端真实 HTTP `status`/`Cache-Control`/ops、`post_ttl_create_status`、`error_code`、`ticket_renewed` 与 `W295-C34`。
- **`B4`**：`W29-57-01` 释放检查与 `W29-57-03` 末会话静默逐出均先取得真实 `pause_id`、执行取消，再实际调用 `resume` 验证返回 `404 NOT_FOUND`。
- **`H1`**：`check_results.py` 改为精确点分路径白名单 `_ALLOWLIST_EXACT_PATHS`，同时扫描 dict key 与 value，大小写不敏感匹配 hex32 与未白名单 hex64。
- **`H2`**：`load_json_strict` 用 `object_pairs_hook` 拒绝重复 JSON 键；`_reconcile_cases` 校验 `cache_control`；新增 `--expected-gate-sha` / `--expected-base-sha` / `--expected-target-sha`；四场景全部使用精确 `EXACT_EVIDENCE_MODES` 白名单。
- **`H3`**：`v3_v4_race_isolated` 使用真实延迟屏障，在 `v4` 进入 `WAITING_INPUT` 后才释放 `v3`；`_db_full_fingerprint` 改为全表行哈希 + `data_dir` 文件清单 + 真实 `schema_migrations MAX(version)`。
- **Medium 1–7**：评分器独立重算冷启中位数（`±0.05 ms`）与增幅（`±0.001`）；突变集扩充至 `30/30`；运行前强制校验 manifest 与输入/金标 SHA；`/api/v1/audio/devices` 改为读取 `inputs`+`outputs`（实测 `6`）；两类 `aclose` 故障拆分为两个独立子进程并均验证后续 `create_task -> 503`；先提交门禁脚本再在干净树运行以绑定精确 `gate_code_sha`；下方明确说明 `G3` 留待 `M29-QA-503`。

## 实测命令与结果

1. G1 三环境单元测试（`af3ebee` 前工作树，随后仅 `e2e/w29_5_gate.py` 做了 2 处路径/表名修复并提交 `9d36412`）：
   - `cp313`：`pytest -q tools/test_w29_5_results.py tools/test_w29_5_cases.py` → `10 passed in 9.63s`（`EXIT=0`）
   - `cp311`：`pytest -q tools/test_w29_5_results.py tools/test_w29_5_cases.py` → `10 passed in 11.47s`（`EXIT=0`）
   - `backend/.venv`：`pytest -q tools/test_w29_5_results.py tools/test_w29_5_cases.py` → `10 passed, 1 warning in 7.42s`（`EXIT=0`）
2. `tools/check-architecture.py` → `PASSED: 5 checked rule(s), 0 skipped, 0 violations.`（`EXIT=0`）
3. `tools/eval/w29_5/check_cases.py --mutations` → `w29_5 check_cases: PASS (errors=0)`；`21/21 detected (PASS)`（`EXIT=0`）
4. 双 ABI 门禁（基于干净提交 `9d364126ebf4119d26069a548c79813b958090a2`）：
   - `cp313`：`python -X utf8 e2e/w29_5_gate.py --all --manifest manifest_cp313.json --report results_cp313.json` → `w29_5_gate: PASS (abi=cp313)`（`EXIT=0`）
   - `cp313`：`python -X utf8 tools/eval/w29_5/check_results.py --manifest manifest_cp313.json --results results_cp313.json --mutations --expected-gate-sha 9d364126ebf4119d26069a548c79813b958090a2 --expected-base-sha 0e0322c6e2a78568a133992b217781c08e730ffd --expected-target-sha 1da2196d8325bb13bcbc2cca3dc64e387d307e79` → `PASS (errors=0)`；`30/30 detected (PASS)`（`EXIT=0`）
   - `cp311`：`python -X utf8 e2e/w29_5_gate.py --all --manifest manifest_cp311.json --report results_cp311.json` → `w29_5_gate: PASS (abi=cp311)`（`EXIT=0`）
   - `cp311`：`python -X utf8 tools/eval/w29_5/check_results.py --manifest manifest_cp311.json --results results_cp311.json --mutations --expected-gate-sha 9d364126ebf4119d26069a548c79813b958090a2 --expected-base-sha 0e0322c6e2a78568a133992b217781c08e730ffd --expected-target-sha 1da2196d8325bb13bcbc2cca3dc64e387d307e79` → `PASS (errors=0)`；`30/30 detected (PASS)`（`EXIT=0`）

## 环境与边界诚实说明
- **真实 vs 合成/替代边界**：本轮使用真实 `create_app`、真实 `LocalCoreApiClient`、真实 `LangGraph`、真实 `RealtimeService.handle_control`（`mock_providers=True`）、真实 `ExplainService`（Mock LLM）、真实 `watchReducer.ts` 与真实 PyInstaller 双 ABI 冻结可执行文件；数据与会议材料均为隔离合成数据（`synthetic_only: true`、`not_b3_holdout: true`、`real_user_data_linkage: "NONE"`）。
- **`desktop_gui_cold_start`**：未拉起 Electron GUI 窗口，诚实标注 **`NOT_EXECUTED`**。
- **`G3` 上游回归说明**：`G3` 上游全量回归命令与独立重放、回退演练及 `HANDOFF.md` 归入 **`M29-QA-503`**，待本卡获 **`建议通过`** 后执行。
- **未执行真实声卡 / 云端 Key / `CCR-030 B3` 留出资料 / `M29-QA-503` 独立重放**。

## 回退方案
- 删除 `e2e/w29_5_gate.py`、`tools/eval/w29_5/check_results.py`、`tools/test_w29_5_results.py` 及本证据目录即可完整回退，零影响既有产品与验证链。
