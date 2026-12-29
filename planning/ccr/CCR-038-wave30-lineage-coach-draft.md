# CCR-038　Wave30 跨会决策与业务复习技术契约

2026-12-30　·　v0.2 技术送审（Round 1 整改版）　·　[OD-065 OPEN](../OPEN_DECISIONS.md)　·　[实施计划](../WAVE_30_PLAN.md)　·　[审批表](../progress/2026-12-30/wave30-contract/APPROVALS.csv)　·　[复审记录](../progress/2026-12-30/wave30-contract/REVIEW.md)

**决议效力。** 人工 CTO 已确认 [CCR-034 的 D07～D08 全 A](CCR-034-wave28-32-langgraph-draft.md#w30)（`OD-059` CLOSED），并在 Wave 29.5 W3 PR #179 合入 `develop@15ec411a2ea10ab25c27d9f47e66eed1cf6e2c15`（`15ec411`）后签审 **Stage 5 `W30`**（批准 Wave 30 规划复用 Wave 29.5 共用单锁 `AgentTaskRunner` 与 `AssembledAgentRegistry`，同时**保持 `CCR-034/W30.md` 中 `M30-GOV-001` 既有硬依赖 `M29-QA-002` 不改**）。**27 号增量裁决**（J4 受控预览期暂停新增确认/修订/撤回写库，旧会只读）继续生效。**本文为纯文档送审包，未授权启动 Wave 30 编码、修改保护基线、注册 `kind="lineage"`、开启默认开关、读取真实用户库或发布。**

## 一、需要技术确认的边界

**提出方**　主控按 W4→W1 规划送审。关联 Wave 30 之 `M30-GOV-001` 至 `M30-QA-001` 共 7 张候选卡。权威顺序遵循 [AGENTS](../../AGENTS.md)、[SSOT](../../docs/00-ssot/01-SSOT-Meeting-Copilot-v1.0.md)、[27 号裁决](../../docs/01-prd/27-会后评审质量与内测保护增量裁决-v1.0.md)、[28 号裁决](../../docs/01-prd/28-Wave28-32小聆Agent方案增量裁决-v1.0.md)、[07-Wave28 合同](../../docs/04-api/07-Wave28-Prepare-Contract-v0.1.md)、[08-Wave29 合同](../../docs/04-api/08-Wave29-Audit-Counterexample-Contract-v0.1.md) 与 [执行协议](../../WORK_EXECUTION_PROTOCOL.md)。

**当前问题**　Wave 28/29/29.5 已完成单场历史会准备（`prepare`）、三方核查与反例推演（`audit`）及统一单锁 Runner 装配（`w29.1`）。Wave 30 需要把「一场主会 + 显式勾选项前序会议」的提议、撤回、限定与未决问题在内存中重建成时间线，并基于用户已标疑片段做有出处练习。若缺乏严格选区隔离、全选区先算后筛、标疑三方交集与无依据不判分边界，极易出现：未选前会正文被偷读、关键词筛掉“撤回”后复活旧提议、同名异对象数值串用、孤儿标疑越权扩查全库、把无唯一依据的反例误判对错，或向 J4 写入未批准的长期确认/画像。

**涉及产品裁决 YES（增量技术限制随 T38-1/4/5 明示送审）。** `D07`、`D08` 已定；以下技术限制涉及用户可见行为——显式选会 `1..8` 场且 `prior` 早于 `current`、`prior` 非空时 `topic` 必填 `1..60` 字、同名会议/同名异对象须显式区分且歧义保留待核、孤儿标疑零扩查、合并段多原句须用户核对点选、三类无唯一依据反例只读不判分、J4 读写恒为 `0`。

| 技术项 | A · 推荐及本稿覆盖范围 | B · 备选和代价 |
|---|---|---|
| T38-1 显式选区、全选区先算后筛与同名异对象隔离 | 复用 `frontend/src/review/sources.ts` 预算（合计 `1..8` 场已结束 `live` 非模拟会、`<=6,000` 句、`<=240,000` UTF-16 字符；只选主会时前序会读取 `0` 次）。保持 `decisions.ts` 只读，用零填充 `rowIndex` 编码 `Speech.id` 并预扫描同组 `>=2` 条 `detached` 修饰句标注 `ambiguous`，在全选区完成完整提议/撤回/更正/同刻冲突判定后再按归一化 `topic` 投影；`6×2` 顺序与宽窄词结果不变；同名异对象联合 `(subject_key, scope_qualifier)` 隔离防串值 | 先按关键词过滤发言再运行生命周期判定；会导致“撤回”句不含关键词时被丢弃、旧提议错误复活，违反 `D07-A` |
| T38-2 复用共用单锁 Runner 接入 `kind="lineage"` 与失效传播 | 通过 `main.py` `assemble_agent_registry` 静态注册 `kind="lineage"`，复用 Wave 29.5 单锁 `AgentTaskRunner`（进程最多 2 活跃图、30s/120s 时限、16 次转移上限、C4 静默清退、无正文检查点）。新增 `backend/app/agent/dependencies.py` 内存 `SelectionDependencyTracker`（接 `main.py` `on_delete` 与复读检测），区分「高代创建取消同会话旧任务」与「来源变更使依赖引用失效（跨会话 2 槽与 tracker 内无关引用键隔离，前端派生入口联动失效）」 | 为 Wave 30 另建第二套任务运行器与配额表；违背 `Stage 5 W30` 决议并导致双份配额/清退漏洞 |
| T38-3 `w30.1` 能力契约、双门禁与向后兼容矩阵 | 新增独立编译位 `MC_W30_LINEAGE_BUILD` / `__W30_LINEAGE_BUILD__`（默认 `false`，且强制依赖 `W28_AGENT_BUILD` 与 `W29_AUDIT_BUILD` 均开启，与 J4 `memoryBuild` 互斥）。开启后 `/capabilities` 向后兼容返回 `w30.1`（新增 `lineage: true`、`coach: true`、`lineage_max_meetings: 8`、`lineage_max_slots: 64`）；`prepare` 兼容 `w28.1\|w29.1\|w30.1`，`audit` 兼容 `w29.1\|w30.1`；`coach` 为纯前端本地计算，不新增后端 `kind` 或路由，复用既有 7 个 `/api/v1/agent/*` 端点 | 另开 `/api/v1/lineage/*` 独立路由前缀或让 `coach` 常驻后端图；扩大攻击面与鉴权/清退维护成本，违反 `PROTOCOL.md`「不强上图」原则 |
| T38-4 标疑只读三方交集定位 | `bookmarkAdapter.ts` 仅只读读取 `localStorage['mc.meeting.bookmarkedSegments']`，结合已选会议的 `getMeetingSegments` 与 `getMeetingUtterances` 求交集 `SelectedMeetings ∩ BookmarkedSegments ∩ FinalUtterances`。孤儿书签零扩查未选会；空 `utterance_ids` 显式标记跳过；合并段多原句显式列出供用户核对选择；零写回 `localStorage` | 自动按书签 ID 反查全库历史会议补全来源；违反 `D07-A` 显式选会与隐私最小读取边界 |
| T38-5 受限模板业务练习、同源反馈与零画像/J4 隔离 | `quiz.ts` 仅基于 `state === 'current'` 且无 `caution` 的直接核证原句按受限模板（支付回调 / 库存锁定 / 适用范围）生成题目，解释与答案同源引用并支持回跳原句。无来源、多可接受答案、来源已撤回三类反例仅只读展示依据与缺口，不判对错不计分。换题、退出、清标疑、换主题即清内存，零 `localStorage`、零 SQLite、零 J4 读写 | 接入 LLM 动态生成练习题并保存历史得分/掌握度画像；违反 `D02-A`（零新增送模）、`D08-A`（不留长期评分）与 27 号裁决 |
| T38-6 四批无环交付、28 条可判定验收与一键回退 | 7 卡（73 人时）分 Batch I–IV；`T38-1/4/5/6` 规则定义前移至 `Stage 1` 消除跨批签审环；`Stage 2` 签 `G1/G2` + `T38-2/3` + `APP-W30` + `DEV-II`；`Stage 3` 签 `DEV-III`；`Stage 4` 签 `DEV-IV` 且 `M30-QA-001` 独立于全部实现者验收。关闭 `MC_W30_LINEAGE_BUILD` 即无损退回 `w29.1` / 普通包 | 一次性大 PR 交付全部 7 卡；审查与缺陷定位成本高，违反小步独审门禁 |

## 二、合同与变更清单

| 模块 | 详细附件 | 本波净变更 |
|---|---|---|
| 跨会 REST / 图 / 依赖失效 | [LINEAGE_HTTP](CCR-038/LINEAGE_HTTP.md) | 扩展 `w30.1` 能力位、`kind="lineage"` 选区与不透明引用、`SelectionDependencyTracker` 失效传播；复用既有 7 个 `/api/v1/agent/*` 端点、鉴权头与错误壳 |
| 全选区重建、标疑交集与练习规则 | [COACH_RULES](CCR-038/COACH_RULES.md) | 先算后筛、`6×2` 不变性、同名异对象隔离、标疑三方交集边界、三类无唯一依据反例只读规则、27 号 J4 零读写 |
| 任务卡与白名单 | [CARDS](CCR-038/CARDS.md) · [FILES](../progress/2026-12-30/wave30-contract/FILES.csv) | 7 张候选卡、37 条写入记录（36 个唯一路径，其中 `frontend/src/agent/registry.ts` 串行写手交接 2 次，14 个唯一限域修改共享文件，精确 blob 锁定于 `develop@15ec411`） |
| 保护基线拟同步差异 | [G-DOC](CCR-038/G-DOC.md) | 仅列拟落文条文，本送审 PR 严禁修改任何受保护基线文档 |
| 验收矩阵与签审 | [ACCEPTANCE](../progress/2026-12-30/wave30-contract/ACCEPTANCE.csv) · [APPROVALS](../progress/2026-12-30/wave30-contract/APPROVALS.csv) | 14 组原 `M30-*-A/B` → 28 条逐条可判定用例；全部保持 `NOT_EXECUTED` |
| Schema / 网络 / 权限 | 延续常规 `v8` 与隔离 `v9` | 零表、零迁移、零新增送模、零持久化、零学习画像、零 J4 读写、零 MCP 扩权、零 WS 事件变更、零新增 Electron IPC |

## 三、核心业务验收路径

1. **显式选区与零越界读取**：只选 12 月 28 日主会时，12 月 21 日/22 日前序会正文读取次数严格为 `0`；补选两场并填入主题后才读取三场记录。同名、未来、未结束、模拟、重复或第 9 场均整体阻断，不扩大到全库。
2. **全选区先算后筛与失效传播**：依次载入 21 日“全量 15 分钟”提议、22 日撤回、28 日“本次秒杀 15 分钟”限定，再把主题关键词缩窄（不含“撤回”），结果仍只限本次秒杀、旧提议不复活。`6` 种选择顺序 × `2` 档宽窄关键词得出同一有效状态。已选前会变更或删除时，对应任务复读/失效（跨会话活跃任务与 tracker 内无关引用键不变，前端派生入口联动失效）。
3. **标疑三方交集与有出处练习**：仅在已选会议与已标疑语义段、定稿句三者交集内生成复习入口；孤儿书签零扩查，空 `utterance_ids` 跳过，合并段多原句供核对选择。支付回调、库存锁定、适用范围三例在具备唯一直接依据时可评分并一键回跳原句；无来源、多解、已撤回三类反例只读不判错；退出/清标疑/换主题后清空状态，零画像与 `localStorage` 新增字段。
4. **27 号裁决与 J4 隔离**：伪造未来时间、未选会 ID、跨任务续跑或要求在 J4 暂停期间新建决定版本，全部拒绝；J4 决策库读写调用恒为 `0`。

## 四、拒绝放行与回退

任一偷读未选会议正文、撤回旧值复活、同名异对象串值、孤儿标疑扩查全库、无唯一依据反例判错、长期画像/成绩持久化、J4 读写非零、新增送模或默认构建误开均为零容忍否决项。回退只需保持 `MC_W30_LINEAGE_BUILD=false`，清退内存时间线、依赖索引与练习状态，无损退回 `w29.1`（或默认关闭普通包），零 Schema 与数据回滚成本。
