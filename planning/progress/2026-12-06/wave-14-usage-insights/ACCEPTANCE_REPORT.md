# Wave 14 验收报告（本地用量洞察：按服务商费用拆分与按日趋势）

- **日期**：2026-12-06
- **专题分支**：`feat/wave-14-usage-insights`（基于 `develop` `8b6072b` / `v1.7.0`）
- **视觉母本与上位裁决**：
  - Figma：[Screen L · Wave 14 用量洞察主视图（Light · 1440×900）](https://www.figma.com/design/84iYANWc1KyiFAMAo1ToSP?node-id=57-88) · [Screen M · 多态与暗黑合集](https://www.figma.com/design/84iYANWc1KyiFAMAo1ToSP?node-id=59-117)
  - [17-Wave14-用量洞察服务商费用拆分与按日趋势增量裁决-v1.0.md](../../../../docs/01-prd/17-Wave14-用量洞察服务商费用拆分与按日趋势增量裁决-v1.0.md)（`OD-018 ~ OD-023` 全部已批准闭环）
  - [CCR-006-usage-provider-breakdown-and-daily-trend.md](../../../ccr/CCR-006-usage-provider-breakdown-and-daily-trend.md)（`APPROVED`）
  - [05-Summary-History-Glossary-Usage-Contract-v0.1.md](../../../../docs/04-api/05-Summary-History-Glossary-Usage-Contract-v0.1.md)（已同步 §1.4 / §2 / §3.4）
  - [WAVE_14_PLAN.md](../../../WAVE_14_PLAN.md)

---

## 1. 交付范围与实现摘要

| Issue | 角色 | 核心交付 |
|---|---|---|
| `M14-BE-001` | Backend | 在 `backend/app/storage/database.py` 新增幂等索引 `idx_usage_records_created_at`（保持 `SCHEMA_VERSION = 6`，零表迁移）；在 `backend/app/storage/v1enh_repo.py` 新增 `get_usage_by_provider` 与 `get_daily_usage_rows` 纯本地 SQLite 聚合查询（支持 `tz_offset_minutes` 自然日分桶与 `include_mock` 过滤）；在 `backend/app/domain/v1enh/{usage,service}.py` 实现 `compute_usage_window`、`get_usage_by_provider`、`get_daily_usage`（空日补零、不回算历史费用）；在 `backend/app/api/{schemas,routes_v1enh}.py` 落地 `GET /api/v1/usage/by-provider` 与 `GET /api/v1/usage/daily`（强鉴权 `X-MC-Token` 与参数校验 `422`），保持 `GET /api/v1/usage/summary` 100% 兼容不变。 |
| `M14-BE-002` | Backend | 在 `backend/app/domain/v1enh/usage.py` 落地 CTO 批准的内置服务商参考单价表（`PRICING_UPDATED_AT = "2026-12-06"`：豆包 ASR `¥1.00/h`、百炼 ASR `¥0.86/h`、百炼 `qwen-plus` `入 ¥0.0008 / 出 ¥0.002`、百炼 `text-embedding-v3/v4` `¥0.0007/千tok`，未命中回退通用价并标 `generic`，Mock 恒 `¥0.00` 且仅作用于新记录）；在 `backend/app/domain/realtime/service.py` 落地 `OD-020` 双路独立 ASR 分路记账（每启用 1 路独立 ASR 会话写入 1 条记录，经既有注入回调零跨域导入）；新增 `backend/tests/test_wave14_usage_insights.py` 5 项核心单测与 API 测试。 |
| `M14-FE-001` | Frontend | 扩展 `frontend/src/types/contract.ts` 与 `frontend/src/services/apiClient.ts`（`getUsageByProvider` / `getUsageDaily`）；新增 `frontend/src/components/usage/{usageFormatters.ts,DailyUsageTrendCard.tsx,ProviderCostBreakdownCard.tsx}` 并升级 `frontend/src/pages/UsageOverviewPage.tsx` 1:1 对齐 Figma Screen L / M（纯 Tailwind 内联柱图零新增重型图表库、7/30 日与本月切换、预估费用/ASR/LLM/向量指标切换、空日零值基线、交互式单日明细条、服务商真实拆分表与历史切商留痕、三类单价来源徽标、表尾更新日期披露、`OD-020`/`OD-022` 透明说明、诚实空态与接口失败重试、生产态 fail-closed 隐藏 DEV Mock 开关，100% 保留全部既有 `data-testid`）；新增 `frontend/tests/wave14UsageInsights.test.tsx` 3 项专项单测。 |
| `M14-QA-001` | QA | 新增跨进程 E2E 冒烟 `e2e/test_wave14_usage_insights_smoke.py`（验证真实后端子进程 401/422、真实 WS 双路会话记 2 条 ASR、UTC+8 跨零点分桶、空日补零、Mock 隔离、`by-provider` 排序与来源徽标、`summary` 兼容性及删除会议级联清除）；在 `scripts/smoke_frozen_backend.py` 增加 Check #8 验证 PyInstaller 冻结态新接口；完成全部 7 项自动化质量门禁与冻结打包真冒烟。 |

---

## 2. 边界与零越界核验

- **零 Schema 迁移**：`SCHEMA_VERSION = 6` 未变更，仅新增幂等索引 `idx_usage_records_created_at`，旧库无损热升级；
- **零遥测与零外网调用**：所有聚合与单价估算均在本地 SQLite 与本地常量表中完成；
- **Forbidden Modules 零越界**：未触碰 `docs/00-ssot/**`、`frontend/electron/**`、`backend/app/providers/**`、知识库/解释/声纹领域实现与未追踪外部目录 `design-system/`；
- **架构边界零违规**：`NO_CROSS_DOMAIN_IMPORT` / `NO_API_DIRECT_SQLITE` / `NO_RENDERER_NODE_IMPORT` 等 5 项静态规则全部 0 违规。

---

## 3. 质量门禁与真实运行结果

| 检查项 | 精确命令 | 真实结果 |
|---|---|---|
| 静态架构门禁 | `python tools/check-architecture.py` | **PASSED**：5/5 规则（`NO_RENDERER_NODE_IMPORT` 67 文件），0 skipped，0 违规 |
| 门禁正反例单测 | `python -m unittest discover -s tools -p "test_*.py" -v` | **PASSED**：10/10 OK（`1.140s`） |
| 后端单元测试与 API 契约 | `backend\.venv\Scripts\python.exe -m pytest backend\tests -q` | **PASSED**：**274 passed, 0 skipped**（含新增 `test_wave14_usage_insights.py` 5 项，`41.30s`） |
| 跨进程 E2E 冒烟 | `backend\.venv\Scripts\python.exe -m pytest e2e -q` | **PASSED**：**27 passed, 0 skipped**（含新增 `test_wave14_usage_insights_smoke.py` 1 项，`53.80s`） |
| 前端类型检查 | `npm --prefix frontend run typecheck` | **PASSED**：`tsconfig.json` + `tsconfig.electron.json` 0 error |
| 前端单元测试 | `npm --prefix frontend test` | **PASSED**：**43 files / 191 passed, 0 skipped**（含新增 `wave14UsageInsights.test.tsx` 4 项，覆盖 30 日不溢出与 `qwen` 别名） |
| 前端生产构建 | `npm --prefix frontend run build` | **PASSED**：Vite `1773 modules`（`8.29s`）+ Electron `tsc` 0 error |
| PyInstaller 冻结后端真冒烟 | `PyInstaller --clean --noconfirm meeting_copilot_backend.spec` + `python scripts\smoke_frozen_backend.py backend\dist\meeting-copilot-backend\meeting-copilot-backend.exe` | **PASSED**：**11/11 PASS**（含 Check #8 `/api/v1/usage/by-provider` & `/api/v1/usage/daily` 真冒烟） |

---

## 4. Anti-Fake 边界声明（Mock / Local vs Real）

- **已真实执行的验证**：
  - 真实 SQLite 数据库索引、UTC+8 跨零点分桶、空日补零、Mock 隔离与级联删除验证；
  - 真实后端独立子进程（源态 + PyInstaller 冻结 `.exe` 态）HTTP 鉴权、422 校验、WebSocket 双路会话记账与 JSON 响应契约验证；
  - 前端 43 个 Vitest 套件（190 用例）与 Vite/Electron 生产构建验证。
- **未在自动化测试中执行的部分（如实标注为“未执行”）**：
  - **云厂商真实控制台账单逐笔对账**：未调用火山引擎 / 阿里云百炼真实线上计费接口，也未对真实线上月度账单进行逐笔核对；费用均按 2026-12-06 参考单价表在本地估算，UI 已显著提示“最终以各云厂商控制台账单为准”。
  - **Windows 桌面 Electron 窗口实机人工视觉巡检**：建议人工 CTO 在批准合并 `develop` 前或发布 `v1.8.0` 前通过 `start-desktop.bat` 实机抽查「用量与费用统计」页浅色/暗黑模式及窗口缩放表现。

---

## 5. 变更提示与回滚方案

- **发布说明提示（`OD-020`）**：升级后新产生的实时双路会议 ASR 估算金额较旧版单路估算约翻倍（如实反映 Loopback + 麦克风两路独立会话），历史已落库记录不回算，建议在 `v1.8.0` Release Notes 中主动向用户说明。
- **回滚方案**：本波新增 2 个只读接口、1 个幂等索引与前端组件，不修改 `SCHEMA_VERSION` 及任何历史数据结构；如需回退，直接回滚分支或 `git revert` 对应提交即可无损退回 `v1.7.0`。
