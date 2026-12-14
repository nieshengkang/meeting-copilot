# 超长表头与超宽表分块（21 号裁决）— 验收报告

- **日期**：2026-12-14
- **分支**：`fix/kb-table-header-oversized-header`（base `develop` @ `430f25f`）
- **Issue**：[M19-BE-002](../../../issues/wave-19/M19-BE-002.md) · **裁决**：[21 号增量裁决](../../../../docs/01-prd/21-Wave19-超长表头分块增量裁决-v1.0.md)
- **状态**：实现完成并完成**两轮**独立 Reviewer 审查与修复，**待人工 CTO 批准 21 号裁决后方可合入 `develop`**

## 1. 交付内容

| 模块 | 变更 |
|---|---|
| `backend/app/domain/kb/chunker.py` | 常量 `OVERSIZED_HEADER_DIVISOR = 2` / `COMPACT_HEADER_DIVISOR = 4` / `MIN_CELL_CHARS = 4` / `MIN_HEADER_CELL_CHARS = 12`；`_truncate_single_row_preserving_columns` 增加 `min_cell_chars`（数据行默认 4 不变）；新增 `_format_row` / `_min_row_chars` / `_max_columns_per_group` / `_split_table_by_columns`（**每组重复首列作为行标识**、分隔行列数不匹配时重建）/ `_single_row_chunk` / `_split_rows_with_header` / `_clamp_pieces`（最后兜底硬裁）；`_split_oversized_table`（impl + 兜底包装）：超长表头 → **首个数据子块携带完整表头**（预算 = 上限 − 分隔行 − 2 − `min(最短行, 首行长度)`）、其余子块复写列名摘要表头（预算 1,500、被截断列名 ≥ 约 12 字符）；仅表头表整表封顶且分组后逐组再封顶；**列数 > 99 且整行切分必然超限时先按列分组（每组 ≤ 99 列）**；触发条件改用**实际分隔行长度**；表头未超限且整行切分不超限时行为不变 |
| `backend/tests/test_kb_large_table_chunking.py` | **+11 用例**（超长表头首块完整表头 + 摘要表头 / 表头超单行上限 / 仅表头表封顶 / 中等表头回归 / 阈值边界 3000 与 3001 / 500 列分组 + 首列重复 + 组内行序 / 仅表头宽表封顶 / 超长分隔行 / 畸形分隔行 / 短首行不截断表头 / 转义管道列数不变量） |
| `docs/01-prd/21-Wave19-超长表头分块增量裁决-v1.0.md` | 新增裁决（`PROPOSED`，含 §6 批准后落契约文本） |
| `planning/issues/wave-19/M19-BE-002.md` | Issue（AC / DoD / Allowed & Forbidden Modules） |
| `docs/04-api/02-Knowledge-Base-Contract-v0.1.md`、`AGENTS.md` | **本 PR 不改**（保护基线；批准后按裁决 §6 以 docs-only 提交落地） |

## 2. 门禁实测（本机，Windows）

| 命令 | 结果 |
|---|---|
| `python tools/check-architecture.py` | **PASSED** — 5 规则 / 0 违规 |
| `pytest backend/tests -q` | **401 passed**（develop 基线 390 + 本 PR 11） |
| `python -m unittest discover -s tools -p "test_*.py"` | **Ran 47 tests — OK** |
| `pytest e2e/ -q -rs` | **34 passed，0 skipped** |
| `python tools/eval/retrieval_eval.py --embedding mock` | recall@1/@3/@5 = **0.761 / 0.935 / 0.967**，MRR **0.899**，citation_coverage **1.000**（与 CCR-017 基线逐项一致） |
| base vs HEAD 逐字节对比（14 个 `tools/eval/fixtures/*.md` + 90 组合成表） | **非超长表头场景 0 处差异**；36 处差异全部为 `表头 + 分隔行 > 3,000` 的预期变更 |
| 前端 typecheck / test / build | 未改动前端，**本地未执行**（CI 仍全量执行） |
| PyInstaller 冻结冒烟 12/12 | **NOT_EXECUTED**（留待发布流程） |

## 3. 效果与边界

- **无回归**：评测语料不含超长表头，检索指标与基线逐项一致；表头 ≤ `3,000` 字符且整行切分不超限的表格（含 48 列宽表、阈值边界 `3000` / `3001`）分块结果与改动前一致。
- **上限成立**：表头 > `6,000`、仅表头宽表（1500 列）、超长分隔行、畸形分隔行、500 列宽表的所有分块均 `≤ MAX_SINGLE_TABLE_ROW_CHARS`（极端情形由 `_clamp_pieces` 硬裁兜底）。
- **反幻觉**：不产生「纯表头、零数据行」分块——完整表头与首个数据行同块。
- **可判行**：超宽表每组重复首列作为行标识，组内行序不变。
- **未验证**：真实超长表头 / 超宽表文档（`.xlsx` / `.docx` / `.pdf`）的端到端导入与前端预览高亮**未在真机验证（`NOT_EXECUTED`）**；历史已入库文档需用户手动「重新解析」才会应用新规则。

## 4. 独立 Reviewer 审查修复记录

**首轮（结论「修改后复审」）**

| 级别 | 问题 | 修复 |
|---|---|---|
| Blocking | 未获批准的裁决在同一 PR 内改写保护基线契约与 `AGENTS.md` 索引 | 契约与 `AGENTS.md` 改动移出本 PR，改为裁决 §6「批准后 docs-only 落地」 |
| High | 「单块 ≤ 6000」「摘要预算 1500」在宽表下不成立 | 新增列数上限推导与按列分组横向切分；预算不再使用会突破上限的兜底常量 |
| High | 摘要表头退化 + 纯表头分块的空引用风险 | 摘要表头被截断列名 ≥ 约 12 字符；**取消纯表头分块** |
| Medium | 契约写「表头自身 > 6000」而实现是「表头 + 分隔行 > 6000」；MIN 兜底突破上限 | 裁决 §2 明确为「表头 + 分隔行」；移除兜底常量 |
| Medium | `count("\|")` 断言脆弱 | 改按 `_split_escaped_pipe_cells` 比较列数并补含 `\|` 用例 |

**复审（结论「修改后复审」）**

| 级别 | 问题 | 修复 |
|---|---|---|
| Medium | 仅表头宽表分组后直接返回、未逐组封顶；分隔行列数不匹配回退时仍可越限 | 仅表头分支改为逐组递归；`_split_table_by_columns` 在分隔行列数不匹配时按表头列数重建；新增 `_clamp_pieces` 最后兜底；补 1500 列仅表头表与畸形分隔行用例 |
| Medium | 触发条件用理论最短分隔行，预算用最短行，但分隔行原样输出 → 越限 | 触发条件与预算改用**实际 `len(sep_line)`**；普通路径条件限定为「非超长表头」；补超长分隔行用例 |
| Medium | 分组后非首组不含首列、无法判行 | **每组重复首列作为行标识**；测试补首列重复与组内行序断言；裁决 §2 / §4 / §6 同步 |
| Low | 首块完整表头预算用理论最短行导致不必要截断 | 预算改用 `min(最短行, 首行长度)`；补短首行用例 |
| Low | 「每列至少保留 12 字符」措辞不精确 | 裁决 / Issue 改为「被截断的列名至少保留约 12 字符（去尾空白 / 转义后可能略少）」 |
| Low | `max_single_row_chars` 为内部参数，小上限下可能对非超限表触发分组 | docstring 明确说明；默认参数下非超限表不触发（已用 base vs HEAD 对比验证） |
| Low | 裁决仍 `PROPOSED` 而代码已实现 | **流程门禁**：合并前须 CTO 批准（未自行绕过）；批准后按 §6 走 docs-only 落契约 |

## 5. 遗留与回滚

- 遗留：摘要表头仍会截断超长列名；超宽表分组后同一行的不同列落在不同分块（每组重复首列）；极端畸形 / 超长分隔行情形由硬裁兜底，可能破坏该分块的行结构；阈值 `3,000` / 摘要预算 `1,500` / 每组 `99` 列为推导值，建议在真实语料上复核；检索侧对「分组后无首列分块」的引用可读性未度量（本 PR 禁改 `relevance.py` / `tools/eval`，建议另立 Issue）。
- 回滚：还原 `_split_oversized_table` 与新增常量 / 辅助函数；无 Schema / 数据迁移。
