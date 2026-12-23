# M21-FE-004 WebSocket 重连后补齐会议记录 — 执行报告

- **日期**：2026-12-22 · **工作组**：B · **角色**：Frontend
- **任务卡**：[M21-FE-004](../../../../issues/wave-21/M21-FE-004.md)（P1，审查问题 10）
- **基线**：`develop@f337d8ef4e4995e7bf1d3b5c95e8f0ea6e925fb9`（v1.12.2，Schema v7）
- **候选**：当前工作区未提交改动（按指令不 commit / 不 push，无候选 SHA）
- **上游**：M21-FE-002 及此前批次未提交改动已在当前工作区，未回退。已核对 M21-FE-004 的 Allowed Modules 范围内改动。
- **关联裁决 / 契约影响**：无新增。仅使用现行 Contract 01/03/04 既有 REST 读接口（getCurrentMeeting / getMeetingUtterances / getMeetingSegments / getMeetingQas）；无 Schema、开关、版本号、台账变更。

## 1. 改动文件（本卡）

| 文件 | 改动 |
|---|---|
| `frontend/src/services/wsClient.ts` | 新增 `WsClientCallbacks.onConnectionOpened?(generation, isReconnect)`；`LocalCoreWsClient` 新增 `connectionGeneration`（每次成功 `onopen` 自增，1 起）、`hasOpenedOnce`、`getConnectionGeneration()`；`onopen` 中先递增代次再回调（首次 isReconnect=false，之后 true）。注释明确 envelope.seq 只在单连接内有效，不能当跨连接游标。 |
| `frontend/src/stores/connectionStore.ts` | `ConnectionStoreState.connectionGeneration`（0 起）；`onConnectionOpened` 回调：全局代次 +1（跨客户端重建也单调）→ `useMeetingStore.getState().handleConnectionOpened(nextGeneration)`；`onStatus` 在 `handleStatusEvent(payload)` 之前快照 previous（meetingId / meetingState），之后 `void meetingStore.reconcileAfterReconnect(payload, apiClient, previous)`（非重连时该调用在 store 内直接返回）。 |
| `frontend/src/stores/meetingStore.ts` | 新增 `ReconnectSyncState`（generation / phase: idle→pending→syncing→done\|error / meetingId / outcome: active\|ended\|no_activity\|recent_history / error）与 `createInitialReconnectSync`；新增 `connectionGeneration`、`reconnectSync` 状态及 `handleConnectionOpened` / `reconcileAfterReconnect` / `retryReconnectSync` 三个动作。新增导出合并函数 `mergeReconnectUtterances` / `mergeReconnectSegments` / `mergeReconnectQas`（按 ID 并集去重、终态权重只升不降、解释取更完整、答案取更长）。`handleConnectionOpened` 忽略旧代次、非首次成功连接进入 pending；`reconcileAfterReconnect` 从重连首个 status 校验当前会议（active 同会 / 原会 ended / 无活动 / 最近历史）→ 以现有 REST 三路全量补拉 → 代次+对象双重核对后按 ID 合并；失败写 `reconnectSync.error`，`retryReconnectSync` 仅重做 REST 读。全程不发 sendControl / 不调生成接口（写操作不重放）。 |
| `frontend/src/pages/MeetingPage.tsx` | 读取 `reconnectSync` / `retryReconnectSync`；新增 `meeting-reconnect-sync-error` role=alert 横幅（显示 `重连后会议记录补拉失败：{error}`）与 `meeting-reconnect-sync-retry`「重试」按钮。 |
| `frontend/src/components/meeting/FloatingOverlayView.tsx` | 同上悬浮窗版：`floating-reconnect-sync-error` / `floating-reconnect-sync-retry`（主窗与悬浮窗各自读同一 store 的同一状态，各自可见可重试）。 |
| `frontend/tests/wave21ReconnectCatchup.test.tsx` | **新增** 12 个本卡测试：wsClient 连接代次（onopen 1→2）、connectionStore 转发、代次只接受最新、AC-1 全量补拉、AC-2 实时事件+旧快照乱序、连续重连旧代次作废、旧快照不覆盖新终态、AC-3 切会/结束/失败重试/无活动与最近历史、主窗与悬浮窗失败提示。 |

未改：契约 / Schema / 开关 / 版本号 / 受保护基线 / 台账（未改 BOARD/README）；未 commit / 未 push。

## 2. 原问题复现与修复机制

- **原问题**：重连后 `onStatus → handleStatusEvent(status)` 把同一会议的状态写回，`meetingId` 与 `hydratedMeetingId` 相等，MeetingPage / FloatingOverlayView 的 hydrate effect（`meetingId && hydratedMeetingId !== meetingId`）不会再次执行 → 断线期间新增的转写、完成解释、追问永久缺失；且单连接 `envelope.seq` 重连后重新从 1 开始，用 seq 当跨连接游标会漏/重。
- **修复机制**：① `wsClient` 每次成功 `onopen` 建立新连接代次（`getConnectionGeneration()` 同时可读）；② `connectionStore.onConnectionOpened` 递增全局 `connectionGeneration` 并通知 `meetingStore.handleConnectionOpened`：首次连接不算重连，第 2 次起 `reconnectSync.phase='pending'`；③ 重连后第一个 `status` 在 `connectionStore.onStatus` 中 `handleStatusEvent` 之后调用 `reconcileAfterReconnect(payload, apiClient, previous)`：先按 status 校验当前会议（`payload.state !== idle && meeting_id` → active，原会议 listening/paused 而 status idle → ended，否则 getCurrentMeeting 判 no_activity/recent_history），再 `getMeetingUtterances/getMeetingSegments/getMeetingQas` 三路全量 REST 补拉；④ 每个 await 后核对 `connectionGeneration` 与 `reconnectSync.generation`（连续重连只接受最新代次；切会/旧对象结果作废）并按 ID 合并（只升不降，不丢实时新条目）；⑤ 失败置 `reconnectSync.phase='error'` 并留 `error`，两窗有横幅+「重试」按钮调 `retryReconnectSync`（只重做 REST 读，不重放 stop/start/generate 等写命令）。
- **旧版失败证据**：`RED_BEFORE.txt`（改代码前，11 条初版测试）— **1 file failed / 11 failed (11), exit 1**；典型 `useMeetingStore.getState(...).handleConnectionOpened is not a function`、`(0 , mergeReconnectSegments) is not a function`、找不到 `meeting-reconnect-sync-error`。首轮红测后新增的 connectionStore 转发用例（第 12 条）`TARGETED_TEST_AFTER.txt` 通过。
- **新版通过证据**：`TARGETED_TEST_AFTER.txt` — **1 file / 12 passed, exit 0**（61.63s，含宿主机并行负载）；`RELATED_TESTS_AFTER.txt` — **12 files / 67 passed, exit 0**。

## 3. Acceptance Criteria 逐条状态

| AC | 状态 | 实际观察值 / 预期 / 结论、证据 |
|---|---|---|
| **AC-1** 断开期间新增两句、完成解释及追问，重连后最终列表、状态与服务端一致，无重复、无永久生成中 | **PASS（自动化，jsdom/MOCK）** | `wave21ReconnectCatchup.test.tsx`「AC-1 断开期间新增两句…」：初始 1 utterance → `handleConnectionOpened(2)` 后 pending → 重连 status → `reconcileAfterReconnect` 调 `getMeetingUtterances/Segments/Qas('mtg_r1')` 各 1 次 → utterances `['utt_1','utt_2','utt_3']` 无重复（Set size=3）、segments 全 `done` 且有 explanation、qas 全 `done`、`reconnectSync.phase='done'`/`outcome='active'`，未调 `generateMeetingSummary`。 |
| **AC-2** 补拉时插入实时事件和旧快照，最终不丢字、不倒退。连续重连只接受最新代次。主窗与悬浮窗各自恢复 | **PASS（自动化，jsdom/MOCK）**；真实 Electron 双窗 E2E NOT_EXECUTED | 同文件「AC-2 补拉期间插入实时事件和旧快照」：deferred 未归时先 `handleTranscriptFinal`/`handleExplainDone`/`handleAskDone`，旧快照回来后 `utt_live`/`实时完成`/`ask_live` 仍在，`seg_live` 仍 `done`（不被旧 `streaming` 覆盖）；「同代次旧快照不得覆盖新终态」直接验 `mergeReconnectSegments`；「连续重连只接受最新代次」：gen2 的迟到结果（`utt_old`）不落盘，最终 gen3 的 `utt_new` 在；「每次成功 onopen 建立新连接代次」：`onConnectionOpened` `[1,false]→[2,true]` 且新连接 seq=1 仍接收（不作 seq 游标）；「connectionStore 的 onConnectionOpened 转发」验证 store 链路。主窗 `MeetingPage.tsx:2021-2036` 与悬浮窗 `FloatingOverlayView.tsx:737-753` 同一 store 状态、同一 `retryReconnectSync`，各渲染 error 横幅并点击重试各一次。 |
| **AC-3** 离线期间停止或切换会议，旧数据不进入新会，停止和生成命令不重放。补拉失败可见且可重试 | **PASS（自动化，jsdom/MOCK）** | 「AC-3 离线期间切换会议」：重连 status 为 B → 旧 A 的 utterances 被清（`utterances=[]`）、只拉 B 的 `utt_b`，无 A 残留；「离线期间会议已结束」：idle status + previous listening → `outcome='ended'`，对原 `mtg_end` 补到 `utt_last`，`meetingState='idle'`，`generateMeetingSummary`/`listMeetings` 未调（不重放写命令）；「补拉失败可见且可重试」：失败 → `phase='error'`、`error` 含 `network boom`、`meetingId='mtg_fail'` → `retryReconnectSync(apiOk)` → `done` + `utt_retry`；「区分无活动与最近历史」：`getCurrentMeeting=null` → `no_activity` 且不拉列表，有最近 → `recent_history`、`meetingId/hydratedMeetingId='mtg_hist'` 并补齐。 |
| **未验证（NOT_EXECUTED）** | — | 真实 Electron 双窗口各自连接的生产级断线重连；真实 WebSocket 网络断线与真实数据库 ID 集合的 E2E（任务卡 Required Tests 的 E2E 项未执行，未改 e2e 目录）；真实云端/声卡链路；无独立 Reviewer 复核。 |

## 4. 测试命令 / 退出码 / 结果（2026-12-22，workdir `F:\chongwu-projects\meeting-copilot`）

| 命令 | 退出码 | 结果 | 证据 |
|---|---:|---|---|
| `npm --prefix frontend test -- tests/wave21ReconnectCatchup.test.tsx`（**改前**） | 1 | **11 failed (11) — 1 file failed, 8.59s** | `RED_BEFORE.txt` |
| 同上（**改后**） | 0 | **1 file / 12 passed — 61.63s** | `TARGETED_TEST_AFTER.txt` |
| `npm --prefix frontend test -- tests/wsClient.test.ts tests/realtimeContract.test.ts tests/m4ExplainAskContract.test.ts tests/meetingStore.test.ts tests/m4MeetingStore.test.ts tests/wave21MeetingStateIsolation.test.ts tests/meetingPage.test.tsx tests/m4MeetingPage.test.tsx tests/m4FloatingOverlay.test.tsx tests/wave21StopThenSummary.test.tsx tests/wave21UnifiedStartConsent.test.tsx tests/productionModeAndReadiness.test.tsx` | 0 | **12 files / 67 passed — 34.01s** | `RELATED_TESTS_AFTER.txt` |
| `npm --prefix frontend test -- --reporter=dot`（全量，默认 5s 超时，宿主机并行负载） | 1 | 65 files：**60 passed / 5 failed（5 条 Test timed out in 5000ms：knowledgeBasePage、m5HistoryPage、m6Phase1ShellAndTheme、v101SettingsUxAndDashScope、wave16ExportMenu）**；377 passed / 382 | `FULL_TEST_AFTER.txt` |
| 上述 5 文件重跑 | 3 pass / 2 timeout → 单独重跑 m6Phase1 11 passed、v101 2 passed、wave16ExportMenu 5 passed | `FULL_TEST_RERUN_TIMEOUT_FILES.txt`、`FULL_TEST_RERUN_m6Phase1_OK.txt`、`FULL_TEST_RERUN_v101Settings_OK.txt`、`FULL_TEST_RERUN_wave16ExportMenu_OK.txt` |
| `npm --prefix frontend test -- --reporter=dot --testTimeout=20000`（全量，提高 per-test timeout 吸收并行负载） | 0 | **65 files / 383 passed — 151.66s** | `FULL_TEST_AFTER_TIMEOUT20S.txt` |
| `npm --prefix frontend run build:renderer` | 0 | ✓ built in 34.69s（既有 chunk >500kB 警告） | `BUILD_RENDERER_AFTER.txt` |
| `python tools/check-architecture.py` | 0 | Architecture gate PASSED: 5 checked / 0 skipped / 0 violations | `ARCH_OUTPUT.txt` |
| `npm --prefix frontend run typecheck` | 2 | 仅既有/并行非本卡错误：`electron/main.ts(265,74)`、`tests/wave18Updater.test.ts(3,50)` TS2307 electron-updater，另有同批并行新文件 `tests/wave21CloudDataScope.test.tsx(4,37)` TS6133；**本卡文件无新增 TS error** | `TYPECHECK_AFTER.txt` |
| `git diff --check` | 0 | 无空白错误 | `GIT_DIFF_CHECK.txt` |

- 环境：Windows 10.0.26200 · Node v22.23.2 · npm 10.9.8 · vitest 3.2.7。全量数字含同批其他任务并发改动（65 files / 383）。
- 边界：全部为 `MOCK`（jsdom + mock apiClient / deferred Promise），非真实网络、声卡、云端。`SKIPPED`: 0。

## 5. 回滚 / 遗留 / 待 Reviewer

- **回滚**：纯前端内存状态与可选回调；无 Schema / 存储 / 开关 / 迁移 / 数据影响。仅回退本卡在 wsClient.ts / connectionStore.ts / meetingStore.ts / MeetingPage.tsx / FloatingOverlayView.tsx 的增量并删除 `frontend/tests/wave21ReconnectCatchup.test.tsx`（保留 M21-FE-001/002/003/INT-001 上游改动）。
- **遗留风险 / 待 Reviewer**：① 重连后第一个 status 前若始终无 status，`reconnectSync.phase='pending'` 保持（不改既有行为；无超时预算值，未新增契约）。② active 判定依赖 status.meeting_id；recent_history 分支从 getCurrentMeeting 取最近记录并写 meetingId/hydratedMeetingId（不改既有 hydrate 的完整字段路径）。③ `partialsByChannel` 未在补拉时清空（不影响已定稿列表，待 Reviewer 确认）。④ 真实双窗/真实网络 E2E NOT_EXECUTED，仅以相同 store 代码路径结构证明主窗与悬浮窗一致。⑤ 全量测试在并行负载下偶发 5s 超时，已列单文件重跑全过与 20s 超时全量通过证据。
- **待 Reviewer**：按总计划 §7 独立复跑 `wave21ReconnectCatchup.test.tsx` 的 AC-1/2/3 反例及相邻场景（500ms 延迟、第三场会、连续重连），核对无越界文件改动。
