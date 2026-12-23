# M21-BE-008 — 缓存分词和 BM25 索引（证据报告）

- **日期**：2026-12-23
- **分支**：`feat/wave-21-p2-backlog`
- **改动范围**：`backend/app/storage/kb_repo.py`（`get_searchable_generation`）、`backend/app/domain/kb/search.py`（`BM25CacheEntry` / `BoundedBM25Cache` 单飞行冷建合并 + LRU）、`backend/app/domain/kb/service.py`（接入代次缓存 + `_bump_kb_epoch` 全写入失效）、`backend/tests/test_wave21_be008_bm25_cache.py`。

## 1. 性能基准（合成语料，Windows Python 3.13）

| 分块规模 | 冷建耗时（含分词+建索引） | 热查询 P50 | 热查询 P95 | 估算内存占用 |
|---:|---:|---:|---:|---:|
| 100 | 977.4 ms（含首次加载 jieba 词典） | 0.23 ms | 0.88 ms | 0.06 MB |
| 1,000 | 207.4 ms | 1.36 ms | **1.58 ms**（目标 ≤ 200 ms） | 0.63 MB |
| 5,000 | 1,104.0 ms | 9.31 ms | 10.37 ms | 3.16 MB |

## 2. 检索语义一致性（58 问 Mock 基线）

- `tools/eval/retrieval_eval.py --embedding mock`（14 篇 / 100 分块，完整混合检索延迟均值 `99.24 ms`、P95 `125 ms`，满足 PRD `500 ms`）：
  - `raw`：`recall@1=0.761 / recall@3=0.935 / recall@5=0.967 / MRR=0.899 / citation_coverage=1.000`
  - `explain`：`recall@1=0.761 / recall@3=0.924 / recall@5=0.957 / MRR=0.899 / citation_coverage=1.000`
- `score_bm25_entry` 与未缓存 `bm25_rank` 逐条得分/排序完全一致。
- 空库经 `get_searchable_generation` 直接短路返回，零分词、零缓存构建；MCP Server 保持只读无网络未改动。
