# M21-BE-007 Wave 21-R1 返工记录（2026-12-22）

- 任务：M21-BE-007 引用合法性与证据一致性（工作组 A · Backend / AI）
- 返工项：**R1-06 [Low] `validate_citation_references` 在有任何引用时吞掉全部换行，破坏原文排版**
- 来源：`planning/progress/2026-12-22/wave-21-r1/REVIEW_FINDINGS.md:49-53`
- 基线：`develop@f337d8ef4e4995e7bf1d3b5c95e8f0ea6e925fb9`（v1.12.2 / Schema v7，工作区未提交）
- 状态：**已修复，目标测试通过**（仅修复 R1-06；未改契约/Schema/开关/版本号/台账，未 commit/push）

## 1. 根因与复现

`backend/app/domain/explain/evidence.py:1155`（修前）的 `_CLAUSE_SPLIT_RE = re.compile(r"(?<=[。！？!?；;])|\n+")` 没有捕获组，`re.split` 会丢弃匹配到的 `\n+` 分隔符，随后 `"".join(pieces)` 把相邻两行直接粘成一行。

复现（修前实测）：`validate_citation_references("第一行 [#1]。\n第二行无引用\n第三行 [#99]。", ...)` 返回文本 `'第一行 [#1]。第二行无引用第三行 [#99]。...（引用校验未通过，待核对）'`，`\n` 计数 0。修前 3 条新增多行用例全失败：`3 failed, 23 deselected, 1 warning in 1.45s`（`m21-be-007_rework_RED_BEFORE.txt`）。

## 2. 修复内容

- `backend/app/domain/explain/evidence.py`：`_CLAUSE_SPLIT_RE` 加外层捕获组，改为 `re.compile(r"((?<=[。！？!?；;])|\n+)")`，并加注释说明必须保留分隔符（R1-06）。`re.split` 返回列表保留捕获到的 `\n` 段，`"".join(pieces)` 原样恢复换行；零宽 `(?<=[。！？!?；;])` 分支的空捕获项对 join 无影响。其余校验逻辑不改。
- `backend/tests/test_wave21_be007_citation_validity.py`：新增 3 条多行用例：
  - `test_r1_06_validate_citation_references_preserves_multiline_layout`（直接调用：2 个 `\n` 原样、第 2 行独立、第 3 行越界 #99 摘除+待核对）
  - `test_r1_06_multiline_relation_stream_final_keeps_newlines`（explainer 终稿）
  - `test_r1_06_multiline_ask_answer_keeps_newlines`（asker 终稿）
- 只改 `evidence.py` 的 1 行 regex（+2 行注释）与本卡测试文件；无新字段/无契约影响；`explainer.py`/`asker.py` 的既有调用无需改。

## 3. 测试证据（workdir 仓库根，`$env:PYTHONUTF8='1'`）

| 阶段 | 命令 | 退出码 | 结果 | 文件 |
|---|---|---:|---|---|
| 红（临时还原旧 regex） | `backend\.venv\Scripts\python.exe -m pytest backend/tests/test_wave21_be007_citation_validity.py -q -rs -k r1_06` | 1 | **3 failed, 23 deselected, 1 warning in 1.45s** | `m21-be-007_rework_RED_BEFORE.txt` |
| 绿（修复后） | 同上 | 0 | **3 passed, 23 deselected, 1 warning in 1.21s** | `m21-be-007_rework_AFTER.txt` |
| 目标文件全量 | `backend\.venv\Scripts\python.exe -m pytest backend/tests/test_wave21_be007_citation_validity.py -q -rs` | 0 | **26 passed, 1 warning in 2.45s** | `m21-be-007_rework_TARGETED_AFTER.txt` |
| 相邻回归 | 目标文件 + `test_explain_segmenter_and_rag.py` + `test_explain_api_and_ws.py` + `test_wave21_be001_empty_response_isolation.py` + `test_wave21_be002_summary_coverage.py` + `test_wave21_int001_stop_summary.py` | 0 | **130 passed, 1 warning in 44.36s** | `m21-be-007_rework_RELATED_AFTER.txt` |
| 架构 | `backend\.venv\Scripts\python.exe tools\check-architecture.py` | 0 | Architecture gate PASSED：5 checked, 0 skipped, 0 violations | `m21-be-007_rework_ARCH.txt` |
| 空白 | `git diff --check -- backend/app/domain/explain/evidence.py backend/tests/test_wave21_be007_citation_validity.py` | 0 | 无输出 | — |

未重跑全量：本轮仅 1 行 regex + 3 条测试，目标文件 26 passed 与相邻 130 passed、架构 0 违规足以覆盖本修复；原 `M21-BE-007/REPORT.md` 的全量 590 passed 仍是上一轮记录（非本轮宣称）。

## 4. 边界

- 不改变其他行为（编号有效性、硬冲突判定、待核对文案均同前）。
- 无 Schema / 契约 / 开关 / 版本号 / 台账改动，无 commit / push；无候选 SHA。
- 待独立复核。
