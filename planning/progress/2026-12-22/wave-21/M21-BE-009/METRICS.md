# M21-BE-009 慢网络 / 队列高水位观测（合成）

- 方法：假单调钟（1 tick = 40ms）+ 可控阻塞 `send_frame`（asyncio.Event）+ `RealtimeService.audio_queue_stats()` 内部快照。
- 条件：每 tick 双路各送 1 帧（1280 B = 40ms 16kHz/16bit/mono）；`loopback` 阻塞，`mic` 正常。
- 数据均在派发阻塞释放前（最坏积压）取快照；`max_buffered = queued + in_flight + 提供商 ring buffer 长度`。

| blocked_ms | frames | collected | queued | in_flight | dropped | high_watermark | max_buffered | max_buffered bytes | wait_ms_max (释放后) |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 1,000 | 25 | 25 | 24 | 1 | 0 | 24 | 25 | 32,000 | ~960 |
| 10,000 | 250 | 250 | 249 | 1 | 0 | 249 | 250 | 320,000 | ~9,960 |
| 35,000 | 875 | 875 | 749 | 1 | 125 | 749 | 750 | 960,000 | ~34,960 |

- 上界：`DEFAULT_RING_BUFFER_MAX_FRAMES = 750` 帧 × 1280 B = 960,000 B（约 0.92 MiB）/ 通道；`max_buffered` 从未超过 750。
- 35s 超限时走“达到上限后拒绝新进入”的机械封顶（`dropped=125`）；**超限丢弃策略/用户提示/计费口径属 D6 未裁决，未新增为产品语义，记 BLOCKED**（此列只作实验计数，不当作裁决）。
- 释放后 `sent` 分别为 25 / 250 / 750，`sent + dropped == collected`；时间轴保持原帧时间：第 i 帧 `timeline_ms = i×40`，释放后下一帧 `= 875×40 = 35,000`（不压缩）。
- 阻塞期间 `wake_calls = 1`（跨线程 wake 回调至多 1 个在途；无逐帧 create_task，任务数不随帧数增长）。
- 另：`test_shared_budget_with_provider_reconnect_ring_buffer` 中 `ring_buffer` 预置 600 帧时，队列只再接受 150 帧（`600+150=750`），总占用恒 ≤ 750，无重复堆积。
