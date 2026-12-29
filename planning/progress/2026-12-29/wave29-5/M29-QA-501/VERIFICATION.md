# M29-QA-501 验证与交付证据（Round 2 整改后）

- **日期**：`2026-12-29`
- **工作树 / 分支**：`F:/chongwu-projects/meeting-copilot-w29-5-b1`（`feat/wave29-5-batch1`）
- **前驱提交**：`15316b3`（`M29-GOV-501` 独立复审 `建议通过` 已归档；顺手闭环 `L-1`：`APPROVAL.md:44` `Stage 1–4` → `Stage 1–3`）
- **代码集成基线**：`3a87cf3606f7b6cfb12085f9c3388bddae399afa`（签审 `HEAD = 5f124b6`）
- **允许写入文件（严格 4 交付 + 本证据文档）**：
  - `e2e/fixtures/w29_5/cases.json`（v2，纯输入，中性编号 `W295-C01..C35`，注入全部 3 项合成哨兵与 hex32/64 样例，`SHA-256 = 71cf13b0658450d0a0ff63dd830443c507cbdf0009872d73e4a12f223f402bfe`）
  - `tools/eval/w29_5/gold/expected.json`（v2，100% 对齐 `app.agent.state` DTO 与 `07/08` 冻结契约，完整 `expected_by_case` / `observed_by_case` / `approved_corrections` 三分且全匿名）
  - `tools/eval/w29_5/check_cases.py`（契约/DTO/隔离/别名/哨兵/hex/对账校验器 + `21` 项单点变异）
  - `tools/test_w29_5_cases.py`（含 `21/21` 变异、临时目录 `frontend/electron` & `backend/entry_packaged.py` 金标泄漏实测、`state.py` 枚举与 DTO `to_dict().keys()` 交叉核对、四模式 `create_app` 与完整 7 操作 `audit` 生命周期对照）
  - `planning/progress/2026-12-29/wave29-5/M29-QA-501/VERIFICATION.md`

## 1. Round 1 独审整改要点

- **`B-1`**：`413` 修正为 `AGENT_TOO_LARGE`，`429` 修正为 `AGENT_CAPACITY`（与 `AgentErrorCode` 完全一致）。
- **`B-2`**：`POST /tasks` 修正为 `RUNNING`；`SubmittedResult` 移除 `slots`；`StatusResult` 修正为 `remaining_ms`；`W295-C35`（`U4` 清退期后 `DELETE`）修正为 `404 NOT_FOUND`。
- **`H-1`**：新增 35 例逐例 `observed_by_case`，强制 `observed_by_case` 与 `expected_by_case` 差异必须命中 `approved_corrections` 且 `approval_file` 真实存在并含 `已批准`；新增 `M17/M18/M19/M21` 变异。
- **`H-2`**：新增 `test_w29_52_state_dto_and_error_enum_cross_check` 直验 `app.agent.state` 枚举与全部 7 个 DTO `to_dict().keys()`，并在 `cp311`/`cp313` 实跑完整 7 操作 `audit` 生命周期（`422` 空提交、`404` 跨会话、`WAITING_INPUT` 无 `slots`、`remaining_ms`、`slots=[7]`、`keep_pending`、`cancel`、`DELETE` `{"released": true}`）。
- **`M-1`**：原 `M12` 拆分为 `M12..M16` 共 5 个独立单点变异。
- **`M-2`**：中性编号 `W295-C01..C35`；`W295-C11` 严格 `409 AGENT_CONFLICT`；3 项合成哨兵与 hex32/64 实际注入用例 `input` 并加强扫描（`M11`/`M20`）。
- **`M-3`**：金标隔离扫描扩展至 `backend/app`、`backend/entry_packaged.py`、`backend/meeting_copilot_backend.spec`、`frontend/src`、`frontend/electron`、`scripts/`，并用真实 `tmp_path` 文件实测命中。
- **`L-1/L-2/L-3`**：`APPROVAL.md:44` 改为 `Stage 1–3`；`W295-C33` `baseline_note` 注明 `runner.py:1723-1725` 现行返回 `410 AGENT_EXPIRED`；扩充 `FORBIDDEN_IN_CASES_KEYS` 与元数据一致性校验。

## 2. 执行命令与结果（全部 EXIT=0，零 fail）

| 验证项 | 命令 | 结果 |
|---|---|---|
| 架构门禁 | `python -X utf8 tools/check-architecture.py` | `PASSED: 5 checked rule(s), 0 skipped, 0 violations`（`EXIT=0`） |
| Wave 29 夹具回归 | `python -X utf8 tools/eval/w29/check_fixtures.py --root e2e/fixtures/w29 --mutations` | `ok: true`，`12/12` 变异检出（`EXIT=0`） |
| Wave 29.5 校验与变异 | `python -X utf8 tools/eval/w29_5/check_cases.py --mutations --json` | `ok: true`，`35/35`，**`21/21`** 变异检出（`EXIT=0`） |
| `cp313-candidate` pytest | `cp313-candidate/Scripts/python.exe -m pytest -q tools/test_w29_5_cases.py -rs` | `4 passed in 11.09s`，`0 skipped`（`EXIT=0`） |
| `cp311-candidate` pytest | `cp311-candidate/Scripts/python.exe -m pytest -q tools/test_w29_5_cases.py -rs` | `4 passed in 12.98s`，`0 skipped`（`EXIT=0`） |
| 无 `langgraph`（`backend/.venv`） | `backend/.venv/Scripts/python.exe -m pytest -q tools/test_w29_5_cases.py -rs` | `4 passed, 1 warning in 7.79s`（`503 AGENT_UNAVAILABLE` 分支通过，`EXIT=0`） |

## 3. 诚实边界与回退

- **合成边界**：全部 35 例、预期、变异与临时库生命周期测试均为**合成工程验证**，不计入 `CCR-030 B3` 真实留出评测；零真实用户库、零模型调用、零产品代码修改。
- **回退**：仅撤回 `feat/wave29-5-batch1` 上本卡 5 个新增文件即可无损回退。
