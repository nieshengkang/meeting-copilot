# M21-FE-005 测试命令与退出码

- 日期：2026-12-22（Asia/Shanghai）
- 环境：Windows 10.0.26200 · Node v22.23.2 · npm 10.9.8 · vitest 3.2.7
- 基线：`develop@f337d8ef4e4995e7bf1d3b5c95e8f0ea6e925fb9`（v1.12.2 / Schema v7）
- 工作目录：`F:\chongwu-projects\meeting-copilot`（除注明外）

| # | 命令 | 退出码 | 结果 |
|---|---|---:|---|
| 1 | `npm --prefix frontend test -- tests/wave21DepositFeedback.test.tsx`（修复前基线，HistoryPage.tsx 为 HEAD） | 1 | **8 failed / 5 passed (13)**，17.41s（`RED_BEFORE.txt`） |
| 2 | `npm --prefix frontend test -- tests/wave21DepositFeedback.test.tsx`（修复后） | 0 | **1 file / 13 passed**，10.28s（`TARGETED_TEST_AFTER.txt`） |
| 3 | `npm --prefix frontend test -- tests/wave21DepositFeedback.test.tsx tests/m5HistoryPage.test.tsx tests/wave16ExportMenu.test.tsx tests/m6Phase3KbAndHistory.test.tsx tests/layoutAndPreviewWidth.test.tsx tests/productionModeAndReadiness.test.tsx` | 0 | **6 files / 37 passed**，17.37s（`RELATED_TESTS_AFTER.txt`） |
| 4 | `npm --prefix frontend test` | 0 | **60 files / 334 passed**，106.51s（`FULL_TEST_AFTER.txt`；开工前已交其他卡为 59 files / 321，+1 file / +13） |
| 5 | `npm --prefix frontend run build:renderer` | 0 | `✓ built in 17.00s`；仅既有 chunk >500 kB 警告（`BUILD_RENDERER_AFTER.txt`） |
| 6 | `npm --prefix frontend run typecheck` | 2 | 仅既有 M21-OPS-001 阻塞 2 条：`electron/main.ts(250,74)`、`tests/wave18Updater.test.ts(3,50)` 的 `TS2307 Cannot find module 'electron-updater'`；本卡文件 0 新增错误（`TYPECHECK_AFTER.txt`） |
| 7 | `python tools/check-architecture.py` | 0 | Architecture gate PASSED: 5 checked rule(s), 0 skipped, 0 violations（`ARCH_OUTPUT.txt`） |
| 8 | `git diff --check` | 0 | 无输出（无空白错误） |

输出文件：`RED_BEFORE.txt`、`TARGETED_TEST_AFTER.txt`、`RELATED_TESTS_AFTER.txt`、`FULL_TEST_AFTER.txt`、`TYPECHECK_AFTER.txt`、`BUILD_RENDERER_AFTER.txt`、`ARCH_OUTPUT.txt`。

> 测试均为 jsdom + mock apiClient / mock clipboard 的 `MOCK` 级自动化证据，不代表真实 Electron 或真实后端验证。`SKIPPED`: 0。
