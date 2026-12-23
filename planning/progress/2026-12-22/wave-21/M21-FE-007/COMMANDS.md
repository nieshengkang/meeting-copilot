# M21-FE-007 测试命令与退出码

- 日期：2026-12-22（Asia/Shanghai）
- 环境：Windows 10.0.26200 · Node v22.23.2 · npm 10.9.8 · vitest 3.2.7
- 基线：`develop@f337d8ef4e4995e7bf1d3b5c95e8f0ea6e925fb9`（v1.12.2 / Schema v7）
- 工作目录：`F:\chongwu-projects\meeting-copilot`

| # | 命令 | 退出码 | 结果 |
|---|---|---|---:|
| 1 | `npm --prefix frontend test -- tests/wave21CloudDataScope.test.tsx`（修复前基线） | 1 | **13 failed / 1 passed (14)** → `RED_BEFORE.txt` |
| 2 | `npm --prefix frontend test -- tests/wave21CloudDataScope.test.tsx`（修复后） | 0 | **1 file / 14 passed (14)** → `TARGETED_TEST_AFTER.txt` |
| 3 | `npm --prefix frontend test -- tests/wave21CloudDataScope.test.tsx tests/meetingPage.test.tsx tests/productTour.test.tsx tests/knowledgeBasePage.test.tsx tests/m6Phase3KbAndHistory.test.tsx tests/wave15LoadingAndFirstLaunch.test.tsx` | 0 | **6 files / 50 passed** → `RELATED_TESTS_AFTER_FINAL.txt` |
| 4 | `npm --prefix frontend test -- --testTimeout=20000`（全量，放宽单测超时后） | 0 | **65 files / 383 passed (383)** → `FULL_TEST_AFTER_LONG_TIMEOUT.txt` |
| 5 | `npm --prefix frontend test`（默认 5s 超时，全量并发） | 1 | 3 次里均出现 5s 单测超时的偶发失败（每次非断言：不同文件；单跑全过，见 `FULL_TEST_FAILURES_RETRY.txt` 3 files/11 passed）：`FULL_TEST_AFTER.txt` 3 failed/379 passed、`FULL_TEST_AFTER_RETRY.txt` 2 failed/381 passed、`FULL_TEST_AFTER_FINAL.txt` 2 failed/381 passed。属环境并发负载不稳定性，最终全量资格以 #4 为准 |
| 6 | `npm --prefix frontend run typecheck` | 2 | 仅既有 M21-OPS-001 阻塞 2 条：`electron/main.ts(265,74)`、`tests/wave18Updater.test.ts(3,50)` 的 `TS2307 Cannot find module 'electron-updater'`；本卡文件 0 新增错误 → `TYPECHECK_AFTER.txt` |
| 7 | `npm --prefix frontend run build:renderer` | 0 | built in 32.97s；仅既有 chunk >500 kB 警告 → `BUILD_RENDERER_AFTER.txt` |
| 8 | `python tools/check-architecture.py` | 0 | Architecture gate PASSED: 5 checked rule(s), 0 skipped, 0 violations → `ARCH_OUTPUT.txt` |
| 9 | `git diff --check` | 0 | 无输出 → `GIT_DIFF_CHECK.txt` |

> #1 的 1 passed 为「不写 localStorage」基线本来就成立；其余 13 条是新增能力前置断言，旧代码无对应文案/元素。
> 所有自动化均为 jsdom + mock apiClient 的 `MOCK` 级证据，不代表真实 Electron / 真实后端。`SKIPPED`: 0。
