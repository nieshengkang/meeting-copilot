# Wave30　7 张完整任务卡（CCR-038）

2026-12-30 · W1 送审 v0.2（Round 1 整改版） · **全部处于 `BLOCKED`（待签审，未写入正式 `ISSUE_CATALOG.csv`）**

> **签审顺序说明**：`T38-1`（选区/先算后筛）、`T38-4`（标疑交集）、`T38-5`（受限练习与 J4 隔离）、`T38-6`（四批验收与回退）规则定义前移至 `Stage 1`；`Stage 2` 签审 `G1/G2` + `T38-2/3` + `APP-W30` + `DEV-II`；`Stage 3` 签审 `DEV-III`；`Stage 4` 签审 `DEV-IV`（`M30-QA-001` 须非实现者独立执行）。**按人工 CTO 指示，`M30-GOV-001` 硬依赖保持 `M29-QA-002` 不改（`CCR-034/W30.md` 只读未动）。**

---

## Batch I — 基线冻结与边界签审（5 人时 · 4 条验收）

### 30.1　M30-GOV-001　定议题身份、教练和记忆边界
- **角色 / 优先级 / 人时**：主控与契约审查 · P0 · 5 h · 硬依赖 `M29-QA-002`（已 `DONE`；规划基线 `develop@15ec411`）
- **允许文件**：`planning/ccr/CCR-038/APPROVAL.md`、`planning/ccr/CCR-038/BASELINE.csv`
- **禁止**：一切业务代码、受保护基线文档、`CCR-034/W30.md`、正式 `ISSUE_CATALOG.csv`
- **步骤**：① 核对批准的 `origin/develop` SHA 与 14 个共享文件 blob；② 冻结 `w30.1` 能力位、选区与主题规则、标疑只读交集边界、三类无唯一依据反例不判分与 27 号 J4 零读写限制；③ 运行内存 G0 四表校验（正例与 4 负例）。
- **验收**：`W30-01-01`..`W30-01-04`。
- **命令**：`python -X utf8 tools/check-architecture.py` + 内存 G0 四表交叉核验
- **岗位指令（仅获批后使用）**：
  ```text
  先读 AGENTS.md、WORK_STATE.md、WORK_EXECUTION_PROTOCOL.md、.ai/OWNERSHIP.md 与 planning/WAVE_30_PLAN.md。你承担主控与契约审查的 M30-GOV-001，仅限写入 CCR-038/APPROVAL.md 与 BASELINE.csv。核实 BASE、T38-1/4/5/6、DEV-I 签审及 14 个共享文件 blob，逐项回报 W30-01-01..04。禁止改代码、保护基线、CCR-034/W30.md 或合并。
  ```

---

## Batch II — 显式选区选择器与 `lineage` 共用 Runner 接入（20 人时 · 8 条验收）

> 放行门禁（`Stage 2`）：须 `Batch I` 独审通过、完成 `G1/G2` 签审并同步保护基线，并签审 `T38-2`、`T38-3`、`APP-W30`、`DEV-II`。`M30-FE-001` 与 `M30-BE-001` 零共享文件，可严格并行。

### 30.2　M30-FE-001　前序会选择和主题限定
- **角色 / 优先级 / 人时**：前端 · P0 · 10 h · 硬依赖 `M30-GOV-001`（及 `Stage 2` 门禁）
- **允许文件**：
  - 新增：`frontend/src/agent/PriorPicker.tsx`、`frontend/src/agent/topicScope.ts`、`frontend/tests/m30-fe-001.test.tsx`
  - 限域修改：`frontend/vite.config.ts`（新增 `mode === 'w30'` / `W30_LINEAGE_BUILD` 与 `__W30_LINEAGE_BUILD__`，默认/`production`/`j4`/`w28`/`w29` 强锁 `false`，与 `j4` 组合直接抛错）、`frontend/src/agent/registry.ts`（写手顺序 1/2：`isW30LineageBuildEnabled()`、`w30.1` 探测与 `prepare`/`audit` 向后兼容校验）、`frontend/src/agent/api.ts`（`AgentTaskKind` 扩 `'lineage'`、`isAuditCapabilities` 兼容 `'w29.1' | 'w30.1'`、`validateLineageResumed(64)`、`extractValidatedCandidateSlots` / `validateStatus` 三分校验）、`frontend/src/services/apiClient.ts`（扩展既有 `agent` 请求类型与 `resumeLineageTask` 支持 `kind="lineage"`，复用 7 端点；并为 `getMeetingSegments` 增加向后兼容可选参数 `signal?: AbortSignal`）
- **禁止**：`frontend/src/review/sources.ts`（只读复用）、`frontend/src/agent/Workspace.tsx`（归 `M30-FE-004`）、后端、Electron 主进程、持久化存储
- **步骤**：① 实现主会 + `0..7` 场前序会显式选择器（同名会议显示时间/ID 消歧、明确列出排除理由）；② 复用 `sources.ts` 资格/时间序/`6,000` 句/`240,000` 字符预算，只选主会时前序会读取 `0` 次；③ 实现 `w30.1` 规范摘要（前会按 `(started_at_ms, meeting_id)` 升序）与客户端双门禁。
- **验收**：`W30-02-01`..`W30-02-04`。
- **命令**：`npm --prefix frontend run typecheck` · `npm --prefix frontend test -- tests/m30-fe-001.test.tsx tests/m29-fe-501.test.ts`
- **否决**：未选前会正文被读取、允许未来/未结束/模拟/第 9 场、或默认构建开启 `__W30_LINEAGE_BUILD__`。
- **岗位指令（仅获批后使用）**：
  ```text
  先读 AGENTS.md、WORK_STATE.md、.ai/roles/frontend.md 与 planning/ccr/CCR-038/LINEAGE_HTTP.md。你承担前端 M30-FE-001，仅改本卡白名单 7 个文件。核实 DEV-II 与前驱 blob 后实施显式选区、双门禁与 w30.1 客户端校验，逐项回报 W30-02-01..04。禁止触碰 Workspace.tsx、sources.ts、后端或开启默认开关。
  ```

### 30.4　M30-BE-001　选区变动与任务失效
- **角色 / 优先级 / 人时**：后端 · P0 · 10 h · 硬依赖 `M30-GOV-001`（及 `Stage 2` 门禁、`APP-W30`）
- **允许文件**：
  - 新增：`backend/app/agent/tasks/lineage.py`、`backend/app/agent/dependencies.py`、`backend/tests/test_m30_be_001.py`
  - 限域修改：`backend/app/main.py`（限 `APP-W30` Agent 启动装配注入 `w30_lineage_enabled`、J4 互斥校验及 `on_delete` 挂载 `SelectionDependencyTracker`）、`backend/app/agent/__init__.py`（`is_w30_lineage_build()` 强制依赖 W28+W29 且读取 `_w30_build_flags`）、`backend/app/agent/registry.py`（依赖链检查、`is_runtime_available`、静态注册 `lineage`、`W30_CAPABILITIES_PAYLOAD` 与 `lineage_max_meetings=8` / `lineage_max_slots=64`）、`backend/app/agent/runner.py`（复用 Wave 29.5 单锁共用生命周期接入 `lineage` 适配器，采用懒导入确保 W28/W29 包不导入 `dependencies`/`tasks.lineage`，禁止新建第二份配额表）、`backend/app/agent/scope.py`（`ReadOnlyLineageScopeAdapter`：创建期资格/时间序不符返 `422`，读前预检 `sum(utterance_count)>6000` 返 `413`，`MAX_OFFSET=2_147_483_600`，毫秒截断比较，复读漂移返 `409 AGENT_STALE`）、`backend/app/agent/state.py`（`lineage` 常量、封闭 DTO 与错误映射）、`backend/app/api/agent_schemas.py`（严格校验 `kind="lineage"` 创建/候选/恢复载荷、NFKC+trim 码点计数与 `refs` 去重）、`backend/app/api/routes_agent.py`（在 `parse_create_payload` 前拦截未启用 `kind="lineage"` 返 `404 NOT_FOUND`，既有 7 条路由内受 `MC_W30_LINEAGE_BUILD` 保护扩展）、`backend/meeting_copilot_backend.spec`（`MC_W30_LINEAGE_BUILD=true` 时才放行 `app.agent.tasks.lineage` / `app.agent.dependencies` / `_w30_build_flags`；`_W28_EXCLUDED_PACKAGES` 与 `_candidate_filter` 逐级排除普通/W28/W29 变体）
- **禁止**：`backend/app/storage/**`、SQLite Schema 迁移、J4 模块、MCP、WS 及 `/api/v1/agent/*` 以外路由
- **步骤**：① 接入共用单锁 `AgentTaskRunner` 与 `AssembledAgentRegistry`；② 实现 4 节点 `lineage` 图（`validate_selection → build_dependencies_and_classify → human_review_interrupt → apply_resolution`，16 次转移上限、零正文检查点）；③ 实现内存 `SelectionDependencyTracker`（`register/unregister/invalidate_meeting/is_invalidated`）并接入 `main.py` `on_delete(mid)` 与复读检测（区分高代创建取消同会话旧任务、跨会话 2 槽及 tracker 内部无关引用键隔离，前端派生入口由前端内存联动失效）；④ 覆盖伪造未来时间、未选会 ID、跨任务续跑、`C3-A` 退出零复读及 J4 零读写。
- **验收**：`W30-03-01`..`W30-03-04`。
- **命令**：`pytest -q backend/tests/test_m30_be_001.py backend/tests/test_m29_be_501.py backend/tests/test_m29_be_502.py backend/tests/test_m29_be_503.py -rs`
- **否决**：新建第二份配额表、普通/W28/W29 包暴露 `lineage`、接受伪造时间/未选会引用、或产生 J4 读写。
- **岗位指令（仅获批后使用）**：
  ```text
  先读 AGENTS.md、WORK_STATE.md、.ai/roles/backend.md 与 planning/ccr/CCR-038/LINEAGE_HTTP.md。你承担后端 M30-BE-001，仅改本卡白名单 12 个文件。复用 Wave 29.5 共用单锁 Runner 接入 kind="lineage" 与 SelectionDependencyTracker，逐项回报 W30-03-01..04。禁止触碰 storage/**、Schema、J4 或开启默认开关。
  ```

---

## Batch III — 跨会时间线引擎与标疑只读交集（24 人时 · 8 条验收）

> 放行门禁（`Stage 3`）：须 `Batch II` 独审通过，并签审 `DEV-III`。`M30-FE-002` 与 `M30-FE-003` 零共享文件，可严格并行。

### 30.3　M30-FE-002　同题关系与失效传播
- **角色 / 优先级 / 人时**：前端 · P0 · 14 h · 硬依赖 `M30-FE-001`（及 `Stage 3` `DEV-III`）
- **允许文件**：`frontend/src/review/agent/lineage.ts`、`frontend/src/agent/Timeline.tsx`、`frontend/tests/m30-fe-002.test.tsx`
- **禁止**：`frontend/src/review/decisions.ts`（只读复用）、后端、持久化存储、J4 接口
- **步骤**：① 实现全选区先算后筛确定性排序（`6` 种选择顺序 × `2` 档宽窄词不变）；② 实现同名异对象 `(subject_key, scope_qualifier)` 隔离、未选中间会诚实标注与同刻冲突待核；③ 实现删前驱/换主会/改主题时的派生视图原子失效传播。
- **验收**：`W30-04-01`..`W30-04-04`。
- **命令**：`npm --prefix frontend test -- tests/m30-fe-002.test.tsx`
- **否决**：缩窄关键词后旧提议复活、同名异对象数值串用、或补造未选中间会证据。
- **岗位指令（仅获批后使用）**：
  ```text
  先读 AGENTS.md、WORK_STATE.md、.ai/roles/frontend.md 与 planning/ccr/CCR-038/COACH_RULES.md §1。你承担前端 M30-FE-002，仅改 lineage.ts、Timeline.tsx 与测试。严格实现全选区先算后筛与同名异对象隔离，逐项回报 W30-04-01..04。禁止改 decisions.ts、写持久化或调 J4。
  ```

### 30.5　M30-FE-003　把标疑定位到可复习原句
- **角色 / 优先级 / 人时**：前端 · P1 · 10 h · 硬依赖 `M30-GOV-001`、`M30-FE-001`（及 `Stage 3` `DEV-III`）
- **允许文件**：`frontend/src/agent/StudySources.tsx`、`frontend/src/agent/bookmarkAdapter.ts`、`frontend/tests/m30-fe-003.test.tsx`
- **禁止**：修改 `localStorage['mc.meeting.bookmarkedSegments']`、`meetingStore.ts`、后端、J4 接口
- **步骤**：① 只读读取标疑键，求 `SelectedMeetings ∩ BookmarkedSegments ∩ FinalUtterances`；② 孤儿书签零扩查（仅报计数），空 `utterance_ids` 跳过，合并段多原句显式列出供用户点选；③ 监听删会/清标疑/换主题即时清理复习入口。
- **验收**：`W30-05-01`..`W30-05-04`。
- **命令**：`npm --prefix frontend test -- tests/m30-fe-003.test.tsx`
- **否决**：孤儿书签触发未选会读取、合并段自动取首句、或向 `localStorage` 写入任何字节。
- **岗位指令（仅获批后使用）**：
  ```text
  先读 AGENTS.md、WORK_STATE.md、.ai/roles/frontend.md 与 planning/ccr/CCR-038/COACH_RULES.md §2。你承担前端 M30-FE-003，仅改 StudySources.tsx、bookmarkAdapter.ts 与测试。只读标疑做三方交集，逐项回报 W30-05-01..04。禁止修改 localStorage 或扩查未选会议。
  ```

---

## Batch IV — 有出处练习 UI 与独立跨会验收（24 人时 · 8 条验收）

> 放行门禁（`Stage 4`）：须 `Batch III` 独审通过，并签审 `DEV-IV`；`M30-QA-001` 须由非实现者独立执行。

### 30.6　M30-FE-004　案例练习与依据反馈
- **角色 / 优先级 / 人时**：前端 · P1 · 12 h · 硬依赖 `M30-FE-002`、`M30-FE-003`（及 `Stage 4` `DEV-IV`）
- **允许文件**：
  - 新增：`frontend/src/agent/Coach.tsx`、`frontend/src/review/agent/quiz.ts`、`frontend/tests/m30-fe-004.test.tsx`
  - 限域修改：`frontend/src/agent/registry.ts`（写手顺序 2/2：承接 `M30-FE-001` 后挂载 `history-line` 与 `coach` 视图注册）、`frontend/src/agent/Workspace.tsx`（受双门禁隔离挂载时间线与业务复习视图切换）
- **禁止**：LLM 调用、持久化存储、长期学习成绩/画像、J4 读写、`meetingStore.ts`
- **步骤**：① 实现支付回调、库存锁定、适用范围受限模板出题，解释与答案同源引用并支持一键回跳原句；② 实现三类反例（无来源、多解、已撤回）`readonly_no_score` 只读展示不判错；③ 换题/退出/清标疑/换主题清空内存状态；④ 在 `registry.ts` 与 `Workspace.tsx` 双门禁挂载视图。
- **验收**：`W30-06-01`..`W30-06-04`。
- **命令**：`npm --prefix frontend run typecheck` · `npm --prefix frontend test -- tests/m30-fe-004.test.tsx tests/m28-fe-001.test.tsx tests/m29-fe-003.test.tsx` · `npm --prefix frontend run build`
- **否决**：无唯一依据反例判错、长期成绩落盘、或未授权时发起网络/J4 调用。
- **岗位指令（仅获批后使用）**：
  ```text
  先读 AGENTS.md、WORK_STATE.md、.ai/roles/frontend.md 与 planning/ccr/CCR-038/COACH_RULES.md §3。你承担前端 M30-FE-004，承接 registry.ts (2/2) 与 Workspace.tsx 挂载，逐项回报 W30-06-01..04。禁止持久化成绩/画像、调 LLM 或触碰 J4。
  ```

### 30.7　M30-QA-001　独立跨会回归与泄漏检查
- **角色 / 优先级 / 人时**：质量与独立复核 · P0 · 12 h · 硬依赖 `M30-BE-001`、`M30-FE-004`（及 `Stage 4` `DEV-IV`）
- **允许文件**：`e2e/w30_gate.py`、`tools/eval/w30/check_fixtures.py`、`tools/eval/w30/check_results.py`、`tools/eval/w30/gold/expected.json`、`e2e/fixtures/w30/cases.json`
- **禁止**：修改任何产品源码、触碰真实用户库、将金标打入候选构建、作者自签
- **步骤**：① 构造合成跨会夹具（21/22/28 日、同名异对象、孤儿/空/合并标疑、三类练习反例）与独立预期；② 实跑 `6×2` 置换/宽窄词不变性、跨端失效传播、开发态/模拟变体默认关/W28/W29/W30 隔离矩阵（冻结 `cp311`/`cp313` 构建矩阵仅在 `DEV-IV` 另行授权隔离构建目录时实跑，未授权须诚实标注未验）、零新增送模与零 J4 读写断言、以及 `localStorage` 前后全键零改动；③ 编写单点变异检测（复活旧值、漏检同名、孤儿扩查、反例判分、J4 偷写、默认包泄漏）确保 100% 检出；④ 归档脱敏报告并交另一位独立复核者核验。
- **验收**：`W30-07-01`..`W30-07-04`。
- **命令**：`python -X utf8 tools/eval/w30/check_fixtures.py --mutations` · `python -X utf8 e2e/w30_gate.py --all` · `python -X utf8 tools/eval/w30/check_results.py --mutations`
- **否决**：任一必测跳过、变异漏检、合成外推真实、或未获独立复核签字。
- **岗位指令（仅获批后使用）**：
  ```text
  先读 AGENTS.md、WORK_STATE.md、.ai/roles/qa.md 与 planning/WAVE_30_PLAN.md。你承担独立 QA 的 M30-QA-001（未参与实现），仅写本卡 5 个验证与夹具文件，逐项回报 W30-07-01..04 及全仓门禁退出码。禁止改产品代码、读真实库或自签放行。
  ```
