# Wave30　跨会决策与业务复习实施计划

2026-12-30　·　W4→W1 技术送审 v0.2（已通过两轮独立对抗复审）　·　**`OD-065` OPEN，尚未授权开发或修改保护基线**

[技术契约 CCR-038](ccr/CCR-038-wave30-lineage-coach-draft.md)　｜　[7 张任务卡](ccr/CCR-038/CARDS.md)　｜　[HTTP 契约](ccr/CCR-038/LINEAGE_HTTP.md)　｜　[规则与练习](ccr/CCR-038/COACH_RULES.md)　｜　[G-DOC 拟同步清单](ccr/CCR-038/G-DOC.md)　｜　[签审表](progress/2026-12-30/wave30-contract/APPROVALS.csv)

## 1　基线与前置条件

- **规划基线**：`origin/develop@15ec411a2ea10ab25c27d9f47e66eed1cf6e2c15`（`15ec411`，PR #179 合入 Wave 29 & 29.5 W3 收口台账；代码树同 `96ee7e8` / `08a8c93`）。默认开关 `W28_AGENT_BUILD=false`、`W28_WATCH_RELAY_BUILD=false`、`W29_AUDIT_BUILD=false`、`w29_audit_enabled=False` 全部保持 `fail-closed`，SQLite 常规 `SCHEMA_VERSION = 8`。
- **已确认产品与架构前提**：
  - `OD-059`（`D07`、`D08` 全 A，CLOSED）：显式选会内存重建、先算全选区再筛主题、只做有出处临时练习不留长期画像；
  - `OD-064` Stage 5 `W30`（已批准，`15ec411`）：批准 Wave 30 规划复用 Wave 29.5 共用单锁 `AgentTaskRunner` 与 `AssembledAgentRegistry`；
  - `27 号增量裁决`：J4 受控预览期间暂停新建决定版本与写库，旧会只读。
- **既有依赖保护与收紧说明**：遵照人工 CTO 指示，本送审包**不修改** `planning/ccr/CCR-034/W30.md` 中 `M30-GOV-001` 的既有硬依赖（保持 `M29-QA-002`，现已 `DONE`）。另注：为确保标疑交集严格限定于已校验的显式选区，`M30-FE-003` 的硬依赖由原草案的 `M30-GOV-001` 收紧为 `M30-GOV-001 M30-FE-001`（无环，关键路径保持 `53h`）。
- **待签技术门禁**：`OD-065`（`CCR-038` 的 `T38-1`～`T38-6`、`G1`～`G2`、`APP-W30`、`DEV-I`～`DEV-IV`、37 条写入记录 / 36 个唯一拟写路径与 `28` 条验收项）。**批准规划 ≠ 批准开发。**

## 2　批次、依赖与工时

```mermaid
flowchart LR
  P["M29-QA-002 (DONE) + Stage 5 W30"] --> G["M30-GOV-001 (I · 5h)"]
  G --> F1["M30-FE-001 (II · 10h)"]
  G --> B1["M30-BE-001 (II · 10h)"]
  F1 --> F2["M30-FE-002 (III · 14h)"]
  F1 --> F3["M30-FE-003 (III · 10h)"]
  F2 --> F4["M30-FE-004 (IV · 12h)"]
  F3 --> F4
  B1 --> Q1["M30-QA-001 (IV · 12h)"]
  F4 --> Q1
```

| 批次 | 任务与并行关系 | 交付与停止点 | 人时 | 验收项 |
|---|---|---|---:|---:|
| I　基线冻结 | `M30-GOV-001` | 冻结 `BASE`、14 共享文件 blob、规则与签审边界；缺授权或 G0 负例漏检即停 | 5 | 4 |
| II　选区与图 | `M30-FE-001` 与 `M30-BE-001` 并行（零共享文件） | 显式 `1..8` 场选择器 + 双门禁 + 复用共用 Runner 接入 `kind="lineage"` 与 `SelectionDependencyTracker` | 20 | 8 |
| III　时间线与标疑 | `M30-FE-002` 与 `M30-FE-003` 并行（零共享文件） | 全选区先算后筛时间线（`6×2` 不变）+ 同名异对象隔离 + 只读标疑三方交集 | 24 | 8 |
| IV　练习与独审 | `M30-FE-004` → `M30-QA-001` | 受限模板有出处练习 + 三类反例只读 + 双门禁挂接 + 独立门禁与变异验收 | 24 | 8 |
| **总计** | **7 卡（P0: 5 / P1: 2）** | **完整对齐 CCR-034 W30 14 组原预期（关键路径 53h）** | **73** | **28** |

> 唯一跨批共享文件：`frontend/src/agent/registry.ts` 按 `M30-FE-001`（Batch II）→ `M30-FE-004`（Batch IV）单写手串行交接（见 [FILES.csv](progress/2026-12-30/wave30-contract/FILES.csv)）。

## 3　任务清单与状态

| ID | 批次 | 硬依赖 | 负责角色 | 交付摘要 | 人时 | 验收数 | 初始状态 |
|---|---|---|---|---|---:|---:|---|
| `M30-GOV-001` | I | `M29-QA-002` | 主控与契约审查 | 定议题身份、教练和记忆边界 | 5 | 4 | `BLOCKED` |
| `M30-FE-001` | II | `M30-GOV-001` | 前端 | 前序会选择和主题限定 | 10 | 4 | `BLOCKED` |
| `M30-BE-001` | II | `M30-GOV-001` | 后端 | 选区变动与任务失效（复用共用 Runner） | 10 | 4 | `BLOCKED` |
| `M30-FE-002` | III | `M30-FE-001` | 前端 | 同题关系与失效传播 | 14 | 4 | `BLOCKED` |
| `M30-FE-003` | III | `M30-GOV-001 M30-FE-001` | 前端 | 把标疑定位到可复习原句 | 10 | 4 | `BLOCKED` |
| `M30-FE-004` | IV | `M30-FE-002 M30-FE-003` | 前端 | 案例练习与依据反馈 | 12 | 4 | `BLOCKED` |
| `M30-QA-001` | IV | `M30-BE-001 M30-FE-004` | 质量与独立复核 | 独立跨会回归与泄漏检查 | 12 | 4 | `BLOCKED` |

> 未获人工 CTO 签审前，以上 7 张候选卡不写入正式 `planning/ISSUE_CATALOG.csv`。

## 4　逐批无环串行签审门禁

| 阶段 | 门槛 | 必须齐备的条件 | 仍禁止做什么 |
|---|---|---|---|
| `Stage 0` | 规划前置 | `S (OD-059 已确认)` + `W30-REUSE (Stage 5 W30 已批准 @15ec411)` | 不启动 Wave 30 编码 |
| `Stage 1` | Batch I | 签审 `BASE`（`15ec411` 或最新 `develop` SHA）、`T38-1`、`T38-4`、`T38-5`、`T38-6`（规则定义）、`DEV-I` | 不改业务代码、保护基线、`CCR-034/W30.md` 或真实库 |
| `Stage 2` | Batch II | Batch I 独审通过 + 签审并同步 `G1/G2` 保护基线 + 签审 `T38-2`、`T38-3`、`APP-W30`（限 `main.py` Agent 装配）、`DEV-II` | 不开启生产开关、不接入模型、不修改 Schema、不改 J4 |
| `Stage 3` | Batch III | Batch II 独审通过 + 签审 `DEV-III`（业务实现 `lineage.ts`、`Timeline.tsx`、`bookmarkAdapter.ts`、`StudySources.tsx`） | 不写入 `localStorage`、不扩查未选会、不补造中间会 |
| `Stage 4` | Batch IV | Batch III 独审通过 + 签审 `DEV-IV`（`M30-QA-001` 须非实现者独审；如需 `cp311`/`cp313` 冻结构建矩阵须显式授权隔离构建目录，未授权则如实标 `NOT_EXECUTED`） | 不触碰真实留出、S14、发布 `main` 或自动合并 |
| `Stage 5` | 收口合入 | `M30-QA-001` 终审通过 + CI 全绿 + 人工 CTO 逐 PR 批准 `MERGE` | 不自动启用默认开关或启动 Wave 31 |

## 5　统一验证命令（批准开工后执行）

```powershell
python -X utf8 tools/check-architecture.py
python -X utf8 tools/eval/w30/check_fixtures.py --mutations
pytest backend/tests
npm --prefix frontend run typecheck
npm --prefix frontend test
npm --prefix frontend run build
python -X utf8 e2e/w30_gate.py --all
python -X utf8 tools/eval/w30/check_results.py --mutations
```

- **诚实边界**：本波全部夹具、置换测试、脏标疑与三类练习反例均属合成工程验证（`synthetic_only: true`、`not_b3_holdout: true`），不计入 `CCR-030 B3` 真实留出评测；真实声卡/云端 Key/`desktop_gui_cold_start`/S14/生产开关启用/合并 `main` 均须另行审批。冻结 `cp311`/`cp313` 产物矩阵须在 `DEV-IV` 单独授权仓外隔离目录构建，未获授权前仅执行源码态验证并诚实标注冻结项 `NOT_EXECUTED`。
- **回退**：关闭 `MC_W30_LINEAGE_BUILD`，清退内存时间线、依赖索引与练习状态，即可无损退回 `w29.1`（或默认关闭普通包），零 Schema 与数据回滚成本。
