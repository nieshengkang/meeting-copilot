# Wave 32 只读 MCP 协作与 Codex 交接增量裁决（v1.0）

- **日期**：`2026-12-30`
- **关联决策**：`OD-061`（`CLOSED`，`D11-A`、`D12-A` 全 A）、`OD-067`（规划 PR #192 → `2269ae1`、Batch I PR #193 → `d1d81d1` 已合入 `develop`；人工 CTO 已批复 `Stage 1` 全 A 及 `Stage 2` 之 `G1`、`G2`、`T40-2`、`T40-4`、`APP-W32`、`DEV-II`；`Stage 3`～`Stage 4` 及 B 类保持暂停）
- **关联技术契约**：[CCR-040 v0.2](../../planning/ccr/CCR-040-wave32-mcp-codex-handoff-draft.md) · [11 号交接与 MCP 合同](../04-api/11-Wave32-Handoff-MCP-Contract-v0.1.md)

## 1. 已批准方向与技术约束（`T40-1`～`T40-6`）

1. **`w32.1` 能力契约、独立编译开关与零桌面壳层增量（`T40-1`，无 `G3`）**：后端独立默认关闭编译位 `MC_W32_HANDOFF_BUILD`（`_w32_build_flags`，依赖 W28+W29+W30+W31，与 J4 互斥），前端独立默认关闭编译位 `__W32_HANDOFF_BUILD__`（`production`/`j4` 强锁 `false`，`--mode w32`/`w32-files` 级联开启）；`/api/v1/agent/capabilities` 返回 `w32.1` **17 字段**（新增 `handoff: true`、`handoff_max_items: 64`、`handoff_permit_ttl_sec: 10`，**不含**剪贴板或 MCP 进程状态）并向上兼容 `w28.1..w32.1`；**无 `G3` / 无 `DESK-W32`**（零 Electron 主进程 / Preload IPC 修改，复用渲染层可注入 `ClipboardWriter` / `navigator.clipboard.writeText`）。
2. **复用共用单锁 Runner 接入 `kind="handoff"`、内存 `HandoffReceiptStore` 与零正文守卫（`T40-2`）**：交接草稿全文、剪贴板文字、代码片段、文件名、本地绝对路径与桌面私有状态严禁进入 Python 服务端、图检查点、日志、MCP 或模型链路；严格复用既有 7 个 `/api/v1/agent/*` 端点（`POST /resume` 消费 `pause_id` 为 HTTP 单次确认闸门）；`scope` 限三角色选区 + `draft_version ∈ {"v3","v4"}`，`POST /candidates` 仅收不透明出处引用与 `preview_digest`（64-hex）且固定 `allow_direct_done=False` 强制停于 `WAITING_INPUT`；`POST /resume`（`action="issue_copy_permit"`）先复读全部来源与 `preview_digest` 再由进程内存 `HandoffReceiptStore`（单调时钟 **`TTL=10s`** `< TERMINAL_TTL_MS 30s`、独立 `meeting_id` 索引支持 `DONE` 后 `cancel`/`release`/`on_delete(mid)` 吊销、`close()` 防止 `shutdown` 竞态）签发唯一一次性复制许可；`guards.py` 对 `handoff` 扩禁收正文键与词边界密钥模式（`(?<![A-Za-z0-9_])sk-(?:proj-)?[A-Za-z0-9_-]{16,}`，不误杀含下划线 `_ID_RE` ID）。
3. **最小四段纯文本交接草稿、反幻觉隔离与 10 类哨兵净化（`T40-3`）**：保持 Wave 29–31 既有 `frontend/src/review/agent/*.ts` 模块 100% 只读；纯 TS 新增 `handoffDraft.ts` 与 `handoffSanitizer.ts`，按 `v3` 与 `v4` 独立重建固定四段纯文本（「目标 / 已明确规则 / 验收标准 / 待确认事项」，目标默认「先给影响分析与实施方案（待确认前不直接改代码或执行操作）」）；严禁透传含 `「...」`/时间戳的 `compare.ts` 原始摘要进入正文；未知支付（`payment_unknown`）、存量订单（`stock`）、极性冲突、弱线索与假设一律不入已明确规则；支持来源仅留在 UI `uiSourcesByItemId`；手改未重新匹配项标为「本人补充（待确认）」；10 类禁发哨兵净剔除并在编辑补入时阻塞。
4. **编辑态/预览态隔离、逐字冻结、`copyGuard.ts` 单次复制与告知（`T40-4`）**：`HandoffPreview.tsx` 严格分离编辑区与逐字预览区（先行拒 `\x00`、孤立代理 `0xD800..0xDFFF` 与 `>16,384` 字，再保留空行按 LF 计算一致 `preview_digest`）；点击「生成逐字预览」执行 `createAgentTask → submitAgentCandidates → getAgentTaskStatus` 缓存 `pause_id` 方解锁确认；**断外网 / 未装 MCP / 未配置 Codex 不阻塞完整编辑、预览与本机确认复制；仅当本机 `127.0.0.1` `handoff` 后端自身不可达时允许保留本地编辑与预览并 `fail-closed` 禁用「确认复制一次」（单测另用测试 `permitProvider` 覆盖）**；返回编辑、改字、失焦/`Escape`、切题/换版/撤权、`10s` 超时、材料变更或补入哨兵即废止旧许可；`copyGuard.ts` 单飞锁保双击最多写 1 次，失败保草稿，前置剪贴板同步风险告知，严禁「已提交/已创建任务/已执行」假成功文案；`HandoffPreview.tsx` 仅收可选 `mcpGuide?: ReactNode` 插槽解耦 `P1` 排期。
5. **现有只读 MCP 零扩权兼容与独立说明子组件（`T40-5`）**：严格不改 MCP 服务端源码，维持默认 8 工具（`MCP_ACTION_ITEMS_BUILD_ENABLED = False`）与 `review_mcp --enable-review` 2 提示（不入 `tools/list`、`120s` `preview_id`、总 JSON 响应 `<= 4,000` 字）；`McpGuide.tsx` 仅作只读边界说明与外部披露/费用/不可撤回告知，严禁拉起 MCP 进程或把 MCP 读取等同于复制授权。
6. **四批无环交付、36 唯一路径与 28 条验收（`T40-6`）**：4 批 / 7 卡 / 69 人时（关键路径 49 人时）/ 28 条 `NOT_EXECUTED` 验收 / 36 个唯一白名单路径（0 多写手），保持 `CCR-034/W32.md` 只读；遵照 27 号裁决，J4 零读写；关闭 `W32` 编译开关即可无损退回 `w31.1` 或普通包，零 Schema 回滚成本。

## 2. 本次明确不改变与未授权边界

- **零 SQLite Schema 迁移**（维持常规 `v8` / 隔离 `J4 = v9`）；
- **零新增模型调用 / 零新增网络外连 / 零自动发送 Codex / 零自动启动 MCP / 零 Electron 壳层修改 / 零持久化交接正文或复制许可 / 零 MCP 扩权 / 零 WS 变更 / 零 J4 读写**；
- **B 类事项持续暂停**：真实代码仓库、真实留出资料、真实外部 Codex/Claude 登录态测试、Windows 真机与实云 `S14`（`M23-QA-003`）、`M22-OPS-001`、证书（`OD-042`）、更新源（`OD-041`）、默认开关开启、合并 `main` 与发布均未获授权；
- 全部 17 场景三档分辨率（51 项记录）、黄金文本、哨兵注入、剪贴板替身与 stdio 回环演练均为**合成工程验证**，不计入 `CCR-030 B3` 真实留出评测。
