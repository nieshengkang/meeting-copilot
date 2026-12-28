# M28-FE-005 Verification — 散会前核对且不阻断结束

- **日期**：2026-12-28
- **分支 / 工作树**：`feat/wave28-batch3` (`F:/chongwu-projects/meeting-copilot-w28-b3`)
- **白名单文件**：
  - `frontend/src/agent/WrapDialog.tsx`（新增）
  - `frontend/src/pages/MeetingPage.tsx`（限域修改，仅 `isW28BuildEnabled()` 为 `true` 时激活；保留 CRLF；未修改 `meetingStore.ts`）
  - `frontend/tests/m28-fe-005.test.tsx`（新增）

## 关键实现与约束

- `WrapDialog.tsx`：
  - 仅展示 `review` / `unseen` / `incomplete` 缺口议题（独立于右侧筛选状态），并将 `incomplete`（「记录不完整」）与 `unseen`（「未提及」）明确区分。
  - 覆盖无启用关注、分析失败（`workerError`）、无缺口项（谨慎表述「不代表会中其他业务事项均已解决」）。
  - 捕获阶段处理 `Escape` 仅关闭 `WrapDialog`，经 Radix `onCloseAutoFocus` + `requestAnimationFrame` 将焦点恢复到触发按钮。
  - `!canFillAskDraft && gapTopics.length > 0` 时展示提示并禁用「回到追问」按钮，防止覆盖已有草稿或上下文；「结束会议」先关闭 `WrapDialog` 再调用 `onRequestStopMeeting()`。
- `MeetingPage.tsx`：
  - 无条件调用 hooks（内部受 `w28Enabled = isW28BuildEnabled()` 守卫），默认关闭时零新增 DOM、零行为变更。
  - 受控挂载 `LiveWatchAdapter` 与 `createMainWatchPublisher()`（仅 `isW28WatchRelayEnabled()` 时绑定），并把 `watchHighlight`、`watchPanel`、`watchBadgeCount`、`w28-wrap-trigger-btn`、`WrapDialog` 接入主窗。
  - `stopConfirmOpen` 为 `true` 时自动收起 `WrapDialog`；`meetingId` 切换时清空本地关注 UI 状态。
  - `handleReturnToAskFromWrap` 再次读取 `useMeetingStore.getState()` 校验草稿/选中文本/引用段为空且非 `askingQuestion`，仅填入草稿并切换至 `ask` 视图，绝不调用 `askQuestion`。
  - 未修改 `meeting-stop-btn`、`stop-meeting-confirm-modal`、`useStopMeetingConfirmation`、`Alt+Shift+R`、`Enter`/`Space` 及托盘 `stop-meeting` 路径。

## 测试证据

- 命令：`npm --prefix frontend test -- tests/m28-fe-005.test.tsx`
- 结果：`Test Files 1 passed (1)`, `Tests 4 passed (4)`, `Duration 8.99s` (`rc=0`，无 `act(...)` 警告)
- 覆盖项：`W28-11-01`（4 题仅列 2 缺口、`Esc` 恢复焦点、草稿保留与空草稿仅填入不发送、构建开关关闭隐藏入口）、`W28-11-02`（无关注 / `workerError` / 全明确谨慎文案 / `incomplete` 与 `unseen` 分离）、`W28-11-03`（核对窗「结束会议」关闭核对窗再开原二次确认、原停止按钮直开二次确认）、`W28-11-04`（取消保留会议、重复点击确认仅发 1 次 `stop`）。

## 边界说明（Mock vs Real）

- 本卡验证基于 Vitest + jsdom 与内存 Zustand store，未进行真实多窗 Electron GUI、托盘原生点击或真实 WASAPI/ASR 联调；完整门禁与独审结果见 Batch III 汇总。
