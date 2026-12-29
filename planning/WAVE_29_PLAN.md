# Wave29　三方核查与反例推演实施计划

2026-12-29　·　W4→W1 技术送审 v0.3　·　**`OD-063` OPEN，尚未授权开发或修改保护基线**

[技术契约 CCR-036](ccr/CCR-036-wave29-audit-counterexample-draft.md)　｜　[9 张任务卡](ccr/CCR-036/CARDS.md)　｜　[HTTP 契约](ccr/CCR-036/AUDIT_HTTP.md)　｜　[规则 DSL](ccr/CCR-036/RULES_DSL.md)　｜　[G-DOC 拟同步清单](ccr/CCR-036/G-DOC.md)　｜　[签审表](progress/2026-12-29/wave29-contract/APPROVALS.csv)

## 1　基线与前置条件

- **规划基线**：`origin/develop@dba30fe59cca2aa2c0028902cf806cc190b447aa`（`dba30fe`，含 PR #162～#167）。默认构建开关 `W28_AGENT_BUILD=false`、`W28_WATCH_RELAY_BUILD=false` 保持关闭，SQLite 常规 `SCHEMA_VERSION = 8`。
- **前置补强门槛（`Stage 0`）**：Wave 28 补强 PR（浮窗联动实际构建接线、真实 `ExplainService` 背压与 24 组 DOM 矩阵及评分器加固、双 ABI 重冻）合入 `develop` 后，`M29-GOV-001` 须刷新 `BASE` SHA 及受影响文件 blob（如 `frontend/vite.config.ts`）。
- **已确认产品方向**：`OD-058`（`D05`、`D06` 全 A）已关闭。
- **待签技术门禁**：`OD-063`（`CCR-036` 的 `T36-1`～`T36-6`、`G1`～`G2`、`DEV-I`～`DEV-IV`、文件白名单与 `36` 条验收项）。**批准规划 ≠ 批准开工。**

## 2　批次、依赖与工时

| 批次 | 任务与并行关系 | 交付与停止点 | 人时 | 验收项 |
|---|---|---|---:|---:|
| I　基线与夹具 | `29.1` → `29.2` | 锁定三角色基线、独立 126 格金标与变异检测脚本；缺授权或变异漏检即停 | 16 | 8 |
| II　隔离与图 | `29.3` 与 `29.5` 并行（前置 Batch I 整批独审通过） | 前端三角色选择器/摘要隔离/双门禁 + 后端 `audit` LangGraph、`w29.1` 能力位与 7 路由扩展（默认关） | 22 | 8 |
| III　核查与规则 | `29.4` → (`29.6` 与 `29.7` 并行) | 六维条款拆解、三栏核查 UI 与受限 AST 推演引擎（零脚本执行） | 44 | 12 |
| IV　推演与独审 | `29.8` → `29.9` | 交互推演滑杆/临时提纲 + 独立门禁验收、126 格逐格差分与回退演练 | 22 | 8 |
| **总计** | **9 卡（P0: 8 / P1: 1）** | **完整对齐 CCR-034 W29 18 组原预期** | **104** | **36** |

> 依赖最长路径：`29.1 → 29.2 → 29.3 → 29.4 → 29.7 → 29.8 → 29.9`。同一文件一次仅一个写入方；`frontend/src/agent/registry.ts` 按 `M29-FE-001 → M29-FE-003` 单写手串行交接（见 [FILES.csv](progress/2026-12-29/wave29-contract/FILES.csv)）。

## 3　任务清单与状态

| ID | 批次 | 硬依赖 | 负责角色 | 交付摘要 | 人时 | 验收数 | 初始状态 |
|---|---|---|---|---|---:|---:|---|
| `M29-GOV-001` | I | `M28-QA-002` + `Stage 0` | 主控与契约审查 | 明确版本角色与判断规则 | 6 | 4 | `BLOCKED` |
| `M29-QA-001` | I | `M29-GOV-001` | 质量与独立复核 | 冻结三方材料与 126 格反例对照 | 10 | 4 | `BLOCKED` |
| `M29-FE-001` | II | `M29-GOV-001 M29-QA-001` + `Stage 2` | 前端 | 材料选择、版本隔离与前端双门禁 | 10 | 4 | `BLOCKED` |
| `M29-BE-001` | II | `M29-GOV-001 M29-QA-001` + `Stage 2` | 后端 | 编排核查、人审分支与 7 路由扩展 | 12 | 4 | `BLOCKED` |
| `M29-FE-002` | III | `M29-QA-001 M29-FE-001` + `Stage 3` | 前端 | 条款拆分和证据归属 | 16 | 4 | `BLOCKED` |
| `M29-FE-003` | III | `M29-FE-002 M29-BE-001` + `Stage 3` | 前端 | 核对清单与原文定位 | 14 | 4 | `BLOCKED` |
| `M29-FE-004` | III | `M29-FE-002` + `Stage 3` | 前端 | 受限规则与差异判定 | 14 | 4 | `BLOCKED` |
| `M29-FE-005` | IV | `M29-FE-003 M29-FE-004` + `Stage 4` | 前端 | 交互推演与提纲 | 10 | 4 | `BLOCKED` |
| `M29-QA-002` | IV | `M29-FE-005` + `Stage 4` | 质量与独立复核 | 三方核查独立验收 | 12 | 4 | `BLOCKED` |

> 未获人工 CTO 签审前，以上 9 张候选卡不写入正式 `planning/ISSUE_CATALOG.csv`。

## 4　逐批无环串行签审门禁

| 阶段 | 门槛 | 必须齐备的条件 | 仍禁止做什么 |
|---|---|---|---|
| `Stage 0` | 规划前置 | `S (OD-058 已确认)` + Wave 28 补强 PR 合入 `develop` | 不启动 Wave 29 开发 |
| `Stage 1` | Batch I | 签审 `BASE`（最新 `develop` SHA）、`T36-1`、`T36-4`、`T36-5`、`T36-6`（规则定义）、`DEV-I` 与 I 批文件范围 | 不改业务代码、保护基线或读真实用户库 |
| `Stage 2` | Batch II | `Stage 1` Batch I 独审通过 + 完成 `G1/G2` 签审并同步保护基线 + 签审 `T36-2`、`T36-3`、`DEV-II` | 不开启生产开关、不接入模型、不修改 Schema |
| `Stage 3` | Batch III | `Stage 2` Batch II 独审通过 + 签审 `DEV-III`（基于 Stage 1 已签审的 `T36-4/5` 规则定义，专责授权业务实现） | 不引入 `eval`/外部脚本库、不写回 PRD |
| `Stage 4` | Batch IV | `Stage 3` Batch III 独审通过 + 签审 `DEV-IV`（`M29-QA-002` 须非实现者独审） | 不触碰真实留出、S14、发布 `main` 或自动合并 |

## 5　统一验证命令（批准开工后执行）

```powershell
python -X utf8 tools/check-architecture.py
python -X utf8 tools/eval/w29/check_fixtures.py --root e2e/fixtures/w29 --mutations
pytest backend/tests
npm --prefix frontend run typecheck
npm --prefix frontend test
npm --prefix frontend run build
python -X utf8 e2e/w29_gate.py --all
```

- **诚实边界**：本波合成 126 格、夹具原话与 UI 暗色状态审计均属于工程验证，不计入 `CCR-030 B3` / `B3_HOLDOUT_PLAN.md` 真实留出质量评测指标。真实资料、人员权限、S14、生产开关与发布须另行审批。
- **回退**：关闭 `W29_AUDIT_BUILD`、清退内存任务与草稿，即可无损回到既有单基准评审，零 Schema 与数据影响。
