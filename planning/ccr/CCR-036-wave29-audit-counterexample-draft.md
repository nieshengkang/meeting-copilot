# CCR-036　Wave29 三方核查与反例推演技术契约

2026-12-29　·　v0.3 技术送审　·　[OD-063 OPEN](../OPEN_DECISIONS.md)　·　[实施计划](../WAVE_29_PLAN.md)　·　[审批表](../progress/2026-12-29/wave29-contract/APPROVALS.csv)

**决议效力。** 人工 CTO 已确认 [CCR-034 的 D05～D06 全 A](CCR-034-wave28-32-langgraph-draft.md#w29)（`OD-058` CLOSED）。Wave 28 第 I～IV 批隔离实现及 Follow-up 加固已合入 `develop@dba30fe59cca2aa2c0028902cf806cc190b447aa`（`dba30fe`，PR #162～#167），默认构建开关 `W28_AGENT_BUILD=false`、`W28_WATCH_RELAY_BUILD=false` 保持关闭。**v0.3 修订说明**：解决二轮独立复核指出的两处冲突——① **签审顺序冲突**（`M29-QA-001` 依赖 `T36-4/5` 规则定义，故将 `T36-4/5` 规则签审前移至 `Stage 1 / Batch I`，`Stage 3 / DEV-III` 专责授权业务实现）；② **`W29-05-03` 错误码冲突与投影规范**（拆分为换版 `409 AGENT_STALE`、过期 `410 AGENT_EXPIRED`、跨角色/跨库/`weak_clue_count=4` 为 `422 VALIDATION_ERROR`，并在 `AUDIT_HTTP.md §2` 补齐三份规范投影的字段、排序、空值规则与跨端 JSON 样例）。**本文仍为纯文档送审包，未授权启动 Wave 29 编码、修改保护基线、注册新能力位、触达真实用户库或发布；待 Wave 28 补强 PR 合入且人工 CTO 签审后方可开工。**

## 一、需要技术确认的边界

**提出方**　主控按 W4→W1 规划送审。关联 Wave 29 之 `M29-GOV-001` 至 `M29-QA-002` 共 9 张候选卡。权威顺序遵循 [AGENTS](../../AGENTS.md)、[SSOT](../../docs/00-ssot/01-SSOT-Meeting-Copilot-v1.0.md)、[07-Wave28 合同](../../docs/04-api/07-Wave28-Prepare-Contract-v0.1.md) 与 [执行协议](../../WORK_EXECUTION_PROTOCOL.md)。

**当前问题**　Wave 28 仅支持单一已结束 `live` 会议的 `prepare` 准备图（协议 `w28.1`）。Wave 29 需要把「会前旧稿 PRD、一场主会定稿、会后新稿 PRD」三份材料并排比较，并基于受限条件表达式推演 126 格反例。若缺乏严格三角色身份隔离、六维条款拆解、弱线索预算与零脚本 DSL 白名单，极易出现：同文件覆盖误判旧稿、将「并释放库存」外推为「关单成功后立即释放」、把未知支付当作未付关单、或 v3→v4 切换后残留旧推演结论。

**涉及产品裁决 YES（增量限制随 T36-1/4/5 明示送审）。** D05、D06 已定；以下技术限制涉及用户可见行为——同库双文档角色互斥不可互换、弱线索每条 ≤3 且不进入直接旧值、严格列与假设试算列强制分离、DSL 不支持任意脚本或隐式默认等号。

| 技术项 | A · 推荐及本稿覆盖范围 | B · 备选和代价 |
|---|---|---|
| T36-1 三角色身份与版本隔离 | 严格限定同库两份不同 `doc_id`（`old_doc` ≠ `new_doc`）+ 1 场已结束 `live` 主会（`meeting`）；复用 `sources.ts` 预算（6,000 句 / 24 万字符转写 / 400 块文档 / 60 万字符总计）；同文件覆盖或角色冲突直接阻断 | 允许同文档历史版本快照比较；需改动知识库存储与 Schema（新增不可变文档版本表），超出零 Schema 迁移红线 |
| T36-2 `audit` 编排图与人审分流 | 复用 `app.agent.runner` 单任务 `InMemorySaver` 与 30s/120s 时限；新增 `kind="audit"` 与 `verified / insufficient / conflict` 三分支，冲突或歧义进入纯 `interrupt()` 节点（重选材料 / 保留待核 / 取消），恢复时服务端重验来源，禁止采信 UI 结论 | 客户端纯前端状态机处理三方核查，不接入 Python `audit` 图；违背 D01（Python 本地进程编排）且失去服务端复读与统一超时/清退保证 |
| T36-3 `w29.1` 能力与三角色契约 | `/api/v1/agent/capabilities` 演进为向后兼容的 `w29.1`（保留 `prepare`/`watch`/`max_topics`，新增受独立编译位 `W29_AUDIT_BUILD` 控制的 `audit: boolean`）；普通包与仅开 W28 的构建保持 `audit` 不可用，零新增端口或 WS 事件 | 另开 `/api/v1/audit/*` 独立路由前缀；重复鉴权、CORS、代次与清退实现，增加维护面与攻击面 |
| T36-4 条款六维拆分与弱线索预算 | 在 TS Worker 纯函数 `clauses.ts`/`compare.ts` 按 `subject / action / condition / metric / polarity / sequence` 六维拆解事实；单句「并释放」仅证动作存在、不得证「立即释放」；弱线索每条 ≤3 且与直接旧值严格分列 | 在 Python 端使用 LLM 语义对比抽取差异；违反 D02（零新增送模）且引入幻觉与延迟不可控风险 |
| T36-5 受限规则 DSL 与 126 格反例 | `evaluate.ts`/`scenarios.ts` 仅解析受限 AST 白名单（字段/比较符 `lt,lte,eq,gte,gt`/单位 `s,min`/显式计时起点），零 `eval` 与动态脚本；输出强制分列「严格结果 / 假设试算 / 缺失条件」；覆盖 126 格矩阵与秒级边界负例 | 使用通用表达式库（如 `expr-eval` / `Function`）执行文本规则；引入代码执行面与依赖膨胀风险 |
| T36-6 分批验收与一键回退 | 分 Batch I–IV 四批，将 CCR-034 原 18 组验收拆细为 36 条逐条可判定验收项；默认关闭，回退只需关闭 `W29_AUDIT_BUILD` 并清理临时草稿，回到现有单基准评审 | 一次性大 PR 交付全部 9 张卡；评审与定位回归困难，违反小步独审门禁 |

## 二、合同与变更清单

| 模块 | 详细附件 | 本波净变更 |
|---|---|---|
| 三角色 REST / 复读 / 图 | [AUDIT_HTTP](CCR-036/AUDIT_HTTP.md) | 扩展 `w29.1` 能力位与 `kind="audit"` 三角色 `scope`、6 维候选引用、人审分流与换版失效；复用现有 7 个 `/api/v1/agent/*` 端点与鉴权头 |
| 六维条款与受限 DSL | [RULES_DSL](CCR-036/RULES_DSL.md) | 封闭 AST 白名单、零脚本执行、126 格严格/假设/缺项三列语义与秒级边界负例 |
| 任务卡与白名单 | [CARDS](CCR-036/CARDS.md) · [FILES](../progress/2026-12-29/wave29-contract/FILES.csv) | 9 张候选卡、精确允许/禁止路径（含 `AUDIT_HTTP` 涉及全部共享文件单写手交接）与 `develop@dba30fe` 基线 blob 指纹 |
| 保护基线拟同步差异 | [G-DOC](CCR-036/G-DOC.md) | 仅列出拟落文条文，本规划 PR 严禁修改受保护文件 |
| 验收矩阵与签审 | [ACCEPTANCE](../progress/2026-12-29/wave29-contract/ACCEPTANCE.csv) · [APPROVALS](../progress/2026-12-29/wave29-contract/APPROVALS.csv) | 18 组 → 36 条逐条可判定用例；工程夹具与真实资料验收严格分离 |
| Schema / 网络 / 权限 | 延续常规 `v8` 与隔离 `v9` | 零表、零迁移、零新增送模、零持久化、零 MCP 扩权、零 WS 事件变更、零新增 Electron IPC |

## 三、核心业务验收路径

1. **材料选择与身份校验**：用户在同库显式选择 `old_doc`（如 v1）、`meeting`（1 场已结束 `live` 主会）、`new_doc`（如 v3）。任一禁用、跨库、模拟、同 ID 覆盖或超预算均整体阻断，不产生半份报告。
2. **三方核查与人审分支**：TS Worker 拆分六维条款并提交不透明引用给后端 `audit` 图；图复核引用存在与角色合法性后分流。v3 的「15 分钟未付款」未限定对象时标记 `insufficient`（疑似扩大范围 + 缺查单步骤），暂停等待用户选择「重新选材 / 保留待核 / 取消」。
3. **换版原子失效**：用户由 v3 切换至 v4 后，旧下钻、推演、题集、提纲草稿与旧暂停票据立即原子失效，重新读取并显示新材料身份；v4 清除「未限定范围」与「缺查单步骤」两项，存量过渡与未知重试仍保持待核。
4. **反例推演三列分明**：滑杆、订单类型与支付态联动，严格列对 v3 适用范围不外推；仅显式勾选「假设 v3 适用于全部新订单」才在普通未付 15/18/29 分钟出现冲突；已付优先保护、未知不关单、存量过渡另判。

## 四、拒绝放行与回退

任一错引、越权、跨版残留、将假设混作直接证据、将未知支付当作未付关单、脚本执行面、新增送模或默认构建误开均为零容忍否决项。回退只需保持 `W29_AUDIT_BUILD=false`，清退内存草稿与暂停任务，恢复现有单基准评审，零 Schema 与数据回滚成本。
