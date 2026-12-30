# Wave32　只读 MCP 协作与 Codex 交接实施计划

2026-12-30　·　W4→W1 技术送审 v0.2　·　**`OD-067` OPEN，尚未授权开发、修改保护基线或开启交接入口**

[技术契约 CCR-040](ccr/CCR-040-wave32-mcp-codex-handoff-draft.md)　｜　[7 张任务卡](ccr/CCR-040/CARDS.md)　｜　[HTTP 与许可契约](ccr/CCR-040/HANDOFF_HTTP.md)　｜　[最小草稿、复制守卫与 MCP 规则](ccr/CCR-040/HANDOFF_DRAFT_AND_MCP.md)　｜　[G-DOC 拟同步清单](ccr/CCR-040/G-DOC.md)　｜　[签审表](progress/2026-12-30/wave32-contract/APPROVALS.csv)

## 1　基线与前置条件

- **规划基线**：`origin/develop@3ffdbc33e1f10b3ea73f84446e9a13098a9fcf38`（`3ffdbc3`，PR #191 合入 Wave 31 W3 收口台账，CI run `52726029279` 5/5 适用项 `SUCCESS`）。常规 `SCHEMA_VERSION = 8`（隔离候选 `J4 = v9`）；默认开关 `W28_AGENT_BUILD=false`、`W28_WATCH_RELAY_BUILD=false`、`W29_AUDIT_BUILD=false`、`W30_LINEAGE_BUILD=false`、`W31_VALIDATION_BUILD=false`、`W31_LOCAL_FILES_BUILD=false`、`MCP_ACTION_ITEMS_BUILD_ENABLED=False` 全部保持 `fail-closed`。
- **已确认产品与架构前提**：
  - `OD-061`（`D11-A`、`D12-A` 全 A，CLOSED）：本人编辑、逐字预览、点击确认后仅由桌面执行一次手动复制；断网、MCP 未安装或未配置 Codex 不妨碍独立本地编辑；不增 MCP 工具，仅复用默认八工具与现有可选评审提示（`prepare_meeting`、`trace_requirement`），做本地只读兼容回归，复制流程独立；
  - Wave 31 收口完成：`M31-QA-001` 在正式 `planning/ISSUE_CATALOG.csv` 中为 `DONE`（PR #190 合入 `develop@fe59898`，PR #191 合入 `develop@3ffdbc3`），满足 `CCR-034/W32.md` 中 `M32-GOV-001` 的前置硬依赖；
  - `22 号 / 24 号 / 27 号增量裁决`：本地只读 MCP 默认保持 8 工具（`mode=ro` + `PRAGMA query_only=ON`），不暴露 `explanations` / `meeting_qas` / `utterance_voiceprints` / `app_settings` 原文 / 密钥 / 原始音频路径；J4 隔离候选维持互斥、零读写；
  - **零桌面壳层变更（无 `G3`）**：复用渲染层受控 `navigator.clipboard.writeText`（可注入 `ClipboardWriter` 替身），不新增 Electron IPC、不修改 `frontend/electron/*` 或 `frontend/desktop.build.mjs`。
- **既有依赖保护说明**：遵照红线，本送审包**不修改** `planning/ccr/CCR-034/W32.md`（保持 `M32-GOV-001` 硬依赖 `M31-QA-001` 不改，全波 7 卡 / 14 组原预期 / 69 人时 / 关键路径 49 人时完全对齐）。
- **零多写手冲突设计**：后端共享接线与守卫扩展收敛至 Batch II `M32-BE-001` 单次写入；MCP 兼容说明页 `McpGuide.tsx` 由 Batch II `M32-INT-001` 新增并冻结 Props 接口；前端构建开关、`api.ts`、`registry.ts`、`apiClient.ts`、`Workspace.tsx` 公共接线收敛至 Batch III `M32-FE-002` 单次写入（`HandoffPreview.tsx` 仅接收可选 `mcpGuide?: ReactNode` 插槽，不直接 `import McpGuide`，使 `P1` 排期变更时不造成未声明编译耦合）。全波 **36 条写入记录 = 36 个唯一路径（21 拟新增 + 15 限域修改，0 跨卡多写手路径）**。
- **待签技术门禁**：`OD-067`（`CCR-040` 的 `T40-1`～`T40-6`、`G1`～`G2`、`APP-W32`、`DEV-I`～`DEV-IV`、36 路径白名单与 `28` 条验收项）。**批准规划 ≠ 批准开发。**

## 2　批次、依赖与工时

```mermaid
flowchart LR
  P["M31-QA-001 (DONE @3ffdbc3)"] --> G["M32-GOV-001 (I · 5h)"]
  G --> F1["M32-FE-001 (II · 12h)"]
  G --> B1["M32-BE-001 (II · 10h)"]
  G --> I1["M32-INT-001 (II · 10h)"]
  F1 --> F2["M32-FE-002 (III · 12h)"]
  B1 --> F2
  F2 --> Q1["M32-QA-001 (IV · 12h)"]
  I1 --> Q1
  Q1 --> O1["M32-OPS-001 (IV · 8h)"]
```

| 批次 | 任务与并行关系 | 交付与停止点 | 人时 | 验收项 |
|---|---|---|---:|---:|
| I　基线与权限冻结 | `M32-GOV-001` | 冻结 `BASE`、15 共享文件 blob、交接字段范围、默认 8 工具与可选 2 提示边界；缺授权或 G0 负例漏检即停 | 5 | 4 |
| II　草稿引擎、许可图与 MCP 兼容 | `M32-FE-001`、`M32-BE-001`、`M32-INT-001` 三卡并行（零共享文件） | 最小四段纯文本草稿与 10 类哨兵净化 + 共用 Runner 接入 `kind="handoff"` 与内存一次性 `HandoffReceiptStore` + `McpGuide.tsx` 与默认/显式 MCP stdio 只读兼容回归 | 32 | 12 |
| III　编辑、预览与手动复制 | `M32-FE-002`（前置 `M32-FE-001` + `M32-BE-001` + Batch II 门禁） | 编辑态/预览态隔离、逐字冻结与 `copyGuard.ts` 单次复制守卫、双击防重与 6 类撤权、前端 `w32.1` 能力探测与受控页签接入（含可选挂载 `McpGuide`） | 12 | 4 |
| IV　独立跨波回归与开关回退演练 | `M32-QA-001` → `M32-OPS-001`（三角色分离） | 17 场景 × 3 档分辨率 51 项复验 + 独立夹具/结果变异门禁 + 默认包与候选包逐开关关闭回退演练 | 20 | 8 |
| **总计** | **7 卡（P0: 6 / P1: 1）** | **完整对齐 CCR-034 W32 14 组原预期（关键路径 49h：`32.1 → 32.2 → 32.4 → 32.6 → 32.7`）** | **69** | **28** |

## 3　任务清单与状态

| ID | 批次 | 硬依赖 | 负责角色 | 交付摘要 | 人时 | 验收数 | 初始状态 |
|---|---|---|---|---|---:|---:|---|
| `M32-GOV-001` | I | `M31-QA-001` | 主控与契约审查 | 冻结交接字段和 MCP 权限差异 | 5 | 4 | `BLOCKED` |
| `M32-FE-001` | II | `M32-GOV-001` | 前端 | 从可核对事实生成最小草稿 | 12 | 4 | `BLOCKED` |
| `M32-BE-001` | II | `M32-GOV-001` | 后端 | 人审前复读及一次性许可 | 10 | 4 | `BLOCKED` |
| `M32-INT-001` | II | `M32-GOV-001` | 集成 | 现有只读 MCP 配置与兼容演练 | 10 | 4 | `BLOCKED` |
| `M32-FE-002` | III | `M32-FE-001 M32-BE-001` | 前端 | 编辑、逐字预览和手动复制 | 12 | 4 | `BLOCKED` |
| `M32-QA-001` | IV | `M32-FE-002 M32-INT-001` | 质量与独立复核 | 独立隐私与跨波回归 | 12 | 4 | `BLOCKED` |
| `M32-OPS-001` | IV | `M32-QA-001` | 构建与交付 | 默认包与候选包回退演练 | 8 | 4 | `BLOCKED` |

> 未获人工 CTO 签审前，以上 7 张候选卡不写入正式 `planning/ISSUE_CATALOG.csv`。

## 4　逐批无环串行签审门禁

| 阶段 | 门槛 | 必须齐备的条件 | 仍禁止做什么 |
|---|---|---|---|
| `Stage 0` | 规划前置 | `S (OD-061 D11/D12 全 A 已确认)` + `M31-QA-001 (DONE @3ffdbc3)` | 不启动 Wave 32 编码、不改保护基线 |
| `Stage 1` | Batch I | 签审 `BASE`（`3ffdbc3` 或最新 `develop` SHA）、`T40-1`、`T40-3`、`T40-5`、`T40-6`、`DEV-I` | 不改业务代码、保护基线、`CCR-034/W32.md` 或真实库 |
| `Stage 2` | Batch II | Batch I 独审通过 + 签审并同步 `G1`/`G2` + 签审 `T40-2`、`T40-4`、`APP-W32`（限 `main.py` Agent 装配）、`DEV-II` | 不开启生产默认开关、不扩 MCP 工具、不接收交接正文进后端、不改 Schema/J4 |
| `Stage 3` | Batch III | Batch II 独审通过 + 签审 `DEV-III`（`M32-FE-002`；当 Batch II 交付 `McpGuide.tsx` 时由 `Workspace.tsx` 注入 `<HandoffPreview mcpGuide={...} />`，若 CTO 暂缓 `P1` `M32-INT-001` 则省略静态导入仅保留可选插槽并保留未验记录） | 不自动发送给 Codex、不自动启动 MCP、不持久化草稿或许可 |
| `Stage 4` | Batch IV | Batch III 独审通过 + 签审 `DEV-IV`（`M32-QA-001` → `M32-OPS-001` 非实现者独立验收；如需 `cp311`/`cp313` 冻结构建矩阵须另行授权 `FROZEN-W32` 仓外隔离目录，未授权标 `NOT_EXECUTED`） | 不触碰真实留出、S14、真机实云、发布 `main` 或自动合并 |
| `Stage 5` | 收口合入 | `M32-QA-001` 与 `M32-OPS-001` 终审通过 + CI 全绿 + 人工 CTO 逐 PR 批准 `MERGE` | 不自动启用默认开关或发布新版 |

## 5　统一验证命令（批准开工后执行）

```powershell
python -X utf8 tools/check-architecture.py
python -X utf8 tools/eval/w32/check_fixtures.py --mutations
pytest backend/tests
npm --prefix frontend run typecheck
npm --prefix frontend test
npm --prefix frontend run build
python -X utf8 e2e/w32_mcp_compat.py
python -X utf8 e2e/w32_gate.py --all
python -X utf8 tools/eval/w32/check_results.py --mutations
python -X utf8 scripts/acceptance/w32_agent_smoke.py
```

- **诚实边界**：本波全部 17 场景三档分辨率（51 项界面记录）、黄金文本、哨兵注入、剪贴板替身、stdio 客户端回环及回退演练均为合成工程验证（`synthetic_only: true`、`not_b3_holdout: true`），不计入 `CCR-030 B3` 真实留出评测；冻结 `cp311`/`cp313` 产物矩阵须在 `DEV-IV` 单独授权 `FROZEN-W32` 仓外隔离目录构建，未获授权前诚实标注 `NOT_EXECUTED`。真实资料、真实声卡/云 Key、登录态外部 Codex/Claude 客户端实测、S14、默认开关开启与合并 `main` 均须另行逐项审批。
- **回退**：保持 `MC_W32_HANDOFF_BUILD=false` 与 `W32_HANDOFF_BUILD=false`，销毁内存草稿、预览态与进程内 `HandoffReceiptStore` 许可，既有 8 工具与可选 2 提示保持原范围，无损退回 `w31.1` 或普通包，零 Schema 与数据回滚成本。*提示：用户已手动复制到系统剪贴板的文字无法可靠撤回，界面须事先告知。*
