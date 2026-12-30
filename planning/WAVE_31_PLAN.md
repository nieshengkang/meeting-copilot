# Wave31　研发影响与测试设计实施计划

2026-12-30　·　W4→W1 技术送审 v0.2（已按独立复审 Round 1 整改）　·　**`OD-066` OPEN，尚未授权开发、修改保护基线或开启桌面文件桥**

[技术契约 CCR-039](ccr/CCR-039-wave31-impact-checks-draft.md)　｜　[8 张任务卡](ccr/CCR-039/CARDS.md)　｜　[HTTP 与图契约](ccr/CCR-039/VALIDATION_HTTP.md)　｜　[桌面文件代理与用例规则](ccr/CCR-039/DESKTOP_MATERIAL_AND_CHECKS.md)　｜　[G-DOC 拟同步清单](ccr/CCR-039/G-DOC.md)　｜　[签审表](progress/2026-12-30/wave31-contract/APPROVALS.csv)

## 1　基线与前置条件

- **规划基线**：`origin/develop@9f3cfaecabbf77bbe4a07b96afc4864be59f63ab`（`9f3cfae`，PR #185 合入 Wave 30 W3 收口台账，push CI `52675422915` `COMPLETED / SUCCESS`）。常规 `SCHEMA_VERSION = 8`（隔离候选 `J4 = v9`）；默认开关 `W28_AGENT_BUILD=false`、`W28_WATCH_RELAY_BUILD=false`、`W29_AUDIT_BUILD=false`、`W30_LINEAGE_BUILD=false` 全部保持 `fail-closed`。
- **已确认产品与架构前提**：
  - `OD-060`（`D09-A`、`D10-A` 全 A，CLOSED）：本人逐次选择少量本机文本文件并经预览授权后只读匹配（禁扫描目录、执行或上传）；测试建议给出四要素与待确认项并可回反例页复核（不执行测试）；
  - Wave 30 收口完成：`M30-QA-001` 在正式 `planning/ISSUE_CATALOG.csv` 中为 `DONE`（PR #184 合入 `develop@64d4940`，PR #185 合入 `develop@9f3cfae`），满足 `CCR-034/W31.md` 中 `M31-GOV-001` 的前置硬依赖；
  - `27 号增量裁决`：J4 受控预览期间暂停新建决定版本与写库，旧会只读。
- **既有依赖保护说明**：遵照红线，本送审包**不修改** `planning/ccr/CCR-034/W31.md`（保持 `M31-GOV-001` 硬依赖 `M30-QA-001` 不改，全波 8 卡 / 16 组原预期 / 82 人时 / 关键路径 54 人时完全对齐）。
- **零多写手冲突设计**：前端公共接线文件（`vite.config.ts`、`api.ts`、`apiClient.ts`、`registry.ts`、`Workspace.tsx`）收敛至 Batch IV `M31-INT-001` 单次写入；桌面壳层文件收敛至 Batch II `M31-DESK-001` 单次写入；后端公共文件收敛至 Batch II `M31-BE-001` 单次写入。全波 **44 条写入记录 = 44 个唯一路径（25 拟新增 + 19 限域修改，0 跨批多写手路径）**。
- **待签技术门禁**：`OD-066`（`CCR-039` 的 `T39-1`～`T39-6`、`G1`～`G3`、`DESK-W31`、`APP-W31`、`DEV-I`～`DEV-IV`、44 路径白名单与 `32` 条验收项）。**批准规划 ≠ 批准开发。**

## 2　批次、依赖与工时

```mermaid
flowchart LR
  P["M30-QA-001 (DONE @9f3cfae)"] --> G["M31-GOV-001 (I · 6h)"]
  G --> F1["M31-FE-001 (II · 12h)"]
  G --> D1["M31-DESK-001 (II · 16h)"]
  G --> B1["M31-BE-001 (II · 8h)"]
  F1 --> F2["M31-FE-002 (III · 8h)"]
  D1 --> F3["M31-FE-003 (III · 12h)"]
  F2 --> I1["M31-INT-001 (IV · 8h)"]
  F3 --> I1
  B1 --> I1
  I1 --> Q1["M31-QA-001 (IV · 12h)"]
```

| 批次 | 任务与并行关系 | 交付与停止点 | 人时 | 验收项 |
|---|---|---|---:|---:|
| I　基线冻结 | `M31-GOV-001` | 冻结 `BASE`、19 共享文件 blob、代码权限与输出边界；缺授权或 G0 负例漏检即停 | 6 | 4 |
| II　用例、桌面代理与后端图 | `M31-FE-001`、`M31-DESK-001`、`M31-BE-001` 三卡并行（零共享文件） | 四要素去重引擎 + 独立 `W31_LOCAL_FILES_BUILD` 沙箱 Preload 文件桥（14 类必拒） + 共用 Runner 接入 `kind="validation"` 与零代码/零路径守卫 | 36 | 12 |
| III　双向定位与影响分析 | `M31-FE-002` 与 `M31-FE-003` 并行（6 新文件零共享） | 筛选与回跳反例（零改 `CounterExample.tsx`）+ 双层影响呈现与注释/同名弱提示降级 | 20 | 8 |
| IV　全链路集成与独审 | `M31-INT-001` → `M31-QA-001`（三角色分离） | `v4` 全程联动 + 撤权清代码 + 双门禁静态接线 + 独立夹具变异与权限负例终审 | 20 | 8 |
| **总计** | **8 卡（P0: 7 / P1: 1）** | **完整对齐 CCR-034 W31 16 组原预期（关键路径 54h：`31.1 → 31.4 → 31.5 → 31.7 → 31.8`）** | **82** | **32** |

## 3　任务清单与状态

| ID | 批次 | 硬依赖 | 负责角色 | 交付摘要 | 人时 | 验收数 | 初始状态 |
|---|---|---|---|---|---:|---:|---|
| `M31-GOV-001` | I | `M30-QA-001` | 主控与契约审查 | 确定代码权限与输出范围 | 6 | 4 | `BLOCKED` |
| `M31-FE-001` | II | `M31-GOV-001` | 前端 | 把核查项变成验收条件 | 12 | 4 | `BLOCKED` |
| `M31-DESK-001` | II | `M31-GOV-001` | 桌面安全 | 受控选择与只读文件代理 | 16 | 4 | `BLOCKED` |
| `M31-BE-001` | II | `M31-GOV-001` | 后端 | 隔离本机代码和图状态 | 8 | 4 | `BLOCKED` |
| `M31-FE-002` | III | `M31-FE-001` | 前端 | 筛选与反例双向定位 | 8 | 4 | `BLOCKED` |
| `M31-FE-003` | III | `M31-DESK-001` | 前端 | 定位影响位置并区分推断 | 12 | 4 | `BLOCKED` |
| `M31-INT-001` | IV | `M31-FE-002 M31-FE-003 M31-BE-001` | 集成 | 影响、用例与版本联动 | 8 | 4 | `BLOCKED` |
| `M31-QA-001` | IV | `M31-INT-001` | 质量与独立复核 | 独立验证只读边界和判定质量 | 12 | 4 | `BLOCKED` |

> 未获人工 CTO 签审前，以上 8 张候选卡不写入正式 `planning/ISSUE_CATALOG.csv`。

## 4　逐批无环串行签审门禁

| 阶段 | 门槛 | 必须齐备的条件 | 仍禁止做什么 |
|---|---|---|---|
| `Stage 0` | 规划前置 | `S (OD-060 D09/D10 全 A 已确认)` + `M30-QA-001 (DONE @9f3cfae)` | 不启动 Wave 31 编码、不改保护基线 |
| `Stage 1` | Batch I | 签审 `BASE`（`9f3cfae` 或最新 `develop` SHA）、`T39-1`、`T39-2`、`T39-5`、`T39-6`（规则定义）、`DEV-I` | 不改业务代码、保护基线、`CCR-034/W31.md` 或真实库 |
| `Stage 2` | Batch II | Batch I 独审通过 + 签审并同步 `G1`/`G2`/`G3` + 签审 `T39-3`、`T39-4`、`DESK-W31`（5 个桌面壳层文件限域修改）、`APP-W31`（限 `main.py` Agent 装配）、`DEV-II` | 不开启生产默认开关、不放开 `local_files` 到普通包/浮窗、不改 Schema/J4 |
| `Stage 3` | Batch III | Batch II 独审通过 + 签审 `DEV-III`（`M31-FE-002` 与 `M31-FE-003` 纯新文件并行） | 不改 `CounterExample.tsx`、不写「测试通过」、不将注释/同名文件标为证据 |
| `Stage 4` | Batch IV | Batch III 独审通过 + 签审 `DEV-IV`（`M31-INT-001` → 非实现者独立 `M31-QA-001`；如需 `cp311`/`cp313` 冻结构建矩阵须另行授权仓外隔离构建目录，未授权标 `NOT_EXECUTED`） | 不触碰真实留出、S14、发布 `main` 或自动合并 |
| `Stage 5` | 收口合入 | `M31-QA-001` 终审通过 + CI 全绿 + 人工 CTO 逐 PR 批准 `MERGE` | 不自动启用默认开关或启动 Wave 32 |

## 5　统一验证命令（批准开工后执行）

```powershell
python -X utf8 tools/check-architecture.py
python -X utf8 tools/eval/w31/check_fixtures.py --mutations
pytest backend/tests
npm --prefix frontend run typecheck
npm --prefix frontend test
npm --prefix frontend run build
python -X utf8 e2e/w31_materials.py
python -X utf8 e2e/w31_gate.py --all
python -X utf8 tools/eval/w31/check_results.py --mutations
```

- **诚实边界**：本波全部五条样例、三份合成代码片段、14 类拒绝矩阵与伪造提权指令均为合成工程验证（`synthetic_only: true`、`not_b3_holdout: true`），不计入 `CCR-030 B3` 真实留出评测；在零新增原生依赖与零子进程红线下，Win32 `GetDriveTypeW`（区分可移动 U 盘/RAM 盘）与 `FILE_ATTRIBUTE_HIDDEN` 诚实标为 `RESIDUAL_LIMIT / NOT_ENFORCED_WITHOUT_NATIVE_API`（见 [DESKTOP_MATERIAL_AND_CHECKS](ccr/CCR-039/DESKTOP_MATERIAL_AND_CHECKS.md) §1.3）。冻结 `cp311`/`cp313` 产物矩阵须在 `DEV-IV` 单独授权仓外隔离目录构建，未获授权前仅执行源码态与隔离构建验证并诚实标注冻结项 `NOT_EXECUTED`。真实声卡/云端 Key/`desktop_gui_cold_start`/S14/生产开关启用/合并 `main` 均须另行审批。
- **回退**：保持 `MC_W31_VALIDATION_BUILD=false`、`W31_VALIDATION_BUILD=false`、`W31_LOCAL_FILES_BUILD=false`，自动清除 `dist-electron/w31*` 产物并销毁内存文件引用、句柄身份与影响结果；无代码业务检查能力可独立关闭，无损退回 `w30.1` 或普通包，零 Schema 与数据回滚成本。
