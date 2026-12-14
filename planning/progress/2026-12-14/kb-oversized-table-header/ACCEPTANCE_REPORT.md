# 超长表头与超宽表分块（21 号裁决）— 验收报告

- **日期**：2026-12-14
- **分支**：`fix/kb-table-header-oversized-header`（base `develop` @ `430f25f`）
- **Issue**：[M19-BE-002](../../../issues/wave-19/M19-BE-002.md) · **裁决**：[21 号增量裁决](../../../../docs/01-prd/21-Wave19-超长表头分块增量裁决-v1.0.md)
- **状态**：实现完成并完成一轮独立 Reviewer 复审修复，**待人工 CTO 批准 21 号裁决后方可合入 `develop`**

## 1. 交付内容

| 模块 | 变更 |
|---|---|
| `backend/app/domain/kb/chunker.py` | 常量 `OVERSIZED_HEADER_DIVISOR = 2` / `COMPACT_HEADER_DIVISOR = 4` / `MIN_CELL_CHARS = 4` / `MIN_HEADER_CELL_CHARS = 12`；`_truncate_single_row_preserving_columns` 增加 `min_cell_chars`（数据行默认 4 不变）；新增 `_format_row` / `_min_row_chars` / `_min_separator_chars` / `_max_columns_per_group` / `_split_table_by_columns` / `_single_row_chunk` / `_split_rows_with_header`；`_split_oversized_table`：超长表头 → **首个数据子块携带完整表头**（预算 = 上限 − 分隔行 − 2 − 最短行）、其余子块复写列名摘要表头（预算 1,500、每列 ≥ 12 字符）；仅表头表整表封顶；**列数 > 99 且整行切分必然超限时先按列分组（每组 ≤ 99 列）**；表头未超限且不超限时行为不变 |
| `backend/tests/test_kb_large_table_chunking.py` | +7 用例（超长表头首块完整表头 + 摘要表头 / 表头超单行上限 / 仅表头表封顶 / 中等表头回归 / 阈值边界 3000 与 3001 / 500 列分组覆盖 / 转义管道列数不变量） |
| `docs/01-prd/21-Wave19-超长表头分块增量裁决-v1.0.md` | 新增裁决（`PROPOSED`，含 §6 批准后落契约文本） |
| `planning/issues/wave-19/M19-BE-002.md` | Issue（AC / DoD / Allowed & Forbidden Modules） |
| `docs/04-api/02-Knowledge-Base-Contract-v0.1.md`、`AGENTS.md` | **本 PR 不改**（保护基线；批准后按裁决 §6 以 docs-only 提交落地） |

## 2. 门禁实测（本机，Windows）

| 命令 | 结果 |
|---|---|
| `python tools/check-architecture.py` | **PASSED** — 5 规则 / 0 违规 |
| `pytest backend/tests -q` | **397 passed**（develop 基线 390 + 本 PR 7） |
| `python -m unittest discover -s tools -p "test_*.py"` | **Ran 47 tests — OK** |
| `pytest e2e/ -q -rs` | **34 passed，0 skipped** |
| `python tools/eval/retrieval_eval.py --embedding mock` | recall@1/@3/@5 = **0.761 / 0.935 / 0.967**，MRR **0.899**，citation_coverage **1.000**（与 CCR-017 基线逐项一致） |
| 前端 typecheck / test / build | 未改动前端，**本地未执行**（CI 仍全量执行） |
| PyInstaller 冻结冒烟 12/12 | **NOT_EXECUTED**（留待发布流程） |

## 3. 效果与边界

- **无回归**：评测语料不含超长表头，检索指标与基线逐项一致；表头 ≤ `3,000` 字符且整行切分不超限的表格（含 48 列宽表、阈值边界 `3000` / `3001`）分块结果与改动前一致。
- **上限成立**：表头 > `6,000`、仅表头表、500 列宽表的所有分块均 `≤ MAX_SINGLE_TABLE_ROW_CHARS`（含复审发现的预算 off-by-one 修复）。
- **反幻觉**：不产生「纯表头、零数据行」分块——完整表头与首个数据行同块，检索命中表头必然带出数据。
- **未验证**：真实超长表头 / 超宽表文档（`.xlsx` / `.docx` / `.pdf`）的端到端导入与前端预览高亮**未在真机验证（`NOT_EXECUTED`）**；历史已入库文档需用户手动「重新解析」才会应用新规则。

## 4. 独立 Reviewer 复审修复记录（首轮「修改后复审」→ 修复）

| 级别 | 问题 | 修复 |
|---|---|---|
| Blocking | 未获批准的裁决在同一 PR 内改写保护基线契约与 `AGENTS.md` 索引 | 契约与 `AGENTS.md` 改动移出本 PR，改为裁决 §6「批准后 docs-only 落地」 |
| High | 「单块 ≤ 6000」「摘要预算 1500」在宽表下不成立（400 / 500 / 1500 列实测溢出） | 新增列数上限推导与**按列分组横向切分**（每组 ≤ 99 列），仅在整行切分必然超限时触发；预算下限改为不超过上限；补 500 列用例 |
| High | 摘要表头在宽表下退化为无列语义；纯表头分块可能把「无命中」变成带空引用的「有命中」 | 摘要表头每列至少保留 12 字符；**取消纯表头分块**，完整表头与首个数据行同块 |
| Medium | 契约写「表头自身 > 6000」而实现是「表头 + 分隔行 > 6000」；`MIN_HEADER_BUDGET_CHARS` 兜底在自定义上限下突破上限 | 裁决 §2 明确为「表头 + 分隔行」；移除会突破上限的兜底常量，预算统一 `max(1, available)` |
| Medium | `count("|")` 断言脆弱（含转义管道时原始管道数会变） | 改为按 `_split_escaped_pipe_cells` 比较列数，并补含 `\|` 的超长表头用例 |
| Low | Issue Allowed Modules 缺验收报告路径 | 已补 |

## 5. 遗留与回滚

- 遗留：摘要表头仍会截断超长列名（每列 ≥ 12 字符）；超宽表分组后同一行的不同列落在不同分块；阈值 `3,000` / 摘要预算 `1,500` / 每组 `99` 列为推导值，建议在真实语料上复核。
- 回滚：还原 `_split_oversized_table` 与新增常量 / 辅助函数；无 Schema / 数据迁移。
