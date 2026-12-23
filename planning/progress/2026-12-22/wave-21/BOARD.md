# Wave 21 执行看板（2026-12-22 开工）

状态口径：`READY` = 已开工待实施；`IN_PROGRESS` = 已交部分证据待复核；`BLOCKED` = 需裁决（D1–D6 涉界部分）。

| 任务 | 优先级 | 组 | 状态 | 备注 |
|---|---:|---|---|---|
| M21-OPS-001 | P1 | G | IN_PROGRESS | 基线红测复现 + 锁文件 8 条 HTTP→HTTPS 最小修正，见 M21-OPS-001/REPORT.md |
| M21-QA-001 | P1 | F | IN_PROGRESS | 原 58 问 Mock 基线复跑，见 M21-QA-001/REPORT.md |
| M21-QA-003 | P0 | H | IN_PROGRESS | S1–S7 场景清单已固化，见 M21-QA-003/S1-S7_SCENARIOS.md |
| M21-BE-001 | P0 | A | IN_PROGRESS | 批次 1 已交：AC-1/2/3 自动化 PASS，见 BATCH1_INTEGRATION_REPORT.md |
| M21-BE-002 | P0 | A | IN_PROGRESS | 批次 2 已交：AC-1/2/3 自动化 PASS，见 BATCH2_INTEGRATION_REPORT.md |
| M21-INT-001 | P0 | A | IN_PROGRESS | 批次 3 已交：AC-1/2 PASS，AC-3 部分 PASS，AC-4 BLOCKED（D1） |
| M21-FE-001 | P0 | B | IN_PROGRESS | 批次 1 已交：AC-1/2/3 自动化 PASS（真机 NOT_EXECUTED） |
| M21-BE-004 | P0 | C | IN_PROGRESS | 批次 1 已交：AC-1 PASS 限同进程 / AC-2 PARTIAL / AC-3 BLOCKED |
| M21-BE-003 | P0 | D | IN_PROGRESS | 批次 1 已交：AC-1 部分 PASS / AC-2 BLOCKED / AC-3 PASS |
| M21-FE-002 | P0 | B | IN_PROGRESS | 批次 4 已交：AC-1/2 PASS，AC-3 NOT_EXECUTED，D1 BLOCKED |
| M21-BE-005 | P1 | D | IN_PROGRESS | 批次 2 已交：AC-1/2/3 自动化 PASS |
| M21-FE-003 | P1 | B | IN_PROGRESS | 批次 2 已交：AC-1/2/3 自动化 PASS |
| M21-FE-004 | P1 | B | IN_PROGRESS | Wave 21-R1 已交：AC-1/2/3 自动化 PASS |
| M21-FE-005 | P1 | E | IN_PROGRESS | 批次 3 已交 A 部分：AC-1/2 PASS，AC-3 BLOCKED（D4） |
| M21-BE-007 | P1 | A | IN_PROGRESS | Wave 21-R1 已交：AC-1/2 PASS，AC-3 后端同源 PASS；D5 BLOCKED，整卡未标通过 |
| M21-INT-002 | P1 | A | READY | 等 BE-007、FE-004、D5 |
| M21-BE-009 | P1 | D | IN_PROGRESS | Wave 21-R1 已交：AC-1 PASS，AC-2 PARTIAL，AC-3 PASS；D6 BLOCKED |
| M21-FE-007 | P1 | E | IN_PROGRESS | Wave 21-R1 已交：AC-1/2/3 自动化 PASS |
| M21-QA-002 | P1 | F | READY | 按模块验收 |
| M21-BE-008 | P2 | C | READY | 等 BE-004、QA-001、INT-002 |
| M21-BE-010 | P2 | A | READY | 等 INT-002 |
| M21-FE-006 | P2 | B | READY | 最后执行 |

> 本表由主控按总计划 §1 首轮派单建议生成，非验收结论。任一 AC 未验证前不得算通过。





