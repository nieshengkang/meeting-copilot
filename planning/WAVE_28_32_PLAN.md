# 小聆 Agent　Wave28～32 开发与验收计划

> **2026-12-28 更新**　Wave28 的技术与分批开发已获批准，I 批已单独复核。以下为原规划时点记录。[当前任务与授权](progress/2026-12-28/wave28/README.md) 优先。

2026-12-28　·　W1 规划 v0.2　·　LangGraph 已选　·　**仅规划，五波均未开工**

[历史裁决页](progress/2026-12-28/wave28-32-planning/DECISIONS.html)　｜　[完整 A/B 取舍](ccr/CCR-034-wave28-32-langgraph-draft.md)　｜　[44 张任务卡](ccr/CCR-034/TASKS.csv)　｜　[88 组验收](ccr/CCR-034/ACCEPTANCE.csv)　｜　[17 场景映射](ccr/CCR-034/TRACE.csv)　｜　[运行与权限](ccr/CCR-034/PROTOCOL.md)

**建议先做一次从选题到散会的完整演示。** 用户带着“普通订单是否也改成 15 分钟”进会，看到答复和原句，散会时只剩未知支付和存量过渡要追。第二波再用同一笔第 18 分钟的订单证实新版 PRD 可能扩大范围。到第五波，用户能把可证规则、验收和未决问题一起交给 Codex，交接始终由本人控制。

## 1　十二项已选 A，Wave28 技术送审

2026-12-28 人工已选 D01～D12 全 A。下面保留首批选择与替代方案。[Wave28 执行计划](WAVE_28_PLAN.md) 和 [CCR-035](ccr/CCR-035-wave28-agent-contract-draft.md) 已细化本波，本轮具体派工以新计划为准。Wave28 已重估为 **194 人时、68 项验收**，其余四波原估不变时合计 **522 人时**。下方原表保留作差异对照，原工期不再作为当前承诺。

| 编号 | 已选 A | 备选 B |
|---|---|---|
| [D01](ccr/CCR-034-wave28-32-langgraph-draft.md#w28) LangGraph 放在哪一端？ | Python 本地进程编排，保留 TS Worker 判断业务事实。 | 在前端 Worker 使用 LangGraph JS，不加 Python 任务路由。 |
| [D02](ccr/CCR-034-wave28-32-langgraph-draft.md#w28) 首期允许模型收到哪些新内容？ | 新增流程只运行本机规则和工具，禁用网络追踪，不新增送模。 | 另设人工预览的可选模型步骤，仅发送选中的最小片段。 |
| [D03](ccr/CCR-034-wave28-32-langgraph-draft.md#w28) 会中怎样跟进，是否用我的声音？ | 主动带入最多 6 项后仅用本会定稿自动更新。默认只用他人发言，本场可单独勾选我的定稿。 | 只在点「核对」时分析所选发言，不持续更新。 |
| [D04](ccr/CCR-034-wave28-32-langgraph-draft.md#w28) 散会前是否强制检查？ | 自愿打开独立核对窗，结束仍走原二次确认。 | 在原结束确认内加入可折叠的未决摘要，不增加第三次确认。 |

OD-057～061 已关闭。OD-062 单列技术确认。开发、合并、启用与发布另批。

## 2　五波初估快照（保留 v0.1 口径）

| 任务与场景 | 用户可验收的结果 | 卡 / 验收组 | 人时 | 参考工作日 | 决策 |
|---|---|---:|---:|---:|---|
| [Wave28　会前选题与会中跟进](ccr/CCR-034/W28.md) | 4 题有原句，2 项待跟进，核对失败仍可正常结束 | 13 / 26 | 138 | 17.0 | [OD-057](ccr/CCR-034-wave28-32-langgraph-draft.md#w28) |
| [Wave29　三方核查与反例推演](ccr/CCR-034/W29.md) | 换 v4 不残留 v3，假设与原话分开，126 格可逐行复核 | 9 / 18 | 104 | 13.7 | [OD-058](ccr/CCR-034-wave28-32-langgraph-draft.md#w29) |
| [Wave30　跨会决策与业务复习](ccr/CCR-034/W30.md) | 撤回后旧提议不复活，练习无唯一解不判错 | 7 / 14 | 73 | 10.5 | [OD-059](ccr/CCR-034-wave28-32-langgraph-draft.md#w30) |
| [Wave31　研发影响与测试设计](ccr/CCR-034/W31.md) | 每条确定用例都有四要素，未给代码也能做业务核查 | 8 / 16 | 82 | 9.7 | [OD-060](ccr/CCR-034-wave28-32-langgraph-draft.md#w31) |
| [Wave32　只读 MCP 协作与 Codex 交接](ccr/CCR-034/W32.md) | 编辑、撤权和复制均可复验，拒绝时零写入，默认 MCP 仍八工具 | 7 / 14 | 69 | 8.2 | [OD-061](ccr/CCR-034-wave28-32-langgraph-draft.md#w32) |
| **合计** | **14 个业务画面，3 个深色变体** | **44 / 88** | **466** | **59** | **12 项** |

**排期假设。** 按全部 A 的初估，466 人时约 77.7 人日，每人每日 6 小时有效投入。按前端、后端兼桌面与构建、主控兼集成、质量四条通道各一次只做一张卡，按表顺序排程，五波串行约 59 个工作日（约 12 周）。预留 20% 修正余量后约 71 个工作日。独审须与被审实现分人。以上未含等待审批、外部依赖、真实留出评测、合并与发布。属于容量估计，非日期承诺。[逐卡排程](ccr/CCR-034/SCHEDULE.csv) 按波内相对工时列出，前置在上一波时需额外核验已通过和授权。

**以下首批为原估对照，实际派工见 [Wave28 新版分批表](WAVE_28_PLAN.md)。**

| 顺序 | 范围 | 复核产物 | 继续条件 |
|---|---|---|---|
| ① 6 人时 | 28.1 | 基线、选项、候选依赖和范围差异 | 补齐产品及技术授权、受控文档审批、独立开发许可 |
| ② 20 人时 | 28.2 与 28.3 并行 | 四题合成夹具与最小任务图，两套 Python 运行记录 | 无额外出站，取消、拒绝、过期均可复演 |
| ③ 8 人时 | 28.4 | 默认包和隔离候选包对照 | 冻结包可恢复、重启拒绝旧引用，旧路径不依赖框架 |
| ④ 40 人时 | 通过上一步且获批后 28.5、28.6 与 28.7 两线推进 | 后端生命周期与只读复核、旧界面关闭态与客户端 | 迟到结果、越权引用、撤销均失败关闭 |

前三步合计 34 人时，是第一次技术取舍点。四步合计 74 人时，依赖排程约 9 个有效工作日。后续 28.8～13 再完成界面和独审。若技术试验不过，保留报告和设计，暂停依赖该宿主的卡，重新审 D01。Wave29～32 是估算和验收基线，按 [工作协议](../WORK_EXECUTION_PROTOCOL.md) 在各波 W4 再滚动校准。

## 3　UI 怎样落回现有产品

[Wave23 视觉基线](../design-system/meeting-copilot/ling-wave23/index.html) → [本次 Agent 交互版](../design-system/meeting-copilot/ling-agent/index.html) · [原型复核](progress/2026-12-28/ling-agent-design/REVIEW.md) · [现行 UI 规范](../docs/02-architecture/03-企业级UI设计规范-v1.2.md)

保留小聆原侧栏、三栏工作台、右侧上下文、标疑、会议控制、明暗主题和证据弹窗。会前准备从现有候会区进入，散会核对是可退出的独立窗口。会后以现有评审工作区承接材料选择，横向标签切换核查、推演、脉络、用例、影响和交接。业务复习从标疑进入。每次返回保留当前有效选区与焦点。

| 原型定位 | 波次 | 本次需要额外验收 |
|---|---:|---|
| [选好本场要追的问题](../design-system/meeting-copilot/ling-agent/prototype/index.html?scene=prepare) · [图](../design-system/meeting-copilot/ling-agent/screens/prepare.png) | 28 | 0 选也能开会，超限不带入 |
| [会中跟进答复](../design-system/meeting-copilot/ling-agent/prototype/index.html?scene=watch) · [图](../design-system/meeting-copilot/ling-agent/screens/watch.png) | 28 | 未选我的定稿不补全数字，重连标覆盖缺口 |
| [散会前核对](../design-system/meeting-copilot/ling-agent/prototype/index.html?scene=wrap) · [图](../design-system/meeting-copilot/ling-agent/screens/wrap.png) | 28 | 离开核对不会停录或丢草稿，结束仅一次确认 |
| [核查新版 PRD](../design-system/meeting-copilot/ling-agent/prototype/index.html?scene=audit) · [图](../design-system/meeting-copilot/ling-agent/screens/audit.png) | 29 | 范围未明标疑，库存动作和立即释放分开 |
| [查看会议依据](../design-system/meeting-copilot/ling-agent/prototype/index.html?scene=evidence) · [图](../design-system/meeting-copilot/ling-agent/screens/evidence.png) | 29 | 原问与答复同时可追溯，错配时不引用 |
| [选择核对材料](../design-system/meeting-copilot/ling-agent/prototype/index.html?scene=materials) · [图](../design-system/meeting-copilot/ling-agent/screens/materials.png) | 29 | 同库不同身份，两版均可复读 |
| [复核调整后的草稿](../design-system/meeting-copilot/ling-agent/prototype/index.html?scene=recheck) · [图](../design-system/meeting-copilot/ling-agent/screens/recheck.png) | 29 | v4 全程有效，旧画面和复制许可清空 |
| [推演反例](../design-system/meeting-copilot/ling-agent/prototype/index.html?scene=counter) · [图](../design-system/meeting-copilot/ling-agent/screens/counter.png) | 29 | 严格结果与假设分列，18 分钟普通单差异可复算 |
| [支付结果未知](../design-system/meeting-copilot/ling-agent/prototype/index.html?scene=unknown) · [图](../design-system/meeting-copilot/ling-agent/screens/unknown.png) | 29 | 未知不能当未付，存量已付单独判断 |
| [跨会决策脉络](../design-system/meeting-copilot/ling-agent/prototype/index.html?scene=history-line) · [图](../design-system/meeting-copilot/ling-agent/screens/history-line.png) | 30 | 先撤回再筛选，未选会不读正文 |
| [验收用例](../design-system/meeting-copilot/ling-agent/prototype/index.html?scene=checks) · [图](../design-system/meeting-copilot/ling-agent/screens/checks.png) | 31 | 三条有据、两条待补是夹具，删证据应变化 |
| [研发影响分析](../design-system/meeting-copilot/ling-agent/prototype/index.html?scene=impact) · [图](../design-system/meeting-copilot/ling-agent/screens/impact.png) | 31 | 拒绝授权不读代码，文件只读且可撤回 |
| [给 Codex 的交接草稿](../design-system/meeting-copilot/ling-agent/prototype/index.html?scene=handoff) · [图](../design-system/meeting-copilot/ling-agent/screens/handoff.png) | 32 | 预览文本与写入逐字相等，不发送 |
| [跟小聆学业务](../design-system/meeting-copilot/ling-agent/prototype/index.html?scene=coach) · [图](../design-system/meeting-copilot/ling-agent/screens/coach.png) | 30 | 无唯一解不评分，不留成绩 |
| [深色 · 会中追踪](../design-system/meeting-copilot/ling-agent/prototype/index.html?scene=watch-dark) · [图](../design-system/meeting-copilot/ling-agent/screens/watch-dark.png) | 28 | 深色正文、状态对比和焦点 |
| [深色 · PRD 核查](../design-system/meeting-copilot/ling-agent/prototype/index.html?scene=audit-dark) · [图](../design-system/meeting-copilot/ling-agent/screens/audit-dark.png) | 29 | 深色引用、长文滚动及返回 |
| [深色 · 反例推演](../design-system/meeting-copilot/ling-agent/prototype/index.html?scene=counter-dark) · [图](../design-system/meeting-copilot/ling-agent/screens/counter-dark.png) | 29 | 键盘边界、状态文字与颜色同时可见 |

**与原型有意区分的提案。** 原型各页可独立跳回 v3，实际流程应保持用户刚选的 v4。原型用未限定的 v3 做全量演算，正式版先展示缺项。已付保护与适用时限分开，具体差异在 [126 格对照](ccr/CCR-034/COUNTERFACTUALS.csv) 及 [Wave29 说明](ccr/CCR-034/W29.md)。此外补齐无资料、加载、拒绝、失效、超时、重连、撤回与无权限状态。设计目录是工作区本地资产，跨机评审须附原型包并核对 [指纹](progress/2026-12-28/wave28-32-planning/DESIGN_SHA256.csv)。

## 4　开工前仍须解决的事项

| 状态 | 影响与建议 |
|---|---|
| 基线待核 | [WORK_STATE](../WORK_STATE.md) v108 记录 J4 合入点 70c9843，本次工作树 719b2b6，读取时本地 develop 为 e41b8a3。开工前指定目标 SHA，重核保护文件、实际评审入口、默认包能力与 CI，不能沿用聊天中的版本号 |
| 产品与契约待审 | [OD-057～061](OPEN_DECISIONS.md) 均已选 A。按 [CCR-035](ccr/CCR-035-wave28-agent-contract-draft.md) 另签技术附件、G-DOC 和本波文件权限。候选 ID 未写入正式 Issue 台账 |
| 会中与记忆隔离 | 保留 M23-QA-003 和 Wave23 T5 既有阻断，不能借跟进启用问本会或接着问。常规 v8 与隔离 v9 权限不变，不恢复 J4 新建版。不同候选包先核对能力再验收 |
| 依赖与材料 | LangGraph 版本、离线构建与包预算须实测。旧稿若已被覆盖，先阻断三方比较。若确需保留历史版本或存储议题，另立裁决，不能隐式建表 |
| 质量与交付 | [B3](ccr/CCR-030/B3.md) 真实验收保持未验。真实资料、人员、设备、受管运行、S14、合入、开启默认能力与发布分开审批。现有音频、云端、MCP 与网络策略保持原范围 |

## 5　使用任务包

- 每波文档含业务剧本、按角色的候选文件、依赖、两组必测验收、留证和回退。每卡从 [场景表](ccr/CCR-034/TRACE.csv) 追到 [执行表](ccr/CCR-034/ACCEPTANCE.csv)，再在批准的执行副本补 PR、结果及复核人。
- 统一验收见 [协议 T5、T6](ccr/CCR-034/PROTOCOL.md)。关键错引、越权、旧结果污染、外发、重复副作用、原实时链路回归均须为零。任一必测未执行保持未验，禁止用原型演示替代。
- [本次规划复核](progress/2026-12-28/wave28-32-planning/REVIEW.md) 只记录规划数据和裁决单的检查结果。
