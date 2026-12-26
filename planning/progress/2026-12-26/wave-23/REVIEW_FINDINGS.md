# Wave 23 第一批代码审查 · 修改后复审

**2026-12-26　Blocking 3 项 · High 5 项 · Medium 4 项。** 当前候选不能合并。最先处理未告知的备用调用、换会后选文串用、条件不完整的引用。12 项均有离线反例。下文分别标明观察位置和仍需验证的边界。

- **对象**　`feat/wave23-agent-trust-core` 未提交工作树，基线 `develop@b35d638bb39d6b5257d3319b2ac7a5750c1d4668`。包含尚未跟踪的新源码和测试。无候选提交号，[附录](REVIEW_PROBES.md)提供 45 个实现、测试与评测文件的指纹及复现命令。
- **依据**　[25 号产品裁决](../../../../docs/01-prd/25-Wave23-会中回答与纪要引用增量裁决-v1.0.md)、[CCR-026 批复 L5](../../../../planning/ccr/CCR-026-wave23-agent-trust-draft.md#L5)、[验收计划 L113](../../../../planning/WAVE_23_PLAN.md#L113)。范围为 T1～T4、T6～T8。特别追踪了首次显示、终稿、重连、发送目标、纪要复用和错误日志。既有链路影响新验收时一并列出。
- **边界**　我参与过上一轮实现，本轮从契约重新推导样例，独立于[开发验收记录](ACCEPTANCE_REPORT.md)复核。未取得另一位评审人签字。本轮只新增本报告与复现附录，未调整实现、测试、契约、台账或开关。T5 未实施，S14 **NOT_EXECUTED**。未接触真实会议、生产库、声卡、Electron 真机界面、云端服务或真实密钥。

## Blocking

### B01　备用模型在告知范围以外收到内容

**T4、T8 · S08 · FE-001 / BE-003 / INT-001**　[PrivacyConsentModal.tsx L381](../../../../frontend/src/components/meeting/PrivacyConsentModal.tsx#L381)、[service.py L748](../../../../backend/app/domain/explain/service.py#L748)、[ExplainCardStream.tsx L711](../../../../frontend/src/components/meeting/ExplainCardStream.tsx#L711)、[Wave 21 空答契约 L6](../../../../backend/tests/test_wave21_be001_empty_response_isolation.py#L6)。

- 三处共用说明限定“仅解释或重新生成超时重试时”。旧回退逻辑区分了超时错误文案，判断能否切换时仅检查备用档案。固定主备后，主模型 401、空流、因串区被拒、超时这四种结果均触发备用。备用替身每次都收到当前段、说话人、标题、知识库证据四项标记。成功卡片还统一显示“主模型超时”。若主备分属本地和云端，接收方会超出用户预期。
- **修复与复验**　按下文 R1 统一允许原因、三处告知和成功提示。默认拒绝未知错误。矩阵逐项断言接收方、调用次数和字段，含无备用、同档案、鉴权、空答、半途断流、格式拒绝、超时。获准重试最多一次并清掉旧尝试，追问不得启用备用。以上只证明调用了替身，未发生真实外发。

### B02　空闲重连换到另一场历史会议，旧选文可随新问题提交

**T4、T3 · S05、S07 · FE-002**　[会议定位 L557](../../../../backend/app/domain/realtime/service.py#L557)、[状态切换 L1666](../../../../frontend/src/stores/meetingStore.ts#L1666)、[最近历史 L2563](../../../../frontend/src/stores/meetingStore.ts#L2563)、[补拉 L2635](../../../../frontend/src/stores/meetingStore.ts#L2635)、[组装请求 L3249](../../../../frontend/src/stores/meetingStore.ts#L3249)、[提交入口 L1044](../../../../frontend/src/pages/MeetingPage.tsx#L1044)。

- 已结束的 A 有划词草稿。断线后收到 `idle / meeting_id=null`，最近历史变成 B。两个状态均空闲，状态事件尚无新 ID，草稿清理和代际更新未触发。后续发现 B 时直接改会议 ID。实测用户改问题并**手动提交**，API 替身收到 B 的请求和 A 的 `selected_text`。同会 A→A 作为保留草稿的对照。另一次让分段请求失败，store 内标题和 ID 已是 B，QA 仍属 A。未据此断言界面已绘制旧 QA。
- **修复与复验**　在最终解析出目标会议时再校验归属。跨会先使旧代际、草稿、预览、进行中的请求失效。三个列表和会议头原子切换或先清空后补拉。草稿带会议和代际，发送前复核。覆盖 A→A、A→B、补拉失败、重试、旧请求晚到、取消选择。跨会时不得向 B 发送 A 的任何字段，失败状态不得混合两会记录。

### B03　引用可丢失适用条件，甚至拿上海的期限回答北京的问题

**T2、T3 · S02～S04 · BE-002 / BE-003**　[分句 L1219](../../../../backend/app/domain/explain/evidence.py#L1219)、[表格 L1247](../../../../backend/app/domain/explain/evidence.py#L1247)、[逐行提取 L1290](../../../../backend/app/domain/explain/evidence.py#L1290)、[章节 L1380](../../../../backend/app/domain/explain/evidence.py#L1380)、[认定引用 L1533](../../../../backend/app/domain/explain/evidence.py#L1533)、[增量与终稿 L135](../../../../backend/app/domain/explain/asker.py#L135)。

- 逐字符输入回答“普通会员退款期限7天[#1]。”。证据窗口实际包含“但仅限首单”、前置撤回说明或“已废止条款”章节时，无条件结论仍获 `verified_indices=(1,)`。同类表格含普通会员上海 7 天、北京 30 天，问北京时 7 天也通过。把表格改成已废止 7 天和生效 30 天亦可复现。回答函数的增量拼接和终稿均保留 7 天。
- 分句和逐行提取会拆散例外与主句。通用表格把首列和每个值列各自组合，丢掉地区、状态等共同约束。章节只供标签匹配。
- **修复与复验**　正文事实携带章节和相邻作用域，撤回、例外及前置条件必须与主张同检。表格按完整行和列名核验，重复主体须同时判定地区、状态等维度。不能唯一定位时只允许可定位的完整原句或待核对。对每例增加条件齐备的正例和剥离条件的反例，检查所有前缀、终稿、存储及重连。错值不得显示或获证，据此生成的纪要也不得标来源。

## High

### H01　相同的错误历史结论在“业务逻辑”区仍可逐字出现

**T3 · S04 · BE-003**　[串区识别 L71](../../../../backend/app/domain/explain/explainer.py#L71)、[增量发送 L489](../../../../backend/app/domain/explain/explainer.py#L489)、[分区处理 L670](../../../../backend/app/domain/explain/explainer.py#L670)。

- 唯一证据是 7 天。让模型在 logic 输出“按旧版 PRD，普通会员退款期限30天[#1]。”，在 relation 重复错误结论。后者被替换，前者的增量拼接和最终区块完整保留错误内容。改成“根据PRD规定”会触发 `mixed_sections`。现有正则只识别部分引导词，其他区块直通。
- **修复与复验**　将引用标记限定在历史区。对非历史区疑似出处、版本引导与编号在发布前按单元判定，明显串区时阻断。不能只在终稿删号或再补几句关键词。普通发言保留真流式，用分包屏障同时验证正常首段提前可见和错误结论在任一前缀均不可见。覆盖 talk、logic、questions 及旧格式。

### H02　四套纪要模板能保留显式虚构出处

**T6 · S09 · BE-005**　[出处识别 L24](../../../../backend/app/domain/v1enh/summary_evidence.py#L24)、[跳过条件 L229](../../../../backend/app/domain/v1enh/summary_evidence.py#L229)、[来源核验 L254](../../../../backend/app/domain/v1enh/summary_evidence.py#L254)、[生成路径 L1038](../../../../backend/app/domain/v1enh/summary.py#L1038)。

- 零证据，每套模板按合法章节在第二节插入带虚构文档名、章节号的陈述。“出处：虚构PRD.md 第9节”四次都被拦截。“出处为《虚构PRD.md》第9节”“来源 《虚构PRD.md》§9”“详见《虚构PRD.md》第9章”三种形式在四套模板中 **12/12** 进入生成结果。非变更章节只要没匹配少数标记便跳过校验。这里有明确文档指向，属于 D5 要求。
- **修复与复验**　所有章节只允许服务根据本次标记生成可呈现的出处。模型自写的显式文档归因、章节与来源指示应触发整条核验，不能依赖冒号。隔离得了就替换整条，否则失败保旧。四模板都测短会、分窗和汇总，保证合法来源、普通讨论和人工编辑不受损，不额外调用模型。

### H03　服务商自由文本能通过错误码进入 WARNING

**T8 · S08、S10 · INT-001**　[流式 HTTP 错误 L531](../../../../backend/app/providers/openai_compat.py#L531)、[错误码提取 L1037](../../../../backend/app/core/network.py#L1037)、[WARNING L861](../../../../backend/app/core/network.py#L861)、[运行期注入 L60](../../../../backend/app/providers/registry.py#L60)、[CCR-019 L9](../../../../planning/ccr/CCR-019-upstream-error-detail-and-advice.md#L9)。

- 对实际受保护的兼容模型适配器使用 `httpx.MockTransport` 返回 400。在启用密钥提供器和 `SecretRedactingFilter` 时，置于 `error.code`、`error.type` 的合成正文标记均到达内存日志，放到 `error.message` 或未知字段的对照没有进入该日志。既有逻辑限制字段名、密钥和长度，不能证明字段值只含错误分类。观测止于内存日志，未验证生产文件落盘或真实服务回显。
- **修复与复验**　见 R2。需在首次写日志前只保留本地枚举和状态。同步核查向量分支 [openai_compat.py L1029](../../../../backend/app/providers/openai_compat.py#L1029)，它调用同一映射器，本次动态探针只跑了 LLM。将正文、地址和密钥标记分别放入允许字段与未知字段，检查日志、WS、落库和 UI 全部为零，保留必要故障分类。

### H04　同文档版本冲突会因单位或措辞变化而漏检

**T2 · S02、S03 · BE-002**　[指标归组 L1423](../../../../backend/app/domain/explain/evidence.py#L1423)、[冲突处理 L1539](../../../../backend/app/domain/explain/evidence.py#L1539)。

- V1 写 7 天、V2 写 30 天，两个版本同时在窗口中，单答 7 天会触发冲突提示。把 V2 改为“普通会员退款期限30日”或“普通会员的退款期限为30天”，同一回答通过并获编号 1。现实现将数值替换后按剩余字符串相等归组。
- **修复与复验**　在主体、动作、适用范围明确相同时，统一等义语法和单位形式。保留自然日、工作日等实际区别。存在同项异版且无法排除冲突时，要求并列原文、原编号和人工确认提示，或转待核对。加入不同对象、不同条件的无冲突对照，避免整库拒答。

### H05　浮窗丢失点击时的版本，主窗可能打开新版

**T2、T3 · S03、S07 · FE-003**　[FloatingOverlayView.tsx L368](../../../../frontend/src/components/meeting/FloatingOverlayView.tsx#L368)、[bridge.ts L126](../../../../frontend/src/types/bridge.ts#L126)、[types.ts L153](../../../../frontend/electron/types.ts#L153)、[转发 L1274](../../../../frontend/electron/main.ts#L1274)、[App.tsx L506](../../../../frontend/src/App.tsx#L506)、[主窗推断 L3330](../../../../frontend/src/stores/meetingStore.ts#L3330)、[仅改版号 L426](../../../../backend/app/storage/kb_repo.py#L426)。

- 旧 IPC 仅传 doc/chunk。主窗用本地同 ID 的候选推算原版。模拟浮窗仍是 v1，主窗仅存 v2，文档只更新了版本元数据。实际 store 收到完整 v1 时拒绝，收到与浮窗相同的两项 ID 时成功打开 v2。已有歧义检查只能发现主窗同时持有多版的情况。复现覆盖接收逻辑和报文形状，双窗失步场景未做真机验证。
- **修复与复验**　见 R3。以**点击时**的引用身份为准，接收方缺少凭据不得推断。覆盖同版、仅主窗新版、同分块多版、删库、换会、晚到预览。仅同版且同一记录的原块可以打开。

## Medium

### M01　合并解释完成后，旧分段仍显示为待处理状态

**T7 · S05 · BE-007 / FE-002**　[合并队列 L436](../../../../backend/app/domain/explain/service.py#L436)、[原子替换 L378](../../../../backend/app/storage/explain_repo.py#L378)、[合并快照 L990](../../../../frontend/src/stores/meetingStore.ts#L990)、[分段事件 L1896](../../../../frontend/src/stores/meetingStore.ts#L1896)、[按 ID 去重 L236](../../../../frontend/src/stores/meetingStoreHelpers.ts#L236)。

- 先加载 s3、s4、s5 待处理记录，再收到覆盖 3～6 的合并段 s3 和完成事件。GET 只返回已完成的 s3，store 仍保留 pending 的 s4、s5。服务端已替换原段，客户端只按段 ID 做并集。没有证据表明服务端重复计费。
- **修复与复验**　仅剔除同会、被新合并段完整覆盖且仍为旧 pending 的行。处理快照时保留发起 GET 后收到的更新和重生成原稿。重连、反序 GET、WS 重复到达后都只应出现一次对应发言。

### M02　已明确报告输入用量的空答被漏记

**T1 · S01 · BE-001 / INT-001**　[用量契约 L55](../../../../docs/04-api/05-Summary-History-Glossary-Usage-Contract-v0.1.md#L55)、[SSE 解析 L547](../../../../backend/app/providers/openai_compat.py#L547)、[追问计量 L153](../../../../backend/app/domain/explain/asker.py#L153)、[用量回调 L211](../../../../backend/app/domain/explain/service.py#L211)。

- 合成 HTTP 200 流收到两条请求消息，返回 `prompt_tokens=120`、`completion_tokens=0`、空 choices 和 DONE。追问正确报空答，但记录器调用 0 次。适配器只向上交付文本，回调在输出长度为零时直接返回。本例证明已知消耗会漏记，未测实际费用。
- **修复与复验**　让已确认的用量独立于正文流到达计量逻辑，同一尝试只结算一次。原始输入和输出保持现有估算口径。已报输入的空答应有一条记录，本地短路无记录，无法证明消耗时不编造数字、不重发。补测主备分别记账及已有部分输出时去重。

### M03　T2 合法编号进入纪要时可能丢失

**T6 · S09 · BE-005**　[T2 规范化 L1210](../../../../backend/app/domain/explain/evidence.py#L1210)、[标签处理 L1356](../../../../backend/app/domain/explain/evidence.py#L1356)、[二次拆句 L119](../../../../backend/app/domain/v1enh/summary_evidence.py#L119)、[生成编号 L174](../../../../backend/app/domain/v1enh/summary_evidence.py#L174)。

- 固定完整原话“普通会员退款期限7天。”，句末直接标号、另起一行“见 [#1]”、插入“为”、前置“V1：”均获 T2 编号 1，但 T6 的绑定函数只识别第一种。其余三种的绑定数为零。此为函数级漏证，未把保守拒绝计为误引。
- **修复与复验**　沿现有注入回调复用已核验的原子主张、原编号组和原句位置，消除两套拆句差异。继续要求唯一完整原话和有效凭证。四种形式能绑定同一完整句，重复发言歧义、过期凭证、重启或换版仍不得补证。

### M04　查历史只收到心跳时，缺少有效内容超时保护

**T3 · S05 · BE-003**　[追问入口 L1213](../../../../backend/app/domain/explain/service.py#L1213)、[读取流 L141](../../../../backend/app/domain/explain/asker.py#L141)、[HTTP 超时 L523](../../../../backend/app/providers/openai_compat.py#L523)、[过滤注释 L543](../../../../backend/app/providers/openai_compat.py#L543)、[解释的空闲计时对照 L682](../../../../backend/app/domain/explain/explainer.py#L682)。

- 追问沿用 HTTP 读取超时，适配器会过滤 SSE 心跳。替身每 10 ms 返回一条注释，配置 50 ms，250 ms 后仍需由脚本外部取消，观察到 1 个请求、16 条注释。内存传输验证应用层缺少内容期限，未测真实网络栈。持续到达的字节可使读取超时无法约束有效内容间隔。
- **修复与复验**　追问使用传入的空闲期限，仅有效上游内容才续期，不能因核验尚在缓冲而误杀。超时关闭流、保存一次失败、释放发送状态，不重放、不切备用。测试纯心跳、空白、持续内容、长句缓冲和主动取消。无需套用解释独有的总时限。

## Passed

本轮直接执行以下离线检查。定向测试覆盖已有用例，不能用来抵消上面的新增反例。未重跑全量门禁、构建或 CI。

| 命令 | 结果与范围 |
|---|---|
| `.\backend\.venv\Scripts\python.exe -B -m pytest -p no:cacheprovider -q backend/tests/test_wave23_core.py backend/tests/test_wave23_evidence.py backend/tests/test_wave23_summary_evidence.py backend/tests/test_wave21_be001_empty_response_isolation.py e2e/test_wave23_summary_evidence.py --tb=short` | 141 passed，15.18 秒，另有 1 条 Starlette TestClient / httpx 弃用警告。后端及 ASGI 定向测试 |
| `npm --prefix frontend test -- wave23Trust wave21ReconnectCatchup wave17AttemptReset --maxWorkers=1 --no-cache` | 3 个文件、41 项通过，23.91 秒，Vitest |
| `python tools/check-architecture.py` | 5 项通过，0 跳过、0 违规 |
| `python -B -m unittest discover -s tools -p test_wave23_cases.py` | 1 项通过 |
| `python tools/eval/check_wave23.py tools/eval/out/w23-final.xml tools/eval/out/w23-fe.xml` | 既有两份 JUnit 报告重新评分 64/64，未重新执行这套完整样例 |
| `git diff --check` | 跟踪文件差异检查通过，未跟踪文件不在该命令覆盖范围 |

[离线附录](REVIEW_PROBES.md)的对照组确认，同句式异版数值冲突会被拦截，原版号完整时新版预览被拒，带标准出处前缀的虚构来源被替换，错误消息字段未进入本次观察的 WARNING。以上通过点均限对应样例。

## 需裁决的范围

已批准的 D1～D5 和七项技术方案不重开。以下为复审建议，R 编号只供本报告引用，未登记为新裁决或开工授权。

| 事项 | A（推荐） | B | 推荐理由与边界 |
|---|---|---|---|
| R1 · B01 哪些失败允许把相同内容交给另一档案 | 仅超时及已明确允许的空答、未完整输出可切换一次，且在发送前如实告知。鉴权、校验拒绝、内部异常、未知错误一律停止 | 严格按现有告知，只允许超时切换。同步修订 Wave 21 空答回退要求 | A 保留已验证的空答恢复，缩小无条件回退范围。B 的接收场景最少，代价是可恢复的空答也直接失败。两者均须统一契约、三处告知及结果提示，不对历史追问新增备用 |
| R2 · H03 旧诊断契约适用边界 | 只在本批受保护请求进入通用错误映射前丢弃原始错误体，保留本地分类和 HTTP 状态，其他诊断沿用原约定 | 另批 CCR 修订 CCR-019，授权通用网络层统一只记录本地枚举。复测所有受影响服务商与诊断建议 | A 在当前授权内先消除本批问题，部分上游细分诊断会减少。B 覆盖面更广，需要扩展 [文件白名单 L86](../../../../planning/WAVE_23_PLAN.md#L86)。只有选择全局改造才新增范围 |
| R3 · H05 是否扩展现有浮窗消息 | 仅扩充现有引用报文及两侧类型，传 kb、版本、会议与原段或问答标识，接收端核对归属和版本，旧报文不猜测。不得带正文 | 不扩 IPC，在浮窗用原始引用就地核对。无法证明来源时引导在对应记录重开 | A 延续跨窗点击体验。需另批 [bridge.ts L126](../../../../frontend/src/types/bridge.ts#L126) 与 [types.ts L153](../../../../frontend/electron/types.ts#L153) 等消息类型范围。沿用原通道，主进程与 preload 保持 [现有禁区 L96](../../../../planning/WAVE_23_PLAN.md#L96)。B 保持当前边界，代价是预览交互变化 |

**建议复审顺序**　先把反例加入独立回归集并在本候选上证明能检出问题，保留冻结的 64 例。第一轮修复 B01、B02 和 H03 的数据边界。第二轮一起处理 B03、H01、H02、H04 以及 M03，验证同一事实从首帧到纪要的一致性。H05 随选定方案验证双窗报文。M01、M02、M04 各补一组反序或故障回归。随后重跑[完整门禁](../../../WAVE_23_PLAN.md#L203)并用确定的候选版本复审。Medium 分级表示影响面较小，涉及明确验收项的缺口仍须关闭或由用户另行批准调整。

## 合并建议

**修改后复审。** 依据[规划 §5](../../../WAVE_23_PLAN.md#L219)，本批仍有 3 个阻断项和 5 个高风险项。保持候选隔离，不合并、不启用、不发布，S14 保持未授权。
