# M21-BE-009 测试命令与结果

（workdir：仓库根 `F:\chongwu-projects\meeting-copilot`，除特别注明外；`$env:PYTHONUTF8='1'`）

| # | 命令 | 退出码 | 结果 | 证据 |
|---|---|---:|---|---|
| 1 | `backend\.venv\Scripts\python.exe -m pytest backend\tests\test_wave21_be009_audio_backlog_queue.py -q -rs`（改代码前红测） | 1 | 11 failed, 1 warning in 4.73s | `RED_BEFORE.txt` / `RED_BEFORE_SUMMARY.md` |
| 2 | 同上（改代码后绿测，workdir `backend`，`tests\test_wave21_be009_audio_backlog_queue.py`） | 0 | 11 passed, 1 warning in 26.88s | `GREEN_AFTER.txt` |
| 3 | `backend\.venv\Scripts\python.exe -m pytest backend\tests\test_wave21_be009_audio_backlog_queue.py backend\tests\test_wave21_dual_channel_timeline.py backend\tests\test_wave21_asr_stop_final.py backend\tests\test_volcengine_asr.py backend\tests\test_dashscope_asr_and_proxy.py backend\tests\test_asr_hotwords_and_qwen3.py backend\tests\test_realtime_audio_and_asr.py backend\tests\test_realtime_api_and_replay.py backend\tests\test_production_realtime_mode.py backend\tests\test_wave10_diarization.py backend\tests\test_wave14_usage_insights.py -q -rs` | 0 | 138 passed, 1 warning in 157.75s | `RELATED_TESTS_AFTER.txt` |
| 4 | `backend\.venv\Scripts\python.exe -m pytest backend\tests -q -rs` | 0 | 590 passed, 1 warning in 519.21s（0:08:39） | `FULL_BACKEND_TESTS_AFTER.txt` |
| 5 | `backend\.venv\Scripts\python.exe tools\check-architecture.py` | 0 | Architecture gate PASSED: 5 checked rule(s), 0 skipped, 0 violations. | `ARCH_OUTPUT.txt` |
| 6 | `backend\.venv\Scripts\python.exe -m unittest discover -s tools -p "test_*.py"` | 0 | Ran 47 tests in 18.180s — OK | `TOOLS_TESTS_OUTPUT.txt` |
| 7 | `backend\.venv\Scripts\python.exe -m compileall -q backend\app\domain\realtime\service.py backend\tests\test_wave21_be009_audio_backlog_queue.py` | 0 | 无输出（通过） | 本报告 |
| 8 | `git diff --check` | 0 | 无空白错误（仅其他文件既有 LF→CRLF 提示） | `GIT_DIFF_CHECK.txt` |

- 第 4 条是全量共享工作区快照：含其他并行卡新增测试（BE-007 等），不是本卡单独候选基线，不能用它单独证明本卡回归；第 2/3 条为直接证据。
- 全部为 `MOCK` / 合成：`asyncio.Event` 可控阻塞会话 + `_FakeClock` + 临时 SQLite；无真实声卡、无真实云端。`SKIPPED`: 0；warning 1 条为既有 `fastapi.testclient` StarletteDeprecationWarning。
