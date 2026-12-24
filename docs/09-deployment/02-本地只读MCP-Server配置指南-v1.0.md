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
