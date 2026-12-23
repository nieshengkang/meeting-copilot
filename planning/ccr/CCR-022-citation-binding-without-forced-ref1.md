# CCR-022 引用编号绑定规则（不再强制追加 `[#1]`）—— 已批准并实施（待复核合并）

- **提出方**：主控 AI，2026-12-23（承接 Wave 21 `D5` 方案 A）
- **状态**：`IMPLEMENTED_PENDING_REVIEW`（代码已随 PR `#122` 合入 `develop`，分支 `feat/wave-21-ready-cards` 已完成 Contract 04 §1.2 同步与核验，待独立复核与合并）
- **关联任务 / Issue**：[M21-BE-007](../issues/wave-21/M21-BE-007.md) · `D5`
- **当前 Contract**：[04-Semantic-Explain-Ask-Overlay-Contract-v0.1.md](../../docs/04-api/04-Semantic-Explain-Ask-Overlay-Contract-v0.1.md) §1.2
- **裁决依据**：[CLOSEOUT_AND_D1_D6_OPTIONS.md](../progress/2026-12-23/wave-21-closeout/CLOSEOUT_AND_D1_D6_OPTIONS.md)（人工 CTO 2026-12-23 批准推荐方案 A）

## 1. 批准条款

1. 在解释/追问生成输出已经包含**合法且确有证据支持的引用编号**（例如 `[#2]`）时，**不再强制自动追加 `[#1]`**；
2. 仅给确有检索片段支持的结论绑定对应编号；无有效证据支持的声明必须剥离伪造/冲突引用，维持 SSOT §4.3 反幻觉铁律。

## 2. 影响范围（已实施）

- 后端：`backend/app/domain/explain/explainer.py`（`[#1]` 回填门控）、`backend/app/domain/explain/evidence.py` 及对应引用校验单测（`M21-BE-007`）；
- 文档：`docs/04-api/04-Semantic-Explain-Ask-Overlay-Contract-v0.1.md` §1.2（随实施 PR 同步）；
- API 字段 / Schema / DB / 前端：**无变更**。

## 3. 回滚方案

- 恢复现有补 `[#1]` 分支；无 Schema / 数据迁移。
