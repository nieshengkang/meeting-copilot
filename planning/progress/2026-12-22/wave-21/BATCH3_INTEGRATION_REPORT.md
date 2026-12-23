# Wave 21 批次 3 集成复验记录（2026-12-22）

- 基线：`develop@f337d8e`（v1.12.2，Schema v7）· 未提交工作树（无候选 SHA）· 复验者：主控（非独立 Reviewer）
- 本批：M21-INT-001（P0，跨端）、M21-FE-005 A 部分（P1）

## 1. 本批已交

| 任务 | 证据 | AC 摘要 |
|---|---|---:|
| M21-INT-001 结束确认后再生成纪要 | [REPORT.md](M21-INT-001/REPORT.md) | AC-1 自动化 PASS（MOCK/stub）；AC-2 自动化 PASS（jsdom）；AC-3 部分 PASS（停止失败/掉线重连 NOT_EXECUTED）；AC-4 BLOCKED（D1）→ 整卡未通过 |
| M21-FE-005 纪要入库防误覆盖与复制反馈 | [REPORT.md](M21-FE-005/REPORT.md) | A 部分 AC-1/2 PASS（jsdom/MOCK）；AC-3 BLOCKED（D4 未裁决）；B 部分未实施 |

## 2. 集成后主控复验（2026-12-22）

| 命令 | 退出码 | 结果 |
|---|---:|---|
| `python -m pytest backend/tests -q -rs` | 0 | **556 passed**, 1 warning（167.45s） |
| `npm --prefix frontend test` | 0 | **61 files / 342 passed**（80.99s，顺序复跑） |
| `python -m pytest e2e -q -rs` | 0 | **34 passed**（108.76s） |
| `python tools/check-architecture.py` | 0 | 5 checked / 0 skipped / 0 violations |

> 注：并行压测期间偶发的 `v101SettingsUxAndDashScope` 超时单文件复跑 2 passed，已按环境偶发处理，不记回归。上面均为无并发顺序复跑结果。

## 3. 累计交付/边界

- 本轮共交：批次 1（BE-001、BE-003、BE-004、FE-001、OPS-001、QA-001）、批次 2（BE-002、FE-003、BE-005）、批次 3（INT-001、FE-005 部分）以及 QA-003 S1–S7 场景设计。
- 剩余 P0：M21-FE-002（依赖 FE-001、INT-001）、M21-QA-003 最终独立验收（待统一候选提交）。P1/P2 按总计划依赖继续。
- D1–D6 涉界项按总计划 §3 记 `BLOCKED`，未新增契约字段/状态/事件/缓存版本。
- 所有自动化仅 `MOCK`/stub 边界；真实云端、真机、独立 Reviewer 未执行。
