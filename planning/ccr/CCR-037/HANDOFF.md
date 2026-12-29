# Wave 29.5（CCR-037）独立验收交接文档（`HANDOFF.md`）

- **交付卡片**：`M29-QA-503`（Batch IV · 独立 QA · 3 人时）
- **交付日期**：`2026-12-29`
- **工作树 / 分支**：`F:\chongwu-projects\meeting-copilot-w29-5-b4`（`feat/wave29-5-batch4`）
- **受审交接快照（前驱 `HEAD`）**：`566afa0ecbe193251d1971edcead37c7923abd6c`
- **基线坐标**：
  - Wave 29 代码集成基线（`BASE`）：`3a87cf3606f7b6cfb12085f9c3388bddae399afa`
  - Batch II 合入点：`49619cdc2504ad59f9512c6f672391eeb81cac38`
  - `M29-BE-502` 交接点：`efe49cbca43fb978e95f82b94b91163771b80e91`
  - Batch III `BASE`：`0e0322c6e2a78568a133992b217781c08e730ffd`（**PR #177 暂未合入**）
  - Stage 4 `DEV-IV` `target_sha`：`1da2196d8325bb13bcbc2cca3dc64e387d307e79`
- **独立性声明**：`M29-QA-503` 执行者未参与任何 Wave 29.5 实现代码、合成夹具、金标预期或评分器编写。
- **放行建议**：**PR 建议（等待另一位未参与本波交付者终审复核，并待人工 CTO 另行批准 `MERGE`）**。本文件**不**代表已合入、已启用生产开关或已发布；**在单独获批合入并完成主控 `W3` 核对（合并 SHA、CI、台账与授权）前，不得宣称 Wave 29.5 已集成。**

## 1. 环境边界与披露

- **合成 / Mock / 冻结 / 真实严格分离**：
  - `synthetic_only: true`（全部 35 案例、126 格反事实、100 会话轮换、Wave 30 模拟均基于合成材料）
  - `not_b3_holdout: true`（不计入 `CCR-030 B3` 真实留出资料评测）
  - `real_user_data_linkage: "NONE"`（零接触 `%APPDATA%\Meeting Copilot` 或真实库）
  - `desktop_gui_cold_start: "NOT_EXECUTED"`（未启动真实 Electron GUI 窗口）
  - 真实 Windows 声卡采集、真实云端 Key、签名安装包与发布：**`NOT_EXECUTED`**
  - 冻结 `.exe`：全部 10 份（`cp313`/`cp311` × 5）自 `F:\chongwu-projects\.w29-5-b4-scratch\builds\` **只读复算 SHA-256 并重放**，零重编。
- **关键实测披露（不隐瞒、不改写）**：
  1. **`G1.10` 全量 `vitest run`**：首轮（并发争抢）`107/110` 通过（3 项超时，`EXIT=1`）；独立重跑 `108/110` 通过（`m29-fe-003.test.tsx` 已通过，仍余 `releaseReview.test.tsx` 1s `findByLabelText` 与 `wave27HistoryReview.test.tsx` 5s `testTimeout`，`EXIT=1`）；随后定点复核该 2 文件 **`2/2 files / 12 passed`（`EXIT=0`）**，证实为默认 110 文件并行负载超时，非产品回归。
  2. **`G3` `ordinary_legacy_smoke` 与 `MC_DIARIZATION_MODELS_DIR`**：未设该环境变量时，`cp313` 与 `cp311` 均在 `smoke_frozen_backend.py` 断言 `diarization_backend == 'unavailable'` 返回 `EXIT=1`——与历史 Wave 28 Batch IV `smoke_{cp313,cp311}_r2.json` **完全一致**（因未入库 ONNX 模型不在 `_MEIPASS` 内）；只读设置 `MC_DIARIZATION_MODELS_DIR=F:\chongwu-projects\meeting-copilot\backend\models\diarization` 并顺序重跑后，双 ABI **全部 `EXIT=0`**（`cp313`: `17/17` 变异 + `7/7` 预检负例；`cp311`: `17/17` 变异）。
  3. **`G3.6` 预检负例与 `G3.7` Wave 29 全门禁**：依 `VERIFY.md` 仅在 `cp313` 执行（`G3.6` 脚本内置固定 `cp313`）。

## 2. 32 项全量追溯表（`W29-51-01` ～ `W29-58-04`）

| 验收 ID | 卡片 | 状态 | 唯一证据路径 | 关键命令 / 退出码 | 环境边界 | 独审 / 复核人 |
|---|---|---|---|---|---|---|
| `W29-51-01` | `M29-GOV-501` | PASS | `planning/progress/2026-12-29/wave29-5/M29-GOV-501/` | `G0` 四表内存正反例（`EXIT=0`） | 治理 / 静态 | `w29-5-gov501-reviewer`（`建议通过`）+ `M29-QA-503` 复核 |
| `W29-51-02` | `M29-GOV-501` | PASS | `planning/progress/2026-12-29/wave29-5/M29-GOV-501/` | `G0` 伪造 blob 变异检出（`EXIT=0`） | 治理 / 静态 | 同上 |
| `W29-51-03` | `M29-GOV-501` | PASS | `planning/progress/2026-12-29/wave29-5/M29-GOV-501/` | `G0` 自环 / 并行写手变异检出，正例 `8卡/32项/4批/30h` | 治理 / 静态 | 同上 |
| `W29-51-04` | `M29-GOV-501` | PASS | `planning/progress/2026-12-29/wave29-5/M29-GOV-501/` | `G0` 移除 `DEV-IV` 行变异检出（`EXIT=0`） | 治理 / 静态 | 同上 |
| `W29-52-01` | `M29-QA-501` | PASS | `planning/progress/2026-12-29/wave29-5/M29-QA-501/` | `check_cases.py --mutations`（`21/21`, `EXIT=0`） | Synthetic | `w29-5-qa501-reviewer`（`建议通过`）+ `M29-QA-503` 复核 |
| `W29-52-02` | `M29-QA-501` | PASS | `planning/progress/2026-12-29/wave29-5/M29-QA-501/` | `test_w29_5_cases.py`（三环境 `EXIT=0`） | Synthetic | 同上 |
| `W29-52-03` | `M29-QA-501` | PASS | `planning/progress/2026-12-29/wave29-5/M29-QA-501/` | `check_cases.py --mutations`（`EXIT=0`） | Synthetic | 同上 |
| `W29-52-04` | `M29-QA-501` | PASS | `planning/progress/2026-12-29/wave29-5/M29-QA-501/` | `check_cases.py` 别名 / 哨兵 / hex 检查（`EXIT=0`） | Synthetic | 同上 |
| `W29-53-01` | `M29-BE-501` | PASS | `planning/progress/2026-12-29/wave29-5/M29-BE-501/` | `test_m29_be_501.py`（双 ABI `EXIT=0`） | Synthetic / 源码入口 | `w29-5-b2-independent-reviewer`（`建议通过`）+ `M29-QA-503` |
| `W29-53-02` | `M29-BE-501` | PASS | `planning/progress/2026-12-29/wave29-5/M29-BE-501/` | `G1.6a/b`（双 ABI `EXIT=0`；无 `langgraph` 测 `503`） | Synthetic / Mock | 同上 |
| `W29-53-03` | `M29-BE-501` | PASS | `planning/progress/2026-12-29/wave29-5/M29-BE-501/` | `test_m29_be_501.py`（注：保留上游 `BE-M2` `list_documents SELECT *` 披露） | Synthetic | 同上 |
| `W29-53-04` | `M29-BE-501` | PASS | `planning/progress/2026-12-29/wave29-5/M29-BE-501/` | `G1.6a/b`（双 ABI `EXIT=0`） | Synthetic | 同上 |
| `W29-54-01` | `M29-FE-501` | PASS | `planning/progress/2026-12-29/wave29-5/M29-FE-501/` | `G1.9` `m29-fe-501.test.ts`（`EXIT=0`） | Mock / jsdom | `w29-5-b2-independent-reviewer`（`建议通过`）+ `M29-QA-503` |
| `W29-54-02` | `M29-FE-501` | PASS | `planning/progress/2026-12-29/wave29-5/M29-FE-501/` | `G1.9`（`EXIT=0`） | Mock / jsdom | 同上 |
| `W29-54-03` | `M29-FE-501` | PASS | `planning/progress/2026-12-29/wave29-5/M29-FE-501/` | `G1.9`（`EXIT=0`） | Mock / jsdom | 同上 |
| `W29-54-04` | `M29-FE-501` | PASS | `planning/progress/2026-12-29/wave29-5/M29-FE-501/` | `G1.9` + `G1.8 typecheck`（`EXIT=0`） | Mock / jsdom | 同上 |
| `W29-55-01` | `M29-BE-502` | PASS | `planning/progress/2026-12-29/wave29-5/M29-BE-502/` | `G1.6a/b` + `G4 R1`（`49 passed`, `EXIT=0`） | Synthetic / 可控时钟 | `w29-5-b3-be502-reviewer`（`建议通过`）+ `M29-QA-503` |
| `W29-55-02` | `M29-BE-502` | PASS | `planning/progress/2026-12-29/wave29-5/M29-BE-502/` | `G1.6a/b` + `G4 R1`（`EXIT=0`） | Synthetic / 可控时钟 | 同上 |
| `W29-55-03` | `M29-BE-502` | PASS | `planning/progress/2026-12-29/wave29-5/M29-BE-502/` | `G1.6a/b` + `G4 R1`（`EXIT=0`） | Synthetic / 屏障 | 同上 |
| `W29-55-04` | `M29-BE-502` | PASS | `planning/progress/2026-12-29/wave29-5/M29-BE-502/` | `G1.6a/b` + `G4 R1`（`EXIT=0`） | Synthetic / 可控时钟 | 同上 |
| `W29-56-01` | `M29-BE-503` | PASS | `planning/progress/2026-12-29/wave29-5/M29-BE-503/` | `G1.6a/b`（`21 passed`, `EXIT=0`） | Synthetic | `w29-5-b3-be503-reviewer`（`建议通过`）+ `M29-QA-503` |
| `W29-56-02` | `M29-BE-503` | PASS | `planning/progress/2026-12-29/wave29-5/M29-BE-503/` | `G1.6a/b`（`EXIT=0`） | Synthetic | 同上 |
| `W29-56-03` | `M29-BE-503` | PASS | `planning/progress/2026-12-29/wave29-5/M29-BE-503/` | `G1.6a/b`（`EXIT=0`） | Synthetic / 并发 | 同上 |
| `W29-56-04` | `M29-BE-503` | PASS | `planning/progress/2026-12-29/wave29-5/M29-BE-503/` | `G1.6a/b`（`EXIT=0`） | Synthetic / 故障注入 | 同上 |
| `W29-57-01` | `M29-QA-502` | PASS | `planning/progress/2026-12-29/wave29-5/M29-QA-502/` | `G2` 双 ABI `w29_5_gate` + `check_results`（`EXIT=0`） | 真实 `create_app`/客户端/LangGraph + Synthetic DB | `w29-5-b4-qa502-reviewer`（`建议通过`）+ `M29-QA-503` 复放 |
| `W29-57-02` | `M29-QA-502` | PASS | `planning/progress/2026-12-29/wave29-5/M29-QA-502/` | `G2` 双 ABI 5 冻结变体 + J4 隔离（`EXIT=0`） | Frozen Windows onedir（`cp313`/`cp311`） | 同上 |
| `W29-57-03` | `M29-QA-502` | PASS | `planning/progress/2026-12-29/wave29-5/M29-QA-502/` | `G2` 双 ABI 100 会话静默清退 + 双故障子进程（`EXIT=0`） | 真实 Runner + 隔离故障子进程 | 同上 |
| `W29-57-04` | `M29-QA-502` | PASS | `planning/progress/2026-12-29/wave29-5/M29-QA-502/` | `G2` 双 ABI `30/30` 变异（`EXIT=0`；GUI 冷启 `NOT_EXECUTED`） | Mock Provider / Mock LLM + 真实 `RealtimeService`/`ExplainService`/`watchReducer` | 同上 |
| `W29-58-01` | `M29-QA-503` | PASS | `planning/progress/2026-12-29/wave29-5/M29-QA-503/VERIFICATION.md` | `G0`–`G4` 原始退出码汇总（待另一名复核者终审签核） | 独立 QA 汇总 | 待独立终审者复核（避免自签） |
| `W29-58-02` | `M29-QA-503` | PASS | `planning/progress/2026-12-29/wave29-5/M29-QA-503/replay_summary.json` | `G2` 双 ABI + `G3` W28 双 ABI（带模型路径）+ `G3.7` W29 `EXIT=0` | Synthetic / Mock / Frozen 分列 | 待独立终审者复核 |
| `W29-58-03` | `M29-QA-503` | PASS | `planning/progress/2026-12-29/wave29-5/M29-QA-503/VERIFICATION.md` | `G4` `R1`/`R2`/`R3` 全 `EXIT=0` + 默认关闭 8 MCP 工具 | 隔离回退工作树（已清理） | 待独立终审者复核 |
| `W29-58-04` | `M29-QA-503` | PASS | `planning/progress/2026-12-29/wave29-5/M29-QA-503/w30_simulation_summary.json` | 仓外第三种任务模拟 + 实时拒绝 `404`/`422`（`EXIT=0`） | Scratch 模拟 + 实时注册表检查 | 待独立终审者复核 |

## 3. 门禁摘要与三级回退矩阵

- **G0–G3 详细命令、双 ABI 指标与退出码**：见 [`planning/progress/2026-12-29/wave29-5/M29-QA-503/VERIFICATION.md`](../../progress/2026-12-29/wave29-5/M29-QA-503/VERIFICATION.md) 与 [`replay_summary.json`](../../progress/2026-12-29/wave29-5/M29-QA-503/replay_summary.json)。
- **核心数值快照**：
  - `G1.1–G1.9`、`G1.11` 全部 `EXIT=0`（`backend/tests`: **`1732 passed, 0 failed, 0 skipped`**）。
  - `G2` 独立重放：`cp313` / `cp311` 均 `PASS`（`30/30` 变异，`agent_db_writes=0`，`tracing=0`，`llm=0`，`schema_version=8`，`stop_recording_final_state="idle"`，`desktop_gui_cold_start="NOT_EXECUTED"`）。
  - `G3` 上游回归：`w28_only`（带只读 `MC_DIARIZATION_MODELS_DIR`）`cp313`（`17/17` + `7/7` 负例）与 `cp311`（`17/17`）全 `EXIT=0`；`e2e/w29_gate.py --all` `EXIT=0`（36 项、126 格、8/8 变异、`165/0/0` 默认关闭回归）。
- **三级回退矩阵（零残留工作树，零数据库迁移）**：
  - **R1（退 `audit` 迁移）**：`efe49cbca43fb978e95f82b94b91163771b80e91` → `runner.py` blob `1be510390cdf52b3fba499ba06d59ef002b31b29` → `49 passed`（`EXIT=0`）。
  - **R2（退共用生命周期）**：`49619cdc2504ad59f9512c6f672391eeb81cac38` → `runner.py` blob `75017204661f23662eed8ad810c46e9ed1419c53` → 后端 `34 passed` + 前端 `4 passed`（`EXIT=0`）。
  - **R3（整波退回 Wave 29 `BASE`）**：`3a87cf3606f7b6cfb12085f9c3388bddae399afa` → `runner.py` blob `75017204661f23662eed8ad810c46e9ed1419c53` → 架构门禁 / 12/12 夹具 / `188 passed` 旧默认关闭套件 / 默认关闭冒烟（`health=200`、`/api/v1/agent/capabilities=404`、`SCHEMA_VERSION=8`、仅 `meeting_copilot.db`、8 默认 MCP 工具）全 `EXIT=0`。

## 4. Wave 30 只读接入清单（`RUNTIME.md §5` + `W29-58-04`）

| 接入维度 | 当前现状（已核实） | 未来 Wave 30（需另批）要求 |
|---|---|---|
| 实时注册表（`backend/app/agent/registry.py` / `frontend/src/agent/registry.ts`） | 仅注册 `prepare`、`audit`；**零 `lineage`**；实时中间件对 `kind="lineage"` 返 `422 VALIDATION_ERROR`（`no-store`），默认关闭返 `404` | 单独批准新 `kind`（`lineage`）与合同版本，采用类型化 `AssembledTaskDescriptor`，严禁动态修改注册表 |
| 来源与范围复验器 | `prepare`（单场历史会）/ `audit`（同库双定稿+单场已结束 live 主会） | 显式选定主会 + ≤8 场前序会；先在全选区计算生命周期与撤回再按主题过滤；禁止读取未选会议或 J4 决策库 |
| 候选 / 状态与允许动作 | `prepare: 1..6` / `audit: 1..120`；共用单锁 Runner 与配额 | 区分“高代创建取消旧活跃任务”与“来源证据失效传播”，禁止以任意字典透传图载荷 |
| 错误语义与安全 | `401/404/409/410/413/422/429/500/503`、`no-store`、零原文/令牌日志 | 保持统一错误包与 `no-store`；若需多活跃选区或新 REST 接口须另开 CCR 审批 |
| `CCR-034/W30.md` 依赖 | `M30-GOV-001` 仍保持 **`前置 M29-QA-002`**（未修改） | 是否调整为前置 `M29-QA-503` 须人工另批 |
| 回退边界 | 仅增 `prepare`/`audit` 共用层；无 Schema/DB 变更 | 未来回退仅撤 `lineage` 注册项与 `tasks/lineage.py`，不影响 `prepare`/`audit` 与旧会议路径 |

## 5. 已批准 vs 未批准边界清单

| 类别 | 状态 | 说明 |
|---|---|---|
| `PLAN`、`T37-1..6`（全 A）、`U`/`C`、`BASE`、`DEV-I..IV`、`APP`、`TEST-SYNC-II`、`REVIEW-FIX-II` | **已批准** | 见 `planning/ccr/CCR-037/APPROVAL.md` 与 `APPROVALS.csv` |
| `MERGE`（合入 PR #177 及本 Batch IV PR 到 `develop`） | **待审（未批准）** | 须另获人工 CTO 签审并完成合入后 **`W3`** 复核 |
| `W30` 开工 & 修改 `M30-GOV-001` 依赖 | **待审（未批准）** | 严禁提前注册 `lineage` 或改写 `CCR-034/W30.md` |
| 生产默认开关（`W28_AGENT_BUILD` / `W28_WATCH_RELAY_BUILD` / `W29_AUDIT_BUILD` / `w29_audit_enabled`） | **严禁启用（保持 fail-closed）** | 未授权 |
| `REAL`（真实声卡、真实云端 Key、桌面 GUI 冷启、`CCR-030 B3` 真实留出评测） | **不在本波（未批准）** | 合成验证绝不外推至真实验收 |
| `RELEASE`（签名安装包、合入 `main`、对外发布） | **不在本波（未批准）** | 需独立发布审批 |

## 6. 最终交接建议

- **建议**：**`PR 建议（等待终审复核与人工 CTO 另批 MERGE）`**。
- **下一步门禁**：由另一位未参与本波交付的独立复核者复核本 `HANDOFF.md` 与 `M29-QA-503/VERIFICATION.md` 原始证据后，再决定是否向人工 CTO 提请 `MERGE`。
