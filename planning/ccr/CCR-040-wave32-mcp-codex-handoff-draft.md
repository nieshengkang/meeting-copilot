# CCR-040　Wave32 只读 MCP 协作与 Codex 交接技术契约

2026-12-30　·　v0.2 整改送审（纯文档草案，待 Round 2 独立对抗式复审）　·　[OD-067 OPEN](../OPEN_DECISIONS.md)　·　[实施计划](../WAVE_32_PLAN.md)　·　[审批表](../progress/2026-12-30/wave32-contract/APPROVALS.csv)

**决议效力。** 人工 CTO 已确认 [CCR-034 的 D11～D12 全 A](CCR-034-wave28-32-langgraph-draft.md#w32)（`OD-061` CLOSED），并授权基于 `origin/develop@3ffdbc33e1f10b3ea73f84446e9a13098a9fcf38`（`3ffdbc3`）在隔离工作树编制 Wave 32 W4→W1 规划与技术契约草案（纯文档，送独立评审）。Wave 31 已完成 W3 收口落库 `origin/develop@3ffdbc3`（`M31-QA-001` 为 `DONE`）。**22 号 / 24 号 / 27 号增量裁决**继续生效。**本文为纯文档送审包，未授权启动 Wave 32 编码、修改保护基线、修改 `CCR-034/W32.md`、注册 `kind="handoff"`、开启默认开关、读取真实用户数据或发布。**

## 一、需要技术确认的边界

**提出方**　主控按 W4→W1 规划送审。关联 Wave 32 之 `M32-GOV-001` 至 `M32-OPS-001` 共 7 张候选卡。权威顺序遵循 [AGENTS](../../AGENTS.md)、[SSOT](../../docs/00-ssot/01-SSOT-Meeting-Copilot-v1.0.md)、[22 号裁决](../../docs/01-prd/22-Wave20-本地只读MCP-Server增量裁决-v1.0.md)、[24 号裁决](../../docs/01-prd/24-Wave22-MCP只读行动项查询增量裁决-v1.0.md)、[27 号裁决](../../docs/01-prd/27-会后评审质量与内测保护增量裁决-v1.0.md)、[28 号裁决](../../docs/01-prd/28-Wave28-32小聆Agent方案增量裁决-v1.0.md)、[07～10 号合同](../../docs/04-api/README.md) 与 [执行协议](../../WORK_EXECUTION_PROTOCOL.md)。

**当前问题**　Wave 28～31 已交付会前准备（`prepare`）、三方核查与反例推演（`audit`）、跨会脉络与有出处练习（`lineage`/`coach`）、研发影响与四要素未执行用例（`validation`）。Wave 32 需要把已核对的目标、规则、验收标准与待确认项整理为可编辑的纯文本交接草稿，经本人逐字预览与一次性许可后由桌面执行一次手动复制交给 Codex，同时验证既有本地只读 MCP（8 工具 + 显式 2 提示）与外部客户端的披露边界。若缺乏严格边界，极易出现：把旧版/未知/弱线索混入已定规则、草稿夹带原话/真实路径/姓名/代码/密钥/解释问答、后端保存或日志泄露交接正文、双击或改字/失焦/换版后仍复用旧许可、界面误报“已提交给 Codex”、借交接扩大 MCP 工具权限或把打开 MCP 客户端等同于同意剪贴板复制。

**涉及产品裁决 YES（增量技术限制随 T40-1/2/3/4/5 明示送审）。** `D11`、`D12` 已定；以下技术限制涉及用户可见行为——交接草稿默认目标限定“先给影响分析与实施方案”、支持来源仅在界面查看不进正文、10 类禁发哨兵拦截、编辑态/预览态隔离且保留空行逐字预览、复用既有 7 路由（`POST /resume` 为 HTTP 唯一一次性确认闸门，`HandoffReceiptStore` 为进程内 `TTL=10s` 短时复制许可账本，重启/删除/失焦即失效）、6 类状态变更自动废弃旧许可、界面明示剪贴板第三方读取/同步风险且禁止“已提交/已创建任务/已执行”文案、**断外网/未装 MCP/未配置 Codex 不阻塞完整编辑预览与本机确认复制（仅当本机 `handoff` 后端不可达时 `fail-closed` 禁用确认复制并仅留编辑预览）**、MCP 维持默认 8 工具与显式 2 提示且与复制流程严格解耦。

> **文件拆耦映射备注（对照 `CCR-034/W32.md:56`）**：原总纲草案 `agent/handoffText.ts` + `agent/Handoff.tsx` 在本契约中按架构门禁（`tools/check-architecture.py` 分层隔离）细化拆耦为纯计算层 `review/agent/handoffDraft.ts` + `review/agent/handoffSanitizer.ts`（`M32-FE-001`）与受控渲染层 `agent/HandoffPreview.tsx` + `agent/copyGuard.ts`（`M32-FE-002`）；`planning/ccr/CCR-034/W32.md` 保持只读不改。
> **TTL 基准对齐备注（对照 `CCR-034/PROTOCOL.md:35,54`）**：`copy_permit` 有效期维持原提案 `10s`（`handoff_permit_ttl_sec: 10`，`< TERMINAL_TTL_MS 30s`），既避免超短周期竞态误杀，又零偏离 `PROTOCOL.md`。

| 技术项 | A · 推荐及本稿覆盖范围 | B · 备选和代价 |
|---|---|---|
| T40-1 `w32.1` 能力契约、独立编译开关与零桌面壳层增量 | 后端 `MC_W32_HANDOFF_BUILD`（`_w32_build_flags`，依赖 W28+W29+W30+W31，与 J4 互斥）与前端 `__W32_HANDOFF_BUILD__`（`production`/`j4` 强锁 `false`，`--mode w32`/`w32-files` 级联开启）；`/capabilities` 返回 `w32.1` **17 字段**（扩展 `handoff`、`handoff_max_items=64`、`handoff_permit_ttl_sec=10`，不含 MCP/剪贴板标识），向上兼容 `w28.1..w32.1`；**无 `G3`**，复用现有浏览器剪贴板写入并支持注入替身 | 新增 Electron 主进程/Preload IPC 或把 MCP 状态并入后端 `/capabilities`；增加壳层审核面并把本地复制与外部 MCP 进程强绑定 |
| T40-2 共用单锁 Runner 接入 `kind="handoff"`、内存一次性 `HandoffReceiptStore` 与零正文守卫 | 复用 Wave 29.5 共用单锁 `AgentTaskRunner`、`SelectionDependencyTracker`（`_DEPENDENCY_TRACKED_KINDS` 扩至 `{"lineage","validation","handoff"}`）及既有 7 个 `/api/v1/agent/*` 端点（`POST /resume` 为 HTTP 单次闸门）；`scope` 为三角色选区 + `draft_version ∈ {"v3","v4"}`，`w32.1` 摘要捕获全部变化；`POST /candidates` 仅收不透明分段/出处引用与 `preview_digest`（64-hex），强制进入 `WAITING_INPUT`（`allow_direct_done=False`）；`POST /resume`（`action="issue_copy_permit"`）先重核来源与 `preview_digest` 再由 `HandoffReceiptStore` 签发唯一一次性短时许可（`TTL=10s`，含独立 `meeting_id` 索引使 `DONE` 后删会/取消/释放/关闭均可即时吊销）；`guards.py` 扩展禁收正文与路径/代码/词边界密钥 | 新增第 8 HTTP `/consume` 路由或把交接正文/许可写入 SQLite/磁盘；违反零路由扩权与 `D11-A` 零持久化红线 |
| T40-3 最小纯文本交接草稿、反幻觉隔离与 10 类哨兵净化 | 在 `frontend/src/review/agent/` 新增纯 TS 模块 `handoffDraft.ts` 与 `handoffSanitizer.ts`，分别基于当前已核对结构化证据（严禁直接透传含 `「...」`/时间戳的 `compare.ts` 原始摘要）独立重建 `v3` 与 `v4` 四段正文（目标/规则/验收/待确认）；未知支付、存量订单、极性冲突与缺前提条目强制落入「待确认」或剔除；支持来源仅在 UI 展示；10 类禁发哨兵拦截原话、盘符/UNC/POSIX 路径、姓名、代码围栏/语法块、词边界密钥/凭据（不误杀 `task-id`/`v3`/`v4`/含下划线 ID）及解释/问答内容；手改事实须重新匹配，未证标「本人补充 / 待确认」 | 允许摘要、聊天问答、模型推断或仅靠旧稿直接补全交接正文；违背防幻觉铁律与交接真实性约束 |
| T40-4 编辑态/预览态隔离、逐字冻结、`copyGuard.ts` 单次复制与告知 | `HandoffPreview.tsx` 严格分离编辑区与逐字预览区（先拒 `\x00`/孤立代理/`>16,384` 字再 `\r\n`/`\r`→`\n` 保留全部空行计算 SHA-256 `preview_digest`，触发 `create→submit→getAgentTaskStatus` 握手缓存 `pause_id` 方解锁确认）；**本机 `handoff` 后端不可达时 `fail-closed` 禁用确认复制并保留本地编辑预览**（单测另以注入 `permitProvider` 覆盖）；返回编辑、改字、失焦/`Escape`、切题/换版/撤权、`10s` 超时、材料被删或补入哨兵均立即作废旧许可；`copyGuard.ts` 单飞互斥仅写 1 次，失败保留草稿，明示剪贴板同步风险，严禁假成功文案 | 允许未完成服务端复核的离线降级直接写剪贴板、编辑态复制或双击写两次；造成未经复核外传或假成功 |
| T40-5 现有只读 MCP 零扩权兼容与独立说明子组件 | 默认 `app.mcp_server` / `--mcp` 严格维持 8 工具且 `prompts/*` 返 `-32601`；显式 `app.review_mcp --enable-review` / `--mcp --enable-review` 维持同 8 工具（提示名绝不进入 `tools/list`）与既有 2 提示（`prepare_meeting`、`trace_requirement`），沿用 `_RECENT_LIMIT=20`、选会 `1..8`、`4,000` 字截断与 `preview_id` `120s` 确认；`McpGuide.tsx` 冻结 Props 作为交接页可选子组件，独立告知客户端转发/外部费用/不可撤回风险且不自动拉起 MCP | 借交接增加第 9 工具、把提示塞入 `tools/list`、由桌面后台静默启动 MCP 进程或把复制授权混同 MCP 读取授权 |
| T40-6 4 批 7 卡 36 路径零多写手、28 条验收与一键回退 | 7 卡（`69h`，关键路径 `49h`）分 Batch I–IV；后端集中 `M32-BE-001`、MCP 说明与兼容测试归 `M32-INT-001`、前端公共接线集中 `M32-FE-002`，实现 **36 条记录 = 36 唯一路径（0 多写手）**；`28` 条可判定验收全 `NOT_EXECUTED`（含 17 场景 × 3 分辨率 51 项与逐开关关闭回退）；关闭 `W32_*` 开关无损退回 `w31.1`/普通包 | 跨批多写手频繁交接共享文件或省略默认/显式 MCP 协议回归 |

## 二、合同与变更清单

| 模块 | 详细附件 | 本波净变更 |
|---|---|---|
| `w32.1` REST / 许可图 / 守卫 | [HANDOFF_HTTP](CCR-040/HANDOFF_HTTP.md) | 扩展 `w32.1` 能力位（17 字段）、`kind="handoff"`、`HandoffReceiptStore` 一次性 `copy_permit`、`guards.py` 扩展禁收交接正文；复用既有 7 个 `/api/v1/agent/*` 端点 |
| 最小草稿、复制守卫与 MCP 兼容 | [HANDOFF_DRAFT_AND_MCP](CCR-040/HANDOFF_DRAFT_AND_MCP.md) | `handoffDraft.ts`/`handoffSanitizer.ts` 四段式草稿与 10 类哨兵净化、`HandoffPreview.tsx`/`copyGuard.ts` 逐字冻结与单次写保护、`McpGuide.tsx` 与 `w32_mcp_compat.py` 协议回归 |
| 任务卡与白名单 | [CARDS](CCR-040/CARDS.md) · [FILES](../progress/2026-12-30/wave32-contract/FILES.csv) | 7 张候选卡、**36 条写入记录 = 36 个唯一路径**（21 拟新增 + 15 限域修改，精确 blob 锁定于 `develop@3ffdbc3`，0 多写手） |
| 保护基线拟同步（无 `G3`） | [G-DOC](CCR-040/G-DOC.md) | `G1`（32 号 PRD + `AGENTS.md` §6）、`G2`（API 01 & 11 号合同 + README + `07-testing` + `09-deployment/02-MCP配置指南` 边界注记）；**无 `G3`**，本送审 PR 零修改任何保护基线 |
| 验收矩阵与签审 | [ACCEPTANCE](../progress/2026-12-30/wave32-contract/ACCEPTANCE.csv) · [APPROVALS](../progress/2026-12-30/wave32-contract/APPROVALS.csv) | 14 组原 `M32-*-A/B` → `28` 条逐条可判定用例，全部 `NOT_EXECUTED` |
| Schema / 网络 / 权限 | 延续常规 `v8` 与隔离 `v9` | 零表、零迁移、零新增送模、零外连、零自动发送 Codex、零自动启动 MCP、零 MCP 扩权、零 Electron 壳层修改、零 J4 读写 |

## 三、核心业务验收路径

1. **v3 / v4 最小纯文本草稿与哨兵拦截**：分别由 `v3` 与 `v4` 已核对证据生成四段草稿（默认目标“先给影响分析与实施方案”），支持来源仅界面查看不进正文；未知支付与存量归入待确认、冲突不入已定规则；预置原话、路径、姓名、代码、密钥或解释问答哨兵时默认正文 0 泄漏，缺前提确定项自动剔除；断网、MCP 未装、Codex 未配置时本地编辑与预览不受阻。
2. **后端反信任与一次性短时许可**：`kind="handoff"` 仅核验选区快照与不透明分段引用（`guards.py` 拒收任何 `handoff_text`/`text`/`body`/`path`/`code`），经 `WAITING_INPUT` 人审停顿与 `POST /resume`（`action="issue_copy_permit"`）复读来源后签发唯一一次性 `copy_permit`（`TTL=10s`）。重复确认（`pause_id` 重放返 `409/404`）、跨会、过期、旧代次、换版、关闭/`DONE` 后取消与删会、拒绝、进程重启（`HandoffReceiptStore.consume_permit` 必拒）均不给或失效许可，后端拿不到交接正文且零 J4 写库。
3. **逐字预览与手动单次复制守卫**：编辑后改动过的事实须重新匹配，逐字预览保留全部空行；返回编辑、改字、失焦、切题、撤权、超时或补入禁发哨兵均废止旧许可并阻止写入。双击确认经 `copyGuard.ts` 单飞锁仅向剪贴板替身写入 `1` 次且与冻结文字逐字节一致；界面明示剪贴板同步风险，绝不出现“已提交 / 已创建任务 / 已执行”。
4. **现有只读 MCP 零扩权回归**：隔离 stdio 客户端分别验证默认 `app.mcp_server`（仅 8 工具、`prompts/list` 返 `-32601`）与显式 `app.review_mcp --enable-review`（同 8 工具且提示名不入 `tools/list` + 2 提示 `prepare_meeting`/`trace_requirement` 沿用 120s 预览与 `4,000` 字截断）；拒绝、变更、超限、无客户端场景不披露额外摘录，不混淆 MCP 读取与剪贴板复制权限。

## 四、拒绝放行与回退

任一旧稿复活、跨会错引、默认正文泄露 10 类哨兵或带出未授权材料、服务端接收到交接正文或代码/路径、双击复制写入两次或拒绝后仍写入、改字/失焦/换版后复用旧许可、界面出现“已提交给 Codex / 已创建任务 / 已执行”、默认包暴露 `handoff` 或新增 MCP 工具/提示、借交接自动启动 MCP 或写入 J4/持久化存储均为零容忍否决项。回退只需保持 `MC_W32_HANDOFF_BUILD=false` 与 `W32_HANDOFF_BUILD=false`，销毁内存草稿与 `HandoffReceiptStore` 许可，既有 8 工具与可选 2 提示维持原范围，无损退回 `w31.1` 或普通包，零 Schema 与数据回滚成本。
