# T35-3　Wave28 本机接口、材料一致性与桌面客户端

[CCR-035](../CCR-035-wave28-agent-contract-draft.md) · [OpenAPI 3.1](openapi.json) · [34 个报文样本](wire-examples.json) · [8 份跨端向量](source-vectors.json) · [运行时](RUNTIME.md) · [现场交接](LIVE.md)

**技术送审 v0.1**。仅支持 kind=prepare。候选图挂在现有 FastAPI 进程。仅显式选择前会时执行准备图。手填不创建历史任务。会中处理只在桌面，不会按发言触发任何图请求。新增字段和路径经 G-DOC 核准后方可实现。

## 1　能力与归属

- 仅 127.0.0.1 原随机端口。既有 [require_auth_token](../../../backend/app/core/security.py) 校验 X-MC-Token。未授权包不注册任何 agent 路由，路径不可达。候选包由 [main](../../../backend/app/main.py) 条件装配，图不可用时禁止回退模拟。普通包前端不做探测，候选包只先探测能力，服务端未返回匹配版本时不读材料、不显示可用入口。中继另核本机构建，不能从 HTTP 获取文件或浮窗权限。
- GET /api/v1/agent/capabilities 仅返回可用版本 w28.1、prepare=true、watch=true、max_topics=6。图启动失败返回 503 或未注册时 404。入口由桌面受控构建位和服务能力交集决定。无新增健康白名单、WebSocket 消息、会议信息字段或外部服务。
- 主窗在每次进入准备工作区时用系统安全随机源生成独立 16 字节 X-MC-Agent-Session，编码 32 位小写十六进制，内存持有。六个任务操作均必带。GET 与 DELETE 另带 X-MC-Agent-Generation 十进制正整数，其余通过请求 JSON 传 generation。仅候选构建扩现有 CORS allow_headers 两项，不扩 Origin 和方法。路径无授权凭据，令牌、会话值、暂停引用、正文、摘要均不进入 URL、日志、分析及持久存储。候选在 main.py 设置 Uvicorn 访问日志过滤，将任务号和原始路径统一替换成路由模板，连同无效路径和 query 一起遮蔽，不能影响原接口。清理请求完成或发出后销毁原会话。
- 这是受信任桌面内部的关联与防串用机制。共享本机 token 的持有方具备既有读取权限。随机会话值本身不能证明 Electron 身份，禁止据此授权 J4、上传、代码读取、复制或持久化。若要求抵御已完全控制渲染端的客户端，须另审独立主进程证明。中继身份由主进程核实，与 REST 无关。
- 仅受控 [LocalCoreApiClient](../../../frontend/src/services/apiClient.ts) 复用私有 request、原 token、no-store 与现有错误解析。内部 options 仅增两个命名参数，禁止公开任意 header 覆盖。所有响应为 JSON，Cache-Control: no-store，返回 200 或 201，包括 DELETE。数据入口逐字段校验，不信任 TS 断言。请求失败必须中止依赖界面。
- 实现候选前缀的独立请求处理。先鉴权，再验会话、输入、归属及代次。禁止依赖 FastAPI 默认 422 回显非法输入、loc 或验证器消息。候选专用 ASGI 层放在合法 CORS 预检之后、路由匹配之前，覆盖整个 /api/v1/agent 路径段。除不处理业务的合法预检，先验令牌再检查规范路径与方法。已鉴权但不匹配的方法、路径和尾斜杠统一 404 NOT_FOUND，禁止自动 307、默认 405 或处理请求体。再由受控 Request 解析层限量读 JSON，仍保留路由鉴权依赖。所有失败响应同样 no-store。仅允许规定的方法和字段，POST 需 application/json UTF-8，拒绝重复 JSON 键、非法 Unicode、压缩体、类型转换、未知字段和未约定 query。按实际流累计 64 KiB，超过立即停止。GET 与 DELETE 禁止正文。失败不持久化原始请求。

## 2　六个任务操作

路径相对 /api/v1/agent。精确类型、长度与封闭字段见 openapi.json。全流程首例见 wire-examples.json 前八条。所有时长从服务端单调时钟计算。

| 操作 | 入参与合法状态 | 成功语义与并发 |
|---|---|---|
| POST /tasks | Create。request_id、kind、generation、单一 scope、snapshot | 校验历史选区，独立重读摘要一致后登记，201 Created / RUNNING。只接受前端的输入摘要，不采用客户端自称已核验的结果 |
| POST /tasks/{task_id}/candidates | Candidates。仅 RUNNING 且未接收过该次提交 | 复核来源并验证有序引用。空数组直接 200 DONE。非空同步到 WAITING_INPUT，返回 Submitted，不返回题干或暂停引用 |
| GET /tasks/{task_id} | 无请求体 | 200 Status。仅等待态返回 pause_id、remaining_ms 和 slots。轮询不刷新期限、不换号。前台最多每 500 ms 一次，切到后台停止轮询，回到前台先复核 |
| POST /tasks/{task_id}/resume | Resume。等待中、同一 generation、snapshot、pause_id、所选有序槽号 | 非空先预验，再重读，复读完原子比较、认领与占位，最后提交前复核取消位与截止时间。空选只需验证请求和票据，原子撤销至 CANCELLED。有效选择同步达 DONE，**仅当次响应**返回 selected_slots。超时或丢回包只可重新选题，禁止从终态套回题干 |
| POST /tasks/{task_id}/cancel | Cancel。本人任务任一态 | 200 Terminal。先设置撤销栅栏，取消等待和计算。已终结返回既有终态，不覆盖先前结果。并发完成已先提交时 UI 仍以本地作废代次拦截 |
| DELETE /tasks/{task_id} | 无请求体 | 取消未完成操作，幂等清除，200 Released。授权匹配的重复释放在终态保存期返回相同结果，清退期后统一 404，客户端当作无可用任务 |

**防重和边界条件**

1. generation 取 1～2,147,483,647。主窗单调递增，耗尽后重建会话。只接收当前会话代次，切换材料先作废本地旧代次，再发取消与释放。同一工作区更高代创建先废旧任务。运行器保留每主窗一运行位和一等待位上限，工作区使用更严格的单代规则，不依靠外部提交的会话数放大容量。单进程最多 2 个活跃图。请求 ID、任务 ID、暂停引用各自独立生成，不复用为 thread_id。
2. 创建幂等键由会话和 request_id 组成。并发相同参数共用创建结果，仍在 RUNNING 且未提交时重放原 201。若已推进只报 409，不回放历史结果。同键异参、同代不同键或重复 candidates/resume 均拒绝。终态保留最小去重元数据最多 30 秒，随后不保证创建重试幂等，客户端禁止自动重放。单进程建议最多 64 条终态和去重记录，超限拒新，不提前驱逐有效记录。
3. 每次主动操作限 30 秒。第一次从选定来源开始到 WAITING_INPUT 或空结果，包含选区读取、计算、传输、复读。服务端从收到创建起也独立计时，轮询和候选提交不重置。暂停最多 120 秒，剩余为零先使任务过期。恢复另计 30 秒。桌面先到截止时作废代次并清理。超时后的同 ID 结果无法激活界面。
4. 所有者与任务 ID 不匹配一律 404。存在且属本人但代次、等待引用或阶段错误返回 409，不消耗有效旧请求之外的其他许可。合法恢复请求复读不通过时以原子比较将同代仍待审的任务置为 STALE。取消、删除、过期、退出优先于尚未提交的结果。终态只保留可查询的有界标记，检查点、候选、引用和暂停凭据立即清除。
5. 状态响应不得携带生成文本或任意服务端指令。桌面只允许把本次重新核验成功的候选题干带入本场。若没有历史候选，仍允许本人手写，0 项可以开会。

## 3　唯一可复读的历史选区

Wave28 每次准备只取本人点选的一场已结束 live，offset 必须为当前所选分页的 50 倍数。没有主会的将来时数据，不查 prior、文档、纪要、MCP、历史问答、J4 或本会。跨多会关系仍留 Wave30。选择后明确告知会读取该次历史定稿。D03 的“我的定稿”只适用本次进行中的会议，不借历史上下文补全当前缺失的本人发言。

**两端读取步骤一致**

1. 在 app 入口注入 [V1EnhService.list_meetings](../../../backend/app/domain/v1enh/service.py) 与 [RealtimeService.list_meeting_utterances](../../../backend/app/domain/realtime/service.py) 两个公开只读能力。只读指定页 limit=50、offset 原值，验唯一匹配、标题、状态、起止时间、句数。与桌面已选元数据及 [sources.ts](../../../frontend/src/review/sources.ts) 资格检查一致。要求带时区、开始 ≤ 结束 ≤ 当前时间，句数 1～6,000。偏移失效或移到另一页要求重选，不扫描。
2. 仅读该会议的完整定稿，逐句检查 meeting_id、唯一 utterance_id、speaker_id 和名称、channel 限 loopback/mic、时间非负安全整数且 end_ms ≥ start_ms、正文字符串。按 UTF-16 码元累计 ≤240,000。转写数量与元数据完全一致，复查同一分页元数据。删除、重复、非法时间、未来、回放、无效字符串或显式 is_mock=true 全部拒绝。现行 UtteranceView 未提供每句可信的 is_mock，缺字段仅沿用历史评审资格，不能据此签发真实来源证明。合成库的 live 字段只作工程夹具。
3. 现有 [转写 GET](../../../backend/app/api/routes_realtime.py) 和后端服务均全量返回，前置数量门槛先拦截，累计字符数只能读后核。保留仓库返回顺序，即 start_ms、created_at、rowid 升序。禁止按 ID 或本地语言排序。身份校验采用序号、说话人 ID、通道和结束毫秒等完整投影。created_at 只通过既有返回顺序生效，无需改共享 MeetingUtterance 类型。排除头像颜色与置信度等展示字段。因此仅颜色变化应保持有效，换人同名、同毫秒换序、换通道与正文变化必须失效。
4. 旧 checkSnapshot 只比较已有展示投影。新增 agent 只读适配器从同一次原始读取构造下列投影和 Worker 的 ReviewSnapshot，不准拼接两次不同来源。保留未改动的旧评审路径。在创建、提交候选、恢复前双方各自复读并核对原摘要，桌面收到结果及用户点「带入本场」、将历史题干交给临时册之前再次复读。两进程之间不宣称事务一致。任一侧发现改变就隐藏候选、取消图并要求重选。

**摘要规范**

```text
["w28.1",[id,title,status,source_mode,started_at,ended_at,utterance_count],
 [[utterance_id,meeting_id,speaker_id,speaker_name,channel,start_ms,end_ms,text], ...]]
```

按给定的嵌套数组形状序列化。字符串不修剪、不归一化、不改变 CRLF，拒绝孤立代理项。整数不含浮点或布尔。TS 用 JSON.stringify 加 TextEncoder，Python 用 json.dumps(ensure_ascii=False, separators=(',', ':'), allow_nan=False) 后取 UTF-8。禁止 BOM 与额外空白。标准 SHA-256 小写 hex 只用于比对变化，不能替代权限。基准向量指纹 9793151f014aa2cf98db14eddd183b1d5559ce525a05c60d11edeccbd5a752c7。双端均须复现八项，任一不一致不得启动复核图。向量为合成输入，真实指纹不得落盘。

## 4　题目和引用

- 使用 [报告](../../../frontend/src/review/report.ts) 中 decisions.brief 的语义与 [prepare](../../../frontend/src/review/decisions.ts) 顺序。主会为用户选中的那场历史会，prior 与 documents 为空，topic 为空串。先分歧、明确未决、撤回或变更待核、复核旧结论，分别映射 disagreement、pending、revisit、recap。按现有顺序去重最多六项。旧 Finding 没有稳定业务 ID。Wave28 适配层需用结构化生成分支给出分类，不能依据显示字符串猜测。允许为既有纯函数增加内部可选返回元数据，原报告、导出、MCP 及对外类型必须保持原样，留等价测试。
- 每个 slot 取 1～6 连续升序且不能重复。引用按 Finding.sourceIds 的顺序去重，逐条匹配唯一整句。row 是 0 基序号，utterance_id 需与该行精确一致。每题 1～32 个出处。不能截断证据或无声丢题。超限、错误引用或重复槽位整批拒绝。不同问题可以引用同一句，不能把槽号当永久议题编号。选择列表必须是这次候选的有序子集。
- 候选短题只从本地允许表取业务对象、动作与限定词。首批沿用 LIVE 的订单词表，按四类固定模板提问，如“普通订单的付款时限是否调整？”。禁止拼接 Finding 的 title、detail、before、after、整句 subject 或截取原文。无法唯一归属、命中敏感哨兵、与整句相同或同题干指向不同对象时，禁止自动填入。显示空题待本人手填，手填与旧证据脱钩，不能按旧槽恢复。图只接收有安全题干的候选，过滤后重排槽号，明确列出未自动带入的数量。
- 图只验证引用及流程有效，不验证语义正确。客户端用同版本 Worker 重算并比对题目、类别和有序来源。复核旧结论只以问题呈现，不能预设为本会结论。题干须显式确认，用户编辑后标为本人手填并去掉历史绑定，不可沿用旧出处。最终交给本场的是最多六条简短题干和临时身份，禁止夹带历史原文、前会结论、摘要或模型提示。界面未明确选择的题绝不带入。
- 运行时和历史图之间无常驻连接。手填、取消、超时或无候选均不得阻断开始会议。历史失效时禁止将原候选静默转手填。带入临时册之前的历史复核若失败，展示清楚原因并允许继续无历史题的原有开会操作。临时册不保留前会 ID 或原文。新会议开始只绑定内存代次，不再读历史或等图。

## 5　错误与退路

沿用 [error_payload](../../../backend/app/core/errors.py) 外壳。仅固定 code、短消息、details={}。候选实现可用局部响应工厂，避免向全局错误枚举和旧 handler 添隐性行为。依赖异常只记录无内容的分类计数，原消息、栈参数和请求输入不得进入诊断。默认包未挂路由时保持框架原 404，受控客户端视为无能力。

| HTTP | code | 行为 |
|---|---|---|
| 401 / 404 | UNAUTHORIZED / NOT_FOUND | 终止本页可用性或撤下失效任务，不能枚举他人任务 |
| 409 | AGENT_CONFLICT / AGENT_STALE | 冲突不重复推进。过期来源撤下全部派生内容并重选 |
| 410 | AGENT_EXPIRED | 暂停已过期，不补签，不自动续期 |
| 413 / 422 | AGENT_TOO_LARGE / VALIDATION_ERROR | 超预算停止，参数不合法整单拒绝 |
| 429 | AGENT_CAPACITY | 不排队、不回退模型，用户可取消已有任务后重试 |
| 503 / 504 / 500 | AGENT_UNAVAILABLE / AGENT_TIMEOUT / INTERNAL_ERROR | 撤销本次，明确不可用，既有会议和停录路径照常 |

**协议验收**　在请求体不合法且无令牌、伪造会话、同代并发、关闭中恢复、晚到变更、取消丢包、热重启、假开关和异常日志中复核上表与零正文泄露。OpenAPI 的结构校验不能替代页内唯一、网关前置、完整引用和权限时序测试。
