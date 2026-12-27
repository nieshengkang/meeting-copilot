# B3 · CCR-032 真实受理与真人评测实施计划

2026-12-27 · [OD-054 已批准](OPEN_DECISIONS.md) · [技术主文和七项比较](ccr/CCR-032-b3-managed-evaluation-draft.md) · [任务表](progress/2026-12-27/ccr032-planning/TASKS.csv) · [逐条验收](progress/2026-12-27/ccr032-planning/ACCEPTANCE.csv)

**2026-12-27 人工确认 T32-1～T32-7 全部选 A。** 继 U1～U5 后，批准 A01 技术与文件范围，签发 A02 合成开发、回归和独立审查开工令。W 与 B 不在本次授权内。规划矩阵保留原始快照，工程实得另行归档。

## 1　交付顺序与退出条件

| 工程批次 | 对应契约 | 任务 / 新文件 | E 合成验收 | W 另批验收 | 进入下一批前须证明 |
| --- | --- | --- | --- | --- | --- |
| I 受理与停用 | [控制](ccr/CCR-032/CONTROL.md) | 4 / 16 | 12 | 4 | 不受信输入、旧工具、旧票、异人、越权和故障恢复均不能取得有效业务交付。撤回和清理不等写锁 |
| II 岗位与冻结 | [真人工作台](ccr/CCR-032/PEOPLE.md) | 3 / 14 | 9 | 3 | 两份原标独立，全量对齐可追，七项样本下限和全部校准、P 排班与 F 的父件可复核，缺票无运行权 |
| III 取证与计时 | [双版和盲核](ccr/CCR-032/PEOPLE.md) | 4 / 17 | 12 | 4 | 两版真实渲染资源配合合成输入验证，自动取证与答题分离。时钟、暴露、终态、盲核及冲突可重建 |
| IV 复算与退出 | [签审证据](ccr/CCR-032/EVIDENCE.md) | 3 / 14 | 9 | 3 | 原账独立复算，跨轨不能顶替，演练全流程与提前退出可核，无自签、数据外带或权限残留 |

每批先过对应 E 正反例及适用回归，再由非该批实现者独立查缺陷、修正并复验。最终由非实现方独立复核全部 42 项及上游。未执行不算通过，可靠失败优先，保留首败、修复和复跑记录。无法取得获准的两版离线静态件，批 III 相应 E 项留未验，不改读个人安装库。E 只验证合成路径和隔离产物，不以真人或专机为开发前提。

W 的 14 项均在 A02 通过和 A03、A04 另批后，用实际受管环境、获准人员和**无业务内容**独立验证。所有批次的 W 合并形成 A05 环境意见。演练 A07～A22 只用独立演练登记，不签发相应正式票，不占实际样本量，也不代替 A12 对正式登记和独立撤回组的核查。正式初次目录接触还需 A06、A07、A08。所有真实动作另依[22 项审批单](progress/2026-12-27/b3-real-execution/APPROVALS.csv)。

## 2　拟新增文件白名单

仅新目录 `tools/eval/ccr032-managed/` 下列 61 个文件，包含测试和一份使用说明。每个文件归属唯一任务。主责是未来的工程岗位，不赋予评测角色。CSV 另列 T32、审批和原 8 项的逐任务映射。关联审批列标明直接核验的节点，完整办理顺序与所有前置审批仍依原审批单。工程前置表示接口依赖，批间仍逐批审查。

| 批次与任务 | 拟主责 | 前置 | 输入与交付 | 目录下文件 |
| --- | --- | --- | --- | --- |
| I · 32-01 冻结程序和协议边界 | 工程集成 | 无 | 固定程序和算法清单 → 独立分发包、严格收件和依赖检查 | `bundle.py`、`wire.py`、`algorithms.py`、`test_bundle.py` |
| I · 32-02 核身份与阶段许可 | Windows 工程 | 32-01 | 组织登记与操作系统当前身份 → 逐来源权限交集和单动作交接 | `win_identity.py`、`registry.py`、`channel.py`、`test_registry.py` |
| I · 32-03 原子封存与批准单 | 存储工程 | 32-02 | 原件回执、授权代次和阶段号 → 有序不可覆盖提交、一次性票与恢复账 | `custody.py`、`journal.py`、`stages.py`、`test_custody.py` |
| I · 32-04 控制进程与独立停用 | 安全工程 | 32-03 | 阶段许可和状态变化 → 实时封禁、失效传播与受限退出 | `controller.py`、`watchdog.py`、`stop.py`、`test_stop.py` |
| II · 32-05 角色视图与受控工作台 | 交互工程 | 32-04 | 当前任务投影 → 隔离表单与逐角色操作回执 | `projections.py`、`desk.cjs`、`desk.html`、`desk.css`、`desk.js`、`test_desk.cjs` |
| II · 32-06 受理、双锁与仲裁 | 评测工程 | 32-05 | D 匿名副本、A/B 独立事件 → S、双锁、L、C、G、M | `admission.py`、`discovery.py`、`gold.py`、`test_discovery.py` |
| II · 32-07 校准、排班与 F | 评测统筹 | 32-06 | G、M、受审材料与排班 → P、F、两次放行校验 | `calibration.py`、`roster.py`、`freeze.py`、`test_freeze.py` |
| III · 32-08 离线构建与可见宿主 | 桌面 QA | 32-04 32-05 | 预置的两版资源及五类只读请求 → 单任务隔离浏览器 | `assets.cjs`、`renderer.cjs`、`guard.cjs`、`test_renderer.cjs` |
| III · 32-09 首次取证、来源与合并审计 | 桌面 QA | 32-07 32-08 | 获准单项与预封轨道 → 首次观察 O、实际可达位置和合并计数 | `capture.cjs`、`locate.cjs`、`count.cjs`、`test_capture.cjs` |
| III · 32-10 人工操作与可信计时 | 用户研究工程 | 32-07 32-08 | A19、单题与未消费槽 → 受控启动、提交序列与终态 | `timed.cjs`、`response.js`、`slots.py`、`test_timed.cjs`、`test_slots.py` |
| III · 32-11 结构化判题与盲核 | 独立判题工程 | 32-10 | 密封等价组合与提交 → 中性反馈、匿名答卷、盲核锁与揭时回执 | `rubrics.py`、`adjudicator.py`、`blind.py`、`test_blind.py` |
| IV · 32-12 原账、首评及四轨分计 | 质量工程 | 32-09 | 锁定 O、Q 判断与分轨来源 → 首评、缺证与质量锁 | `mapping.py`、`quality.py`、`track_evidence.py`、`test_quality.py` |
| IV · 32-13 独立复算和审签 | 复核工程 | 32-11 32-12 | 封存原始事件 → A20 隔离时间初算、V 独立复算、差异与主审分签 | `rebuild.py`、`review.py`、`decision.py`、`test_review.py` |
| IV · 32-14 受众、核销与端到端验收 | 安全 QA | 32-04 32-13 | 批准视图、停用清单 → 受限汇总、核销元数据双签、全流程反例 | `audience.py`、`disposal.py`、`test_disposal.py`、`test_pipeline.py`、`test_pipeline.cjs`、`README.md` |

工程按接口先后实现，真实使用严格按审批时序。32-07 先用受控样件验证构建回执，32-08 再接实物核验。32-10 先用隔离测试的 A18 回执验证门禁，32-12 后须换成实际首评路径联验。32-13 由 review.py 编排隔离时间初算和结果对照，rebuild.py 单独从原账复算，比较前封双方结果，分别隔离输入。复算同时依赖两路，32-14 使用完整封存链验证。A19 始终晚于 A18。

**另列四份交付证据**　本轮主控只在 `planning/progress/<实际交付日>/ccr032/` 新增 `README.md`、`RUNS.csv`、`ACCEPTANCE.csv`、`REVIEW.md`，仅存合成命令、数量、版本、状态、风险和独立复核意见。不得提交任何真实登记、签名、实名、映射、设备信息、原件、逐题账或可反推指纹。原规划矩阵不改成执行结果。批准状态只由主控按实际批复在当前主文、计划与 OPEN_DECISIONS.md 登记。

**不在提案内**　任何未列工程文件、原 `tools/eval/ccr030/` 和 `tools/eval/ccr030-holdout/`、backend、frontend、e2e、安装包、更新渠道、产品开关、Schema、产品 API/WS/IPC/MCP、依赖与锁文件、CI、AGENTS.md、docs 和原审批证据。系统配置、介质准备、人员授权、实际运行目录与登记由组织另批管理，工程目录不存身份或真实资料。工具不得自动申请、配置或增权。

## 3　T32-1A 复用清单

限定自 `5214d79` 的 [CCR-031 工具](../tools/eval/ccr030-holdout/README.md) 读取下列 10 个 Python 模块及 1 个 JS 模块。交付前固定每文件与运行时依赖的原始版本、长度、摘要和可达调用图。只从核准的不可修改副本加载，隔离工作目录、用户包、动态路径和环境覆盖。公共入口如下，内部只允许这些入口的已核纯计算依赖和常量。禁改模块全局状态、运行时补丁、执行测试文件或加载任意插件。任一入口不可证明安全、同义或保真时拒绝该路径，按缺口另审。

| 只读模块 | 允许调用或读取 | 特别排除 |
| --- | --- | --- |
| contracts.py | strict_loads、check、fields、code、natural、sha256、digest。逻辑摘要仅供计算对照 | header、packet、decode、split_rows 和任何以 synthetic 标签通行的写法。原始收件由 wire.py 独立校验 |
| snapshot.py、partition.py | validate_snapshot、Locator、primary，在已获准的保真投影上调用 | 不用 partition、verify_snapshot 处理正式受理或作权限证明。来源及分区由新入口独立核 |
| ballots.py、alignment.py | ballot、validate_event、compare、alignment、adjudicate，校验已核语义投影及双锁后关系 | 不用代号相同推导语义相等，不让自动对齐取代 C 的逐项裁决 |
| manifest.py、schedule.py | verify_master、eligible、schedule、validate_plan | 不使用 compile_master、wire、freeze、verify_freeze 签受管 F。多段答案、时点和授权另核 |
| score.py、timing.py | score、timing，仅在新入口校验实际构建、原始观察、顺序和来源后作为首评算术 | 不用旧 adapt 或 _observation 直接接收真实观察。盲核前禁用 timing，缺失不造事件。V 不调用两者生成结论 |
| tracks.py | 只读 BLOCKS、REQUIRED、SETUP 对照词表 | 禁调模拟 tracks 填报实际触发或拒绝。复算不用旧 reconcile 的合成轨假设 |
| reader.cjs | validate、makeReader、workerInput，仅对已核保真快照在隔离宿主调用 | 不用响应里固定的 is_mock 值证明真实性。审核匿名标题与查询关系，启动替身不得扩展五类业务读取 |

旧 cli、authority、lifecycle、forms、host、observe、count-audit、session、judge、reconcile、export、测试及其余未列入口不进受管调用图。既有计数、启动、校准、签审与演练程序仅供工程期静态参照或独立合成回归。应用真实持久化、云服务和安装环境不在验证链路。

## 4　拟执行的验证和回退

以下指令只用于**另批实施后的 E**，具体执行记录见交付归档。使用同版离线隔离工具链，先按[旧工程记录](progress/2026-12-27/ccr031/README.md)准备测试替身、依赖和合成工件。旧套件受其独立测试环境限制，环境变量不得传入受管入口。

```powershell
python -B tools/check-architecture.py
python -B -m unittest discover -s tools/eval/ccr032-managed -p 'test_*.py'
node --test tools/eval/ccr032-managed/test_desk.cjs tools/eval/ccr032-managed/test_renderer.cjs tools/eval/ccr032-managed/test_capture.cjs tools/eval/ccr032-managed/test_timed.cjs tools/eval/ccr032-managed/test_pipeline.cjs
python -B -m unittest discover -s tools/eval/ccr030 -p 'test_*.py'
python -B -m unittest discover -s tools/eval/ccr030-holdout -p 'test_*.py'
node --test tools/eval/ccr030-holdout/test_host.cjs tools/eval/ccr030-holdout/test_observe.cjs tools/eval/ccr030-holdout/test_count.cjs tools/eval/ccr030-holdout/test_session.cjs
```

原 CCR-030 工具 35 项、CCR-031 的 84 项 Python 与 30 项 Node 及对应 39 组工程验收为回归对照。终验按[同版命令清单](progress/2026-12-27/ccr031/RUNS.csv)再核产品后端、前端、构建、Wave 23 冻结、MCP、端到端与临时库。记录命令、环境、退出码、失败和跳过，不能只对比数量。W 与真实 B 均不挂入 CI。工程回滚只撤下新工具，已有受管批停止后保留独立停用与清退能力，禁止恢复旧批或改用合成入口。
