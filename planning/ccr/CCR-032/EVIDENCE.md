# CCR-032 附件三 · 从受理回执到独立签审

[送审主文](../CCR-032-b3-managed-evaluation-draft.md) · T32-1、5～7A · [原计分细则](../CCR-031/VERDICT.md) · [既有开跑单](../../progress/2026-12-27/b3-real-execution/BATCH.md) · [逐项实测矩阵](../../progress/2026-12-27/b3-real-execution/ACCEPTANCE.csv)

## 1　阶段机和父件

每次动作均先核当前授权及前一步的完整认可回执，再核业务前提。业务父件按下表有序引用 id 与原始 sha256，控制回执另绑授权和阶段批准，不能把新票写回已封父件。同一批次内的状态由控制端产生，角色只能提交本阶段内容。

| 到达状态 | 许可和不可少的交付 | 前件与禁止跳步 |
| --- | --- | --- |
| registered | 获准环境、逐项登记，A05/A06 后方可 A07～A12 | 目录、加工、披露分别核权。独立撤回演练只核证明。没有 S 不给初标 |
| admitted | A13，无答案 S，01-C 只做初筛 | S 无业务父件，须另核登记、保真、闭包和 S 前备用记录。主样、备用互斥 |
| labels_locked | A14，A 和 B 各一次独立锁 | A←S，B←S。已分配选区含显式空集，不能同人兼填，单锁不开放对齐 |
| gold_locked | A15 双锁后 Q 封 L，C 封裁决。A16 形成 G、M，核 02-A 再终核 01-C | L←S,A,B。C←L。G←S,L,C。M←S,G。重建事件归属、有效时序、冲突与未定项 |
| frozen | A16，排班 P 与冻结 F | P←M。F←S,A,B,L,C,G,M,P。另封授权范围、角色、两版清单、工具与依赖、校准字节、种子、四轨预期、规则及上游版本凭证。不能自授运行 |
| approved_run | A17，主审签本批质量与跨会首跑 | 单次票引用 F、原 epoch、新阶段号、允许动作、时窗及停用条件。只销一次，不能开计时 |
| observed | A17，observations 与轨道原始事实封存 | observations←F。以选区及预定轨道为单位逐一记首次结果，含失败、空集和缺失。未锁全账不揭 G 给 Q 对照计分 |
| product_quality_locked | A18，tracks 及 Q 逐行判断、首评和缺口锁 | tracks←F,observations。首评锁引用 M、G、观察、合并核查、判断、轨道及计分版本。质量锁不代表质量通过 |
| timing_collected | 先另签 A19，再按 P 逐槽消费。全表覆盖完成或失配终态 | 同批、同 F、同 epoch、新阶段号、A18 锁、原 P、清场、盲态、有效权限与时间足够。每次一题。禁止凭 A17 发题或看分换排班 |
| answers_locked | A20，Q 全部盲核、完成判定与冲突封账 | answers←F,P。另核全部槽终态、每次尝试的盲判和缺做记录。原始计时留在封闭端，未盲判不能揭时 |
| timing_unblinded | A20，V 独立确认后解封 | timing←F,P,answers。按实际发生顺序、受管时钟、角色、首次合格、失败与回执逐槽复原。解封后隔离计时端先封时间初算，V 自算前不能查看其结果 |
| reviewed | A21，V 复算单与主审裁决各自授权签发 | verdict←F,observations,tracks,answers,timing。另核质量锁、盲核锁、时间初算锁、复算锁、复算差异、原 44 项和风险。主审签定后即禁读 |
| stopped → cleanup_only 或 reviewed → cleanup_only | A22，依 A06，任何提前停止不要求存在 F、A17 或 A21 | 仅核最新有效提交序号、失效清单及核销元数据。cleanup 引用停止或终审的控制回执，不要求重开业务父件 |
| closed 或 cleanup_overdue | A22，D 和 V 双签 | 终止起 24 小时或更短期限。清理不全隔离上报，逾期不得签净。终审和核销回执各自独立 |

任何有效撤回、越权、污染、硬错误、到期、意外断连或失信优先转 stopped，不能为补齐后续状态继续读写。意外终止保留已确认错误、未配和缺证。普通质量指标低于线照实锁定，不能为美化成绩挑选是否记录 04-B。不能继续时按许可停批，A22 始终可达。

## 2　分型、原始账和签署

沿用 [ccr031/1 业务对象](../CCR-031/ACCESS.md) 的 S、A、B、L、C、G、M、P、F 及 observations、tracks、answers、timing、verdict、cleanup。正式批全为 holdout，四轨是证据分类，合成或回归只关联同版独立证明，禁止给合成包改 lane。新增侧记录以 [ccr032/1 控制回执](CONTROL.md) 绑定 stage_no、epoch、batch、run、顺序及原字节。侧件正文只进独立业务帧，控制帧只带引用。统计小数按已冻结 Python 算法以舍入前的十进制字符串保存，整数判定保留分子、分母，不以格式化显示值决定状态。固定字段如下，外加各自父件有序引用。未产生对象以明确缺证状态表示，不伪造空成功。

| 侧记录 | 内部载荷与唯一约束 |
| --- | --- |
| semantic | ballot_ref、event_ref、field、segments、unit、scope、relation、decision_ref。一项语义可含多个有序选段，原标选段内嵌于独立事件，不反向引用自身。双锁后另封原标至批内代号的映射，争议绑定 C 回执。用例四要素分别回读 |
| calibration | target、prompt_ref、rubric_ref、cap_ms、prompt、field_spec、alternatives、judge_ref。每个合格目标恰有一份，题面与正确组合拆区，答题视图不得包含判据 |
| expectation | track、build_ref、group、chain、step、scenario、applicable、expected、source_ref。F 前预封，逐键唯一，实际与应测分开 |
| observation_detail | observation、snapshot_ref、track、state、ordered_rows、locations、totals、exception_code、count_proof。行含栏目、顺序、类别、可见性、直接绑定、位置及失败原因。计数证明每选区一次 |
| quality_mark | observation、row、target、ownership、decision、reason、positions、components。每行核匹配、额外、重复或无法判断，漏检另从 M 扣除已配集合复原 |
| quality_lock | observations_ref、marks_ref、counts_ref、tracks_ref、score_ref、missing_ref、q_receipt。对照首评的原始父件须可重建，不接受手填分子 |
| timing_lock | unblind_ref、answers_ref、timing_ref、events_ref、plan_ref、algorithm_ref、result_ref。A20 揭时后隔离计时端只从锁定的原始事件初算并封存，Q 不回写，V 只取得已封状态与原始输入 |
| review_lock | input_root、algorithm_ref、recomputed_ref、v_receipt。V 自算结果先独立提交，再授权比较两份首算及差异。复算端不得调用首评算法作结论 |
| exposure | slot、pair、arm、actor_ref、session、consume_seq、start_tick、frequency、end_state。首次消费先于暴露，起时或终态缺失保留事故记录，不得再消费 |
| attempt | session、seq、received_tick、response_ref、judge_ref、decision、reject_code。每次提交留原始结构化答项，错后再试不覆盖。单调计数存批内相对值，超出安全整数范围时拒绝。非法、迟到与判错分列 |
| blind_mark | paper_ref、rubric_alias、judgment、reason、proof_refs、q_receipt。每个待判提交一次，密封映射与时长独立。缺卷、冲突、不识别记录在完成锁 |
| finding | track、scenario、step_ref、source_ref、observed、attempts、rejections、violations、missing、reason。每条来自可核原观察或同版独立证据 |
| signoff | scope_ref、parents、decision、risk_refs、audience_ref、valid_until、receipt_ref。核管理域当前签署人、动作、依据、顺序与时间，不能由客户端提交已签布尔值 |
| disposal | stop_ref、scope_ref、due_at、expected、cleared、residual、notice_ref、d_receipt、v_receipt、status。各类别记录数量、差异与处置，分别验两签时间 |

上表为不同收件类型的逻辑字段。受控记录逐项单写，消费、起时、提交、判定和终态均为追加事件，由控制端投影成完整 exposure 与 attempt。可选的后续回执、尚未形成的判定和未发生的终态在各自前序事件中禁止携带，在对应追加事件中必填。关联时序、范围和父件不能由客户端提供。真正授权来自独立保护的管理登记。主审和权利方签发的是审批区记录，工具只核验与关联，不提供自签入口。

## 3　冻结前与执行后的分母

- 备样目标 36 场、12 链、240 个问题、120 正例、120 高相似负例，含备用。仅主样去重后至少 **30 场、10 条独立链、200 个有效问题、100 个正例、100 个有实际干扰的负例**。一组最多一条独立链且至少两场先后合法的会。问题同一生命周期算一次，明确已答后再提须有先后证据。一个独立条款目标只计一次。沿用 [MINIMUM](../../../tools/eval/ccr030-holdout/manifest.py#L11) 冻结前另核高优金标和可判定用例金标各 ≥30。不可用金标冒充实际直引或产品可判定支持量。
- M 含全部应跑选区、目标与唯一主归属，含无事件选区、另列安全重放。P 只取符合 [eligible](../../../tools/eval/ccr030-holdout/manifest.py) 的决定、高优问题、可判定用例及有有效组合或干扰的条款。Python 3.13.14 按匿名组与目标排序，独立 Random(3005)，冻结 [schedule.py](../../../tools/eval/ccr030-holdout/schedule.py) 遍历、破局与向量。先试 10 组各 4 类各 1 项，再按原约束求首个可行解，无解不换种子。
- 40 个不同目标、至少 10 独立组、四类各 10 项。每目标同一时点、同一 S、目的、题面、时限和标准。X/Y 同题不同臂，同组各人臂别固定，每人每臂各 20 次，两臂各先 20 次。80 个唯一槽。V 对每行按原始输入复算，不能只核总数。
- A17 对每个 S 和指定轨道只取一次。逐条核原始状态 ok、missing、timeout、error、no_evidence、undetermined，空集与失败分开。先冻结实际位置和原序，后按时点、对象、范围、生命周期和证据一对一匹配。每目标最多一次正确主归属。多出处绑定须完整且每处支持，错误可达项占名次。不可达不算召回命中，实际显示的错误直引仍进直引分母。弱项只计召回。

| 指标 | 唯一可计分子 / 完整分母 | 门槛及额外证明 |
| --- | --- | --- |
| 03-C 高优精确率 | 唯一正确高优主表项 / 全部主表项，含重复和未配 | ≥90%，另报普通、疑似、已答、错报与漏检 |
| 03-C 高优召回率 | 同一正确数 / 全部审定高优 | ≥80%，高优金标 ≥30 |
| 03-C 条款 Top 3 | 前三个实际可达绑定内有正确项的正例 / 全部正例 | ≥85%，先直引后弱项，不算第 4、隐藏或仅标题 |
| 03-C 直引精确率 | 唯一正确直接绑定 / 全部直接绑定 | ≥99%，实际发生直引的独立任务 ≥30，另报正确覆盖、负例误挂任务和条数 |
| 03-D 用例齐全率 | 前提、操作、可观察预期、有效依据全成立 / 全部标可判定的用例 | 100%，按目的、范围、预期去重的实际可判定用例 ≥30，另报占比、四类缺项和合并前后量 |
| 04-B 配对效率 | 40/40 配齐、80 次限内正确且质量可比，分别按毫秒排序，O、N 为基线、候选第 20 与 21 项之和 | O>0，降幅 1−N/O ≥30% 即 10×N≤7×O。逐臂列分配、实做、正确、错误尝试、未改、漏做、超时、中断、中位数与四分位数 |

整数交叉比较，零分母、实测支持不足、39 对、零基线或质量不可比均不能判通过。有效降幅不足为失败。按原算法每指标各重置 Random(3006)，质量取 M 全部组，耗时取 P 实际组，按匿名号排序后等组概率有放回抽原组数，组内全取并保留整对。10,000 次重算，剔除零分母重采样并列有效次数，以 (n−1)×p 线性插值给 2.5% 与 97.5% 分位。全无效未验，退化、全对或有效次数不足单列不确定性。区间不改变门槛。

## 4　轨道、复算与出口

1. 合成核四模板、B1/B2、受管暂停与临时夹具。回归核同版架构、后端、类型、前端、构建、Wave 23、MCP、端到端，保留首次失败与重跑环境。真实跨会逐链加前会，分别核宽窄主题、唯一修订、跨版本、撤回、含混更正、同刻冲突、局部例外、未选会。安全轨核隔离、日志、外联、入口、切换、拒绝、缓存和退出。四轨分别列应测、实测、独立链、触发、尝试、拒绝、违规、缺证及来源，不能相互补数。
2. 错误确定销案、撤回值复活、跨对象错挂、无依据显式引述、未经确认持久化逐类逐轨核触发，任何硬错误立即失败。J4 只核获准只读观察、实际入口与状态差异。无入口或无尝试时 attempts=0、rejections=0，不得套用 [模拟轨道](../../../tools/eval/ccr030-holdout/tracks.py) 伪造一次拒绝。真实必测触发缺失记未验。受管拒绝和临时库测试分列，不能为补覆盖启动实写、MCP 扩权、真实建版或云端。
3. V 非实现、非首次计分。独立读取 S 到 F、原始首次 O、实际打开记录、合并证据、Q 的原始判断与冲突、四轨来源、受管槽事件、答卷与盲核。独立重建归属、可达顺序、任务双射、样本、分母、分类、时序、数值、区间、风险和否决项，锁定 V 自算结果后才分别和 A18 质量首评及 A20 时间初算比较。禁用首评适配后的汇总或通过标志做复算输入。整数、归属和状态逐项一致，浮点核固定算法舍入前结果，差异不得挑高值。
4. 可靠硬错、越权、泄漏、污染、真实写入、回归失败、复算实质差异或有效指标失败为 FAIL，优先于其他缺口。无可靠失败但缺权、缺证、漏跑、版本漂移、未审、不可比或高风险未解为 NOT_EXECUTED。PASS 限全部前提和证据齐全的范围。A21 还须同候选 G1 19/19、G2 17/17、B3 16/16，含原 8 项与新 8 项，V 与主审分签且无高风险和阻断，才可建议离线试点。核销另验。
5. 汇总仅限受管区获准视图，按受众白名单列范围、版本、状态、样本与缺口、有效分母、质量、耗时、区间、硬错、风险与签审。小组可反查或无受众许可则抑制，原账保留完整分母。开发方只收批准的问题类别和另造反例。默认无导出、无外发。实名、原文、逐题账、业务标识、路径和指纹不外带。终审后只依另批期限留用获准汇总。撤权或污染须使派生意见失效并通知原获准受众，不能因已签而豁免。
