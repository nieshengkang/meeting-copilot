# CCR-017 词法命中门槛随查询长度伸缩 —— 实现与评测报告（2026-12-13）

- **范围**：`M17-BE-005`（`backend/app/domain/kb/relevance.py` + 契约 / 评测 / 测试）
- **分支 / worktree**：`fix/ccr-017-lexical-hit-ratio` @ `F:\chongwu\wt-ccr-017`（基于 `develop` `dd56612`），PR #104
- **裁决**：`CCR-017` 2026-12-13 获人工 CTO 批准；`OD-040` 关闭
- **Schema / 依赖**：零 SQLite Schema 迁移、零 API 字段变更、零新增依赖

---

## 1. 变更

| 文件 | 变更 |
|---|---|
| `backend/app/domain/kb/relevance.py` | 新增 `TERM_HIT_RATIO = 0.25` 与 `min_term_hits(n) = max(2, ceil(0.25 × n))`；`evaluate_hit` 词法分支改用该门槛（按去重后的实词数）；向量分支 `0.28` 不变 |
| `backend/tests/test_kb_relevance_and_versioning.py` | 新增 3 条用例：门槛伸缩边界（0 / 1 / 8 / 9 / 12 / 20 / 30）、长查询（20 实词）词法分支需 5 个命中且向量分支不受影响、`select_effective_hits` 端到端长查询 |
| `tools/eval/golden_set.jsonl` | 新增 6 条转写风格**可回答**护栏样本 `A01`~`A06`（复述型单跳 5 条 + 多跳 1 条，80~150 字），共 58 条 |
| `tools/test_retrieval_eval.py` | 常量断言补 `TERM_HIT_RATIO == 0.25` |
| `tools/eval/README.md` | 有效命中口径、指标解读与护栏样本说明同步 |
| `docs/04-api/04-…` / `02-…` | §1.2 词法门槛改为 `max(2, ceil(0.25 × 查询实词数))`；§6 修订记录；Contract 02 指针补 CCR-017 |

## 2. 评测对比（Mock Embedding，同一份 58 条 golden set）

「前」= 固定门槛 `N = 2`（评测时把 `TERM_HIT_RATIO` 临时置 0），「后」= `max(2, ceil(0.25 × 实词数))`。报告见 `before/` 与 `after/`。

| 指标 | CCR-017 前 | CCR-017 后 |
|---|---:|---:|
| `no_hit` 泄漏（12 条） | 10 / 12（词法 5 · 仅向量 5） | 10 / 12（**词法 0** · 仅向量 10） |
| 短问句 `short`（6 条） | 4 / 6（词法 0 · 仅向量 4） | 4 / 6（词法 0 · 仅向量 4） |
| 转写风格 `transcript`（6 条） | 6 / 6（**词法 5** · 仅向量 1） | 6 / 6（**词法 0** · 仅向量 6） |
| 可回答类（46 条，含 6 条转写风格）recall@1 / @3 / @5 | 0.761 / 0.935 / 0.967 | 0.761 / 0.935 / 0.967 |
| 可回答类 MRR | 0.899 | 0.899 |

**结论**：

- 词法门槛随实词数伸缩后，转写风格长句的词法泄漏从 5/6 归零；新增的 6 条转写风格可回答样本在前后两种规则下召回与排序完全一致（长查询下未见过严导致的漏命中）。
- 剩余泄漏全部来自向量分支（`vector_score ≥ 0.28`）。这些 `no_hit` 样本按设计含大量与语料相邻的业务词，真实 Embedding 对「话题相邻但无关」的文本也可能 ≥ 0.28，是否消失取决于 `θ_v` 标定（`M17-QA-003`），不能预先归因于 Mock。CCR-017 只闭合了词法分支，向量分支的残余产品风险与合入前相同。

## 3. 门禁（本机实测）

| 检查 | 命令 | 结果 |
|---|---|---|
| 架构门禁 | `python tools/check-architecture.py` | 5/5 PASS，0 违规 |
| tools 单测 | `python -m unittest discover -s tools -p "test_*.py"` | 47 OK |
| relevance / versioning | `pytest backend/tests/test_kb_relevance_and_versioning.py -q` | 21 passed |
| 后端全量 | `pytest backend/tests -q` | 324 passed |
| e2e | `pytest e2e -q -rs` | 31 passed，0 skip |
| 评测 | `python tools/eval/retrieval_eval.py --embedding mock` | exit 0 |

前端未改动。

## 4. Mock / Real 边界

- **REAL**：真实 FastAPI 应用、SQLite + LanceDB + BM25/RRF、真实上传 / 分块 / 检索。
- **MOCK**：64 维 Embedding（`is_mock=true`）、Mock LLM。
- **NOT_EXECUTED**：真实云端 Embedding 基线（`M17-QA-003`）；真实会议转写分布。

## 5. 遗留与风险

- 向量阈值 `θ_v` 未标定；真实 Embedding 下需复核 `0.25` 比例与 `0.28` 阈值。
- 长转写段里只提一个标识符 / 罕见词（错误码、版本号、专有名词）的场景：定义该标识符的片段通常只有 1~2 个实词重合，词法门槛升高后只能依赖向量分支；评测语料暂无标识符类样本（独立 Reviewer 建议的后续护栏）。
- `M17-BE-002` 的 AC-1（`no_hit` 泄漏率 0）在 Mock 下仍未达成（剩余为仅向量泄漏）。
