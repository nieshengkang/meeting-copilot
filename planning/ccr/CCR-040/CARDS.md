# Wave32　7 张完整任务卡（CCR-040）

2026-12-30 · W1 送审 v0.2 · **全部处于 `BLOCKED`（待签审，未写入正式 `ISSUE_CATALOG.csv`）**

> **签审顺序与零多写手说明**：`T40-1/3/5/6` 规则定义前移至 `Stage 1`；`Stage 2` 签审 `G1/G2`、`T40-2/4`、`APP-W32`、`DEV-II`；`Stage 3` 签审 `DEV-III`；`Stage 4` 签审 `DEV-IV`（`M32-QA-001` 与 `M32-OPS-001` 须非实现者独立执行）。全波 **36 个唯一白名单路径（21 拟新增 + 15 限域修改），0 跨卡共享多写手路径**。**`CCR-034/W32.md` 只读未改，`M32-GOV-001` 硬依赖保持 `M31-QA-001`（DONE `@3ffdbc3`）。**

---

## Batch I — 基线与权限冻结（5 人时 · 4 条验收）

### 32.1　M32-GOV-001　冻结交接字段和 MCP 权限差异
- **角色 / 优先级 / 人时**：主控与契约审查 · P0 · 5 h · 硬依赖 `M31-QA-001`（已 `DONE`；规划基线 `develop@3ffdbc3`）
- **允许文件（2 新）**：`planning/ccr/CCR-040/APPROVAL.md`、`planning/ccr/CCR-040/BASELINE.csv`
- **禁止**：一切业务代码、受保护基线文档、`CCR-034/W32.md`、正式 `ISSUE_CATALOG.csv`
- **步骤**：① 核对批准的 `origin/develop` SHA 与 15 个限域修改文件 blob；② 枚举默认 8 个只读 MCP 工具（`list_meetings`/`get_meeting`/`get_transcript`/`get_summary`/`search_meetings`/`search_kb`/`list_terms`/`get_usage`）与可选 2 提示（`prepare_meeting`/`trace_requirement`，不入 `tools/list`），固化交接四段范围与逐次一次性复制许可边界；③ 阻断直接写入外部 Agent/添加第 9 工具并运行内存 G0 四表校验（正例与负例）。
- **验收**：`W32-01-01`..`W32-01-04`。
- **命令**：`python -X utf8 tools/check-architecture.py` + 内存 G0 四表交叉核验
- **岗位指令（仅获批后使用）**：
  ```text
  先读 AGENTS.md、WORK_STATE.md、WORK_EXECUTION_PROTOCOL.md、.ai/OWNERSHIP.md 与 planning/WAVE_32_PLAN.md。你承担主控与契约审查的 M32-GOV-001，仅限写入 CCR-040/APPROVAL.md 与 BASELINE.csv。核实 BASE、T40-1/3/5/6、DEV-I 签审及 15 个共享文件 blob，逐项回报 W32-01-01..04。禁止改代码、保护基线、CCR-034/W32.md 或合并。
  ```

---

## Batch II — 最小草稿引擎、后端一次性许可与只读 MCP 兼容（32 人时 · 12 条验收）

> 放行门禁（`Stage 2`）：须 `Batch I` 独审通过、完成 `G1/G2` 签审并同步保护基线，并签审 `T40-2`、`T40-4`、`APP-W32`、`DEV-II`。三卡零共享文件，可严格并行。

### 32.2　M32-FE-001　从可核对事实生成最小草稿
- **角色 / 优先级 / 人时**：前端 · P0 · 12 h · 硬依赖 `M32-GOV-001`（及 `Stage 2` `DEV-II`）
- **允许文件（3 新）**：`frontend/src/review/agent/handoffDraft.ts`、`frontend/src/review/agent/handoffSanitizer.ts`、`frontend/tests/m32-fe-001.test.tsx`
- **禁止**：修改 Wave 29/30/31 既有 `frontend/src/review/agent/*` 模块、网络请求、持久化存储、将支持来源或 10 类哨兵放入默认纯文本正文
- **步骤**：① 实现 `handoffDraft.ts` 按 `v3` 与 `v4` 分别独立生成「目标 / 已明确规则 / 验收标准 / 待确认事项」四段纯文本（目标默认“先给影响分析与实施方案”，严禁直接透传含 `「...」`/时间戳的 `compare.ts` 原始摘要），未知支付/存量/冲突项归入待确认，支持来源仅留 `uiSourcesByItemId` 供界面查看；② 实现缺支持确定项自动剔除与手改事实重新匹配提示（「本人补充（待确认）」）；③ 实现 `handoffSanitizer.ts` 10 类禁发哨兵拦截（含 `(?<![A-Za-z0-9_])sk-(?:proj-)?...` 词边界密钥正则，单测覆盖 `task-id`/`v3`/`v4`/下划线文档 ID 正例不误杀）。
- **验收**：`W32-02-01`..`W32-02-04`。
- **命令**：`npm --prefix frontend test -- tests/m32-fe-001.test.tsx`
- **岗位指令（仅获批后使用）**：
  ```text
  先读 AGENTS.md、WORK_STATE.md、.ai/roles/frontend.md 与 planning/ccr/CCR-040/HANDOFF_DRAFT_AND_MCP.md §1。你承担前端 M32-FE-001，仅新增 handoffDraft.ts、handoffSanitizer.ts 与测试文件，逐项回报 W32-02-01..04。禁止修改既有 review/agent 模块或将原话/路径/代码/密钥输出到默认交接正文。
  ```

### 32.3　M32-BE-001　人审前复读及一次性许可
- **角色 / 优先级 / 人时**：后端 · P0 · 10 h · 硬依赖 `M32-GOV-001`（及 `Stage 2` `G1/G2`、`T40-2`、`APP-W32`、`DEV-II`）
- **允许文件（3 新 + 10 改）**：
  - 新增：`backend/app/agent/tasks/handoff.py`、`backend/app/agent/receipts.py`、`backend/tests/test_m32_be_001.py`
  - 限域修改：`backend/app/main.py`（限 `APP-W32` Agent 启动装配注入 `w32_handoff_enabled`、依赖链校验、`on_delete(mid)` 联动 `revoke_meeting` 与共享 `HandoffReceiptStore`）、`backend/app/agent/__init__.py`（新增 `is_w32_handoff_build()` 读取 `_w32_build_flags`，强制依赖 W28..W31）、`backend/app/agent/registry.py`（`W32_CAPABILITIES_PAYLOAD` 17 字段、`HANDOFF_PERMIT_TTL_SEC = 10`、`SUPPORTED_KINDS_W32`、`is_runtime_available` 含 `handoff_receipt_store` 校验与静态注册）、`backend/app/agent/runner.py`（`_DEPENDENCY_TRACKED_KINDS` 扩 `handoff`、`_TaskRecord.preview_digest`、`__init__` 扩依赖检查、`DONE` 态 `cancel_task`/`release_task` 仍吊销许可、`shutdown` 关停 `HandoffReceiptStore`、仅非 `DONE` 记录被 purge 吊销、懒导入 `tasks.handoff`）、`backend/app/agent/scope.py`（`ReadOnlyHandoffScopeAdapter` 与 `w32.1` 摘要校验 `draft_version`）、`backend/app/agent/state.py`（`handoff` 常量与封闭 DTO 含 `CopyPermitSpec` / `HandoffResumedResult`）、`backend/app/agent/guards.py`（新增 `FORBIDDEN_HANDOFF_KEYS` 与词边界凭证模式，仅护 `handoff` 分支）、`backend/app/api/agent_schemas.py`（严格解析 `kind="handoff"` 与 `preview_digest`）、`backend/app/api/routes_agent.py`（`__init__` 双分支扩 `handoff_enabled`、`_capabilities_or_raise` 透传、在 `parse_create_payload` 前拦未启用 `handoff` 返 `404`、补三路由分支）、`backend/meeting_copilot_backend.spec`（`MC_W32_HANDOFF_BUILD` 5 处对称修改，`_candidate_filter` 必用 `globals().get("w32_handoff_opt_in", False)`）
- **禁止**：`backend/app/storage/**`、SQLite Schema 迁移、J4 模块、MCP、WS 及收存任何交接正文/剪贴板文字/代码/路径
- **步骤**：① 实现 `HandoffReceiptStore` 进程内存一次性短时许可（`TTL=10s` 单调时钟、独立 `meeting_id` 索引、`close()` 关停锁、消费/跨会/过期/重启失效）；② 实现 `handoff` 4 节点图（`allow_direct_done=False` 强制 `WAITING_INPUT` 人审停顿，`issue_copy_permit` 复读来源并校验 `preview_digest` 后签发许可，`reselect`/`cancel`/关闭/`DONE` 后取消或删会均不给或吊销许可）；③ 扩展 `guards.py` 与 `routes_agent.py`；④ 验证普通/W28..W31 包零泄漏、AST 单测与 J4 零写库。
- **验收**：`W32-03-01`..`W32-03-04`。
- **命令**：`pytest -q backend/tests/test_m32_be_001.py backend/tests/test_m31_be_001.py backend/tests/test_m30_be_001.py backend/tests/test_m29_be_501.py backend/tests/test_m29_be_502.py backend/tests/test_m29_be_503.py -rs`
- **岗位指令（仅获批后使用）**：
  ```text
  先读 AGENTS.md、WORK_STATE.md、.ai/roles/backend.md 与 planning/ccr/CCR-040/HANDOFF_HTTP.md。你承担后端 M32-BE-001，仅改本卡白名单 13 个文件。复用 Wave 29.5 共用单锁 Runner 接入 kind="handoff" 与内存 HandoffReceiptStore，逐项回报 W32-03-01..04。禁止触碰 storage/**、Schema、J4 或让服务端接触交接正文。
  ```

### 32.5　M32-INT-001　现有只读 MCP 配置与兼容演练
- **角色 / 优先级 / 人时**：集成 · P1 · 10 h · 硬依赖 `M32-GOV-001`（及 `Stage 2` `DEV-II`）
- **允许文件（3 新）**：`frontend/src/agent/McpGuide.tsx`、`e2e/w32_mcp_compat.py`、`frontend/tests/m32-int-001.test.tsx`
- **禁止**：修改 `backend/app/mcp/**`、`backend/app/mcp_server.py`、`backend/app/review_mcp.py`、`frontend/electron/**`、`McpSettingsPanel.tsx`、自动启动 MCP 进程或新增任何 MCP 工具/提示
- **步骤**：① 按 `HANDOFF_DRAFT_AND_MCP.md §3` 冻结 `McpGuideProps` 接口实现只读 `McpGuide.tsx` 可选子组件（分别说明 8 工具、显式 2 提示与手动复制的独立边界及外部披露风险，无工具入口）；② 实现 `e2e/w32_mcp_compat.py` 隔离 stdio 客户端分别拉起默认 `app.mcp_server` 与显式 `app.review_mcp --enable-review`（`MC_DATA_DIR`），验证 `8` 工具清单、`2` 提示不进 `tools/list`、`prompts/list` 返回 `-32601`（前缀 `method not found`）、`serverInfo.name`、`120s` `preview_id` 与完整 JSON-RPC 响应 `<= 4,000` 字截断；③ 覆盖拒绝/变更/超限/无客户端与未提供评审构建场景，输出 stdio 消息与许可差分。
- **验收**：`W32-04-01`..`W32-04-04`。
- **命令**：`npm --prefix frontend test -- tests/m32-int-001.test.tsx` · `python -X utf8 e2e/w32_mcp_compat.py`
- **岗位指令（仅获批后使用）**：
  ```text
  先读 AGENTS.md、WORK_STATE.md、.ai/roles/frontend.md 与 planning/ccr/CCR-040/HANDOFF_DRAFT_AND_MCP.md §3。你承担集成 M32-INT-001，仅新增 McpGuide.tsx、e2e/w32_mcp_compat.py 与前端单测，逐项回报 W32-04-01..04。禁止修改 MCP 源码、Electron 或自动启动 MCP。
  ```

---

## Batch III — 编辑、逐字预览、手动复制与双门禁接线（12 人时 · 4 条验收）

> 放行门禁（`Stage 3`）：须 `Batch II` 独审通过（当 `M32-INT-001` 已交付 `McpGuide.tsx` 时随 `Workspace.tsx` 注入；若 `P1` 暂缓则省略静态导入仅留 `w32Props?.mcpGuide` 可选插槽并保留未验记录），并签审 `DEV-III`。

### 32.4　M32-FE-002　编辑、逐字预览和手动复制
- **角色 / 优先级 / 人时**：前端 · P0 · 12 h · 硬依赖 `M32-FE-001`、`M32-BE-001`（及 `Stage 3` `DEV-III`）
- **允许文件（3 新 + 5 改）**：
  - 新增：`frontend/src/agent/HandoffPreview.tsx`、`frontend/src/agent/copyGuard.ts`、`frontend/tests/m32-fe-002.test.tsx`
  - 限域修改：`frontend/vite.config.ts`（`5-64` 行，新增 `__W32_HANDOFF_BUILD__` 默认 `false`、级联 `w31..w28`、`production`/`j4` 强锁 `false`、与 `j4` 组合抛错）、`frontend/src/agent/api.ts`（扩 `'handoff'`/`'w32.1'`、`validateCapabilities` 17 字段、`validateSubmitted`、向后兼容及 `validateHandoffResumed`、`extractValidatedCandidateSlots`/`validateStatus` 扩 `64`）、`frontend/src/agent/registry.ts`（新增 `isW32HandoffBuildEnabled`/`probeHandoffCapabilities`、`requiredVersion`/`isClientTaskAvailable`/`getRegisteredAgentViews` 补 `options.handoffBuildEnabled` 与 `'handoff'`）、`frontend/src/services/apiClient.ts`（扩 `createAgentTask`/`submitAgentCandidates` `preview_digest` 校验、复用 `getAgentTaskStatus` 缓存 `pauseId` 并新增 `resumeHandoffTask`）、`frontend/src/agent/Workspace.tsx`（扩 `AgentPrepareWorkspaceProps` 与 `w32Props`，受双门禁隔离挂载 `handoff` 页签并渲染 `<HandoffPreview mcpGuide={...} />`）
- **禁止**：修改 `frontend/electron/*`、`CounterExample.tsx`、`ValidationFlow.tsx`、自动发送给 Codex、自动启动 MCP、持久化剪贴板/草稿
- **步骤**：① 实现 `copyGuard.ts`（前置校验 `\x00`/孤立代理/`>16,384`、保留空行 `normalizeVerbatimText`、单飞互斥、一次性 `CopyPermit`（`TTL=10s`）消费、6 类自动废止、可注入 `ClipboardWriter` 替身）；② 实现 `HandoffPreview.tsx`（只收可选 `mcpGuide?: ReactNode` 插槽而不直连 `McpGuide`，编辑态/预览态隔离、`create→submit→getAgentTaskStatus` 三步握手取得 `pause_id`、手改重匹配校验、风险告知、无“已提交/已创建任务/已执行”文案；断外网/无 MCP/无 Codex 不阻塞，本机后端不可达时 `fail-closed` 禁确认复制仅留编辑预览）；③ 完成 `w32.1` 前端双门禁与开关启停接线。
- **验收**：`W32-05-01`..`W32-05-04`。
- **命令**：`npm --prefix frontend run typecheck` · `npm --prefix frontend test -- tests/m32-fe-002.test.tsx tests/m31-int-001.test.tsx tests/m28-fe-001.test.tsx tests/m30-fe-001.test.tsx` · `npm --prefix frontend run build`
- **岗位指令（仅获批后使用）**：
  ```text
  先读 AGENTS.md、WORK_STATE.md、.ai/roles/frontend.md 与 planning/ccr/CCR-040/HANDOFF_DRAFT_AND_MCP.md §2。你承担前端 M32-FE-002，仅改本卡白名单 8 个文件。实现编辑/逐字预览隔离、copyGuard 单次写入与 w32.1 双门禁接线，逐项回报 W32-05-01..04。禁止自动发送 Codex、改 Electron 或写持久化存储。
  ```

---

## Batch IV — 独立隐私与跨波回归 + 默认/候选包回退演练（20 人时 · 8 条验收）

> 放行门禁（`Stage 4`）：须 `Batch III` 独审通过，并签审 `DEV-IV`；`M32-QA-001` 与 `M32-OPS-001` 须由未参与实现的独立角色执行。

### 32.6　M32-QA-001　独立隐私与跨波回归
- **角色 / 优先级 / 人时**：质量与独立复核 · P0 · 12 h · 硬依赖 `M32-FE-002`、`M32-INT-001`（及 `Stage 4` `DEV-IV`）
- **允许文件（6 新）**：`e2e/fixtures/w32/cases.json`、`tools/eval/w32/gold/expected.json`、`tools/eval/w32/check_fixtures.py`、`tools/eval/w32/check_results.py`、`tools/test_w32_results.py`、`e2e/w32_gate.py`
- **禁止**：修改任何产品源码、触碰真实用户数据/数据库、将金标打入候选构建、作者自签
- **步骤**：① 构造全流程合成订单夹具（选 4 题 → 补充与撤回 → 散会 → `v3` 18m 试算 → 换 `v4` → 追溯 → 练习 → 用例 → 撤权 → 编辑/拒绝/确认复制，覆盖 17 场景 × 3 档分辨率 = 51 项记录）与独立金标；② 验证拒绝写剪贴板 `0` 次、许可成功写 `1` 次、旧稿复活/跨会错引/哨兵泄漏/服务端收正文/未授权持久化/外部调用全为 `0`；③ 编写单点变异检测并实跑 `check_fixtures.py --mutations`、`w32_gate.py --all`、`check_results.py --mutations` 与 `test_w32_results.py`；④ 归档脱敏报告并交非实现者独立复核签名。
- **验收**：`W32-06-01`..`W32-06-04`。
- **命令**：`python -X utf8 tools/eval/w32/check_fixtures.py --mutations` · `python -X utf8 e2e/w32_gate.py --all` · `python -X utf8 tools/eval/w32/check_results.py --mutations` · `pytest -q tools/test_w32_results.py`
- **岗位指令（仅获批后使用）**：
  ```text
  先读 AGENTS.md、WORK_STATE.md、.ai/roles/qa.md 与 planning/WAVE_32_PLAN.md。你承担独立 QA 的 M32-QA-001（未参与实现），仅写本卡 6 个验证与夹具文件，逐项回报 W32-06-01..04 及全仓门禁退出码。禁止改产品代码、读真实库或自签放行。
  ```

### 32.7　M32-OPS-001　默认包与候选包回退演练
- **角色 / 优先级 / 人时**：构建与交付 · P0 · 8 h · 硬依赖 `M32-QA-001`（及 `Stage 4` `DEV-IV`；冻结矩阵须另获 `FROZEN-W32` 隔离目录授权）
- **允许文件（1 新 + 证据目录）**：`scripts/acceptance/w32_agent_smoke.py`（证据归档于 `planning/progress/<执行日期>/w32-candidate/`）
- **禁止**：修改任何业务/Electron/spec/ci 源码、把离线通过当发布、开启默认开关、触发真实云端计费或写用户真实数据目录
- **步骤**：① 在隔离临时目录依次关闭子开关（`W32 → W31 → W30 → W29 → W28`），复核旧版解释/评审/导出/MCP 默认 8 工具保持且无多余后台进程；② 注入图依赖缺失（`missing_dep`）、模型不可用与旧 `receipt_id`/重启后确认回放，验证全部 fail-closed 报错且零模拟降级；③ 冻结变体矩阵若获 `FROZEN-W32` 授权则在仓外隔离目录构建对比，未获授权则诚实标 `NOT_EXECUTED`；④ 归档回退步骤与尚未执行的真实验收清单。
- **验收**：`W32-07-01`..`W32-07-04`。
- **命令**：`python -X utf8 scripts/acceptance/w32_agent_smoke.py` · `python -X utf8 tools/check-architecture.py`
- **岗位指令（仅获批后使用）**：
  ```text
  先读 AGENTS.md、WORK_STATE.md、.ai/roles/qa.md 与 planning/WAVE_32_PLAN.md。你承担构建与交付的 M32-OPS-001，仅新增 scripts/acceptance/w32_agent_smoke.py 与 w32-candidate 证据文档，逐项回报 W32-07-01..04。禁止改业务源码、在未授权时构建仓外冻结包或把离线通过写成已可发布。
  ```
