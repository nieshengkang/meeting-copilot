# Wave28 交付与授权状态

2026-12-29 · [正式台账](../../../ISSUE_CATALOG.csv) · [批准表](AUTHORIZATIONS.csv) · [验收结果](EXECUTION.csv) · [首批独审](BATCH1_REVIEW.md) · [II 批独审](BATCH2_REVIEW.md) · [III 批独审](BATCH3_REVIEW.md) · [IV 批独审](BATCH4_REVIEW.md) · [技术合同](../../../../docs/04-api/07-Wave28-Prepare-Contract-v0.1.md)

## 授权与现状

Wave28 第 I～IV 批已全部经 PR 合入 `develop`：I 批随 PR #162（`abc486e`）合入，II～IV 批于 2026-12-29 经人工 CTO 批准随 PR #163（`c3922c8`，源分支 `feat/wave28-batch4@8bc314f`，CI 8/8 全绿）合入，**所有新增能力默认构建开关保持关闭（`W28_AGENT_BUILD=false`、`W28_WATCH_RELAY_BUILD=false`），零 Schema 迁移（保持 `SCHEMA_VERSION = 8`）**。

68 项验收在 [EXECUTION.csv](EXECUTION.csv) 登记为 **`16 PASS / 51 PASS_WITH_NOTE / 1 UNVERIFIED_REAL（W28-10-06）`**。正式台账中 **`12/13`** 张离线隔离卡已记 `DONE`，`M28-FE-004` 维持 **`REVIEW`**（实窗多进程 Electron E2E `W28-10-06` 与 `M5` 候选 preload 专包未验）。真实用户资料、真实 WASAPI/ASR 实时会议、S14、生产开关启用及发布 `main` 均不在本次授权范围内。

| 批次 | 状态 | 交接与限制 |
|---|---|---|
| I | 隔离试验 4 卡 `DONE`（PR #162 → `abc486e`） | 16 项结果（`8 PASS / 8 PASS_WITH_NOTE`）按独审逐项保留，探针不能替代产品 |
| II | 隔离接线 3 卡 `DONE`（PR #163 → `c3922c8`） | `M28-BE-002` / `M28-BE-003` / `M28-FE-001`；`BATCH2_REVIEW.md` `H-01/M-02/M-03/L-02` 已修，普通包 `app.agent` 导入边界已收窄 |
| III | 3 卡 `DONE` / 1 卡 `REVIEW`（PR #163 → `c3922c8`） | `M28-FE-002` / `M28-FE-003` / `M28-FE-005` 记 `DONE`；`M28-FE-004` 维持 `REVIEW`（`W28-10-06` 实窗多进程 Electron E2E 未验、`M5` 候选 preload 专包延后）；`BATCH3_REVIEW.md` `H1–H3/M1–M4` 已修 |
| IV | 集成与门禁 2 卡 `DONE`（PR #163 → `c3922c8`） | `M28-INT-001` / `M28-QA-002`；双 ABI 复冻（`cp311` / `cp313`）与离线门禁/性能/背压/防篡改/分发隔离通过；`BATCH4_REVIEW.md` `H1/M1/L1/L5/L6` 已修 |

## 后续 Follow-up 与边界

- **`M2`**：补齐 `frontend/src/agent/PrepareFlow.tsx` 专属组件单测文件（超出 Batch IV `FILES.csv` 白名单，须单独 Follow-up PR）。
- **`M4`**：收紧 `backend/meeting_copilot_backend.spec` 中 `collect_all("langgraph_checkpoint")` 的 `datas` 过滤，避免 `missing_dep` 产物残留 `.py` 文件。
- **`M5` / `W28-10-06`**：补齐 `W28_WATCH_RELAY_BUILD=true` 候选 Electron preload 专包构建与实窗多进程 Electron E2E（完成后再核销 `M28-FE-004`）。
- **未授权边界**：真实 WASAPI/ASR 实时会议、真实用户 SQLite 库、S14、生产开关启用、Wave 29 开发及发布 `main` 均须另行审批。

## 读取规则

[原计划](../../../WAVE_28_PLAN.md)、CCR-035 草案和 wave28-contract 为首批签审时的指纹快照，保留当时的待审状态和空白验收列。当前批准和执行情况以本目录两个 CSV 与正式台账为准。旧审批文件只反映当时获准的 I 批。原型文件、交互预览和截图为本地设计资产，须按原型指纹清单在持有设计包的工作区打开。生成的全景 HTML、个人工作树和静态服务内容不随本次提交分发。

若需回退 Wave28 第 II～IV 批交付，直接 `git revert` PR #163 合并提交（`c3922c8`）即可，默认构建开关关闭且零 Schema/数据回滚成本；不删除复核记录。
