# M22-QA-002 验收与脱敏证据报告（Tier 1 默认 `False` 构建 · `S10-A` 重跑 + `S10-B #1～#4`）

- **日期**：2026-12-25
- **岗位**：QA（`M22-QA-002`，P0 条件项）
- **工作区 / 分支 / 基准**：`F:\chongwu-projects\wt-wave-22-mcp` / `feat/wave-22-mcp-readonly-action-items` / `37b7d96`
- **前置闭环**：`M22-BE-004`（`732ddbc` + `df471b6`）、`M22-QA-001`（已随 PR #144 合入 `develop@c7cafb9`）
- **默认门控状态**：`MCP_ACTION_ITEMS_BUILD_ENABLED: bool = False`（零环境变量覆盖）

## 1. Anti-Fake 边界矩阵

| 验收层 / 场景 | 分类 | 状态 | 说明 |
|---|---|---|---|
| **S10-A** 默认 8 工具回归（真实 stdio 子进程、v8 禁表/新表隔离、`search_kb` `is_mock=true`、`mode=ro + query_only=ON`） | `REAL`（本地 stdio 子进程） | **PASS** | `e2e/test_wave22_mcp_e2e.py::test_qa002_s10a_rerun_and_default_false_fail_closed_subprocess` |
| **S10-B #1** 默认 `False` 构建 fail-closed 子进程（含 `--enable-action-items` 与伪造环境变量）、`allow_abbrev=False` 拒缩写、启动器 `%*` 透传检查 | `REAL`（本地 stdio 子进程） | **PASS** | `test_qa002_s10a_rerun_and_default_false_fail_closed_subprocess` |
| **S10-B #1～#4** 构造注入单只读快照（并发 WAL 写入）、永久撤权不自动重启用、10 字段白名单、`ended/live/is_mock=0`、精确姓名通配符、4,000 字符紧凑序列化、显式 `null`/`params` 非对象 `-32602` / 通知静默、游标溢出与单条超限 `-32603`、零回显、socket 阻断零网络、`?/#/%` URI 编码、`set_authorizer` 表列隔离 | `MOCK`（进程内注入 `action_items_build_enabled=True`） | **PASS** | `e2e/test_wave22_mcp_e2e.py::test_qa002_s10b_tier1_snapshot_budget_zero_network_and_isolation` + `backend/tests/test_wave22_mcp_action_items.py` |
| **S10-B #5（Tier 2）** 隔离 `True` 构建测试/发布包、冻结 `.exe`、安装版 `meeting-copilot-mcp.cmd` 与真实外部客户端 9 工具握手及撤参回退 8 工具 | **`NOT_EXECUTED`** | **`NOT_EXECUTED`** | 须人工 CTO 单独授权隔离 `True` 构建后执行（严禁把 `True` 直接合入 `develop`） |

## 2. 全量门禁精确结果（`task-1149`）

工作目录：`F:\chongwu-projects\wt-wave-22-mcp`（`APP_OK: F:\chongwu-projects\wt-wave-22-mcp\backend\app\__init__.py`，总耗时 `7m47s`，总退出码 **`0`**）

| # | 命令 | 退出码 | 结果（通过 / 失败 / 跳过） |
|---|---|---|---|
| 1 | `python tools/check-architecture.py` | `0` | **`PASS 5/5`**（`NO_WILDCARD_BIND: 80`、`NO_CROSS_DOMAIN_IMPORT: 32`、`NO_API_DIRECT_SQLITE: 13`、`NO_PROVIDER_IMPORT_API: 12`、`NO_RENDERER_NODE_IMPORT: 79`，`0 skipped / 0 violations`） |
| 2 | `python -m pytest backend/tests -q -rs` | `0` | **`780 passed, 1 warning in 247.95s`**（`0 failed / 0 skipped`） |
| 3 | `python -m pytest e2e -q -rs` | `0` | **`43 passed in 209.89s`**（`0 failed / 0 skipped`；含 41 项既有 E2E + 2 项新增 `test_wave22_mcp_e2e.py`） |

## 3. 变更文件与 Forbidden Modules 核验

- `e2e/test_wave22_mcp_e2e.py`（新增）
- `planning/progress/2026-12-25/wave-22/mcp/ACCEPTANCE_REPORT.md`（本报告）
- **Forbidden Modules 核验**：`backend/app/**`、`frontend/**`、`scripts/**`、`tools/**`、`docs/**`、`AGENTS.md` 均**零改动**。
- **回滚方案**：本卡仅含测试与验收文档；默认 `MCP_ACTION_ITEMS_BUILD_ENABLED = False`，现行桌面端与默认 MCP 进程仍严格保持 8 个只读工具。

## 4. Round-1 独立审查返工与复验（基线 `7b24a91` 之上）

首轮只读独立审查（`6fbae398-79d3-4847-b82f-0b0f4bacc82a`）结论为 `NEEDS_REWORK`（`0B / 0H / 1M / 6L`）。已闭环：

- **`M-1`**（`e2e/test_wave22_mcp_e2e.py`）：补充 `action_items` 9 个禁列 `set_authorizer` 断言（`evidence_quote`、`source_utterance_id`、`source_start_ms`、`owner_speaker_id`、`identity_key`、`model`、`provider`、`edited_by_user`、`created_at`）。
- **`L-1` / `L-3` / `L-4`**：修正 docstring（本文件仅测 v8，v7 由 `test_wave22_mcp_action_items.py` 覆盖）；socket 阻断扩展至 `socket.getaddrinfo` 与 `socket.socket.connect`；补充 S10-A 非空命中校验与 `r_after` `isError is False` 断言。
- **返工后精确复验（`task-1212`）**：`pytest e2e/test_wave22_mcp_e2e.py -v -rs` → **`2 passed in 10.35s`**（`0 failed / 0 skipped`，exit `0`）。
