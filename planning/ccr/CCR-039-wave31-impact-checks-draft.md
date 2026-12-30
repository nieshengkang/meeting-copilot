# CCR-039　Wave31 研发影响与测试设计技术契约

2026-12-30　·　v0.2 技术送审（已按独立复审 Round 1 整改 `B-1`/`B-2`/`H-1`～`H-5`/`M-1`～`M-6`/`L-1`～`L-4`）　·　[OD-066 OPEN](../OPEN_DECISIONS.md)　·　[实施计划](../WAVE_31_PLAN.md)　·　[审批表](../progress/2026-12-30/wave31-contract/APPROVALS.csv)　·　[复审记录](../progress/2026-12-30/wave31-contract/REVIEW.md)

**决议效力。** 人工 CTO 已确认 [CCR-034 的 D09～D10 全 A](CCR-034-wave28-32-langgraph-draft.md#w31)（`OD-060` CLOSED），并授权编制 Wave 31 W4→W1 计划与 CCR 草案送审。Wave 30 已完成 W3 收口落库 `origin/develop@9f3cfaecabbf77bbe4a07b96afc4864be59f63ab`（`M30-QA-001` 为 `DONE`）。**27 号增量裁决**（J4 受控预览期暂停新建决定版本与写库，旧会只读）继续生效。**本文为纯文档送审包，未授权启动 Wave 31 编码、修改保护基线、修改 `CCR-034/W31.md`、注册 `kind="validation"`、构建桌面文件桥、开启默认开关、读取真实用户代码或发布。**

## 一、需要技术确认的边界

**提出方**　主控按 W4→W1 规划送审。关联 Wave 31 之 `M31-GOV-001` 至 `M31-QA-001` 共 8 张候选卡。权威顺序遵循 [AGENTS](../../AGENTS.md)、[SSOT](../../docs/00-ssot/01-SSOT-Meeting-Copilot-v1.0.md)、[27 号裁决](../../docs/01-prd/27-会后评审质量与内测保护增量裁决-v1.0.md)、[28 号裁决](../../docs/01-prd/28-Wave28-32小聆Agent方案增量裁决-v1.0.md)、[30 号裁决](../../docs/01-prd/30-Wave30-跨会决策与业务复习增量裁决-v1.0.md)、[07-Wave28 合同](../../docs/04-api/07-Wave28-Prepare-Contract-v0.1.md)、[08-Wave29 合同](../../docs/04-api/08-Wave29-Audit-Counterexample-Contract-v0.1.md)、[09-Wave30 合同](../../docs/04-api/09-Wave30-Lineage-Coach-Contract-v0.1.md) 与 [执行协议](../../WORK_EXECUTION_PROTOCOL.md)。

**当前问题**　Wave 28～30 已交付会前准备（`prepare`）、三方核查与反例推演（`audit`）、跨会脉络与有出处练习（`lineage`/`coach`）。Wave 31 需要把核查项转化为可判定的四要素验收用例（未执行态），并在本人逐次授权少量本机文本文件时做受控只读匹配、定位研发影响点。若缺乏严格边界，极易出现：缺前提却硬凑确定预期、把弱线索/假设列冒充依据、把「代码行存在」吹嘘为「生产已调用」、通过 Preload/IPC 越权读取目录/链接/敏感凭据/浮窗重放、把本地代码或绝对路径漏进 Python 后端/日志/检查点，或从 `v4` 回跳时静默退回原型默认 `v3`。

**涉及产品裁决 YES（增量技术限制随 T39-1/2/3/5 明示送审）。** `D09`、`D10` 已定；以下技术限制涉及用户可见行为——可判定率与四要素齐全率分开报告且空集失败、所有用例固定标「未执行」、`W31_LOCAL_FILES_BUILD` 独立默认关闭且仅限主窗聚焦使用、最多 `5` 文件 / 单文件 `<=256 KiB` / 总计 `<=1 MiB` / 白名单 `.ts/.tsx/.js/.py/.java`、14 类必拒矩阵、每文件最多 `3` 处匹配 / 上下各 `<=3` 行 / 单片段 `<=1,200` 字符、代码与路径零进后端、锁屏/休眠/导航/换版自动撤权、无代码权限时仍可出业务检查清单。

| 技术项 | A · 推荐及本稿覆盖范围 | B · 备选和代价 |
|---|---|---|
| T39-1 四要素可判定用例、同目的去重与反例双向定位 | 保持 `clauses.ts`、`compare.ts`、`evaluate.ts`、`scenarios.ts`、`CounterExample.tsx`、`AuditView.tsx`、`snapshot.ts`、`AgendaDraft.ts` **完全只读**。封闭分类 `positive\|boundary\|exception\|pending`，两分判定态 `determinable\|pending_supplement`；仅直接证据（禁 `weakClues`/`assumed`）齐全且无冲突可判 `determinable`，四要素非空且 `executionStatus='not_executed'`；五条基准样例在补齐证据下为 `3` 可判定 / `2` 待补（删条件动态变化）；同目的去重并分开报告可判定率与齐全率；零改 `CounterExample.tsx` 通过 props 回跳同一订单 | 允许把假设列或弱线索算作可判定依据，或修改 `CounterExample.tsx` 写入「测试通过」状态；违背 `D10-A`、Anti-Fake 与只读隔离原则 |
| T39-2 受控桌面只读文件代理、沙箱 Preload 专包与 14 类拒绝矩阵 | 独立编译开关 `W31_LOCAL_FILES_BUILD`（默认 `false`，与 `J4_BUILD_ENABLED` 互斥），沿用 `w28WatchBridge.ts` 模式新增 `agentMaterial.ts` 与 `w31MaterialBridge.ts`，仅在 `createMainWindow` 挂载 `w31MaterialPreload.js`（浮窗/启动窗零桥接），`desktop.build.mjs` 按精确三元组构建并始终清理裸 `agentMaterial.js*`/`w31MaterialBridge.js*`、未开时清理 `w31*` 且静态扫描零 `w31:material-` 泄漏；4 条封闭 IPC（`pick/authorize/match/revoke`，`match` 按文件分组返 `materialRef`/`displayName`，单请求 `<=8,192 B`，渲染层零路径入参），硬配额 `5` 文件 / `256 KiB` / `1 MiB` / 5 后缀，14 类必拒矩阵（含 TOCTOU、符号链接/Junction、UNC/设备名/ADS、点前缀隐藏/带词边界敏感正则、二进制、跨窗重放、`powerMonitor` `lock-screen`/`suspend` 全撤；诚实声明零原生依赖/零子进程下 `DRIVE_FIXED` 与 Win32 `FILE_ATTRIBUTE_HIDDEN` 标为 `RESIDUAL_LIMIT`） | 在普通 `preload.js` 常驻通用读文件 IPC、允许渲染层传任意路径，或为查盘符/隐藏属性违背零子进程/零新依赖红线 |
| T39-3 后端复用共用单锁 Runner 接入 `kind="validation"` 与零代码/零路径守卫 | 代码与路径**绝不进后端**；复用 Wave 29.5 单锁 `AgentTaskRunner` 与 `SelectionDependencyTracker`（接 `main.py` `on_delete`）静态注册 `kind="validation"`（槽上限 `64`、函数内懒导入）。新增 `guards.py` 拦截未知键与路径/代码围栏/命令哨兵；`w31.1` 采用含完整元数据 7 元 `meeting_proj` 的三角色规范摘要，创建期 `422` / 超限 `413` / 复读漂移 `409 AGENT_STALE` 分离；候选 `gap_codes` 限 `^[a-z][a-z0-9_]{1,63}$`；服务端反信任拦截自相矛盾载荷并强制待核槽位进 `human_review_interrupt`（仅 `reselect/keep_pending/cancel`） | 让后端接收代码片段做正则分析或为 Wave 31 新建第二套任务运行器；违反 `D01-A`/`D09-A`/`PROTOCOL.md` 并造成代码外泄与双份配额漏洞 |
| T39-4 `w31.1` 能力契约、编译门禁链与向后兼容矩阵 | 后端 `MC_W31_VALIDATION_BUILD`（`_w31_build_flags`，强制依赖 W28+W29+W30，与 J4 互斥），`spec` 逐级排除 `app.agent.guards`/`app.agent.tasks.validation`/`_w31_build_flags`，`routes_agent.py` 在 `parse_create_payload` 前拦截未启用 `validation` 返 `404`。前端 `__W31_VALIDATION_BUILD__` 与独立子门禁 `__W31_LOCAL_FILES_BUILD__` 强锁 `production`/`j4` 为 `false`。`/capabilities` 返回 `w31.1`（14 字段，**不含**桌面 `local_files` 字段），各上游版本向下兼容 | 把 `local_files` 合并进总开关或后端 `/capabilities`；破坏最小授权原则并导致无桌面文件桥时误报不可用 |
| T39-5 研发影响双层呈现、弱提示降级与 `v4` 全程联动 | 三类检查（`timeout_constant`/`payment_status_query`/`inventory_release`）并列呈现「规则依据」「看到了什么（`displayName` + 行号 + `<=7` 行片段）」「还要验证什么（生产调用入口/异步事务/开关配置）」；命中注释/字符串、同名无关文件或未命中行一律降级为弱提示/未定位，禁称已上线/调用链已核实；`ValidationFlow.tsx` 全程锁定 `v4` 与输入（禁退回 `v3`）；撤权/换版/换会/文件 `stale` 立即 `revoke` 并清派生代码结论，保留无代码业务检查可手动重建 | 在未授权或注释命中时仍展示“已定位实现/已生效”；违反 `CCR-034/W31.md`「代码片段不证明生产调用」原则 |
| T39-6 四批无环交付、44 路径零多写手、32 条验收与一键回退 | 8 卡（`82h`，关键路径 `54h`）分 Batch I–IV；前端公共文件收敛至 Batch IV `M31-INT-001`、桌面壳层收敛至 Batch II `M31-DESK-001`、后端公共文件收敛至 Batch II `M31-BE-001`，实现 **44 条记录 = 44 唯一路径（0 多写手）**；`32` 条可判定验收全 `NOT_EXECUTED`；`M31-QA-001` 三角色分离独立验收；关闭 `W31_*` 开关无损退回 `w30.1`/普通包 | 跨批多写手频繁交接共享文件或单大 PR 交付 8 卡；易引发合并冲突与审查失真 |

## 二、合同与变更清单

| 模块 | 详细附件 | 本波净变更 |
|---|---|---|
| `w31.1` REST / 图 / 守卫 | [VALIDATION_HTTP](CCR-039/VALIDATION_HTTP.md) | 扩展 `w31.1` 能力位（14 字段，不含 `local_files`）、`kind="validation"`、7 元 `meeting_proj` 摘要、`guards.py` 零代码/路径守卫；复用既有 7 个 `/api/v1/agent/*` 端点 |
| 桌面文件代理与用例/影响规则 | [DESKTOP_MATERIAL_AND_CHECKS](CCR-039/DESKTOP_MATERIAL_AND_CHECKS.md) | `W31_LOCAL_FILES_BUILD` 独立 Preload 专包与 4 条封闭 IPC、14 类必拒矩阵、四要素用例与双率分离、三类检查双层呈现与 `v4` 联动 |
| 任务卡与白名单 | [CARDS](CCR-039/CARDS.md) · [FILES](../progress/2026-12-30/wave31-contract/FILES.csv) | 8 张候选卡、**44 条写入记录 = 44 个唯一路径**（25 拟新增 + 19 限域修改，精确 blob 锁定于 `develop@9f3cfae`，0 多写手） |
| 保护基线与壳层拟同步 | [G-DOC](CCR-039/G-DOC.md) | `G1`（31 号 PRD + `AGENTS.md` §6）、`G2`（API 01 & 10 号合同 + README + `07-testing`）、`G3`（桌面文件桥壳层）；本送审 PR 零修改任何保护基线 |
| 验收矩阵与签审 | [ACCEPTANCE](../progress/2026-12-30/wave31-contract/ACCEPTANCE.csv) · [APPROVALS](../progress/2026-12-30/wave31-contract/APPROVALS.csv) | 16 组原 `M31-*-A/B` → `32` 条逐条可判定用例，全部 `NOT_EXECUTED` |
| Schema / 网络 / 权限 | 延续常规 `v8` 与隔离 `v9` | 零表、零迁移、零新增送模、零外连、零执行脚本、零目录扫描、零 MCP 扩权、零 WS 变更、零 J4 读写 |

## 三、核心业务验收路径

1. **五条样例与四要素双率**：证据补齐夹具（旧稿 + 成对确认主会 + `v4` 新稿）得出可判定 `3`（普通 18 分钟未付、秒杀到期确认未付、回调延迟但已付款）、待补 `2`（支付结果未知、存量订单）；删除任一前提计数动态变化。去重合并证据后，筛选合计严格等于总数；可判定率与四要素齐全率分开报告，空集合失败，所有条目固定标「未执行」。
2. **无代码降级与反例双向定位**：拒绝文件授权或未开启 `W31_LOCAL_FILES_BUILD` 时，业务检查与用例清单仍完整可用，不索取仓库根目录。由 `v4` 用例跳回 `CounterExample` 保留同一笔订单与 `v4`，换版或来源撤回后立即关闭旧下钻。
3. **受控本机文件代理与 14 类必拒**：仅主窗聚焦经原生选文件 → 预检剥离路径 → 预览确认 → 严格 UTF-8 只读打开 → 匹配 `timeout_constant`/`payment_status_query`/`inventory_release`（每文件最多 `3` 处、上下各 `<=3` 行、`<=1,200` 字符）。取消、目录、链接/Junction、UNC/设备名、隐藏/敏感文件、二进制、超限、TOCTOU 变更、浮窗/跨窗重放、锁屏/休眠全部拒绝且零执行；注释/同名无关文件仅降级弱提示。
4. **后端零代码与 `v4` 联动**：无论有无桌面授权，Python 后端/日志/检查点均不含任何代码片段、文件名、绝对路径或 `grantId`；注入路径/代码围栏/未知键返回 `422`。`v4` 在 `checks ↔ counter ↔ impact ↔ 材料` 间往返不退回 `v3`；撤权/换版/文件漂移立即清空派生代码结论，保留业务检查可手动重建。

## 四、拒绝放行与回退

任一缺前提用例硬判可判定、写入「测试通过」、弱线索/假设列冒充依据、代码或绝对路径进入后端/日志/检查点、14 类拒绝矩阵漏检、浮窗暴露文件桥、默认构建开启 `W31_*`、注释/同名文件标为有效实现证据、`v4` 静默切回 `v3` 或伪造执行/外发均为零容忍否决项。回退只需保持 `MC_W31_VALIDATION_BUILD=false`、`W31_VALIDATION_BUILD=false`、`W31_LOCAL_FILES_BUILD=false`，清理 `dist-electron/w31*` 与内存文件引用/影响结果，无损退回 `w30.1` 或普通包，零 Schema 与数据回滚成本。
