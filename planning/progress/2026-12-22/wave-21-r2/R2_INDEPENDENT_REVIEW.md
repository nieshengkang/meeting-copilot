# Wave 21-R2 独立复核报告

- **日期**：2026-12-22
- **角色**：独立只读 Reviewer（未修改任何源码、测试、`WORK_STATE.md`、`BOARD.md` 或排除目录；未 commit / 未 push）
- **基线**：`develop@f337d8ef4e4995e7bf1d3b5c95e8f0ea6e925fb9` 未提交工作区（无候选 SHA，含未跟踪测试文件）
- **验收编号依据**：[Wave21_Independent_Review.md](file:///C:/Users/Lenovo/.codex/visualizations/2026/12/22/01a29bb4-e29f-7ef3-a461-0cd8e28670da/Wave21_Independent_Review.md) 的 `R1–R10` 与 [Wave21_R1_Recheck.md](file:///C:/Users/Lenovo/.codex/visualizations/2026/12/22/01a29bb4-e29f-7ef3-a461-0cd8e28670da/Wave21_R1_Recheck.md) 反例
- **复核结论（Round 1）**：**`修改后复审`**（见下文 §1–§7，完整保留）
- **复核结论（Round 2 复审）**：**`修改后复审`（仅余 `F2-b` 复合引导词 1 处小修；其余 F1/F3/F4/F5/F7/F8 全部关闭，F6 诚实保留为 `BLOCKED (D3)`）** — 详见文末 [§8 Round 2 复审结果](#8-round-2-复审结果2026-12-22)
- **复核结论（Round 3 复审）**：**`修改后复审`（`F2-b` 功能与回归已全部通过，但新正则引入指数级回溯 ReDoS `F2-c`，需 1 行替换为无歧义线性正则后再签收）** — 详见文末 [§9 Round 3 复审结果](#9-round-3-复审结果2026-12-22)
- **最终结论（Round 4 复审）**：**`建议合并`（仅限 MOCK / 协议桩 / 合成数据 / 临时库范围内的 `R1–R10` 返工；合并前须先锁定候选提交 SHA，真实声卡/云端 Key/NSIS 安装包/双窗口真机并发仍为 `NOT_EXECUTED`，`F6` 及 D1/D3/D4/D5/D6 保持 `BLOCKED`）** — 详见文末 [§10 Round 4 最终结论](#10-round-4-最终结论2026-12-22仅-f2-c)

> [!IMPORTANT]
> 本轮 `R1–R10` 返工对原复核给出的精确反例均已转绿（独立复跑 `test_wave21_r2_regressions.py` **30/30 PASS**、`wave21R2Regressions.test.tsx` **9/9 PASS**、架构门禁 **5/5 PASS**、`git diff --check` 退出码 `0`），**但对抗式审查新复现了 2 项明确失效（R7 漏码致无法重试、R9 引导词绕过引用校验）与多项中低危边界缺陷（R10 解析绕过、R1 暂停/关麦静默超时、R2 退出桥换会挂死/等待纪要、R5 无暂存二进制等长漏检、R8 Qwen 空完成包误报超时）**。建议补修上述缺陷后再复审。

---

## 1. R1–R10 逐项复核总表

| 编号 | 级别 | 结论 | 独立复核依据 | 备注 / 裁决边界 |
|---:|---:|---|---|---|
| **R1** | P0 | **PARTIAL** | 10 帧排空、第 11 帧冻结拒收（`accepted_11=False, sent=10, dropped=2, dropped_on_close=0`）、计费移至 `send_frame` 后、`collected>0 && sent==0` 不按墙钟计费、stop 超时上报均已通过；**但** `toggle_mic(False)` 与 `pause` 超时静默丢帧（见 **F4**） | `BLOCKED (D1/D6)`：契约超时预算、对外状态字段、超限策略与计费口径未改，仅作内部安全上限 `1.0s` |
| **R2** | P0 | **PARTIAL** | A 生成纪要挂起时 B 可正常 `confirmStopMeeting` 并完成 `stop→idle→ended→done`，`stopFlowRuntimes` 按 `flowId` 隔离且 `ended` 后立即释放停会锁；**但** `requestQuitStopMeeting` 在 A 被 B 替换或 A 由 `stopping` 转 `generating` 时存在挂死/等待纪要问题，`stopping` 被替换还会遗留旧 `runtime`/claim（见 **F5**） | `BLOCKED (D1)`：退出不触发纪要维持现行；`localStorage` 跨窗口先读后写仍非原子锁 |
| **R3** | P0 | **PASS** | `reconcileAfterReconnect`（`meetingStore.ts:2696-2867`）与 `retryReconnectSync`（`:2869-2955`）均在入口固定 `startEpoch = meetingEpoch`，在首次写入 `meetingId/title` 前、`await Promise.all` 前后、全部 `set` updater 与 `catch` 分支均复核 `connectionGeneration` / `reconnectSync.generation` / `meetingEpoch`；`recent_history` 与 `!sync.meetingId` 分支在已有活动会议时均放弃；`handleStatusEvent:1942` 在进/离会议均递增 `meetingEpoch` | 仅限 Vitest/jsdom 单窗模拟；真实双窗口 Electron 并发归 `M21-QA-002`（`NOT_EXECUTED`） |
| **R4** | P0 | **PASS** | `_ensure_meeting_ended`（`v1enh/service.py:213-229`）同时校验 `meeting.status != "ended"` 与 `is_meeting_active_fn(meeting.id)`，在 `generate_summary` 入口（查 `_summary_inflight` 与缓存前）、`_generate_summary_impl` 入口及 `upsert_summary` 前三处复核；单飞（`:250-267`）与手动编辑保护（`:302-307`）逻辑完整 | `BLOCKED (D1)`：会中是否允许独立不落盘草稿未决，当前按 `fail-closed` 拒绝 |
| **R5** | P0 | **PARTIAL** | `cleanup_staging_files` 仅删除 SHA-256 与磁盘一致的冗余暂存；等长 `.txt`（`AAAA→CCCC`）在删除 `.tmp` 后 `audit_consistency()` 返回 `ok=False`（`file_content_mismatch`）；未归属 `.tmp` 两次 `recover_after_restart()` 幂等保留并报 `staging_file_present`；**但**真实 `.docx` 等长覆盖在删除 `.tmp` 后返回 `ok=True`（见 **F6**） | `BLOCKED (D3)`：无持久摘要/恢复日志；仅 `.md/.txt/.csv` 支持无 `.tmp` 重解析对比 |
| **R6** | P0 | **PASS** | `_get_kb_sync_lock(kb_id)`（`threading.RLock`）与 `_bump_kb_epoch(kb_id)` 覆盖 `delete_kb`、`reindex_kb`、`upload_document(overwrite)`、`update_document`、`reparse_document`、`delete_document` 的提交窗口；反序（先删再 `reindex_kb`）、`reindex` 途中 `update_document(enabled=False)`、线程级 `asyncio.to_thread(delete_document)` 与 `reindex_kb` 交错均独立探针通过，0 孤儿、`audit_ok=True` | 无需额外裁决 |
| **R7** | P1 | **FAIL** | `AUDIO_DEVICE_UNAVAILABLE` 及白名单内错误码可释放锁并重试；**但** `START_CONTROL_ERROR_CODES`（`meetingStore.ts:218-228`）遗漏 `PROVIDER_AUTH_FAILED`、`NETWORK_PROXY_FAILED`、`NETWORK_DNS_FAILED`、`NETWORK_TLS_FAILED`，而后端 `session.start()` 可直接抛出并在 `ws_events.py:206-214` 仅回 `error` 无 `status`，导致 `startRequestPending` 永久卡死（见 **F1**）；同步 `throw` 分支也漏清 `pendingStartKbIds`（见 **F8**） | 无需新增契约字段 |
| **R8** | P1 | **PARTIAL** | 火山/百炼 Paraformer/百炼 Qwen3/腾讯 4 协议共用 `bounded_asr_stop_sequence` 单调截止时间；阻塞 `_send_lock` + `stop_drain_timeout_s=0.02` 时 4 协议均在 `0.030–0.032s` 退出并报告 `complete=False, reason=send_timeout, sent=0`；早断与单侧失败传播已接入；**但** Qwen3 收到空 `completed` 转写不置终态导致静音 commit 误报 `terminal_timeout`（见 **F7**） | `BLOCKED (D1)`：停止超时预算契约值与对外「未收齐」字段未改 |
| **R9** | P1 | **FAIL** | `。[#1]`、`\n[#1]`、`\n- [#1]`、`\n\n- [#1]`、`（见[#1]）`、连续独立 `\n[#1]\n[#1]` 与零证据 `\n- [#99]` 均已拦截；**但**引导词型独立引用 `退款期限为30天。见[#1]`、`详见[#1]`、`来源：[#1]` 全部返回 `flagged=False` 漏检（见 **F2**） | `BLOCKED (D5)`：Contract 04 关于合法 `[#2]` 时是否补 `[#1]` 与阈值标定未改 |
| **R10** | P1 | **PARTIAL** | 纯七标题、注释、空子标题、空引用块、空表格分隔行均被拒；`暂无` / `本次会议无新增需求变更点` 通过；`force_regenerate` 返回重复标题时抛出 `duplicate_sections` 且保留原纪要；**但**波浪号围栏 `~~~`、多行 HTML 注释 `<!-- ... -->` 内伪章节及未闭合注释 `<!-- todo` 可绕过校验被接受（见 **F3**） | 无需新增契约字段 |

---

## 2. 缺陷清单（按严重度排序）

### F1（High｜R7）`START_CONTROL_ERROR_CODES` 遗漏鉴权与网络类错误码，启动失败仍会永久锁死
- **位置**：[meetingStore.ts](file:///f:/chongwu-projects/meeting-copilot/frontend/src/stores/meetingStore.ts#L218-L228)、[service.py](file:///f:/chongwu-projects/meeting-copilot/backend/app/domain/realtime/service.py#L1370-L1374)、[ws_events.py](file:///f:/chongwu-projects/meeting-copilot/backend/app/api/ws_events.py#L206-L214)
- **触发步骤**：
  1. 配置错误的 ASR API Key 或错误代理/DNS/TLS，点击开始会议。
  2. `dashscope_asr.py` / `volcengine_asr.py` / `tencent_asr.py` / `network_diagnostics.py` 在 `session.start()` 抛出 `AppError`，实测代码集包含 `PROVIDER_AUTH_FAILED`、`NETWORK_PROXY_FAILED`、`NETWORK_DNS_FAILED`（及 `ErrorCode.NETWORK_TLS_FAILED`）。
  3. `realtime/service.py:1371` 原样 `raise` `AppError`，`ws_events.py:206-214` 仅发 `error` 不发 `status`。
  4. `meetingStore.ts:2530-2536` 检查 `START_CONTROL_ERROR_CODES.has(payload.code)` 返回 `false`。
- **影响**：`startRequestPending` 保持 `true`、`pendingStartKbIds` 未清空，用户修复 Key/网络后同窗口无法直接重试，只能重连或重启。
- **建议修复**：将 `PROVIDER_AUTH_FAILED`、`NETWORK_DNS_FAILED`、`NETWORK_PROXY_FAILED`、`NETWORK_TLS_FAILED` 纳入 `START_CONTROL_ERROR_CODES`（并补回归用例）；同时评估为 `startRequestPending` 增设前端超时或直接对照后端 `ErrorCode` 枚举维护。

### F2（Medium｜R9）引导词型独立引用绕过冲突校验
- **位置**：[evidence.py](file:///f:/chongwu-projects/meeting-copilot/backend/app/domain/explain/evidence.py#L1159)、[evidence.py](file:///f:/chongwu-projects/meeting-copilot/backend/app/domain/explain/evidence.py#L1292-L1296)
- **触发步骤**：证据仅为 `退款期限为7天`，调用 `validate_citation_references` 传入以下文本：
  - `'退款期限为30天。见[#1]'`
  - `'退款期限为30天。详见[#1]'`
  - `'退款期限为30天。来源：[#1]'`
- **影响**：`own_claim` 分别为 `'见'` / `'详见'` / `'来源：'`，匹配 `_SUBSTANTIVE_TEXT_RE = [0-9A-Za-z\u4e00-\u9fff]`，于是 `has_own_claim=True`，不再回溯 `last_claim_text`（`'退款期限为30天。'`），三条均实测返回 **`flagged=False`**，与原 R9 `"退款期限为30天。[#1]"` 属同类绕过。
- **建议修复**：在判定 `has_own_claim` 前剥离常见引导词前缀（如 `见/详见/参见/来源/依据/参考/出自/见上` 及冒号），若剥离后无实质声明则回溯 `last_claim_text` 参与冲突校验。

### F3（Medium｜R10）`_validate_summary_sections` 存在 `~~~` 围栏与 HTML 注释解析绕过
- **位置**：[summary.py](file:///f:/chongwu-projects/meeting-copilot/backend/app/domain/v1enh/summary.py#L362-L366)、[summary.py](file:///f:/chongwu-projects/meeting-copilot/backend/app/domain/v1enh/summary.py#L375)、[summary.py](file:///f:/chongwu-projects/meeting-copilot/backend/app/domain/v1enh/summary.py#L417-L436)
- **触发步骤**：
  1. 缺失某必需 H2 章节，将其正文放在波浪号代码围栏 `~~~\n## 3. ...\n正文\n~~~` 中。
  2. 缺失某必需 H2 章节，将其正文放在多行注释 `<!--\n## 3. ...\n正文\n-->` 中。
  3. 某章节正文仅为未闭合注释 `<!-- todo`。
- **影响**：独立探针实测三种情况全部 **`ACCEPTED`**；此外 `_CODE_FENCE_RE` 未核对围栏字符/长度及关闭行禁止 info string。
- **建议修复**：支持 `` ` `` 与 `~` 两种 CommonMark 围栏（至少 3 个同字符开/闭且关闭行无 info string），在解析标题前跳过多行 HTML 注释块，并在 `_has_substantive_section_body` 中将未闭合的 `<!--...` 视作注释剥离或失败闭合。

### F4（Medium｜R1）`pause` 与 `toggle_mic(False)` 排空超时静默丢帧，无告警或错误事件
- **位置**：[service.py](file:///f:/chongwu-projects/meeting-copilot/backend/app/domain/realtime/service.py#L1420-L1452)、[service.py](file:///f:/chongwu-projects/meeting-copilot/backend/app/domain/realtime/service.py#L1756-L1763)
- **触发步骤**：将 `_audio_ingress_drain_timeout_s` 设为 `0.05s`，阻塞 `send_frame` `0.5s`，入队 4 帧后调用 `toggle_mic(mic_enabled=False)` 或 `pause`。
- **影响**：独立探针实测两者均为 `collected=4, sent=0, dropped=4, dropped_on_close=4, error_events=[]`。与 `_stop_all_channels()` 不同，`_stop_channel()` 和 `_pause_locked()` 未检查 `dropped_on_close > 0` 或 `asr_complete == False`，也未记录告警日志或发送 WS `error` 事件，用户无法获知暂停/关麦丢失了已采集音频。
- **建议修复**：在 `_stop_channel()` 和 `_pause_locked()` 中复用不完整检测逻辑，超时丢帧或 `asr_complete=False` 时至少记录 warning 并发出提示错误事件。

### F5（Medium｜R2）退出桥 `requestQuitStopMeeting` 在目标流被替换或进入 `generating` 阶段时的边界缺陷
- **位置**：[App.tsx](file:///f:/chongwu-projects/meeting-copilot/frontend/src/App.tsx#L178-L190)、[meetingStore.ts](file:///f:/chongwu-projects/meeting-copilot/frontend/src/stores/meetingStore.ts#L1627-L1635)、[meetingStore.ts](file:///f:/chongwu-projects/meeting-copilot/frontend/src/stores/meetingStore.ts#L287-L303)
- **触发步骤与影响**（代码静态审查确认）：
  1. `requestQuitStopMeeting()` 正在监视 A（`watchedFlowId=1, watchedMeetingId='A'`）时，若 B 接管 `stopFlow`（`flowId=2, meetingId='B'`），`check()`（`App.tsx:180-189`）两个分支均不命中，直至 `timeoutMs`（20s）才返回 `'timeout'`。
  2. 若用户先手动点击停止 A（`autoGenerateSummary: true`），在 `stopping`/`verifying` 期间触发退出，`check()` 只在 `done`/`error` 时结束，会在 A 已确认 `ended` 并转入 `generating` 后仍阻塞退出等待纪要完成（最久 20s），与 `App.tsx:134` 注释语义不一致。
  3. 若 A 尚处 `stopping` 就被 B 覆盖，`meetingStore.ts:1627` 取消了 A 的安全定时器，但 `stopFlowRuntimes.get(1)` 与 A 的 `localStorage` claim 未被释放（残留 30s TTL）。
  4. `claimStopFlow` 对同一 `localStorage` key 做非原子读写，两窗并发分别领取 A 与 B 时可能互相覆盖对方 claim（报告已披露非原子性）。
- **建议修复**：`App.tsx` 的 `check()` 在 `watchedFlowId` 不再匹配且存在新活动会议时尽快返回 `'busy'` 或转而跟踪新目标，并在 `autoGenerateSummary` 场景按 D1 决定是否把 `ended/generating` 视为可退出；`confirmStopMeeting` 替换旧 flow 时清理其 runtime 与 claim。

### F6（Low–Medium｜R5）无暂存文件时，二进制文档（`.docx/.pdf/.xlsx/.xls`）等长覆盖仍漏检
- **位置**：[service.py](file:///f:/chongwu-projects/meeting-copilot/backend/app/domain/kb/service.py#L505-L520)
- **触发步骤**：用真实 `python-docx` 生成两个等长 `.docx`（实测 `36586 == 36586` 字节），在 `os.replace` 前抛 `KeyboardInterrupt` 后手动删除 `.tmp`，调用 `audit_consistency()`。
- **影响**：有 `.tmp` 时返回 `ok=False`（`['staging_file_present', 'file_content_mismatch']`）；无 `.tmp` 时返回 **`ok=True, kinds=[]`**（因第 511 行仅对 `{".md", ".txt", ".csv"}` 重解析比对）。
- **建议修复**：短期在报告/审计说明中保持明确限制，并待 D3 批准后持久化文件 SHA-256 字段彻底消除漏洞；若无新增 Schema 前需覆盖，可评估对 `.docx/.xlsx` 轻量重解析比对 `content_md`（需注意性能预算）。

### F7（Low｜R8）DashScope Qwen3 收到空 `completed` 转写时不置终态，静音 commit 误报 `terminal_timeout`
- **位置**：[dashscope_asr.py](file:///f:/chongwu-projects/meeting-copilot/backend/app/providers/dashscope_asr.py#L1266-L1278)
- **触发步骤**：Qwen3 会话在 `stop()` 发出 `input_audio_buffer.commit` 后，服务端返回 `{"type": "conversation.item.input_audio_transcription.completed", "transcript": ""}`（或重复 `dedupe_key`）。
- **影响**：独立探针实测 `elapsed=0.062s complete=False reason=terminal_timeout`（`stop_drain_timeout_s=0.05`），会触发误报的不完整收尾警告。
- **建议修复**：若 `self._stop_draining` 为真且收到 `completed`（即便 `final_text` 为空或已去重），也置 `_stop_terminal_received = True` 并 `set()`。

### F8（Low｜R7 / 证据卫生）次要细节
- [meetingStore.ts](file:///f:/chongwu-projects/meeting-copilot/frontend/src/stores/meetingStore.ts#L3578-L3581) 与 [:3603-3606](file:///f:/chongwu-projects/meeting-copilot/frontend/src/stores/meetingStore.ts#L3603-L3606)：`sendControl('start', ...)` 同步抛错时重置了 `startRequestPending: false`，但未清理 `pendingStartKbIds: null`。
- [service.py](file:///f:/chongwu-projects/meeting-copilot/backend/app/domain/realtime/service.py#L1518)：停止未收齐时一律使用 `ErrorCode.PROVIDER_TIMEOUT.value`（即使 `asr_reason` 为 `provider_error`/`disconnected`/`send_error`）；在 D1 不允许新增错误码前提下可接受，但排查需看 message。
- **测试覆盖**：`wave21R2Regressions.test.tsx:365-383` 的「WS 失联后释放」用例仅调用 `handleConnectionOpened(1)` → `handleConnectionOpened(2)`，未直接调用 `handleConnectionLost()`。

---

## 3. 日志一致性与 RED/GREEN/FULL 审计

| 日志文件 | 时间戳 | 审计结论 |
|---|---|---|
| `R2_RED_BACKEND.txt` | `20:50:30` | `27 failed, 3 passed`。**R1（3）、R4（2）、R5（1）、R6（3）、R9（5）、R10（7）均以真实缺陷断言失败**；3 项通过为正向对照。**注意**：其中 5 项 R8 测试因测试辅助函数缺失 `AttributeError: module 'test_wave21_asr_stop_final' has no attribute '_noop_transcript'` 失败，**不能单独作为 R8 修复前故障证据**（第 6 项 `RealtimeService` 缺 `_last_stop_report` 属真实缺口） |
| `R2_RED_R8_BACKEND.txt` | `20:53:47` | `5 failed, 25 deselected`。补齐 `_noop_transcript` 后，4 协议全部在 `0.25s` 外层 `wait_for` 报 `TimeoutError`，早断用例报 `AttributeError: 'VolcengineRealtimeASRSession' object has no attribute 'last_stop_complete'`，**真实证明 R8 修复前失败** |
| `R2_RED_FRONTEND.txt` | `20:50:43` | `9 failed`。R2（3）、R3（3）、R7（3）全部以预期缺陷断言失败 |
| `R2_P0_GREEN_BACKEND.txt` | `20:53:41` | 中间态失败日志（`5 failed, 5 passed`，`NameError: name 'kbs' is not defined`），后续已在最终代码修正 |
| `R2_P0_GREEN_FRONTEND.txt` | `20:52:58` | 中间态日志（`3 failed | 6 passed`，R7 尚未修复时） |
| `R2_GREEN_BACKEND.txt` | `20:56:21` | `30 passed, 1 warning in 4.55s` |
| `R2_TOOLS.txt` | `20:57:14` | `Ran 47 tests in 3.206s — OK` |
| `R2_FULL_FRONTEND.txt` | `21:01:21` | `Test Files 66 passed (66), Tests 395 passed (395)`（85.74s）。**时间提示**：`wave21R2Regressions.test.tsx` 最后修改时间为 `21:02:54`（略晚于全量前端日志），而 `src` 文件均在 `20:52:30`–`20:55:24` 修改完毕，报告已如实说明修正了 2 处测试 mock 类型 |
| `R2_ARCH.txt` | `21:03:16` | `5/5 PASS, 0 skipped, 0 violations` |
| `R2_DIFF_CHECK.txt` | `21:03:16` | 仅 `PrivacyConsentModal.tsx` LF/CRLF 提示，0 空白错误 |
| `R2_FULL_BACKEND.txt` | `21:05:55` | `623 passed, 1 warning in 155.55s`（仅 `StarletteDeprecationWarning`） |
| `R2_FULL_E2E.txt` | `21:07:57` | `34 passed in 120.06s`（0 skipped） |
| `R2_GREEN_FRONTEND.txt` | `21:08:07` | `1 passed (1), 9 passed (9)`（7.79s，运行于 `21:02:54` 测试修正之后） |
| `R2_TYPECHECK.txt` | `21:08:24` | 仅既有 `M21-OPS-001` 的 2 条 `electron-updater` TS2307 错误，0 新增错误 |

---

## 4. 独立复跑与对抗式探针实测结果

### 4.1 独立复跑命令

```text
backend\.venv\Scripts\python.exe -m pytest backend/tests/test_wave21_r2_regressions.py -q -rs
-> Exit 0 | 30 passed, 1 warning in 5.25s

npm --prefix frontend test -- tests/wave21R2Regressions.test.tsx --reporter=dot
-> Exit 0 | Test Files 1 passed (1), Tests 9 passed (9) in 7.53s

python tools/check-architecture.py
-> Exit 0 | Architecture gate PASSED: 5 checked rule(s), 0 skipped, 0 violations.

git diff --check
-> Exit 0 | DIFF_EXIT=0（仅 PrivacyConsentModal.tsx LF/CRLF warning）

git diff --stat -- backend/app/storage/schema* backend/app/api/ docs/ planning/ccr/ frontend/src/types/
-> Exit 0 | 空输出（确认零 Schema / 零 API 契约 / 零类型变更）
```

### 4.2 独立 Python 内联探针结果（均使用临时目录与桩，无仓库残留文件）

| 探针项 | 实测输出 | 判定 |
|---|---|---|
| **R1** 第 11 帧在 `close_for_drain()` 后提交 | `accepted_11= False stats= {'collected': 12, 'sent': 10, 'dropped': 2, 'dropped_on_close': 0, ...} report= True` | PASS |
| **R1** 慢 loopback + 快 mic 共享 `0.12s` | `loopback: sent=0, dropped_on_close=1; mic: sent=2, dropped_on_close=0; complete=False`（mic 并行消费未饿死） | PASS |
| **R1** `toggle_mic(False)` 排空超时 (`0.05s`) | `collected=4, sent=0, dropped=4, dropped_on_close=4, error_events=[]` | **FAIL (F4)** |
| **R1** `pause` 排空超时 (`0.05s`) | `collected=4, sent=0, dropped=4, dropped_on_close=4, error_events=[]` | **FAIL (F4)** |
| **R5** `.txt` 等长 `AAAA→CCCC` 删 `.tmp` | `ok= False kinds= ['file_content_mismatch'] disk= b'AAAA'` | PASS |
| **R5** `.docx` 等长 (`36586==36586`) 有/无 `.tmp` | 有 `.tmp`: `ok=False ['staging_file_present', 'file_content_mismatch']`；无 `.tmp`: **`ok=True []`** | **PARTIAL (F6)** |
| **R5** 未归属 `.ghost.md.deadbeef.tmp` 两次恢复 | `exists=True`, `r1=(False, ['staging_file_present'])`, `r2=(False, ['staging_file_present'])` | PASS |
| **R6** 反序（先删 A 再 `reindex_kb`） | `reindexed_docs=1, vdocs={doc_b}, audit_ok=True` | PASS |
| **R6** `reindex` 途中 `update_document(enabled=False)` | `enabled_after=False, reindexed_docs=2, vdocs=2, audit_ok=True, issues=[]` | PASS |
| **R6** `reindex` 途中 `to_thread(delete_document)` | `reindexed_docs=1, vdocs={doc_b}, expected={doc_b}, audit_ok=True` | PASS |
| **R7** 后端 `session.start()` 错误码集合检查 | `dashscope/volcengine/tencent` 含 `PROVIDER_AUTH_FAILED`、`NETWORK_PROXY_FAILED`；`network_diagnostics` 含 `NETWORK_DNS_FAILED`、`NETWORK_PROXY_FAILED`；前端 `START_CONTROL_ERROR_CODES` 均未收录 | **FAIL (F1)** |
| **R8** 阻塞 `_send_lock` + `0.02s`（4 协议） | `volcengine: 0.032s` / `paraformer: 0.030s` / `qwen: 0.031s` / `tencent: 0.031s`；全部 `complete=False reason=send_timeout sent=0` | PASS |
| **R8** Qwen3 收到空 `completed` 转写 (`0.05s`) | `elapsed=0.062s complete=False reason=terminal_timeout` | **FAIL (F7)** |
| **R9** `"第一句退款期限7天。第二句退款期限30天。\n[#1]"` | `flagged=True unsup=(1,) out='第一句退款期限7天。第二句退款期限30天。\n（引用校验未通过，待核对）'` | PASS |
| **R9** `"退款期限30天。\n- [#1]"` / `"退款期限7天。\n\n- [#1]"` | 前者 `flagged=True unsup=(1,)`；后者 `flagged=False` | PASS |
| **R9** `"退款期限为30天（见[#1]）"` / 零证据 `"\n- [#99]"` | 前者 `flagged=True unsup=(1,)`；后者 `flagged=True invalid=(99,)` | PASS |
| **R9** `"退款期限为30天。见[#1]"` / `"详见[#1]"` / `"来源：[#1]"` | **全部 `flagged=False`**（原文保留 `[#1]`） | **FAIL (F2)** |
| **R10** `<!-- todo -->` / `### 子项\n` / `> ` / `| --- | --- |` | 全部 `REJECTED (empty_sections)` | PASS |
| **R10** `暂无` / `本次会议无新增需求变更点` | 全部 `ACCEPTED` | PASS |
| **R10** `force_regenerate` 返回重复标题 | `REJECTED duplicate_sections preserved=True` | PASS |
| **R10** `~~~` 围栏 / `<!-- ... -->` 伪章节 / 未闭合 `<!-- todo` | **全部 `ACCEPTED`** | **FAIL (F3)** |

---

## 5. D1–D6 边界合规检查

- **Schema / API / 开关**：`git diff --stat` 确认 `backend/app/storage/schema*`、`backend/app/api/`、`docs/`、`planning/ccr/`、`frontend/src/types/` 零修改；无新增字段、无新增开关、无伪造审批。
- **BLOCKED 项诚实保留**：D1（超时契约预算、会中草稿策略、退出等待纪要、对外不完整状态字段）、D3（持久恢复日志与摘要字段）、D4（同名策略）、D5（`[#2]` 是否补 `[#1]` 契约修订与阈值标定）、D6（超限丢弃策略与计费口径）均未被擅自闭合或越权实现。

---

## 6. 未执行与环境边界声明（`NOT_EXECUTED`）

以下项目本轮均**未执行**，不得据此宣称生产验收通过：
1. 真实 Windows WASAPI 声卡采集与物理静音/插拔/回声消除联调；
2. 真实云端火山/百炼/腾讯 ASR、LLM、Embedding API Key 与代理/TLS 网络联调；
3. NSIS 打包安装、签名、自动更新及安装版退出 PID/设备释放验收（且当前工作区 `typecheck` 仍缺 `electron-updater` 依赖，`M21-OPS-001`）；
4. 真实双窗口 Electron 进程并发停会 / `localStorage` 竞态验收；
5. 真实 MCP 客户端联调；
6. 本轮未重跑后端全量（623）、E2E 全量（34）与前端全量（395），仅审计其归档日志并独立复跑 R2 回归套件、架构门禁、`git diff --check` 与对抗式内联探针；
7. 明确不在 R1–R10 范围：`M21-INT-002`（检索故障 vs 无命中分离）、`M21-FE-005 B`（D4）、`M21-QA-001` 真实标定与三张 P2（`M21-BE-008/010`、`M21-FE-006`）。

---

## 7. 返工优先级建议

1. **先修 F1（R7）与 F2（R9）**：补齐 `START_CONTROL_ERROR_CODES` 鉴权/网络错误码与 `pendingStartKbIds` 同步抛错清理；剥离引导词后再判断 `has_own_claim`。
2. **再修 F3（R10）、F4（R1）、F5（R2）、F7（R8）**：完善 CommonMark 围栏与 HTML 注释解析；为 `_stop_channel` / `_pause_locked` 补齐超时丢帧告警/错误事件；修复 `requestQuitStopMeeting` 被替换挂死与 `stopping` 覆盖残留；Qwen3 `_stop_draining` 时对空/重复 `completed` 置终态。
3. **补证据并锁定候选 SHA**：重跑 `R2_RED`→`R2_GREEN`→全量后端/前端/E2E/架构门禁（确保 `R2_FULL_FRONTEND` 在最后一次测试改动之后执行），并对 F6 在文档中维持 D3 阻塞标注。

---

## 8. Round 2 复审结果（2026-12-22）

Round 2 针对 Round 1 缺陷清单 `F1–F8` 进行独立只读复查与对抗式探针验证（Round 1 历史记录完整保留于 §1–§7）。

- **Round 2 结论**：**`修改后复审`**（**7 项已关闭/合规，仅余 `F2-b` 复合引导词 1 处正则量词遗漏**；范围仍限定为 **MOCK / 协议桩 / 合成数据 / 临时库** 的 `R1–R10`，未提交工作区仍无候选 SHA）。

### 8.1 F1–F8 关闭核验与 R1–R10 更新状态

| Round 1 缺陷 | 关联 R 项 | Round 2 判定 | 核验依据 |
|---|---|---|---|
| **F1**（High）`START_CONTROL_ERROR_CODES` 漏码 | **R7** | **CLOSED / PASS** | `meetingStore.ts:218-232` 已补齐 `PROVIDER_AUTH_FAILED`、`NETWORK_DNS_FAILED`、`NETWORK_PROXY_FAILED`、`NETWORK_TLS_FAILED`；`wave21R2Regressions.test.tsx:391-413` 逐码验证释放并可重试 |
| **F2**（Medium）引导词独立引用绕过 | **R9** | **PARTIAL（余 `F2-b`）** | 全部单引导词（`见[#1]`/`详见[#1]`/`来源：[#1]`/`依据：[#1]`/`参考：[#1]`/`出自：[#1]`/`见上：[#1]`/`\n- 参见：[#1]`）已拦截；**但**复合引导词 **`来源：见[#1]`、`详见：参见：[#1]`、`参考来源：[#1]`** 仍返回 `flagged=False`（见 §8.2） |
| **F3**（Medium）`~~~` / HTML 注释解析绕过 | **R10** | **CLOSED / PASS** | `summary.py:362-482` 实现 CommonMark `` ` ``/`~` 围栏字符与长度匹配、关闭行禁 info string、跨行/未闭合 HTML 注释剥离；11 组对抗探针（含 `~~~~` vs `~~~`、```` ```python ```` vs ```` ``` ````、行内注释+标题、注释内开围栏）全部符合预期 |
| **F4**（Medium）`pause` / `toggle_mic(False)` 静默超时 | **R1** | **CLOSED / PASS** | `realtime/service.py:1420-1452, 1483, 1787` 共享 `_report_incomplete_drain_or_asr`；探针实测两者均打印 warning 并发出 `PROVIDER_TIMEOUT` 错误事件 |
| **F5**（Medium）退出桥替换挂死与等待纪要 | **R2** | **CLOSED / PASS** | `App.tsx:180-192` 在 `generating` 时立即返回 `'done'`、在 `flowId !== watchedFlowId` 且有活动会时立即返回 `'busy'`（否则 `'idle'`）；`meetingStore.ts:1633-1640` 覆盖旧 flow 时删除 runtime 并释放 claim（跨窗口 `localStorage` 非原子读写仍为已知限制） |
| **F6**（Low–Medium）无 `.tmp` 二进制等长漏检 | **R5** | **BLOCKED (D3)** | 诚实保留为 D3 持久 SHA-256 方案获批前的已知边界，未伪造完成 |
| **F7**（Low）Qwen3 空/重复 `completed` 误超时 | **R8** | **CLOSED / PASS** | `dashscope_asr.py:1269-1285` 在 `_stop_draining` 时对空与重复 `completed` 均置 `_stop_terminal_received=True`；探针实测两者均 `0.000s, complete=True, reason=terminal` |
| **F8**（Low）同步抛错漏清 `pendingStartKbIds` & 测例 | **R7** | **CLOSED / PASS** | `meetingStore.ts:3592, 3617` 同步 `catch` 已清 `pendingStartKbIds: null`；`wave21R2Regressions.test.tsx:377` 已直接调用 `handleConnectionLost()` |

更新后的 `R1–R10` 状态：`R1` **PASS**（D1/D6 边界保留）、`R2` **PASS**（D1 与双窗并发边界保留）、`R3` **PASS**、`R4` **PASS**（D1 边界保留）、`R5` **PARTIAL / BLOCKED (D3)**（仅 F6）、`R6` **PASS**、`R7` **PASS**、`R8` **PASS**（D1 边界保留）、`R9` **PARTIAL**（仅 `F2-b` 复合引导词，D5 边界保留）、`R10` **PASS**。

### 8.2 Round 2 残留缺陷

#### F2-b（Low–Medium｜R9）复合引导词型独立引用仍绕过冲突校验
- **位置**：[evidence.py](file:///f:/chongwu-projects/meeting-copilot/backend/app/domain/explain/evidence.py#L1160-L1162)
- **根因**：`_LEAD_IN_ONLY_RE` 仅匹配单个引导词：
  ```python
  r"^\s*(?:[-*+•]|\d+[.)])?\s*(?:参见|详见|来源|依据|参考|出自|见上|见)\s*[:：]?\s*$"
  ```
- **独立复现**（证据仅为 `退款期限为7天`）：
  - `'退款期限为30天。来源：见[#1]'` → **`flagged=False`**
  - `'退款期限为30天。\n详见：参见：[#1]'` → **`flagged=False`**
  - `'退款期限为30天。参考来源：[#1]'` → **`flagged=False`**
- **影响**：中文模型常见组合引导词（如 `来源：见[#1]`、`参考来源：[#1]`）会令冲突数字逃脱「待核对」标记，违背反幻觉核验预期。
- **建议修复**：将引导词组改为可重复匹配（如 `(?:\s*(?:参见|详见|来源|依据|参考|出自|见上|见)\s*[:：]?)+`），并补充上述 3 条回归用例。

### 8.3 Round 2 日志时间戳与独立复跑结果

- **时间戳一致性**：测试修改 `21:21:43` → `R2_F1F8_RED_BACKEND.txt`（`21:22:01`，`11 failed, 30 deselected`，全部真实断言失败）与 `R2_F1F8_RED_FRONTEND.txt`（`21:22:13`，`2 failed | 9 skipped`，均真实失败）→ 源码修复 `21:23:03–21:23:04` → 全部 `R2_FINAL_*` 门禁日志均在 `21:23:43–21:29:45` 严格晚于最后一次代码与测试修改：
  - `R2_FINAL_ARCH.txt`（`21:23:43`）：5/5 PASS，0 违规
  - `R2_FINAL_TOOLS.txt`（`21:23:49`）：47 tests OK
  - `R2_FINAL_DIFF_CHECK.txt`（`21:23:49`）：Exit 0（仅 `PrivacyConsentModal.tsx` LF/CRLF 提示）
  - `R2_FINAL_GREEN_BACKEND.txt`（`21:23:58`）：`41 passed, 1 warning in 4.81s`
  - `R2_FINAL_GREEN_FRONTEND.txt`（`21:24:08`）：`1 passed (1), 11 passed (11) in 8.33s`
  - `R2_FINAL_FULL_BACKEND.txt`（`21:26:33`）：`634 passed, 1 warning in 141.47s`
  - `R2_FINAL_FULL_FRONTEND.txt`（`21:27:51`）：`66 passed (66), 397 passed (397) in 75.44s`
  - `R2_FINAL_FULL_E2E.txt`（`21:29:29`）：`34 passed in 96.97s`
  - `R2_FINAL_TYPECHECK.txt`（`21:29:45`）：仅既有 `M21-OPS-001` 的 2 条 `electron-updater` TS2307 错误
- **Schema / API / 契约检查**：`git diff --stat -- backend/app/storage/schema* backend/app/api/ docs/ planning/ccr/ frontend/src/types/` → **空输出（零变更）**。
- **独立复跑**：
  - `backend\.venv\Scripts\python.exe -m pytest backend/tests/test_wave21_r2_regressions.py -q -rs` → **41 passed, 1 warning in 4.56s**
  - `npm --prefix frontend test -- tests/wave21R2Regressions.test.tsx --reporter=dot` → **1 file / 11 passed in 8.04s**
- **Round 2 独立内联探针关键输出**：
  - `F2` 单引导词（7 项含 `见上：[#1]` 与 `\n- 参见：[#1]`）→ 全部 `flagged=True, unsup=(1,)`；正控 `退款期限为7天。来源：[#1]` → `flagged=False`；含实体词 `参见规则[#1]` → `flagged=False`；复合引导词 `来源：见[#1]` / `详见：参见：[#1]` / `参考来源：[#1]` → 全部 `flagged=False`（**`F2-b`**）
  - `F3` 11 项探针 → `tilde_3_heading`、`multiline_comment_heading`、`unclosed_comment_body`、`tilde_4_with_tilde_3_closer_hides_next_heading`、`tilde_4_closer_3_leaves_unclosed`、`backtick_info_string_fake_close` 全部 `REJECTED (missing_sections)`；`comment_only_in_one_line_with_text_before_open` → `REJECTED (empty_sections)`；`backtick_python_vs_plain_close`、`inline_comment_before_heading`、`comment_close_with_body_after`、`backtick_open_inside_multiline_comment` 全部 `ACCEPTED`
  - `F4` `pause` → `dropped_on_close=4/4`, `errs=[{'code': 'PROVIDER_TIMEOUT', 'message': '暂停监听收尾未完全收齐（loopback: dropped=4/4），末段转写可能不完整'}]`；`mic_off` → `dropped_on_close=4/4`, `errs=[{'code': 'PROVIDER_TIMEOUT', 'message': '关闭麦克风收尾未完全收齐（mic: dropped=4/4），末段转写可能不完整'}]`
  - `F7` `F7_EMPTY` / `F7_DUP` → 均 `elapsed=0.000s complete=True reason=terminal`
- **注**：`unclosed_comment_body` 因未闭合注释吞没后续章节而报 `missing_sections`（属严格 fail-closed）；其余 `NOT_EXECUTED` 边界与 §6 保持一致（真实声卡、真实云端 Key、NSIS 打包与 `electron-updater`、双窗口真机并发、真实 MCP 客户端、`M21-INT-002`、`M21-FE-005 B`、`M21-QA-001` 真实标定及三张 P2）。

---

## 9. Round 3 复审结果（2026-12-22，仅 `F2-b`）

- **Round 3 结论**：**`修改后复审`**（`F2-b` 功能全部通过，**新发现 `F2-c` 正则指数级回溯 ReDoS**；除 `F2-c` 外，MOCK/协议桩/临时库范围内 `R1–R10` 无其他功能缺陷，`F6` 仍为 `BLOCKED (D3)`）。

### 9.1 时间戳与回归验证

- 时间戳严格递增：`test_wave21_r2_regressions.py`（`21:34:08`）→ `R2_F2B_RED.txt`（`21:34:34`，`3 failed, 6 passed, 35 deselected`，3 条复合引导词均真实断言 `False is True`）→ `evidence.py`（`21:34:53`）→ `R2_F2B_GREEN.txt`（`21:35:55`，`108 passed, 1 warning in 36.58s`）。
- 独立复跑：`backend\.venv\Scripts\python.exe -m pytest backend/tests/test_wave21_r2_regressions.py -k "r9" -q -rs` → **`15 passed, 29 deselected, 1 warning in 0.06s`**。
- 正反向内联探针（9/9 通过）：
  - `退款期限为30天。来源：见[#1]` / `\n详见：参见：[#1]` / `参考来源：[#1]` / `- 参考：依据：见上：[#1]` → 均 `flagged=True, unsup=(1,)`；
  - `退款期限为30天。来源：见[#99]` → `flagged=True, invalid=(99,)`；
  - 正控 `退款期限为7天。来源：见[#1]` → `flagged=False`；
  - 自含声明 `退款期限为30天。来源：产品需求文档[#1]` / `参见规则[#1]` → 均 `flagged=False`（未误回溯）；
  - 自含冲突 `退款期限为7天。来源：产品需求文档30天[#1]` → `flagged=True, unsup=(1,)`。

### 9.2 新发现缺陷：`F2-c`（Medium｜R9）`_LEAD_IN_ONLY_RE` 存在指数级回溯 ReDoS

- **位置**：[evidence.py](file:///f:/chongwu-projects/meeting-copilot/backend/app/domain/explain/evidence.py#L1160-L1162)
- **当前正则**：
  ```python
  r"^\s*(?:[-*+•]|\d+[.)])?(?:\s*(?:参见|详见|来源|依据|参考|出自|见上|见)\s*[:：]?)+\s*$"
  ```
- **根因**：重复组内部**前后两端**均存在 `\s*` 且中间 `[:：]?` 可选，当结尾不匹配 `$` 时 Python `re` 发生 $O(2^n)$ 灾难性回溯。`validate_citation_references` 同步运行在 asyncio 事件循环中，可被异常/超长模型输出阻塞。
- **独立实测**（输入 `'退款期限为30天。' + ('见 ' * N) + 'X[#1]'`）：
  - `N=12`：`1.66ms`
  - `N=16`：`19.19ms`
  - `N=18`：`82.19ms`
  - `N=20`：`377.81ms`
  - `N=40`：**超过 `10s` 未返回（已手动终止任务）**
- **已验证的线性时间修复建议**（消除组内前置 `\s*` 并绑定 `(?:\s*[:：])?`）：
  ```python
  r"^\s*(?:[-*+•]|\d+[.)])?\s*(?:(?:参见|详见|来源|依据|参考|出自|见上|见)(?:\s*[:：])?\s*)+$"
  ```
  独立实测：`N=100`（含 `'见 '*100+'X'`、`'见  '*100+'X'`、`'见 : '*100+'X'`、`'来源：见 '*100+'X'`，长度 201–501）耗时均为 **`0.033–0.048ms`**，且全部 6 项功能正反用例结果一致。

---

## 10. Round 4 最终结论（2026-12-22，仅 `F2-c`）

- **最终结论**：**`建议合并`（仅限 MOCK / 协议桩 / 合成数据 / 临时库范围内的 `R1–R10` 返工）**。
- **前提与边界声明**：
  1. 当前工作区仍为未提交状态（无候选 SHA）；正式合并与后续全场景验收前须锁定准确提交 SHA，并纳入未跟踪回归测试文件。
  2. `F1`、`F2`（含 `F2-b`、`F2-c`）、`F3`、`F4`、`F5`、`F7`、`F8` 全部 **CLOSED / PASS**。
  3. `F6`（无 `.tmp` 时二进制 `.docx/.pdf/.xlsx/.xls` 等长覆盖漏检）诚实保留为 **`BLOCKED (D3)`**；D1/D3/D4/D5/D6 决策边界未越权闭合，零 Schema / 零 API 契约 / 零开关变更。
  4. 真实 Windows 声卡、真实云端 Key/代理、NSIS 打包与 `electron-updater`（`M21-OPS-001`）、双窗口真机并发、真实 MCP 客户端、`M21-INT-002`、`M21-FE-005 B`、`M21-QA-001` 真实标定及三张 P2 仍为 **`NOT_EXECUTED`** 或不在本轮范围。

### 10.1 `F2-c` 核验明细

- **代码核对**：[evidence.py](file:///f:/chongwu-projects/meeting-copilot/backend/app/domain/explain/evidence.py#L1160-L1162) 已替换为 `r"^\s*(?:[-*+•]|\d+[.)])?\s*(?:(?:参见|详见|来源|依据|参考|出自|见上|见)(?:\s*[:：])?\s*)+$"`。
- **时间戳一致性**：`test_wave21_r2_regressions.py`（`21:39:33`）→ `R2_F2C_RED.txt`（`21:39:59`，`[RED PROOF] Killed after 3000ms timeout (ReDoS catastrophic backtracking at N=60).`）→ `evidence.py`（`21:40:21`）→ `R2_F2C_GREEN.txt`（`21:41:27`，`109 passed, 1 warning in 36.48s`）。
- **独立复跑**：
  - `backend\.venv\Scripts\python.exe -m pytest backend/tests/test_wave21_r2_regressions.py -k "r9" -q -rs` → **`16 passed, 29 deselected, 1 warning in 0.09s`**。
- **独立 `N=100` 线性耗时与功能探针**（经完整 `validate_citation_references` 调用）：
  - `single_sp_100`（`len=214`）：**`0.332ms`**, `flagged=False`
  - `double_sp_100`（`len=314`）：**`0.213ms`**, `flagged=False`
  - `colon_100`（`len=414`）：**`0.281ms`**, `flagged=False`
  - `compound_100`（`len=514`）：**`0.283ms`**, `flagged=False`
  - `mixed_100`（`len=1014`）：**`0.514ms`**, `flagged=False`
  - 功能回归 5/5 通过：`来源：见[#1]` / `\n详见：参见：[#1]` / `参考来源：[#1]` → `flagged=True`；`退款期限为7天。来源：见[#1]` / `退款期限为30天。来源：产品需求文档[#1]` → `flagged=False`。

### 10.2 `R1–R10` 终态总览（MOCK / 协议桩 / 临时库范围）

| R1 | R2 | R3 | R4 | R5 | R6 | R7 | R8 | R9 | R10 |
|---|---|---|---|---|---|---|---|---|---|
| PASS (D1/D6) | PASS (D1/双窗未测) | PASS | PASS (D1) | PARTIAL / BLOCKED (D3, F6) | PASS | PASS | PASS (D1) | PASS (D5) | PASS |
