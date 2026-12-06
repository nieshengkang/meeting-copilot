# Wave 14 研发计划（用量洞察：服务商费用拆分 + 按日趋势）

- **状态**：`REVIEW`（2026-12-06 `M14-BE-001 / BE-002 / FE-001 / QA-001` 全部实现并通过全量本地门禁与 PyInstaller 11/11 冻结真冒烟，验收报告已归档至 [ACCEPTANCE_REPORT.md](progress/2026-12-06/wave-14-usage-insights/ACCEPTANCE_REPORT.md)；停在 `feat/wave-14-usage-insights` 等待人工 CTO 独立审批合并 `develop`）
- **基线版本**：`v1.7.0`（`develop` / `main` = `8b6072b`，`DONE 48`，`OD-001 ~ OD-023` 全部关闭）
- **视觉母本（Figma）**：
  - [Screen L · Wave 14 用量洞察主视图（Light · 1440×900）](https://www.figma.com/design/84iYANWc1KyiFAMAo1ToSP?node-id=57-88)
  - [Screen M · Wave 14 多态与暗黑合集（Dark · 30日 · 空态 · Mock 隔离）](https://www.figma.com/design/84iYANWc1KyiFAMAo1ToSP?node-id=59-117)
  - 复用组件（`🧩 Components` 页）：`PricingBasisPill`（`56:96`）、`RangeSegmentItem`（`56:101`）、`UsageKpiCard`（`56:102`）
- **需求来源**：`OD-015` 延后项（近 N 日趋势图、按服务商拆分费用）；CTO 2026-12-06 指令与 [17 号增量裁决](../docs/01-prd/17-Wave14-用量洞察服务商费用拆分与按日趋势增量裁决-v1.0.md)
- **契约变更**：[CCR-006](ccr/CCR-006-usage-provider-breakdown-and-daily-trend.md)（`APPROVED`，已同步 [Contract 05](../docs/04-api/05-Summary-History-Glossary-Usage-Contract-v0.1.md)）
- **已批准裁决**：`OD-018 ~ OD-023` 全部 **CLOSED**（见 [OPEN_DECISIONS.md](OPEN_DECISIONS.md)）

> 说明：仓库内此前**不存在**服务商费用拆分 CCR，本次新起草为 `CCR-006`。

---

## 1. 本波做什么 / 明确不做什么

### In Scope（待裁决确认）
1. **用量聚合接口**：新增 `GET /api/v1/usage/by-provider` 与 `GET /api/v1/usage/daily`，基于已有 `usage_records` 纯聚合，零 Schema 迁移。
2. **计费口径修正**：按服务商参考单价表估算（`OD-019`）；双路 ASR 分路记账（`OD-020`）。
3. **用量页升级**：用真实分组数据替换 Wave 13 的“服务商费用表”（修正「本月累计」实为全量、服务商取自当前设置的失真，`OD-023`）；新增近 7 / 30 日趋势图与时间窗切换。
4. **Anti-Fake 守护**：无数据显示空态而非假柱；Mock 用量单独标注且计费恒为 `¥0`；所有费用标注“本地参考估算，以云厂商账单为准”。

### Out of Scope
- 不对接任何云厂商账单 / 余额 API，不上报遥测；
- 不做预算告警、费用上限拦截、导出 CSV（如需要另立需求）；
- 不回算历史记录费用；不新增 SQLite 列、不升 `SCHEMA_VERSION`；
- 不引入新的前端图表依赖（趋势图用内联 SVG / Tailwind 实现，控制安装包体积）；
- 不修改实时会议、解释、知识库等业务行为（ASR 分路记账仅改用量写入条数）。

## 2. 任务切片（垂直专题分支 `feat/wave-14-usage-insights`）

| Issue | Owner | 优先级 | Allowed Modules | 依赖 | 交付内容 |
|---|---|---|---|---|---|
| `M14-BE-001` | Backend | P0 | `backend/app/storage/v1enh_repo.py`、`backend/app/storage/database.py`（仅附加索引）、`backend/app/domain/v1enh/**`、`backend/app/api/{routes_v1enh,schemas}.py`、`backend/tests/**` | CCR-006 批准 | 两个聚合接口、时区分桶、空日补零、Mock 隔离、`created_at` 索引 |
| `M14-BE-002` | Backend | P0 | `backend/app/domain/v1enh/usage.py`、`backend/app/domain/realtime/service.py`（仅用量写入段）、`backend/tests/**` | `OD-019`、`OD-020` | 服务商参考单价表（附来源与更新日期）+ 双路 ASR 分路记账 |
| `M14-FE-001` | Frontend | P0 | `frontend/src/pages/UsageOverviewPage.tsx`、`frontend/src/components/usage/**`（新建）、`frontend/src/services/apiClient.ts`、`frontend/src/types/contract.ts`、`frontend/tests/**` | `M14-BE-001` 契约 | 真实服务商拆分表、7/30 日趋势图、时间窗切换、空态/错误态/Mock 标注；100% 保留既有 `data-testid` |
| `M14-QA-001` | QA | P0 | `e2e/**`、`tools/**`（如需）、`planning/progress/<date>/wave-14-usage-insights/**` | 以上全部 | 契约/E2E 跨进程冒烟、时区边界用例、全量门禁与 PyInstaller 冻结冒烟、验收报告 |

**Forbidden Modules（全部任务）**：`docs/00-ssot/**`、`docs/01-prd/**`、`AGENTS.md`（裁决落档由主控在批准后执行）、`frontend/electron/**`、`backend/app/providers/**`、知识库/解释/声纹领域代码、未跟踪 `design-system/` 目录。

## 3. 推进顺序

```text
CTO 裁决 OD-018~023 → 落档 17 号增量裁决 + 批准 CCR-006 → 同步 Contract 05
  → CTO 批准启动开发 → BE-001 → BE-002 → FE-001 → QA-001
  → 停在专题分支等待 CTO 批准合入 develop → （另行批准）发布 v1.8.0
```

## 4. 质量门禁（Definition of Done）
1. `python tools/check-architecture.py`（0 违规）与 `python -m unittest discover -s tools -p "test_*.py" -v` 全绿；
2. `npm --prefix frontend run typecheck && npm --prefix frontend test && npm --prefix frontend run build` 全绿；
3. `backend\.venv\Scripts\python.exe -m pytest backend\tests -q` 与 `... -m pytest e2e -q` 全绿（0 skip）；
4. 关键用例：`tz_offset_minutes=480` 跨 UTC 零点分桶正确、空日补零、`include_mock=false` 不含 Mock、Mock 费用恒 0、`/usage/summary` 响应快照不变；
5. 验收报告明确区分 Mock / Real 边界（真实云端计费未与厂商账单逐笔对账，如实标注“未执行”）。

## 5. 风险
- **参考单价时效**：云厂商调价会导致估算偏差 → 单价表标注更新日期，UI 明示“参考估算”；
- **删除会议会级联删除其用量**（`OD-022`）→ 趋势会随删除下降；
- **ASR 分路记账后费用数字上升**（约 ×2）→ 发布说明中需主动解释，避免用户误以为涨价。
