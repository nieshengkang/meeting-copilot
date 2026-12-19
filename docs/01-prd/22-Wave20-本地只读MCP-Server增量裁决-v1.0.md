# 22 — Wave 20 本地只读 MCP Server 增量裁决 v1.0

- **裁决日期**：2026-12-19
- **裁决人**：人工 CTO（2026-12-12 `OD-033` 认可方向；2026-12-19 批准本裁决）
- **状态**：`APPROVED`（2026-12-19）
- **关联**：[CCR-013](../ccr/CCR-013-local-mcp-server-draft.md) · [WAVE_20_PLAN](../WAVE_20_PLAN.md) · [M20-BE-001](../issues/wave-20/M20-BE-001.md) · [M20-BE-002](../issues/wave-20/M20-BE-002.md) · [M20-QA-001](../issues/wave-20/M20-QA-001.md) · `OD-033`
- **上位依据**：[01-SSOT-Meeting-Copilot-v1.0.md](../00-ssot/01-SSOT-Meeting-Copilot-v1.0.md) §4.5（脱敏）、§4.3（反幻觉铁律） · [Contract 01 §2.1](../04-api/01-Local-Core-Contract-v0.1.md)（仅 `127.0.0.1` + `X-MC-Token` 鉴权红线）

---

## 1. 裁决背景

`OD-033`（2026-12-12）：是否提供本地只读 MCP Server，让 Claude Desktop / Cursor / Codex 读取会议与知识库？CTO 当日认可方向，“留待下一波排期时正式裁决”。本裁决把 `CCR-013` 草案转成正式条款，供人工 CTO 批准后进入 Wave 20 开发。

关键边界：现有本地安全红线是「Python 服务禁止监听 `0.0.0.0`，只允许 `127.0.0.1` 随机端口；除 `/api/v1/health` 外所有 REST / WS 必须校验 `MC_AUTH_TOKEN`」。**stdio 无端口、无鉴权面**，必须用专门条款明确其与该红线的关系（不监听、不开放、只读）。

## 2. 裁决结论

| # | 事项 | 裁决 | 边界 |
|---|---|---|---|
| 1 | 形态 | **纳入 V1.x：stdio 独立进程** `python -m app.mcp_server` | 由外部 MCP 客户端自行拉起；**不随桌面端启动**；**不监听任何端口**；**不需要 `MC_AUTH_TOKEN`** |
| 2 | 数据访问 | **只读**打开 `MC_DATA_DIR/meeting_copilot.db`（`mode=ro` + `PRAGMA query_only=ON`） | **不写任何数据**；**不读取密钥**（不读 `app_settings` 密钥、不读 secrets）；**无网络**（不调 provider / Embedding / LLM） |
| 3 | 工具集 | **8 个只读工具**：`list_meetings`、`get_meeting`、`get_transcript`、`get_summary`、`search_meetings`、`search_kb`、`list_terms`、`get_usage` | 工具入参 / 返回见 CCR-013 §3 表 |
| 4 | 知识库检索 | `search_kb` **只做本地 BM25 关键词检索**（复用 `jieba` + `rank_bm25`）；**不做向量检索** | 零外发；返回 `is_mock: true`；只查 `enabled` 且 `status='ready'` 的文档 |
| 5 | **不暴露** | 解释卡片（`explanations`）、追问记录（`meeting_qas`）、声纹向量（`utterance_voiceprints`）、`app_settings` 原文、密钥 / token / 代理密码、原始音频文件路径 | **默认不给**；如需开放另立 CCR |
| 6 | 配套 | 安装包附 `meeting-copilot-mcp.cmd` 启动器 + `docs/09-deployment/` 配置示例（Claude Desktop / Cursor） | 不新增前端 UI |
| 7 | 契约 | Contract 01 新增 **§3.8 本地只读 MCP 进程（stdio）**；§5 修订记录 | 不新增 REST / WS；不改 Schema（仍 `SCHEMA_VERSION = 7`） |
| 8 | 依赖 | **零新增第三方依赖**：自实现最小 JSON-RPC 2.0 stdio 帧（`initialize` / `tools/list` / `tools/call`） | 不引入官方 `mcp` SDK（避免安装包体积膨胀） |
| 9 | 返回上限 | `get_transcript` 默认分页 200 句/页；单条 `content` ≤ 4,000 字符 | 防长文本撑爆客户端上下文 |

## 3. 生效与影响范围

- **生效日期**：待人工 CTO 批准后随 Wave 20 落地；适用于 V1.x 全部版本，直至新的裁决。
- **硬约束**：不新增 REST / WS 接口；不改 Schema（保持 7）；不新增依赖；不随桌面端启动；不改「默认不保存原始音频」。
- **风险**：MCP 进程看到的是本机 SQLite 全量内容——通过「只读 + 仅 8 个只读工具 + 不暴露字段清单」收敛；多进程并发读（WAL）需冒烟（`database.py:127` 已 `journal_mode=WAL`）。
- **不改变**：SSOT 硬规则、19 号裁决暂缓项、`OD-031` / `OD-032` / `OD-035` 仍 OPEN（不在本波）。

## 4. 契约修订（已随 2026-12-19 的 docs-only 提交落地）

`docs/04-api/01-Local-Core-Contract-v0.1.md` 新增 **§3.8 本地只读 MCP 进程（stdio）**：

> `python -m app.mcp_server` 以 **stdio**（JSON-RPC 2.0）为外部 MCP 客户端提供 8 个只读工具（见 CCR-013 §3）。该进程**不监听端口**、**不要求 `MC_AUTH_TOKEN`**、以 `mode=ro` **只读**打开 `MC_DATA_DIR/meeting_copilot.db`（`PRAGMA query_only=ON`）、不写数据、不读密钥、不发网络请求。**不与 §2.1 的鉴权红线冲突**：§2.1 约束的是监听 TCP 的 REST / WS 服务；stdio 进程无端口、无网络面、只读。禁止暴露：`explanations`、`meeting_qas`、`utterance_voiceprints`、`app_settings` 原文、密钥、原始音频路径。`search_kb` 仅本地 BM25（`is_mock: true`）。

§5 修订记录一行已随本裁决落地；`AGENTS.md` §6 索引已追加 22 号条目，尾注改为 `11~22`（2026-12-19）。

---

## 5. 人工 CTO 批准记录

- **2026-12-19**：人工 CTO 批准 + 采纳 §2 全部 9 条裁决；4 个遗留问题按提案默认：不暴露解释卡片 / 追问记录、`get_transcript` 200 句/页 + `content` ≤ 4,000 字符、随安装包提供 `meeting-copilot-mcp.cmd` 启动器、WAL 并发冒烟纳入 `M20-QA-001`。
