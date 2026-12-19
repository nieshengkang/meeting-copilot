# CCR-013 本地只读 MCP Server —— 已批准（2026-12-19）

- **提出方**：主控 AI（lead），2026-12-12 草案；**2026-12-19 修订为正式提案（接 `OD-033` 排期，待裁决）**
- **关联任务 / Issue**：[M20-BE-001](../issues/wave-20/M20-BE-001.md) · [M20-BE-002](../issues/wave-20/M20-BE-002.md) · [M20-QA-001](../issues/wave-20/M20-QA-001.md) · [WAVE_20_PLAN](../WAVE_20_PLAN.md) · `OD-033`
- **当前 Contract**：[01-Local-Core-Contract-v0.1.md](../../docs/04-api/01-Local-Core-Contract-v0.1.md) §2.1（鉴权红线）、§1（进程启动与发现）；[02-Knowledge-Base-Contract-v0.1.md](../../docs/04-api/02-Knowledge-Base-Contract-v0.1.md) §2.4（检索）；[05-Summary-History-Glossary-Usage-Contract-v0.1.md](../../docs/04-api/05-Summary-History-Glossary-Usage-Contract-v0.1.md) §3（历史 / 纪要 / 术语 / 用量）
- **发现的问题**（人话）：会议记录、纪要、术语表和知识库只进不出——外部 Agent（Claude Desktop、Cursor、Codex）读不到，用户只能手动复制粘贴。同类项目已普遍提供 MCP（草案记录：6/14 会议助手、17/18 RAG 项目）。
- **是否已有 SSOT / PRD 支撑**：`NO`——新增能力（`OD-033` 2026-12-12 CTO 认可方向，留待下一波排期裁决）。
- **建议变更**：
  1. 新增独立进程入口 `python -m app.mcp_server`（**stdio** 传输，JSON-RPC over stdin/stdout）。由外部 MCP 客户端（Claude Desktop / Cursor / Codex）**自行拉起**，**不随桌面端启动**，**不监听任何端口**。
  2. 以 `sqlite3.connect("file:…?mode=ro", uri=True)`（只读）打开 `MC_DATA_DIR/meeting_copilot.db`；**不需要 `MC_AUTH_TOKEN`**（无端口、无鉴权面）、**不写任何数据**、**不读取密钥**（`secrets` / `app_settings` 密钥键不读）；导出日志不写 `secret`。
  3. **只读工具集（8 个）**：`list_meetings`、`get_meeting`、`get_transcript`、`get_summary`、`search_meetings`、`search_kb`、`list_terms`、`get_usage`。
  4. `search_kb` 默认只做**本地 BM25 关键词检索（零外发）**（复用 `jieba` + `rank_bm25` + `search.bm25_rank`）；**不做向量检索**，不调用任何 provider / 网络。
  5. 随安装包提供 `meeting-copilot-mcp.cmd` 启动器与 Claude Desktop / Cursor 配置示例文档（`docs/09-deployment/`）。
  6. Contract 01 新增 §3.8「本地只读 MCP 进程（stdio）」：说明其与 §2.1「仅监听 127.0.0.1 + `X-MC-Token`」红线的关系——**stdio 无端口、无鉴权面、只读打开同一 SQLite（WAL）**；不新增 REST / WS。
- **影响范围**：
  - 模块影响：新增 `backend/app/mcp/` 包（`__main__.py` 入口、工具实现、MCP 协议层）；`backend/pyproject.toml` 若用官方 `mcp` SDK 需评估依赖，**零新增依赖优先：自实现最小 JSON-RPC stdio 帧**（推荐，避免安装包膨胀）。
  - API 影响：无（不新增 REST / WS）。
  - Schema / DB 影响：无（只读）。
  - Event / 异步任务影响：无。
  - 前端 / 客户端影响：无（不随桌面端启动；只提供启动器与配置示例）。
  - 测试影响：工具级单测 + **只读断言（任何写操作必须失败）** + 并发读写（WAL）冒烟。
- **是否涉及产品裁决**：`YES`

---

## 1. 审批

- **人工 CTO**：**2026-12-19 批准**（采纳 §2 建议裁决条款；4 个遗留问题按提案默认；见 22 号裁决 §5）。
- **保护基线变更**：`docs/04-api/01-Local-Core-Contract-v0.1.md` 新增 §3.8 + §5 修订记录（已随 2026-12-19 docs-only 提交落地）。

## 2. 建议裁决条款

> 确认「本地只读 MCP Server」纳入 V1.x：以一个 **stdio** 独立进程（`python -m app.mcp_server`）由外部 MCP 客户端拉起，只读打开本机 SQLite（`mode=ro`）、不监听端口、不需要 `MC_AUTH_TOKEN`、不写数据、不读取密钥；工具集限定为 8 个只读查询；知识库检索仅做本地 BM25 关键词检索（零外发、不做向量）；不暴露解释卡片与追问记录（默认不给）；不暴露声纹向量、原始音频路径、密钥与设置原文。

## 3. 工具清单（契约级）

| 工具 | 入参 | 返回（要点） | 读的表 |
|---|---|---|---|
| `list_meetings` | `limit?`（默认 20，≤ 100）、`offset?` | 会议列表：`meeting_id`、`title`、`started_at`、`ended_at`、`status`、说话人数 | `meetings` |
| `get_meeting` | `meeting_id` | 会议元信息 + 说话人列表 | `meetings`、`speakers` |
| `get_transcript` | `meeting_id`、`limit?`、`offset?` | 转写逐句（`utterance_id`、`speaker`、`start_ms`、`end_ms`、`text`） | `utterances` |
| `get_summary` | `meeting_id` | 纪要（`content_md`、`is_mock`、`created_at`、`updated_at`） | `summaries` |
| `search_meetings` | `q`、`limit?` | 跨会议全文命中（会议 + 片段） | `meetings`（like + 现有 search 口径） |
| `search_kb` | `query`、`kb_ids?`、`top_k?`（默认 5，≤ 20） | 本地 BM25 命中：`chunk_id`、`doc_id`、`kb_id`、`doc_name`、`version`、`heading_path`、`content`、`bm25_score`、`is_mock: true` | `kb_chunks`、`kb_documents`（仅 `enabled` 且 `status='ready'`） |
| `list_terms` | `kb_id?` | 术语表（`term`、`definition`、`kb_id`） | `kb_terms` |
| `get_usage` | `range?`（`all` / `30d` / `7d`） | 本地用量汇总（`totals`、`by_provider`、`by_day`、`window` 时间窗）——按 `compute_usage_window` 的 `[start_iso, end_iso)` 过滤 | `usage_records` |

**硬边界（提案写明）**：
- **不暴露**：`explanations`、`meeting_qas`（解释卡片与追问记录，默认不给）、`utterance_voiceprints`（声纹向量）、`app_settings` 全表（设置原文）、任何密钥 / token / 代理密码、`kb_files` 原文路径。
- **只读**：连接串 `mode=ro` + `PRAGMA query_only=ON`；写 SQL 必须报错（单测断言）。
- **无网络**：MCP 进程不得发起任何 HTTP / Embedding / LLM 调用；`search_kb` 只用 BM25。

## 4. 验证（实现后补全）

`NOT_EXECUTED`。

## 5. 回滚方案

- 删除 `backend/app/mcp/` 与启动器 `meeting-copilot-mcp.cmd`、文档；Contract 01 §3.8 回退；无 Schema / 数据迁移。

## 6. 遗留（需裁决一并回答）

1. 是否允许 MCP 暴露**解释卡片与追问记录**？（提案默认**不暴露**，只给转写与纪要——如需暴露，需额外 ACL 与脱敏评审）
2. 多进程并发读 SQLite（WAL）：现状 `journal_mode=WAL` 已确认（`database.py:127`），需补冒烟：MCP 只读进程与桌面端写入并发不互相阻塞/损坏。
3. MCP 工具返回值是否需要截断上限（长转写 / 长 chunk 正文）——提案：`get_transcript` 默认分页 200 句/页、`content` 单条 ≤ 4,000 字符。
4. 是否随安装包提供启动器（提案：是，`meeting-copilot-mcp.cmd` + `docs/09-deployment/` 配置示例）。
