# Wave 21 批次 1 集成复验记录（2026-12-22）

- 基线：`develop@f337d8e`（`f337d8ef4e4995e7bf1d3b5c95e8f0ea6e925fb9`，v1.12.2，Schema v7）
- 候选：**未提交工作树**（按协议未 commit / 未 push；无候选 SHA，待人工复核）
- 复验者：主控（不是独立 Reviewer；下表任何 PASS 不替代独立复核）

## 1. 本轮已交（可复核证据）

| 任务 | 已交证据 | AC 摘要（照卡，不夸大） |
|---|---|---:|
| M21-BE-001 模型空响应与模板隔离 | [REPORT.md](M21-BE-001/REPORT.md)（+ RED_BEFORE/TARGETED_TEST_AFTER/FULL_TEST_AFTER） | AC-1/2/3 自动化 PASS；真实云端、前端、E2E `NOT_EXECUTED` |
| M21-BE-003 ASR 停止时接收末句 | [REPORT.md](M21-BE-003/REPORT.md) | AC-1 部分 PASS / BLOCKED（D1 预算）；AC-2 BLOCKED；AC-3 PASS → 整卡未通过 |
| M21-BE-004 原文件、SQLite 和 LanceDB 一致性 | [REPORT.md](M21-BE-004/REPORT.md) | AC-1 PASS（限同进程故障注入）；AC-2 PARTIAL；AC-3 BLOCKED（D3）→ 整卡未通过 |
| M21-FE-001 所有实时监听入口统一授权 | [REPORT.md](M21-FE-001/REPORT.md) | AC-1/2/3 自动化 PASS（jsdom/MOCK）；真机系统音频会话启动时间 `NOT_EXECUTED` |
| M21-OPS-001 恢复可复现的前端构建 | [REPORT.md](M21-OPS-001/REPORT.md) | 红测复现；`frontend/package-lock.json` 8 条 HTTP→HTTPS 最小修改；干净目录 typecheck/build/test 全过（自动化） |
| M21-QA-001 检索误命中评测与阈值标定 | [REPORT.md](M21-QA-001/REPORT.md) + report.md/json | 原 58 问 Mock 基线复跑；真实模型阈值标定 `NOT_EXECUTED` |
| M21-QA-003 独立回归与集成验收 | [S1-S7_SCENARIOS.md](M21-QA-003/S1-S7_SCENARIOS.md) | S1–S7 场景设计先行；独立复核尚未执行 |

## 2. 集成后主控复验（全量）

| 命令 | 退出码 | 结果 |
|---|---:|---|
| `python tools/check-architecture.py` | 0 | PASS：5 checked / 0 skipped / 0 violations |
| `python -m unittest discover -s tools -p "test_*.py"` | 0 | Ran 47 tests，OK（3.496s，需 PYTHONUTF8=1） |
| `python -m pytest backend/tests -q -rs` | 0 | **521 passed**, 1 warning（207.54s）— 基线 446 + 新增 75（BE-001 29 / BE-003 36 / BE-004 10） |
| `python -m pytest e2e -q -rs` | 0 | **34 passed**（175.53s）— 与基线一致，0 skip |
| `npm --prefix frontend test` | 0 | **58 files / 311 passed**（75.19s）— 基线 57/298 + FE-001 13 |
| `npm --prefix frontend run typecheck` | 2 | 仅 M21-OPS-001 既有 TS2307（electron-updater，环境偏差），无新增错误 |
| `npm --prefix frontend run build:renderer` | 0 | PASS（FE-001）；`npm run build` electron 段仍被既有 TS2307 阻塞 |

## 3. 边界与未决

- **D1–D6 仍未裁决**：BE-003 的「约定预算」、BE-004 的持久恢复格式等按总计划 §3 记 `BLOCKED`，未擅自新增字段/事件/Schema。
- **真实云端 / 真机**：`NOT_EXECUTED`（BE-001 用本地 HTTP 流桩；BE-003 用协议桩；FE-001 用 jsdom；余同）。
- 全量测试中的 1 warning 为既有的 StarletteDeprecationWarning（非本波引入）。
- 次轮（依依赖）：M21-BE-002（BE-001 后）、M21-FE-003（FE-001 后）、M21-BE-005（BE-003 后）等。

