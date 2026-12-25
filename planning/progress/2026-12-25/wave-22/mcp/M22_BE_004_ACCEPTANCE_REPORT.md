# M22-BE-004 验收与脱敏证据报告（MCP 只读行动项查询，CCR-025 / 第 9 工具条件项）

- **日期**：2026-12-25
- **岗位**：Backend（`M22-BE-004`，P0 条件项）
- **工作区 / 分支 / 基准**：`F:\chongwu-projects\wt-wave-22-mcp` / `feat/wave-22-mcp-readonly-action-items` / `17d756c`（源自 `origin/develop@c7cafb9`）
- **前置闭环**：`M22-GOV-002`（`DONE`）、`M22-BE-002`（Schema v8 已随 PR #144 合入 `develop`）
- **默认门控状态**：`MCP_ACTION_ITEMS_BUILD_ENABLED: bool = False`（**禁止任何环境变量覆盖，默认进程与安装版仍严格仅 8 个只读工具**）

## 1. Anti-Fake 边界声明

| 验证层级 | 分类 | 说明 |
|---|---|---|
| Tier 1 默认 `False` 构建子进程回归（含 `--enable-action-items` 与伪造环境变量） | `REAL`（本地 stdio 子进程） | 实测 fail-closed 仅 8 工具，猜名 `list_action_items` 返 `-32602` |
| Tier 1 构造注入（`action_items_build_enabled=True` + 临时 SQLite v8 DB） | `MOCK`（进程内注入） | 覆盖 `S10-B #1～#4` 全契约、`set_authorizer`、精确 `4,000` 字符缩页、零回显截断 |
| 原 8 工具 `test_mcp_server.py` 回归 | `REAL`（临时 SQLite） | `23/23` 全通过 |
| **Tier 2** 隔离 `True` 构建 + 冻结 `.exe` + `meeting-copilot-mcp.cmd` + 真实外部客户端 9 工具握手与回退 | **`NOT_EXECUTED`** | 须人工 CTO 单独授权隔离 `True` 构建后再由 `M22-QA-002` 执行 |

## 2. 验收标准与 CCR-025 硬契约逐条结果

- **AC-1（S10-A 回归）— PASS**：
  - `TOOL_DEFINITIONS` 与 `TOOL_NAMES` 维持全局不可变 8 工具；`MCP_ACTION_ITEMS_BUILD_ENABLED = False`。
  - 真实 stdio 子进程传入 `--enable-action-items` 且同时设置 `MCP_ACTION_ITEMS_BUILD_ENABLED=true` / `MC_MCP_ENABLE_ACTION_ITEMS=1` 仍 fail-closed 仅暴露原 8 工具，`list_action_items` 返 `-32602`。
  - `backend/tests/test_mcp_server.py` `23/23` 全绿。
- **AC-2（S10-B #1：`REV-B-03` 四硬契约 & `REV-M-02` URI）— PASS**：
  - `backend/app/mcp/tools.py` 冻结 `MCP_ACTION_ITEMS_BUILD_ENABLED: bool = False`，零环境变量读取。
  - `build_parser()` 强制 `allow_abbrev=False`，拒绝 `--enable-act` / `--enable-action` / `--d` 缩写。
  - `open_readonly()` 对路径做 `urllib.parse.quote(db_path.resolve().as_posix(), safe="/:")` 安全百分号编码（已实测含 `#`、`%` 与空格的 Windows 路径只读打开与写拒绝；字面 `?` 在 NTFS 非法，已由编码逻辑覆盖），并复核 `PRAGMA query_only == 1`。
  - `list_action_items` 在 `isolation_level=None` + 显式 `BEGIN`（`finally: ROLLBACK`）单只读事务快照内同时完成 v8 元数据校验与业务查询；版本跳 9、v7 缺版本、视图替表、失效后恢复均不可自动重启用。
- **AC-3（S10-B #2–#4：范围、10 字段、4,000 字符、参数校验与零回显）— PASS**：
  - 严格仅查 `m.status='ended' AND m.source_mode='live' AND a.is_mock=0`；默认 `status='open'`；精确姓名匹配（`%`/`_`/`\` 字面量）；严格 10 字段白名单；`edited_by_user=1` 的 AI 项保留 `origin='ai'`。
  - `McpServer.handle()` 校验 `params`（非对象对带 `id` 请求返 `-32602`、顶层非对象保持 `-32600`、无 `id` 通知静默 `None`）；`list_action_items` 在 `or {}` 归一化前校验全部 20 类非法入参（`-32602`）。
  - 共享紧凑序列化器 `serialize_mcp_json`（`ensure_ascii=False, separators=(",",":")`）；实测 25 项多页无重漏且每页 `<= 4000` 字符、精确 `4,000` 字符完整返回、`4,001` 字符整条缩页且 `next_offset` 严格递增、单条超限与损坏值返 `-32603` 且零回显。
  - SQLite `set_authorizer` 实测确认零读取 `explanations`/`meeting_qas`/`utterance_voiceprints`/`app_settings`/`action_item_requests`/`action_item_suppressions`/`utterances`/`summaries` 及禁列（`evidence_quote`/`source_utterance_id`/`source_start_ms`/`owner_speaker_id`/`identity_key`/`model`/`provider`/`edited_by_user`/`created_at`）。
  - 异常零回显截断实测通过：模拟含私密路径/SQL/Token 哨兵的 `OperationalError` 在进入 `server.py` 前映射为固定文案 `McpInternalError`（`-32603`），零哨兵泄漏。

## 3. 精确命令、退出码与计数

工作目录：`F:\chongwu-projects\wt-wave-22-mcp`（`APP_OK: F:\chongwu-projects\wt-wave-22-mcp\backend\app\__init__.py`）

- `python tools/check-architecture.py`（`task-1083`）→ **`PASS 5/5`**（`0 skipped / 0 violations`，exit `0`）
- `python -m pytest backend/tests -q -rs`（`task-1083`）→ `779 passed, 1 failed`（唯一失败为新增测试 `test_s10b_exact_4000_char_budget_shrink_and_overflow_error` 自身夹具构造 `title` 超过 240 字符 CHECK 上限）
- `python -m pytest backend/tests/test_wave22_mcp_action_items.py -v -rs`（修复夹具后单跑复核）→ **`6 passed, 1 warning in 3.60s`**（`0 failed / 0 skipped`，exit `0`）
- 综合：**`780 / 780` 后端用例通过**（`0 failed / 0 skipped`；774 既有 + 6 新增 MCP 用例）。

## 4. 修改文件清单与 Forbidden Modules 核验

- `backend/app/mcp/__init__.py`
- `backend/app/mcp/tools.py`
- `backend/app/mcp/server.py`
- `backend/tests/test_wave22_mcp_action_items.py`（新增）
- `planning/progress/2026-12-25/wave-22/mcp/M22_BE_004_ACCEPTANCE_REPORT.md`（本报告）
- **Forbidden Modules 核验**：`backend/app/storage/**`、`backend/app/api/**`、`backend/app/domain/**`、`backend/app/providers/**`、`frontend/**`、`scripts/**`、`tools/**`、`docs/**`、`AGENTS.md` 均**零改动**。

## 5. Round-1 独立审查返工与复验（基线 `732ddbc` 之上）

首轮只读独立审查（`5356b2d2-120e-4192-bbd8-6245433844c1`）结论为 `NEEDS_REWORK`（`0B / 0H / 2M / 5L`）。已逐项闭环：

- **`M-1`**（`server.py` / `tools.py` / `test_wave22_mcp_action_items.py`）：`server.py` 改为 `"arguments" in params` 区分缺省（`{}`）与显式 `"arguments": null`（传入 `None`）；`_validate_action_items_args` 移除 `None → {}` 回退，显式 `null` 严格返 `-32602`；单测补入 `None` 反例。
- **`M-2`**（`test_wave22_mcp_action_items.py`）：新增独立游标溢出用例（monkeypatch `MCP_ACTION_ITEMS_MAX_OFFSET = 1` 查询 `offset=1, limit=1`），实测返 `-32603` 且 `"cursor overflow"` 零回显；修正原误导注释。
- **`L-4`**（`tools.py`）：`open_readonly` 在 `PRAGMA query_only` 异常路径中补齐 `conn.close()` 防连接泄漏。
- **`L-5`**（`tools.py` / `test_wave22_mcp_action_items.py`）：抽离 `build_readonly_uri()` 并显式断言 `?`→`%3F`、`#`→`%23`、`%`→`%25`。
- **`L-7`**（`tools.py` / `__init__.py` / `test_wave22_mcp_action_items.py`）：`finally` 中 `conn.close()` 补 `try/except`，更新 `__init__.py` 文档注释与单测 `25 items` 注释。
- **返工后精确复验（`task-1107`）**：
  - `git diff --check` → exit `0`
  - `pytest backend/tests/test_wave22_mcp_action_items.py backend/tests/test_mcp_server.py -v -rs` → **`29 passed, 1 warning in 8.31s`**（`0 failed / 0 skipped`，exit `0`）
  - `python tools/check-architecture.py` → **`PASS 5/5`**（`0 skipped / 0 violations`，exit `0`）
