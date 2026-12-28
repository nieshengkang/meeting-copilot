# 07 · Wave28 本机准备任务与双窗合同 v0.1

2026-12-28 · CCR-035 · 技术条款已签审，限隔离构建。I 批未接入正式服务或桌面。

在已签候选构建中，原 127.0.0.1 随机端口仅向持有 X-MC-Token 的客户端提供 /api/v1/agent。能力探测不披露路径、来源或令牌。任务另绑定 X-MC-Agent-Session 和操作代次。POST 携带 generation，任务查询和释放使用 X-MC-Agent-Generation。仅候选预检允许这两个新头。会话与任务不持久化，不开放任意工具或节点名。仅客户端主动选取一场已结束的 live 作为历史资料。本次操作 30 秒、等待 120 秒，重启不恢复。新操作不延长旧授权。出错仅有固定码和消息，不含原始输入。完整字段、失效和终止规则以同版 07 为准。

## 规范性附件

下列本仓库附件按本版锁定，审批后与本合同同为规范。送审时点的状态说明仅作历史记录，执行范围以[逐项批准](../../planning/progress/2026-12-28/wave28/AUTHORIZATIONS.csv)为准。所有哈希使用 LF 行尾 UTF-8。

- [openapi.json](../../planning/ccr/CCR-035/openapi.json)　SHA-256 `b8cbbf86b86565f89dfb1df7c7753fb3351ea83d705611dd068910aaa2e11121`
- [HTTP.md](../../planning/ccr/CCR-035/HTTP.md)　SHA-256 `930f8fa519bf9f85820120c6798f9923b3b22880c59a958e2028633741be299c`
- [RUNTIME.md](../../planning/ccr/CCR-035/RUNTIME.md)　SHA-256 `4cea44795f1a53b9825a444a05cb4473612da802619ce78dde7b6ec2bf00d6d0`
- [LIVE.md](../../planning/ccr/CCR-035/LIVE.md)　SHA-256 `0e360417597ceffb37cb6544a8227b14900caecabfa0268ad2f0ecc609f9bd2d`
- [wire-examples.json](../../planning/ccr/CCR-035/wire-examples.json)　SHA-256 `b240be2239d043827690edf39ffc621f4ad7eb8c8c22f37dabfbee65e1e6475e`
- [source-vectors.json](../../planning/ccr/CCR-035/source-vectors.json)　SHA-256 `847d63c6765e26f0fe8edb212af42f9c25b41e6e3733f4d36f518dd8cc250b85`

## 操作及封闭数据类型

| 方法 | 路径 | 请求 | 成功响应 |
|---|---|---|---|
| GET | `/api/v1/agent/capabilities` | 无 | 200 Capabilities |
| POST | `/api/v1/agent/tasks` | Create | 201 Created |
| POST | `/api/v1/agent/tasks/{task_id}/candidates` | Candidates | 200 Submitted |
| GET | `/api/v1/agent/tasks/{task_id}` | 无 | 200 Status |
| DELETE | `/api/v1/agent/tasks/{task_id}` | 无 | 200 Released |
| POST | `/api/v1/agent/tasks/{task_id}/resume` | Resume | 200 Resumed |
| POST | `/api/v1/agent/tasks/{task_id}/cancel` | Cancel | 200 Terminal |

## 身份、重放与清退

先验原令牌，再验 X-MC-Agent-Session 和 generation。只允许 prepare，主会范围与有序定稿完整摘要在两端复读。等待票据只向本会话返回，不得在日志或图状态存正文。单次恢复原子消费，过期、变更、切会、取消与退出立即失效。终态只保留最多 30 秒的无内容标记，释放后无恢复。错误消息固定、details 为空，拒绝非法路径与非许可字段。字段、封闭 DTO、时序和资源上限以锁定的 OpenAPI、HTTP 和 RUNTIME 同时约束。

## 窗口中继

仅本次签审的定向桥。新增 WS、持久化、任意 IPC 转发、跨窗口自动授权均禁止。无可用中继时保持原浮窗和原结束路径。

**构建隔离。** `W28_AGENT_BUILD` 和 `W28_WATCH_RELAY_BUILD` 均为受控构建布尔常量，默认 `false`，后者必须依赖前者。`scripts/build-win-installer.ps1` 只在获准的隔离产物构建中统一传入。`frontend/vite.config.ts` 固化渲染端开关。`frontend/desktop.build.mjs` 必须同时校验由 `tsc` 输出的主进程和由 esbuild 打包的沙盒 preload，不能只给 preload 注入开关。普通包不注册中继、不暴露桥、不残留候选打包产物，J4 的专用 preload 与权限不复用。禁止通过运行期环境变量、URL、命令行或开发者控制台打开。候选主窗还须按 [HTTP 能力](../../planning/ccr/CCR-035/HTTP.md) 确认本次服务可用，不能从 REST 取得窗口权限。

**身份。** [Electron 主进程](../../frontend/electron/main.ts) 只接受当前持有的 `mainWindow` 与 `floatingWindow`，校验 `event.sender === win.webContents`、`event.senderFrame === win.webContents.mainFrame`、顶层文档代次、主帧 URL 和 `getURL()`。精确匹配受控构建的本地 `dist/index.html`，只有浮窗带唯一查询 `window=floating`。拒绝子帧、其他页面、隐藏浮窗、销毁中窗口、开发服务器和额外参数。转发前再次校验收件帧和代次。参照 [accepts](../../frontend/electron/decisionMemoryDesktop.ts) 的对象校验，不能依赖 J4 身份或能力。沿用隔离上下文、沙盒、禁用 Node 与浮窗防共享设置。认证的是应用窗口，无法证明受控渲染进程内每次点击都出自本人。浮窗不能凭消息启用本人通道、改结论、持久化、调用模型或停止会议。

**窄接口提案。** `window.copilotBridge.watch` 只向受控主帧暴露下列具名方法和退订函数。[preload](../../frontend/electron/preload.ts) 不暴露原始 IPC 事件、任意目标、通道、令牌或可转移句柄。桌面主进程只保留当前绑定元数据，不缓存投影正文。仅主窗归并，浮窗已有自己的会议连接，不运行第二套关注计算。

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
