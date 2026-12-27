# CCR-029 附件二　桌面、接口和用户操作

> 2026-12-26 · OD-048 CLOSED。K1～K8 全选 A，批准 CCR-029 v0.2、三份附件、G-DOC 和隔离实现范围。以 develop 5840a1b 为开工基线。未授权真实库操作、S14 或发行。 下文保留审批前的计划和估算。

[主文](../CCR-029-confirmed-memory-draft.md) · [存储](STORAGE.md) · [验收](ACCEPTANCE.md) ｜ K1～K8 推荐案，所有接口均待审批，当前应用没有这些路由。

## 1　信任与启动

- 普通树、现有 review 树都不含 J4。第三树沿用 review，另有候选编译常量 `J4_BUILD_ENABLED`，默认 false。需要受管主进程、本地独立目录、已核验 v9、后端同版能力以及本次启动显式选择全部满足。未选时不自动探测或申请访问。不向全局设置、普通握手、环境或命令行增加凭据。无 J4 也可按原规则本地重建。
- [现有连接](../../../frontend/electron/backendManager.ts#L564)把普通令牌返回给渲染端。[受管启动](../../../frontend/electron/backendManager.ts#L855)的 stdin 现为 ignore。候选受管启动改用一次性私有 stdin 管道，主进程随机生成 32 字节专用能力值，固定版本帧、长度受限、单次读取后关闭。只向受信受管程序发送，缺帧、错误、超时或版本不符禁用。不得传给 MCP 或其他子进程，重启换值，清空旧预览和游标。外接后端、任意覆盖程序、开发服务器、悬浮窗、托盘、加载窗均无权限。离线测试只能用独立测试宿主。
- 仅就下列六个 J4 路由，主进程向当次已核验的 `127.0.0.1` 随机端口发固定 POST，禁代理、重定向和自动重试。每次须同时带现行 `X-MC-Token` 与拟新增 `X-MC-J4-Capability`，后者为前述随机值的 64 位小写十六进制表示，只驻留在主进程与子进程内存。禁进入 bridge、前端 store、URL、stdout、日志、错误、诊断和配置。沿用 [鉴权规则](../../../backend/app/core/security.py#L22)，不扩大 [CORS](../../../backend/app/main.py#L343)。只允许主进程无 Origin 请求，不对浏览器放行专用头。此机制不防本机管理员或进程已被控制。
- `window.copilotBridge.decisionMemory` 仅提供 `list`、`detail`、`requestChange`、`cancel`、`checkResult` 及只用于发起 K8 原生清理页的 `openCleanup()`。预加载层做类型白名单，主进程重复验证受管主窗 webContents、顶层 senderFrame、固定本地页面与导航代次。拒绝任意地址、路径、Header、脚本、SQL 和通用 IPC 转发。用户换会、离页、关闭、刷新、后端断开时撤销对应页面代次。同页切换选区、改草稿时前端先调用 `cancel({page_generation})` 注销当前会话，主进程匹配发起者和自己签发的页面代次，关闭待确认窗口、清游标并丢弃旧响应。新会话必须使用新代次。首次只读 list 由主进程分配 page_generation，经 IPC 返回主窗。除独立的 openCleanup() 以外其他调用必须带该代次，换页或注销后重新 list。每次异步返回再次验同一窗口和范围。渲染端永远拿不到提交凭据或“直接提交”方法。
- 主进程以只读、可滚动、无网络和无通用 bridge 的本机模态页显示服务端权威预览。用纯文本组件，禁止 HTML、Markdown 注入和外链。一个窗口一次一条，默认聚焦取消，Tab 限在对话框内，Esc 取消并归焦。读屏能区分“确认决定、修订、重新确认、记录业务撤回、撤销本人确认、删除整条记忆”。允许受控主窗→模态页→原生确认框及返回的焦点转移，转至其他应用或窗口就取消预览，返回后重验页面与期限。最后一步由主进程原生二次确认，按钮默认拒绝。若无法完整显示、焦点或页面资格已变、预览到期，不调用提交。

## 2　接口一览

固定前缀 `/api/v1/decision-memory`。下表六个后缀均为 POST，list、detail、result 只读，prepare、cancel 仅管理内存。成功统一 200，JSON UTF-8。禁查询串，拒绝额外字段、重复键、隐式类型转换与超限，单次请求 ≤16 KiB，响应 ≤128 KiB。所有响应含错误 `Cache-Control: no-store`。禁止新增 WS 事件、后台轮询或常驻索引。

| 后缀 | 请求正文，问号表示可省略 | 成功响应 |
|---|---|---|
| `/list` | `selection, view, limit?, cursor?` | `{epoch,items,next_cursor}`。items 为头或仅历史链的归档摘要，不含原文。无命中空数组，无下一页为 null |
| `/detail` | `selection, decision_id, epoch` | `{epoch,versions}`。按 revision 升序，含安全证据定位和回读的原话，最多 32 版。超响应预算整次拒绝 |
| `/prepare` | `selection, action, input_digest?, target?, source?, labels?`，组合见下 | `{operation_id,preview_id,expires_in_s,epoch,preview}`。主进程保管两个 ID，预览不可编辑，草稿改变必须重新申请 |
| `/commit` | 仅 `operation_id, preview_id` | `{operation_id,decision_id,revision,outcome,epoch}`。只提交已核对原像，禁二次夹带内容。forget 的 revision 指删除前选中版本，outcome=forgotten |
| `/cancel` | 仅 `operation_id, preview_id` | `{cancelled:true}` 仅表示本次尚未提交的预览已作废。已提交或无法判断时不能报告取消成功 |
| `/result` | `selection, operation_id` | `{status:"committed",decision_id,revision,action,committed_at,committed_epoch}` 或 `{status:"unknown"}`。无正文，不证明当前仍有效，须另行刷新 |

### 2.1 业务查阅的数据对象

下列为按会议查阅和确认的常规流程。第 5 节另列 K8 的封闭清理模式，只复用 list、prepare、commit、cancel。

- `selection={meeting_ids,topic}`。主会在首位，随后按会议 ID 字典序排列的显式早期会议，合计 1～8 个不重复有效 ID。只收现有服务生成的非空 ID，长度 ≤128，禁路径、换行和控制字符。topic 去两端空白后 0～60 码点，多会必须非空。所有会议均须存在、已结束、live、时间合法。失效的原会仍可在本机管理模式下清理，见第 4 节。没有隐式查最近记录或全部会议。
- `view` 只收 `current` 或 `history`。current 只列有效头。history 每链只列一次最新记录，含 current、stale、withdrawn、revoked 或仅剩 superseded 的 archived 摘要，archived 仅为视图值。服务端必须先核整链依赖均在选区，再判状态，最后按同一条标签的对象、指标及范围检索，使用 NFKC、忽略大小写、空格全词匹配、英文标识符边界。规范化只作检索。直接访问 detail、prepare、result 也必须验证相同范围和主题，result 对缺失、删除、过期和不可见统一返回 200 unknown，不能仅凭 ID 越过选区。除 result 外对象不存在与不可见同形，禁止返回缺失会议提示、计数、标题或建议补选 ID。
- `limit` 为 1～50 整数，默认 20。按 state_seq 降序、decision_id 升序、revision 降序稳定排序。cursor 为主进程持有的 32 位小写十六进制不透明随机句柄，内存绑定启动实例、dataset_id、epoch、完整 selection、view、limit 和上页末键，120 秒失效。旧页期间发生写入、范围改动或重启则清页重查。禁止 offset 漏重与按秒时间去重。
- 摘要 `{decision_id,revision,action,state,labels,confirmed_at,state_at,state_seq}`。`labels={object_label,metric,scope}`，长度按[存储约定](STORAGE.md)。历史详情每行再含 `evidence={meeting_id,utterance_id,start_ms,start_cp,end_cp,valid,text}`。valid=false 时 text=null，不用修改后的正文冒充旧证据。有效时仅返回一条完整原句，突出选段并允许回到原发言。时刻只作定位。
- `target={decision_id,revision,state,epoch}`。状态用存储值，归档链 forget 传最后一条 superseded 的实际版本。`source={meeting_id,utterance_id,start_cp,end_cp}`，必须来自显式选区。原句 1～600 码点，单个选段 1～240 码点。零基、左闭右开、未经归一化的 Unicode 码点。拒绝非法代理项、切开组合字符、空白选段和不可完整展示的原句。例 `🚀上线A，不上线B。` 两段取 [1,4)、[5,9)，前端不得把 UTF-16 的 [2,5)、[6,10) 原样上送。
- `epoch`、`state_seq`、`committed_epoch` 为无前导零的十进制字符串（零用 `"0"`）。版本为整数。operation_id、preview_id、decision_id 均为独立生成的 32 位小写十六进制随机值。action/state 沿用存储枚举，除 forget 外 outcome 为成功后的存储状态。

### 2.2 从原话到确认

| action | 必传 | 禁传及资格 |
|---|---|---|
| confirm | source、labels、input_digest | 禁 target。仅主会的 decided/changed 且 current，用户核对完整独立原话。标签必须符合本次主题 |
| revise | source、target、input_digest | 禁 labels。新主会决定有效，指向同一标签的有效前版，明确对照原值和新值 |
| reconfirm | source、target、input_digest | 禁 labels。只对 stale，限定原头有效位置或更晚有效原话 |
| withdraw | source、target、input_digest | 禁 labels。明确的 withdrawn 发言，原链当前有效，不接受模糊指代或仅靠推断 |
| revoke、forget | target | 禁 source、labels、input_digest。即便原话失效仍可清理本人的记录 |

1. 主进程仅为本次操作用原有普通令牌 GET `/api/v1/meetings` 选中记录所在目录页及 `/api/v1/meetings/{meeting_id}/utterances`。页偏移只在 IPC 提供作读取提示，不能扩大选区。页移、时间、条数或归属变化即停止。复读显式选中会议的实际转写，按 [现有决策分析](../../../frontend/src/review/decisions.ts#L175)重新计算。每条事件需保留精确原文位置，不用 `sourceIds` 数组当决定身份。多段、重词或归属歧义无法定位时不开放写入。selected current、changed 或 withdrawn 是确定入口的必要条件，提议、未批、否决、冲突、未决、局部限定不完整及撤回前的旧值均不可当成生效决定。只允许选中完整表述，不允许只截掉否定或例外部分。
2. 主进程与后端按相同材料计算 `input_digest`，为 UTF-8 紧凑 JSON 数组的 SHA-256 小写十六进制。格式为 `[topic,[[meeting_id,started_at,ended_at,[[utterance_id,start_ms,end_ms,speaker_id,channel,text],...]],...]]`，会议按 selection 顺序，会议时间取目录页，句子先按 start_ms 再按 GET 的 items[].utterance_id 升序重排，不依赖 GET 同毫秒的默认顺序，ID 按 ASCII 排序。原话不改写，时间沿用 GET 的 UTC 字串。按现有 6,000 句、24 万 UTF-16 代码单元限制（选段偏移仍按码点）整次验，禁提前截断。原始输入只在进程内短暂存在。后端不信任请求中的句子状态和文字，以同一读快照核验所选转写、资格、实例、代次、选段、目标、同会归属及顺序。所有参与业务判断的会议与句子均需 K2 资格。摘要用于发现变化，不代替人工判断或可信确认。
3. `preview` 包含 action、目标链 ID 与前版、旧值及新值、经核对的标签、来源会议标题与时间、原句及高亮位置、实际说话人、关联影响、保留与删除后果。旧证据失效只显示提示和定位。首次使用说明只在本人设备保存、原工具仍可读原会议、无自动导出。界面必须区分个人确认与正式会议审批。取消不改决定，改变任一输入必须重新预览。
4. 同一进程最多一个未消费预览。服务端生成不可变操作、绑定原始选择、来源实例与代次、预览所有可见值、目标状态、dataset_id、epoch、受管连接和单调时钟 120 秒期限。新申请使旧预览失效。提交只允许同一对 ID。pending 只可原子转到 claimed、cancelled 或 expired 之一。cancel 先赢则禁止提交，commit 先赢则取消不能报告成功，改走结果待核对。提交先原子占用，锁内再次检查有效期和全部条件。提交或失败均不重用授权。重复点击、错配、重放、旧进程、改名、异步改归属、切换及关窗须覆盖。发出 commit 前取消零写，发出后失联只能标为“结果待核对”。前端禁止自动重发。
5. `requestChange` 处理整个预览与确认，主进程只向原窗口返回非敏感操作关联号、简要结果或固定错误。预览及查询每次客户端等候上限 15 秒，人工确认只受票据时间限制，超时不延长。结果未知时用原 operation_id 查回执，同选区刷新列表。重启丢失操作号时仅刷新，禁止为了查询而持久化句子、草稿或凭据。查无回执可能仍在提交、过期、被删或无权查看。已删除和整链清除均不留可追索正文。
6. `list` 和 `detail` 使用一致性读快照，回包前验 epoch，变更时丢弃。焦点返回、回到原句、发起动作前主动重验，删会、换会、离页、清会、关闭开关或连接变动即清空本次视图和未用预览，忽略迟到回包。没有持续推送，不承诺已经显示的文本可从用户记忆或截屏撤回。

### 2.3 合成请求示意

例句为“决定新用户首单退款上限为100元。”，不含句末标点的区间 [0,16)。以下 ID、摘要和票据仅展示类型。真实值必须在同一次授权流程中取得，不能直接作为可用的提交凭据。

~~~json
{"selection":{"meeting_ids":["mtg_a"],"topic":"退款"},"action":"confirm","source":{"meeting_id":"mtg_a","utterance_id":"utt_a","start_cp":0,"end_cp":16},"labels":{"object_label":"商城退款","metric":"首单上限","scope":"新用户"},"input_digest":"0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef"}
~~~

~~~json
{"operation_id":"11111111111111111111111111111111","preview_id":"22222222222222222222222222222222"}
~~~

~~~json
{"error":{"code":"MEMORY_CONFLICT","message":"资料或版本已变化，请重新核对。","details":{"reason":"stale_source"}}}
~~~

## 3　错误、观测和越界控制

| HTTP | code 与行为 |
|---|---|
| 401 | `UNAUTHORIZED`。现行令牌缺失或不匹配，先鉴权后解析 |
| 403 | `MEMORY_FORBIDDEN`。缺少专用能力、来源不可信、非受管请求。主进程本地拒绝不得先发 HTTP |
| 404 | `MEMORY_NOT_FOUND`。对象不存在、完整链不在选区或不匹配主题。result 例外，鉴权及参数合法后统一 200 unknown。未安装能力的树沿用路由不存在，禁据此放宽访问 |
| 405 / 413 / 415 | `METHOD_NOT_ALLOWED` 且 Allow 为 POST、`MEMORY_TOO_LARGE`、`MEMORY_MEDIA_TYPE` |
| 409 | `MEMORY_CONFLICT`，details.reason 仅限 stale_source、stale_target、stale_cursor、already_used、ineligible、limit_reached、unavailable。重复位置与不可确认统一 unavailable，不回显其他记录 |
| 410 | `MEMORY_PREVIEW_EXPIRED`，失效或过期，必须重新核对 |
| 422 | `VALIDATION_ERROR`。非法 JSON、重复或未知字段、非法类型、范围、区间或超长参数。错误不含输入值和未知字段名 |
| 503 / 500 | `MEMORY_UNAVAILABLE` 用于已停用、锁忙、资源不足及校验不可用。`INTERNAL_ERROR` 仅固定提示，不暴露堆栈。提交响应异常先查回执 |

沿用 [Contract 01](../../../docs/04-api/01-Local-Core-Contract-v0.1.md#L55) 的 error/code/message/details。新增码限上述路由，既有行动项与纪要冲突枚举不动。禁写正文、摘要、查询串、路径尾部、标识符、专用头、未知输入键、异常文本及堆栈。仅记录固定操作类型、结果类别、耗时档和计数。检查 Uvicorn、stderr、前端控制台、Electron 日志、内存错误缓冲和诊断包，关闭文件日志也须测试。存储与校验错误均不得转为模型请求。

## 4　使用、清理和边界

历史 → 需求评审 → 决策追踪，分列“本次重建”和“本机已确认”。用户主动查阅，不自动填充会前提纲或验收草稿。历史视图标明生效、待复核、被替代、业务撤回、本人撤销及仅剩历史。高风险操作明确后果，撤销确认不删除原话，删会可能连带清除后续修订。即使入口已关，v9 删会也须显示通用连带影响提醒，不借提示泄露其他会议。

来源失效时允许清理。用户必须仍能逐项选择全部存在的关联会议。仅 history 查询及其 revoke、forget 可接受已结束、时间合法但资格已失效的原 live 会议，只显示本人标签、状态与定位，不提供失效原话。遇会议已删应由级联清理。业务流程在元数据损坏、非 live 或时间异常时停止展示和写入。库结构正常时可走第 5 节独立清理，结构损坏时只走受控维护。断开能力不会清空持久数据。

## 5　仅 K8-A 的本机清理例外

这是独立的本人数据清理流程，无业务查询用途。开通条件及双凭据与第 1 节相同。页面无法启动、能力关闭或库结构损坏时保持关闭，不能绕过维护保护。

1. 经受管主窗主动发起 `openCleanup()`，主进程先用原生框明确告知“将跨会议列出本人确认的标签、状态和时间，仅供删除”。默认取消。拒绝时零请求。用户同意后主进程新建随机 32 位十六进制 cleanup_id，在独立可信页中显示。原窗口只收到已关闭或需刷新，拿不到列表、票据或 ID。一次只允许一个清理会话。
2. 专用选择为 `selection={mode:"cleanup",cleanup_id}`。只允许 `/list` 的 `view="cleanup"`，分页与排序同 2.1，禁 meeting_ids、topic 和搜索。响应每链一行，仅限 `{item_ref,labels,state,confirmed_at,state_at}`，另有 epoch 和 next_cursor。item_ref 为服务端随机 32 位十六进制内存引用，绑定本次会话、数据集、epoch 和目标头或归档末版。后端仅查记忆表，禁读转写、会议、标题、说话人和出处。不显示原话、会议信息或记录总数。标签相同且无法辨认时允许取消，禁止自动合并或批量删除。
3. 选中一项后仅可 `/prepare {selection,action:"forget",item_ref,epoch}`，不接收 target、source、labels 或 input_digest。预览只含该行已允许展示的字段和清除后果，不露原会议。再次原生确认后沿用单次 commit 或 cancel，提交复核链身份与状态，清整链和回执，不删原会议，不写删除回执。失联后只能重新授权清理并刷新，不能承诺已删。
4. 服务端以本次首个受信 list 绑定 cleanup_id，120 秒单调期限不续期。票据期限取会话和预览剩余时间较短者。注销通过 `/cancel {selection}` 作废本会话及其未提交引用。换范围、关窗、断开、重启或 epoch 变化须清空界面并失效。拒绝跨会话引用、业务游标、越权操作、detail、result 及其他动作。普通 list 无隐式回退到该模式。K8-B 时不提供上述 IPC 或特殊选择。
