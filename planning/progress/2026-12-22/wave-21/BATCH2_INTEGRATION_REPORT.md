# Wave 21 批次 2 集成复验记录（2026-12-22）

- 基线：`develop@f337d8e`（v1.12.2，Schema v7）· **未提交工作树**（无候选 SHA）
- 本批：M21-BE-002、M21-FE-003、M21-BE-005（均基于批次 1 未提交上游改动，未回退）
- 复验者：主控；非独立 Reviewer

## 1. 本批已交

| 任务 | 证据 | AC 摘要 |
|---|---|---:|
| M21-BE-002 纪要覆盖所有有效转写 | [REPORT.md](M21-BE-002/REPORT.md) | AC-1/2/3 自动化 PASS（本地桩模型+临时 SQLite）；真实云端 `NOT_EXECUTED` |
| M21-FE-003 连续会议状态隔离 | [REPORT.md](M21-FE-003/REPORT.md) | AC-1/2/3 自动化 PASS（jsdom/MOCK）；真实 Electron/WS 时序 `NOT_EXECUTED` |
| M21-BE-005 双路音频共用会议时间轴 | [REPORT.md](M21-BE-005/REPORT.md) | AC-1/2/3 自动化 PASS；真实厂商时钟/真机 `NOT_EXECUTED` |

## 2. 集成后主控复验（2026-12-22）

| 命令 | 退出码 | 结果 |
|---|---:|---|
| `python -m pytest backend/tests -q -rs` | 0 | **550 passed**, 1 warning（247.53s）；= 基线 446 + 75（批次1）+ 29（BE-002 17 + BE-005 12） |
| `npm --prefix frontend test` | 0 | **59 files / 321 passed**（69.14s 顺序复跑）；= 基线 57/298 + FE-001 13 + FE-003 10 |
| `python -m pytest e2e -q -rs` | 0 | **34 passed**（111.39s 顺序复跑）→ 与基线一致，0 skip |
| `python tools/check-architecture.py` | 0 | 5 checked / 0 skipped / 0 violations |
| `python -m unittest discover -s tools -p "test_*.py"` | 0 | 47 passed（PYTHONUTF8=1） |

**偶发说明**：三套全量并行压测时曾出现 2 个 test timeout（`tests/v101SettingsUxAndDashScope.test.tsx` 的 5000ms、`e2e/test_m7_kb_scope_smoke.py::test_m7_mid_meeting_kb_scope_switch_and_clear_e2e_mock`），分别在无并发隔离重跑 2/2 passed（1.4s）与 2/2 passed（11.09s）后，顺序全量复跑 321/321、34/34 全过 → 判为并发资源竞争偶发，不计回归；不顺延为通过证据。

## 3. 累计状态（主控复验）

- 已完成/已交自动化证据的任务：M21-OPS-001、M21-QA-001、M21-QA-003（场景）、M21-BE-001、M21-BE-002、M21-BE-003（部分）、M21-BE-004（部分）、M21-BE-005、M21-FE-001。
- 剩余：M21-INT-001 及后续 P1/P2（按总计划依赖推进）；D1–D6 涉及项保持 `BLOCKED`，未擅自新增契约字段。
- 所有自动化证据均为本机模拟边界，不代表真机/真实云端验收。
