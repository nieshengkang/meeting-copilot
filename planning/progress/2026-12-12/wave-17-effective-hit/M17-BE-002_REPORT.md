# M17-BE-002 报告：无命中「有效命中」判定（CCR-016）

- **日期**：2026-12-12
- **worktree / 分支**：`F:\chongwu\wt-wave-17` / `feat/wave-17-streaming-hit-anchor-version`（未 commit / push）
- **裁决依据**：[CCR-016](../../../ccr/CCR-016-effective-hit-definition.md)（已批准）；Contract 04 §1.2「有效命中定义」、Contract 02 §2.4（主控已修订，本任务未改 `docs/**`）

## 1. 改动文件

| 文件 | 类型 | 说明 |
|---|---|---|
| `backend/app/domain/kb/relevance.py` | 新增 | 常量 `VECTOR_THRESHOLD=0.28` / `MIN_TERM_HITS=2` / `BM25_RATIO=0.35` / `MIN_TERM_LENGTH=2`；`extract_content_terms`（jieba 精确模式、去停用词、去重）、`count_term_hits`（字母数字词按词边界匹配）、`HitRelevance` + `evaluate_hit` / `is_effective_hit`、`max_bm25_score`、`select_effective_hits` |
| `backend/app/main.py` | 修改 | 移除内联过滤 `h.bm25_score > 0.0 or h.vector_score >= 0.28`；新增模块级 `search_effective_hits_for_explain(...)`（便于测试），闭包 `_kb_search_for_explain` 改为委派；`POST /api/v1/kb/search` 不变 |
| `tools/eval/retrieval_eval.py` | 修改 | 删除硬编码阈值；新增 `_backend_module` 惰性导入后端 `relevance`（单一事实来源，不复制规则）；`explain_decisions` / `is_explain_eligible(hit, *, query, max_bm25_score)` / `explain_view(hits, *, query)`；逐命中 `explain_cause` / `explain_term_hits`；`no_hit` 汇总拆分「词法泄漏 / 仅向量泄漏」 |
| `tools/test_retrieval_eval.py` | 修改 | 按新规则重写 `ExplainFilterTest`；`BackendMirrorTest` 改为断言「main.py 使用 `select_effective_hits` 且不再有旧内联过滤、eval 不再自带阈值常量、委派后端」；依赖后端的用例加 `requires_backend` 跳过守卫（按主控指示更新，虽不在 Issue 字面 `tools/eval/**` 内） |
| `backend/tests/test_kb_relevance_and_versioning.py` | 新增 | relevance 单测（实词提取、词边界命中、向量阈值、词法双条件、单实词 / 全停用词 / 向量高分词法零命中 / 候选为空等边界）+ 解释链路集成（`search_effective_hits_for_explain`） |
| `planning/progress/2026-12-12/wave-17-effective-hit/{before,after-be002}/` | 新增 | 评测前后报告（`report.json` / `report.md`） |

## 2. 命令与真实结果（2026-12-12）

| 检查 | 命令 | 结果 |
|---|---|---|
| 新增单测 / 集成 | `pytest backend/tests/test_kb_relevance_and_versioning.py -q` | **18 passed**（其中 relevance 相关 14 项；版本相关 4 项属 M17-BE-004） |
| 既有 kb / explain 测试 | `pytest backend/tests/test_explain_segmenter_and_rag.py backend/tests/test_kb_embedding_and_search.py backend/tests/test_kb_api.py -q` | **66 passed** |
| tools 单测 | `python -m unittest discover -s tools -p "test_*.py"` | **45 tests OK** |
| 架构门禁 | `python tools/check-architecture.py` | **5/5 PASS，0 违规** |
| 解释链路 e2e（仅运行） | `pytest e2e/test_m4_mvp_explain_ask_smoke.py e2e/test_m2_kb_smoke.py -q -rs` | **9 passed** |
| 评测脚本 e2e（仅运行） | `pytest e2e/test_wave16_retrieval_eval_smoke.py -q -rs` | **2 passed** |
| 评测 Mock 端到端 | `python tools/eval/retrieval_eval.py --embedding mock --out-dir planning/progress/2026-12-12/wave-17-effective-hit/after-be002` | exit 0，报告已归档 |

> 环境备注：`tools/test_check_architecture.py`（门禁自测，非本任务范围）在设置 `PYTHONIOENCODING=utf-8` 时会因子进程输出编码报 `TypeError`（M16-QA-001 报告已记录）；不设该变量时全绿。本任务未改该文件。

## 3. 评测前后对比（Mock Embedding，46 条 golden set）

| 指标（explain 视图） | before | after M17-BE-002 | after M17-BE-004（终态） |
|---|---:|---:|---:|
| recall@1 / @3 / @5 | 0.688 / 0.925 / 0.963 | 0.688 / 0.925 / 0.963 | 0.738 / 0.925 / 0.963 |
| MRR | 0.851 | 0.851 | 0.884 |
| single_hop recall@5 | 1.000 | 1.000 | 1.000 |
| multi_hop recall@5 | 0.812 | 0.812 | 0.812 |
| no_hit 泄漏率 | **1.000**（6/6） | **0.667**（4/6） | 0.667（4/6） |
| └ 词法分支泄漏 | 6/6 | **0/6** | 0/6 |
| └ 仅向量分支泄漏 | — | 4/6（`N01`~`N04`） | 4/6 |
| 可回答类平均 explain 命中数 | 4.85 / 5 | 3.92 / 5 | 3.92 / 5 |
| 可回答类 explain 命中为 0 的样本 | 0 | 0 | 0 |

## 4. Acceptance Criteria

| AC | 结论 | 依据 |
|---|---|---|
| AC-1 `no_hit` 泄漏率为 0（Mock） | **未达成** | 泄漏率 1.000 → 0.667；**词法分支泄漏 0**（本波规则要解决的问题已闭环），剩余 4 条全部是 Mock Embedding 的伪向量相似度 ≥ 0.28（`N01` 0.283、`N03` 0.299、`N02` 0.339、`N04` 0.397） |
| AC-2 recall@5 不低于基线、MRR 不下降 | 达成 | single_hop 1.000、multi_hop 0.812、整体 0.963；MRR 0.851 → 0.851（终态 0.884） |
| AC-3 无有效命中时 `relation` 为无命中文案且 `citations == []` | 达成 | 既有反幻觉测试与 e2e m4 全绿 |
| AC-4 边界单测 | 达成 | 单实词、全停用词、向量高分词法零命中、得分比边界、候选为空、字母数字词边界 |
| AC-5 契约修订 | 达成 | Contract 02 §2.4 / 04 §1.2 已由主控按 CCR-016 修订 |

## 5. Mock / Real 边界

- **REAL**：真实 FastAPI 应用（进程内 TestClient）、真实 SQLite + LanceDB + jieba/BM25 + RRF、真实上传 / 分块 / 检索、临时隔离数据目录。
- **MOCK**：64 维 Mock Embedding（n-gram 哈希投影，仅字面重合、无语义）。
- **NOT_EXECUTED**：真实云端 Embedding / LLM；向量阈值 `θ_v` 的标定（`M17-QA-003`）。

## 6. 遗留与风险

1. **AC-1 在 Mock 下未达成**：剩余 4 条无命中泄漏全部来自向量分支的 Mock 伪相似度；真实 Embedding 下是否泄漏取决于 `θ_v` 标定（`M17-QA-003`）。若需在 Mock 下也归零，须改 CCR-016 规则（如向量分支与词法分支改为「且」或提高 `θ_v`），属新裁决。
2. **单词查询**：只有一个实词的查询（如单个错误码）无法通过词法分支，只能依赖向量分支——这是已批准规则（`N = 2`）的固有特性。
3. **停用词表是设计选择**：`relevance.py` 内置约 200 个功能词 / 疑问词 / 通用动词名词；过大会降低召回，过小会放宽词法门槛，已用评测集校准但未做真实语料验证。
4. **候选池未扩大**：有效命中在 `top_k` 融合结果内过滤；池外的高相关片段不会被捞回（未改 `top_k` 语义）。
5. `main.py` 的解释检索回调重构为模块级函数（便于测试），行为不变。
6. `tools/test_retrieval_eval.py` 依赖后端的用例在无后端依赖的环境（如 CI `architecture-gate` job）会 skip；建议后续由 QA 在该 job 安装后端依赖或把评测单测并入 backend job（`ci.yml` 不在本任务范围）。
