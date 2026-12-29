# M29-QA-501 与 Wave 29.5 Batch I（`I → II`）独立复审报告（归档）

- **日期**：`2026-12-29`
- **工作树 / 分支**：`F:/chongwu-projects/meeting-copilot-w29-5-b1`（`feat/wave29-5-batch1`）
- **基准提交**：`origin/develop` @ `5f124b6afe7648ab0c46c3026bb439c6feb00525`（代码 `BASE = 3a87cf3606f7b6cfb12085f9c3388bddae399afa`）
- **Round 1 提交**：`fb594f6` → `阻断`（`Blocking 2 / High 2 / Medium 3 / Low 3`）
- **Round 2 提交**：`1eb190d25bb649fe153df809b493e4acee681640` → **`建议通过`**（`Blocking 0 / High 0 / Medium 0 / Low 4`）
- **独立复审子智能体**：`w29-5-qa501-reviewer`（会话 `ca4f929b-deea-40a0-aced-7f89c5f4503b`，独立于 `w29-5-gov501-reviewer`）

## Round 1 问题闭环摘要

| 编号 | 原级别 | 整改与核验 | 状态 |
|---|---|---|---|
| `B-1` | Blocking | `413 → AGENT_TOO_LARGE`、`429 → AGENT_CAPACITY`，对齐 `state.py:62-63` / `08` §5 / `HTTP.md:74-75` | **已闭环** |
| `B-2` | Blocking | `POST /tasks → RUNNING`、`SubmittedResult` 移除 `slots`、`StatusResult → remaining_ms`、`W295-C35` `DELETE → 404 NOT_FOUND` | **已闭环** |
| `H-1` | High | 补齐 35 例 `observed_by_case`，严格对账 `approved_corrections`（2 项 `U4` 差异），核验 `approval_file` 存在并含 `已批准`，新增 `M17/M18/M19/M21` | **已闭环** |
| `H-2` | High | `test_w29_52_state_dto_and_error_enum_cross_check` 直验 `app.agent.state` 全部枚举与 7 DTO `to_dict().keys()`；`cp311`/`cp313` 实跑完整 7 操作 `audit` 生命周期 | **已闭环** |
| `M-1` | Medium | `M12` 拆分为 `M12..M16` 共 5 项独立单点变异，总计 **21/21** | **已闭环** |
| `M-2` | Medium | 中性编号 `W295-C01..C35`；3 项哨兵与 hex32/64 注入 `cases[*].input` 并强化扫描；`W295-C11` 严格 `409 AGENT_CONFLICT` | **已闭环** |
| `M-3` | Medium | 金标隔离扫描扩展至 `backend/app`、`frontend/src`、`frontend/electron`、`scripts/`、`backend/entry_packaged.py`、`backend/meeting_copilot_backend.spec`，`tmp_path` 实测命中 | **已闭环** |
| `L-1～L-3` | Low | `APPROVAL.md:44` 改为 `Stage 1–3`；`W295-C33` 注明 `runner.py:1723-1725`；扩充禁键集至 15 项与元数据一致性 | **已闭环** |

## 非阻断 Low 提示（`L-R2-1～L-R2-4`）

- `L-R2-1`：`M20_raw_hex32_leak_in_observed` 的 `first_error` 被先跑的 `UNAPPROVED_BASELINE_DIFF` 遮蔽（`RAW_HEX_LEAK`/`HEX_PATTERN_LEAK` 仍会追加）。
- `L-R2-2`：`approved_corrections` 尚未核验实际差异键集合 `⊆ expected_fields_changed` 及按行定位 `已批准`。
- `L-R2-3`：`HEX_LEAK_RE` 未扫 `observed_baseline`；单测可顺手补 `W295-C12/C22/C23` DTO 断言。
- `L-R2-4`：`M29-QA-503` 独立终验须从零复核 G0；无 `langgraph` 环境仅测 `503` fail-closed 分支。

## 门禁与范围提醒

- 本复审为只读静态核验，未亲自重跑 Git / Python / pytest 命令。
- `feat/wave29-5-batch1` 相对 `5f124b6` 严格为 10 个新文件（零产品代码、零受保护文档、零候选原表修改），主仓 `719b2b6` 未动。
- **启动 Wave 29.5 Batch II（`M29-BE-501`、`M29-FE-501`）前，须另行获得人工 CTO 对 `APP` 与 `DEV-II` 的独立批准。**
