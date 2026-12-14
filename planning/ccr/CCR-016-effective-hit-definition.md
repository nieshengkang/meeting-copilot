# CCR-016 解释链路「有效命中」定义 —— 已批准（2026-12-12）

- **提出方**：主控 AI（lead），2026-12-12
- **关联任务 / Issue**：[M17-BE-002](../issues/wave-17/M17-BE-002.md)（Wave 17）
- **当前 Contract**：[04-Semantic-Explain-Ask-Overlay-Contract-v0.1.md](../../docs/04-api/04-Semantic-Explain-Ask-Overlay-Contract-v0.1.md) §1.2（反幻觉铁律）；[02-Knowledge-Base-Contract-v0.1.md](../../docs/04-api/02-Knowledge-Base-Contract-v0.1.md) §2.4（混合检索）
- **发现的问题**（人话）：解释链路的命中过滤是 `bm25_score > 0.0 or vector_score >= 0.28`（`backend/app/main.py` 的 `_kb_search_for_explain`）。中文 jieba 搜索模式分词下，几乎任何问题都会与文档共享常用词，`bm25_score > 0` 恒成立 → 检索评测的「无命中」类泄漏率 1.0，SSOT §4.3「无命中必须输出『知识库中未找到相关内容』」这条铁律在知识库非空时很少被触发。
- **是否已有 SSOT / PRD 支撑**：部分——PRD §11「低相似度片段不送入」、SSOT §4.3 反幻觉铁律；具体判定口径未定义。
- **建议变更**：
  1. 定义「有效命中」：命中片段至少满足其一：
     - 向量：`vector_score ≥ θ_v`（默认 `0.28`，本波不改；标定待真实 Embedding 基线）；
     - 词法：查询**实词**（去停用词后，长度 ≥ 2 的中文词或字母数字串）在片段中命中数 `≥ N`（默认 `2`），且 `bm25_score ≥ α × 候选最高 bm25 得分`（默认 `α = 0.35`）。
  2. 阈值以常量集中在 `backend/app/domain/kb/relevance.py`（新增），本波不开放设置项。
  3. 仅作用于解释 / 追问链路（`_kb_search_for_explain`）；知识库检索测试页保持返回全部命中与得分。
  4. 评测回归：`tools/eval` 的 `no_hit` 类泄漏率目标 0；`single_hop` / `multi_hop` recall@5 不低于基线。
- **影响范围**：
  - 模块影响：`backend/app/main.py`、`backend/app/domain/kb/**`（新增 `relevance.py`）、`tools/eval`；
  - API 影响：无字段变更；
  - Schema / DB 影响：无；
  - Event / 异步任务影响：无；
  - 前端 / 客户端影响：无；
  - 测试影响：explain / kb 单测、评测脚本。
- **是否涉及产品裁决**：`YES`（决定何时向用户显示「知识库中未找到相关内容」）

---

## 1. 审批

- **人工 CTO**：**2026-12-12 批准**（采纳 §2 建议裁决条款）。
- **保护基线变更**：`docs/04-api/04-...md` §1.2 补「有效命中」定义；`docs/04-api/02-...md` §2.4 补说明。

## 2. 建议裁决条款（草案）

> 确认解释 / 追问链路的「有效命中」判定为「向量得分 ≥ 0.28」或「查询实词命中数 ≥ 2 且 BM25 得分 ≥ 候选最高分的 0.35 倍」；无有效命中时 `relation` 必须输出「知识库中未找到相关内容」且 `citations` 为空。阈值先以代码常量集中管理，不开放设置项；向量阈值的标定待真实 Embedding 基线。

## 3. 验证（待实现后补全）

Wave 17 实现与门禁见 [验收报告](../progress/2026-12-12/wave-17-acceptance/ACCEPTANCE_REPORT.md)：架构 5/5、后端 321 passed、e2e 31 passed（0 skip）、前端 51 files / 245 passed、冻结冒烟 12/12；真实 Embedding 基线 `NOT_EXECUTED`（`M17-QA-003`）。

## 4. 回滚方案

- 恢复原过滤表达式；无 Schema / 数据迁移。

## 5. 遗留

- 实词表（停用词）与 `N` / `α` 的取值需用评测集校准；向量阈值标定依赖 `M17-QA-003`（真实 Embedding 基线）。
