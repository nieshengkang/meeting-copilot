# CCR-040　受保护基线拟同步清单（G-DOC，无 `G3`）

**拟稿，尚未写入任何受保护基线文档。** 本送审 PR（`docs/wave32-contract-planning`）**严禁**修改 `docs/00-ssot/**`、`docs/01-prd/**`、`docs/04-api/**`、`docs/07-testing/**`、`docs/09-deployment/**`、`AGENTS.md` 或任何业务/壳层源码。以下仅列经人工 CTO 批准后、进入 Stage 2（Batch II 前）拟同步的条文与边界。

## G1　产品增量与索引（待批准后同步）

- 拟新增 `docs/01-prd/32-Wave32-只读MCP协作与Codex交接增量裁决-v1.0.md`，登记 `OD-061`（`D11-A`、`D12-A` 全 A）及 `OD-067` 批准后的增量技术限制（最小四段纯文本交接草稿、支持来源仅界面查看、10 类哨兵净化、编辑/逐字预览隔离、复用 7 路由 `POST /resume` + `HandoffReceiptStore` 内存短时一次性复制许可 `TTL=10s`、6 类许可自动废止、禁止“已提交/已创建任务/已执行”文案、系统剪贴板同步风险告知、断外网/无 MCP/无 Codex 不阻塞编辑预览与本机确认复制（后端不可达时 `fail-closed` 禁确认复制）、默认 MCP 维持 8 工具与显式 2 提示不扩权且独立告知风险）。
- 拟于 `AGENTS.md` §6 追加 1 行 Wave 32 增量裁决索引（默认关闭、零 Schema、零新增送模、零自动发送 Codex、零自动启动 MCP、零 Electron 壳层修改、零 MCP 扩权、零 J4 读写）。

> **文件名演化注记**：`CCR-034/W32.md:56` 原列 `agent/handoffText.ts`、`agent/Handoff.tsx`、`e2e/w32_mcp_compat.py`；本波按仓库分层门禁（`tools/check-architecture.py`）将纯生成与哨兵净化收口为 `review/agent/handoffDraft.ts` + `review/agent/handoffSanitizer.ts`（`M32-FE-001`），将编辑/逐字预览与单次复制守卫收口为 `agent/HandoffPreview.tsx` + `agent/copyGuard.ts`（`M32-FE-002`），`CCR-034/W32.md` 原文保持只读不改。

## G2　共享技术、测试与部署指南契约（待批准后同步）

| 文件 | 拟落内容 | 边界 |
|---|---|---|
| `docs/04-api/01-Local-Core-Contract-v0.1.md` | 在现有 `/api/v1/agent` 候选专节下补充 `w32.1` 能力位说明（`handoff`、`handoff_max_items: 64`、`handoff_permit_ttl_sec: 10`）及 `kind="handoff"` 指向 11 号合同 | 不改变旧 API、健康、WS、Origin、普通包 `404` 或 `w28.1`～`w31.1` 行为 |
| `docs/04-api/11-Wave32-Handoff-MCP-Contract-v0.1.md` | 新建：固化审定后的 [HANDOFF_HTTP](HANDOFF_HTTP.md) 与 [HANDOFF_DRAFT_AND_MCP](HANDOFF_DRAFT_AND_MCP.md)，登记 UTF-8 LF SHA-256 指纹 | 严禁把可变草稿当作运行时依赖 |
| `docs/04-api/README.md` | 新增 11 号合同索引行 | 不改既有 01～10 级别 |
| `docs/07-testing/README.md` | 追加 Wave 32 的 17 场景三档分辨率（51 项记录）、10 类哨兵净化、双击/撤权/过期/重启失效、默认 8 工具与显式 2 提示 stdio 兼容、逐开关回退演练及真实资料/外部客户端未验边界 | 不把合成工程验收冒充真实留出评测或发布验收 |
| `docs/09-deployment/02-本地只读MCP-Server配置指南-v1.0.md` | 仅补充 Wave 32 交接边界交叉引用：说明手动复制交接文字与本地只读 MCP 权限彼此独立，显式 `review_mcp --enable-review` 2 提示不进入默认 `tools/list` | 维持默认 8 工具、`mode=ro` 与既有配置，不启用 `list_action_items` |

## 无 `G3`（零桌面壳层增量）声明

Wave 32 复用渲染层受控剪贴板写入并支持注入测试替身，**不新增 Electron IPC、不修改 `frontend/electron/*` 或 `frontend/desktop.build.mjs`**，因此本波**不设 `G3` 与 `DESK-W32`**。

## 签审与回退规则

1. 批准仅对明确点名的批次、技术项（`T40-1～6`）、`G1/G2`、`APP-W32` 与文件白名单生效；不推定真实资料、真实外部 Codex/Claude 登录态测试、S14、生产开关、J4 建版或发布授权。
2. 退回时仅撤销对应文档或代码提交，清除内存草稿与 `HandoffReceiptStore` 许可，保留审查与签审记录，零 Schema 回滚成本。
