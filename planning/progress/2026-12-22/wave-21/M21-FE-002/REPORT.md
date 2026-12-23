# M21-FE-002 交付报告 — 托盘结束会议与退出清理

- 任务卡：[M21-FE-002](../../../../issues/wave-21/M21-FE-002.md) · P0 · 工作组 B · Electron + Frontend
- 日期：2026-12-22
- 基线：`develop@f337d8ef4e4995e7bf1d3b5c95e8f0ea6e925fb9`（v1.12.2 / Schema v7）
- 候选：当前工作区未提交改动（按指令不 commit / 不 push，无候选 SHA）
- 上游：M21-FE-001、M21-INT-001 的未提交改动已在当前工作区，未回退
- 状态：**可做部分已实现并自测；D1 涉界项 BLOCKED；Windows 安装版真机 NOT_EXECUTED；整卡未标通过**

## 1. 改动文件（本卡增量）

| 文件 | 改动 |
|---|---|
| `frontend/electron/main.ts` | 删除单一 `isQuitting` 闩锁，改 `AppQuitPhase = 'idle' \| 'quit-intent' \| 'cleaning' \| 'cleaned'` 三态状态机 + `isAppQuitActive()`（原 14 处 `isQuitting` 判断同步改写）。`requestAppQuit()` 改走 `beginAppQuitFlow()`：确认后 `quit-intent` → `cleaning` → await `backendManager.stop()` → `cleaned` → `app.quit()`；`before-quit` 仅在 `cleaned` 放行且只拦截一次（`idle` 转 `requestAppQuit()`，其余相位只 `preventDefault`，无递归）。新增 `requestRendererQuitStop()`：退出确认后经 `webContents.executeJavaScript('window.__mcQuitStopMeeting()')` 等渲染层把同一 `confirmStopMeeting` 流程跑完（返回 `done` 才允许 backend 回收，主进程 25s 兜底）；`failAppQuitFlow()` 对超时/异常/窗口不可用弹「退出未完成」并回 `idle`（不 backend.stop、不 app.quit）。`appQuitDiagnostics()` 在每阶段日志记 `electronPid / backendPid / port / meetingState`。末尾新增 4 个测试 seam（`__resetAppQuitStateForTest` 等）。 |
| `frontend/electron/backendManager.ts` | 新增 `getChildPid()` / `getListeningPort()`（只读本实例子进程 PID 与 baseUrl 端口，不枚举其他 Python 进程）；`stop()` 日志带 `pid` / `port`，超时升级 `taskkill /pid <本实例pid> /T /F` 前记 warn（只针对 `proc.pid` 进程树，无按镜像名杀进程）。 |
| `frontend/src/App.tsx` | 新增 `QuitStopMeetingResult`、`QUIT_STOP_WAIT_TIMEOUT_MS = 20_000`、`requestQuitStopMeeting()`（复用 `meetingStore.confirmStopMeeting(sendControl, apiClient, {autoGenerateSummary:false})` 并等 `stopFlow.phase === 'done'/error`）、`installQuitStopWindowBridge()` 与一个 `useEffect`（主窗口挂载时安装 `window.__mcQuitStopMeeting`，卸载清理；不新增 IPC/preload 通道）。 |
| `frontend/tests/wave21TrayEndQuitCleanup.test.ts` | **新增** 9 条：主进程三态状态机（监听/暂停取消、确认后 stop→执行顺序、空闲退出、重复退出与 before-quit 重入、确认超时、异常、后端已退出、BackendManager 本实例诊断）。 |
| `frontend/tests/wave21QuitStopMeeting.test.tsx` | **新增** 6 条：`requestQuitStopMeeting` 的 stop 一次→idle 核验 ended→done、不生成纪要、idle 返回、超时、已有 stopFlow 不重复 stop、托盘结束同确认框。 |

本卡未改：`frontend/src/pages/MeetingPage.tsx`、`frontend/src/stores/meetingStore.ts`（上游 M21-INT-001 的 stopFlow 已满足复用，本卡只加调用桥）；未改 Contract / Schema / 开关 / 版本号 / 台账；未 commit / push。证据目录：`planning/progress/2026-12-22/wave-21/M21-FE-002/`。

## 2. 原问题复现与修复机制

- **原问题（改前）**：`frontend/electron/main.ts:541` 的 `requestAppQuit()` 在 `app.quit()` 前先执行 `isQuitting = true`；`before-quit` 的 `if (isQuitting || !backendManager) return;` 随即提前返回，`backendManager.stop()` 从未调用（模拟计数 0）。`frontend/src/App.tsx:295` 的托盘 stop-meeting 分支只 `setActiveTab('meeting')`（该点已由上游 M21-INT-001 改为 `requestStopMeetingConfirmation()`）。
- **修复机制**：
  1. **三态分离**：`appQuitPhase` 只用 `idle → quit-intent（退出意图已确认）→ cleaning（正在清理）→ cleaned（已清理）`；只有 `cleaned` 允许 `before-quit` 不 `preventDefault`，`idle` 触发的 `before-quit` 与托盘 `requestAppQuit` 共用同一个 single-flight `appQuitFlowPromise`。`appQuitFlowPromise`/`quitPromptInFlight` 防重复弹窗、重复清理；`cleaned` 后再次 before-quit 直接放行，不再 stop。
  2. **确认后等目标会议停止再回收**：活动会议（listening / paused）的退出确认（原 `正在记录会议` 对话框，按钮 `继续录音` / `结束并退出`）点 `结束并退出` 后，不直接 `app.quit()`：主进程经 `webContents.executeJavaScript` 调 `window.__mcQuitStopMeeting()` → App 的 `requestQuitStopMeeting()` 调 `confirmStopMeeting(sendControl, apiClient, {autoGenerateSummary:false})`（stop 只发一次）→ 等 `stopFlow.phase === 'done'`（即 status idle + 按会议 ID 核验 `status === 'ended'`）→ 才 `backendManager.stop()` → `appQuitPhase = 'cleaned'` → `app.quit()`。
  3. **取消不停止**：对话框 `response !== 1` 直接 return，`appQuitPhase` 仍 `idle`，无 stop、无 backend.stop。
  4. **空闲退出**：不弹确认，`beginAppQuitFlow` → `backendManager.stop()` 恰一次 → `app.quit()`。
  5. **异常/超时/后端已退出**：`requestRendererQuitStop` 返回 `timeout`（25s 主进程兜底，内层 App 20s）或 `error`（executeJavaScript reject）/`unavailable` → `failAppQuitFlow` 弹「退出未完成」并回 `idle`，不调 backend.stop、不 app.quit。`backendManager.stop()` 在 child 为 null/已退出时保持幂等（`stopped`），仍调用一次后完成退出；`taskkill` 只带 `/pid <proc.pid> /T /F`。
  6. **诊断记录**：`appQuitDiagnostics()` 每阶段 `logMain`；`BackendManager.getChildPid/getListeningPort` 只读本实例；`stop()` 日志带 pid/port。供 QA-002 真机记录 PID、监听端口、音频设备释放与重启状态。
- **D1 边界**：未新增状态/字段/事件/缓存版本；退出停会固定 `autoGenerateSummary:false`（不进入纪要生成、不等待纪要，沿用现行行为），D1「退出期间纪要策略」（含结束并退出是否等待纪要、人工编辑优先级）记 **BLOCKED**，未宣称完整。

## 3. Acceptance Criteria 逐条状态

| AC | 状态 | 实际观察 / 预期 / 结论 · 证据 |
|---|---|---|
| **AC-1** | **PASS（自动化 MOCK/stub；真实 Electron 进程级 NOT_EXECUTED）** | `wave21TrayEndQuitCleanup.test.ts`：`AC-1 listening/paused 取消退出`（×2）→ 无 executeJavaScript、backend.stop 0、app.quit 0、phase idle；`AC-1 监听中确认退出` → 延迟的 executeJavaScript 未 resolve 前 backend.stop 未调，resolve('done') 后 stop 1、app.quit 1、phase cleaned；`AC-1 空闲退出` → 不弹框、stop 1、app.quit 1；`AC-1 重复退出与 before-quit 重入` → 两次 requestAppQuit 并发 stop 1、app.quit 1，cleaned before-quit 不 preventDefault，重置后 before-quit 再入只一次、总 stop 2。`wave21QuitStopMeeting.test.tsx` `AC-1 退出确认` → sendControl('stop') 1 次、handleStatusEvent(idle) 后 listMeetings 核验 ended → 'done'、generateMeetingSummary 0 次。证据：`TARGETED_TEST_AFTER.txt`（15 passed/15）、`FULL_FRONTEND_AFTER.txt`（357 passed/63 files）。 |
| **AC-2** | **PASS（自动化 MOCK + 源码核对；真实桌面 NOT_EXECUTED）** | 托盘 `stop-meeting` 入口仍走 `requestStopMeetingConfirmation()`（M21-INT-001）→ 同 `stop-meeting-confirm-modal`；`wave21QuitStopMeeting` `AC-2 托盘结束`：取消 → sendControl 未 stop、meetingState 仍 listening；确认 → sendControl('stop') 1 次、stopFlow stopping（无 app.quit 调用点，app.quit 只在 main 的 requestAppQuit 状态机）。`AC-2 确认超时` → 弹「退出未完成」、phase 回 idle、backend.stop 0、app.quit 0；`AC-2 异常` → executeJavaScript reject → 同处理；`AC-2 后端已退出` → 空转 stop 仍调 1 次并完成退出；主窗 × 仍只隐藏：`win.on('close')` 仅在 `isAppQuitActive()` 时放行，idle 时仍 `event.preventDefault(); win.hide()`（源码逐行核对，无行为改动）。 |
| **AC-3** | **NOT_EXECUTED（Windows 安装版真机）/ BLOCKED（D1）** | 未在 Windows 安装版做真机（无安装实例，需 QA-002/QA-003）：未记录真实 PID、监听端口、音频设备释放与重启后状态，未验证退出后无本实例残留。已提供可检项：`appQuitDiagnostics()` 日志含 electronPid/backendPid/port/meetingState；`BackendManager.getChildPid/getListeningPort`；`stop()` 仅 `/pid <本实例pid> /T /F` 不误杀其他 Python 进程。D1「退出期间纪要策略」BLOCKED（未裁决，未新增状态/字段，退出停会不生成纪要）。 |

**D1 BLOCKED 清单（不得视为已验收）**：①「结束并退出是否等待纪要」；② 人工编辑优先级；③ 退出期间纪要相关新状态/事件/文案。本卡未新增任何字段。

## 4. 测试命令 / 退出码 / 结果

workdir 均为 `F:\chongwu-projects\meeting-copilot`；2026-12-22。

| # | 命令 | 退出码 | 结果 | 证据 |
|---|---|---:|---|---|
| R1 红 | `npm --prefix frontend test -- tests/wave21TrayEndQuitCleanup.test.ts tests/wave21QuitStopMeeting.test.tsx`（实现前） | 1 | **Test Files 2 failed (2); Tests 12 failed, 1 passed (13)**（`requestQuitStopMeeting`/状态机 seam 均不存在） | `RED_TEST_OUTPUT.txt` |
| T1 绿 | 同上（实现后） | 0 | **Test Files 2 passed (2); Tests 15 passed (15)**（9 + 6） | `TARGETED_TEST_AFTER.txt` |
| T2 相关 | `npm --prefix frontend test -- tests/wave21TrayEndQuitCleanup.test.ts tests/wave21QuitStopMeeting.test.tsx tests/wave21StopThenSummary.test.tsx tests/wave21UnifiedStartConsent.test.tsx tests/wave21MeetingStateIsolation.test.ts tests/backendManager.test.ts tests/meetingStore.test.ts tests/meetingPage.test.tsx tests/m4MeetingPage.test.tsx tests/m4FloatingOverlay.test.tsx` | 0 | **10 files / 73 passed** | `RELATED_TESTS_AFTER.txt` |
| T3 全量 | `npm --prefix frontend test` | 0 | **63 files / 357 passed**（基线 61/342 + 本卡 2/15） | `FULL_FRONTEND_AFTER.txt` |
| TY 类型 | `npm --prefix frontend run typecheck` | 2 | 仅既有 TS2307：`electron/main.ts(265,74)`、`tests/wave18Updater.test.ts(3,50)` cannot find module 'electron-updater'（M21-OPS-001 已知基线，无本卡新错） | `TYPECHECK_AFTER.txt` |
| B1 构建 | `npm --prefix frontend run build:renderer` | 0 | ✓ built in 14.91s（chunk >500kB 既有警告） | `BUILD_RENDERER_AFTER.txt` |
| B2 构建 | `npm --prefix frontend run build:electron` | 2 | 同 `electron/main.ts(265,74)` TS2307 electron-updater 基线 | `BUILD_ELECTRON_AFTER.txt` |
| A1 架构 | `python tools/check-architecture.py` | 0 | Architecture gate PASSED: 5 checked rule(s), 0 skipped, 0 violations | `ARCH_AFTER.txt` |
| G1 | `git diff --check` | 0 | 无空白错误 | `GIT_DIFF_CHECK.txt` |

- 边界：全部自动化均为 **MOCK/stub**（jsdom + mock electron；主进程测试 mock electron/app 事件与 executeJavaScript；无真实 Electron 双进程、无真实 Windows 声卡/云端 Key）。SKIPPED 0。
- 未跑：后端 pytest / e2e（本卡未改后端），沿用批次 3 基线 556 passed / 34 passed（非本卡复跑）。
- 基线与证据：`WORKSPACE_DIFF_BEFORE_THIS_CARD.txt`、`WORKSPACE_STATUS_BEFORE_THIS_CARD.txt` 为本卡开工前快照（含他人上游工作区改动，未回退）。

## 5. 未验证项 / 边界

- **NOT_EXECUTED**：Windows 安装版真机（AC-3）——PID、监听端口、音频设备释放、重启后状态、退出后无本实例残留、不误杀其他 Python 进程；真实 Electron 双窗口/托盘点击、真实 `before-quit`/`will-quit` 全链路（仅有 mock 事件层）；`will-quit` 事件未单测（未改其逻辑）。
- **BLOCKED（D1 未裁决）**：退出期间纪要策略（是否等待纪要、人工编辑优先级等），未新增状态/字段。
- 未做独立 Reviewer 复核；本报告是执行者自测，不是验收结论。
- 未 commit / push，无候选 SHA。

## 6. 回滚 / 风险 / 待 Reviewer

- 回滚：只回退本卡在 `frontend/electron/main.ts`（三态状态机全部新增块）、`frontend/electron/backendManager.ts`（getChildPid/getListeningPort 与 stop 日志小改）与 `frontend/src/App.tsx`（`QuitStopMeetingResult` 起的三个导出与 `installQuitStopWindowBridge` useEffect）的增量，删除 `frontend/tests/wave21TrayEndQuitCleanup.test.ts`、`frontend/tests/wave21QuitStopMeeting.test.tsx`；不动上游 M21-FE-001 / M21-INT-001 改动。无 Schema/数据迁移。
- 数据兼容：无 Schema/字段/契约变更；`autoGenerateSummary:false` 仅影响退出停会路径的本地调用，不改任何接口。
- 遗留风险：主进程经 `webContents.executeJavaScript` 调 `window.__mcQuitStopMeeting`（非新 IPC/preload 通道，依赖页面已加载）；25s/20s 为工程兜底值非 D1 契约预算；`appQuitDiagnostics` 仅日志，不能代替真机；`taskkill /T /F` 仍为超时兜底（只对 `proc.pid`）。
- 待 Reviewer：复跑 T1/T2、检查三态与 before-quit 放行路径；复核「不得仅依赖进程强杀」的链路（stop→idle→ended→backend.stop→app.quit）；确认未新增契约/开关/字段；确认 D1 只记 BLOCKED。
