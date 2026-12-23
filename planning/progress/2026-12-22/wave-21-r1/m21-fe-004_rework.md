# M21-FE-004 Wave 21-R1 返工记录

- **日期**：2026-12-22 · **任务**：M21-FE-004 WebSocket 重连后补齐会议记录 · **工作组**：B / Frontend
- **原报告**：[../wave-21/M21-FE-004/REPORT.md](../wave-21/M21-FE-004/REPORT.md)
- **基线**：`develop@f337d8ef4e4995e7bf1d3b5c95e8f0ea6e925fb9`（v1.12.2，Schema v7）；当前工作区未提交候选（未 commit / 未 push）
- **范围**：只改原 Allowed Modules 的 frontend 文件与 `frontend/tests/` 本卡测试；无契约 / Schema / 开关 / 版本号 / 台账变更。

## 1. 复核问题与整改

| 编号 | 级别 | 问题 | 整改 |
|---|---|---:|---|
| **R1-01** | High | `getCurrentMeeting` 失败后 `reconnectSync.meetingId` 为 null → `retryReconnectSync` 第一行 `!sync.meetingId` 直接 return，重试死路 | `ReconnectSyncState` 新增 `retryContext`（`ReconnectRetryContext`: statusState / statusMeetingId / previousMeetingId / previousMeetingState）；`reconcileAfterReconnect` 在 `getCurrentMeeting` 的 catch 里连同 `error` 写入 `retryContext`；`retryReconnectSync` 允许 `meetingId === null` 时用 `retryContext` 把 `reconnectSync` 置回 `pending` 并重走 `reconcileAfterReconnect` 的目标解析（不再直接 return）。新增用例「R1-01 getCurrentMeeting reject 后 meetingId 为 null 仍可重试并重走目标解析」（`wave21ReconnectCatchup.test.tsx:621`）。 |
| **R1-02** | High | `retryReconnectSync` 未复核当前会议：失败后切到 B 再点重试，会把 A 数据写进 B | 新增 `isReconnectTargetCurrent(state, meetingId, outcome)`（`meetingStore.ts:1313-1320`）：`active → activeMeetingId===meetingId`、`ended → hydratedMeetingId===meetingId`、`recent_history → meetingId===meetingId`；`retryReconnectSync` 在发起前与 await 返回后都做该守卫（另加 `anchor===targetMeetingId` 复核），守卫失效直接清 `reconnectSync` 且不落数据；`createMeetingViewReset()` 增加 `reconnectSync: createInitialReconnectSync()`（`meetingStore.ts:1331-1332`），`handleStatusEvent` 进入新会话时即清空上一会状态。新增用例「R1-02 失败→切会→重试：进入新会话清 reconnectSync，retry 不得把 A 数据写进 B」（`wave21ReconnectCatchup.test.tsx:659`）。 |
| **R1-05** | Medium | `mergeReconnectUtterances` 旧快照较短 text 覆盖当前较长 text | 改为文本按更长者胜（`longerText`），并对 speaker_id / speaker_name / speaker_color / channel / start_ms / end_ms / speaker_confidence / is_mock 保留当前非空字段（`meetingStore.ts:1291-1310`）。新增用例「R1-05 mergeReconnectUtterances：旧快照的短 text 不覆盖当前长 text，保留当前非空字段」（`wave21ReconnectCatchup.test.tsx:696`）。 |

## 2. 改动文件（R1 增量）

| 文件 | 改动 |
|---|---|
| `frontend/src/stores/meetingStore.ts` | 上述 R1-01 / R1-02 / R1-05 的代码修复（`ReconnectRetryContext`、`retryContext`、`isReconnectTargetCurrent`、`createMeetingViewReset().reconnectSync`、`mergeReconnectUtterances` 长文本合并） |
| `frontend/tests/wave21ReconnectCatchup.test.tsx` | 新增 3 条回归用例（`R1-01 ...`、`R1-02 ...`、`R1-05 ...`），并同步修改原有 AC-3 切会用例以符合「进入新会话清 reconnectSync 后走既有 hydrate」的预期 |

## 3. 测试命令 / 退出码 / 结果（workdir `F:\chongwu-projects\meeting-copilot`）

| 命令 | 退出码 | 结果 | 证据 |
|---|---:|---|---|
| `npm --prefix frontend test -- tests/wave21ReconnectCatchup.test.tsx --reporter=verbose` | 0 | **1 file / 15 passed**（9.19s；原 12 条 + 新增 3 条） | `m21-fe-004_R1_TARGETED.txt` |
| `npm --prefix frontend test -- tests/wsClient.test.ts tests/realtimeContract.test.ts tests/m4ExplainAskContract.test.ts tests/meetingStore.test.ts tests/m4MeetingStore.test.ts tests/wave21MeetingStateIsolation.test.ts tests/meetingPage.test.tsx tests/m4MeetingPage.test.tsx tests/m4FloatingOverlay.test.tsx tests/wave21StopThenSummary.test.tsx tests/wave21UnifiedStartConsent.test.tsx tests/productionModeAndReadiness.test.tsx --reporter=dot` | 0 | **12 files / 67 passed**（15.93s） | `m21-fe-004_R1_RELATED.txt` |
| `npm --prefix frontend test -- --reporter=dot --testTimeout=20000` | 0 | **65 files / 386 passed**（69.66s） | `m21-fe-004_R1_FULL.txt` |
| `npm --prefix frontend run typecheck` | 2 | 仅既有 `electron-updater` TS2307（`electron/main.ts(265,74)`、`tests/wave18Updater.test.ts(3,50)`）；**本卡无新增 TS 错误** | `m21-fe-004_R1_TYPECHECK.txt` |
| `git diff --check` | 0 | 无空白错误 | `m21-fe-004_R1_DIFFCHECK.txt` |

- `SKIPPED`: 0；所有测试为 jsdom / MOCK 边界（deferred Promise / mock apiClient）。
- **未重新执行**：真实 Electron 双窗口 E2E、真实 WebSocket 网络断线（与首轮一致，NOT_EXECUTED）；全量套件以 `--testTimeout=20000` 跑通 65 files / 386 passed（默认 5s timeout 在并行负载下偶发超时，处理方式同首轮）。

## 4. 回滚 / 遗留

- 回滚：仅回退 `frontend/src/stores/meetingStore.ts` 的 R1 增量与 `frontend/tests/wave21ReconnectCatchup.test.tsx` 新增 3 条用例（保留首轮 M21-FE-004 改动）。无 Schema / 存储 / 开关 / 数据影响。
- 遗留：`retryContext` 只存 `MeetingState`/meetingId 的最小上下文（无整包 payload）；`recent_history` 重试会重新调 `getCurrentMeeting` 并按结果重走目标解析。待 Reviewer 复核 R1-01/R1-02/R1-05 三条回归与首轮 AC 无反退化。
