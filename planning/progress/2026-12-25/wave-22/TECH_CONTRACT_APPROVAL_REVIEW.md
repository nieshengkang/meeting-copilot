# Wave 22｜CTO 技术契约审批与保护基线文档同步核验报告

- **日期**：2026-12-25
- **分支 / 初始基线**：`chore/v1.13.3-release`（现行运行基线 `v1.13.3` / `SCHEMA_VERSION = 7` / 8 个本地只读 MCP 工具）
- **授权范围**：仅限技术契约审签（G1-01～G1-10、G2-01～G2-05）、正式保护基线文档同步（G1-DOC、G2-DOC）及共享规划台账维护；**未授权任何代码实施、数据库迁移、合并、生产启用或发布**。
- **状态结论**：`M22-GOV-001` 与 `M22-GOV-002` 进入 **`REVIEW`**；其余 8 张开发/QA/OPS 卡保持 **`BLOCKED`**；全部 `S1～S13`（含 `S10-A` / `S10-B`）均为 **`NOT_EXECUTED`**。

## 1. 六种状态严格区分

| 状态维度 | 当前状态 | 说明 |
|---|---|---|
| 文档完成 | **已完成（本次）** | CCR-024/025、正式保护基线与共享台账已按顺序落文并通过只读核验 |
| 技术契约批准 | **已批准（2026-12-25）** | 人工 CTO 批准 G1-01～G1-10（CCR-024）与 G2-01～G2-05（CCR-025），标为 `ARCHITECTURE APPROVED` |
| 代码实施 | **未开工** | 零 `backend/**`、`frontend/**`、`tools/**`、`scripts/**`、`e2e/**` 修改 |
| 测试通过 | **全部 `NOT_EXECUTED`** | S1～S13（含 S10-A、S10-B）未执行，未标任何 `PASS` |
| 生产启用 | **未授权（默认关闭）** | 未验收能力优先不入生产包；MCP 第 9 工具须三重准入与显式 `--enable-action-items` |
| 正式发布 | **未授权** | 当前本地生产基线仍为 `v1.13.3`（`Meeting-Copilot-Setup-1.13.3-x64.exe`） |

## 2. 分阶段交付与共享契约交接

1. **第一阶段 M22-GOV-001（CCR-024）**：
   - 将 [CCR-024](../../../ccr/CCR-024-structured-action-items-and-summary-templates-draft.md) 晋升为 `ARCHITECTURE APPROVED`（保留 `-draft.md` 历史文件名以维持冻结引用有效），并同步：
     - [03-database/README.md](../../../../docs/03-database/README.md)（Schema v8 完整 DDL、3 列 3 表 6 个显式索引、G1-02 有限例外 10 个触发器、单 `BEGIN IMMEDIATE` 事务幂等顺序、7 类外键生命周期）；
     - [05-Summary-History-Glossary-Usage-Contract-v0.1.md](../../../../docs/04-api/05-Summary-History-Glossary-Usage-Contract-v0.1.md)（四套模板、版本保护与旧写 422、§1.7 提取/一致性/导出、§2 区分 v7/v8、§3.1 纪要版本参数、§3.5 新错误码与 400/405/422 规则、§3.6 七个行动项 REST 接口）；
     - [01-Local-Core-Contract-v0.1.md](../../../../docs/04-api/01-Local-Core-Contract-v0.1.md)（零未批准新环境变量、CORS `expose_headers=["Content-Disposition"]`、访问日志剥离查询串、`METHOD_NOT_ALLOWED` 405、CCR-019 兼容重试边界、§3.8 原八工具对 v8 隔离守卫）；
     - [03-企业级UI设计规范-v1.2.md](../../../../docs/02-architecture/03-企业级UI设计规范-v1.2.md)（第 06 屏第 5 Tab/模板/告知/证据徽标/导出/短报/跨页定位、§6 自动纪要默认 `prd_review` 且不自动提取）；
     - [01-上线部署Runbook-v1.0.md](../../../../docs/09-deployment/01-上线部署Runbook-v1.0.md)（重修 §7 区分 v7 兼容期与 v8 WAL 一致性备份/禁旧版盲写/灾难恢复二次授权，§10 开关核对单）；
     - [07-testing/README.md](../../../../docs/07-testing/README.md)（§9 核心 S1～S13 含 S10-A）与 [08-engineering/README.md](../../../../docs/08-engineering/README.md)（§5 开关规则、§7 CCR-024 与 G1-02 有限例外）。
   - **GOV-001 → GOV-002 交接核验**：实测脚本确认 `schema_migrations.version=8` 最后登记、10 个触发器齐备、`meetings`/`action_items` 公开列名一致、Contract 01 §3.8 已锁定原八工具对 v8 表/列隔离且尚未写入 §3.8.1，输出 **`HANDOFF_OK`**。
2. **第二阶段 M22-GOV-002（CCR-025）**：
   - 将 [CCR-025](../../../ccr/CCR-025-mcp-readonly-action-items-draft.md) 晋升为 `ARCHITECTURE APPROVED`（保留 `-draft.md` 历史文件名），并同步：
     - [01-Local-Core-Contract-v0.1.md](../../../../docs/04-api/01-Local-Core-Contract-v0.1.md)（新增 §3.8.1 `list_action_items`、`--enable-action-items` 三重准入、实例级隔离与统一校验、严格 10 字段白名单、4,000 字符整条缩页分页与脱敏错误，§5 追加 GOV-002 行）；
     - [02-本地只读MCP-Server配置指南-v1.0.md](../../../../docs/09-deployment/02-本地只读MCP-Server配置指南-v1.0.md)（保留 §1～§6 为当前 `v1.13.3` 八工具可用指南，新增 §7 标注未来获准版本不可用于当前安装版、外部信任边界告知与禁用回退步骤）；
     - [07-testing/README.md](../../../../docs/07-testing/README.md)（补齐 S10-B 独立扩展验收行）与 [08-engineering/README.md](../../../../docs/08-engineering/README.md)（补充 `--enable-action-items` 与 CCR-025 索引）。

## 3. 追踪矩阵（产品裁决 → 技术契约 → 正式基线 → 验收标准）

| 产品裁决 | 技术审批项 | 正式契约与基线落点 | 验收标准 |
|---|---|---|---|
| 23 号 D-1（独立看板/v8/删会清除） | G1-01, G1-02 | `03-database §4 & §4.3`, `Contract 05 §1.2 & §2` | S1, S4, S5, S13 |
| 23 号 D-2（独立提取/失败隔离） | G1-03, G1-04 | `Contract 05 §1.7.1, §1.7.3, §3.6.2` | S2, S4, S11 |
| 23 号 D-3（四套固定模板） | G1-07 | `Contract 05 §1.1, §3.1`, `UI v1.2 §5 & §6` | S6, S12 |
| 23 号 D-4 B → 24 号 M-1～M-4 | G2-01～G2-05 | `Contract 01 §3.8 & §3.8.1`, `MCP 配置指南 §7` | S10-A, S10-B |
| 23 号 D-5（本机导出与短报） | G1-08, G1-09 | `Contract 01 §1`, `Contract 05 §1.7.4 & §3.6.5` | S5, S8, S12 |
| 23 号 D-6（主动触发/告知/计费） | G1-04, G1-06 | `Contract 05 §1.4 & §1.7.1`, `UI v1.2 §5` | S2, S9, S11 |
| 23 号 D-7（删除标记/全替换/空结果） | G1-03, G1-05 | `03-database §4.3.3`, `Contract 05 §1.7.2–1.7.3` | S2, S4, S5 |
| 23 号 D-8（原文定位 vs 承诺） | G1-05 | `Contract 05 §1.7.2`, `UI v1.2 §5` | S3, S12 |
| 23 号 D-9（单版本/旧无版本 422） | G1-07, G1-08 | `Contract 05 §1.1 & §3.1`, `Runbook §7.2` | S4, S6, S8, S13 |
| 23 号 D-10（五项 OPEN/OPS 独立） | G1-10 | `Runbook §7.2 & §10`, `WAVE_22_PLAN §2.2`, `OPEN_DECISIONS` | S7, S13 |

## 4. 只读自检与独立复审结果

### 4.1 10 项只读核验（修订后重跑结果）

| 检查项 | 命令 / 方法 | 结果 |
|---|---|---|
| 1. Git 初始与最终状态对比 | `git status --short --branch` | 通过；仅变更 16 个授权文档/台账文件，零 `backend/**`、`frontend/**`、`tools/**`、`scripts/**`、`e2e/**`、`.github/**`、`AGENTS.md`、`docs/00-ssot/**`、`docs/01-prd/**` 新增改动 |
| 2. 差异空白检查 | `git --no-optional-locks diff --check` | `exit 0`（无尾随空白与冲突标记；仅 `UI v1.2` 有既有 LF/CRLF 提示） |
| 3. 本地链接与锚点 | Python 只读脚本（GitHub slug 规则含下划线） | 新增/修改文档 0 失效文件、0 失效锚点；`docs/07-testing/README.md:98-99` 2 条历史既有少一层 `../` 链接单独登记，非本次引入 |
| 4. Markdown 表格与 JSON/JSONL | Python 只读脚本（含 CCR-025 内层 JSON 解析） | 本次新增/修改表格 0 错误（`Contract 01:310` 1 处既有反引号内竖线提示）；27 个 JSON/JSONL 块（跳过 4 处既有 `...` 示例）0 语法错误 |
| 5. CSV 列数与计数 | `planning/ISSUE_CATALOG.csv` vs `WORK_STATE.md` | 119 行 × 10 列、0 重复 ID；`DONE 108 / READY 0 / BACKLOG 0 / SUPERSEDED 1 / PLANNING_REVIEW 0 / REVIEW 2 / IN_PROGRESS 0 / BLOCKED 8` 完全一致 |
| 6. 依赖图无环与顺序 | 拓扑排序 + 边集合比对 | 10 节点、DAG 无环、全部依赖边与授权完全一致 |
| 7. 产品/契约/基线/AC 一致性 | 交叉校验 | S1～S13（含 S10-A/S10-B）与首轮 23 项问题零缺失；Schema v8 DDL 与 `03-database` 一致并在内存 SQLite 验证通过 |
| 8. 旧八工具与十字段白名单 | AST 解析 `server.py` / `tools.py` | 8 工具集合完全一致；10 字段白名单在 CCR-025、Contract 01 §3.8.1、MCP 配置指南 §7 完全一致 |
| 9. 现行 v7 与目标 v8 区分 | 源码与文档核查 | `database.py` 仍为 `SCHEMA_VERSION = 7`；14 行 S 验收全部为 `NOT_EXECUTED`；无误标 `PASS` |
| 10. 保护基线授权边界 | 路径白名单比对 | 零越权修改 |

### 4.2 独立零上下文只读 Reviewer 复核与闭环

- 由独立只读 `research` 子代理（零历史推理上下文）复核全部 16 个变更文件及对照基线，结论：**无 `Blocking` / `High`**，首轮发现 2 处 `Medium` 与 3 处 `Low`：
  1. `Medium`：Schema v8 显式索引数原误写为七个，DDL 实为 **6 个显式索引**（`idx_action_items_meeting_status`、`idx_action_items_status_updated`、`idx_action_items_owner`、`idx_action_items_source`、`idx_action_items_identity`、`idx_action_item_requests_run`）→ **已修复**（`CCR-024`、`03-database`、`Contract 05` 锚点、本报告统一改为「6 个显式索引」）。
  2. `Medium`：`Runbook §7.2` 出现未批准模板 ID `short` → **已修复**（改为 `weekly_sync / tech_design / brief_followup`）。
  3. `Low`：`WAVE_22_PLAN.md:216` 残留「技术契约待审」→ **已修复**（改为「技术契约已于 2026-12-25 获批，代码实施与验收结果均未产生」）。
  4. `Low`：`Contract 01 §3.8.1` 补充单条超限/存储值异常/下一游标溢出整页返 `-32603` 说明 → **已修复**。
  5. `Low`：`AGENTS.md:78` 仍写「CCR-025 技术契约待审」（不在本次授权修改清单内）→ **已登记为待 CTO 另轮授权同步项**，未越权修改 `AGENTS.md`。
- 修订后已重跑 10 项只读核验脚本验证通过。**具备提交 CTO 终审与复核的条件。**
