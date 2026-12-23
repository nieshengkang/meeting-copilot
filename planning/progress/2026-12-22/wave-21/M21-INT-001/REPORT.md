# M21-INT-001 交付报告 — 结束确认后再生成纪要

- 任务卡：[M21-INT-001](../../../../issues/wave-21/M21-INT-001.md) · P0 · 工作组 A · Backend + Frontend
- 日期：2026-12-22
- 基线：`develop@f337d8ef4e4995e7bf1d3b5c95e8f0ea6e925fb9`（v1.12.2 / Schema v7）
- 候选：当前工作区未提交改动（按要求不 commit / 不 push，无候选 SHA）
- 上游：M21-BE-002 / M21-BE-003 / M21-FE-003 的未提交改动已在当前工作区，未回退（另含 M21-FE-001 等并行改动）
- 状态：**可做部分已实现并自测；D1 涉界项 BLOCKED，整卡未标通过**

## 1. 改动文件（本卡增量）

| 文件 | 改动 |
|---|---|
| `backend/app/domain/v1enh/service.py` | `V1EnhService.generate_summary` 增加同会议并发 single-flight：`_summary_inflight` 共存一个 `asyncio.Task`，同会议并发请求共享同一次 LLM 生成；新增 `_generate_summary_impl`：生成前快照 `baseline`，生成返回后若 `content_md/updated_at` 已被改动（在途人工编辑）或已出现新 summary，则保留现稿不回写（不改 Schema/字段） |
| `frontend/src/stores/meetingStore.ts` | 新增本地结束协调状态 `stopFlow`（phase: idle/stopping/verifying/generating/done/error）+ `confirmStopMeeting` / `continueStopFlowAfterIdle` / `requestStopMeetingConfirmation`；确认时快照目标会议 id、标题、自动生成选项，只发一次 `sendControl('stop')`；`handleStatusEvent` 的 idle 后按会议 ID 调 `listMeetings`（回退 `getCurrentMeeting`）核验 `status === 'ended'` 才 `startBackgroundSummary`；同源 localStorage `mc.meeting.stopFlowClaim` 做双窗口领取去重；15s 内部兜底（工程值，非 D1 契约预算）只置 error 不报成功 |
| `frontend/src/pages/MeetingPage.tsx` | `handleConfirmStopMeeting` 改走 `confirmStopMeeting(sendControl, apiClient, {autoGenerateSummary})`，不再 stop 后立即 `startBackgroundSummary`；新增 `stopConfirmRequestSeq` 监听（托盘点结束 → 同一个确认框）；`backgroundSummary` done/error 的 toast + 桌面通知移入 effect 且按 meetingId 去重（只通知一次）；重写 `handleConfirmStopMeeting` 的已删旧 `.then` 通知 |
| `frontend/src/components/meeting/FloatingOverlayView.tsx` | 悬浮窗 `handleConfirmInlineStop` 改走同一个 `confirmStopMeeting(sendControl, apiClient, {autoGenerateSummary:true})`（与主窗默认勾选一致） |
| `frontend/src/App.tsx` | 托盘/全局 `stop-meeting` 分支：`setActiveTab('meeting')` 后 `store.requestStopMeetingConfirmation()`（走主窗同一个结束确认框，不跳过确认） |
| `backend/tests/test_wave21_int001_stop_summary.py` | 新增本卡后端红/绿测试（6 条）：同会议并发去重、并发 force 去重、在途人工编辑保护、旧 summary 不静默重写、可控 Event 阻塞末句→放行→FINAL_DECISION→首次纪要→普通重取、永不返回无 summary 成功记录 |
| `frontend/tests/wave21StopThenSummary.test.tsx` | 新增本卡前端测试（8 条）：WS/HTTP 顺序（不先 HTTP，idle+按 ID 核验 ended 才生成）、取消不停止、取消自动纪要只停止、双击/双窗口去重、只通知一次、A→B 不取错会议、超时只报错、悬浮窗/托盘同一入口 |
| `frontend/tests/m5HistoryPage.test.tsx` | 旧 M5 stop→summary 用例按新协议补：确认后先派发 status idle（并让 getCurrentMeeting 返回 ended）再断言 generate；见 §4 注 |

未改：Contract / Schema / 默认开关 / 版本号 / 受保护基线 / 台账；未 commit、未 push。未改 `routes_v1enh.py` / `storage/v1enh_repo.py`（本卡无需改）。未新增对外字段、事件、状态、缓存版本或超时预算契约值。

## 2. 原问题复现与修复机制

- 原问题（基线）：`MeetingPage.tsx:804` 发 `stop` 后立即 `startBackgroundSummary → POST /api/v1/meetings/{id}/summary`。ASR 停止仍要等末句（BE-003 之前 150ms 就丢；BE-003 之后 wait drain），此窗口内 `generate_summary` 会读到未含 FINAL_DECISION 的 utterances 并先落 summary；之后普通重取（非 force）永远返回缺句旧稿。
- 修复机制（全部走现行 Contract 既有元素：WS control stop → status idle → `GET /api/v1/meetings` 的 status → POST summary）：
  1. `confirmStopMeeting`：快照 `activeMeetingId ?? meetingId`、`meetingTitle`、`autoGenerateSummary`；`stopFlow.phase=stopping`；调用一次 `sendControl('stop')`；**不发 HTTP**。重复调用（双击）因 phase 门禁返回 false；同源 localStorage claim 挡住第二窗口并发。
  2. `handleStatusEvent(payload.state==='idle')` → `continueStopFlowAfterIdle()` → `verifyMeetingEndedById(apiClient, meetingId)`：`listMeetings({limit:200,offset})` 找到该 id 且 `status==='ended'`（回退 `getCurrentMeeting()`）；不核验通过就置 `stopFlow.error`（不成功、不生成）。不是“任意 idle”就放行。
  3. 核验通过且 `autoGenerateSummary===true` → `startBackgroundSummary(apiClient, meetingId, title)` → 唯一一次 `POST .../summary`（按会议 ID）→ `backgroundSummary.status='done'` → 单次 toast + 系统通知（effect 按 meetingId 去重）。`autoGenerateSummary===false` → phase done 不生成。
  4. 后端 `V1EnhService.generate_summary`：同会议并发 single-flight（`asyncio.shield` 共享 task）→ 只 1 次 LLM；生成中人工 `update_summary` 的稿不被在途结果覆盖（比较 baseline 的 content_md/updated_at）；已有 summary 的普通 `generate_summary` 原样返回，不静默重写。
  5. 超时：内部 `STOP_END_CONFIRM_TIMEOUT_MS=15000` 仅为前端工程兜底（非契约值），超时只置 `stopFlow.phase='error'`，无成功记录；D1 的“末句确认超时预算/不完整风险提示”未定义，记 BLOCKED（见 §3）。

## 3. Acceptance Criteria 逐条状态

| AC | 状态 | 实际观察 / 预期 / 结论 · 证据 |
|---|---|---|
| **AC-1** | **PASS（自动化 MOCK/stub；真实链路 NOT_EXECUTED）** | 前端 `AC-1 前端顺序`：确认后 events 严格 `['control:stop']`（无 HTTP）、`generateMeetingSummary` 未调；`handleStatusEvent(idle)` 后 events 严格 `['control:stop','http:listMeetings','http:generateSummary']`，generate 恰 1 次且 with('mtg_int_1')。后端 `test_blocked_final_then_release_first_summary_contains_final_decision`：Event 阻塞 `stop()` 期间 meeting 非 ended、`get_summary is None`；gate.set() 后 `list_utterances==['周三交付','FINAL_DECISION']`、status==ended，首次 `generate_summary` 的 content 含 FINAL_DECISION、LLM prompt 含两句，再 `generate_summary` 同内容；`test_concurrent_generate_summary_same_meeting_coalesces_to_one_llm_call`（3 并发→`len(llm.calls)==1`）与 `test_concurrent_force_regenerate_same_meeting_does_not_double_generate`、`test_force_regenerate_does_not_overwrite_manual_edit_saved_during_generation` 佐证强制/旧请求不互覆。证据：`FRONTEND_TARGETED_AFTER.txt`、`BACKEND_TARGETED_AFTER.txt`。 |
| **AC-2** | **PASS（自动化, jsdom/MOCK；托盘 App 级 e2e NOT_EXECUTED）** | `AC-2：取消不停止…`：取消后未 stop、stopFlow idle；取消勾选后仅 stop、idle 后 `generateMeetingSummary` 0 次、backgroundSummary idle（默认 checkbox true）。`AC-2：双击…`：二次 confirm 返回 false、sendControl 1 次、生成 1 次、toast.success 1 次（重复 idle 也不增）。`AC-2：双窗口并发…`：已有同会议 claim 时 confirm false、sendControl 0。`AC-2：悬浮窗…`：floating-stop-btn → 确认条 → sendControl stop → idle 后 generate 1 次。`AC-2：托盘…`：requestStopMeetingConfirmation 让主窗出现 stop-meeting-confirm-modal 且未直接 stop（App.tsx onGlobalAction→requestStopMeetingConfirmation 为源码同路径，未做 App 级渲染 e2e）。 |
| **AC-3** | **部分 PASS（自动化）；停止失败 / 掉线再连 未单独验证** | PASS：`AC-3：A 结束紧接 B 开始…`（A 流确认后 B listening：`meetingId==='mtg_b'`，最终 generate 仅 with('mtg_a') 非 B）；`AC-3：超时…`（vi.advanceTimersByTime(15000)→phase error、generate 0、backgroundSummary 非 done）；`test_existing_summary_is_not_silently_rewritten_by_ordinary_generate`（旧稿原样）；全量含 BE-001 `test_summary_empty_regenerate_does_not_overwrite_previous_or_manual`（重生成失败保留旧稿）。实现有 sendControl 抛错→`stopFlow.error`，未单独自动化（NOT_EXECUTED）；WS 掉线重连后 status idle 继续的路径未单独模拟（NOT_EXECUTED）。 |
| **AC-4** | **BLOCKED（D1 未裁决）** | D1 未裁决：末句确认超时预算/语义、不完整提示（新状态/事件/文案）、会中手动请求行为、结束并退出是否等纪要、人工编辑优先级。按现行契约可做部分已做：未新增状态/事件/缓存版本/超时预算契约值；超时只置本地 error 不出现无提示成功（`AC-3：超时…`）；手工在会中请求的兼容行为未改代码路径、未单独验证（NOT_EXECUTED）。 |

**D1 BLOCKED 清单**（不得当成已验收）：① 末句确认超时预算数值与语义；②「不完整风险」显式状态/事件/文案；③ 会中手动请求纪要的约定行为；④ 结束并退出是否等待纪要；⑤ 人工编辑优先级；⑥ 新增状态/事件/缓存版本。上述均未新增契约值。

## 4. 测试命令 / 退出码 / 结果

（workdir 均为仓库根；`$env:PYTHONUTF8='1'`）

| # | 命令 | 退出码 | 结果 | 证据 |
|---|---|---:|---|---|
| B1 红 | `backend\.venv\Scripts\python.exe -m pytest backend/tests/test_wave21_int001_stop_summary.py -q`（改代码前） | 1 | **3 failed, 3 passed, 1 warning — 2.62s**（并发 3 calls vs 1、人工稿被覆盖失败；两条阻塞末句+旧稿测试通过，属 BE-003 上游已修） | `BACKEND_RED_BEFORE.txt` |
| B2 绿 | 同上（改后） | 0 | **6 passed, 1 warning — 4.63s** | `BACKEND_TARGETED_AFTER.txt` |
| B3 相关 | `backend\.venv\Scripts\python.exe -m pytest backend/tests/test_v1enh_api.py backend/tests/test_v1enh_unit.py backend/tests/test_wave21_be001_empty_response_isolation.py backend/tests/test_wave21_be002_summary_coverage.py backend/tests/test_wave21_int001_stop_summary.py -q` | 0 | **69 passed, 1 warning — 9.27s** | `RELATED_BACKEND_AFTER.txt` |
| B4 全量 | `backend\.venv\Scripts\python.exe -m pytest backend/tests -q -rs` | 0 | **556 passed, 1 warning — 178.19s** | `FULL_BACKEND_AFTER.txt` |
| F1 红 | `npm --prefix frontend test -- tests/wave21StopThenSummary.test.tsx`（改代码前，6 条版） | 1 | **6 failed (6) — 18.67s**（确认后立即 generate 被断言拦；stopFlow/confirmStopMeeting 不存在） | `FRONTEND_RED_BEFORE.txt` |
| F2 绿 | 同上（改后，含后补悬浮窗/托盘 2 条） | 0 | **8 passed (8) — 7.56s** | `FRONTEND_TARGETED_AFTER.txt` |
| F3 全量(初次) | `npm --prefix frontend test`（8 条补齐前） | 0 | **61 files / 340 passed — 88.27s** | `FULL_FRONTEND_AFTER_6TEST.txt` |
| F3' 全量重跑 | `npm --prefix frontend test`（8 条补齐后） | 1 | **1 failed / 60 passed files；341 passed / 342**：`tests/v101SettingsUxAndDashScope.test.tsx` Test timed out in 5000ms（无关既有设置页用例）；该文件单独复跑 **2 passed — 6.90s**（`V101_RERUN.txt`）→ 环境性超时，未计为通过 | `FULL_FRONTEND_AFTER_RETRY.txt` |
| F4 类型 | `npm --prefix frontend run typecheck` | 2 | 仅既有 TS2307：`electron/main.ts(250,74)`、`tests/wave18Updater.test.ts(3,50)` cannot find module 'electron-updater'（M21-OPS-001 已知；本卡无新增错误） | `TYPECHECK_AFTER.txt` |
| F5 构建 | `npm --prefix frontend run build:renderer` | 0 | **✓ built in 14.43s**（chunk >500kB 既有警告） | `BUILD_RENDERER_AFTER.txt` |
| A1 架构 | `python tools/check-architecture.py` | 0 | **Architecture gate PASSED: 5 checked, 0 skipped, 0 violations** | `ARCH_AFTER.txt` |
| G1 | `git diff --check` | 0 | 无空白错误 | 见本报告 |

- `m5HistoryPage.test.tsx` 的旧 stop→summary 用例按新协议更新（原断言“确认即 generate”与旧缺陷同义，已改为确认→status idle→核验→generate；`getCurrentMeeting` 桩返回 ended）。F3 初跑 340 包含此更新。
- 全部为 `MOCK`/`stub`（jsdom + 假 ASR 会话 + 桩 LLM + 真实临时 SQLite/`tmp_path`）。`SKIPPED`: 0；无真实云端/声卡。
- 基线全量数字参考：M21-FE-003 报告 59 files/321 passed；本轮补测后 61 files/342（1 条超时如上）。

## 5. 未验证项 / 边界

- **NOT_EXECUTED**：真实 Windows WASAPI 声卡与真实云端 ASR/LLM、真实 150ms 延迟（用 stub 可控 Event 的等价位）；真实 Electron 双窗口/托盘进程级 e2e；e2e 套件未跑。
- **NOT_EXECUTED**：停止失败（sendControl 抛错）专门用例、WS 掉线重连专门用例。
- **NOT_EXECUTED**：会中手工请求 summary 的兼容行为单独验证（代码未改该路径）。
- **BLOCKED**：D1 全部涉界项（见 §3 D1 清单）。
- 无独立 Reviewer 复核；本报告是执行者自测，不是验收结论。
- 未 commit/push，候选无 SHA。

## 6. 回滚 / 风险 / 待 Reviewer

- 回滚：只回退本卡在 `backend/app/domain/v1enh/service.py`（新增 asyncio import、`_summary_inflight` 字段、`generate_summary` → `_generate_summary_impl` 拆分）与 `frontend/src/stores/meetingStore.ts`、`frontend/src/pages/MeetingPage.tsx`、`frontend/src/components/meeting/FloatingOverlayView.tsx`、`frontend/src/App.tsx` 的增量（保留上游 M21-BE-002/BE-003/FE-003/FE-001 改动），并删本卡两个测试文件、恢复 `frontend/tests/m5HistoryPage.test.tsx` 的补充段；无 Schema/迁移/数据影响。
- 数据兼容：无 Schema 改动；`generate_summary` 返回字段不变；旧 summary 不静默重写。
- 遗留风险：`STOP_END_CONFIRM_TIMEOUT_MS=15000`、claim TTL 30000ms 都是内部工程值（非 D1 契约预算）；`listMeetings` 分页仅前 5 页/200 条；跨窗口 claim 依赖同源 localStorage；toast 去重为组件 ref。
- 待 Reviewer：复跑 B2/F2、核对未越界；确认 D1 边界未偷偷新增；用 500ms/第三场会等相邻场景复核。
