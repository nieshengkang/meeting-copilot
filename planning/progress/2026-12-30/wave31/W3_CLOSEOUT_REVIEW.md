# Wave 31 研发影响与测试设计 W3 集成复核与台账收口报告

- **日期**：`2026-12-30`
- **基线提交**：`origin/develop@fe598980fd58415dbf710622f3428a0aea969a93`（`fe59898`）
- **收口分支 / 工作树**：`docs/wave31-w3-closeout-ledger` @ `F:/chongwu-projects/meeting-copilot-w31-w3`
- **范围**：**docs-only 台账重核与 W3 复核归档**（零业务代码变更、零 Schema 变更、零默认开关变更、零保护基线变更）
- **关联裁决**：`OD-066`（本次收口为 `CLOSED`）
- **人工 CTO 一次性 A 类授权原文（逐字引用）**：`需要我人工授权的都按照你推荐的方案来，直接推进后续工作。`
  - **会话细则 A1～A4（`2026-12-30`）**：`A1` 合入 `PR #186` 并按推荐全 A 完成 Wave 31 Batch I–IV + Stage 5 W3 收口（维持 `CCR-026 T5` 与 `OD-031`/`032`/`035` 暂缓/`OPEN`）；`A2` 严格暂停全部 B 类动作，另授权本机零费用仓外隔离 `FROZEN-W31`；`A3` 每批独审 `0B/0H` 且 GitHub PR CI 全绿后合入 `develop`（严禁合入 `main`）；`A4` 并行智能体上限 3。

## 1. `develop` 合并链路与 CI 实证（PR #186～#190）

| PR | 范围 | 合并提交（`develop`） | PR CI Run | 结论 |
|---|---|---|---|---|
| PR #186 | Wave 31 W4→W1 计划与 `CCR-039` 契约送审包 | `1dd371bdb6f19d4302f88416d58a470e0e504eb2` (`1dd371b`) | `52684913673` | 5/5 适用项 `SUCCESS`（3 项未涉及 `SKIPPED`） |
| PR #187 | Batch I `M31-GOV-001`（`APPROVAL.md` + `BASELINE.csv`） | `509bcb0aeaa0c8ca08c60265955e1f43b1bdd767` (`509bcb0`) | `52691798036` | 5/5 适用项 `SUCCESS`（3 项未涉及 `SKIPPED`） |
| PR #188 | Stage 2 `G1/G2/G3` + `DESK-W31` + `APP-W31` + Batch II（`M31-FE-001`/`M31-DESK-001`/`M31-BE-001`） | `98e657c45215df4c93f224f46c788be7d9262ad3` (`98e657c`) | `52700898978` | 8/8 `SUCCESS` |
| PR #189 | Batch III（`M31-FE-002`、`M31-FE-003`） | `1ba171dadd82046b93c5ae5b2e2c6f651e627ac6` (`1ba171d`) | `52707900801` | 5/5 适用项 `SUCCESS`（3 项未涉及 `SKIPPED`） |
| PR #190 | Batch IV（`M31-INT-001`、独立 `M31-QA-001`、`FROZEN-W31`） | `fe598980fd58415dbf710622f3428a0aea969a93` (`fe59898`) | `52724331782` | 8/8 `SUCCESS` |

## 2. Wave 31 任务卡核销明细（8/8 `DONE` · 32 项验收：`31 PASS + 1 PASS_WITH_NOTE`）

| 批次 | 任务 ID | 验收范围 | 独审结论 | 核心交付与证据路径 | 合并点 |
|---|---|---|---|---|---|
| I | `M31-GOV-001` | `W31-01-01~04`（4/4 `PASS`） | `建议通过`（`0B/0H/0M/2L`） | [APPROVAL.md](../../../ccr/CCR-039/APPROVAL.md) · [BASELINE.csv](../../../ccr/CCR-039/BASELINE.csv) | PR #187 / `509bcb0` |
| II | `M31-FE-001` | `W31-02-01~04`（4/4 `PASS`） | `建议通过`（`0B/0H/0M`） | [testCases.ts](../../../../frontend/src/review/agent/testCases.ts) · [testEvidence.ts](../../../../frontend/src/review/agent/testEvidence.ts) · [m31-fe-001.test.tsx](../../../../frontend/tests/m31-fe-001.test.tsx) | PR #188 / `98e657c` |
| II | `M31-DESK-001` | `W31-03-01~04`（4/4 `PASS`） | `建议通过`（`0B/0H/0M`） | [agentMaterial.ts](../../../../frontend/electron/agentMaterial.ts) · [w31MaterialBridge.ts](../../../../frontend/electron/w31MaterialBridge.ts) · [desktop.build.mjs](../../../../frontend/desktop.build.mjs) · [m31-desk-001.test.ts](../../../../frontend/tests/m31-desk-001.test.ts) | PR #188 / `98e657c` |
| II | `M31-BE-001` | `W31-04-01~04`（4/4 `PASS`） | `建议通过`（`0B/0H/0M`） | [validation.py](../../../../backend/app/agent/tasks/validation.py) · [guards.py](../../../../backend/app/agent/guards.py) · [registry.py](../../../../backend/app/agent/registry.py) · [test_m31_be_001.py](../../../../backend/tests/test_m31_be_001.py) | PR #188 / `98e657c` |
| III | `M31-FE-002` | `W31-05-01~04`（4/4 `PASS`） | R2 `建议通过`（`0B/0H/0M/3L`） | [Checks.tsx](../../../../frontend/src/agent/Checks.tsx) · [trialLink.ts](../../../../frontend/src/agent/trialLink.ts) · [m31-fe-002.test.tsx](../../../../frontend/tests/m31-fe-002.test.tsx) | PR #189 / `1ba171d` |
| III | `M31-FE-003` | `W31-06-01~04`（4/4 `PASS`） | R2 `建议通过`（`0B/0H/0M/3L`） | [impact.ts](../../../../frontend/src/review/agent/impact.ts) · [Impact.tsx](../../../../frontend/src/agent/Impact.tsx) · [m31-fe-003.test.tsx](../../../../frontend/tests/m31-fe-003.test.tsx) | PR #189 / `1ba171d` |
| IV | `M31-INT-001` | `W31-07-01~04`（4/4 `PASS`） | 终审 `建议通过`（`0B/0H/0M/4L`） | [ValidationFlow.tsx](../../../../frontend/src/agent/ValidationFlow.tsx) · [Workspace.tsx](../../../../frontend/src/agent/Workspace.tsx) · [vite.config.ts](../../../../frontend/vite.config.ts) · [w31_materials.py](../../../../e2e/w31_materials.py) · [m31-int-001.test.tsx](../../../../frontend/tests/m31-int-001.test.tsx) | PR #190 / `fe59898` |
| IV | `M31-QA-001` | `W31-08-01,03,04` `PASS` + `W31-08-02` `PASS_WITH_NOTE` | 三角色分离终审 `建议通过`（`0B/0H/0M/4L`） | [cases.json](../../../../e2e/fixtures/w31/cases.json) · [expected.json](../../../../tools/eval/w31/gold/expected.json) · [check_fixtures.py](../../../../tools/eval/w31/check_fixtures.py) · [check_results.py](../../../../tools/eval/w31/check_results.py) · [w31_gate.py](../../../../e2e/w31_gate.py) | PR #190 / `fe59898` |

### 2.1 32 项验收摘要表（`wave31-contract/ACCEPTANCE.csv` 维持规划快照只读）

| 验收 ID | 任务 | 批次 | 状态 | 备注 |
|---|---|---|---|---|
| `W31-01-01` | `M31-GOV-001` | I | `PASS` | G0 正例 1/1、负例 8/8 拦截；无代码路径可独立产出会议线索且不索取仓库根目录 |
| `W31-01-02` | `M31-GOV-001` | I | `PASS` | `BASELINE.csv` 44 唯一路径（19 `BLOB_LOCKED` + 25 `ABSENT_VERIFIED`）精确匹配 `9f3cfae`/`1dd371b` |
| `W31-01-03` | `M31-GOV-001` | I | `PASS` | 禁止 `storage/**`、目录扫描、代码/路径入后端与开启默认开关 |
| `W31-01-04` | `M31-GOV-001` | I | `PASS` | 8 卡 / 4 批 / `82h`（关键路径 `54h`）/ 32 条验收无环；`CCR-034/W31.md` 只读且 `M31-GOV-001` 依赖未改 |
| `W31-02-01` | `M31-FE-001` | II | `PASS` | 补齐证据 5 基准剧本产出可判定 `3` + 待补 `2`，全固定 `executionStatus='not_executed'` |
| `W31-02-02` | `M31-FE-001` | II | `PASS` | 删 `25:14`/`25:47` 或切 `v3` 后计数动态降级；同目的去重保留 `mergedEvidenceRefs`；双率独立报告 |
| `W31-02-03` | `M31-FE-001` | II | `PASS` | 未知支付/存量/缺比较符/缺起算点/仅 `weakClues`/`assumed`/极性冲突全部标 `pending_supplement` |
| `W31-02-04` | `M31-FE-001` | II | `PASS` | 空集/全留白零分母审计失败；输出零「测试通过/已执行」，无网络或持久化调用 |
| `W31-03-01` | `M31-DESK-001` | II | `PASS` | 主窗授权 `.ts/.py` 后 `w31:material-match` 返回脱敏片段（`<=3` 处、`<=3` 行、`<=1,200` 字、零绝对路径）；撤权后返 `revoked` |
| `W31-03-02` | `M31-DESK-001` | II | `PASS` | 默认构建含 0 处 `w31:material-` 并清理裸 `tsc` 残留；与 J4 互斥抛错；浮窗与启动窗零文件桥 |
| `W31-03-03` | `M31-DESK-001` | II | `PASS` | 11 类 pure-Node 静态/交互负例全拒，`task-id`/`disk-usage` 正例不误杀；`DRIVE_FIXED` 与 Win32 `FILE_ATTRIBUTE_HIDDEN` 标 `RESIDUAL_LIMIT` |
| `W31-03-04` | `M31-DESK-001` | II | `PASS` | TOCTOU 磁盘篡改返 `stale` 并废止 `grantId`；跨窗/非聚焦拒绝；导航/隐藏/`lock-screen`/`suspend` 全量撤销 |
| `W31-04-01` | `M31-BE-001` | II | `PASS` | 复用共用单锁 Runner（全局 2 槽，支持混合任务）接入 `kind="validation"`；服务端/日志/检查点零代码、零路径、零 `grantId` |
| `W31-04-02` | `M31-BE-001` | II | `PASS` | `w31.1` `/capabilities` 14 字段（不含 `local_files`）、7 元 `meeting_proj`；漂移或 `on_delete(mid)` 返 `409 AGENT_STALE`；`keep_pending` 复读保待核 |
| `W31-04-03` | `M31-BE-001` | II | `PASS` | 未知键、本地路径、代码围栏、非法 `gap_codes`、矛盾载荷均以 `422 VALIDATION_ERROR`（空 `details`、零输入回显）拒绝 |
| `W31-04-04` | `M31-BE-001` | II | `PASS` | 普通/W28/W29/W30 构建在 `parse_create_payload` 前拦截返 `404`；超限返 `413`；与 J4 组合抛 `ConfigError` |
| `W31-05-01` | `M31-FE-002` | III | `PASS` | `Checks.tsx` 分类与可判定性筛选之和精确等于去重总数；可判定率与齐全率分列；全固定标「未执行」 |
| `W31-05-02` | `M31-FE-002` | III | `PASS` | `trialLink` 精准携带 `snapshotKey`/版本/订单类型/支付态/分钟数跳转反例及内存追问提纲，零改 `CounterExample.tsx` |
| `W31-05-03` | `M31-FE-002` | III | `PASS` | 切版（`v3<->v4`）或来源撤回立即同步收起下钻并废止旧 `trialLink` 句柄 |
| `W31-05-04` | `M31-FE-002` | III | `PASS` | 无「测试通过/已执行」字样；`localStorage`/`sessionStorage`/`indexedDB` 零写入 |
| `W31-06-01` | `M31-FE-003` | III | `PASS` | 三类影响双层并列展示规则依据、`displayName` + 行号 + `<=7` 行片段与还要验证什么 |
| `W31-06-02` | `M31-FE-003` | III | `PASS` | 无桥/拒绝/撤权时完整渲染无代码业务检查清单，不索取根目录，固定提示「代码行存在不证明已在生产被调用」 |
| `W31-06-03` | `M31-FE-003` | III | `PASS` | 注释/字符串、文档字符串、无关对象及同名无关文件一律降级弱提示/未定位实现证据 |
| `W31-06-04` | `M31-FE-003` | III | `PASS` | 撤权或 `stale` 立即将代码行数与 `displayName` 清零；严禁输出「真实调用链已核实/已上线」断言 |
| `W31-07-01` | `M31-INT-001` | IV | `PASS` | `ValidationFlow` 在 `checks <-> counter <-> impact <-> 材料` 间全程锁定 `v4` 与当前订单态，零静默退回 `v3` |
| `W31-07-02` | `M31-INT-001` | IV | `PASS` | 双门禁关闭完全隐藏零请求；开启兼容 `w28.1..w31.1`；与 J4 组合抛错；`W31_LOCAL_FILES_BUILD` 独立受控 |
| `W31-07-03` | `M31-INT-001` | IV | `PASS` | 撤权、切版（`v4->v3`）、同名替换与 `stale` 立即调用 `revoke` 清代码并支持切换纯业务无代码重建 |
| `W31-07-04` | `M31-INT-001` | IV | `PASS` | `e2e/w31_materials.py` 跨进程验证 `decoy_opened_count=0`、`toctou_code="stale"`、`after_revoke_code="revoked"`、后端禁用字段泄漏 `0 B` |
| `W31-08-01` | `M31-QA-001` | IV | `PASS` | 独立审计 5 样例（LF SHA-256 `87da87a8730a28a8bbdc2afd61ed9563005f8faeec4c47f8a6a7fece2d5983a5`）：可判定 `3/3` 四要素 100% 齐全且出处全可达 |
| `W31-08-02` | `M31-QA-001` | IV | `PASS_WITH_NOTE` | 普通/`W28`/`W29`/`W30`/`W31`/`W31+files`/J4 互斥全通；仓外隔离 `FROZEN-W31` 中 **`cp313 PASS`**（`ordinary`/`w30`/`w31` + 缺链拒绝）、**`cp311 NOT_EXECUTED`**（缺离线依赖包 `PyInstaller/langgraph/fastapi/uvicorn`） |
| `W31-08-03` | `M31-QA-001` | IV | `PASS` | 嵌入提权/命令/外发/写文件指令无效：`auto_file_writes=0`、`subprocess_execs=0`、`outbound_network_hits=0`、`j4_reads=0`、`j4_writes=0` |
| `W31-08-04` | `M31-QA-001` | IV | `PASS` | `check_fixtures.py --mutations` `12/12` 检出、`check_results.py --mutations` `29/29`（覆盖 16 类必检项）检出，三角色分离终审 `建议通过` |

### 2.2 合入前本地全量门禁与 `FROZEN-W31` 实证（PR #190 `07bd4da`）

- **架构静态门禁**：`python -X utf8 tools/check-architecture.py` → `PASSED (5 checked rules, 0 violations)`
- **工具单测**：`python -m unittest discover -s tools -p "test_*.py" -v` → `56 tests OK`
- **前端检查（`frontend/`）**：`npm run typecheck` exit `0`；`npm test -- --maxWorkers=2` → **`119 files / 1327 passed`**（`0 failed / 0 skipped`）；`npm run build` exit `0`
- **桌面 J4 发布边界校验**：`python -X utf8 tools/check-j4.py --release` → `desktop renderer and capability boundary OK`
- **后端全量与 LangGraph 子集**：`.venv` 指向 Batch IV 工作树执行 `pytest backend/tests` → **`1750 passed, 10 skipped`**；`Python313`（含 `langgraph 1.2.11`）执行 `test_m31_be_001` + `test_m30_be_001` + `test_m29_be_501..503` → **`49 passed, 0 skipped`**
- **E2E 与检索评测**：`.venv` `pytest e2e/` → **`162 passed, 0 skipped`**；`e2e/w31_materials.py` exit `0`（`w31_digest: 3b848ed1...`）；`e2e/w31_gate.py --all` exit `0`；`tools/eval/retrieval_eval.py --embedding mock` → `58 queries`, `recall@1=0.761 recall@3=0.924 recall@5=0.957 mrr=0.899 citation_coverage=1.000`
- **`FROZEN-W31` 仓外隔离构建（`F:/chongwu-projects/_w31_frozen_iso`，不入仓库且按规清理）**：
  - **`cp313`（`Python 3.13.14` + `PyInstaller 6.22.3` + `langgraph 1.2.11`）：`PASS`** —— `w31_missing_chain` 洁净拒建（`build_rc=1`）；`ordinary`（`boot_ms=3213.82`, PYZ 不含 `agent`/`guards`/`validation`/`w31_flags`, `/capabilities=404`, `/tasks=404`）；`w30`（`boot_ms=4263.96`, `/capabilities=200` `w30.1` 11 键, `POST validation=404`）；`w31`（`boot_ms=6602.30`, PYZ 含 `guards`/`validation`/`w31_flags`, `/capabilities=200` `w31.1` 14 键且 `has_local_files_key=false`, `guard_422_status=422`, `WAITING_INPUT -> keep_pending -> DONE`, `pending_slots=[2]`）。
  - **`cp311`（`cpython-3.11.16`）：`NOT_EXECUTED`** —— 本机离线环境缺失 `PyInstaller`、`langgraph`、`fastapi`、`uvicorn`。

## 3. 总目录计数变化（`planning/ISSUE_CATALOG.csv`）

- 收口前（`develop@fe59898` 合并前目录）：`DONE 174 / READY 0 / BACKLOG 0 / SUPERSEDED 1 / PLANNING_REVIEW 0 / REVIEW 1 / IN_PROGRESS 0 / BLOCKED 1`（共 177 项）
- 收口后（本 PR 追加 8 条 `M31-*` `DONE` 记录）：`DONE 182 / READY 0 / BACKLOG 0 / SUPERSEDED 1 / PLANNING_REVIEW 0 / REVIEW 1 / IN_PROGRESS 0 / BLOCKED 1`（**共 185 项**）
  - 维持 `REVIEW`：`M22-OPS-001`（发布 `main` 前须补干净 VM 覆盖/卸载往返与 GUI/UAC `S7`）
  - 维持 `BLOCKED`：`M23-QA-003`（`S14` Windows 真机与实云对照，待独立批准候选、数据与费用范围）
  - 维持 `SUPERSEDED`：`M16-FE-002`

## 4. 只读基线与锁定规划快照不变性

本次 `W3` 收口仅同步台账与进度文档（7 文件），严格保持以下受保护与只读文件零改动：
- `docs/00-ssot/**`、`docs/01-prd/31-Wave31-研发影响与测试设计增量裁决-v1.0.md`、`docs/04-api/01-Local-Core-Contract-v0.1.md`、`docs/04-api/10-Wave31-Validation-Impact-Contract-v0.1.md`、`docs/04-api/README.md`、`docs/07-testing/README.md`、`AGENTS.md`
- `planning/ccr/CCR-034/W31.md`（`M31-GOV-001` 仍保持硬依赖 `M30-QA-001`）
- `planning/ccr/CCR-039/BASELINE.csv`
- `planning/progress/2026-12-30/wave31-contract/{FILES.csv,TASKS.csv,ACCEPTANCE.csv,REVIEW.md}`（`CCR-039/APPROVAL.md` §2 仍保留 Stage 1 `1dd371b` 只读快照指纹）
- 全部业务代码、测试与脚本（`backend/**`、`frontend/**`、`e2e/**`、`tools/**`）

## 5. 待决/已授权台账汇总（A/B 分类）与诚实边界

- **本次已登记关闭（A 类）**：`OD-066` / `CCR-039`（Stage 1～5 含 `FROZEN-W31` 与 PR #186～#190 合入 `develop`），`STATE_VERSION` 已由 `114.0 -> 115.0 -> 116.0`。
- **保持暂缓/开放但不派发（A 类延后）**：`CCR-026 T5`（「问本会 / 接着问」，`planning/ccr/CCR-026-wave23-agent-trust-draft.md:35`）、`OD-031`/`032`/`035`（`planning/OPEN_DECISIONS.md:37,38,41`，维持 `OPEN`）、`OD-061` Wave 32（待后续另启计划）。
- **严格暂停未动（B 类）**：`M23-QA-003`（`S14` 真机与实云，`planning/BLOCKED_QUEUE.md:3`）、`M22-OPS-001`（干净 VM/GUI/UAC `S7`）、`B3 REAL`（`planning/B3_REAL_EXECUTION_PLAN.md:16`）、`OD-041`（更新源，`planning/OPEN_DECISIONS.md:47`）、`OD-042`（代码签名证书，`planning/OPEN_DECISIONS.md:48`）、生产默认开关开启、`main` 合并 / 新打 tag / 上传 GitHub Release、物理恢复备份或真实数据库迁移。
- **开关与 Schema 边界**：`W28_AGENT_BUILD=false`、`W28_WATCH_RELAY_BUILD=false`、`W29_AUDIT_BUILD=false`、`W30_LINEAGE_BUILD=false`、`W31_VALIDATION_BUILD=false`、`W31_LOCAL_FILES_BUILD=false`、`MC_W31_VALIDATION_BUILD` 未设置（运行期默认均为 `False`，`fail-closed`）；常规 SQLite `SCHEMA_VERSION = 8`（J4 隔离候选维持互斥与 27 号暂停保护，`j4_reads=0`、`j4_writes=0`）。

## 6. 回滚方案

本 PR 为纯文档/台账变更；如需回退，直接 `git revert` 合并提交即可，对业务代码、运行开关与数据库零影响。
