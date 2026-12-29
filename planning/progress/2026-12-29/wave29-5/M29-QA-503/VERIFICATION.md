# M29-QA-503 独立重放、回退演练与 Wave 30 交接验证报告

- **执行日期**：`2026-12-29`
- **角色与独立性**：独立 QA（未参与任何 Wave 29.5 实现、合成夹具、金标预期或评分器编写）
- **工作树 / 分支**：`F:\chongwu-projects\meeting-copilot-w29-5-b4`（`feat/wave29-5-batch4`）
- **移交前驱 `HEAD`（`M29-QA-502` 交接 SHA）**：`566afa0ecbe193251d1971edcead37c7923abd6c`
- **Batch III `BASE`**：`0e0322c6e2a78568a133992b217781c08e730ffd`（`PR #177` **暂未合入**）
- **Stage 4 `DEV-IV` `target_sha`**：`1da2196d8325bb13bcbc2cca3dc64e387d307e79`
- **Wave 29 代码集成基线**：`3a87cf3606f7b6cfb12085f9c3388bddae399afa`
- **仓外只读冻结构建目录**：`F:\chongwu-projects\.w29-5-b4-scratch\builds\{cp313,cp311}\{ordinary,w28_only,w29_candidate,missing_dep,probe}`（零重编、零改动）
- **全新独立重放目录**：`F:\chongwu-projects\.w29-5-qa503-scratch\`
- **严格白名单产物**：
  - `planning/ccr/CCR-037/HANDOFF.md`
  - `planning/progress/2026-12-29/wave29-5/M29-QA-503/VERIFICATION.md`
  - `planning/progress/2026-12-29/wave29-5/M29-QA-503/replay_summary.json`
  - `planning/progress/2026-12-29/wave29-5/M29-QA-503/w30_simulation_summary.json`

## 1. 环境与证据边界声明（严格分离）

| 字段 | 值 | 说明 |
|---|---|---|
| `synthetic_only` | `true` | 全部任务案例、对照预期、100 会话轮换与 Wave 30 模拟均为合成数据 |
| `not_b3_holdout` | `true` | 不计入 `CCR-030 B3` 真实留出评测 |
| `real_user_data_linkage` | `"NONE"` | 零读取、零写入 `%APPDATA%\Meeting Copilot` 或真实用户库 |
| `desktop_gui_cold_start` | `"NOT_EXECUTED"` | 未启动真实 Electron GUI 窗口 |
| 真实声卡 / 云端 Key | `NOT_EXECUTED` | 本波未获 `REAL` / `RELEASE` 授权 |
| 冻结 `.exe` 重编 | `false` | 全部 10 份冻结产物以只读方式复算 SHA-256 并重放 |

## 2. G0 — 基线、四表内存校验与上游 7 卡（28 项）复核

| 检查项 | 命令 / 方式 | 结果 |
|---|---|---|
| `HEAD` / 分支 / 洁净工作树 | `git rev-parse HEAD` / `git status --short` | `566afa0ecbe193251d1971edcead37c7923abd6c` / `feat/wave29-5-batch4` / 洁净（`EXIT=0`） |
| 差异白名单 | `git diff --name-only 0e0322c..566afa0` | 仅 12 文件，严格落于 `DEV-IV` 签审（`OPEN_DECISIONS.md`、`APPROVAL.md`、`APPROVALS.csv`）与 `M29-QA-502` 白名单（`EXIT=0`） |
| 合同四表正例（内存 Python，不落盘） | `TASKS/ACCEPTANCE/FILES/APPROVALS.csv` 交叉校验 | `PASS`：4 批、8 卡、32 项（每卡 4）、30 人时、21 唯一路径、22 卡-路径边；20 路径在 `HEAD` 存在，仅 `planning/ccr/CCR-037/HANDOFF.md` 缺失；无环拓扑排序；唯一共享路径 `backend/app/agent/runner.py` 严格串行 `M29-BE-502 → M29-BE-503`（`EXIT=0`） |
| 合同四表 4 项负例变异 | 删除 `DEV-IV` 签审行 / 伪造 `runner.py` blob / 制造依赖自环 / 使 `runner.py` 双写手并行 | **`4/4 DETECTED`**（`MISSING_APPROVALS_['DEV-IV']`、`BLOB_MISMATCH`、`SELF_LOOP`+`CYCLE_DETECTED`、`WRITER_ORDER_VIOLATION`） |
| 上游 7 卡 `VERIFICATION.md` + `REVIEW.md` | 检查 `M29-GOV-501`、`M29-QA-501`、`M29-BE-501`、`M29-FE-501`、`M29-BE-502`、`M29-BE-503`、`M29-QA-502` | **7/7 齐全**，最终结论均为 **`建议通过`**，开放 `Blocking / High` 均为 **`0`**，完整覆盖 `W29-51-01`..`W29-57-04`（28 项） |

## 3. G1 — 集成单元、契约与前端构建门禁

| 序号 | 环境 | 命令 | 结果 / 计数 | 退出码 |
|---|---|---|---|---|
| G1.1 | `cp313` | `python -X utf8 tools/check-architecture.py` | `PASSED: 5 checked rule(s), 0 skipped, 0 violations` | `0` |
| G1.2 | `cp313` | `python -X utf8 tools/eval/w29/check_fixtures.py --root e2e/fixtures/w29 --mutations` | `ok: true`，`12/12` 变异检出 | `0` |
| G1.3 | `cp313` | `python -X utf8 tools/eval/w29_5/check_cases.py --mutations` | `PASS (errors=0)`，`21/21` 变异检出 | `0` |
| G1.4a | `cp313` | `pytest -q tools/test_w29_5_cases.py tools/test_w29_5_results.py` | `10 passed in 12.08s` | `0` |
| G1.4b | `cp311` | `pytest -q tools/test_w29_5_cases.py tools/test_w29_5_results.py` | `10 passed in 19.27s` | `0` |
| G1.4c | `backend/.venv`（无 `langgraph`） | `pytest -q tools/test_w29_5_cases.py tools/test_w29_5_results.py` | `10 passed, 1 warning in 12.73s` | `0` |
| G1.5a | `cp313` | `pytest -q backend/tests/test_m28_be_001.py ... test_m29_be_001.py -rs` | `44 passed in 28.74s`（0 skipped） | `0` |
| G1.5b | `cp311` | `pytest -q backend/tests/test_m28_be_001.py ... test_m29_be_001.py -rs` | `44 passed in 48.48s`（0 skipped） | `0` |
| G1.6a | `cp313` | `pytest -q backend/tests/test_m29_be_501.py ... test_m29_be_503.py -rs` | `21 passed in 20.72s`（0 skipped） | `0` |
| G1.6b | `cp311` | `pytest -q backend/tests/test_m29_be_501.py ... test_m29_be_503.py -rs` | `21 passed in 31.85s`（0 skipped） | `0` |
| G1.7 | `cp313` | `pytest backend/tests` | `1732 passed in 551.49s`（0 skipped, 0 failed） | `0` |
| G1.8 | Node | `npm --prefix frontend run typecheck` | 通过（renderer + electron） | `0` |
| G1.9 | Node | `npm --prefix frontend test -- tests/m29-fe-501.test.ts tests/m28-fe-001.test.tsx tests/m29-fe-001.test.tsx tests/m29-fe-003.test.tsx` | `4 files / 34 passed` | `0` |
| G1.10（首轮并发） | Node | `npm --prefix frontend test`（与 `G1.7`/`G2`/`G3` 并行） | `107/110 files` 通过，`1268 passed / 2 failed / 3 skipped`；3 处均为并发 CPU 争抢超时（`releaseReview.test.tsx` 10s hook、`m29-fe-003.test.tsx` 5s、`wave27HistoryReview.test.tsx` 5s） | `1`（环境并发争抢披露） |
| G1.10（独立重跑） | Node | `npm --prefix frontend test`（单独运行） | `108/110 files / 1271 passed / 2 failed`（`m29-fe-003.test.tsx` 已通过；仍余 `releaseReview.test.tsx` 1000ms `findByLabelText` 与 `wave27HistoryReview.test.tsx` 5000ms 超时） | `1`（默认 110 文件并行负载超时） |
| G1.10（定点复核） | Node | `npm --prefix frontend test -- tests/releaseReview.test.tsx tests/wave27HistoryReview.test.tsx` | **`2 files / 12 passed`**（`releaseReview` `1864ms/671ms/924ms`，`wave27HistoryReview` 含第 51 场 `2625ms`）— 证实非产品回归 | `0` |
| G1.11 | Node | `npm --prefix frontend run build` | 普通默认关闭构建成功，生成 `frontend/dist-electron`，`git status --short` 保持洁净 | `0` |

> **诚实披露（G1.10）**：全量 `vitest run` 默认并行度在本机 Windows 上触发 `releaseReview.test.tsx`（`findByLabelText` 1s 窗口）与 `wave27HistoryReview.test.tsx`（5s `testTimeout`）负载超时；单独复核 2 文件 `12/12` 全通过（0 failed），`m29-fe-003.test.tsx` 亦在独立重跑和 G1.9 中全通过，未改动任何测试超时或产品代码。

## 4. G2 — 全新隔离目录双 ABI 独立重放

- 输入/金标 LF 归一化 SHA-256 独立复算：`cases_sha256 = 71cf13b0658450d0a0ff63dd830443c507cbdf0009872d73e4a12f223f402bfe`、`expected_sha256 = d38f1f396ce701234ba21ee0f68f4c16667e866281f48d2f33e0873c990aaf07`。
- 10 份冻结产物 SHA-256 独立重算均与 `M29-QA-502` 一致且每 ABI 5 份互异。

| 指标 | `cp313`（`w295-qa503-cp313-replay1`） | `cp311`（`w295-qa503-cp311-replay1`） | 退出码 / 阈值 |
|---|---|---|---|
| `e2e/w29_5_gate.py --all` | **`PASS`** | **`PASS`** | `EXIT=0` / `EXIT=0` |
| `check_results.py --mutations` | **`PASS (errors=0)`、`30/30 detected`** | **`PASS (errors=0)`、`30/30 detected`** | `EXIT=0` / `EXIT=0` |
| `W29-57-01`（真实入口+客户端） | `prepare=7 ops, audit=7 ops, [7]/[120], 422/413, rereads=0/0, release→404, v3_v4_race=true` | 同左 | PASS |
| `ordinary` / `w28_only` PYZ TOC | `2419` / `3392`（零污染） | `2443` / `3416`（零污染） | PASS |
| 包体增量（`w28` / `w29`） | `+9,791,877` / `+9,801,229` B | `+9,824,447` / `+9,834,114` B | `≤ 50 MiB` |
| 10× 冷启中位（`ord` / `w28` / `w29`） | `4417.81` / `4536.93 (+2.70%)` / `4737.85 (+7.24%) ms` | `4338.23` / `4207.97 (-3.00%)` / `4141.77 (-4.53%) ms` | `≤ +10%` |
| 静默清退 + 第 65 条 429 | 全 0、`old_ticket=404`、`65→429`、`post_ttl→201` | 同左 | PASS |
| 双独立清退故障子进程 | `aclose=False`/抛错均 `503`/`FAILED`/`disabled=true`/`active=1`/后续 `503`/`sentinel_leaked=false` | 同左 | PASS |
| 双 HTTP 陷阱 / DB 写入 / Schema | `tracing=0, llm=0, writes=0, schema=8` | `tracing=0, llm=0, writes=0, schema=8` | PASS |
| 停录 / 背压 / `watchReducer` `p95` | `idle` / `max=2, b3=false, b4=true, "合并解释"` / `0.2266 ms`（`dup=0, missed=0`） | `idle` / 同左 / `0.3710 ms`（`dup=0, missed=0`） | `≤ 500 ms` |
| `desktop_gui_cold_start` | **`NOT_EXECUTED`** | **`NOT_EXECUTED`** | 诚实披露 |

## 5. G3 — 上游 Wave 28（仅 `w28_only`）与 Wave 29 全量回归（`W29-58-02`）

### 5.1 环境差异诚实披露：`MC_DIARIZATION_MODELS_DIR`
- **未设 `MC_DIARIZATION_MODELS_DIR` 首轮**：`cp313`（`G3.1/G3.3/G3.4/G3.6`）与 `cp311`（`G3.1/G3.3/G3.4`）的 `ordinary_legacy_smoke` 均因 `AssertionError: diarization_backend == 'unavailable'` 返回 `EXIT=1`（其中 `G3.2` `prepare` 与 `G3.5` `check_distribution` 均 `EXIT=0`；`G3.6` 预检负例 `7/7 matched`）。经比对历史 `F:\chongwu-projects\.w28-b4-scratch\reports\smoke_{cp313,cp311}_r2.json`，**失败断言逐字一致**——属既有未入库 ONNX 模型位置环境条件，非 Wave 29.5 回归。
- 另外 `cp311` 首轮因与 `cp313` 并发运行触发 `W28-13-03:COLD_START_EXCEEDED`。
- **只读挂载 `MC_DIARIZATION_MODELS_DIR=F:\chongwu-projects\meeting-copilot\backend\models\diarization` 并顺序重跑后**：双 ABI 全部 PASS（冻结 `.exe` 零修改）。

### 5.2 G3 顺序复跑结果（全绿）

| 检查 | `cp313`（`w28_only`） | `cp311`（`w28_only`） | 说明 |
|---|---|---|---|
| `scripts/acceptance/w28_graph_smoke.py --stage probe` | `EXIT=0`（`ord=2793.34 / cand=2893.70 ms, +3.59%`, `+9.34 MiB`） | `EXIT=0`（`ord=3148.82 / cand=3188.07 ms, +1.25%`, `+9.37 MiB`） | 含真实 `sherpa_onnx` 冒烟 PASS |
| `e2e/w28_prepare.py` | `EXIT=0`（`schema=8, tracing=0`） | `EXIT=0`（`schema=8, tracing=0`） | 未修改环境变量亦已 PASS |
| `e2e/w28_gate.py --all` | `EXIT=0`（`W28-13-01..06` 全 PASS） | `EXIT=0`（`W28-13-01..06` 全 PASS） | 严格使用 `w28_only` |
| `tools/eval/w28/check_results.py --expected-gate-sha 566afa0... --mutations` | `EXIT=0`（`ok: true`, `errors: []`, **`17/17`**） | `EXIT=0`（`ok: true`, `errors: []`, **`17/17`**） | 严格绑定门禁 SHA |
| `tools/eval/w28/check_distribution.py --frontend-dist frontend/dist-electron` | `EXIT=0` | `EXIT=0`（`electron_bundle_leaks: []`） | 普通包零 Agent/图污染 |
| `w28_graph_smoke.py --run-negatives`（**仅 `cp313`**） | `EXIT=0`（**`7/7`** 预检负例匹配） | 不适用（脚本固定 `cp313`） | 诚实披露 cp313-only |
| `e2e/w29_gate.py --all`（**`cp313`**） | `EXIT=0`：`[1/7]..[7/7]` + `iso` + `Scorer PASS (errors=0), Mutations 8/8` | — | **36 项、126 格、8 边界、7 DSL 负例、8 故障注入、后端 `26/0/0`、前端 `43/0/0`、默认关闭回归 `165/0/0`** |

## 6. G4 — 三级隔离回退演练（`W29-58-03`）

所有临时回退工作树均在 `F:\chongwu-projects\.w29-5-qa503-scratch\rollback\` 下以 detached HEAD 创建，验证后均已清理（`node_modules` 联接先经 `cmd /c rmdir` 移除再执行 `git worktree remove --force`），`git worktree list` 确认零残留。

| 回退阶段 | 目标提交 SHA | `runner.py` Git Blob | 实测检查与结果 | 退出码 |
|---|---|---|---|---|
| **R1**（仅退 `audit` 迁移 → `M29-BE-502`） | `efe49cbca43fb978e95f82b94b91163771b80e91` | `1be510390cdf52b3fba499ba06d59ef002b31b29` | `cp313`: `pytest -q test_m29_be_502.py test_m28_be_002.py test_m28_be_003.py test_m29_be_001.py -rs` → `49 passed in 21.14s` | `0` |
| **R2**（退共用协调 → Batch II 合入点） | `49619cdc2504ad59f9512c6f672391eeb81cac38` | `75017204661f23662eed8ad810c46e9ed1419c53` | `cp313`: `pytest` 4 套件 → `34 passed in 34.77s`；`vitest tests/m29-fe-501.test.ts` → `4 passed`（联接已移除 `True`） | `0` / `0` |
| **R3**（整波退至 Wave 29 `BASE`） | `3a87cf3606f7b6cfb12085f9c3388bddae399afa` | `75017204661f23662eed8ad810c46e9ed1419c53` | 架构门禁 `PASS`；W29 夹具 `12/12`；旧默认关闭套件（含 `realtime`、`summary_templates`、`mcp_server`、`wave27_review_mcp`、`diagnostics_export`、`wave22_action_api_export`）`188 passed in 40.98s`；默认关闭 `create_app` 冒烟：`health=200`、`/api/v1/agent/capabilities=404`、`SCHEMA_VERSION=8`、`db_schema_migrations_max=8`、仅 `meeting_copilot.db`、默认 MCP 工具 `8` 个（无额外 DB 或后台进程） | `0` / `0` / `0` / `0` |

## 7. Wave 30 第三种任务模拟（`W29-58-04`，仅仓外 scratch）

- 运行仓外脚本验证并归档 `w30_simulation_summary.json`（`EXIT=0`）：
  - 实时 `backend/app/agent/registry.py` 与 `frontend/src/agent/registry.ts` 仅注册 `prepare` 与 `audit`（零 `lineage`）。
  - `planning/ccr/CCR-034/W30.md` 的 `M30-GOV-001` 依赖保持 **`前置 M29-QA-002`**（未改动）。
  - 默认关闭 `create_app` 对 `/capabilities` 与 `kind="lineage"` 均返 `404`；启用候选的实时 `AgentRoutesMiddleware` 对 `kind="lineage"` 返 **`422 VALIDATION_ERROR`**（`Cache-Control: no-store`）；直调 `AgentTaskRunner.create_task(kind="lineage")` 抛出 `AgentError(422, VALIDATION_ERROR)`。
  - 仓外类型化适配器原型证明未来第三种任务可独立声明 `scope_verifier`、`candidate_verifier`、`allowed_actions`、`error_semantics` 与 `rollback_boundary`，且不改动 `prepare`/`audit` 或实时注册表。

## 8. 结论

- **建议结论**：**PR 建议（等待终审复核与人工 CTO 另批 `MERGE`）**。
- 本轮未合入、未推送、未开 PR、未启用生产开关、未执行真实声卡/云端 Key/`CCR-030 B3` 留出评测或发布。
- 详细 32 项逐条追溯表、Wave 30 只读接入清单与回退/授权边界见 [`planning/ccr/CCR-037/HANDOFF.md`](../../ccr/CCR-037/HANDOFF.md)。
