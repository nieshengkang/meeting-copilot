# M21-FE-003 连续会议状态隔离 — 执行报告

- **日期**：2026-12-22 · **工作组**：B · **角色**：Frontend
- **任务卡**：[M21-FE-003](../../../../issues/wave-21/M21-FE-003.md)（P1，审查问题 9）
- **基线**：`develop@f337d8ef4e4995e7bf1d3b5c95e8f0ea6e925fb9`（v1.12.2，Schema v7）
- **候选**：当前工作区未提交改动（按指令不 commit / 不 push，无候选 SHA）
- **上游**：M21-FE-001 未提交改动已在当前工作区（`meetingStore.ts` / `App.tsx` / `MeetingPage.tsx` / `FloatingOverlayView.tsx`）；本卡未回退它们。
- **关联裁决**：03 / 04 / 11 号裁决（Contract 03、Contract 04）。**无**契约 / Schema / 开关 / 版本号 / 台账变更。

## 1. 改动文件（本卡）

| 文件 | 改动 |
|---|---|
| `frontend/src/stores/meetingStore.ts` | 新增 `activeMeetingId` / `meetingEpoch` / `historyLoadSeq` 三个状态（`MeetingStoreState` + `INITIAL_STATE`）；新增 `isStaleMeetingEvent` 与 `createMeetingViewReset`；`handleStatusEvent` 只认权威 status 建立/切换活动会议并整场清空上一会的会话态（utterances/segments/qas/partials/renderedAttempts/regenerate*/feedback*/askDraft/rightDrawerTab/rightPreview/recluster/explainingNow/askingQuestion 等），`activeMeetingId` 在 idle 清 null、`meetingEpoch` 切会/回 idle 自增、`loadingHistory` 切换置 true、`hydratedMeetingId` 置 null；全部 WS 事件 handler 入口加 `isStaleMeetingEvent` 迟到对象门（transcript partial/final、segment.created、explain delta/done、ask delta/done、utterance.speaker.updated、speaker.updated、error），并去掉非 status handler 改写 `meetingId` 的赋值（只允许权威状态建立当前会话）；`hydrateCurrentMeeting` 以 `historyLoadSeq` + `meetingEpoch` 双核对（每个 await 后）、`meetingId` 对象核对；`loadUtterances` / `loadSegments` / `loadQas` / `renameSpeaker` / `reassignUtteranceSpeaker` / `requestReclusterSuggestions` / `applyReclusterSuggestions` / `triggerExplainNow` / `regenerateSegment` / `submitSegmentFeedback` / `askQuestion` / `openCitationPreview` / `syncMeetingKbScope` / `startReplay` 增加对象 + 代次守卫（迟到响应不落盘） |
| `frontend/tests/wave21MeetingStateIsolation.test.ts` | **新增** 10 个本卡测试：AC-1 A→idle→B 清场/未完成加载、A 迟到六类事件不改 B；AC-2 异步加载 / 说话人更新 / 重聚类 / 追问四个晚于 C 返回；相同会议重复加载代次；真实事件乱序；AC-3 空闲查阅 / 跨会偏好 / 后台纪要通知保留；同一会议重复 status 不清场 |

未改：`frontend/src/pages/MeetingPage.tsx`、`frontend/src/components/meeting/FloatingOverlayView.tsx`、`frontend/src/stores/connectionStore.ts`（主窗与悬浮窗共用同一 `useMeetingStore`，两处 `hydrateCurrentMeeting` effect 原样复用，无需再改）；未改契约 / Schema / 开关 / 版本号 / 受保护基线 / 台账；未 commit / 未 push。

## 2. 原问题复现与修复机制

- **原问题（复现）**：`handleStatusEvent` 在 `payload.meeting_id` 为 `null` 的 idle 后把 `meetingId` 置 null；下一次带 `meeting_id: 'B'` 的 listening 因 `switchedMeeting = Boolean(state.meetingId) && ...` 为 false 而不过滤旧 `utterances`，B 未完成加载时显示 A 的转写。各事件 handler 又执行 `meetingId: payload.meeting_id || state.meetingId`，A 迟到的 `explain.done` 可把当前 ID 改回 A；`hydrateCurrentMeeting` / `askQuestion` 等 await 后无代次/对象核对，B 的晚到响应覆盖 C。
- **修复机制**：把「活动会议（`activeMeetingId`，只由 `handleStatusEvent` 的 listening/paused 权威 status 建立）」与「最近查看记录（`hydratedMeetingId`，空闲查阅）」「加载代次（`meetingEpoch` 上下文代次 + `historyLoadSeq` 每次 hydrate 请求代次）」拆开。进入新会先 `createMeetingViewReset()` 全清上一会话态；非当前会议的事件在入口按 `activeMeetingId ?? meetingId` 丢弃；所有异步续写在写入前同时核对 `meetingEpoch`（代次）与 `meetingId`（对象），`hydrateCurrentMeeting` 另外以 `historyLoadSeq` 处理同会重复加载（只认最新一代）。
- **旧版失败证据**：`RED_BEFORE.txt` — 新测试 10 条中 **8 failed / 2 passed（exit 1）**（7 条初始场景 + 改后加严的说话人场景），典型：`expected [ { utterance_id:'utt_a1'…} ] to deeply equal []`、`expected 'mtg_b' to be 'mtg_c'`、`expected true to be false`（askingQuestion 残留）、`expected [ '最新一次加载','旧一次加载' ] to deeply equal [ '最新一次加载' ]`。
- **新版通过证据**：`TARGETED_TEST_AFTER.txt` — **1 file / 10 passed（exit 0）**。

## 3. Acceptance Criteria 逐条状态

| AC | 状态 | 实际观察值 / 预期 / 结论、证据 |
|---|---|---|
| **AC-1** A → idle → B 未完成加载时 B 不显示任何 A 内容；A 迟到的转写、解释、问答、错误和说话人事件不改 B | **PASS（自动化，jsdom/MOCK）** | `wave21MeetingStateIsolation.test.ts`「AC-1 A → idle → B」：A 有 1 utterance/1 segment/1 qa → idle 仍可看 A（保留空闲查阅）→ listening B 后 `meetingId='mtg_b'`、utterances/segments/qas=[]、partialsByChannel={}、renderedAttempts={}、rightDrawerTab='ask'、rightPreview.docId=null、askDraft 空、loadingHistory=true，hydrate B 前不显示 A；hydrate B 后只显示 B。同文件「A 迟到…不改 B」：逐项注入 A 的 partial/final/explain delta/explain done/ask delta/ask done/utterance.speaker.updated/speaker.updated/error（含 meeting_id=A）后，B 的 meetingId、全部会话态与快照逐字节相等。 |
| **AC-2** B 的异步加载、说话人更新、重聚类和追问响应晚于 C 返回时，C 的 ID、文本及加载状态均正确 | **PASS（自动化，jsdom/MOCK）** | 同文件 4 条「AC-2 …晚于 C 返回」：延迟 Promise 下 B hydrate 晚到仍保留 C 的 `meetingId='mtg_c'`、文本 `C 的转写`、`loadingHistory=false`；说话人更新（同 utterance_id 的旧响应）不改 C 的文本/说话人；重聚类旧响应后 `recluster.status='idle'` 且 suggestions=[]；追问旧响应后 qas=[]、askingQuestion=false、askDraft 空。另「相同会议重复加载」旧一代晚到被丢弃（只留 `最新一次加载`）；「真实事件乱序」explain.done 先于 segment.created 仍生效而夹带 A 增量被忽略。 |
| **AC-3** 保留既有空闲查阅、按会议跳历史、后台纪要通知和跨会偏好；主窗和悬浮窗表现一致 | **PASS（自动化，jsdom/MOCK）** | `AC-3 保留…`：idle 仍能看到 A 的 utterances；进入 B 后 `selectedKbIds` / `bookmarkedSegmentIds` / `backgroundSummary`（generating、meetingId=mtg_a）保持；idle 后无 target 的 hydrate 仍载入最近记录 `mtg_latest`。`同一会议重复 status 不清空其内容` 通过（防止切会判定误伤）。主窗 `MeetingPage.tsx:525-527` 与悬浮窗 `FloatingOverlayView.tsx:153-155` 使用同一 `hydrateCurrentMeeting` 分支与同一 store 代码（无独立实现），未改其行为；按会议跳历史/后台通知路径未动（`MeetingPage.tsx:784-788`/App `onNavigateToHistory`）。 |

**未验证项（NOT_EXECUTED）**：真实 Electron 双窗口端到端（jsdom 之外的 process 级 storage/窗口）、真实 WebSocket 时序回放、真实 Windows 声卡/云端 Key 链路、`npm --prefix frontend run build` 的 electron 段（被 M21-OPS-001 已知 `electron-updater` TS2307 阻塞）；无独立 Reviewer 复核。

## 4. 测试命令 + 退出码 + 结果（2026-12-22，workdir `F:\chongwu-projects\meeting-copilot`）

| 命令 | 退出码 | 结果 |
|---|---:|---|
| `npm --prefix frontend test -- tests/wave21MeetingStateIsolation.test.ts`（**修复前**） | 1 | **8 failed / 2 passed（10）**（`RED_BEFORE.txt`） |
| `npm --prefix frontend test -- tests/wave21MeetingStateIsolation.test.ts`（**修复后**） | 0 | **1 file / 10 passed**（3.18s，`TARGETED_TEST_AFTER.txt`） |
| `npm --prefix frontend test -- tests/meetingStore.test.ts tests/m4MeetingStore.test.ts tests/meetingKbScope.test.ts tests/wave17AttemptReset.test.ts tests/wave17StreamingFailureState.test.tsx tests/wave18Recluster.test.tsx tests/m4MeetingPage.test.tsx tests/m4FloatingOverlay.test.tsx tests/meetingPage.test.tsx tests/productionModeAndReadiness.test.tsx tests/wave21UnifiedStartConsent.test.tsx` | 0 | **11 files / 77 passed**（16.50s，`RELATED_TESTS_AFTER.txt`） |
| `npm --prefix frontend test` | 0 | **59 files / 321 passed**（62.58s，`FULL_TEST_AFTER.txt`；前基线 58/311，+1 file/+10） |
| `python tools/check-architecture.py` | 0 | PASS：5 checked / 0 skipped / 0 violations（`ARCH_OUTPUT.txt`） |
| `npm --prefix frontend run build:renderer` | 0 | PASS，built in 11.70s（chunk >500kB 既有警告，`BUILD_RENDERER_AFTER.txt`） |
| `npm --prefix frontend run typecheck` | 2 | 仅既有 M21-OPS-001 TS2307：`electron/main.ts(250,74)` / `tests/wave18Updater.test.ts(3,50)` `cannot find electron-updater`；本卡无新增错误（`TYPECHECK_AFTER.txt`） |
| `git diff --check` | 0 | 无空白错误 |

- 证据文件均在本目录：`RED_BEFORE.txt`、`TARGETED_TEST_AFTER.txt`、`RELATED_TESTS_AFTER.txt`、`FULL_TEST_AFTER.txt`、`ARCH_OUTPUT.txt`、`BUILD_RENDERER_AFTER.txt`、`TYPECHECK_AFTER.txt`。
- 环境：Windows 10.0.26200 · Node v22.23.2 · npm 10.9.8 · vitest 3.2.7。
- 边界：本卡测试为 `MOCK`（jsdom + mock apiClient 延迟 Promise），非真实网络/声卡。`SKIPPED`: 0。

## 5. 回滚 / 遗留 / 待 Reviewer

- **回滚**：纯前端状态逻辑，无 Schema/存储/开关/迁移/数据影响。撤销 `frontend/src/stores/meetingStore.ts` 本卡增量（保留 M21-FE-001 前置改动）并删除 `frontend/tests/wave21MeetingStateIsolation.test.ts` 即回原工作区前态。
- **遗留风险 / 待 Reviewer 核验**：① 迟到的 `error` 事件若无 `meeting_id`（`WsErrorPayload` 类型无该字段，后端 explain error 实际带），改按 `segment_id`/`ask_id` 是否仍在当前会话判定；真实通道 error 的归属依赖这一兜底。② `handleStatusEvent` 把任何非 idle 新 `meeting_id` 当作新会（权威 status 信任面），若 WS 为乱序旧 status 会以 status 为准。③ 未做真实双窗 E2E，主窗/悬浮窗一致性为共享 `useMeetingStore` 的结构性结论。④ `loadingHistory:true` 在进入新会后立即置位（等待 effect hydrate）——若 `apiClient` 缺失则保持 true 的显示边界待 Reviewer 确认。
- **待 Reviewer**：按总计划 §7 独立复跑本卡测试与 AC-1/2 反例（含换第三场会、同会重复加载）；确认无越界文件改动。

**候选状态声明**：上述结果均是本地工作区未提交候选的自测，非独立复核结论，不宣称整卡生产验收通过。
