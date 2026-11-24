# Wave 7 验收与跨进程 E2E 证据报告

- **日期**：2026-11-24
- **分支**：`feat/wave-7-kb-scope-scroll-onboarding`（基于 `develop` v1.1.5）
- **覆盖任务**：`M7-BE-001`、`M7-FE-001`、`M7-FE-002`、`M7-FE-003`、`M7-QA-001`
- **上位依据**：`docs/01-prd/11-Wave7-增量裁决-v1.0.md`、`planning/ccr/CCR-001-meeting-kb-scope-api.md`（APPROVED）

---

## 1. 自动化门禁与测试结果（精确命令与输出）

| 门禁 | 执行命令 | 结果 |
|---|---|---|
| 架构门禁 | `python tools\check-architecture.py` | **PASS** — 5/5 规则，0 skipped，0 violations |
| 后端单测 & 集成 | `backend\.venv\Scripts\python.exe -m pytest backend\tests -q` | **192 passed**（含新增 `test_meeting_kb_scope.py` 4 项） |
| 跨进程 E2E | `backend\.venv\Scripts\python.exe -m pytest e2e -q` | **23 passed, 0 skipped**（含新增 `test_m7_kb_scope_smoke.py` 2 项真实子进程验证） |
| 前端 Typecheck | `npm --prefix frontend run typecheck` | **PASS** — `tsconfig.json` & `tsconfig.electron.json` 0 errors |
| 前端 Vitest | `npm --prefix frontend test` | **33 files / 157 passed**（含新增 `meetingKbScope.test.ts` 6 项、`streamingFollowScroll.test.tsx` 3 项、`productTour.test.tsx` 4 项） |
| 前端 & Electron 构建 | `npm --prefix frontend run build` | **PASS** — Vite renderer + Electron main/preload 构建成功 |

---

## 2. Anti-Fake 边界披露（Mock/jsdom vs 真实环境）

### 已在真实跨进程 / 本地环境中验证
- `e2e/test_m7_kb_scope_smoke.py` 真实拉起 `python -m app.main` 独立子进程（`127.0.0.1` 随机端口 + 隔离 `MC_DATA_DIR` + `X-MC-Token` 鉴权），端到端验证：
  - `PUT /api/v1/meetings/{meeting_id}/kb-scope` 去重保序、空数组语义（全部启用库）、`404 MEETING_NOT_FOUND`、`404 KB_NOT_FOUND`、`422 VALIDATION_ERROR`（含完整 `disabled_kb_ids`）；
  - 会中加库后，后续 `explain-now` 与 `ask` 命中新库引用，已完成解释不被追溯改写；
  - 停用 `default` 知识库后仍允许回放会议（无 `KB_SCOPE_REQUIRED` 拦截）。
- `frontend/tests/productTour.test.tsx` 在真实文件系统校验 `src/assets/onboarding/tour-manifest.json` 引用的 6 份离线 SVG 资产全部存在、`alt` 非空、总体积远低于 8MB、零密钥与本机路径泄露。

### 依赖 Mock / jsdom（以及真机人工验收）
- 后端与 E2E 的 RAG 解释、追问与向量检索自动化运行在 **Mock LLM + Mock Embedding** 模式下，未在 CI 中调用真实云端大模型 API 或真实 Windows WASAPI 声卡采集。
- 流式跟随滚动（`M7-FE-002`）与产品导览（`M7-FE-003`）的自动化测试运行在 **Vitest + jsdom** 下；2026-11-24 人工 CTO 已在 Windows 桌面端完成实际体验验收并确认「体验无问题」，授权提 PR 合入 `develop`。

---

## 3. 遗留风险与回滚方案

- **遗留项**：
  1. 导览 6 页资产首版采用离线矢量产品示意图（SVG，零外部网络依赖、总大小 < 25KB），后续如 CTO 需要可按固定演示数据集替换为真机双主题位图截图；
  2. 建议在合入 `develop` 前执行一次桌面端 `start-desktop.bat` 手测清单（滚动暂停/恢复、版本化导览自动弹出与帮助中心重看）。
- **回滚**：无 SQLite Schema 迁移、无 WS 协议破坏、无高风险开关变更；回退专题分支 `feat/wave-7-kb-scope-scroll-onboarding` 即可完整恢复至 `v1.1.5`。
