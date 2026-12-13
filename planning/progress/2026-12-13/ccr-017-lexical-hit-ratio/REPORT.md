# CCR-017 词法命中门槛随查询长度伸缩 —— 实现与评测报告（2026-12-13）

- **范围**：`M17-BE-005`（`backend/app/domain/kb/relevance.py` + 契约 / 评测 / 测试）
- **分支 / worktree**：`fix/ccr-017-lexical-hit-ratio` @ `F:\chongwu\wt-ccr-017`（基于 `develop` `dd56612`）
- **裁决**：`CCR-017` 2026-12-13 获人工 CTO 批准；`OD-040` 关闭
- **Schema / 依赖**：零 SQLite Schema 迁移、零 API 字段变更、零新增依赖

---

## 1. 变更

| 文件 | 变更 |
|---|---|
| `backend/app/domain/kb/relevance.py` | 新增 `TERM_HIT_RATIO = 0.25` 与 `min_term_hits(n) = max(2, ceil(0.25 × n))`；`evaluate_hit` 词法分支改用该门槛；向量分支 `0.28` 不变 |
| `backend/tests/test_kb_relevance_and_versioning.py` | 新增 2 条用例：门槛伸缩边界（0 / 1 / 8 / 9 / 12 / 20 / 30）、长查询（20 实词）词法分支需 5 个命中且向量分支不受影响 |
| `tools/test_retrieval_eval.py` | 常量断言补 `TERM_HIT_RATIO == 0.25` |
| `tools/eval/README.md` | 有效命中口径与指标解读同步 |
| `docs/04-api/04-…` | §1.2 词法门槛改为 `max(2, ceil(0.25 × 查询实词数))`；§6 修订记录 |

## 2. 评测对比（Mock Embedding，`tools/eval/retrieval_eval.py --embedding mock`）

| 指标 | CCR-017 前 | CCR-017 后 |
|---|---:|---:|
| `no_hit` 泄漏（全部 12 条） | 10 / 12（词法 5 · 仅向量 5） | 10 / 12（**词法 0** · 仅向量 10） |
| 短问句 `short`（6 条） | 4 / 6（词法 0 · 仅向量 4） | 4 / 6（词法 0 · 仅向量 4） |
| 转写风格 `transcript`（6 条） | 6 / 6（**词法 5** · 仅向量 1） | 6 / 6（**词法 0** · 仅向量 6） |
| 可回答类 recall@1 / @3 / @5 | 0.738 / 0.925 / 0.963 | 0.738 / 0.925 / 0.963 |
| 可回答类 MRR | 0.884 | 0.884 |

**结论**：词法门槛随实词数伸缩后，转写风格长句的词法泄漏从 5/6 归零，可回答类召回与排序不变。剩余泄漏全部来自向量分支——在 64 维 Mock Embedding 下无关文本也会出现 `≥ 0.28` 的伪相似度，属 Mock 假象；真实 Embedding 下的 `θ_v` 标定仍待 `M17-QA-003`。

## 3. 门禁（本机实测）

| 检查 | 命令 | 结果 |
|---|---|---|
| 架构门禁 | `python tools/check-architecture.py` | 5/5 PASS，0 违规 |
| tools 单测 | `python -m unittest discover -s tools -p "test_*.py"` | 47 OK |
| relevance / versioning | `pytest backend/tests/test_kb_relevance_and_versioning.py -q` | 20 passed |
| 后端全量 | `pytest backend/tests -q` | 见 PR CI |
| e2e | `pytest e2e -q -rs` | 见 PR CI |
| 评测 | `python tools/eval/retrieval_eval.py --embedding mock` | exit 0（报告见 `after/`） |

## 4. Mock / Real 边界

- **REAL**：真实 FastAPI 应用、SQLite + LanceDB + BM25/RRF、真实上传 / 分块 / 检索。
- **MOCK**：64 维 Embedding（`is_mock=true`）、Mock LLM。
- **NOT_EXECUTED**：真实云端 Embedding 基线（`M17-QA-003`）；真实会议转写分布。

## 5. 遗留

- 向量阈值 `θ_v` 未标定；真实 Embedding 下需复核 `0.25` 比例与 `0.28` 阈值。
- `M17-BE-002` 的 AC-1（`no_hit` 泄漏率 0）在 Mock 下仍未达成（剩余为仅向量泄漏）。
