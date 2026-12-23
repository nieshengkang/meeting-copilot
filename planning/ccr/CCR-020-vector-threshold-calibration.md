# CCR-020 向量相似度门槛校准（Vector Threshold Calibration）—— 已批准（2026-12-23，方案 A）

- **提出方**：主控 AI，2026-12-23
- **状态**：`APPROVED`（人工 CTO 2026-12-23 批准方案 A：`VECTOR_THRESHOLD = 0.28 → 0.60`；已落地代码、单测与 Contract 04 §1.2）
- **关联任务 / Issue**：[M17-QA-003](../issues/wave-17/M17-QA-003.md)（AC-3 / AC-4） · [M17-BE-002](../issues/wave-17/M17-BE-002.md) · `OD-040`
- **当前 Contract**：[04-Semantic-Explain-Ask-Overlay-Contract-v0.1.md](../../docs/04-api/04-Semantic-Explain-Ask-Overlay-Contract-v0.1.md) §1.2「有效命中定义」；[CCR-016](CCR-016-effective-hit-definition.md)；[CCR-017](CCR-017-lexical-hit-ratio.md)
- **实测依据**：[REAL_CLOUD_EVAL_SUMMARY.md](../progress/2026-12-23/v1.10.0-real-acceptance/REAL_CLOUD_EVAL_SUMMARY.md) · [retrieval-openai/report.md](../progress/2026-12-23/v1.10.0-real-acceptance/retrieval-openai/report.md)（真实 DashScope `text-embedding-v4`，58 问，14 篇 / 100 分块）

## 1. 发现的问题（人话）

CCR-017 上线后，词法分支的无命中泄漏已降至 `0/12`（报告口径）。但向量分支阈值 `VECTOR_THRESHOLD`（`θ_v`）仍停留在 `0.28`，在真实 `text-embedding-v4` 语义空间下几乎对任何中文问题都偏低：

- **可回答类（46 问）** 最低相关 `vector_score = 0.681`（`S10`），最高 `0.921`（`A03`）；
- **短问句无命中（6 问）** 最高 `vector_score = 0.393 ~ 0.555`（与可回答类之间存在 `0.555 ~ 0.681` 的清晰分离带）；
- **转写风格无命中（6 问）** 最高 `vector_score = 0.549 ~ 0.719`（其中 `N07/N08/N10` 实质提及结算/积分/风控/会员，属语料部分重合）。

结果是现值 `θ_v = 0.28` 下 **12/12（100%）的无命中问题均被向量分支放行**，导致「知识库中未找到相关内容」反幻觉铁律极少触发。

## 2. 阈值扫描对照（基于真实 `text-embedding-v4` 分数分布）

| `θ_v` | `no_hit` 总泄漏 | `short` 泄漏 | `transcript` 泄漏 | 可回答 `hit@5` | `recall@5` | 若提高 `θ_v` 后词法单独泄漏 |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `0.28`（现值） | `12/12 (100%)` | `6/6` | `6/6` | `46/46 (1.000)` | `0.989` | `1/12`（`N07`） |
| `0.55` | `6/12 (50%)` | `1/6` | `5/6` | `46/46 (1.000)` | `0.989` | `1/12` |
| **`0.58 ~ 0.65`** | **`3/12 (25%)`** | **`0/6`** | **`3/6`** | **`46/46 (1.000)`** | **`0.989`** | **`1/12`** |
| `0.72` | `1/12 (8%)` | `0/6` | `1/6` | `46/46 (1.000)` | `0.989` | `1/12` |

## 3. 备选方案

- **方案 A（推荐）**：将 `VECTOR_THRESHOLD` 由 `0.28` 调整至 **`0.60`**（处于 `0.58 ~ 0.62` 安全中点）。
  - 优点：短问句 `no_hit` 泄漏直接归零（`6/6 → 0/6`），总 `no_hit` 泄漏由 `12/12` 降至 `3/12 (25%)`，可回答类 `hit@5 = 46/46` 与 `recall@5 = 0.989` 完全无损；留有 `0.08` 裕度低于最低可回答得分 `0.681`。
  - 缺点：仅按 `text-embedding-v4` 标定；**若用户在生产态换用其他 Embedding 模型（余弦分布可能不同），需按模型重跑评测再标定**，否则存在误杀低分相关召回的风险。
- **方案 B（保守）**：保持默认 `0.28`，待补充 `text-embedding-v3` 及另一家主流 Embedding 模型分布后再统一裁定。
- **方案 C（激进）**：升至 `0.70 ~ 0.72`（不推荐，已越过 `S10=0.681` / `S19=0.686` / `M06=0.696`，虽然词法分支暂兜住 `hit@5`，但无明显裕度）。

## 4. 影响范围（若批准方案 A）

- 模块：`backend/app/domain/kb/relevance.py`（仅 `VECTOR_THRESHOLD = 0.28 → 0.60`）、`backend/tests/test_kb_relevance_and_versioning.py`、`tools/test_retrieval_eval.py`（同步阈值一致性断言）；
- 文档：`docs/04-api/04-Semantic-Explain-Ask-Overlay-Contract-v0.1.md` §1.2；
- API 字段 / Schema / DB / 前端 / 依赖：**无变更**。

## 5. 验证结果（2026-12-23 落地后）

- 架构门禁 `python tools/check-architecture.py`：**5/5 PASS，0 违规**；
- 工具单测 `backend\.venv\Scripts\python.exe -m unittest discover -s tools -p "test_*.py"`：**47 tests OK**（已同步 `tools/test_retrieval_eval.py` 4 处旧向量阈值断言）；
- 后端相关测试 `pytest backend/tests/test_kb_relevance_and_versioning.py backend/tests/test_explain_segmenter_and_rag.py -q`：**59 passed, 1 warning**；
- Mock 检索评测 `tools/eval/retrieval_eval.py --embedding mock`：
  - `short` 无命中泄漏 **`0/6 (0.0%)`**，总无命中泄漏 **`1/12 (8.33%)`**（仅 `N07` 词法分支，**向量分支泄漏 `0/12`**）；
  - 可回答类 `hit@5 = 1.000`、`MRR = 0.899`、`引用覆盖率 = 1.000`、`recall@5 = 0.957`（Mock 下较 `0.967` 微差 `0.010`；真实 `text-embedding-v4` 扫描下 `recall@5 = 0.989` 无损）。

## 6. 回滚方案与遗留

- 回滚：还原 `VECTOR_THRESHOLD = 0.28` 单行常量即可，无 Schema / 数据迁移。
- 遗留：
  1. `N07` 在提高 `θ_v` 后仍会经词法分支放行（`1/12`），因该转写长句与语料高度重合；
  2. Mock Embedding（64 维 n-gram 哈希）的向量分布远低于真实 `text-embedding-v4`，调整后 CI Mock 基线仍可依赖词法分支，但需复跑 `tools/eval/retrieval_eval.py --embedding mock` 核对无异常回退；
  3. 本次仅针对单一模型 `text-embedding-v4`；后续若接入其他 Embedding 服务商，须按本 CCR 复测。
