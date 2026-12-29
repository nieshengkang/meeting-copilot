# Wave28 交付与授权状态

2026-12-29 · [正式台账](../../../ISSUE_CATALOG.csv) · [批准表](AUTHORIZATIONS.csv) · [验收结果](EXECUTION.csv) · [首批独审](BATCH1_REVIEW.md) · [II 批独审](BATCH2_REVIEW.md) · [III 批独审](BATCH3_REVIEW.md) · [IV 批独审](BATCH4_REVIEW.md) · [Follow-up 验收](../2026-12-29/wave28-followup/VERIFICATION.md) · [技术合同](../../../../docs/04-api/07-Wave28-Prepare-Contract-v0.1.md)

## 授权与现状

Wave28 第 I～IV 批及 Follow-up 加固已全部经 PR 合入 `develop`：I 批随 PR #162（`abc486e`）合入，II～IV 批随 PR #163（`c3922c8`，CI 8/8 全绿）合入，Follow-up 加固（`M2`/`M4`/`M5`/`W28-10-06`）随 PR #166（`c0d47fe`，push CI `52422029862` 通过）合入。**所有新增能力默认构建开关保持关闭（`W28_AGENT_BUILD=false`、`W28_WATCH_RELAY_BUILD=false`），零 Schema 迁移（保持 `SCHEMA_VERSION = 8`）**。

68 项验收在 [EXECUTION.csv](EXECUTION.csv) 登记为 **`16 PASS / 52 PASS_WITH_NOTE`**（`W28-10-06` 已完成真实三窗沙箱 Electron IPC 实测）。正式台账中 Wave 28 **`13/13`** 张卡已全部记 **`DONE`**。`M4` 双 ABI 复冻、真实用户资料、真实 WASAPI/ASR 实时会议、S14、生产开关启用及发布 `main` 均不在本次授权/验证范围内。

| 批次 | 状态 | 交接与限制 |
|---|---|---|
| I | 隔离试验 4 卡 `DONE`（PR #162 → `abc486e`） | 16 项结果（`8 PASS / 8 PASS_WITH_NOTE`）按独审逐项保留，探针不能替代产品 |
| II | 隔离接线 3 卡 `DONE`（PR #163 → `c3922c8`） | `M28-BE-002` / `M28-BE-003` / `M28-FE-001`；`BATCH2_REVIEW.md` `H-01/M-02/M-03/L-02` 已修，普通包 `app.agent` 导入边界已收窄 |
| III | 4 卡 `DONE`（PR #163 → `c3922c8` + PR #166 → `c0d47fe`） | `M28-FE-002/003/004/005` 全部 `DONE`；`M5` 候选 preload 构建隔离与 `W28-10-06` 真实三窗沙箱 Electron E2E 已通过，真实生产安装包与音频链路仍未验 |
| IV | 集成与门禁 2 卡 `DONE`（PR #163 → `c3922c8` + PR #166 → `c0d47fe`） | `M28-INT-001` / `M28-QA-002`；`M2` `PrepareFlow.tsx` 8 组单测与 `is_mock` 过滤修复、`M4` spec `datas/bins` 过滤及 AST 单测已合入 |

## Follow-up 收口与未验边界

- **`M2`（已收口，PR #166）**：已补齐 `frontend/tests/m28-prepare-flow.test.tsx`（8/8 通过）并修复 `PrepareFlow.tsx` 漏滤 `is_mock === true` 会议的 1 行真实缺陷。
- **`M4`（代码与 AST 单测已收口，PR #166）**：已收紧 `backend/meeting_copilot_backend.spec` 中 `missing_dep` 的 `datas/bins` 过滤并移除 `e2e/w28_prepare.py` 临时删目录变通逻辑；双 ABI（`cp311`/`cp313`）PyInstaller 全量复冻待后续需要时执行。
- **`M5` / `W28-10-06`（已收口，PR #166）**：已补齐 `W28_WATCH_RELAY_BUILD=true` 候选 Electron preload 专包（默认构建自动清理残留）与真实三窗沙箱 Electron IPC E2E，`M28-FE-004` 由 `REVIEW` 核销为 `DONE`。
- **未授权/未验边界**：`M4` 双 ABI 复冻、真实 WASAPI/ASR 实时会议、真实用户 SQLite 库、S14、生产开关启用、Wave 29 开发（`PR #165` / `OD-063` 待审）及发布 `main` 均须另行审批。

## 读取规则

[原计划](../../../WAVE_28_PLAN.md)、CCR-035 草案和 wave28-contract 为首批签审时的指纹快照，保留当时的待审状态和空白验收列。当前批准和执行情况以本目录两个 CSV 与正式台账为准。旧审批文件只反映当时获准的 I 批。原型文件、交互预览和截图为本地设计资产，须按原型指纹清单在持有设计包的工作区打开。生成的全景 HTML、个人工作树和静态服务内容不随本次提交分发。

若需回退 Wave28 第 II～IV 批交付，直接 `git revert` PR #166（`c0d47fe`）与 PR #163（`c3922c8`）合并提交即可，默认构建开关关闭且零 Schema/数据回滚成本；不删除复核记录。
