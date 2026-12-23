# M21-BE-010 — 限制长会议上下文查询（证据报告）

- **日期**：2026-12-23
- **分支**：`feat/wave-21-p2-backlog`
- **改动范围**：`backend/app/storage/explain_repo.py`（新增 `list_prior_segments`）、`backend/app/domain/explain/service.py`（解释与追问改用 `limit=11`）、`backend/tests/test_wave21_be010_context_limit.py`。

## 1. 一致性与边界核验

- `0 / 1 / 3 / 11 / 12 / 1000` 段下，`list_prior_segments` 返回行数严格 `≤ 11` 且不加载/不反序列化 `explanations`，`build_rolling_context` 输出与旧全量 `list_segments()` 切片逐字节一致；
- 早期段落重生成（`before_seq_num=5`、`before_seq_num=1`）严格排除后续段落；
- 完整历史、导出与纪要继续使用全量 `list_segments()`，行为不变。

## 2. 查询基准（1,000 段 + 每段约 400 字解释，10 次采样）

| 路径 | 返回行数 | P50 耗时 | Max 耗时 |
|---|---:|---:|---:|
| 旧版 `list_segments()` | 1,000 | 42.63 ms | 117.17 ms |
| 新版 `list_prior_segments(limit=11)` | **11**（-98.9%） | **7.24 ms**（~5.9×） | **8.67 ms**（~13.5×） |
