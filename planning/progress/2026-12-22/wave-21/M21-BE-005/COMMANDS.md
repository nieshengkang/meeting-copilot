# M21-BE-005 测试命令与退出码

- 日期：2026-12-22（Asia/Shanghai）
- 环境：Windows · Python 3.13.14（`backend/.venv`）
- 基线：`develop@f337d8e`

| # | 命令 | 工作目录 | 退出码 | 结果 |
|---|---|---|---:|---|
| 1 | `$env:PYTHONUTF8='1'; .\.venv\Scripts\python.exe -m pytest tests/test_wave21_dual_channel_timeline.py -q -rs`（修复前红测，初版 9 项） | backend | 1 | 7 failed, 2 passed, 1 warning in 2.47s |
| 2 | 同上（修复后 12 项） | backend | 0 | 12 passed, 1 warning in 1.40s |
| 3 | `$env:PYTHONUTF8='1'; .\.venv\Scripts\python.exe -m pytest tests/test_wave21_dual_channel_timeline.py tests/test_wave21_asr_stop_final.py tests/test_volcengine_asr.py tests/test_dashscope_asr_and_proxy.py tests/test_asr_hotwords_and_qwen3.py tests/test_realtime_audio_and_asr.py tests/test_realtime_api_and_replay.py tests/test_production_realtime_mode.py tests/test_wave10_diarization.py tests/test_wave14_usage_insights.py -q -rs` | backend | 0 | 127 passed, 1 warning in 38.52s |
| 4 | `$env:PYTHONUTF8='1'; .\backend\.venv\Scripts\python.exe -m pytest backend\tests -q -rs` | 根目录 | 0 | 550 passed, 1 warning in 153.19s |
| 5 | `$env:PYTHONUTF8='1'; .\backend\.venv\Scripts\python.exe tools\check-architecture.py` | 根目录 | 0 | Architecture gate PASSED: 5 checked rule(s), 0 skipped, 0 violations. |
| 6 | `$env:PYTHONUTF8='1'; .\backend\.venv\Scripts\python.exe -m compileall -q ...`（6 文件） | 根目录 | 0 | 无输出（通过） |
| 7 | `$env:PYTHONUTF8='1'; .\backend\.venv\Scripts\python.exe -m unittest discover -s tools -p "test_*.py"` | 根目录 | 0 | Ran 47 tests — OK |

输出文件：`RED_TEST_OUTPUT.txt`、`GREEN_TEST_OUTPUT.txt`、`RELATED_TESTS_OUTPUT.txt`、`FULL_BACKEND_TESTS_OUTPUT.txt`、`ARCH_OUTPUT.txt`、`TOOLS_TESTS_OUTPUT.txt`。
