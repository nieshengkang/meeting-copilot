# M17-BE-004 报告：版本感知检索（OD-038）

- **日期**：2026-12-12
- **worktree / 分支**：`F:\chongwu\wt-wave-17` / `feat/wave-17-streaming-hit-anchor-version`（未 commit / push）
- **裁决依据**：`OD-038`（已批准）；Contract 02 §2.4「版本感知加权」（主控已修订，本任务未改 `docs/**`）

## 1. 改动文件

| 文件 | 类型 | 说明 |
|---|---|---|
| `backend/app/domain/kb/versioning.py` | 新增 | `parse_version_key`（`V2.3 → (2, 3)`，无法解析为 `None`）、`canonical_version_key`（去尾随 0，`V2.0 == V2`）、`normalize_doc_family`（文件名 stem 去版本后缀并小写；`error_E035` 这类编码后缀不会被误剥离）、`extract_query_versions`（查询中 `v` 前缀版本 token）、`apply_version_weights`（RRF 融合后同族版本加权） |
| `backend/app/domain/kb/service.py` | 修改 | `search()` 在 `rrf_fuse(...)` 之后调用 `apply_version_weights(hits, cleaned_query)`；返回字段不变 |
| `tools/eval/retrieval_eval.py` | 修改 | 新增「期望版本排第 1」指标：`_expected_version_keys` / `version_first_rank`、逐条 `version` 明细、`aggregate` 的 `version_count` / `version_hit@1`、Markdown「版本感知」小节与不一致清单 |
| `tools/test_retrieval_eval.py` | 修改 | 新增 `VersionMetricTest`（top1 版本匹配 / 首个排名 / 无版本期望被排除 / 显式版本上报） |
| `backend/tests/test_kb_relevance_and_versioning.py` | 新增 | 版本键 / 族归一 / 查询版本解析单测；显式版本优先、默认仅破近邻并列、单版本族与跨族不受影响、不可解析版本、边界规模；`POST /api/v1/kb/search` 集成（显式版本优先、近邻并列取最高版本、返回字段不变） |
| `planning/progress/2026-12-12/wave-17-version-aware/after-be004/` | 新增 | 终态评测报告（`report.json` / `report.md`） |

### 权重设计（两档）

| 场景 | 首选版本 | 同族其它版本 |
|---|---|---|
| 查询显式提到版本 | `EXPLICIT_VERSION_BOOST = 1.15` | `EXPLICIT_SUPERSEDED_FACTOR = 0.85` |
| 未提到版本（同族内最高版本优先） | `PREFERRED_VERSION_BOOST = 1.005` | `SUPERSEDED_VERSION_FACTOR = 0.995` |

理由与标定（一次性模拟脚本，未入库，基于加权前的评测命中）：**两档同用强权重（1.15 / 0.85）会显著劣化**（recall@1 0.688 → 0.525，期望版本排第 1 0.875 → 0.700），因为「同族最高版本优先」会把不同章节的高版本片段推到更相关的旧版本片段之上；改为「显式版本强偏好 + 默认仅破 ≤ 1% 的近邻并列」后各项指标均提升（见 §3）。默认档因此只起近邻并列裁决作用，跨章节 / 跨族仍由内容相关性（RRF）决定。

## 2. 命令与真实结果（2026-12-12）

| 检查 | 命令 | 结果 |
|---|---|---|
| 新增单测 / 集成 | `pytest backend/tests/test_kb_relevance_and_versioning.py -q` | **18 passed** |
| 既有 kb / explain 测试 | `pytest backend/tests/test_explain_segmenter_and_rag.py backend/tests/test_kb_embedding_and_search.py backend/tests/test_kb_api.py -q` | **66 passed** |
| tools 单测 | `python -m unittest discover -s tools -p "test_*.py"` | **45 tests OK** |
| 架构门禁 | `python tools/check-architecture.py` | **5/5 PASS，0 违规** |
| 检索 / 解释 e2e（仅运行） | `pytest e2e/test_m4_mvp_explain_ask_smoke.py e2e/test_m2_kb_smoke.py -q -rs` | **9 passed** |
| 评测脚本 e2e（仅运行） | `pytest e2e/test_wave16_retrieval_eval_smoke.py -q -rs` | **2 passed** |
| 评测 Mock 端到端 | `python tools/eval/retrieval_eval.py --embedding mock --out-dir planning/progress/2026-12-12/wave-17-version-aware/after-be004` | exit 0，报告已归档 |

## 3. 评测前后对比（Mock Embedding，46 条 golden set；raw 与 explain 视图一致）

| 指标 | 基线（M16-QA-001） | M17-BE-002 后 | 终态（M17-BE-004） |
|---|---:|---:|---:|
| recall@1 | 0.688 | 0.688 | **0.738** |
| recall@3 | 0.925 | 0.925 | 0.925 |
| recall@5 | 0.963 | 0.963 | 0.963 |
| hit@1 | 0.750 | 0.750 | **0.800** |
| MRR | 0.851 | 0.851 | **0.884** |
| single_hop recall@1 / MRR | 0.781 / 0.880 | 0.781 / 0.880 | **0.844 / 0.917** |
| multi_hop recall@1 / @3 / @5 / MRR | 0.312 / 0.625 / 0.812 / 0.733 | 同左 | 0.312 / 0.625 / 0.812 / **0.754** |
| **期望版本排第 1（version_hit@1）** | 0.875（35/40） | 0.875 | **0.925（37/40）** |
| no_hit 泄漏率（词法 / 仅向量） | 1.000（6 / —） | 0.667（0 / 4） | 0.667（0 / 4） |

剩余 3 条 top1 版本不一致：`S02`（期望 V2.0，top1 V3.0——答案在旧版本，属「在哪个版本引入」类元问题，版本加权无法也不应修正）、`S14` 与 `S21`（top1 来自其它文档族，非版本问题）。`S01`（显式 V1.0）与 `S04`（显式 V2.0）已由第 2 位升至第 1 位。

## 4. Acceptance Criteria

| AC | 结论 | 依据 |
|---|---|---|
| AC-1 期望版本排第 1 高于基线且 recall@5 不下降 | 达成 | 0.875 → 0.925；recall@5 0.963 不变 |
| AC-2 查询显式提到某版本时该版本优先 | 达成 | 集成测试 + `S01` / `S04` 翻转到第 1 位 |
| AC-3 无版本信息或版本无法解析的文档不受影响；跨族排序不被破坏 | 达成（表述更正） | 单版本族不受影响；**不可解析版本视为最低版本**：同族存在可解析版本时被降权 ≤ 0.5%（默认档 `SUPERSEDED_VERSION_FACTOR = 0.995`），同族无可解析版本时不受影响；跨族高分片段不被 overtake（单测 + multi_hop recall 不变）。`versioning.py` 模块 docstring 已按复审 M5 更正 |
| AC-4 零 Schema、零契约字段变更 | 达成 | 未改 `database.py`；返回字段集合断言通过 |

## 5. Mock / Real 边界

- **REAL**：真实 FastAPI 应用（进程内 TestClient）、真实 SQLite + LanceDB + jieba/BM25 + RRF、真实上传 / 分块 / 检索、临时隔离数据目录。
- **MOCK**：64 维 Mock Embedding（n-gram 哈希投影）。
- **NOT_EXECUTED**：真实云端 Embedding；真实语料下的版本分布与文件名规范。

## 6. 遗留与风险

1. **默认档权重是在 46 条合成样本 + Mock Embedding 上标定的近邻并列裁决**（±0.5%）；真实 Embedding 下 RRF 分差分布可能不同，必要时需复核（建议纳入 `M17-QA-003` 的真实基线）。
2. **版本识别依赖两处**：查询中的 `v` 前缀 token 与文件名的版本后缀；版本只写在正文、或文件名无版本后缀时，族归一退化为文件名本身（不会误合并，但同族识别可能失效）。
3. **答案在旧版本的查询**（如 `S02`）不会被默认档修正，属已批准语义的固有取舍；可后续增加「元问题」意图识别。
4. **未做引用条目的「旧版本」UI 标注**（需 CitationItem 契约字段，按 Issue 明确不做）。
5. 加权作用于融合后的 `top_k` 列表内；池外片段不会被捞回（未扩大召回池）。
6. `tools/test_retrieval_eval.py` 按主控指示更新（不在 Issue 字面 `tools/eval/**` 内）。
