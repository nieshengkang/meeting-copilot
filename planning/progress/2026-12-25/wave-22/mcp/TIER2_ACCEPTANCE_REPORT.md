# M22-QA-002 Tier 2 验收与回退报告（授权隔离 `True` 构建 · `S10-B #5`）

- **日期**：2026-12-25
- **岗位**：QA（`M22-QA-002` AC-3，人工 CTO 单独授权 Tier 2）
- **隔离工作区 / 分支 / 基准**：`F:\chongwu-projects\wt-wave-22-mcp-tier2` / `exp/wave-22-mcp-tier2-verify`（已取消 upstream 跟踪） / `origin/develop@79f001b`（含 PR #144 `c7cafb9`、PR #145 `738ff94`、PR #146 `79f001b`）
- **临时变更（未提交 / 未推送 / 未合入）**：仅修改 `backend/app/mcp/tools.py:51` 为 `MCP_ACTION_ITEMS_BUILD_ENABLED: bool = True`
- **远端安全核验**：`origin/develop:backend/app/mcp/tools.py` 保持 **`MCP_ACTION_ITEMS_BUILD_ENABLED: bool = False`**；`git ls-remote --heads origin exp/wave-22-mcp-tier2-verify` 为空
- **冻结产物**：`meeting-copilot-backend.exe`（`16,246,800 B`，PyInstaller 6.22.3 / Python 3.13.14 `--onedir`）
- **合成库不可变校验（SHA256）**：
  - 执行前：`3288BC29E4C6827443F86826001C91C4853486B7D90B5C0BADD9B2631B45F671`
  - 执行后：`3288BC29E4C6827443F86826001C91C4853486B7D90B5C0BADD9B2631B45F671`（`db_immutable: true`）

## 1. Anti-Fake 边界矩阵

| 验收项 | 分类 | 状态 | 精确证据 |
|---|---|---|---|
| PyInstaller 冻结后端打包 + `smoke_frozen_backend.py` | `REAL`（本机冻结二进制） | **PASS** | 构建 `92s` 退出码 `0`；冒烟 **12/12 PASS**（`server.ready` `3.56s`，`version=1.13.3`） |
| **Path 1**：源码 `python -m app.mcp_server` | `REAL`（本地 stdio 子进程） | **PASS** | 传 `--enable-action-items`：`rc=0`、精确 **9 工具**、`open_count=3`、紧凑 JSON `681` 字符（`<= 4000`）、严格 10 键、通配符 `owner="张三_100%\\ops"` 精确命中 `TIER2_LIVE_OPEN_1`、`limit=2` 分页 `returned=2 / has_more=true / next_offset=2`、`status="done"` 命中 `TIER2_LIVE_DONE_4`、零哨兵/零排除项/零 `evidence_quote`；撤参：`rc=0`、精确 **8 工具**、旧调用返回 **`-32602`**（`unknown tool: list_action_items`）；缩写 `--enable-act`：`rc=2` |
| **Path 2**：冻结 `meeting-copilot-backend.exe --mcp` | `REAL`（本地冻结子进程） | **PASS** | 与 Path 1 完全一致：传参 `rc=0` / 9 工具 / `681` 字符 / 严格 10 键 / 零泄漏；撤参 `rc=0` / 8 工具 / `-32602`；缩写 `--enable-act` `rc=2` |
| **Path 3**：安装布局 `resources\meeting-copilot-mcp.cmd` + junction `resources\backend` + 回退 | `REAL`（本地安装布局启动器） | **PASS** | 核验启动器含 `%*` 且不硬编码 `--enable-action-items`；传参 `rc=0` / 9 工具 / `681` 字符 / 严格 10 键 / 零泄漏；移除参数重启 `rc=0` / 精确 **8 工具** / 缓存 `list_action_items` 返回 **`-32602`**；缩写 `--enable-act` `rc=2` |
| **Path 4a**：外部客户端 `claude.exe` `2.1.268 (Claude Code)` MCP 握手（`--mcp-config <tmp> --strict-mcp-config --restricted --permission-prompts none`） | `REAL`（本机外部 CLI 客户端隔离握手） | **PASS** | 传 `--enable-action-items`：`mcp_servers=[{name:"meeting-copilot-tier2",status:"connected"}]`、**`mcp_tool_count=9`**（含 `mcp__meeting-copilot-tier2__list_action_items`）；撤参重启：`status:"connected"`、**`mcp_tool_count=8`** |
| **Path 4b**：`claude.exe` 登录后由 LLM 发起的对话态 `tools/call` | **`NOT_EXECUTED`** | **`NOT_EXECUTED`** | 本机 CLI 未登录（`rc=1`，`is_error=true`，`"Not logged in · Please run /login"`），未触碰 `~/.claude` |
| 完整 `True` 版 NSIS 安装包构建与 Claude Desktop GUI 手动点击 | **`NOT_EXECUTED`** | **`NOT_EXECUTED`** | 本轮直接验证了冻结 `.exe` + 安装目录 `resources\meeting-copilot-mcp.cmd` 布局；`origin/develop` 保持 `False`，避免产出易混用的 `True` 安装包 |

## 2. 脱敏响应与回退帧样本

- **严格 10 字段白名单响应样本（`sanitized_sample_response`）**：

```json
{
  "meeting_id": "mtg_live_1",
  "title": "TIER2_LIVE_OPEN_3",
  "owner_name": "赵六",
  "due_text": "月底前",
  "priority": "low",
  "status": "open",
  "origin": "manual",
  "evidence_status": "verified",
  "source_mode": "live",
  "is_mock": false
}
```

- **撤参重启后旧缓存调用返回（Path 1 / Path 2 / Path 3 一致）**：`error.code = -32602`，`error.message = "unknown tool: list_action_items"`。
- **排除范围与零泄漏断言**：跨 4 类排除项（`MOCK_EXCLUDED_ITEM`、`MOCK_MTG_EXCLUDED`、`ACTIVE_MTG_EXCLUDED`、`REPLAY_MTG_EXCLUDED`）、6 组禁表/新表哨兵（`SENTINEL_EXP_111`、`SENTINEL_QA_222`、`SENTINEL_VP_333`、`SENTINEL_SET_444`、`SENTINEL_REQ_666`、`SENTINEL_SUPP_777`）均未出现在工具返回中；`evidence_quote`（`"积分过期规则改为滚动12个月"`）未出现在 `list_action_items` 输出中。

## 3. 安全告知核对（对照配置指南 §7.4）

- [x] **无客户端身份认证**：`--enable-action-items` 仅进程级显式选择，不鉴别调用者身份。
- [x] **外部转发与留存**：外部 MCP 客户端可能将跨会任务标题、负责人姓名与截止原文转发至云端或写入自身会话历史。
- [x] **外部模型费用**：本机 MCP 查询零模型调用，但外部客户端交由云端模型处理时可能产生外部费用。
- [x] **已交付副本不可撤回**：撤参关闭或删除本地会议后，已交付外部客户端的数据无法由本应用撤回。
- [x] **证据语义**：`evidence_status="verified"` 仅表示原文片段已定位，不保证业务承诺成立；任务文本一律按不可信数据处理。

## 4. 环境隔离与安全确认

- `origin/develop:backend/app/mcp/tools.py` → **`MCP_ACTION_ITEMS_BUILD_ENABLED: bool = False`**（已实查）。
- 远端无 `exp/wave-22-mcp-tier2-verify` 分支（已实查 `git ls-remote` 为空）。
- 宿主机 `v1.13.2` 活进程 `PID 48288`（`F:\meeting-copilot\Meeting Copilot\resources\backend\meeting-copilot-backend.exe`）未受影响（已实查存活）。
- 真实用户数据目录 `%APPDATA%\Meeting Copilot\data`、`~/.claude` 与 `main` 分支均未触碰。
- 原始脚本证据文件：`verify_tier2_s10b5.py`、`tier2_s10b5_results.json`（位于本会话 scratch 目录）。
