# M21-BE-009 红测摘要（改代码前）

- 命令（workdir: `backend`）：`$env:PYTHONUTF8='1'; .\.venv\Scripts\python.exe -m pytest tests\test_wave21_be009_audio_backlog_queue.py -q -rs`
- 退出码：1
- 输出：`11 failed, 1 warning in 4.73s`（完整原样输出见 `RED_BEFORE.txt`）

关键失败（改代码前）：

1. 新接口不存在：`AttributeError: 'RealtimeService' object has no attribute 'audio_queue_stats'`（11 条中多条在此处失败）。
2. 逐帧 create_task 复现：`test_blocked_sender_does_not_create_task_per_frame` —
   `AssertionError: task count grew by 400`，`assert 401 <= (1 + 5)`（400 帧 → 400 个待调度 `ingest_pcm_frame` 任务，无统一上限）。
3. 队列上限观测点缺失：`audio_queue_stats` / `_audio_ingress` 不存在，1/10/35s 隔离、队列高水位、共享预算、暂停恢复等用例在调用新方法处 `AttributeError`。

说明：以上为改 `backend/app/domain/realtime/service.py` 之前、只新增本卡测试文件时的真实运行结果。
