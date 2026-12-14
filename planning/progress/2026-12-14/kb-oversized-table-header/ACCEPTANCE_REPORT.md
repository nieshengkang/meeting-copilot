# 超长表头分块（21 号裁决）— 验收报告

- **日期**：2026-12-14
- **分支**：`fix/kb-table-header-oversized-header`（base `develop` @ `430f25f`）
- **Issue**：[M19-BE-002](../../../issues/wave-19/M19-BE-002.md) · **裁决**：[21 号增量裁决](../../../../docs/01-prd/21-Wave19-超长表头分块增量裁决-v1.0.md)
- **状态**：实现完成，**待人工 CTO 批准 21 号裁决后方可合入 `develop`**

## 1. 交付内容

| 模块 | 变更 |
|---|---|
| `backend/app/domain/kb/chunker.py` | 新增常量 `OVERSIZED_HEADER_DIVISOR = 2` / `COMPACT_HEADER_DIVISOR = 4` / `MIN_HEADER_BUDGET_CHARS = 64`；`_split_oversized_table`：表头 + 分隔行 > `3,000` 字符时完整表头独立成块（自身超 `6,000` 则保列数截断）并排在最前，数据子块复写列名摘要表头（预算 `1,500` 字符、列数与管道符不变）；仅表头表按表头块封顶；表头未超限时行为不变；`chunk_markdown` 文档串同步 |
| `backend/tests/test_kb_large_table_chunking.py` | +4 用例（超长表头独立成块 + 摘要表头 / 表头超单行上限 / 仅表头表封顶 / 中等表头回归） |
| `docs/01-prd/21-Wave19-超长表头分块增量裁决-v1.0.md` | 新增裁决（`PROPOSED`，待批准） |
| `docs/04-api/02-Knowledge-Base-Contract-v0.1.md` | §2.2 补「超长表头例外」；§5 修订记录 |
| `AGENTS.md` | §6 裁决索引新增 21 号，尾注 `11~21` |

## 2. 门禁实测（本机，Windows）

| 命令 | 结果 |
|---|---|
| `python tools/check-architecture.py` | **PASSED** — 5 规则 / 0 违规 |
| `pytest backend/tests -q` | **394 passed**（develop 基线 390 + 本 PR 4） |
| `python -m unittest discover -s tools -p "test_*.py"` | **Ran 47 tests — OK** |
| `pytest e2e/ -q -rs` | **34 passed，0 skipped** |
| `python tools/eval/retrieval_eval.py --embedding mock` | recall@1/@3/@5 = **0.761 / 0.935 / 0.967**，MRR **0.899**，citation_coverage **1.000**（与 CCR-017 基线一致） |
| 前端 typecheck / test / build | 未改动前端，**本地未执行**（CI 仍全量执行） |
| PyInstaller 冻结冒烟 12/12 | **NOT_EXECUTED**（留待发布流程） |

## 3. 效果与边界

- **无回归**：评测语料不含超长表头，检索指标与基线逐项一致；表头 ≤ `3,000` 字符的表格（含 48 列宽表用例）分块结果与改动前完全一致。
- **超长表头**：完整表头只保留一份（可独立召回、可作为出处引用），数据子块仍带列名摘要，LLM 不会看到无列语义的裸数值；单块永不超过 `6,000` 字符，杜绝 Embedding 静默截断。
- **未验证**：真实超长表头文档（`.xlsx` / `.docx` / `.pdf`）的端到端导入与前端预览高亮**未在真机验证（`NOT_EXECUTED`）**；历史已入库文档需用户手动「重新解析」才会应用新规则。

## 4. 遗留与回滚

- 遗留：摘要表头会缩短超长列名，极端列名下需依赖完整表头块理解列语义；阈值 `3,000` 与摘要预算 `1,500` 为经验值，可在真实语料上复核。
- 回滚：还原 `_split_oversized_table` 与新增常量；无 Schema / 数据迁移。
