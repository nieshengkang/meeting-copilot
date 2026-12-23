# M21-BE-002 测试命令与退出码（2026-12-22）

工作目录：`F:\chongwu-projects\meeting-copilot`；Python：`backend\.venv\Scripts\python.exe`（3.13.14）；每个命令先 `$env:PYTHONUTF8='1'`。

| 序号 | 命令 | 退出码 | 结果 | 输出文件 |
|---:|---|---:|---|---|
| 1 | `python -m pytest backend/tests/test_wave21_be002_summary_coverage.py -q -rs`（修复前） | 1 | 8 failed, 9 passed, 1 warning in 1.15s | `RED_BEFORE.txt` |
| 2 | `python -m pytest backend/tests/test_wave21_be002_summary_coverage.py -q -rs`（修复后） | 0 | 17 passed, 1 warning in 0.36s | `TARGETED_TEST_AFTER.txt` |
| 3 | `python -m pytest backend/tests/test_wave21_be002_summary_coverage.py backend/tests/test_v1enh_unit.py backend/tests/test_v1enh_api.py backend/tests/test_wave21_be001_empty_response_isolation.py -q -rs` | 0 | 63 passed, 1 warning in 12.89s | `RELATED_TESTS_AFTER.txt` |
| 4 | `python -m pytest backend/tests -q -rs --ignore=backend/tests/test_wave21_dual_channel_timeline.py` | 0 | 538 passed, 1 warning in 187.85s | `FULL_TEST_AFTER_EXCL_CONCURRENT.txt` |
| 5 | `python -m pytest backend/tests -q -rs`（共享工作区原样，含并行任务红测） | 1 | 7 failed, 540 passed, 1 warning in 150.69s | `FULL_TEST_AFTER.txt` |
| 6 | `python -m unittest discover -s tools -p "test_*.py"` | 0 | Ran 47 tests in 3.982s, OK | `TOOLS_UNITTEST_OUTPUT.txt` |
| 7 | `python tools/check-architecture.py` | 0 | 5 checked / 0 skipped / 0 violations, PASSED | `ARCH_OUTPUT.txt` |
| 8 | `python -m py_compile backend/app/domain/v1enh/summary.py backend/tests/test_wave21_be002_summary_coverage.py` | 0 | compile OK | — |

第 5 行的 7 个失败全部属于并行任务在 14:20 新写入的 `backend/tests/test_wave21_dual_channel_timeline.py`（`RealtimeService` 无 `_channel_sent_ms` 等）；不是本卡文件、本卡未改，见报告 §4。
