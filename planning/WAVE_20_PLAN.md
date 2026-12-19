# Wave 20 研发计划（本地只读 MCP Server）

- **状态**：`PLANNING_REVIEW`（待人工 CTO 批准 `22 号裁决` / `CCR-013` 后开工）
- **基线版本**：`v1.12.1`（`main = develop = v1.12.1`；`DONE 82 / BACKLOG 1 / SUPERSEDED 1`）
- **上位依据**：`OD-033`（2026-12-12 CTO 认可方向）· [CCR-013](../ccr/CCR-013-local-mcp-server-draft.md) · [22 号增量裁决](../docs/01-prd/22-Wave20-本地只读MCP-Server增量裁决-v1.0.md) · [Contract 01](../docs/04-api/01-Local-Core-Contract-v0.1.md) §2.1
- **契约与后端影响**：Contract 01 新增 §3.8（本地只读 MCP 进程 stdio）+ §5 修订记录；**零 Schema 变更**（`SCHEMA_VERSION = 7`）；**零新增依赖**；**零前端改动**
- **来源**：`v1.12.1` 发布后下一步规划——`OD-033` 候选

---

## 1. 本波做什么 / 明确不做什么

### In Scope

1. **MCP 只读服务端（`M20-BE-001`，CCR-013）**
   - 新增 `backend/app/mcp/` 包：`__main__.py`（`python -m app.mcp_server` stdio 入口）、最小 JSON-RPC 2.0 帧（`initialize` / `tools/list` / `tools/call`）、8 个只读工具实现；
   - 只读打开 `MC_DATA_DIR/meeting_copilot.db`（`mode=ro` + `PRAGMA query_only=ON`）：不监听端口、不要 `MC_AUTH_TOKEN`、不写数据、不读密钥、无网络；
   - `search_kb` 仅本地 BM25（`jieba` + `rank_bm25`），不做向量、不调 provider；
   - 工具集：`list_meetings`、`get_meeting`、`get_transcript`、`get_summary`、`search_meetings`、`search_kb`、`list_terms`、`get_usage`；
   - **不暴露**：`explanations`、`meeting_qas`、`utterance_voiceprints`、`app_settings` 原文、密钥 / token / 代理密码、原始音频路径。
2. **启动器与文档（`M20-BE-002`）**
   - 安装包附 `meeting-copilot-mcp.cmd` 启动器；`docs/09-deployment/` 补 Claude Desktop / Cursor 配置示例；
   - Contract 01 §3.8 + §5 修订记录（批准后 docs-only 落地）。
3. **全量门禁与验收归档（`M20-QA-001`）**
   - 工具级单测 + **只读断言（任何写 SQL 必须失败）** + 并发读写（WAL）冒烟 + 不暴露字段断言；
   - 全量门禁（架构 / 后端 / e2e / 前端 / tools）+ 验收报告。

### Out of Scope（严禁越界）

- 不做 VAD 门控（`OD-031`）、本地 ASR 兜底（`OD-032`）、屏幕 OCR（`OD-035`）；
- 不新增 REST / WS 接口；不改 Schema；不加任何依赖（不引官方 `mcp` SDK）；
- 不随桌面端自动启动 MCP 进程；不加前端 UI；
- 不把解释卡片 / 追问记录 / 声纹向量 / 设置原文暴露给 MCP（另立 CCR 才行）；
- 不做向量检索（不调 Embedding / LLM / 网络）；
- 不改 SSOT / PRD 原文；19 号裁决暂缓项不变。

## 2. 任务队列

| Issue | 角色 | 优先级 | 状态 | 核心交付物 | 依赖 |
|---|---|---|---|---|---|
| [M20-BE-001](issues/wave-20/M20-BE-001.md) | Backend | P0 | `PLANNING_REVIEW` | `backend/app/mcp/**`：stdio 入口 + 8 个只读工具 + 只读连接 | CCR-013 / 22 号裁决 |
| [M20-BE-002](issues/wave-20/M20-BE-002.md) | Backend / Docs | P1 | `PLANNING_REVIEW` | `meeting-copilot-mcp.cmd` 启动器 + `docs/09-deployment/` 配置示例 + Contract 01 §3.8 | `M20-BE-001` |
| [M20-QA-001](issues/wave-20/M20-QA-001.md) | QA | P0 | `PLANNING_REVIEW` | 只读断言 / 不暴露字段断言 / WAL 并发冒烟 / 全量门禁 / 验收报告 | 前两项 |

**专题开发分支**：`feat/wave-20-local-mcp-server`（独立 worktree）

## 3. 质量门禁（Definition of Done）

1. `python tools/check-architecture.py` 5/5 0 违规；`python -m unittest discover -s tools -p "test_*.py"` 全绿；
2. `pytest backend/tests`、`pytest e2e -v -rs`（0 skip）、前端 `typecheck / test / build` 全绿；
3. **只读断言**：MCP 进程对 DB 的写操作必须失败（`PRAGMA query_only=ON` 报错）；文件系统层面确认连接是 `mode=ro`；
4. **不暴露断言**：dump 一次 `tools/list` 的 schema，确保无 `explanations` / `meeting_qas` / `utterance_voiceprints` / 密钥字段；`search_kb` 的返回不含向量分数；
5. **零网络**：单测 mock `socket`，确认进程不建立任何连接；
6. **WAL 并发**：桌面端写入（模拟）与 MCP 只读并发不冲突；
7. 验收报告标注 Mock / Real 边界与 `NOT_EXECUTED`（真实 Claude Desktop / Cursor 客户端联调）。

## 4. 待裁决项与 CCR 清单

| CCR / OD | 主题 | 产品裁决 | 状态 |
|---|---|---|---|
| [CCR-013](../ccr/CCR-013-local-mcp-server-draft.md) | 本地只读 MCP Server（stdio、只读、8 工具） | `YES`（新增能力） | **待裁决**（2026-12-19 正式提案） |
| [22 号裁决](../docs/01-prd/22-Wave20-本地只读MCP-Server增量裁决-v1.0.md) | 同上的裁决条款 | `YES` | **PROPOSED** |
| `OD-033` | 是否提供本地只读 MCP Server | — | OPEN → 本波裁决后关闭 |
| `OD-031` / `OD-032` / `OD-035` | VAD 门控 / 本地 ASR / 屏幕 OCR | — | OPEN（不在本波） |
| `OD-041` / `OD-042` / `OD-039` | 更新源 / 签名证书 / 真机验收 | — | OPEN（与本波无关） |

## 5. 风险与回滚

| 风险 | 缓解 | 回滚 |
|---|---|---|
| MCP 进程读到全量会议 / 知识库内容（隐私） | 只读 + 8 个只读工具 + 不暴露字段清单（§2 第 5 项） | 不启用（客户端不配即无影响）；删包 |
| 标准红线冲突（「含 Token 鉴权」） | Contract 01 §3.8 专门条款：stdio 无端口无鉴权面只读 | 删除 §3.8 |
| 与桌面端 SQLite 并发（WAL 锁） | 只读连接 `timeout`；并发冒烟 | 停用 MCP 进程 |
| 长文本撑爆客户端上下文 | `get_transcript` 分页 200 句；单条 content ≤ 4,000 字符 | 调小上限 |
| 自实现 JSON-RPC 帧不完整 | 只实现 `initialize` / `tools/list` / `tools/call` 三帧 + 单测 | 回退用官方 SDK（新 CCR） |
