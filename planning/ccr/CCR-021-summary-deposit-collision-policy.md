# CCR-021 纪要沉淀同名覆盖策略（重名询问 / 另存新版本 / 选目标库）—— 已批准（2026-12-23，待实施）

- **提出方**：主控 AI，2026-12-23（承接 Wave 21 `D4` 方案 A）
- **状态**：`IMPLEMENTED_PENDING_REVIEW`（分支 `feat/wave-21-ready-cards` 已完成 `M21-FE-005 B` 与 Contract 05 §1.6 同步，待独立复核与合并）
- **关联任务 / Issue**：[M21-FE-005](../issues/wave-21/M21-FE-005.md)（B 部分） · `D4`
- **当前 Contract**：[05-Summary-History-Glossary-Usage-Contract-v0.1.md](../../docs/04-api/05-Summary-History-Glossary-Usage-Contract-v0.1.md) §1.6
- **裁决依据**：[CLOSEOUT_AND_D1_D6_OPTIONS.md](../progress/2026-12-23/wave-21-closeout/CLOSEOUT_AND_D1_D6_OPTIONS.md)（人工 CTO 2026-12-23 批准推荐方案 A）

## 1. 批准条款

1. 历史纪要沉淀至知识库时，**允许用户选择目标已启用知识库**（不再默认盲写首个启用库）；
2. 若目标知识库已存在同名会议纪要文档，**弹窗询问用户**：
   - 「覆盖现有文档」；
   - 「另存为新版本」（保留原文档）；
   - 「取消」。
3. 严禁在未经用户确认的情况下静默覆盖同名纪要。

## 2. 影响范围（待实施）

- 前端：`HistoryPage.tsx` 及沉淀弹窗（`M21-FE-005 B`）；
- 后端：核查现行知识库上传接口是否支持 `overwrite` 参数区分覆盖 vs 新版本（若需新参数或字段，随实施 PR 同步 Contract 05 §1.6）；
- Schema / DB：**无变更**。

## 3. 回滚方案

- 回滚前端沉淀弹窗与参数传值，退回 Contract 05 §1.6 原有默认覆盖逻辑；无 Schema / 数据迁移。
