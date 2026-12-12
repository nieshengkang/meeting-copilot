# M17-BE-003 报告：腾讯 ASR 重连 / 恢复后的时间锚点

- **分支 / worktree**：`feat/wave-17-streaming-hit-anchor-version` @ `F:\chongwu\wt-wave-17`（未 commit / push）
- **Issue**：`planning/issues/wave-17/M17-BE-003.md`
- **边界**：只改 Allowed Modules；未改百炼 / 火山 provider、热词协议与逐字时间戳；未改 planning 台账；未升 Schema；未新增依赖；未读用户密钥

## 1. 改动文件

| 文件 | 改动 |
|---|---|
| `backend/app/providers/tencent_asr.py` | 时间锚点（+84 / −12） |
| `backend/tests/test_realtime_audio_and_asr.py` | 新增 5 项时间锚点用例与假 WS 辅助（+297） |
| `backend/tests/test_asr_hotwords_and_qwen3.py` | 未改动（回归通过） |

## 2. 实现要点

- **会话级引擎时钟** `_sent_audio_ms`（当前 WS 会话已发送音频毫秒，`len(frame) // 32`，`PCM_BYTES_PER_MS = 32`）与**突发锚点** `_burst_base_timeline_ms`（引擎时间 0 对应的会议时间轴偏移）、`_reanchor_pending`。
- **新 WS 会话**（`_connect_once`）：`_reset_engine_clock()`——引擎时间归零、无锚点。
- **`send_frame`**：不再丢弃 `timeline_ms`；未连接时 `ring_buffer.push(frame, timeline_ms)`；发送前 `_advance_engine_clock()`——突发内首个带 timeline 的帧建立 `base = timeline_ms − 已发送引擎时长`，发送失败则回滚时钟并按原 timeline 重新缓冲。
- **`_flush_ring_buffer`**：改用 `drain_with_timeline()`，补发帧携带各自 timeline；补发开始即新突发，首个补发帧重新锚定；中断时按原 timeline 重新缓冲。
- **`resume()`**：置 `_reanchor_pending`——下一帧带 timeline 时重锚（引擎时钟在暂停期间未前进而时间轴已前进）；在此之前到达的暂停前迟到结果仍用旧锚点。
- **结果映射**（`_handle_server_message`）：`start_ms / end_ms = base + 引擎 start_time / end_time`（`max(0, …)`）；无锚点（调用方未传 `timeline_ms`）时退化为引擎时间，行为与改动前一致。
- **`stop()`**：重置时钟。

## 3. 测试命令与真实结果（2026-12-12，Python 3.13.14）

| 检查 | 命令 | 结果 |
|---|---|---|
| Issue 指定用例 | `pytest backend/tests/test_realtime_audio_and_asr.py backend/tests/test_asr_hotwords_and_qwen3.py -q` | **24 passed**，1 warning，1.36s |
| 实时链路回归（附加） | `pytest backend/tests/test_realtime_api_and_replay.py backend/tests/test_realtime_audio_and_asr.py backend/tests/test_asr_hotwords_and_qwen3.py backend/tests/test_dashscope_asr_and_proxy.py backend/tests/test_volcengine_asr.py -q` | **55 passed**，13.07s |
| 架构门禁 | `python tools/check-architecture.py` | **5/5 PASS，0 违规** |

新增用例（`test_realtime_audio_and_asr.py`）：

1. `test_tencent_asr_reconnect_maps_results_onto_meeting_timeline`：会话 1 引擎 `0..80ms` → `1000..1080`；断线后补发到新会话（引擎归零）→ `1080..1200`，不再回退到 0，起始时间单调。
2. `test_tencent_asr_resume_reanchors_timeline_without_drift`：暂停期间帧被丢弃，恢复后首帧 `1240` 重锚（`base = 1240 − 80`）→ `1240..1320`。
3. `test_tencent_asr_late_pre_pause_result_keeps_previous_anchor_after_resume`：恢复后、新帧到达前的迟到结果仍按旧锚点（`1040..1080`）。
4. `test_tencent_asr_replay_after_ring_buffer_overflow_anchors_on_first_surviving_frame`：环形缓冲溢出淘汰最旧帧后，补发以首个存活帧（`1120`）锚定 → `1120..1200`。
5. `test_tencent_asr_without_timeline_ms_keeps_engine_timestamps`：不传 `timeline_ms` 时保持引擎时间（`100..600`）。

## 4. Mock / Real 边界

- **MOCK / 合成**：全部用例使用假 WS（`_ScriptedTencentWS`：脚本化结果、断线注入、暂停 / 恢复、缓冲溢出），无网络、无密钥、无真实音频。
- **NOT_EXECUTED**：真实腾讯云 ASR 链路（引擎时间语义、真实重连行为）未验证，标定列入 `M17-QA-003`；未做 e2e（Issue 未要求）。

## 5. 遗留与风险

1. **引擎时间语义为假设**：`start_time` / `end_time` 按「会话内已发送音频的相对毫秒」处理；真实链路未验证。
2. **跨突发迟到结果**：新一轮突发首帧之后才到达的上一突发结果按最新锚点映射，偏差 = 突发间隔；通用分段映射（Spike 的 `EngineTimelineMapper`）留后续。
3. **引擎时钟按字节估算**（`32 B/ms`，异常短帧以 `max(1, …)` 兜底）；非 40ms 标准帧时可能有累计偏差。
4. **百炼 / 火山**未纳入本 Issue，各自的 `base_ms` 逻辑未复核。
5. 未改 `docs/04-api/**`（按指示）；契约层面无变更。
