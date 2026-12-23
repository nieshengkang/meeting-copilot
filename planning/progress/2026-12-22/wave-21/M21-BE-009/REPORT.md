# M21-BE-009 双路音频积压与有界队列 — 执行报告

- 任务卡：[M21-BE-009](../../../../issues/wave-21/M21-BE-009.md) · P1 · 工作组 D · Backend / Audio
- 日期：2026-12-22
- 基线：`develop@f337d8e`（v1.12.2 / Schema v7）
- 候选：当前工作区未提交改动（按任务卡不 commit / 不 push，无候选 SHA）
- 上游：M21-BE-003、M21-BE-005、M21-INT-001 的未提交改动已在当前工作区，未回退；本卡改动在其之上
- 结论：**可做部分已实现并自测；D6 涉界项 BLOCKED，整卡未标通过。AC-1 PASS（合成）；AC-2 PARTIAL（正常路径/计数 PASS，D6 超限项 BLOCKED）；AC-3 PASS（合成）**

## 1. 变更清单（本卡增量）

| 文件 | 改动 |
|---|---|
| `backend/app/domain/realtime/service.py` | 新增 `_ChannelAudioIngress`（line 118 起）：每通道线程安全有界 deque + 单顺序消费者；`RealtimeService.__init__` 增加 `_audio_ingress` / `_audio_queue_stats_last`（line 350-351）；新增 `_provider_ring_buffer_len`（1134）、`_ensure_audio_ingress`（1146）、`_stop_audio_ingress`（1159）、`audio_queue_stats`（1173）；重写 `_on_worker_frame_threadsafe`（1198）；`ingest_pcm_frame` 增加可选 `timeline_ms` 入参（1096）；start/pause/resume/stop/toggle_mic 挂接消费者生命周期 |
| `backend/tests/test_wave21_be009_audio_backlog_queue.py` | 新增本卡测试文件，pytest 11 条用例（1 个 3 参数 parametrize + 8 个单条）：双路隔离 1/10/35s、队列高水位与内存界、共享重连缓冲预算、正常无丢无重、无逐帧 create_task、暂停恢复、停止积压、20 次开关麦、异常回收 |

未改：Contract / Schema / 默认开关 / 版本号 / 台账 / 其他业务模块；未 commit、未 push。未改 `backend/app/providers/*`（复用既有 `DEFAULT_RING_BUFFER_MAX_FRAMES = 750` 与 `BoundedPCMFrameBuffer`，未新增其字段或常量）。`audio_queue_stats()` 只是内部测试/报告快照方法，不进入 `status_payload`、WS 事件或任何契约。

## 2. 原问题复现与修复机制

### 2.1 原问题（改代码前）

- 根因：`RealtimeService._on_worker_frame_threadsafe` 对每个 40ms 帧执行 `loop.call_soon_threadsafe(lambda: asyncio.create_task(self.ingest_pcm_frame(...)))`。当 `session.send_frame` 的 `await self._send_lock` / `await ws.send` 被网络阻塞时，每帧一个 task 在事件循环内无上限排队（跨线程 callback 也无上限），没有采集端统一上限。
- 旧版失败证据（`RED_BEFORE.txt`，改代码前 11 failed / 1 warning / 4.73s）：
  - `test_blocked_sender_does_not_create_task_per_frame`：`AssertionError: task count grew by 400`，`assert 401 <= (1 + 5)` —— 400 帧 → 400 个待调度 `ingest_pcm_frame` 任务。
  - 队列观测接口（`audio_queue_stats`、`_audio_ingress`）不存在 → `AttributeError: 'RealtimeService' object has no attribute 'audio_queue_stats'`。
- 复现仅用了合成假时钟 + `asyncio.Event` 可控阻塞的假 `ASRSession.send_frame`，不依赖真实网卡/声卡。

### 2.2 修复机制

1. **每通道单独有界入口**：`_ChannelAudioIngress.submit()`（线程安全，`threading.Lock`）只 append 到有界 `collections.deque`。容量 `max_frames = DEFAULT_RING_BUFFER_MAX_FRAMES = 750`（30s @ 40ms）。满时**机械拒绝新进入**并累计内部 `dropped` 计数（只为把队列封在 750；**不是 D6 的产品级丢弃策略**，不产生用户提示、不声明计费口径）。
2. **单顺序消费者**：每通道一个 task（name `mc-audio-ingress-{channel}`）在 `_consume` 中 FIFO 逐帧 `await handler(...) -> ingest_pcm_frame(...)`；同一时刻仅 1 个 in_flight（实测 `max_active == 1`）。**不再每帧 `asyncio.create_task`**。跨线程唤醒用 `_wake_scheduled` 布尔合并：同一时刻至多 1 个 `call_soon_threadsafe` 在途（blocked 35s 的 `wake_calls == 1`）。
3. **与已有服务商重连缓冲共用预算**：`_on_worker_frame_threadsafe` 每次 `submit(..., other_buffered=self._provider_ring_buffer_len(channel))`，`occupancy = len(queue) + in_flight + len(session.ring_buffer)`，仅当 `occupancy < 750` 才接收入队；`max_buffered` 实测从未超过 750，`BoundedPCMFrameBuffer` 原样保留（其既有 oldest-evict 行为不动）。
4. **按原帧时间映射**：`_on_worker_frame_threadsafe` 在**入队时**调用 `_next_channel_timeline_ms(channel)` 预分配 `timeline_ms` 并随条目入队，消费时经 `ingest_pcm_frame(..., timeline_ms=...)` 原样传下去（不再在消费时钟重新算 `max(cursor, elapsed)`）；队列等待/阻塞不改变原帧时间。实测第 i 帧 `timeline_ms == i*40`，35s 释放后下一帧 `== 875*40 == 35000`（不压缩）。
5. **生命周期回收**：`_start_live_or_mock_locked` 建 ingress → `_pause_locked` `_stop_audio_ingress` 两个通道（clear 队列、cancel+await task）→ `_resume_locked` 按现存 session 重建 → `_stop_channel` / `_stop_all_channels` 先 `_stop_audio_ingress` 再停 worker/session → `_toggle_mic_locked` 关时 `_stop_channel('mic')`、开时 `_ensure_audio_ingress('mic')`。`_ChannelAudioIngress.close()` 把 queued 计入 dropped，cancel 时 in_flight 计入 dropped，取消/异常都回收；`_consume` 捕获 handler 异常记 dropped 并继续，不留下僵尸 task。
6. **只记录计数与延迟**：`audio_queue_stats()` 内部快照含 `collected / sent / in_flight / queued / dropped / high_watermark / max_buffered / wait_ms_avg / wait_ms_max / wake_calls / wake_scheduled`；不新增对外遥测字段（D6 未裁决），不改 `status_payload` / 事件 / DB。
7. 兼容：`ingest_pcm_frame(..., timeline_ms=None)` 默认行为与原调用一致（replay 和既有测试的 direct call 不传则仍调用 `_next_channel_timeline_ms`）；`_next_channel_timeline_ms` 的 BE-005 语义未改，只是入队时提前算。

### 2.3 旧版失败 → 新版通过

- 红：`RED_BEFORE.txt` / `RED_BEFORE_SUMMARY.md` → 11 failed, 1 warning in 4.73s（含 400 帧 → 400 任务）。
- 绿：`GREEN_AFTER.txt` → 11 passed, 1 warning in 26.88s。
- 相关集：`RELATED_TESTS_AFTER.txt` → 138 passed, 1 warning in 157.75s。
- 全量共享快照：`FULL_BACKEND_TESTS_AFTER.txt` → 590 passed, 1 warning in 519.21s（含其他并行卡新增测试，非本卡单独基线）。

## 3. Acceptance Criteria 逐条状态

| AC | 状态 | 实际观察 / 预期 / 结论 · 证据 |
|---|---|---|
| **AC-1** | **PASS（合成；真实 QA-002 NOT_EXECUTED）** | `test_dual_channel_isolation_under_blocked_sender[1000/10000/35000]`：每 tick 双路各送 1 帧 40ms，`loopback` 的 `send_frame` 在 `asyncio.Event` 阻塞，`mic` 正常收到全部 n 帧且 `timeline=[i*40]` 连续前进（n=25/250/875）。`loopback` 释放前：1s → in_flight1 queued24 max_buffered25；10s → 249/1 max250；35s → queued749 in_flight1 dropped125 high749 max_buffered750。全程 `max_buffered <= 750`（含 `len(session.ring_buffer)`）。`test_shared_budget_with_provider_reconnect_ring_buffer`：ring 预置 600 → 队列只再收 150（600+150=750），总占用始终 ≤750，无重复堆积。见 `METRICS.md`。 |
| **AC-2** | **PARTIAL — 正常/计数/时间轴 PASS；D6 超限项 BLOCKED** | PASS：`test_normal_path_no_loss_no_duplicate_and_sequential_consumer`（200 帧，sent=collected=200，dropped=0，payload 顺序完全一致、`timeline==i*40`，`max_active==1`）；`test_queue_high_watermark_memory_bound_and_accounting`（3000 帧 collected、sent+in_flight+queued+dropped 恒等，high≤750、max_buffered≤750、peak occupancy≤750）；`test_...` 恢复后 `timeline 875*40=35000` 不压缩。**BLOCKED（D6 未裁决）**：超限后的正式丢弃策略、用户提示（文案/事件/状态）、计费口径、新增遥测字段——均未新增，见 §5。本卡只为有界化的机械边界计入 `dropped` 实验计数，不声明为 D6 裁决。 |
| **AC-3** | **PASS（合成）** | `test_pause_resume_reclaims_and_recreates_consumers`：暂停 → `_audio_ingress=={}`、无 audio-ingress task、queued0/inflight0、暂停中回调不重建；恢复 → 重建并正常收帧。`test_stop_during_backlog_reclaims_consumers_and_all_tasks`：800 帧积压中 stop 2s 内返回，`_audio_ingress=={}`、无 task、无 wav/pcm 文件、计数对账。`test_twenty_mic_toggles_leave_no_consumer_callback_or_audio_file`：20 次换麦（40 次 toggle）后无遗留 task、无音频文件。`test_consumer_survives_handler_exception_and_still_reconciles`：handler 异常被计 dropped 后消费者继续。 |

**D6 BLOCKED 清单（不得当成已验收）**：① 超限丢弃策略（丢旧/丢新/阈值）；② 用户提示（文案/状态/事件）；③ 计费口径；④ 新增遥测字段（对外）。以上均未新增；`audio_queue_stats()` 仅为内部 Python 快照（测试/报告），不进入任何契约。

## 4. 测试命令 / 退出码 / 结果

详见 `COMMANDS.md`（逐条命令、workdir、退出码、耗时、证据文件）。摘要：

- 红测 `pytest ...test_wave21_be009_audio_backlog_queue.py -q -rs` → 1，11 failed，4.73s → `RED_BEFORE.txt`
- 绿测 同上 → 0，11 passed，26.88s → `GREEN_AFTER.txt`
- 相关集（realtime/ASR 11 个文件） → 0，138 passed，157.75s → `RELATED_TESTS_AFTER.txt`
- 全量 backend → 0，590 passed，519.21s → `FULL_BACKEND_TESTS_AFTER.txt`
- 架构门禁 → 0，5 checked / 0 skipped / 0 violations → `ARCH_OUTPUT.txt`
- tools unittest → 0，Ran 47 tests — OK → `TOOLS_TESTS_OUTPUT.txt`
- compileall → 0（无输出）；`git diff --check` → 0 → `GIT_DIFF_CHECK.txt`

## 5. 未验证项 / 边界

- **NOT_EXECUTED**：真实 Windows WASAPI 声卡、真实云端 ASR 网络阻塞、真实事件循环抖动与 1/2/4 小时等价回放（QA-002 / S6 范畴）；本卡全部是假时钟 + 可控阻塞发送器的合成验证，不能冒充真机结论。
- **NOT_EXECUTED**：真实内存 RSS 曲线（仅按 750×1280B 的容量上界报告，非测量）；真实网络等待延迟。
- **BLOCKED（D6）**：超限丢弃策略、用户提示、计费口径、新增遥测字段（§3 清单）；不新增，未将其计为通过。
- 无独立 Reviewer 复核（按流程由主控移交）；未 commit / push，候选无 SHA。
- 前端 / e2e / PyInstaller 未跑（不改前端，不在本卡 Allowed Modules 的适用检查）。

## 6. 回滚 / 数据兼容 / 遗留风险 / 待 Reviewer

- 回滚：仅回退本卡在 `backend/app/domain/realtime/service.py` 的 `_ChannelAudioIngress` 块（118 起）、`__init__` 两字段（350-351）、`_provider_ring_buffer_len`/`_ensure_audio_ingress`/`_stop_audio_ingress`/`audio_queue_stats`（1134-1173）、`_on_worker_frame_threadsafe`（1198）、`ingest_pcm_frame` 的 `timeline_ms` 可选参数（1096）与各 lifecycle 挂接行；删除 `backend/tests/test_wave21_be009_audio_backlog_queue.py`。**不得回退**上游 M21-BE-003/BE-005/INT-001 的未提交改动。无 Schema / 数据迁移 / 开关 / 版本号变更，重启即恢复。
- 数据兼容：不改数据库行与导出字段；只在内存中调度。回滚后旧版直接 `create_task` 路径恢复原行为。
- 遗留风险：`threading.Lock` 只保护入队/计数（无阻塞）；`_provider_ring_buffer_len` 读 `ring_buffer`/`_ring_buffer` 的 duck-typing，若未来新 provider 无 ring 属性按 0 计（可能少算预算，需补）；`audio_queue_stats` 是内部接口，若被引用要标注非契约；`submit` 的机械拒绝不是 D6 裁决。
- 待 Reviewer 核验：复跑 `GREEN_AFTER.txt` / `RELATED_TESTS_AFTER.txt`；确认未动 Contract/Schema/开关/版本号/台账；确认 `_ChannelAudioIngress` 的边界计数与 `METRICS.md` 数字一致；确认未把 D6 的决策当已裁决。
