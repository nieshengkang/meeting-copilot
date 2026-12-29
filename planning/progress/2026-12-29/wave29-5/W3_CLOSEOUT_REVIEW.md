# Wave 29 & Wave 29.5 W3 集成复核与台账收口报告

- **日期**：`2026-12-29`
- **基线提交**：`origin/develop@08a8c937feb0ea40ecef725a7391981d76e899c7`（`08a8c93`）
- **收口分支 / 工作树**：`docs/wave29-5-w3-closeout-ledger` @ `F:/chongwu-projects/meeting-copilot-w29-5-w3`
- **范围**：**docs-only 台账重核与 W3 复核归档**（零业务代码变更、零 Schema 变更、零默认开关变更、零保护基线变更）
- **关联裁决**：`OD-063`（`CLOSED`）、`OD-064`（本次收口为 `CLOSED`）

## 1. `develop` 合并链路与 CI 实证（PR #170～#178）

| PR | 范围 | 合并提交（`develop`） | Push CI Run | 结论 |
|---|---|---|---|---|
| PR #170 | Wave 29 Batch I（夹具、Stage 1/2 签审与台账） | `59968c1e2ccc378802650b5e261094c7dd588f2d` (`59968c1`) | `52453794467` | `success` |
| PR #171 | Wave 29 Batch II–IV（`M29-FE-001~005`、`M29-BE-001`、`M29-QA-002`） | `3a87cf3606f7b6cfb12085f9c3388bddae399afa` (`3a87cf3`) | `52481897933` | `success` |
| PR #172 | Wave 29 `OD-063` 收口与 Wave 29.5 Stage 0/1 签审 | `5f124b6afe7648ab0c46c3026bb439c6feb00525` (`5f124b6`) | `52482584154` | `success` |
| PR #175 | Wave 29.5 Batch I（`M29-GOV-501`、`M29-QA-501`） | `432c1a5bfa5213da0cf8cbb4e2aa58f0d3f28de9` (`432c1a5`) | `52492982872` | `success` |
| PR #176 | Wave 29.5 Batch II（`M29-BE-501`、`M29-FE-501`） | `49619cdc2504ad59f9512c6f672391eeb81cac38` (`49619cd`) | `52515082308` | `success` |
| PR #177 | Wave 29.5 Batch III（`M29-BE-502`、`M29-BE-503`） | `0631267ec4f510dfc041752e6136a345dbf84545` (`0631267`) | `52553836197` | `success` |
| PR #178 | Wave 29.5 Batch IV（`M29-QA-502`、`M29-QA-503`） | `96ee7e8a3e37de424c9ef323e1d80ad61ed10299` (`96ee7e8`) | `52556522071` | `success` |
| PR #173 | 自动台账同步（PR #172 后登记 Wave 29 / 29.5 共 17 项） | `e2e1abe35d777c9f645f8e1472bbbc2eb87be9be` (`e2e1abe`) | `52556973545` | `success` |
| PR #174 | 研发全景画布工具更新 | `08a8c937feb0ea40ecef725a7391981d76e899c7` (`08a8c93`) | `52556993148` | `success` |

> 说明：PR #178 合入前最终 PR CI run `52555951221` 8/8 `SUCCESS`（含修复 Linux `MANIFEST_ISOLATION_INSIDE_REPO` 的 `875b89d`）。

## 2. Wave 29.5 任务卡核销明细（8/8 `DONE` · 32/32 `PASS`）

| 批次 | 任务 ID | 验收范围 | 独审结论 | 归档证据路径 | 合并点 |
|---|---|---|---|---|---|
| I | `M29-GOV-501` | `W29-51-01~04`（4/4 `PASS`） | `建议通过`（0B/0H/0M/2L） | `planning/progress/2026-12-29/wave29-5/M29-GOV-501/REVIEW.md` | PR #175 / `432c1a5` |
| I | `M29-QA-501` | `W29-52-01~04`（4/4 `PASS`，21/21 变异） | R2 `建议通过`（0B/0H/0M/4L） | `planning/progress/2026-12-29/wave29-5/M29-QA-501/REVIEW.md` | PR #175 / `432c1a5` |
| II | `M29-BE-501` | `W29-53-01~04`（4/4 `PASS`） | R2 `建议通过`（0B/0H；`BE-M1` 闭环） | `planning/progress/2026-12-29/wave29-5/M29-BE-501/REVIEW.md` | PR #176 / `49619cd` |
| II | `M29-FE-501` | `W29-54-01~04`（4/4 `PASS`） | R2 `建议通过`（0B/0H；`FE-M1` 闭环） | `planning/progress/2026-12-29/wave29-5/M29-FE-501/REVIEW.md` | PR #176 / `49619cd` |
| III | `M29-BE-502` | `W29-55-01~04`（4/4 `PASS`） | R3 `建议通过`（0B/0H/0M） | `planning/progress/2026-12-29/wave29-5/M29-BE-502/REVIEW.md` | PR #177 / `0631267` |
| III | `M29-BE-503` | `W29-56-01~04`（4/4 `PASS`） | R2 `建议通过`（0B/0H/0M） | `planning/progress/2026-12-29/wave29-5/M29-BE-503/REVIEW.md` | PR #177 / `0631267` |
| IV | `M29-QA-502` | `W29-57-01~04`（4/4 `PASS`，双 ABI 30/30 变异） | R2 `建议通过`（0B/0H/0M/7L） | `planning/progress/2026-12-29/wave29-5/M29-QA-502/REVIEW.md` | PR #178 / `96ee7e8` |
| IV | `M29-QA-503` | `W29-58-01~04`（4/4 `PASS`，G0–G4 与三级回退） | 终审 `建议通过`（0B/0H/0M/6L） | `planning/ccr/CCR-037/HANDOFF.md` · `planning/progress/2026-12-29/wave29-5/M29-QA-503/REVIEW.md` | PR #178 / `96ee7e8` |

> Wave 29 的 9 张卡（`M29-GOV-001`、`M29-QA-001`、`M29-FE-001~005`、`M29-BE-001`、`M29-QA-002`）已由 PR #173 登记为 `DONE`（`36/36 PASS`、`126/126` 格，详见 `planning/progress/2026-12-29/wave29-contract/BATCH4_REVIEW.md`）。

## 3. 总目录计数变化（`planning/ISSUE_CATALOG.csv`）

- 收口前（`develop@08a8c93`）：`DONE 159 / READY 1 / BACKLOG 1 / SUPERSEDED 1 / PLANNING_REVIEW 0 / REVIEW 1 / IN_PROGRESS 0 / BLOCKED 7`（共 170 项）
- 收口后（本 PR）：`DONE 167 / READY 0 / BACKLOG 0 / SUPERSEDED 1 / PLANNING_REVIEW 0 / REVIEW 1 / IN_PROGRESS 0 / BLOCKED 1`（共 170 项）
  - 维持 `REVIEW`：`M22-OPS-001`（发布 `main` 前须补干净 VM 覆盖/卸载往返与 GUI/UAC S7）
  - 维持 `BLOCKED`：`M23-QA-003`（S14 Windows 真机与实云对照，待独立批准候选、数据与费用范围）
  - 维持 `SUPERSEDED`：`M16-FE-002`

## 4. 只读基线与合同不变性核验

本次 `W3` 收口严格保持以下受保护与只读文件零改动：
- `docs/04-api/07-Wave28-Prepare-Contract-v0.1.md`
- `docs/04-api/08-Wave29-Audit-Counterexample-Contract-v0.1.md`
- `planning/progress/2026-12-29/wave29-5-contract/FILES.csv`
- `planning/progress/2026-12-29/wave29-5-contract/TASKS.csv`
- `planning/progress/2026-12-29/wave29-5-contract/ACCEPTANCE.csv`
- `planning/ccr/CCR-034/W30.md`（`M30-GOV-001` 仍保持 `前置 M29-QA-002`）

## 5. 诚实边界与未授权事项

- **环境与数据边界**：
  - `synthetic_only: true`、`not_b3_holdout: true`、`real_user_data_linkage: "NONE"`；
  - `desktop_gui_cold_start: "NOT_EXECUTED"`（未启动真实 Electron GUI 窗口）；
  - 真实 Windows 声卡采集、真实云端 Key、签名安装包、B3 真实留出评测、`M23-QA-003`（S14）与正式发布均保持 **`NOT_EXECUTED`**。
- **开关与 Schema 边界**：
  - `W28_AGENT_BUILD=false`、`W28_WATCH_RELAY_BUILD=false`、`W29_AUDIT_BUILD=false`、`w29_audit_enabled=False`（全部保持 `fail-closed`）；
  - 常规 `SCHEMA_VERSION = 8`（J4 隔离候选维持互斥，无数据库迁移）。
- **仍未获授权动作**：
  - Stage 5 `W30` 交接审批（是否修改 `M30-GOV-001` 增加复用前置）；
  - Wave 30（`lineage` / `coach`）技术契约批准与开发开工；
  - `CCR-026 T5`（「问本会 / 接着问」）、开启任何默认关闭开关、`M23-QA-003`（S14）、合并 `main` 与正式发布。

## 6. 回滚方案

本 PR 为纯文档/台账变更；如需回退，直接 `git revert` 合并提交即可，对业务代码、运行开关与数据库零影响。
