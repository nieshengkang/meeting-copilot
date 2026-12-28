# CCR-035 附件　从会前选题到散会核对

**技术送审稿，默认关闭，未授权实施。** 对应 [28.8～28.11 原任务](../CCR-034/W28.md)、[D01～D04 全 A](../../WAVE_28_32_PLAN.md) 和 [运行、权限及验收基线](../CCR-034/PROTOCOL.md)。T35-4 约定主窗本地计算，T35-5 另审窗口中继、交互和结束边界。这里列出的参数、额外路径及 IPC 均须签批。产品选择不替代技术批准或 G-DOC。

核对过工作树 `719b2b6` 与本地 `develop e41b8a3` 的相关代码差异。后者已更新标疑与纪要提示，保留现有反馈。以下用函数与字段定位，实施前按获批提交复查。合成原型用于核对布局与业务预期，不能作为真实数据、识别结果或授权来源。

## T35-4　会前绑定与会中计算

### 1　准备页交给主窗什么

[会前图](../../../design-system/meeting-copilot/ling-agent/screens/prepare.png) 的「带入本场」是一次用户操作。准备图只管历史选区、暂停、复读及返回引用。`PrepareFlow` 收到结果先复读，以当前快照还原选中题目。`Prepare.tsx` 显示最终问题清单，在用户点「带入本场」并把历史题干绑定到临时册前再次复读，复核同代同源、题目与顺序一致后才交给主窗 `watchStore`。改写的题目转为本人手填，移除原关联。操作受 [HTTP](HTTP.md) 和 [运行器](RUNTIME.md) 共同限时。随后新会号仅与临时册绑定，开会不等待图或历史读取。本人键入可独立使用，不查历史、不启图。历史流程失败时撤掉失效的历史题，保留手写草稿供本人重新选择，严禁偷偷用旧标题继续。

| 对象 | 主窗仅保留 | 约束 |
|---|---|---|
| 交接 | `selectionGeneration`、`topics[]`、`includeSelf` | 只接受当前准备视图的一次交接。`includeSelf` 每场初始为 `false`，只影响本地分析 |
| 议题 | 本地生成的 `topicId`、可见 `question`、来源类型 `prepared / typed / marked` | 不留前会 ID、原句、摘要、提纲全文、链接、问答、解释或图票据。不能把发言原段当问题自动带入 |
| 临时册 | `armId`、`connectionGeneration`、空闲时的 `meetingEpoch`、失效时刻和上述交接 | 主窗独占，仅内存。没有成功绑定前，浮窗、图和 Worker 均拿不到临时册 |

问题先拒绝 C0/C1、DEL、孤立代理码元与换行分隔符，再去首尾空白。长度按 JS `string.length` 为 1～160 个 UTF-16 码元。超长、空白或非法不截断，定位原项并提示编辑。按去首尾空白后的精确文本去重，保留首次顺序。不同对象、条件、数值或单位不得模糊合并。总数 0～6，重复操作不新增，已有 6 项仍可取消，第 7 项禁入且给出文字提示。空选清空待绑定项、不开 Worker，原开会入口始终可用。禁止把题目塞入 `meeting_title`、`kb_ids`、热词、原始录音、标疑键或任何控制消息。

### 2　仅绑定一次本场

复用 [MeetingPage 的启动及隐私确认](../../../frontend/src/pages/MeetingPage.tsx)、[meetingStore 的 requestStartListening、confirmPrivacyConsent、handleStatusEvent](../../../frontend/src/stores/meetingStore.ts) 与 [connectionStore 的 sendControl 和 onStatus](../../../frontend/src/stores/connectionStore.ts)。`W28_AGENT_BUILD` 为真、后端本次可用性校验通过、相应能力齐全时才加载。主窗挂载负责订阅，React 重挂不允许生成两套监听器。授权缺失、模拟、回放或状态不明时不跟进，不妨碍原录音路径。测试从隔离合成适配器输入 live 形状的事件，须另测真实路由拒绝 replay，禁止把合成行为标作生产验证。

| 转移 | 条件与动作 |
|---|---|
| 空闲 → 等待启动 | 显式带入时，已有本连接权威 `idle`，无活动会、启动请求或待同意窗口。只转到会议准备页。待绑定建议限 120 秒，使用单调时钟，不延长图的 120 秒人审期限 |
| 等待启动 → 等待状态 | 沿用主窗同意门。隐私弹窗打开不算已开始。仅在本次真实 `sendControl('start', …)` 成功返回、`startRequestPending` 为真时记下当前连接代次、原会议代次和本地启动序号。WS 不加字段。经主窗同一同意门的原托盘、快捷键或浮窗请求走同一路，旧开始意图不得携带问题 |
| 等待状态 → 已绑定 | 同连接内下一次有效启动状态须有 `state=listening`、非空新 `meeting_id`、`source_mode=live`、`is_mock=false`，原 store 已接受且 `activeMeetingId = meetingId = payload.meeting_id`，`meetingEpoch` 正好从空闲代次加一，`awaitingSessionStatus=false`。新建随机本场 `watchId`，消费 `armId`。只处理绑定后的定稿 |
| 等待失败 → 空闲 | 开始未发出、取消同意、发出后 30 秒仍未收到可绑定状态、启动失败、另一启动竞争、断连、用户离开准备流程、换选区、过期、关窗或重载均废止待绑定项。原录音若随后成功，仍可正常使用。不得自动套到下一场 |
| 已绑定 → 暂停或恢复 | 只接受同会同代次权威状态。暂停时显示「已暂停」，保留已接受结果。仍可核对暂停前迟到定稿或更正，不能由计时器生成新答复。恢复不重建清单 |
| 已绑定 → 清空 | 权威 `idle`、会号或会议代次变化、后端实例更换、权限撤销、主窗销毁或主动退出跟进，先废止代次再释放。`hydratedMeetingId`、历史恢复、旧转写或 WS 首连时已在录音均不触发绑定 |

**现有证据的极限。** `start` 没有请求 ID 回显。以上只认同一桌面发出的唯一一次启动及其后相符的权威状态，不能证明并行的另一个控制端由谁启动。发现竞争、无从分辨的代次或先遇到异常状态时不绑定，提示本场重新选择。不得用会议标题、最近一场、时钟或 `pendingStartKbIds` 单独匹配。临时册从准备页转入会议页后才独立于准备图存在，其他退出路径均清空。

### 3　实际输入、撤销与更正

以 [Contract 03 §5](../../../docs/04-api/03-Realtime-Audio-ASR-Contract-v0.1.md)、[TS 消息](../../../frontend/src/types/contract.ts)、[定稿生产端](../../../backend/app/domain/realtime/service.py) 为准。[WS 客户端](../../../frontend/src/services/wsClient.ts) 先调用 `onMessage` 再分发类型回调。[单连接序号](../../../backend/app/api/ws_events.py) 重连会重置。`seq` 既不是跨连接游标，也不是业务时间或修订号。

1. 在 `connectionStore.ts` 增加可卸载的主窗候选监听点。普通包、浮窗及无授权时不接收候选输入。`onMessage` 只旁听本连接每个入站包的 `seq` 和事件种类，须包括心跳和与跟进无关的包。出站计数不参与。`onStatus`、`onTranscriptFinal`、`onUtteranceSpeakerUpdated` 和 `onSpeakerUpdated` 在原处理完成后才同步交给轻量适配器，原回调先执行且不等待 Worker。候选异常独立捕获，不能冒泡到 WS、弹录音错误或改变原流程。不得从 40 条 `eventLog` 反推丢失事件。
2. 先核当前客户端实例、`connectionGeneration`、`activeMeetingId`、`meetingEpoch`、`watchId`、通道许可，再读取正文。`transcript.final` 必须有本场 `meeting_id`、非空 `utterance_id`、已允许的 `channel`、`is_mock=false`、非空 `speaker_id`、`speaker_name` 和 `text`，`0 ≤ start_ms ≤ end_ms` 且两端是安全整数。只认已被原 store 接受、身份和内容一致的行。拒收 `transcript.partial`、`segment.created`、解释、追问、自动摘要、录音、声纹和暂存历史。禁止再建 WS、增订 ASR、调用模型或逐句跑图。
3. [原归并函数](../../../frontend/src/stores/meetingStoreHelpers.ts) 以 `utterance_id` 去重。跟进按 `(meeting_id, channel, utterance_id)` 识别，另检同 ID 异通道碰撞。完全相同的重复不改统计。`utterance.speaker_updated` 没有 `is_mock`，只能修改已有合法定稿，不能创句或改通道。`speaker.updated` 只更新本会已准入说话人的显示信息，不提供事实。对无会号的全局改名，以原 store 已核准的同一行显示差异为准，不能引入会外人名。原 `reassignUtteranceSpeaker`、`renameSpeaker` 及重连合并可能先改变 `utterances`，同步订阅只复查已准入的行，不把新增历史行当作现场定稿。
4. WS 无 `revision`。每条合法定稿从本地 `rev=1` 起，原文、起止、发言归属或显示名有效变化就递增并立即卸下旧出处。正式更正与原 store 一致才替换。旧包重放、同序异文、同 ID 异通道、无原句的改归属、来源消失或多个版本不能判先后时隔离该句并标明缺口。只凭后到的重复 `final` 不能覆盖已更正的版本。纯颜色变化不重算。禁止把接收顺序伪装成后端修订号。
5. 默认仅 `loopback`，显示「未使用我的发言」。`mic` 的准入只看本场独立选择，不依靠说话人姓名、原麦克风按钮或声纹。未选时不读其文字、不给 Worker、两窗、图或缓存传其内容与衍生线索。本次建议只在发送开始前勾选本人定稿，本场可随时撤销，不在会中首次开启或重新开启。排队中的 status 与 ASR 延迟不能证明新授权前的音频已排空。会中新加议题只在已获准的通道划定跟进范围，从点击后收到的下一条含有效 `elapsed_ms` 的同场权威状态起算，随后收到且 `start_ms` 不早于该点的定稿才参与。这个双条件界定定稿的覆盖范围，不承诺物理采音边界，不用于扩大本人授权。尚无起点时显示「等待本场进度」，不得默认从零开始。显示每题起算范围。
6. 关闭本人定稿先使分析代次失效，两窗同步撤掉结果、待跳转和引用，终止含旧输入的 Worker，丢弃本人句及相关缓存、派生状态，仅从已准入的他人句重建。本场重新勾选被拒绝，下次开始前重新选择。本人手写的问题始终只作检索条件。`toggle_mic`、`mic_enabled` 和既有采音不受影响。
7. 当前连接内断号、未知顺序、选用通道的 ASR 中断、`wsState` 断连、`awaitingSessionStatus` 或 `reconnectSync` 待同步、失败时立即撤回确定状态。相同客户端重连后，只有权威会号、代次、来源仍相符且旧同步完成，才能复查已准入行和接收后续定稿。新连接单独记序号。现有补拉没有完整性游标，不能证明漏句全部恢复。受影响范围保留「记录不完整」，不能展示确定的「未提及」或以旧结论结案。服务身份无法证明连续则清空。不得补查其他会议。

### 4　纯函数、证据位置与时序

`watchReducer.ts` 提供纯函数 `reduceWatch(previous, event) → next`。主窗拥有唯一的输入账本、授权和投影，`watch.worker.ts` 只计算这份账本的候选结果。授予、取消、收句、更正、覆盖缺口、清空均是显式输入。时钟、随机 ID、IPC、请求和 DOM 由外层管理。单 Worker 顺序消费增量，每批返回 `watchId + meetingEpoch + policyGeneration + inputVersion`，主窗再核当前代次、范围及每个来源版本。旧结果、未知状态及已撤销的输出整批丢弃。更正或晚到从最早受影响的发言组向后重放，必须与全量重算一致。更改期间先隐藏受影响结论，不能闪现已失效的「已明确」。

- 定位保留 `channel、utterance_id、rev、start_ms、end_ms、from16、to16`。区间是原始 `text` 上 UTF-16 左闭右开，非空且不拆代理对。分句保留原始下标，同句按原位置。同一时刻的独立发言是并列组，以稳定 ID 排版，不能用 ID 或接收顺序判答复。按 `start_ms` 排列，重叠且先后不明须待核。用于匹配的全半角、数字和单位规整不得改写原文。
- 先核对象、业务动作、适用范围、条件、否定、阈值及单位，再核是否为决定。候选匹配限本机有限词表、明确同义词和文字规则。首批合成词表覆盖秒杀与普通订单、活动前存量、付款时限、关单、库存释放、扣款回调与支付状态未知。时间单位可换算，例如半小时与 30 分钟。不能以「订单」「时间」等泛词或相似度断案。自写题没有可靠匹配规则时提示「需人工核对」，不伪造命中或声称从未讨论。
- 允许无前提缺失的明确陈述直接支持结论。问句只算提及。短答须紧接同一无歧义问题、业务间隔不超过 30 秒、无并列竞争、反问、后补反向条件或中间话题，且有明确应答与能锁定对象的限定语。核对整组问答，保留双方出处。并列问题只有各分句自带对象与值、答复明确承接整体且局部限定能唯一归属，才能分别引用。单独「好」「对」、提案、复述旧制、未来承诺、仅把问题分派给某人都不结案。
- 先按全部获准输入处理撤回、修订及限定，再做界面筛选。明确撤回且目标唯一时撤掉之前结论，展示原句与撤回句。目标不明、口径冲突或断章会改变结果时转待核，保留冲突双方。只允许被明确替代的同对象、同适用范围结论失效，不能从两次不同条件的发言拼出数值。未处理的新输入、无唯一位置的证据不能作为确定结论。

| 投影 | 判定与界面 | 散会前 |
|---|---|---|
| `clear` 已明确 | 在有效覆盖范围内存在直接结论或已核对问答，之后无未排除的冲突、限定或撤回 | 不列 |
| `review` 待核对 | 相关提及但证据不全，或冲突、撤回、无可靠匹配规则 | 列出缺口及可核原话 |
| `unseen` 未提及 | 从该题起点到当前、在所选通道内记录连续，且未找到相关提及 | 列出问题，不造出处 |
| `incomplete` 记录不完整 | 断流、无法确定顺序或来源缺失，相关题优先于其他三态 | 单列受影响项，保留可核片段，未提及数不增加 |

各题只计一次。尚在运算、无权限、超限或 Worker 失败另显等待或不可用，不算零条未决。建议每场最多 6,000 句、24 万 UTF-16 码元，待处理队列至多 128 项，单次计算等待上限 30 秒。超限、Worker 报错或超时只停本次跟进，清退在途结果并明确提示，不做静默截尾。主窗不得阻塞转写、解释、录音或停止。此处预算不截断原始会议。

### 5　七句合成判例

使用 [原型发言](../../../design-system/meeting-copilot/ling-agent/prototype/meeting.js) 的时间和文本独立建夹具，产品不可读答案。至少核对以下中间态。

| 时间 | 本场已选择使用我的定稿 | 默认仅他人 |
|---|---|---|
| 24:20 林晓 | 秒杀、普通均只复述现状，暂待核 | 相同 |
| 24:39 陈宇 | 库存紧张是原因，不能推出时限 | 相同 |
| 24:58 我 | 「秒杀 15 分钟、普通保持 30 分钟？」只算问题 | 正文不进入适配器的选区 |
| 25:14 林晓 | 「对，只在这次秒杀活动里试」承接前问。两项各附 24:58 和 25:14，15 分钟限本次秒杀，普通仍 30 分钟 | 仅凭这句推不出两个时限，均待核 |
| 25:31 陈宇 | 已扣款但回调未到，未知支付项转待核 | 相同 |
| 25:47 林晓 | 明确先查支付、确认未付才关单，仍缺查不到时怎么处理 | 相同 |
| 26:02 陈宇 | 「我会补方案」不能作已解决。四题合计明确 2、待核 1、未提及 1 | 明确 0、待核 3、未提及 1 |

存量过渡没有对应发言。只选普通与未知支付时，两窗仅有这两项，包含本人时分别为已明确和待核对。另测关掉本人后从 2 项明确降至 0，本场重开请求被拒绝且不恢复旧句。后续获准发言再次完整独立陈述两条规则时，才可以这条新证据重算。若随后仅撤回本次秒杀试行，普通订单结论不随之撤销。重连缺口不能被「好」填平。

## T35-5　右栏、浮窗与结束

### 6　界面与标疑

沿用 [主窗](../../../frontend/src/App.tsx) 已挂载的 `MeetingPage` 与 [右栏](../../../frontend/src/components/meeting/RightContextPanel.tsx)。有跟进项时首次进入选「本场关注」，原 `ask` 和 `preview` 可来回切换。无关注时不夺取原焦点。接收新发言不能切换页签、打开浮窗、滚走用户正在看的原句或展开遮罩。窄窗抽屉、单栏全屏、跨页保活、录音胶囊和托盘切换仍用现有路径。同一场内切页不重建 Worker。隐藏的会议页不接收键盘操作。

- [亮色](../../../design-system/meeting-copilot/ling-agent/screens/watch.png) 与 [深色](../../../design-system/meeting-copilot/ling-agent/screens/watch-dark.png) 都按完整已选清单计算计数，筛选只改可见行。「关联发言」按引用身份与位置去重，返回保留筛选和滚动位置。切换会号或撤销选区后不得回显旧结果。状态用文字和颜色双重表达。
- 点击出处先比对原 store 当前会号、通道、句 ID、修订、说话人、起止和原文，再通过 [TranscriptPanel](../../../frontend/src/components/meeting/TranscriptPanel.tsx) 的受控定位属性找对应句，沿现有 `HighlightedTermText` 文本节点映射原文偏移。只有唯一且内容完全相符才滚动并高亮。多个相同文本、同段多句、改归属、重新分段及跨节点术语高亮都按句 ID 和区间处理。无唯一位置或原句失效时撤掉高亮并给「手动查看转写」，不得猜相邻句。不得依赖测试选择器、数组位置或字符串拼接 HTML。
- 继续使用 `toggleBookmarkSegment` 和现有通知。主窗、全局标疑及 [浮窗](../../../frontend/src/components/meeting/FloatingOverlayView.tsx) 的原标疑仍只保存既有标疑数据。标疑后另给「加入本场关注」，点击后由主窗按 `segment_id → utterance_ids` 核实同会、选中通道和定稿身份，用户亲自输入或明确选择已有问题并确认。不得复制 `raw_text`、解释或模型建议填题。无准入发言时只允许独立手填，不产生伪引用。按本场和规范题干去重，同时以本场段 ID 识别重复操作。撤销标疑不自动删题，删题不改标疑。第七项与会前限额相同。
- 不带题开会时不分析定稿。本人随后明确添加题目才在当前有效会话建立授权，只从本次加入后起算，不回填早先对话。已结束的会议只能由用户重新手选为会后来源，不移交本场推断或状态。

### 7　双窗中继的批准边界

**BLOCKER · 当前无合格的定向通道。** [现有桥](../../../frontend/src/types/bridge.ts) 的 `openMainCitation` 只传知识库定位身份，窗口选项仅控制显示。开始意图、标疑和结束抢占使用同源存储，不能承载临时问题。`BroadcastChannel` 不能认证同源发件窗口，`window=floating` 只是路由。禁止借旧通道填充业务字段、共享密钥或写本地文件。新增 IPC、窗口壳、构建和文件白名单须在 [G-DOC](G-DOC.md) 通过后才能实施。未批、缺件或验证失败时中继保持关闭，浮窗保留原功能且不展示过期投影，不能将单窗测试计为双窗通过。

**构建隔离。** `W28_AGENT_BUILD` 和 `W28_WATCH_RELAY_BUILD` 均为受控构建布尔常量，默认 `false`，后者必须依赖前者。`scripts/build-win-installer.ps1` 只在获准的隔离产物构建中统一传入。`frontend/vite.config.ts` 固化渲染端开关。`frontend/desktop.build.mjs` 必须同时校验由 `tsc` 输出的主进程和由 esbuild 打包的沙盒 preload，不能只给 preload 注入开关。普通包不注册中继、不暴露桥、不残留候选打包产物，J4 的专用 preload 与权限不复用。禁止通过运行期环境变量、URL、命令行或开发者控制台打开。候选主窗还须按 [HTTP 能力](HTTP.md) 确认本次服务可用，不能从 REST 取得窗口权限。

**身份。** [Electron 主进程](../../../frontend/electron/main.ts) 只接受当前持有的 `mainWindow` 与 `floatingWindow`，校验 `event.sender === win.webContents`、`event.senderFrame === win.webContents.mainFrame`、顶层文档代次、主帧 URL 和 `getURL()`。精确匹配受控构建的本地 `dist/index.html`，只有浮窗带唯一查询 `window=floating`。拒绝子帧、其他页面、隐藏浮窗、销毁中窗口、开发服务器和额外参数。转发前再次校验收件帧和代次。参照 [accepts](../../../frontend/electron/decisionMemoryDesktop.ts) 的对象校验，不能依赖 J4 身份或能力。沿用隔离上下文、沙盒、禁用 Node 与浮窗防共享设置。认证的是应用窗口，无法证明受控渲染进程内每次点击都出自本人。浮窗不能凭消息启用本人通道、改结论、持久化、调用模型或停止会议。

**窄接口提案。** `window.copilotBridge.watch` 只向受控主帧暴露下列具名方法和退订函数。[preload](../../../frontend/electron/preload.ts) 不暴露原始 IPC 事件、任意目标、通道、令牌或可转移句柄。桌面主进程只保留当前绑定元数据，不缓存投影正文。仅主窗归并，浮窗已有自己的会议连接，不运行第二套关注计算。

| IPC 名及方向 | 封闭载荷与行为 |
|---|---|
| `w28:watch-bind` 主窗 → 主进程 | `{meetingId,watchId}`。仅当前获准主窗的活动会，生成新的 `binding`。现场授权撤销、切会或换代时先废旧。该绑定不授予后端访问权 |
| `w28:watch-join` 浮窗 → 主进程 | `{meetingId}`。可见浮窗本地状态必须是同一活动会，核对已绑定会号后建立新的 `link`，向主窗通知 `ready`。浮窗重新打开时必须重新加入，不能恢复旧会缓存 |
| `w28:watch-publish` 主窗 → 主进程 | `{binding,link,revision,items}`。严格递增，完整替换。每项仅 `{topicId,question,state}`，最多 6 项，状态限上文四种。仅发送展示所需问题，不传发言、历史身份、原文位置、说话人、用户选声标记或模型输入。重算中先发空清单使旧版失效 |
| `w28:watch-intent` 浮窗 → 主进程 | `{link,revision,requestId,action,target}`。`action` 仅 `open_topic` 或 `propose_mark`，`target` 分别为本版题 ID 或本会段 ID。主窗独立复核，只定位或打开待确认编辑，不代用户加入。重复意图仅处理一次，旧版拒绝 |
| `w28:watch-clear` 两窗 → 主进程 | 主窗传 `{binding}` 使整场失效，浮窗传 `{link}` 仅退出跟进订阅。只清本次匹配的代次，不碰新会。主进程主动撤销不依赖任一窗口应答 |
| `w28:watch-event` 主进程 → 指定主帧 | 主窗仅收 `ready / intent / detached`，浮窗仅收 `snapshot / cleared`。每条含当前 `link`，主窗事件另含 `binding`，`snapshot` 仅含 `link,revision,items` 加事件类型，`intent` 同上。主进程补齐路由身份，渲染端不能指定接收对象 |

- `binding`、`link` 是主进程生成的每次不同的随机 16 字节小写十六进制值。`watchId`、`topicId`、`requestId` 同格式，由各自发起方生成。会议与段 ID 非空，最多 128 个 UTF-16 码元，无控制字符。`revision` 是每个 `link` 独立的正安全整数，首版 1。`join` 先回传 `link`，后通知主窗推送首版。若首版在浮窗完成加入前到达，暂不显示，按同会重新加入。仅在当前活动会、授权和版本匹配时接收。每次加入或撤销清空旧订阅、焦点与去重集合。
- 双端和中继都限制为普通对象与精确字段，整条消息序列化后最多 8 KiB UTF-8。失败只回固定错误码 `unavailable / stale / invalid / limit`。不回显非法内容，不写日志或遥测。每个链接每版只接受每个 `requestId` 一次，同一动作和目标合并，最多记 64 条，超额拒绝。只保留最新未发送投影，取消和清退优先。不得无限重试或排队。浮窗的 `meetingEpoch` 与主窗独立，不能比较两端数值是否相等。
- 浮窗隐藏、折叠、关闭、离会、重载或失联立即清空显示、断开当前 `link` 和注销监听。恢复需重新验证当前会号。主窗导航、销毁、崩溃、后端更换或当前会结束废止整个 `binding`，拒绝旧回调。主窗切应用内标签不等于导航。主窗隐藏或锁屏时暂停投影并撤销链接，恢复后须重新验权。控制消息或 IPC 失败绝不能阻塞原窗口操作。两窗各自监听权威 `idle` 和连接失效，清空不能只靠另一端成功发消息。

### 8　散会可跳过，停止路径不串改

[散会前核对](../../../design-system/meeting-copilot/ling-agent/screens/wrap.png) 由主窗独立按钮主动打开。仅按当前授权清单展示仍待核、未提及和记录不完整的题，不受右栏筛选影响。无项时说明本次范围，不能声称所有业务都已解决。打开时不暂停录音、不自动触发追问或图。新定稿使原项状态改变时立即更新，过期操作失效。`Esc` 先关核对窗，恢复触发焦点，不同时退出全屏或结束。

1. 「回到追问」切换原 `ask`。仅主动选定一条可见问题、仍是当前会且草稿完全为空时，才调用 `setAskDraftQuestion`。`askDraft.question`、`selectedText`、`segmentId` 任一已有内容、所有者不符或正在请求时都不覆盖，保留原上下文。禁止走会自动发送的 `handleQuickCapsuleClick`，不调 `askQuestion`，不自动绑定原段、转写、上轮问题或答案，不启用 Wave23 T5。用户另按发送才沿原查历史和知识库策略执行。
2. 「结束会议」先关核对窗，再调用原 `setStopConfirmOpen(true)`。工具栏、浮窗、托盘均可以直接结束，无需先看核对窗。已有停止确认时不叠加，收到优先停止请求时让出核对窗。[useStopMeetingConfirmation](../../../frontend/src/hooks/useStopMeetingConfirmation.ts) 原样核对 `surface / meetingId / meetingEpoch`。原 `confirmStopMeeting` 与跨窗 `claimStopFlow` 负责单次停止、核验会议结束、按用户原选择生成纪要。禁止本模块发送 `stop`、重试、改变纪要选项、重复调用或绕过错误处理。
3. [现有快捷键](../../../frontend/electron/windowPrefs.ts) 没有直接结束键。`Alt+Shift+R` 只负责开始、暂停和继续。键盘结束测试为聚焦原按钮后 `Enter` 或空格，再走原确认。另验托盘 `stop-meeting` 与退出保护 `requestQuitStopMeeting`。不新增全局键，不把退出保护改成第二个确认窗。
4. 权威结束时同步清空题、本人选择、定稿副本、标记关联、选区、旧引用、两窗投影与内存意图，注销订阅、计时器并终止 Worker。取消停止时仍保留有效跟进。停录失败沿用原提示，不宣称已结束。没有结束证据时不自动切到历史，不自动启动后续核查。清退只作用于本功能，不删除原转写、标疑、用户已有草稿或纪要。

### 9　拟改文件与验收

以下为实施送审范围，不授予本次文档任务写入权限。以 `frontend/` 为根，只有 `scripts/` 和 `e2e/` 从仓库根计。共用接线文件由对应任务单写，原 [meetingStore](../../../frontend/src/stores/meetingStore.ts)、WS 客户端、后端实时服务、快捷键与历史规则在本附件内均只读。

| 任务 | 拟改文件 | 需要自动验证的 A、B 组 |
|---|---|---|
| 28.8 · M28-FE-002 | `src/agent/Prepare.tsx`、`src/agent/watchStore.ts`、`src/components/meeting/MeetingLobby.tsx`、`tests/m28-fe-002.test.tsx` | A 四题 16 种选择、空选仍能开会、历史与手写混选。B 1、160、161 码元，控制符、重复、第七项、二次带入、取消同意、开会失败、旧启动迟到、重开无残留 |
| 28.9 · M28-FE-003 | `src/agent/watch.worker.ts`、`src/agent/watchReducer.ts`、`src/agent/liveAdapter.ts`、`tests/m28-fe-003.test.tsx`，增审 `src/stores/connectionStore.ts` | A 七句逐步状态、本人开关、排除自己的哨兵、乱序、重复、同刻、无效短答、承诺、从中途加入。B 更正与撤回、丢序、重连、跨会、撤权后迟到、超限与 Worker 卡死。增量逐步等于独立重算 |
| 28.10 · M28-FE-004 | `src/agent/TrackingPanel.tsx`、`src/agent/watchChannel.ts`、`src/components/meeting/RightContextPanel.tsx`、`src/components/meeting/FloatingOverlayView.tsx`、`tests/m28-fe-004.test.tsx`，增审 `src/components/meeting/TranscriptPanel.tsx` 和下表中继范围 | A 两窗加入去重、原标疑落盘差分、临时文字零落盘、筛选、切页、隐藏恢复、切会清空。B 同段多句、失效、归属更正、术语跨节点定位及恶意消息拒绝 |
| 28.11 · M28-FE-005 | `src/agent/WrapDialog.tsx`、`src/pages/MeetingPage.tsx`、`tests/m28-fe-005.test.tsx` | A 空与非空草稿、选文、原卡、Esc、焦点、发送计数 0。B 双窗、键盘、托盘、退出、并发重复确认、图和中继阻塞、结束失败。正常确认只发一次停止，选生成且已核验结束才生成一次，关闭生成或核验失败为 0 |

| 关联单写方 | 新增授权或交接界面 |
|---|---|
| 28.4 构建 | `scripts/build-win-installer.ps1` 负责隔离构建入口与后端冻结。普通版本与候选产物须相互隔离 |
| 28.7 前端构建与入口 | `vite.config.ts`、`desktop.build.mjs` 和 `src/App.tsx`。检查两构建位四种组合，只有双开且全链可用才可中继 |
| 28.12 集成 | `src/agent/PrepareFlow.tsx` 只交已确认题目，图的任务参数、源复读与时限按 [HTTP](HTTP.md) 和 [运行器](RUNTIME.md) |
| 28.10 · T35-5 中继 | `electron/main.ts`、`electron/preload.ts`、`electron/types.ts`、`electron/watchRelay.ts`、`src/types/bridge.ts`、`tests/m28-watch-relay.test.ts`、`e2e/w28_watch_windows.cjs`。隔离 Electron 双窗和第三窗实测，伪造角色、子帧、同源其他页、导航竞态、迟到旧链、错版本、重复、超大、畸形和撤销后消息均拒绝。不以 jsdom 替代真实窗口身份验证 |

**交付证据。** 依 [68 项细化矩阵](../../progress/2026-12-28/wave28-contract/ACCEPTANCE.csv) 执行并追溯 [26 组冻结预期](../CCR-034/ACCEPTANCE.csv)。按任务输出到 `planning/progress/<日期>/wave28/<任务ID>/`，仅存合成输入、预期、脱敏计数、截图和故障复现步骤。四个场景分别验 1440×900、1280×760、960×640，另验 100% 与 125% 缩放、明暗主题、浮窗展开及折叠。每项保留加载、空、失败、拒绝、过期、键盘与焦点证据。

**性能与否决。** 按 [PROTOCOL §T5～T6](../CCR-034/PROTOCOL.md) 预热 1 次，6 题 × 1,000 条定稿含 100 条重复和 50 条更正，各跑 3 轮。统计主窗接收到可见状态的 p50、p95，目标 p95 ≤500 ms，原解释首帧 p95 增幅 ≤10%。并行阻塞图与两路解释、4 段积压，原背压和合并标记不变。记录新增送模 0、错绑 0、漏更正 0、重复停止 0。100 轮清退后新增 Worker、监听器、链接及授权回到基线。跨会、未授权读取、外发、恢复旧结论、关停失效任一出现即停批。**以上均为待验条件，当前 NOT_EXECUTED**。合成或回放不代替真实会议、Windows 声卡、实云、独立留出或发行验收。
