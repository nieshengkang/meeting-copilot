# M29-QA-501 验证与交付证据

- **日期**：`2026-12-29`
- **工作树 / 分支**：`F:/chongwu-projects/meeting-copilot-w29-5-b1`（`feat/wave29-5-batch1`）
- **前驱提交**：`15316b3`（`M29-GOV-501` 独立复审 `建议通过` 已归档）
- **代码集成基线**：`3a87cf3606f7b6cfb12085f9c3388bddae399afa`（签审 `HEAD = 5f124b6`）
- **允许写入文件（严格 4 交付 + 本证据文档）**：
  - `e2e/fixtures/w29_5/cases.json`（仅输入，35 例，`SHA-256 = 02488398ba2f1248efeed27621061ef3032e85c6e1ec68ab756d3ba905a41ce5`）
  - `tools/eval/w29_5/gold/expected.json`（独立预期 + `observed_baseline` + `approved_corrections`，隔离且全匿名）
  - `tools/eval/w29_5/check_cases.py`（契约/隔离/别名/哨兵校验器 + `13` 项变异）
  - `tools/test_w29_5_cases.py`（单测 + 实时 `create_app` 四变体基线对照）
  - `planning/progress/2026-12-29/wave29-5/M29-QA-501/VERIFICATION.md`

## 1. 验收逐条结果（`W29-52-01 .. W29-52-04`）

| 验收 ID | 覆盖场景与变异 | 实测结果 | 状态 |
|---|---|---|---|
| `W29-52-01` | 覆盖 `GET /capabilities` 与 `prepare`/`audit` 各自全部 6 个任务操作（合计 7 操作）、4 类构建模式；变异 `M1_delete_resume_op`、`M2_delete_delete_op` | 正例 `prepare_ops=6, audit_ops=6, 4 build modes`；`M1` 报 `COVERAGE:missing_prepare_op:POST /tasks/{id}/resume`；`M2` 报 `COVERAGE:missing_audit_op:DELETE /tasks/{id}` | **PASS** |
| `W29-52-02` | 分离 `expected_by_case` / `observed_baseline` / `approved_corrections`（仅 `U4` 2 项带 `OD-064` 批准引用）；变异 `M3_swap_409_subcode`、`M4_delete_state_field`、`M12_swap_410_500_503_504_200_expired` | `M3` 报 `ERROR_CONTRACT:ERR-409-CONFLICT-SAME-SNAP-BAD-GEN`；`M4` 报 `STATE_FIELD:missing_state_or_fields:AUD-GET-WAIT-SLOT-7`；`M12` 报 `ERROR_CONTRACT:ERR-410-EXPIRED-TICKET` | **PASS** |
| `W29-52-03` | `M5_change_slot_7_to_6`、`M6_keep_pending_as_confirmed`、`M7_double_resume_allowed`、`M8_wait_ticket_renewed`、`M13_product_reads_w29_5_gold` + 输入/金标分离 | 5/5 变异均检出；`cases.json` 零预期判定键；产品路径零引用 `tools/eval/w29_5/gold` | **PASS** |
| `W29-52-04` | `M9_swap_session_alias`、`M10_swap_ticket_alias`、`M11_sentinel_leak_in_obs` | 3/3 变异均检出；`expected.json` 仅含匿名别名与计数，零合成哨兵/令牌/原文 | **PASS** |

## 2. 执行命令与结果（全部 EXIT=0，零 fail）

| 验证项 | 命令 | 结果 |
|---|---|---|
| 架构门禁 | `python -X utf8 tools/check-architecture.py` | `PASSED: 5 checked rule(s), 0 skipped, 0 violations`（`EXIT=0`） |
| Wave 29 夹具回归 | `python -X utf8 tools/eval/w29/check_fixtures.py --root e2e/fixtures/w29 --mutations` | `ok: true`，`12/12` 变异检出（`EXIT=0`） |
| Wave 29.5 校验与变异 | `python -X utf8 tools/eval/w29_5/check_cases.py --mutations --json` | `ok: true`，`35/35`，`13/13` 变异检出（`EXIT=0`） |
| `cp313-candidate` pytest | `cp313-candidate/Scripts/python.exe -m pytest -q tools/test_w29_5_cases.py -rs` | `3 passed in 4.54s`，`0 skipped`（`EXIT=0`） |
| `cp311-candidate` pytest | `cp311-candidate/Scripts/python.exe -m pytest -q tools/test_w29_5_cases.py -rs` | `3 passed in 7.26s`，`0 skipped`（`EXIT=0`） |
| 无 `langgraph`（`backend/.venv`） | `backend/.venv/Scripts/python.exe -m pytest -q tools/test_w29_5_cases.py -rs` | `3 passed, 1 warning in 4.89s`（`503 AGENT_UNAVAILABLE` 分支通过，`EXIT=0`） |

## 3. 实时基线采样摘要（匿名化，`cp313-candidate` 合成临时库）

- `ordinary`：`404`，键 `["error"]`
- `w28_only`：`200`，键 `["max_topics","prepare","version","watch"]`，`version="w28.1"`，`kind=audit` 返回 `404`，`Cache-Control: no-store`
- `w29_candidate`：`200`，键 `["audit","audit_max_clauses","audit_max_weak_clues","max_topics","prepare","version","watch"]`，`version="w29.1"`，`audit=true`，无效令牌 `401`，`Cache-Control: no-store`
- `j4_isolated`：`candidate=True` 叠加 `w28`/`w29` 均抛 `ConfigError`（独立 J4 库需预初始化 v9 夹具，本卡未触碰真实 J4 库）

## 4. 诚实边界与回退

- **合成边界**：全部 35 例、预期、变异与临时库采样均属**合成工程验证**，不计入 `CCR-030 B3` 真实留出评测；零真实用户库、零模型调用、零产品代码修改。
- **回退**：仅撤回 `feat/wave29-5-batch1` 上本卡 5 个新增文件即可无损回退。
