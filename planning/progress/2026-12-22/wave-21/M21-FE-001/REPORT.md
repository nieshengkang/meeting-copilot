# M21-FE-001 所有实时监听入口统一授权 — 执行报告

- **日期**：2026-12-22 · **工作组**：B · Frontend / Electron
- **任务卡**：[planning/issues/wave-21/M21-FE-001.md](../../../../issues/wave-21/M21-FE-001.md)
- **基线**：`develop@f337d8ef4e4995e7bf1d3b5c95e8f0ea6e925fb9`（v1.12.2，Schema v7）
- **候选**：当前工作区（未提交；按指令不 commit / 不 push）。`git diff` 只含本卡列出的文件 + 他人既有工作区改动
- **依赖与裁决**：M21-OPS-001 已记录（原工作区 node_modules 缺 `electron-updater`，typecheck 的 TS2307 属环境偏差，非本卡缺陷）；D2 未裁决 → 不新增 IPC、不持久化授权，只做现行契约内「主窗口统一确认」的入口收敛

## 1. 改动文件

| 文件 | 改动 |
|---|---|
| `frontend/src/stores/meetingStore.ts` | 新增一次性开始意图通道（`START_INTENT_STORAGE_KEY` / `START_INTENT_ACK_STORAGE_KEY` / `START_INTENT_TTL_MS`，`issueStartIntent` / `readStartIntent` / `clearStartIntent` / `writeStartIntentAck` / `readStartIntentAck`）；新增 `startRequestPending` 防重锁（`requestStartListening` 的 meetingState / pending / privacyModalOpen 三重守卫；`confirmPrivacyConsent` 仅 `privacyModalOpen` 时可执行；`handleStatusEvent` 清锁；sendControl 抛错回滚锁）；`confirmPrivacyConsent` 双击只发一次 |
| `frontend/src/App.tsx` | 新增并导出主窗口统一开始入口 `requestStartFromMainWindowEntry()`（读取主窗口的 selectedKbIds / meetingTitle / micEnabled / runtimeProfile / settings 就绪与同意状态，production 带 `source_mode: 'live'`，未初始化 kbScope 拒绝并给原因）；新增 `handleStartIntentFromMainWindow(raw)` 消费悬浮窗意图并回写 ack；`onGlobalAction('toggle-recording')`（托盘 + 全局快捷键同一路径）改走统一入口；新增主窗口 `storage` 事件监听（仅主窗口，`isFloating` 时 return）消费 `mc.meeting.startIntent` |
| `frontend/src/components/meeting/FloatingOverlayView.tsx` | 删除原 272 行直接 `sendControl('start', {...})` 的绕过分支。`meetingState === 'idle'` 时只 `issueStartIntent('floating')` → 调现有窗口动作 `setFloatingWindowOptions({ open: false })`（main.ts 该分支内建 `focusMainWindow()`）→ 800ms 无 ack 时 toast 提示「主窗口未响应/不可用」；不再读取悬浮窗自己独立的 meetingTitle / selectedKbIds / micEnabled 来组 start payload |
| `frontend/src/pages/MeetingPage.tsx` | `handleStartClick` 的 `isProduction && !startReadiness.ready` 改为 `!startReadiness.ready`（统一入口同口径：未就绪一律 start=0，不再只在 production 拦） |
| `frontend/tests/wave21UnifiedStartConsent.test.tsx` | **新增** 13 个本卡测试：四入口参数化、取消/关闭/Esc、WS 断线未就绪、主窗口不可达、双击/双窗并发去重、production 不降级、重启不继承同意、AC-3 库/麦克风/标题一致、明确清空 vs 未初始化、主窗隐藏/焦点恢复 |
| `frontend/tests/meetingStore.test.ts` | 更新原 consent gate 用例：确认后先经 status 回执（listening→idle）再验证「后续 start 立即发送」——适配新增的 `startRequestPending` 防重锁，未删弱原断言 |

**未改（按 Allowed Modules 与 D2）**：`frontend/electron/main.ts`、`frontend/electron/preload.ts`（未新增 IPC/窗口动作；仅复用已有 `setFloatingWindowOptions({open:false})` 的 `focusMainWindow()` 分支，main.ts:1562）；`PrivacyConsentModal.tsx` 未改（沿用）；未改契约 / Schema / 开关 / 版本号 / 任何台账。

## 2. 原问题与修复机制

- **原问题（复现）**：`frontend/src/components/meeting/FloatingOverlayView.tsx:272`（修前行号）在 `meetingState === 'idle'` 时直接 `sendControl('start', {...})`：绕过主窗口 `requestStartListening` 的隐私同意门，且悬浮窗独立 Zustand store 的 `selectedKbIds` 通常为空（未 `initKbScopeFromAvailable`）→ `kb_ids` 被省略 → 后端按「全部启用库」语义执行；该分支也没有 `evaluateLiveStartReadiness` 与 production `source_mode: 'live'`。
- **修复机制**：所有入口最终收敛到主窗口的同一同意门——
  1. 主窗开始按钮 → `handleStartClick` → `useMeetingStore.requestStartListening`（同原）；
  2. 托盘 / 全局快捷键（同一 `toggle-recording` global action）→ App `requestStartFromMainWindowEntry` → `requestStartListening`；
  3. 悬浮窗 → `issueStartIntent('floating')` 写 `mc.meeting.startIntent`（TTL 5s）→ 现有窗口动作 `setFloatingWindowOptions({open:false})` 唤回主窗 → App 主窗 `storage` 监听 → `handleStartIntentFromMainWindow` → `requestStartFromMainWindowEntry` → 主窗 `privacyModalOpen`（MeetingPage 的 `PrivacyConsentModal`）→ 用户确认后 `confirmPrivacyConsent(sendControl)` 才发一次 `start`。
  4. 统一入口只读主窗口 store：`selectedKbIds`、`meetingTitle`、`micEnabled`、`settings.audioDevices`、运行 profile、`privacyConsentAccepted`；`kbScopeInitialized=false && selectedKbIds.length===0` 判为未初始化并拒绝，只有 `kbScopeInitialized=true` 且明确清空才走全部启用库语义。
  5. 去重：`startRequestPending` 锁 + `privacyModalOpen` 只允许首个请求、`confirmPrivacyConsent` 仅 modal 开着才生效 → 双击/双窗最多一次确认、只发一次 start。同意只在内存 store，`reset()` 后 `privacyConsentAccepted=false`，未写 localStorage。
  6. 主窗口不可达：无 `copilotBridge` / `setFloatingWindowOptions` 缺 / 承诺 reject / 主窗口无 ack → `toast.error` 提示，`sendControl` 0 次，清理一次性意图。
- **无新增 IPC / 无持久化同意**：跨窗口用既有同源 `localStorage storage` 事件（与既有 `BOOKMARKED_SEGMENTS_STORAGE_KEY` 跨窗同步同一机制）；只传一次性启动意图（带 TTL + 消费即删），不传同意状态；`privacyConsentAccepted` 仍只在内存。

## 3. Acceptance Criteria 逐条状态

| AC | 状态 | 实际观察 / 证据 |
|---|---|---|
| **AC-1** 首次启动分别从主窗、悬浮窗、托盘、快捷键触发；取消、关闭弹窗、未就绪或主窗口不可达时 start=0，未开启采集 | **PASS（自动化，jsdom/MOCK 边界）；真机系统音频会话启动时间 NOT_EXECUTED** | `wave21UnifiedStartConsent.test.tsx` 的 `it.each(['main','floating','tray','shortcut'])` 4 条：首击后 `sendControl` 未调用、`privacyModalOpen=true`，确认后 `toHaveBeenCalledTimes(1)` 且带主窗 title/mic/kb_ids；`AC-1 取消 / 关闭隐私弹窗`（取消按钮 / X `关闭弹窗` / Esc，均 start=0 且 `privacyConsentAccepted=false`）；`AC-1 未就绪（WS 断线）`（按钮 disabled + 入口 `allowed:false` + 无 modal）；`AC-1 主窗口不可达`（无 bridge / `setFloatingWindowOptions` reject → `toast.error`，无 `sendControl`，意图清除）；`主窗隐藏 / 焦点恢复`（点击后 `setFloatingWindowOptions({open:false})` 被调用，main.ts 该分支 `focusMainWindow()`）。真机记录未执行。 |
| **AC-2** 同一会话双击或两个窗口同时申请最多确认一次且只发一次 start；生产不降级；重启后未擅自持久化同意 | **PASS（自动化）** | `wave21UnifiedStartConsent.test.tsx`：`AC-2 同一会话双击 / 两个窗口同时申请` → 双击 start 仅 1 个 modal、插入 floating 意图不新增 modal、双击 confirm 后 `toHaveBeenCalledTimes(1)`；`AC-2 生产不降级` → production 就绪时 `objectContaining({source_mode:'live', mic_enabled:true})`，`real_audio_capture:false` 时 `allowed:false` + `REAL_CAPTURE_DISABLED` 且无 modal；`AC-2 重启不继承同意` → `reset()` 后 `privacyConsentAccepted=false`、再请求弹窗、localStorage 无 `privacyConsent`。 |
| **AC-3** 主窗仅选库 A 时其他入口也只用 A；明确清空才按全部启用库语义，区分未初始化；麦克风、标题保持一致 | **PASS（自动化）** | `wave21UnifiedStartConsent.test.tsx`：`AC-3 主窗仅选库 A` → 悬浮窗路径最终 payload 精确 `{meeting_title:'价格评审', mic_enabled:false, kb_ids:['kb_a']}`（读主窗 store，非悬浮窗）；`AC-3 明确清空才按全部启用库` → `kbScopeInitialized:true, selectedKbIds:[]` 时 payload 无 `kb_ids`（全部启用库），`kbScopeInitialized:false` 时 `allowed:false` 且 reason 含「未初始化」、`privacyModalOpen:false`、send 0。 |

**整体判定**：三 AC 的自动化证据 PASS（13 条新测试全过）；**未验证范围**：真机系统音频会话启动时间（任务卡 Required Tests 的「真机记录」）为 `NOT_EXECUTED`，真实 Electron 双窗口未做端到端（jsdom 模拟 storage + 组件），故不宣称整卡生产验收通过，留待独立 Reviewer / QA。

## 4. 测试命令与结果（2026-12-22，workdir `F:\chongwu-projects\meeting-copilot`）

| 命令 | 退出码 | 结果 |
|---|---:|---|
| `npm --prefix frontend test -- tests/wave21UnifiedStartConsent.test.tsx` | 0 | **1 file / 13 passed**（11.82s，含 4 条入口参数化） |
| `npm --prefix frontend test -- tests/meetingStore.test.ts tests/meetingKbScope.test.ts tests/meetingPage.test.tsx tests/m4FloatingOverlay.test.tsx tests/m4MeetingPage.test.tsx tests/productionModeAndReadiness.test.tsx tests/m5UsageAndPolish.test.tsx tests/wave17FloatingOverlayFailureState.test.tsx` | 0 | **8 files / 32 passed**（17.44s，受影响既有测试回归） |
| `npm --prefix frontend test` | 0 | **58 files / 311 passed**（77.73s；基线 57 files / 298 → 新增 1 file / 13） |
| `python tools/check-architecture.py` | 0 | PASS，5 checked / 0 skipped / 0 violations |
| `npm --prefix frontend run build:renderer` | 0 | renderer build PASS（15.02s，chunk >500kB 警告既有） |
| `npm --prefix frontend run typecheck` | 2 | FAIL：仅 `electron/main.ts(250,74)` 与 `tests/wave18Updater.test.ts(3,50)` 的 TS2307 `electron-updater`（与 M21-OPS-001 基线完全一致，无本卡新错；本卡改动不涉及 `frontend/electron/**`） |

- 环境：Windows 10.0.26200.9974 · Node v22.23.2 · npm 10.9.8 · vitest 3.2.7
- 本卡测试边界：`MOCK`（jsdom + mock `sendControl` / mock bridge），非真实 Windows 声卡、非真实云端 Key。
- 未执行（NOT_EXECUTED）：真机系统音频会话启动时间；`npm --prefix frontend run build` 的 electron 段（受 M21-OPS-001 已知 `electron-updater` 缺失阻塞，与基线一致）。
- 复跑：`npm --prefix frontend test -- tests/wave21UnifiedStartConsent.test.tsx`（其余见上）。

## 5. 回滚 / 遗留

- **回滚**：本卡纯前端无数据版本/无 schema/无开关。`git checkout -- frontend/src/App.tsx frontend/src/components/meeting/FloatingOverlayView.tsx frontend/src/pages/MeetingPage.tsx frontend/src/stores/meetingStore.ts frontend/tests/meetingStore.test.ts` + 删除 `frontend/tests/wave21UnifiedStartConsent.test.tsx` 即回基线；无持久化、无迁移、无数据影响。
- **遗留风险 / 待 Reviewer**：跨窗口通道依赖同源 localStorage `storage` 事件（Electron 两个窗口同源同 partition，现有书签同步同机制）；主窗 ack 超时 800ms 为提示性校验；真实桌面双窗 + 系统音频启动时间未验（NOT_EXECUTED）；`startRequestPending` 锁依赖 `handleStatusEvent` 任一状态回执解锁（sendControl 抛错有 try/catch 回滚）；未改 `frontend/electron/**`，只复用 `setFloatingWindowOptions({open:false})` 既有 `focusMainWindow()` 分支。
