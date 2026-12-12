# M17-BE-002 报告：无命中「有效命中」判定（CCR-016）

- **日期**：2026-12-12
- **worktree / 分支**：`F:\chongwu\wt-wave-17` / `feat/wave-17-streaming-hit-anchor-version`（已提交并推送（PR #103））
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
| AC-1 `no_hit` 泄漏率为 0（Mock） | **未达成** | 短问句：泄漏率 1.000 → 0.667，**词法分支泄漏 0**，剩余 4 条全部是 Mock Embedding 的伪向量相似度 ≥ 0.28（`N01` 0.283、`N03` 0.299、`N02` 0.339、`N04` 0.397）。**该结论仅对短问句成立**：转写风格长句的词法泄漏为 5/6，见 §7（复审 H3） |
| AC-2 recall@5 不低于基线、MRR 不下降 | 达成 | single_hop 1.000、multi_hop 0.812、整体 0.963；MRR 0.851 → 0.851（终态 0.884） |
| AC-3 无有效命中时 `relation` 为无命中文案且 `citations == []` | 达成 | 既有反幻觉测试与 e2e m4 全绿 |
| AC-4 边界单测 | 达成 | 单实词、全停用词、向量高分词法零命中、得分比边界、候选为空、字母数字词边界 |
| AC-5 契约修订 | 达成 | Contract 02 §2.4 / 04 §1.2 已由主控按 CCR-016 修订 |

## 5. Mock / Real 边界

- **REAL**：真实 FastAPI 应用（进程内 TestClient）、真实 SQLite + LanceDB + jieba/BM25 + RRF、真实上传 / 分块 / 检索、临时隔离数据目录。
- **MOCK**：64 维 Mock Embedding（n-gram 哈希投影，仅字面重合、无语义）。
- **NOT_EXECUTED**：真实云端 Embedding / LLM；向量阈值 `θ_v` 的标定（`M17-QA-003`）。

## 6. 遗留与风险

1. **AC-1 在 Mock 下未达成**：剩余 4 条无命中泄漏全部来自向量分支的 Mock 伪相似度；真实 Embedding 下是否泄漏取决于 `θ_v` 标定（`M17-QA-003`）。若需在 Mock 下也归零，须改 CCR-016 规则（如向量分支与词法分支改为「且」或提高 `θ_v`），属新裁决。转写风格长句的词法泄漏见 §7。
2. **单词查询**：只有一个实词的查询（如单个错误码）无法通过词法分支，只能依赖向量分支——这是已批准规则（`N = 2`）的固有特性。
3. **停用词表是设计选择**：`relevance.py` 内置约 200 个功能词 / 疑问词 / 通用动词名词；过大会降低召回，过小会放宽词法门槛，已用评测集校准但未做真实语料验证。
4. **候选池未扩大**：有效命中在 `top_k` 融合结果内过滤；池外的高相关片段不会被捞回（未改 `top_k` 语义）。
5. `main.py` 的解释检索回调重构为模块级函数（便于测试），行为不变。
6. `tools/test_retrieval_eval.py` 依赖后端的用例在无后端依赖的环境（如 CI `architecture-gate` job）会 skip；建议后续由 QA 在该 job 安装后端依赖或把评测单测并入 backend job（`ci.yml` 不在本任务范围）。

## 7. 复审修复（H3，2026-12-12）

**背景**：独立 Reviewer 指出 CCR-016 的词法门槛固定 `MIN_TERM_HITS = 2`，而解释链路的真实查询是整段转写（默认 ≤ 150 字，背压合并更长），原 golden set 的 6 条 `no_hit` 都是 15~25 字短问句；Reviewer 用转写风格长句实测 `leak_rate = 1.0`。**本节未改判定规则**（规则变更需新裁决），只补样本、拆分报告口径并如实披露。

### 7.1 变更

| 文件 | 变更 |
|---|---|
| `tools/eval/golden_set.jsonl` | 新增 6 条转写风格 `no_hit`（`N07`~`N12`，多句、口语、含常见业务词、80~150 字，`"style": "transcript"`）：直播带货佣金 / 积分抽奖 / 上门取件与物流轨迹 / 付费订阅 / 企业发票 / 海外仓直邮；语料中均无对应主题 |
| `tools/eval/retrieval_eval.py` | golden 条目新增可选 `style`（`short` 默认 / `transcript`）；`no_hit_summary` 新增 `by_style`；Markdown「无命中类」按风格分列并新增「风格」列 |
| `tools/test_retrieval_eval.py` | 样本数上限 50 → 60；新增风格合法性、transcript 样本 ≥ 5 且 80~150 字、非法 `style` 拒绝、`by_style` 拆分共 4 项断言 |
| `tools/eval/README.md` | 样本说明（52 条：single_hop 32 / multi_hop 8 / no_hit 12）、`style` 字段、指标表（词法 / 仅向量 / `by_style` / `version_hit@1`）、explain 视图口径改为 CCR-016 有效命中、解读条目补充 H3 局限 |
| `e2e/test_wave16_retrieval_eval_smoke.py` | 样本数上限 50 → 60；新增 `by_style` 结构断言（主控补充；归属 `M17-QA-002` 的 `e2e/**`） |

### 7.2 结果（Mock，`python tools/eval/retrieval_eval.py --embedding mock --out-dir tools/eval/out`）

| 无命中类 | 样本 | 泄漏 | 泄漏率 | 词法分支泄漏 | 仅向量分支泄漏 |
|---|---:|---:|---:|---|---|
| 全部 | 12 | 10 | 0.833 | 5（`N08`~`N12`） | 5（`N01`~`N04`、`N07`） |
| 短问句 `short` | 6 | 4 | 0.667 | **0** | 4（`N01`~`N04`） |
| 转写风格 `transcript` | 6 | 6 | **1.000** | **5**（`N08`~`N12`） | 1（`N07`） |

可回答类指标不变（recall@1 0.738 / recall@3 0.925 / recall@5 0.963 / MRR 0.884 / 期望版本排第 1 0.925）。

### 7.3 结论

- **词法门槛对转写风格长句仍泄漏**：`MIN_TERM_HITS = 2` + 得分比 0.35 在 80~150 字、含多个常见业务词的转写上会被轻易满足（`N08`~`N12` 的 top1 命中各有 2~5 个实词命中）。前文「词法泄漏 6/6 → 0/6」**只对短问句成立**；解释链路的真实输入是整段转写，因此该门槛在真实输入下不足。
- **未改判定规则**（按主控指示）。可选方向（需新裁决）：按查询长度自适应门槛 / 提高 `N` / 引入实词 IDF 权重或「实词命中占查询实词的比例」/ 词法分支与向量分支改为「且」/ 先对转写段做主题相关性判断。
- 向量分支在 Mock 下仍有伪相似度泄漏（短问句 4 条、`N07` 1 条），真实 Embedding 下待 `θ_v` 标定（`M17-QA-003`）。

### 7.4 命令与结果

| 检查 | 命令 | 结果 |
|---|---|---|
| golden set 校验 | `python tools/eval/retrieval_eval.py --validate-only` | `52 queries (single_hop=32, multi_hop=8, no_hit=12)`，exit 0 |
| tools 单测 | `python -m unittest discover -s tools -p "test_*.py"` | **47 tests OK** |
| relevance / versioning 测试 | `pytest backend/tests/test_kb_relevance_and_versioning.py -q` | **18 passed** |
| 架构门禁 | `python tools/check-architecture.py` | **5/5 PASS，0 违规** |
| 评测 Mock 端到端 | `python tools/eval/retrieval_eval.py --embedding mock --out-dir tools/eval/out` | exit 0；报告归档 `planning/progress/2026-12-12/wave-17-effective-hit/after-h3/` |
