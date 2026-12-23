# M21-BE-003 交付报告 — ASR 停止时接收末句

- 任务卡：[M21-BE-003](../../../../issues/wave-21/M21-BE-003.md) · P0 · 工作组 D · Backend / Audio
- 日期：2026-12-22
- 基线：`develop@f337d8e`（`f337d8ef4e4995e7bf1d3b5c95e8f0ea6e925fb9`，v1.12.2 / Schema v7）
- 候选：当前工作区未提交改动（按要求不 commit / 不 push，故无候选 SHA）
- 上游提交：无（本卡无前置）
- 状态：**可做的原契约行为已实现并验证；D1 涉界项 BLOCKED，整卡未标通过**

## 1. 改动文件

| 文件 | 改动 |
|---|---|
| `backend/app/providers/base.py` | 新增内部防挂死上限 `DEFAULT_ASR_STOP_DRAIN_TIMEOUT_S = 1.0`（非契约值）；`ASRSession.stop()` docstring 明确停止语义 |
| `backend/app/providers/volcengine_asr.py` | `stop()` 停止收新帧、发 `is_last` 结束帧后保留读循环至 `is_last` 终态响应或有界等待；终态事件、`_stop_draining`、幂等 `_stop_completed` |
| `backend/app/providers/dashscope_asr.py` | 两个会话（`DashScopeRealtimeASRSession` / `DashScopeQwenRealtimeASRSession`）同样处理；分别以 `task-finished` / `transcription.completed` 为终态；补 final 去重 |
| `backend/app/providers/tencent_asr.py` | `stop()` 改为等 `{"type":"end"}` 后的 `final == 1` 终态响应（或服务端关闭）；补 final 去重与终态事件 |
| `backend/app/domain/realtime/service.py` | 每会话回调 token：停止后旧会话的迟到 `on_transcript` / `on_status` / `on_error` 回调不再影响下一场；`_stop_channel` / `_stop_all_channels` 在 stop 完成后失效 token |
| `backend/tests/test_wave21_asr_stop_final.py` | 新增本卡测试：四种协议桩 + 真实临时库断言，36 用例 |

未改：Contract / Schema / 默认开关 / 版本号 / 台账 / 看板 / 其他业务模块。未 commit、未 push。生产代码 diff 统计：5 files changed, 194 insertions(+), 17 deletions(-)；另新增 1 个测试文件。

## 2. 原问题复现与修复机制

### 2.1 旧版红测（先写测试、未改代码）

- 命令（workdir `backend`）：`.\.venv\Scripts\python.exe -m pytest tests/test_wave21_asr_stop_final.py -q`（`$env:PYTHONUTF8='1'`）
- 退出码：**1** → `28 failed, 8 passed, 1 warning in 8.08s`
- 证据：`RED_TEST_OUTPUT.txt`
- 复现：`test_four_protocol_stubs_receive_delayed_final_before_stop_returns[volcengine/dashscope_paraformer/dashscope_qwen/tencent]` 在 150/500 ms 延迟时 events 为空；`test_real_temp_db_last_sentence_persisted_before_meeting_ended[*]` 落库 0 条；`test_stale_transcript_callback_cannot_write_next_meeting` 旧回调写进新会议 1 条。
- 根因（基线）：火山 `stop()` 发完结束帧后 `await asyncio.sleep(0.05)` 就 `_recv_task.cancel()`（仅 50ms 窗口）；腾讯发 `{"type":"end"}` 后立即取消读循环（0 等待）；百炼两种会话同为 `sleep(0.05)` 后取消；百炼/腾讯无 final 去重；service 的 `_on_transcript` 只读当前 `_meeting_id`，无会话归属校验。

### 2.2 修复机制

- `stop()`：设 `_stopped` 后 `send_frame()` 立即拒收新帧；经 `_send_lock` 发协议结束信号（火山 `encode_volcengine_audio_frame(b"", is_last=True)`、百炼 Paraformer `finish-task`、Qwen `input_audio_buffer.commit`、腾讯 `{"type":"end"}`）。
- 保留 `_recv_loop`（`while not self._stopped or self._stop_draining`）至厂商终态：火山 `VolcengineServerFrame.is_last`（flags `0x02` 或负 sequence）、百炼 Paraformer `task-finished`、Qwen `conversation.item.input_audio_transcription.completed`、腾讯 `final == 1`（或服务端关闭 `recv() is None`；`_recv_loop` 的 finally 也会置终态事件）。
- 终态事件在 `_handle_*` 的 `await self._on_transcript(...)` 完成（含 SQLite 落库）之后才 `set()` → 末句写入先于 stop 返回、先于 meeting ended 提交（`test_real_temp_db_last_sentence_persisted_before_meeting_ended` 用真实临时库 + 顺序 spy 断言）。
- 有界等待是**实现内防挂死上限** `DEFAULT_ASR_STOP_DRAIN_TIMEOUT_S=1.0`（可经会话构造的 `stop_drain_timeout_s` 测试参数缩小），**不是 D1 的「末句确认超时预算」契约值**。
- 超时/先断开/无响应：`wait_for` 超时后转取消 `_recv_task` 并 `await`，`_recv_task=None`、`_reconnect_task=None`；`_stopped=True` 后 `_schedule_reconnect` 直接 return，停止时禁止自动重连。`_stop_completed` 使重复 `stop()` 直接返回。
- `final` 去重：火山原有 `_emitted_finals`；百炼 Paraformer / Qwen 与腾讯新增 `_emitted_finals`（`(start_ms, text)`），`_connect_once` 时清空。
- 迟到旧回调：`_open_asr_channel` 为每个会话生成 `callback_token`，包装 `on_transcript` / `on_status` / `on_error`；`_stop_channel` / `_stop_all_channels` 在 `session.stop()` 完成后 pop/clear，旧会话回调被丢弃。
- 未新增：Contract/WS 字段、新状态、新事件、Schema、默认开关、缓存版本。

## 3. AC-1 ~ AC-3 逐条状态

| AC | 状态 | 实际观察（预期） | 证据 |
|---|---|---|---|
| AC-1 | **部分 PASS / BLOCKED（「约定预算」未裁决）** | 四种协议桩（火山、百炼 Paraformer、百炼 Qwen、腾讯）在 5 / 150 / 500 ms 延迟均返回 1 条 final：`[e.text for e in events] == ["FINAL_DECISION"]`，各只收到 1 次；重复输入只收 1 次；多条不同 final 两条都到。真实临时库：`list_utterances(meeting_id)==1 条 FINAL_DECISION`、meeting.status=='ended'、`transcript.final` 与 `utterance.final` 的序号在 `meeting.ended` 之前。 | `test_four_protocol_stubs_receive_delayed_final_before_stop_returns`、`test_four_protocol_stubs_dedupe_repeated_final`、`test_four_protocol_stubs_receive_multiple_distinct_finals`、`test_real_temp_db_last_sentence_persisted_before_meeting_ended`（4 协议 × 各场景）；`GREEN_TEST_OUTPUT_1.txt` |
| AC-2 | **BLOCKED（可做部分 PASS）** | 可做部分：无响应（stop_drain_timeout 0.05s 下 <500ms 返回）、服务端先断开、重复 stop、暂停中停止、双路一侧 stop 抛异常其余正常（另一路 final 落库、meeting ended），均无挂死，`_recv_task is None` / `_reconnect_task is None`。「显示不完整风险」「约定预算」在现行契约无状态/事件字段，D1 未裁决 → 不新增，未验证。 | `test_stop_with_no_response_returns_bounded_without_leftover_tasks`、`test_stop_after_server_disconnect_returns_without_hang`、`test_stop_is_idempotent`、`test_stop_while_paused_still_receives_final`、`test_one_channel_stop_failure_does_not_block_other_channel` |
| AC-3 | **PASS** | 停止后迟到旧回调（旧会话 on_transcript）调用后，新会议 `list_utterances==[]`；`toggle_mic(mic_enabled=False)` 只 stop mic（mic.stop_calls==1、loopback.stop_calls==0）且 loopback 仍可写句；正常结束 usage_recorder 记 2 条（`audio_ms` = [40,120] 对应两通道）。 | `test_stale_transcript_callback_cannot_write_next_meeting`、`test_toggle_mic_off_does_not_stop_loopback`、`test_normal_stop_keeps_per_channel_usage` |

> 结论：AC-1 的「可做」行为（正常终态等待、去重、写明先于结束）通过；AC-1 的「预算内」判据、AC-2 的「显示不完整风险」和「约定预算」属 D1 未裁决内容，**不擅自新增**，记 **BLOCKED**；AC-3 通过。**整卡不能标为通过**（任一 AC 未闭合）。

## 4. 测试命令 / 退出码 / 结果

| # | 命令（workdir=仓库根，除注明） | 退出码 | 结果 | 证据 |
|---|---|---:|---|---|
| 1 | `python -m pytest backend/tests/test_wave21_asr_stop_final.py -q`（修复前红测，cwd=backend） | 1 | 28 failed, 8 passed, 1 warning — 8.08s | `RED_TEST_OUTPUT.txt` |
| 2 | 同上（修复后，cwd=backend） | 0 | 36 passed, 1 warning — 6.46s | `GREEN_TEST_OUTPUT_1.txt` |
| 3 | `python -m pytest backend/tests/test_volcengine_asr.py backend/tests/test_dashscope_asr_and_proxy.py backend/tests/test_asr_hotwords_and_qwen3.py backend/tests/test_realtime_audio_and_asr.py backend/tests/test_production_realtime_mode.py backend/tests/test_realtime_api_and_replay.py -q` | 0 | 62 passed, 1 warning — 29.52s | `RELATED_TESTS_OUTPUT.txt` |
| 4 | `python tools/check-architecture.py` | 0 | `Architecture gate PASSED: 5 checked rule(s), 0 skipped, 0 violations.` | `ARCH_OUTPUT.txt` |
| 5 | `python -m compileall -q ...`（5 个生产文件 + 新测试） | 0 | 无输出（通过） | 记录于 `COMMANDS.md` |
| 6 | `python -m pytest backend/tests -q -rs`（全量，共享工作区） | 1 | 3 failed, 516 passed, 1 warning — 219.64s | `FULL_BACKEND_TESTS_OUTPUT.txt` |

### 全量失败归因（如实记录，不当作通过）

全量 3 failed 全部在 `backend/tests/test_explain_segmenter_and_rag.py`：
`test_stream_explanation_legacy_json_markdown_and_plain_outputs_still_parse`、`test_stream_explanation_missing_marker_uses_fallback_and_concise_filters_deltas`、`test_explain_default_timeouts_and_20s_continuous_stream_is_not_cut`。
该工作区同时存在其他卡的未提交改动（`backend/app/domain/explain/*`、`backend/tests/test_explain_segmenter_and_rag.py` 等，本卡 Allowed Modules 之外），失败断言是解释响应解析的 `failed == done` / required sections，与 M21-BE-003 的 5 个改动文件及测试无调用关系；本卡改动前后未触碰这些文件。**不把 516 passed 或这 3 failed 归为 M21-BE-003 的验证证据**；本卡相关 6 个测试文件 62 passed（第 3 行）。

## 5. 未验证项

- **真实云端服务商链路（火山引擎 / 百炼 / 腾讯云）**：`NOT_EXECUTED`。本卡全部测试为四种协议桩（假 WebSocket）+ 真实临时 SQLite（`tmp_path`）断言；无真实 Key、无外网请求。`MOCK / protocol-stub` 边界，不冒充真实链路。
- **真实 Windows WASAPI 声卡 / 真机停止流程**：`NOT_EXECUTED`（本卡不涉及真实设备）。
- **前端 / INT-001 结束协调联调**（结束提交→自动纪要→成功通知）：`NOT_EXECUTED`，属后续卡。
- **D1 未裁决（BLOCKED）**：对外「末句确认超时预算」数值与语义、末句确认超时「不完整风险」的显式状态/事件/文案、「会中手动请求」行为、「结束并退出是否等待纪要」、人工编辑优先级、新状态/事件/缓存版本 → 均未新增，未验证。
- 未运行 e2e / frontend / tools 门禁：不在本卡 Allowed Modules 与本卡适用检查范围内；未改前端。
- 未提交 commit/push，候选 SHA 无。

## 6. 回滚 / 风险 / 待 Reviewer 核验

- 回滚：仅回退本卡 5 个生产文件 + 删除 `backend/tests/test_wave21_asr_stop_final.py` 即恢复基线；无 Schema / 数据迁移 / 开关。
- 数据兼容：SQLite 无改；测试用 `tmp_path` 隔离，不碰用户库。
- 遗留风险：内部 1.0s 防挂死上限是工程实现值，不是契约「预算」；真实服务商终态帧型只按协议桩覆盖，需 Reviewer 用相邻场景（如 500ms 改 10ms）复核；超时后不显示「不完整风险」（D1 未裁决）。
- 待 Reviewer 核验：逐条复核 AC 表；确认未改 Contract/Schema/开关/版本/台账；复跑第 2、3、4 行命令；确认全量 3 failed 属并行其他卡 unrelated。
