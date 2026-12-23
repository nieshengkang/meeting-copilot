# M21-BE-003 测试命令与退出码

- 日期：2026-12-22（Asia/Shanghai）
- 环境：Windows 10.0.26200.9974 · Python 3.13.14（`backend/.venv`）
- 基线：`develop@f337d8e`

| # | 命令 | 退出码 | 结果 |
|---|---|---:|---|
| 1 | `$env:PYTHONUTF8='1'; .\.venv\Scripts\python.exe -m pytest tests/test_wave21_asr_stop_final.py -q`（cwd `backend`，修复前红测） | 1 | 28 failed, 8 passed, 1 warning — 8.08s |
| 2 | 同上（修复后） | 0 | 36 passed, 1 warning — 6.46s |
| 3 | `$env:PYTHONUTF8='1'; .\.venv\Scripts\python.exe -m pytest tests/test_volcengine_asr.py tests/test_dashscope_asr_and_proxy.py tests/test_asr_hotwords_and_qwen3.py tests/test_realtime_audio_and_asr.py tests/test_production_realtime_mode.py tests/test_realtime_api_and_replay.py -q`（cwd `backend`） | 0 | 62 passed, 1 warning — 29.52s |
| 4 | `$env:PYTHONUTF8='1'; .\backend\.venv\Scripts\python.exe tools\check-architecture.py`（cwd 根） | 0 | Architecture gate PASSED: 5 checked rule(s), 0 skipped, 0 violations. |
| 5 | `$env:PYTHONUTF8='1'; .\backend\.venv\Scripts\python.exe -m compileall -q`（5 个生产文件 + 新测试） | 0 | 无输出（通过） |
| 6 | `$env:PYTHONUTF8='1'; .\backend\.venv\Scripts\python.exe -m pytest backend/tests -q -rs`（cwd 根，全量） | 1 | 3 failed, 516 passed, 1 warning — 219.64s（3 failed 均在 `test_explain_segmenter_and_rag.py`，并行其他卡未提交改动，非本卡改动） |

输出文件：`RED_TEST_OUTPUT.txt`、`GREEN_TEST_OUTPUT_1.txt`、`RELATED_TESTS_OUTPUT.txt`、`ARCH_OUTPUT.txt`、`FULL_BACKEND_TESTS_OUTPUT.txt`。
