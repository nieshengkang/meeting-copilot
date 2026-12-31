# 09-deployment — 本地只读 MCP Server 配置指南（CCR-013 / 22 号裁决）

`python -m app.mcp_server` 提供 8 个**只读**工具，让外部 MCP 客户端（Claude Desktop / Cursor / Codex / DeepSeek Harness）读取本机的会议记录、纪要、术语表与知识库。**它不监听端口、不需要 `MC_AUTH_TOKEN`、以只读方式打开 SQLite、不写数据、不读密钥、不联网。**

> 前提：本机已安装 Meeting Copilot（`v1.12.x` 起随安装包提供 `meeting-copilot-mcp.cmd` 启动器）。
> 数据库位于 `MC_DATA_DIR\meeting_copilot.db`；默认 `MC_DATA_DIR` = `%APPDATA%\Meeting Copilot\data`。

## 1. 启动器

`meeting-copilot-mcp.cmd`（随安装包 / `scripts\acceptance\`）支持：

```bat
rem 默认数据目录（%APPDATA%\Meeting Copilot\data）
meeting-copilot-mcp.cmd

rem 或显式指定数据目录 / 数据库文件
set MC_DATA_DIR=D:\MeetingCopilotData
meeting-copilot-mcp.cmd --db D:\MeetingCopilotData\meeting_copilot.db
```

启动器会优先使用安装包内的冻结后端 `resources\backend\meeting-copilot-backend.exe --mcp`；源码布局下则用 `python -m app.mcp_server`。

## 2. Claude Desktop 配置

编辑 `%APPDATA%\Claude\claude_desktop_config.json`：

```json
{
  "mcpServers": {
    "meeting-copilot": {
      "command": "C:\\Users\\<you>\\AppData\\Local\\Programs\\Meeting Copilot\\resources\\meeting-copilot-mcp.cmd",
      "args": [],
      "env": { "MC_DATA_DIR": "C:\\Users\\<you>\\AppData\\Roaming\\Meeting Copilot\\data" }
    }
  }
}
```

（把 `command` 换成你机器上 `meeting-copilot-mcp.cmd` 的实际路径；`env.MC_DATA_DIR` 可省略若用默认值。）

## 3. Cursor 配置

Cursor → Settings → MCP → Add New MCP Server（或 `~/.cursor/mcp.json`）：

```json
{
  "mcpServers": {
    "meeting-copilot": {
      "command": "C:\\Users\\<you>\\AppData\\Local\\Programs\\Meeting Copilot\\resources\\meeting-copilot-mcp.cmd",
      "args": [],
      "env": { "MC_DATA_DIR": "C:\\Users\\<you>\\AppData\\Roaming\\Meeting Copilot\\data" }
    }
  }
}
```

## 4. DeepSeek Harness 配置

DeepSeek Harness（`@deepseek-ai/dsh-desktop`）通过其内置的 `@deepseek-ai/dsh-mcp-client` 插件接入外部 MCP server（stdio / streamable-http 均支持）。在 profile 的插件配置里插入一条（与 `dsh-bundles\<name>\cordis.patch.yml` 的 `insert` 同格式）：

```yaml
- insert:
    - id: mcp-meeting-copilot
      name: '@deepseek-ai/dsh-mcp-client'
      config:
        serverName: meeting-copilot
        transport: stdio
        command: 'C:\Users\<you>\AppData\Local\Programs\Meeting Copilot\resources\meeting-copilot-mcp.cmd'
        args: []
        env:
          MC_DATA_DIR: 'C:\Users\<you>\AppData\Roaming\Meeting Copilot\data'
```

- `serverName` 限 `[A-Za-z0-9_-]{1,32}`；工具以 `mcp__meeting-copilot__<tool>` 命名（如 `mcp__meeting-copilot__list_meetings`）。
- 可选字段（来自 `dsh-mcp-client` README）：`toolCallTimeoutMs`（默认 60,000）、`startupTimeoutMs`、`closeTimeoutMs`、`cwd`、`failOnStartupError`（默认 `false`）、`reconnect.enabled`（默认 `true`，断线自动重连）、`maxInstructionBytes`。
- **源码态试连**（未安装 v1.12.2 安装包时）：`command` 改 `python`，`args: ['-m', 'app.mcp_server', '--db', '...\\meeting_copilot.db']`，`cwd` 指到 `backend`（或 `MC_PYTHON_BIN` 指向 `backend\.venv\Scripts\python.exe`）。

## 5. 只读工具（8 个）

| 工具 | 用途 | 关键参数 |
|---|---|---|
| `list_meetings` | 会议列表（最新在前） | `limit`（≤100，默认 20）、`offset` |
| `get_meeting` | 单个会议元数据 + 说话人列表 | `meeting_id` |
| `get_transcript` | 转写逐句（分页） | `meeting_id`、`limit`（≤200，默认 200）、`offset` |
| `get_summary` | 会后纪要（markdown） | `meeting_id` |
| `search_meetings` | 跨会议转写关键词搜索 | `q`、`limit` |
| `search_kb` | 知识库**本地 BM25** 关键词检索（非向量） | `query`、`kb_ids?`、`top_k`（≤20，默认 5） |
| `list_terms` | 术语表 | `kb_id?` |
| `get_usage` | 本地用量汇总（总量 / 按服务商 / 按天） | `range?` (`all\|30d\|7d`) |

## 6. 边界（勿越界）

- **不暴露**：解释卡片（`explanations`）、追问记录（`meeting_qas`）、声纹向量（`utterance_voiceprints`）、`app_settings` 原文、密钥、原始音频路径。
- 返回上限：`get_transcript` 200 句/页；单条 `content` ≤ 4,000 字符。
- **只读**：`mode=ro` + `PRAGMA query_only=ON`，任何写 SQL 都会报错。
- **无网络**：`search_kb` 只做本地 BM25，不调用任何 Embedding / LLM。
- **不随桌面端启动**：需要你自己在客户端里配置并拉起。

## 7. 可选扩展：`list_action_items`（Wave 22 / CCR-025 / 24 号裁决，`技术契约已按复审整改待终审 · 当前安装版尚未实施`）

> **重要提示**：当前已安装版本（`v1.12.2 ~ v1.13.3`，Schema v7）**不含** `list_action_items`，向当前安装版传入 `--enable-action-items` 会被拒绝或无法启动。下文仅描述 2026-12-25 按人工 CTO 批复完成独立复审整改的目标契约，**待未来获准构建发布且完成独立验收后方可配置使用**。

### 7.1 启用条件与边界
- 仅当 **① 代码级门控常量启用**（`backend/app/mcp/tools.py` 中 `MCP_ACTION_ITEMS_BUILD_ENABLED: bool = False`，默认关闭、**严禁提供任何环境变量覆盖**，生产启用须人工 CTO 单独批准改常量）**+ ② 有效 Schema v8 数据库 + ③ 在可信客户端配置中显式传入完整参数 `--enable-action-items`**（`build_parser(allow_abbrev=False)`，拒绝缩写）三者同时满足时，该独立进程才会暴露第 9 个只读工具 `list_action_items`（默认仍为 8 个工具）。
- 不随桌面端启动，无桌面开关与常驻进程；桌面端「系统设置 → MCP / 智能体接入」自检面板维持默认 8 工具。
- 仍保持 `mode=ro` + `PRAGMA query_only=ON`、零监听端口、零网络、不读密钥、不写库、不建库不升级、不解析纪要兜底。

### 7.2 未来获准版本配置示例（当前不可用）

Claude Desktop / Cursor（`args` 追加完整参数 `"--enable-action-items"`）：

```json
{
  "mcpServers": {
    "meeting-copilot-action-items": {
      "command": "C:\\Users\\<you>\\AppData\\Local\\Programs\\Meeting Copilot\\resources\\meeting-copilot-mcp.cmd",
      "args": ["--enable-action-items"],
      "env": { "MC_DATA_DIR": "C:\\Users\\<you>\\AppData\\Roaming\\Meeting Copilot\\data" }
    }
  }
}
```

DeepSeek Harness（`args` 追加 `'--enable-action-items'`）：

```yaml
- insert:
    - id: mcp-meeting-copilot-action-items
      name: '@deepseek-ai/dsh-mcp-client'
      config:
        serverName: meeting-copilot-actions
        transport: stdio
        command: 'C:\Users\<you>\AppData\Local\Programs\Meeting Copilot\resources\meeting-copilot-mcp.cmd'
        args: ['--enable-action-items']
        env:
          MC_DATA_DIR: 'C:\Users\<you>\AppData\Roaming\Meeting Copilot\data'
```

### 7.3 查询范围、十字段白名单与分页
- **行范围**：仅查询已结束的真实会议（`status='ended' AND source_mode='live'`）中的非模拟项（`is_mock=0`）；省略 `meeting_id` 时跨会议查询，默认 `status="open"`，支持 `owner` 姓名快照精确匹配。
- **严格 10 字段返回白名单**：`meeting_id`、`title`、`owner_name`、`due_text`、`priority`、`status`、`origin`、`evidence_status`、`source_mode`、`is_mock`。禁出原句、引文、任务/说话人/原句内部 ID、时间戳、模板、模型、版本、请求与删除标记。
- **分页上限**：`limit` 默认 `20`、最大 `100`；单页内层 JSON 文本 **≤ `4,000` 个 Unicode 码点**，超出时按完整记录缩页（禁截断 JSON），通过 `items` / `has_more` / `next_offset` 按实际返回条数推进。

### 7.4 外部信任边界与安全风险告知（配置前必读）
1. **无客户端身份认证**：`--enable-action-items` 仅是进程级显式选择，无法鉴别调用者身份，也不能抵御拥有本机文件权限的其他进程。
2. **外部转发与留存**：外部 MCP 客户端可能将查询结果（含跨会任务标题、负责人姓名与截止原文）转发至云端服务或写入自身会话历史。
3. **外部模型费用**：本机 MCP 查询不调用模型、不产生本应用推理费；但外部客户端将内容交给云端模型处理时，可能产生外部模型费用。
4. **已交付副本不可撤回**：关闭扩展或删除本地会议后，已交付给外部客户端的数据副本**无法由本应用撤回**。
5. **证据含义**：`evidence_status="verified"` 仅表示原文片段已定位，不保证承诺已在业务上确认成立；任务文本一律按不可信数据处理。

### 7.5 禁用与回退步骤
1. 从对应客户端配置中移除 `"--enable-action-items"` 参数（或移除整个 server 条目）。
2. 完全停止并重启相关外部客户端/MCP 子进程。
3. 刷新客户端工具列表，确认仅剩原 8 个工具，且旧缓存调用 `list_action_items` 返回 `-32602`。
4. 如需降级桌面端业务版本，务必先完成上述停用与复验，再按 [上线部署 Runbook §7.2](01-上线部署Runbook-v1.0.md#72-schema-v8-升级降级保护与灾难恢复wave-22-目标规范--ccr-024-g1-10技术契约已按复审整改待终审--尚未实施) 处理。禁用扩展不修改数据库。

---

## 8. Wave 32 交接边界交叉引用（CCR-040 · 权限严格独立）

- **手动复制交接文本与本地 MCP 权限互相独立**：Wave 32 交接预览（[11 · Wave32 合同](../04-api/11-Wave32-Handoff-MCP-Contract-v0.1.md)）中用户在界面点击「确认复制一次」写入本机系统剪贴板，**不开启、不配置、也不拉起任何 MCP Server 子进程**；同理，用户在外部客户端配置或使用本地只读 MCP **不等于同意复制交接文字**。
- **默认 8 工具与显式评审提示严格不变**：默认 `meeting-copilot-mcp.cmd` / `python -m app.mcp_server` 仍严格维持 8 个只读工具、`mode=ro` + `PRAGMA query_only=ON` 与 `MCP_ACTION_ITEMS_BUILD_ENABLED = False`；显式 `python -m app.review_mcp --enable-review`（或 `--mcp --enable-review`）的 2 条评审提示（`prepare_meeting`、`trace_requirement`）**绝不进入默认 `tools/list`**，且仅通过 `MC_DATA_DIR` 读取允许范围内的数据并受总 JSON 响应 `<= 4,000` 字符与 `120s` `preview_id` 确认保护。

