# M21-BE-005 双路音频共用会议时间轴 — 执行报告

- 任务卡：[M21-BE-005](../../../../issues/wave-21/M21-BE-005.md) · P1 · 工作组 D · Backend / Audio
- 日期：2026-12-22
- 基线：`develop@f337d8e`（v1.12.2 / Schema v7）
- 候选状态：工作区未提交改动（按任务卡不 commit / 不 push，无候选 SHA）
- 上游：M21-BE-003 的未提交改动已在当前工作区（`backend/app/domain/realtime/service.py`、`backend/app/providers/{base,tencent_asr,dashscope_asr,volcengine_asr}.py` 等），**未回退**；本卡改动在其之上。
- 结论：**AC-1 / AC-2 / AC-3 的本地自动化验证 PASS**；真实厂商时钟偏差与腾讯时钟按任务卡留待 QA-002 实测（NOT_EXECUTED）。

## 1. 改动文件（本卡新增改动）

| 文件 | 改动 |
|---|---|
| `backend/app/domain/realtime/service.py` | 新增 `_channel_sent_ms` 独立送帧时长台账（`__init__` / start / stop / start_replay 清零）；新增 `_next_channel_timeline_ms()`（`_compute_elapsed_ms()` 的单调时钟会议有效时间为锚，`max(cursor, elapsed)` 自动重锚；replay 不套用墙钟）；`ingest_pcm_frame` 用它取代直接 `_channel_timeline_ms[channel] += 40` 并累计 `_channel_sent_ms`；`_stop_locked` 的 usage `audio_ms` 改用 `_channel_sent_ms` 快照（不再用时间轴定位值计费） |
| `backend/app/providers/dashscope_asr.py` | Paraformer / Qwen3 两个会话：新增 `_sent_audio_ms` / `_next_timeline_ms` 与 `_note_sent_frame_timeline()`——成功发送后推进引擎时钟，相邻帧时间轴断差 >20ms 时以 `timeline_ms - _sent_audio_ms` 重锚（暂停恢复、服务端重锚）；`_flush_ring_buffer` / `send_frame` 统一走该 helper；`_connect_once` 清零 |
| `backend/app/providers/volcengine_asr.py` | 同上：`VolcengineRealtimeASRSession` 新增 `_sent_audio_ms` / `_next_timeline_ms` / `_note_sent_frame_timeline()`，发送与缓冲重放后推进并支持断差重锚，`_connect_once` 清零 |
| `backend/tests/test_wave21_dual_channel_timeline.py` | 新增本卡测试 12 项：600s 首帧锚定、多次关开、暂停恢复、重连、计费与送帧时长、重发不重复、回声去重/历史顺序/SRT/VTT、声纹切片、三家服务商相对时钟与断差重锚、缓冲重放保留原采集时间、replay 不套墙钟 |

未改：Contract / Schema / 默认开关 / 版本号 / 受保护基线 / 台账 / 其他业务模块；未 commit、未 push。`providers/base.py`、`providers/tencent_asr.py`、`domain/realtime/{dedup,diarizer}.py` 本卡无新增改动（Tencent 的时间锚点为上游 M17-BE-003 既有实现，回归覆盖；其余为既有行为回归覆盖）。

## 2. 原问题复现与修复机制

- 修复前：`service.py` 的 `ingest_pcm_frame` 用 `timeline_ms = self._channel_timeline_ms[channel]`（每通道自增的“累计通道时长”），且 `_stop_locked` 的计费也读同一字典快照。第 600 秒才 `toggle_mic` 时，`_channel_timeline_ms["mic"]` 仍为 0 → 首帧传给提供商 `timeline_ms=0`（应为 600000）；而且定位值与计费值被同一个变量绑定。
- 修复后：会议有效时间 = `_compute_elapsed_ms()`（`time.monotonic()` 起点 + `_accumulated_active_ms`，暂停不累计，沿用既有 `elapsed_ms` 计时规则）。`_next_channel_timeline_ms` 对每帧取 `max(通道 cursor, 会议有效时间)` 后 +40ms → 关麦期间空档后首帧/暂停恢复首帧/重连首帧都自然锚到当时的会议有效时间（±40ms 容差内），并保证只前进不回退。计费另设 `_channel_sent_ms`，每收一帧加 `len(pcm_frame)//32` ms（＝40ms），与时间轴定位彻底解耦；缓冲重放（provider ring buffer 内）不经过 `ingest_pcm_frame`，不重复计数，且其 `timeline_ms` 原始采集时间原样保留。
- 红测（改代码前、初版测试文件 9 项）：`7 failed, 2 passed, 1 warning in 2.47s`（`RED_TEST_OUTPUT.txt`）：首帧 `599960 <= 0` 失败、多次关开 `[0,40,80] != [600000,608000,638000]`、暂停恢复 `40 != 1000`、重连 `[0,40,80] != [0,5000,8000]`、`_channel_sent_ms` AttributeError、声纹切片 `(0,120)!=(600000,600120)`。
- 绿测（全部改动后 12 项）：`12 passed, 1 warning in 1.40s`（`GREEN_TEST_OUTPUT.txt`）。

## 3. 测试命令 / 退出码 / 结果

| # | 命令 | 工作目录 | 退出码 | 结果 | 证据 |
|---|---|---:|---:|---|---|
| 1 | `$env:PYTHONUTF8='1'; .\.venv\Scripts\python.exe -m pytest tests/test_wave21_dual_channel_timeline.py -q -rs`（修复前红测，初版 9 项） | backend | 1 | 7 failed, 2 passed, 1 warning in 2.47s | `RED_TEST_OUTPUT.txt` |
| 2 | 同上（修复后 12 项） | backend | 0 | 12 passed, 1 warning in 1.40s | `GREEN_TEST_OUTPUT.txt` |
| 3 | `$env:PYTHONUTF8='1'; .\.venv\Scripts\python.exe -m pytest tests/test_wave21_dual_channel_timeline.py tests/test_wave21_asr_stop_final.py tests/test_volcengine_asr.py tests/test_dashscope_asr_and_proxy.py tests/test_asr_hotwords_and_qwen3.py tests/test_realtime_audio_and_asr.py tests/test_realtime_api_and_replay.py tests/test_production_realtime_mode.py tests/test_wave10_diarization.py tests/test_wave14_usage_insights.py -q -rs` | backend | 0 | 127 passed, 1 warning in 38.52s | `RELATED_TESTS_OUTPUT.txt` |
| 4 | `$env:PYTHONUTF8='1'; .\backend\.venv\Scripts\python.exe -m pytest backend\tests -q -rs` | 根目录 | 0 | 550 passed, 1 warning in 153.19s | `FULL_BACKEND_TESTS_OUTPUT.txt` |
| 5 | `$env:PYTHONUTF8='1'; .\backend\.venv\Scripts\python.exe tools\check-architecture.py` | 根目录 | 0 | Architecture gate PASSED: 5 checked rule(s), 0 skipped, 0 violations. | `ARCH_OUTPUT.txt` |
| 6 | `$env:PYTHONUTF8='1'; .\backend\.venv\Scripts\python.exe -m compileall -q backend\app\domain\realtime\service.py backend\app\providers\dashscope_asr.py backend\app\providers\volcengine_asr.py backend\app\providers\tencent_asr.py backend\app\providers\base.py backend\tests\test_wave21_dual_channel_timeline.py` | 根目录 | 0 | 无输出（通过） | 本报告 |
| 7 | `$env:PYTHONUTF8='1'; .\backend\.venv\Scripts\python.exe -m unittest discover -s tools -p "test_*.py"` | 根目录 | 0 | Ran 47 tests in 4.143s — OK | `TOOLS_TESTS_OUTPUT.txt` |

## 4. AC-1 ~ AC-3 逐条实际观察（含预期）

### AC-1 — PASS

- `test_first_mic_frame_at_600s_is_anchored_to_meeting_effective_time`：假单调钟 1000.0 起，`mic_enabled=False` 开始；`clock.advance(600_000)` 后 `toggle_mic(mic_enabled=True)` 并 `ingest_pcm_frame("mic", 1280B)`，捕获的 `sent_timelines[0] == 600_000`（断言区间 599_960 ≤ x ≤ 600_040；等于期望中心）。（修复前为 0）
- `test_repeated_mic_off_on_reanchors_each_first_frame`：600s 首帧 → 5s 后关麦 → 3s 后开麦 → 20s 后关麦 → 10s 后开麦，首帧序列 `[600000, 608000, 638000]` 严格递增。
- `test_pause_resume_uses_existing_elapsed_rule_and_stays_monotonic`：暂停前 `_compute_elapsed_ms()==1000`，暂停 120000ms 后仍为 1000（沿用既有 elapsed 规则：暂停不累计），恢复后首帧 ==1000，序列非降。
- `test_reconnect_first_frame_reanchors_to_meeting_time`：`reconnecting` 状态期间 5000ms 帧 → `connected` 后 8000ms 帧，序列 `[0, 5000, 8000]` 非降；`test_replay_source_keeps_its_prepared_timeline_not_wall_clock`：replay 不被墙钟影响（仍用预置时间轴 0）。
- 结论：AC-1 PASS（合成时钟 + 假会话录制；真实时间偏差见未验证项）。

### AC-2 — PASS

- `test_usage_billing_matches_sent_frame_duration_not_timeline_position`：loopback 7 帧=280ms（时间轴 0 起）、600s 后开麦 2 帧=80ms、关麦 300s、再开麦 3 帧=120ms；`_channel_sent_ms == {"loopback":280,"mic":200}`，usage 两条 `audio_ms` 排序 `[200,280]`、和 480 == 12×40；`_channel_timeline_ms["mic"]>=600000` 证明定位值未用于计费，600s+300s 关麦间隔未计。
- `test_resend_does_not_double_count_sent_frame_duration`：1 帧后 `_channel_sent_ms["mic"]==40`，再经 provider 侧两次重发调用仍 40。`test_buffered_replay_keeps_original_capture_timeline`：断线时缓冲的 600040 帧重放后相对时间映射回 600000~600120，保留原采集时间且不重复计费。
- 结论：AC-2 PASS（本地临时库/假时钟；无真实计费）。

### AC-3 — PASS（本地自动化）

- `test_echo_dedup_history_order_and_srt_vtt_use_anchored_timeline`：mic 600000 的「周三交付」与 loopback 同窗同文被回声去重丢弃（只 1 条）；后一条 700000「第二轮确认」进入；`list_utterances` 返回文本序 `["周三交付","第二轮确认"]`、start_ms `[600000,700000]` 升序；SRT 含 `00:10:00,000 --> 00:10:00,500` / `00:11:40,000 --> 00:11:40,800`，VTT 含 `00:10:00.000 --> 00:10:00.500`。
- `test_diarizer_timeline_slice_uses_anchored_timeline`：600s 处 3 帧 → `_diarizer.timeline.available_range()==(600000,600120)`，`slice_pcm(600000,600120)==b"".join(frames)`，声纹切片的切片时间轴随锚定生效。
- 三家服务商相对时钟：`test_three_provider_relative_timestamps_map_onto_anchored_meeting_time` 对 DashScope Paraformer / DashScope Qwen3 Realtime / Volcengine / Tencent 分别以首帧 `timeline_ms=600000` + 相对 100/500ms 得到 `start_ms=600100,end_ms=600500`；`test_three_provider_sessions_reanchor_relative_clock_after_timeline_gap` 对三家在 600040→610000 断差后首句映射回 `610000~610320`；`test_buffered_replay_keeps_original_capture_timeline` 覆盖缓冲重放原采集时间。
- Mock/Replay 不退化：相关 10 个测试文件 127 passed（含 `test_realtime_api_and_replay.py`、`test_wave10_diarization.py`、`test_wave14_usage_insights.py`），全量后端 550 passed。
- 结论：AC-3 PASS（协议级会话桩/临时库；真机与真实厂商 NOT_EXECUTED）。

## 5. 未验证项（NOT_EXECUTED）

- **真实厂商时钟偏差与腾讯时钟需 QA-002 实测**（任务卡 Required Tests 原文）：三家真实云端 ASR 的 WebSocket 与真实返回时间戳未接（无 Key、无外网请求）；本卡全部为可控时钟 + 假会话/协议级消息断言。
- **真实 Windows WASAPI 声卡、真机第 600 秒开麦、真实事件循环抖动**：未执行（QA-002/S6 范畴）。
- **1/2/4 小时等价回放与压力（S6）**：未执行。
- 前端 / e2e / PyInstaller 冻结冒烟：未执行（不在本卡 Allowed Modules 与适用检查）。
- 无独立 Reviewer 复核（按流程待主控移交）；工作区含其他卡并行未提交改动，全量 550 passed 为共享快照，不当作本卡独立候选基线。

## 6. 回滚 / 数据兼容 / 遗留风险

- 回滚：只回退本卡在 `service.py`、`dashscope_asr.py`、`volcengine_asr.py` 的新增 delta 并删除 `backend/tests/test_wave21_dual_channel_timeline.py`；不得回退上游 M21-BE-003 的未提交改动。无 Schema / 数据迁移 / 开关 / 版本号变更，重启即恢复。
- 数据兼容：只影响新帧的 `timeline_ms` 与 usage 的 `audio_ms` 记账，不改已有 DB 行、不改历史时间；回滚后同版本可读。
- 遗留风险：±40ms 为首帧锚点容差（本机假钟精确）；实际调度抖动/真实厂商偏差待 QA-002；时间轴锚定仅在 `_source_mode != "replay"` 生效，replay 保原样；`_channel_sent_ms` 以 `len(pcm_frame)//32` 计 ms，标准 1280B=40ms。
- 待 Reviewer 核验：复跑 `GREEN_TEST_OUTPUT.txt`、`RELATED_TESTS_OUTPUT.txt`、全量；确认未动契约/Schema/开关/版本号/台账；确认行号与上游 BE-003 的差异边界。
