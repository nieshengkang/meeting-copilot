# CCR-015 解释尝试序号 `attempt`（Explain Attempt Id）—— 已批准（2026-12-12）

- **提出方**：主控 AI（lead），2026-12-12
- **关联任务 / Issue**：[M17-BE-001](../issues/wave-17/M17-BE-001.md) / [M17-FE-002](../issues/wave-17/M17-FE-002.md)（Wave 17）
- **当前 Contract**：[04-Semantic-Explain-Ask-Overlay-Contract-v0.1.md](../../docs/04-api/04-Semantic-Explain-Ask-Overlay-Contract-v0.1.md) §1.2、§4.2、§4.3
- **发现的问题**（人话）：真流式后，主模型推送部分增量后失败或触发 60 秒总兜底时，备用模型会再次推送增量，前端只能继续追加，卡片短暂出现重复文本；全部失败时前端无法区分「同一次尝试的增量」与「新一次尝试的增量」，也不知道该保留还是清空半截正文。
- **是否已有 SSOT / PRD 支撑**：`NO`（契约字段新增）——但属于 PRD §5.5「结构化流式解释」的正确性实现，不改变产品规则。
- **建议变更**：
  1. `explain.delta`、`explain.done` 与带 `segment_id` 的 `error` 事件 payload 新增**可选**整数 `attempt`（从 `1` 开始）：主模型为 `1`，备用模型重试为 `2`；`regenerate` 重新从 `1` 开始；同一段内 attempt 单调递增。
  2. 前端语义：收到 `attempt` 大于已记录值时，先清空该段 sections 再渲染；缺省（无字段）视为 `1`（向后兼容旧后端）。
  3. `explain.done.used_fallback` 语义不变；四块结构、反幻觉铁律与详略档位不变。
- **影响范围**：
  - 模块影响：`backend/app/domain/explain/service.py`（attempt 计数与事件字段）、前端 `meetingStore` / `types/contract.ts`；
  - API 影响：无 REST 变更；
  - Schema / DB 影响：无（`SCHEMA_VERSION = 6`）；
  - Event / 异步任务影响：`explain.delta` / `explain.done` / `error` 新增可选字段；
  - 前端 / 客户端影响：按 attempt 复位增量（`M17-FE-002`）；
  - 测试影响：explain 单测与 `e2e/test_m4_*`。
- **是否涉及产品裁决**：`YES`（契约字段）

---

## 1. 审批

- **人工 CTO**：**2026-12-12 批准**（采纳 §2 建议裁决条款）。
- **保护基线变更**：`docs/04-api/04-...md` §4.2 / §4.3 / §6。

## 2. 建议裁决条款（草案）

> 确认 `explain.delta` / `explain.done` / `error`（带 `segment_id`）新增可选 `attempt` 字段：主模型 `1`、备用模型 `2`，`regenerate` 重新从 `1` 开始，同一段内单调递增；前端在 attempt 变化时清空该段增量再渲染，缺省视为 `1`。不改变四块结构、反幻觉铁律与详略档位。

## 3. 验证（待实现后补全）

Wave 17 实现与门禁见 [验收报告](../progress/2026-12-12/wave-17-acceptance/ACCEPTANCE_REPORT.md)：架构 5/5、后端 321 passed、e2e 31 passed（0 skip）、前端 51 files / 245 passed、冻结冒烟 12/12；真实云端 LLM 链路 `NOT_EXECUTED`。

## 4. 回滚方案

- 移除字段；前端忽略即恢复现状。无 Schema / 数据迁移。

## 5. 遗留

- 不需要独立的 `explain.reset` 事件（attempt 已足够）。
