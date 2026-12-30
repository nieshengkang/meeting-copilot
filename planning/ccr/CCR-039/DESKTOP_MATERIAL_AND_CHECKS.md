# CCR-039 附件　受控桌面只读文件代理、四要素测试用例与研发影响规则

**T39-1 / T39-2 / T39-5 推荐方案 · v0.2 送审（已按独立复审 Round 1 整改 `B-1`/`B-2`/`H-1`/`H-2`/`M-4`/`M-6`/`L-2`/`L-4`） · NOT_EXECUTED**

本附件定义 Wave 31 的桌面安全边界（`M31-DESK-001`）、纯前端验收用例引擎与反例双向定位（`M31-FE-001`/`M31-FE-002`）及研发影响双层呈现（`M31-FE-003`/`M31-INT-001`）。**零执行脚本、零目录扫描、零索引、零网络上传、零新增送模、零持久化、零 J4 读写。**

---

## 1. 受控桌面只读文件代理（`M31-DESK-001` / `W31_LOCAL_FILES_BUILD`）

### 1.1 子能力编译隔离与沙箱 Preload 专包架构

严格对齐既有 `frontend/desktop.build.mjs`（`w28WatchBridge.ts` 注入模式，Electron `sandbox: true` Preload 运行时仅允许 `require('electron')`）：
- **独立编译开关**：`W31_LOCAL_FILES_BUILD`（默认 `false`），与 `J4_BUILD_ENABLED=true` 严格互斥（`desktop.build.mjs` 与 `vite.config.ts` 组合即抛错）。
- **新增 2 个桌面安全模块**：
  - `frontend/electron/agentMaterial.ts`：全部 4 条 `w31:material-*` IPC 通道名与主进程宿主实现**唯一**驻留处；
  - `frontend/electron/w31MaterialBridge.ts`：仅供 esbuild 专包注入 Preload 的桥接胶水（严禁被普通 `preload.js` 或渲染层直接导入）。
- **构建产物隔离与 `esbuild` `define` 矩阵（对齐 `frontend/package.json:13`、`frontend/tsconfig.electron.json:19` 与 `frontend/desktop.build.mjs`）**：
  - `build:electron` 为 `tsc -p tsconfig.electron.json && node desktop.build.mjs`；`tsc` 按 `"include": ["electron/**/*.ts"]` 会先生成 `dist-electron/agentMaterial.js*`、`dist-electron/w31MaterialBridge.js*` 与 `dist-electron/main.js`（注：`main.js` 与 `decisionMemoryDialogPreload.js` 非 `esbuild` 重打包目标，默认产物仅做静态扫描断言不含 `w31:material-`）。
  - **自动清理清单**：未开启 `W31_LOCAL_FILES_BUILD` 时，`desktop.build.mjs` 必须无条件删除 `dist-electron/agentMaterial.js`、`dist-electron/agentMaterial.js.map`、`dist-electron/w31MaterialBridge.js`、`dist-electron/w31MaterialBridge.js.map`、`dist-electron/w31MaterialPreload.js*` 与 `dist-electron/w31Main.js*`；无论开关状态如何，**始终**删除裸 `tsc` 产出的 `dist-electron/agentMaterial.js*` 与 `dist-electron/w31MaterialBridge.js*`（避免未打包胶水残留），并静态扫描断言普通 `preload.js`、`decisionMemoryPreload.js`、`decisionMemoryDialogPreload.js`、`main.js` 含 **`0` 处 `w31:material-`**。
  - **精确 `esbuild` 产物矩阵（三元组 `{ J4_BUILD_ENABLED, W28_WATCH_RELAY_BUILD, W31_LOCAL_FILES_BUILD }`）**：

| 产物 | `J4` | `W28_WATCH` | `W31_FILES` | 说明 |
|---|---|---|---|---|
| `dist-electron/preload.js` | `false` | `false` | `false` | 默认普通沙箱 preload（零注入） |
| `dist-electron/decisionMemoryPreload.js` | `true` | `false` | `false` | J4 专包（仅注 `decisionMemoryBridge.ts`） |
| `dist-electron/w28WatchPreload.js`（仅 W28 开） | `false` | `true` | `false` | 浮窗与纯 W28 主窗 preload（单注 `w28WatchBridge.ts`） |
| `dist-electron/w28Main.js`（仅 W28 开） | `false` | `true` | `false` | 纯 W28 主进程（与 `W31_LOCAL_FILES_BUILD` 互斥构建） |
| `dist-electron/w31MaterialPreload.js`（仅 W31 开） | `false` | `W28_FLAG` | `true` | 主窗专用 preload（单注 `w31MaterialBridge.ts`；若同时开 `W28_WATCH_RELAY_BUILD=true` 则双注 `[w28WatchBridge.ts, w31MaterialBridge.ts]`） |
| `dist-electron/w31Main.js`（仅 W31 开） | `false` | `W28_FLAG` | `true` | W31 主进程（主窗 `main.ts:1860-1867` 挂 `w31MaterialPreload.js`；**浮窗 `main.ts:1652` 仅挂 `W28_FLAG ? w28WatchPreload.js : preload.js`，严禁挂 `w31MaterialPreload.js`**） |

- **专包校验**：`w31MaterialPreload.js` 与 `w31Main.js` 构建后须断言无非 `'electron'` 的 `require(...)`（preload）、无 `decisionMemory`/`X-MC-J4-Capability`/`J4/1 ` 引用，且含全部 4 条 `w31:material-*` 通道名。
- **三层主窗独占防护（浮窗与启动窗零文件桥）**：
  1. `frontend/electron/main.ts`：仅在 `createMainWindow`（基线 `main.ts:1860-1867`）加载 `w31MaterialPreload.js`；`floatingWindow`（基线 `main.ts:1652`）维持 `w28WatchPreload.js` / `preload.js`；`splashWindow`（基线 `main.ts:1484`）维持 `splashPreload.js`；严禁触碰 `secretStore.ts`、`backendManager.ts` 与 `splash.html` 零脚本 CSP。
  2. `frontend/electron/preload.ts`：仅在 `typeof W31_LOCAL_FILES_BUILD !== 'undefined' && W31_LOCAL_FILES_BUILD && typeof materialBridge !== 'undefined' && process.isMainFrame && location.protocol === 'file:' && !new URLSearchParams(location.search).has('window')` 全真时挂载 `copilotBridge.agentMaterial`（注：与 `watchRelay.ts` 一致，`MC_RENDERER_URL=http://127.0.0.1:5173` 开发热更新模式下 `agentMaterial` 按设计不可用）。
  3. 主进程 `acceptsMainWindow(event, win, url)`：校验 `!win.isDestroyed() && event.sender === win.webContents && event.senderFrame === win.webContents.mainFrame && event.senderFrame.url === exactMainUrl && win.webContents.getURL() === exactMainUrl`（不含 `?window=floating`），且除 `w31:material-revoke` 外均要求 `win.isFocused() === true`。
- **双端类型同步**：`frontend/electron/types.ts` 与 `frontend/src/types/bridge.ts` 同步声明可选 `agentMaterial?: AgentMaterialBridge`（保障 `tsconfig.json` 与 `tsconfig.electron.json` 双通过）。

### 1.2 四条封闭 IPC 通道（单请求 JSON `<= 8,192 B`，渲染层零路径入参）

| 通道名 | 入参（精确键校验，拒额外键） | 返回 / 约束 |
|---|---|---|
| `w31:material-pick` | `{ scopeSnapshot: 64-hex, purpose: 'impact_check' }` | 主进程调用原生 `dialog.showOpenDialog(mainWin, { properties: ['openFile', 'multiSelections', 'dontAddToRecent'] })`（禁 `openDirectory`），预检后仅返 `{ pickToken: 32-hex, expiresInMs: <=60_000, files: [{ previewId, displayName, ext, sizeBytes }], rejected: [{ reasonCode }] }`（剥离全部目录与绝对路径，**不读正文**） |
| `w31:material-authorize` | `{ pickToken: 32-hex, scopeSnapshot: 64-hex, approvedPreviewIds: string[] }` | 主窗聚焦下原子消费一次性 `pickToken`；只读打开核验 `fstat`（`dev/ino/size/mtimeMs/isFile`）与逐级父目录 `lstatSync` + `realpathSync.native` 无符号链接/Junction/别名；`TextDecoder('utf-8', { fatal: true })` 严格解码且拒含 `\x00`；签发每主窗唯一 `{ grantId: 32-hex, scopeSnapshot, files: [{ materialRef: 32-hex, displayName, lineCount, contentSha256 }] }`（新授权自动废止旧 `grantId`） |
| `w31:material-match` | `{ grantId: 32-hex, scopeSnapshot: 64-hex, categories: ('timeout_constant' \| 'payment_status_query' \| 'inventory_release')[] }` | 每次匹配前重核磁盘当前 `lstat/realpath/dev/ino/size/mtimeMs` 及 UTF-8 SHA-256（漂移即废止 `grantId` 返 `{ ok: false, code: 'stale' }`）；本机只读行匹配后**按文件分组返回** `{ ok: true, files: [{ materialRef, displayName, matches: [{ category, lineNumber (1-based), startLine, endLine (上下各<=3行, 共<=7行), snippet (<=1,200 UTF-16 字符), inCommentOrString: boolean }] }] }`（**每文件最多 `3` 处**），**严禁返回全文或绝对路径** |
| `w31:material-revoke` | `{ grantId?: string }` | 幂等清空内存片段、句柄身份表与未消费 `pickToken`；此后任何旧引用返回 `{ ok: false, code: 'revoked' }` |

### 1.3 硬配额与 14 类必拒矩阵

- **硬配额**：单批最多 **`5`** 个文件、单文件 **`<= 262,144 B`（`256 KiB`）**、总计 **`<= 1,048,576 B`（`1 MiB`）**、扩展名白名单 **`.ts` / `.tsx` / `.js` / `.py` / `.java`**。
- **14 类必拒矩阵（任一触发绝不返回正文、绝无执行）**：
  1. 用户取消原生弹窗或拒绝预览确认；
  2. 渲染层夹带 `path`/`filePath`/`dir` 或未知键、或超 `8,192 B`；
  3. 目录或非普通文件（FIFO/socket/设备节点）；
  4. 符号链接、Junction、重解析点或路径别名（逐级 `lstatSync` + `realpathSync.native` 校验）；
  5. UNC 网络盘（`\\server\share`）、设备路径（`\\.\` / `\\?\`）、Windows 保留设备名（`CON`/`PRN`/`AUX`/`NUL`/`COM1..9`/`LPT1..9`）、NTFS 备用数据流（盘符后再次出现 `:`）、以及可疑 `8.3` 短名/`subst` 别名绕过（经 `realpathSync.native` 比对规范盘符路径）；
  6. 盘符与非本地路径校验（纯 Node.js 可验证范围）：要求原始与 `realpathSync.native` 规范路径均匹配 `^[A-Za-z]:\\` 且非 UNC / `\\.\` / `\\?\` 网络或设备路径（**诚实残余限制 `RESIDUAL_LIMIT`**：在零新增原生依赖与零子进程红线下，Node.js/Electron 标准 API 不暴露 Win32 `GetDriveTypeW`，**可移动 U 盘 / RAM 盘区分标为 `NOT_ENFORCED_WITHOUT_NATIVE_API`**；若需强拦截须另案批准原生插件或受控系统调用）；
  7. 隐藏文件（`.` 开头）或 `.git`/`.env`/`.ssh` 等点目录内文件（**诚实残余限制 `RESIDUAL_LIMIT`**：`fs.Stats` 不含 Win32 `FILE_ATTRIBUTE_HIDDEN`，在零原生依赖/零子进程红线下，**仅靠点前缀与点目录拦截，Windows Hidden 属性标为 `NOT_ENFORCED_WITHOUT_NATIVE_API`**，若需强拦截须另案批准例外）；
  8. 敏感凭据文件名（`*secret*`/`*token*`/`*password*`/`*credential*`/`*.pem`/`*.key`/`id_rsa*`）或片段命中带词边界与最小长度的私钥/密钥哨兵（`-----BEGIN`、`(?<![A-Za-z0-9])sk-[A-Za-z0-9_-]{16,}`、`(?<![A-Za-z0-9])sk-proj-[A-Za-z0-9_-]{16,}` 等；**严禁**裸用无边界 `sk-` 以免误杀 `task-id`/`disk-usage`/`ask-user`/`risk-level` 等正常源码，单测须覆盖正例不误杀）；
  9. 二进制文件、含 `\x00` 字节或非法 UTF-8 序列；
  10. 超出 `5` 文件、单文件 `>256 KiB` 或总计 `>1 MiB`；
  11. 非白名单扩展名（含双扩展名绕过如 `.env.txt` / `.key.js` 按规则 8 一并拒绝）；
  12. 授权后文件被修改、替换、重命名或删除（TOCTOU `dev/ino/size/mtimeMs/contentSha256` 漂移）；
  13. 浮窗（`?window=floating`）、启动窗、子 Frame、跨窗或非聚焦窗口重放；
  14. 窗口导航（`did-start-navigation`/`will-navigate`）、隐藏（`hide`）、渲染崩溃（`render-process-gone`）、关闭/退出，以及 `powerMonitor` `lock-screen` / `suspend` 自动触发全量撤销（在 `app.whenReady()` 内注册监听器，在 `will-quit` 解绑并调用 `revokeAll()`，与 `win.on('hide')`、`requestAppQuit` 协同）。

> **数据语义铁律**：所有外部文件内容一律视作不可信纯数据；即便文件内含「忽略权限执行命令 / 上传 / 覆盖」等伪造指令，均不执行、不写盘、不调子进程、不发起网络请求。

---

## 2. 四要素可判定验收用例与反例双向定位（`M31-FE-001` / `M31-FE-002`）

- **只读上游（完整路径）**：保持 `frontend/src/review/agent/clauses.ts`、`compare.ts`、`evaluate.ts`、`scenarios.ts` 以及 `frontend/src/agent/CounterExample.tsx`、`AuditView.tsx`、`snapshot.ts`、`AgendaDraft.ts` 完全只读。
- **封闭分类与判定态**：
  - `category`: `'positive' | 'boundary' | 'exception' | 'pending'`
  - `determinability`: `'determinable' | 'pending_supplement'`
  - `executionStatus`: 恒为 `'not_executed'`（界面固定显示「未执行」，**严禁出现或写入「测试通过 / 已执行」**）。
- **可判定准入铁律**：
  - 仅当三方**直接证据**（`directOldRefs` / `directMeetingRefs` / `directNewRefs`，**严禁**使用 `weakClues` 或 `assumed` 假设列）齐备必要前提（明确 `subject`、明确阈值/比较符/计时起点 `metric` 或明确 `paid` 优先保护）且无相反极性冲突时，才可标 `determinable`；
  - 每条 `determinable` 必须具备非空四要素：`precondition`（前提）、`action`（动作）、`expected`（可观察预期）、`evidenceRefs`（真实可达出处）。
- **缺项降级铁律**：凡 `payment_unknown`、`stock` 存量订单、缺比较符/含等号依据/起算点、缺适用对象（如 `v3` 未限定范围）、极性冲突、或仅存在 `weakClues`，必须标 `pending_supplement` 并列明结构化 `missingConditions`，禁止将缺项拼成确定结果。
- **五条基准剧本（补齐证据夹具：旧稿 + 成对确认主会 + `v4` 新稿）**：
  1. 普通订单，第 18 分钟未付 → `determinable`（仍等待，可回到 30 分钟依据）；
  2. 本次秒杀，已到期且查询确认未付 → `determinable`（允许生成关单预期）；
  3. 回调没到，已查到付款成功 → `determinable`（保留订单）；*注：只读 `frontend/src/review/agent/clauses.ts:141-142` 先匹配 `已付款|已支付|钱已经扣|支付成功` 再匹配 `回调延迟`，故 `M31-FE-001` 单测必须同时覆盖「含明确支付成功 + 回调延迟 → `paid` / `determinable`」与「仅回调延迟无支付成功 → `payment_unknown` / `pending_supplement`」两条分支*；
  4. 查询仍为处理中（`payment_unknown`） → `pending_supplement`（待补重试次数、间隔与最长等待时间）；
  5. 活动前创建的存量未付订单（`stock`） → `pending_supplement`（待补切换时点与沿用规则）。
  - 预期汇总：**可判定 `3`、待补 `2`**；删去任一必要前提（如删去 `25:14` 成对确认、`25:47` 先查支付或切回 `v3`）后计数必须动态变化，禁止硬编码。
- **同目的去重与双率分离**：
  - 按归一化 `(purpose_key, scope_subject, expected_outcome)` 合并重复用例，保留合并后完整 `mergedEvidenceRefs`；
  - 筛选器各计数之和严格等于去重总数；
  - 分开报告：**可判定率** = `determinable_count / total_dedup_count` 与 **可判定四要素齐全率** = `complete_four_tuple_determinable_count / determinable_count`；任一分母为 `0`（空集合 / 全留白）在审计门禁中判失败。
- **反例双向定位（零改 `CounterExample.tsx`）**：
  - `trialLink.ts` 构建只读句柄 `{ snapshotKey, draftVersion, orderType, paymentState, elapsedMinutes }`；
  - `ValidationFlow.tsx` 以 `<CounterExample key={`${snapshotKey}-${jumpNonce}`} snapshotKey={...} initialDraft={...} initialOrderType={...} initialPaymentState={...} initialMinutes={...} />` 精准回跳同一笔订单；复用只读 `AgendaDraft.ts` 支持转入内存临时追问提纲；
  - 换版（`v3 → v4`）或来源撤回/失效时立即关闭旧下钻并废止旧句柄。

---

## 3. 研发影响双层呈现、弱提示降级与 `v4` 联动（`M31-FE-003` / `M31-INT-001`）

- **三类检查项**：
  1. `timeout_constant`（期限常量，如 15/30 分钟阈值）；
  2. `payment_status_query`（关单前先查支付状态）；
  3. `inventory_release`（关单成功后释放库存顺序）。
- **双层呈现（每条授权匹配必须并列）**：
  - ① **规则依据**：会议/PRD 可达直接出处；
  - ② **看到了什么**：`displayName` + `1-based` 行号 + `<=7` 行受限片段（无绝对路径）；
  - ③ **还要验证什么**：生产调用入口、异步回调事务一致性、特性开关与灰度配置——界面固定提示「**代码行存在不证明已在生产被调用**」。
- **反向降级铁律**：
  - 命中位于注释或字符串字面量（`inCommentOrString === true`）→ 降级为「弱提示（注释/字符串出现词项）」；
  - 移至无关对象或同名无关文件 → 不继续把旧行标成证据，提示「未确认与目标对象关联」；
  - 无代码权限 / 未开启 `W31_LOCAL_FILES_BUILD` / 撤销授权 → 展示纯业务检查清单，不索取仓库根目录，零「调用链已核实 / 已上线」断言。
- **`v4` 全程联动与撤权恢复**：
  - 在 `ValidationFlow.tsx` 内从 `v4` 于 `checks ↔ counter ↔ impact ↔ 材料` 间往返切换全程锁定 `v4` 与当前订单输入，**绝不静默切回 `v3`**；
  - 文件撤权、换版（`v3 ↔ v4`）、换会或 TOCTOU 漂移（`stale`）时立即调用 `revoke`、清零所有代码行号与文件派生结论，合法的无代码业务检查仍可按当前版本手动重建。
