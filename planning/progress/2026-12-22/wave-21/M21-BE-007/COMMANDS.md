# M21-BE-007 复跑命令（2026-12-22）

工作目录：`F:\chongwu-projects\meeting-copilot`（仓库根）；`$env:PYTHONUTF8='1'`。

```powershell
# 红测（改代码前；2026-12-22 记录）
backend\.venv\Scripts\python.exe -m pytest backend/tests/test_wave21_be007_citation_validity.py -q -rs
# 退出码 1：18 failed, 5 passed, 1 warning in 4.45s -> RED_BEFORE.txt

# 绿测（改代码后）
backend\.venv\Scripts\python.exe -m pytest backend/tests/test_wave21_be007_citation_validity.py -q -rs
# 退出码 0：23 passed, 1 warning in 1.94s -> TARGETED_TEST_AFTER.txt

backend\.venv\Scripts\python.exe -m pytest backend/tests/test_wave21_be007_citation_validity.py backend/tests/test_explain_segmenter_and_rag.py backend/tests/test_explain_api_and_ws.py backend/tests/test_wave21_be001_empty_response_isolation.py backend/tests/test_wave21_be002_summary_coverage.py backend/tests/test_wave21_int001_stop_summary.py -q -rs
# 退出码 0：127 passed, 1 warning in 44.55s -> RELATED_TESTS_AFTER.txt

backend\.venv\Scripts\python.exe -m pytest backend/tests -q -rs
# 退出码 0：590 passed, 1 warning in 491.73s -> FULL_BACKEND_AFTER.txt

backend\.venv\Scripts\python.exe tools\check-architecture.py
# 退出码 0：Architecture gate PASSED: 5 checked, 0 skipped, 0 violations -> ARCH_AFTER.txt

$env:PYTHONPATH='backend'
backend\.venv\Scripts\python.exe planning\progress\2026-12-22\wave-21\M21-BE-007\offline_eval.py
# 退出码 0：pair_pass 6/6, out_of_range_pass 2/2 -> OFFLINE_EVAL.txt
```

说明：`FULL_BACKEND_AFTER.txt` 的 590 包含同工作区其他任务的未提交测试增量（非本卡全部归因）；本卡新增测试 23 项。
