# CCR-013 本地只读 MCP Server —— 草案，待 CTO 裁决

- **提出方**：主控 AI（lead），2026-12-12
- **关联任务 / Issue**：后续波次候选（Wave 17+），本波仅出草案
- **当前 Contract**：[01-Local-Core-Contract-v0.1.md](../../docs/04-api/01-Local-Core-Contract-v0.1.md)（监听与鉴权红线）；[02-Knowledge-Base-Contract-v0.1.md](../../docs/04-api/02-Knowledge-Base-Contract-v0.1.md)（检索）；[05-Summary-History-Glossary-Usage-Contract-v0.1.md](../../docs/04-api/05-Summary-History-Glossary-Usage-Contract-v0.1.md)（历史 / 纪要 / 术语 / 用量）
- **发现的问题**（人话）：会议记录、纪要、术语表和知识库只进不出，外部 Agent（Claude Desktop、Cursor、Codex）无法读取，用户只能手动复制粘贴。GitHub 同类项目中 6/14 会议助手、17/18 RAG 项目对外提供 MCP。
- **是否已有 SSOT / PRD 支撑**：`NO`——新增能力。
- **建议变更**：
  1. 新增独立进程入口 `python -m app.mcp_server`（**stdio** 传输），由外部 MCP 客户端拉起，不随桌面端启动。
  2. 以 `mode=ro` **只读**打开 `MC_DATA_DIR/meeting_copilot.db`；不监听任何端口、不需要 `MC_AUTH_TOKEN`、不写任何数据、不读取密钥。
  3. 只读工具集：`list_meetings`、`get_meeting`、`get_transcript`、`get_summary`、`search_meetings`、`search_kb`、`list_terms`、`get_usage`。
  4. `search_kb` 默认只做**本地 BM25 关键词检索**（零外发）；不做向量检索，避免 MCP 进程额外调用云端 Embedding。
  5. 随安装包提供 `meeting-copilot-mcp.cmd` 启动器与 Claude Desktop / Cursor 配置示例文档。
- **影响范围**：
  - 模块影响：新增 `backend/app/mcp/` 包（独立入口，不挂载到 FastAPI 应用）；
  - API 影响：无（不新增 REST / WS）；
  - Schema / DB 影响：无（只读）；
  - Event / 异步任务影响：无；
  - 前端 / 客户端影响：无（可选手动启停说明）；
  - 测试影响：工具级单测 + 只读断言（写操作必须失败）。
- **是否涉及产品裁决**：`YES`

---

## 1. 审批

- **人工 CTO**：待裁决。
- **保护基线变更**：Contract 01 需补一节「本地只读 MCP 进程」说明其与「仅监听 127.0.0.1 + Token 鉴权」红线的关系（stdio 无端口、无鉴权面、只读）。

## 2. 建议裁决条款（草案）

> 确认「本地只读 MCP Server」纳入 V1.x：以 stdio 方式由外部 MCP 客户端拉起独立进程，只读打开本机 SQLite，不监听端口、不需要 Token、不写数据、不读取密钥；工具集限定为只读查询；知识库检索仅做本地关键词检索。

## 3. 验证（待实现后补全）

`NOT_EXECUTED`。

## 4. 回滚方案

- 删除 `backend/app/mcp/` 与启动器；无 Schema / 数据迁移。

## 5. 遗留

- 是否允许 MCP 暴露解释卡片与追问记录（默认不暴露，只给转写与纪要）。
- 多进程并发读 SQLite（WAL）需验证不会影响桌面端写入。
