# CCR-017 词法命中门槛随查询长度伸缩（Lexical Hit Ratio）—— 已批准（2026-12-13）

- **提出方**：主控 AI（lead），2026-12-12
- **关联任务 / Issue**：[M17-BE-005](../issues/wave-17/M17-BE-005.md)（承接 [M17-BE-002](../issues/wave-17/M17-BE-002.md) 的复审修复） · `OD-040`
- **当前 Contract**：[04-Semantic-Explain-Ask-Overlay-Contract-v0.1.md](../../docs/04-api/04-Semantic-Explain-Ask-Overlay-Contract-v0.1.md) §1.2「有效命中定义」；[CCR-016](CCR-016-effective-hit-definition.md)
- **发现的问题**（人话）：CCR-016 的词法门槛固定为「查询实词命中数 ≥ 2」。解释链路的真实查询是整段转写（默认 ≤ 150 字，背压合并后更长），而检索评测的 `no_hit` 样本都是 15~25 字短问句。独立 Reviewer 用 5 条转写风格的无命中长句实测：泄漏率 1.0（词法 3 条、仅向量 2 条）——长句里只要有 2 个常见业务词与某片段重合，就会被当作「有效命中」送进 LLM 并生成引用。
- **是否已有 SSOT / PRD 支撑**：部分——PRD §11「低相似度片段不送入」、SSOT §4.3 反幻觉铁律；CCR-016 §5 已写明「`N` / `α` 的取值需用评测集校准」。
- **建议变更**：
  1. 词法分支的命中数门槛随查询实词数伸缩：`term_hits ≥ max(2, ceil(0.25 × 实词数))`，且 `bm25_score ≥ 0.35 × 候选最高 bm25 得分`（不变）；
  2. 向量分支 `vector_score ≥ 0.28` 不变（标定仍待真实 Embedding 基线 `M17-QA-003`）；
  3. `tools/eval` 的 `no_hit` 类补充转写风格长句样本，作为该规则的回归基线。
- **影响范围**：
  - 模块影响：`backend/app/domain/kb/relevance.py`、`tools/eval/**`、`backend/tests/test_kb_relevance_and_versioning.py`；
  - API 影响：无字段变更；
  - Schema / DB 影响：无；
  - Event / 异步任务影响：无；
  - 前端 / 客户端影响：无；
  - 测试影响：relevance 单测与评测基线。
- **是否涉及产品裁决**：`YES`（决定何时向用户显示「知识库中未找到相关内容」）

---

## 1. 审批

- **人工 CTO**：**2026-12-13 批准**（采纳 §2 建议裁决条款）。
- **保护基线变更**：`docs/04-api/04-...md` §1.2「有效命中定义」的词法门槛表述。

## 2. 裁决条款

> 确认词法命中门槛改为随查询实词数伸缩：`term_hits ≥ max(2, ceil(0.25 × 实词数))` 且 `bm25_score ≥ 0.35 × 候选最高分`；向量阈值维持 0.28。理由：解释链路的查询是整段转写，固定门槛 2 在长句下几乎恒真。

## 3. 验证（待实现后补全）

实现与评测见 [报告](../progress/2026-12-13/ccr-017-lexical-hit-ratio/REPORT.md)：转写风格 `no_hit` 词法泄漏 5/6 → 0/6，可回答类 recall@1/@3/@5 = 0.738 / 0.925 / 0.963、MRR 0.884 不变；剩余泄漏全部为 Mock Embedding 下的仅向量分支。

## 4. 回滚方案

- 恢复 `MIN_TERM_HITS = 2` 常量；无 Schema / 数据迁移。

## 5. 遗留

- 比例 `0.25` 需用转写风格 `no_hit` 样本与可回答类 recall 共同校准；过严会漏命中。
