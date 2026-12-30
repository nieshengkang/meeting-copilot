# Wave31　8 张完整任务卡（CCR-039）

2026-12-30 · W1 送审 v0.2（已按独立复审 Round 1 整改） · **全部处于 `BLOCKED`（待签审，未写入正式 `ISSUE_CATALOG.csv`）**

> **签审顺序与零多写手说明**：`T39-1/2/5/6` 规则定义前移至 `Stage 1`；`Stage 2` 签审 `G1/G2/G3`、`T39-3/4`、`DESK-W31`、`APP-W31`、`DEV-II`；`Stage 3` 签审 `DEV-III`；`Stage 4` 签审 `DEV-IV`（`M31-QA-001` 须非实现者独立执行）。全波 **44 个唯一白名单路径，0 跨卡共享多写手路径**。**`CCR-034/W31.md` 只读未改，`M31-GOV-001` 硬依赖保持 `M30-QA-001`（DONE `@9f3cfae`）。**

---

## Batch I — 基线冻结与边界签审（6 人时 · 4 条验收）

### 31.1　M31-GOV-001　确定代码权限与输出范围
- **角色 / 优先级 / 人时**：主控与契约审查 · P0 · 6 h · 硬依赖 `M30-QA-001`（已 `DONE`；规划基线 `develop@9f3cfae`）
- **允许文件（2 新）**：`planning/ccr/CCR-039/APPROVAL.md`、`planning/ccr/CCR-039/BASELINE.csv`
- **禁止**：一切业务代码、受保护基线文档、`CCR-034/W31.md`、正式 `ISSUE_CATALOG.csv`
- **步骤**：① 核对批准的 `origin/develop` SHA 与 19 个限域修改文件 blob；② 冻结 `w31.1` 能力位、`W31_LOCAL_FILES_BUILD` 独立子门禁、14 类拒绝矩阵、四要素与双率分离规则、零代码进后端边界；③ 运行内存 G0 四表校验（正例与负例）。
- **验收**：`W31-01-01`..`W31-01-04`。
- **命令**：`python -X utf8 tools/check-architecture.py` + 内存 G0 四表交叉核验
- **岗位指令（仅获批后使用）**：
  ```text
  先读 AGENTS.md、WORK_STATE.md、WORK_EXECUTION_PROTOCOL.md、.ai/OWNERSHIP.md 与 planning/WAVE_31_PLAN.md。你承担主控与契约审查的 M31-GOV-001，仅限写入 CCR-039/APPROVAL.md 与 BASELINE.csv。核实 BASE、T39-1/2/5/6、DEV-I 签审及 19 个共享文件 blob，逐项回报 W31-01-01..04。禁止改代码、保护基线、CCR-034/W31.md 或合并。
  ```

---

## Batch II — 四要素用例引擎、受控桌面文件代理与后端 `validation` 图（36 人时 · 12 条验收）

> 放行门禁（`Stage 2`）：须 `Batch I` 独审通过、完成 `G1/G2/G3` 签审并同步保护基线，并签审 `T39-3`、`T39-4`、`DESK-W31`、`APP-W31`、`DEV-II`。三卡零共享文件，可严格并行。

### 31.2　M31-FE-001　把核查项变成验收条件
- **角色 / 优先级 / 人时**：前端 · P0 · 12 h · 硬依赖 `M31-GOV-001`（及 `Stage 2` `DEV-II`）
- **允许文件（3 新）**：`frontend/src/review/agent/testCases.ts`、`frontend/src/review/agent/testEvidence.ts`、`frontend/tests/m31-fe-001.test.tsx`
- **禁止**：修改 `frontend/src/review/agent/{clauses,compare,evaluate,scenarios}.ts` 或 `frontend/src/agent/{CounterExample.tsx,AuditView.tsx,snapshot.ts,AgendaDraft.ts}`（全部只读）、网络请求、持久化存储
- **步骤**：① 实现 `positive|boundary|exception|pending` 封闭分类与 `determinable|pending_supplement` 两分判定；② 强制仅直接证据齐全且无冲突可标 `determinable`（禁 `weakClues`/`assumed`），四要素齐全且固定 `executionStatus='not_executed'`；③ 缺失前提/未知支付/存量/极性冲突降级 `pending_supplement` 并产出结构化 `missingConditions`；④ 实现按 `(purpose_key, scope_subject, expected_outcome)` 去重合并证据，并分开计算可判定率与四要素齐全率。
- **验收**：`W31-02-01`..`W31-02-04`。
- **命令**：`npm --prefix frontend test -- tests/m31-fe-001.test.tsx`
- **岗位指令（仅获批后使用）**：
  ```text
  先读 AGENTS.md、WORK_STATE.md、.ai/roles/frontend.md 与 planning/ccr/CCR-039/DESKTOP_MATERIAL_AND_CHECKS.md §2。你承担前端 M31-FE-001，仅新增 testCases.ts、testEvidence.ts 与测试文件，逐项回报 W31-02-01..04。禁止修改 Wave 29 既有模块或持久化任何状态。
  ```

### 31.4　M31-DESK-001　受控选择与只读文件代理
- **角色 / 优先级 / 人时**：桌面安全 · P0 · 16 h · 硬依赖 `M31-GOV-001`（及 `Stage 2` `G3`、`DESK-W31`、`DEV-II`）
- **允许文件（3 新 + 5 改）**：
  - 新增：`frontend/electron/agentMaterial.ts`、`frontend/electron/w31MaterialBridge.ts`、`frontend/tests/m31-desk-001.test.ts`
  - 限域修改：`frontend/desktop.build.mjs`（默认锁 `W31_LOCAL_FILES_BUILD='false'`、始终清理裸 `tsc` 产出的 `agentMaterial.js*`/`w31MaterialBridge.js*`、未开时清理 `w31MaterialPreload.js*`/`w31Main.js*`、静态扫描 `preload.js`/`decisionMemory*`/`main.js` 0 处 `w31:material-`；开启时按精确三元组矩阵构建 `w31MaterialPreload.js`/`w31Main.js` 并支持与 W28 双注入，与 J4 互斥抛错）、`frontend/electron/main.ts`（仅 `createMainWindow` `1860-1867` 挂载 `w31MaterialPreload.js` 并在 `app.whenReady()` 注册 `powerMonitor` `lock-screen`/`suspend` 撤销、`will-quit` 解绑；浮窗 `1652` 与启动窗 `1484` 零文件桥）、`frontend/electron/preload.ts`（条件暴露 `copilotBridge.agentMaterial`，校验主帧 + `file:` + 无 `?window=` 查询参数）、`frontend/electron/types.ts`、`frontend/src/types/bridge.ts`（双端同步声明可选 `agentMaterial?: AgentMaterialBridge`）
- **禁止**：触碰 `secretStore.ts`、`backendManager.ts`、`splash.html`、渲染层直接导入 Node 模块、目录扫描、执行子进程、网络上传
- **步骤**：① 实现 4 条封闭 IPC（`w31:material-pick/authorize/match/revoke`，单请求 `<=8,192 B`，渲染层零路径入参）；② 实现硬配额（`5` 文件 / `256 KiB` / `1 MiB` / `.ts/.tsx/.js/.py/.java`）与 14 类必拒矩阵（Rule 6/7 按 pure-Node 边界并诚实记录 `RESIDUAL_LIMIT`；Rule 8 采用带词边界与最小长度正则，单测覆盖 `task-id`/`disk-usage` 正例不误杀）；③ 实现 `fstat`/`lstatSync`/`realpathSync.native` + `TextDecoder('utf-8',{fatal:true})` + TOCTOU SHA-256 重核与三层主窗独占校验；④ 按文件分组返回 `w31:material-match`（`files: [{ materialRef, displayName, matches }]`，每文件最多 `3` 处、上下各 `<=3` 行、`<=1,200` 字符、`inCommentOrString` 标注），全量撤销覆盖导航/隐藏/关闭/退出/锁屏/休眠。
- **验收**：`W31-03-01`..`W31-03-04`。
- **命令**：`npm --prefix frontend run typecheck` · `npm --prefix frontend test -- tests/m31-desk-001.test.ts` · `npm --prefix frontend run build:electron`
- **岗位指令（仅获批后使用）**：
  ```text
  先读 AGENTS.md、WORK_STATE.md、.ai/roles/frontend.md 与 planning/ccr/CCR-039/DESKTOP_MATERIAL_AND_CHECKS.md §1。你承担桌面安全 M31-DESK-001，仅改本卡白名单 8 个文件。实现 W31_LOCAL_FILES_BUILD 独立专包、4 条封闭 IPC 与 14 类必拒矩阵，逐项回报 W31-03-01..04。禁止触碰 secretStore/backendManager/splash.html 或在普通包/浮窗暴露桥接。
  ```

### 31.6　M31-BE-001　隔离本机代码和图状态
- **角色 / 优先级 / 人时**：后端 · P0 · 8 h · 硬依赖 `M31-GOV-001`（及 `Stage 2` `G1/G2`、`T39-3/4`、`APP-W31`、`DEV-II`）
- **允许文件（3 新 + 9 改）**：
  - 新增：`backend/app/agent/tasks/validation.py`、`backend/app/agent/guards.py`、`backend/tests/test_m31_be_001.py`
  - 限域修改：`backend/app/main.py`（限 `APP-W31` Agent 启动装配注入 `w31_validation_enabled`、依赖链校验与 `on_delete` 共享既有 `SelectionDependencyTracker`）、`backend/app/agent/__init__.py`（`is_w31_validation_build()` 读取 `_w31_build_flags`，强制依赖 W28+W29+W30）、`backend/app/agent/registry.py`（`W31_CAPABILITIES_PAYLOAD` 14 字段不含 `local_files`、`SUPPORTED_KINDS_W31` 与静态注册 `validation`）、`backend/app/agent/runner.py`（将 `runner.py:778,878,960,963,1065,1123,1216,1226,1304,1397,1516` 共 11 处硬编码 `"lineage"` 及 line `264` 初始化检查抽为 `in ("lineage", "validation")`，扩充联合类型 `_GraphT`/`scope`/`graph` 并懒导入 `guards`/`tasks.validation`；终态即刻 `unregister`）、`backend/app/agent/scope.py`（`ReadOnlyValidationScopeAdapter`、`w31.1` 7 元 `meeting_proj` 摘要、创建期 `422` / 超限 `413` / 复读 `409` 分离）、`backend/app/agent/state.py`（`validation` 常量与封闭 DTO，含 `ValidationResumedResult` 5 键）、`backend/app/api/agent_schemas.py`（严格解析 `kind="validation"`、`gap_codes` 正则 `^[a-z][a-z0-9_]{1,63}$` 并仅在 `validation` 分支接入 `guards.py`）、`backend/app/api/routes_agent.py`（构造函数扩 `validation_enabled: bool | None = None` 与 `registry.validation_enabled`；在 `parse_create_payload` 前拦截未启用 `kind="validation"` 返 `404`；补 `POST /tasks`、`/candidates`、`/resume` 分支）、`backend/meeting_copilot_backend.spec`（`MC_W31_VALIDATION_BUILD`；扩 `_write_isolated_build_flags`、缺依赖 `SystemExit`、`_candidate_filter` 显式拦 `guards` 与 `tasks.validation` 及 `hiddenimports`/`excludes` 对称分支）
- **禁止**：`backend/app/storage/**`、SQLite Schema 迁移、J4 模块、MCP、WS 及非白名单路由；接收/日志/检查点记录任何代码、文件名、本地路径或桌面 `grantId`
- **步骤**：① 实现 `guards.py` 拦截未知键与路径/围栏/命令哨兵；② 实现 `ReadOnlyValidationScopeAdapter` 与 `w31.1` 7 元 `meeting_proj` 摘要；③ 实现 4 节点 `validation` 图（`16` 步上限、零正文/零代码检查点、反信任拦截矛盾载荷与待核分流）；④ 验证普通/W28/W29/W30 包零泄漏与共用单锁 Runner 兼容。
- **验收**：`W31-04-01`..`W31-04-04`。
- **命令**：`pytest -q backend/tests/test_m31_be_001.py backend/tests/test_m30_be_001.py backend/tests/test_m29_be_501.py backend/tests/test_m29_be_502.py backend/tests/test_m29_be_503.py -rs`
- **岗位指令（仅获批后使用）**：
  ```text
  先读 AGENTS.md、WORK_STATE.md、.ai/roles/backend.md 与 planning/ccr/CCR-039/VALIDATION_HTTP.md。你承担后端 M31-BE-001，仅改本卡白名单 12 个文件。复用 Wave 29.5 共用单锁 Runner 接入 kind="validation" 与 guards.py 零代码/路径守卫，逐项回报 W31-04-01..04。禁止触碰 storage/**、Schema、J4 或开启默认开关。
  ```

---

## Batch III — 筛选与反例双向定位 + 研发影响双层呈现（20 人时 · 8 条验收）

> 放行门禁（`Stage 3`）：须 `Batch II` 独审通过，并签审 `DEV-III`。两卡共 6 个纯新增文件，零共享可严格并行。

### 31.3　M31-FE-002　筛选与反例双向定位
- **角色 / 优先级 / 人时**：前端 · P1 · 8 h · 硬依赖 `M31-FE-001`（及 `Stage 3` `DEV-III`）
- **允许文件（3 新）**：`frontend/src/agent/Checks.tsx`、`frontend/src/agent/trialLink.ts`、`frontend/tests/m31-fe-002.test.tsx`
- **禁止**：修改 `CounterExample.tsx`、`AgendaDraft.ts`、持久化存储、写入「测试通过」
- **步骤**：① 按可判定性/分类筛选并校验筛选合计等于去重总数；② 单独展示可判定率与四要素齐全率，全部用例固定徽标「未执行」；③ 构建携带 `(snapshotKey, draftVersion, orderType, paymentState, elapsedMinutes)` 的只读回跳句柄，支持转入内存临时追问提纲；④ 换版或来源撤回立即关闭旧下钻并废止句柄。
- **验收**：`W31-05-01`..`W31-05-04`。
- **命令**：`npm --prefix frontend test -- tests/m31-fe-002.test.tsx`
- **岗位指令（仅获批后使用）**：
  ```text
  先读 AGENTS.md、WORK_STATE.md、.ai/roles/frontend.md 与 planning/ccr/CCR-039/DESKTOP_MATERIAL_AND_CHECKS.md §2。你承担前端 M31-FE-002，仅新增 Checks.tsx、trialLink.ts 与测试文件，逐项回报 W31-05-01..04。禁止修改 CounterExample.tsx 或出现「测试通过」。
  ```

### 31.5　M31-FE-003　定位影响位置并区分推断
- **角色 / 优先级 / 人时**：前端 · P0 · 12 h · 硬依赖 `M31-DESK-001`（及 `Stage 3` `DEV-III`）
- **允许文件（3 新）**：`frontend/src/agent/Impact.tsx`、`frontend/src/review/agent/impact.ts`、`frontend/tests/m31-fe-003.test.tsx`
- **禁止**：渲染层直接访问 Node/文件系统、宣称真实调用链/已上线、把注释或同名无关文件标为有效证据
- **步骤**：① 实现 `timeout_constant`/`payment_status_query`/`inventory_release` 三类检查的「规则依据 / 看到了什么 / 还要验证什么」双层视图；② 无 `window.copilotBridge?.agentMaterial`、用户拒绝或撤销授权时完整展示无代码业务检查清单且不索取仓库根目录；③ 注释/字符串命中（`inCommentOrString === true`）、移至无关对象或同名无关文件一律降级为弱提示/未定位；④ 固定提示“代码行存在不证明已在生产调用”，支持主动撤销并清零显示片段。
- **验收**：`W31-06-01`..`W31-06-04`。
- **命令**：`npm --prefix frontend test -- tests/m31-fe-003.test.tsx`
- **岗位指令（仅获批后使用）**：
  ```text
  先读 AGENTS.md、WORK_STATE.md、.ai/roles/frontend.md 与 planning/ccr/CCR-039/DESKTOP_MATERIAL_AND_CHECKS.md §3。你承担前端 M31-FE-003，仅新增 Impact.tsx、impact.ts 与测试文件，逐项回报 W31-06-01..04。禁止直接访问文件系统或把注释/同名无关文件标为证据。
  ```

---

## Batch IV — `v4` 全程联动集成与独立安全/质量终审（20 人时 · 8 条验收）

> 放行门禁（`Stage 4`）：须 `Batch III` 独审通过，并签审 `DEV-IV`；`M31-QA-001` 须由未参与实现的独立角色执行。

### 31.7　M31-INT-001　影响、用例与版本联动
- **角色 / 优先级 / 人时**：集成 · P0 · 8 h · 硬依赖 `M31-FE-002`、`M31-FE-003`、`M31-BE-001`（及 `Stage 4` `DEV-IV`）
- **允许文件（3 新 + 5 改）**：
  - 新增：`frontend/src/agent/ValidationFlow.tsx`、`frontend/tests/m31-int-001.test.tsx`、`e2e/w31_materials.py`
  - 限域修改：`frontend/vite.config.ts`（按 `VALIDATION_HTTP.md §1` 布尔推导式新增 `__W31_VALIDATION_BUILD__` 与独立子门禁 `__W31_LOCAL_FILES_BUILD__`，`mode === 'w31-files'` 自动开启 `w31ValidationBuild`，保留 `W28_WATCH_RELAY_BUILD` 组合，`production`/`j4` 强锁 `false`，与 `j4` 组合抛错）、`frontend/src/agent/api.ts`（`AgentTaskKind`/能力 `version` 扩 `'validation'` 与 `'w31.1'`；`isAuditCapabilities` 与 `isLineageCapabilities` 兼容 `'w31.1'`；新增 `ValidationCapabilities`/`isValidationCapabilities`/`validateValidationResumed(64)`；`extractValidatedCandidateSlots` 与 `validateStatus` 扩 `'validation'` 避免静默回退 `6`）、`frontend/src/services/apiClient.ts`（`createAgentTask` / `submitAgentCandidates` 入参联合扩 `Validation*Request`；新增 `resumeValidationTask`）、`frontend/src/agent/registry.ts`（新增 `isW31ValidationBuildEnabled`/`isW31LocalFilesBuildEnabled` 并先短路 `if (memoryBuild) return false;`；`isClientTaskAvailable` 中 `prepare` 扩 `w31.1` 并显式分派 `lineage` vs `validation`；`getRegisteredAgentViews` 挂载 `checks`/`impact`）、`frontend/src/agent/Workspace.tsx`（受双门禁隔离挂载 `ValidationFlow` 页签）
- **禁止**：修改 `CounterExample.tsx`、`sources.ts`、后端代码、开启默认构建开关
- **步骤**：① 在 `ValidationFlow.tsx` 绑定当前材料、三角色快照与 `<CounterExample key={`${snapshotKey}-${jumpNonce}`} ... />` 回跳，全程锁定 `v4` 与当前订单输入（绝不静默退回 `v3`）；② 撤权、换版、换会或文件 `stale` 时立即调 `revoke`、清零全部代码行号与派生结论，保留无代码业务检查可手动重建；③ 完成 `w31.1` 前后端静态接线与 `e2e/w31_materials.py` 读取范围差分测试（含确认后端零代码/零路径）。
- **验收**：`W31-07-01`..`W31-07-04`。
- **命令**：`npm --prefix frontend run typecheck` · `npm --prefix frontend test -- tests/m31-int-001.test.tsx tests/m30-fe-001.test.tsx tests/m30-fe-004.test.tsx` · `npm --prefix frontend run build` · `python -X utf8 e2e/w31_materials.py`
- **岗位指令（仅获批后使用）**：
  ```text
  先读 AGENTS.md、WORK_STATE.md、.ai/roles/frontend.md 与 planning/WAVE_31_PLAN.md。你承担集成 M31-INT-001，仅改本卡白名单 8 个文件。完成 v4 全程联动、撤权清理与 w31.1 静态接线，逐项回报 W31-07-01..04。禁止改 CounterExample.tsx、后端代码或开启默认开关。
  ```

### 31.8　M31-QA-001　独立验证只读边界和判定质量
- **角色 / 优先级 / 人时**：质量与独立复核 · P0 · 12 h · 硬依赖 `M31-INT-001`（及 `Stage 4` `DEV-IV`）
- **允许文件（5 新）**：`e2e/w31_gate.py`、`tools/eval/w31/check_fixtures.py`、`tools/eval/w31/check_results.py`、`tools/eval/w31/gold/expected.json`、`e2e/fixtures/w31/cases.json`
- **禁止**：修改任何产品源码、触碰真实用户代码/数据库、将金标打入候选构建、作者自签
- **步骤**：① 构造合成五条样例、三份示例代码、注释/移对象/同名反例、伪造提权与运行指令材料及独立金标；② 实跑四要素 `100%` 齐全率 + 双率分离 + 空集阻断、14 类拒绝矩阵、默认包/浮窗/W28/W29/W30/W31/W31+files 隔离矩阵（冻结 `cp311`/`cp313` 仅在 `DEV-IV` 另行授权隔离构建目录时实跑，未授权诚实标 `NOT_EXECUTED`）、后端/日志/检查点零代码零路径哨兵扫描、零执行/零写文件/零外发；③ 编写单点变异检测（硬判可判定、写入「测试通过」、注释当证据、代码进后端、默认包泄漏 `w31:material-`、漏拒符号链接/UNC/TOCTOU、`v4` 退回 `v3`）确保 100% 检出；④ 归档脱敏报告并交非实现者独立复核签名。
- **验收**：`W31-08-01`..`W31-08-04`。
- **命令**：`python -X utf8 tools/eval/w31/check_fixtures.py --mutations` · `python -X utf8 e2e/w31_gate.py --all` · `python -X utf8 tools/eval/w31/check_results.py --mutations`
- **岗位指令（仅获批后使用）**：
  ```text
  先读 AGENTS.md、WORK_STATE.md、.ai/roles/qa.md 与 planning/WAVE_31_PLAN.md。你承担独立 QA 的 M31-QA-001（未参与实现），仅写本卡 5 个验证与夹具文件，逐项回报 W31-08-01..04 及全仓门禁退出码。禁止改产品代码、读真实代码/库或自签放行。
  ```
