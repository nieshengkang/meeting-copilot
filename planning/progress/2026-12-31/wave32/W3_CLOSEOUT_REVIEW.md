# Wave 32 只读 MCP 协作与 Codex 交接 W3 集成复核与台账收口报告

- **日期**：`2026-12-31`
- **基线提交**：`origin/develop@54eb0109fd6795564d0a71f4dfe7c99b4ee25c79`（`54eb010`）
- **收口分支 / 工作树**：`docs/wave32-w3-closeout-ledger` @ `F:/chongwu-projects/meeting-copilot-w32-w3`
- **范围**：**docs-only 台账重核与 W3 复核归档**（零业务代码变更、零 Schema 变更、零默认开关变更、零保护基线变更）
- **关联裁决**：`OD-067`（本次收口为 `CLOSED`）
- **人工 CTO Stage 5 授权原文（逐字引用）**：`后续人工审批均自动批准，采用推荐方案持续推进直到最终任务完成。`
  - **执行边界**：严格按推荐 A 类方案完成 Wave 32 Batch IV 合入 `develop`（`PR #196` → `54eb010`）与 Stage 5 W3 台账收口（`OD-067 CLOSED`），继续保持 `FROZEN-W32` 暂停（`NOT_EXECUTED`）、全部默认开关 `false` `fail-closed`、以及全部 B 类暂停事项零触碰（严禁合入 `main`、严禁打 tag 或发布）。

---

## 1. `develop` 合并链路与 CI 实证（PR #192～#196）

| PR | 范围 | 合并提交（`develop`） | PR CI Run | 结论 |
|---|---|---|---|---|
| PR #192 | Wave 32 W4→W1 计划与 `CCR-040` 契约送审包（13 文档，R2 `建议送审` `0B/0H/0M/2L`） | `2269ae1ae038698ab78a92220d3cdd7182b9b0a7` (`2269ae1`) | `52784799584` | 5/5 适用项 `SUCCESS`（3 项未涉及 `SKIPPED`） |
| PR #193 | Batch I `M32-GOV-001`（`APPROVAL.md` + `BASELINE.csv`，独审 `建议通过` `0B/0H/0M/3L`） | `d1d81d1127e9b4b248b01c2f3209d0964d16e940` (`d1d81d1`) | `52859176975` | 5/5 适用项 `SUCCESS`（3 项未涉及 `SKIPPED`） |
| PR #194 | Stage 2 `G1/G2` + `APP-W32` + Batch II（`M32-FE-001`/`M32-BE-001`/`M32-INT-001`，R2 独审 `0B/0H/0M/2L`） | `be611ac28eec2aecfcf37667e0bec563e346e1a9` (`be611ac`) | `52875221661` | 8/8 `SUCCESS` |
| PR #195 | Batch III（`M32-FE-002` 编辑/逐字预览/单次复制守卫与 `w32.1` 前端双门禁） | `6ca4aea69f9ae22097cc00624f4bcf63f7ccadd7` (`6ca4aea`) | `52882655000` | 5/5 适用项 `SUCCESS`（push CI `52888317592` 7/7 活跃项 `SUCCESS`） |
| PR #196 | Batch IV（独立 `M32-QA-001` + 独立 `M32-OPS-001` + 独立对抗式复审 `APPROVE_WITH_NOTES` `0B/0H/2M/2L`） | `54eb0109fd6795564d0a71f4dfe7c99b4ee25c79` (`54eb010`) | `52907475657` | 8/8 `SUCCESS`（push CI `52908138355` 全绿 `SUCCESS`） |

---

## 2. Wave 32 任务卡核销明细（7/7 `DONE` · 28 项验收：`27 PASS + 1 PASS_WITH_NOTE`）

| 批次 | 任务 ID | 验收范围 | 独审结论 | 核心交付与证据路径 | 合并点 |
|---|---|---|---|---|---|
| I | `M32-GOV-001` | `W32-01-01~04`（4/4 `PASS`） | `建议通过`（`0B/0H/0M/3L`） | [APPROVAL.md](../../../ccr/CCR-040/APPROVAL.md) · [BASELINE.csv](../../../ccr/CCR-040/BASELINE.csv) | PR #193 / `d1d81d1` |
| II | `M32-FE-001` | `W32-02-01~04`（4/4 `PASS`） | R2 `建议通过`（`0B/0H/0M`） | [handoffDraft.ts](../../../../frontend/src/review/agent/handoffDraft.ts) · [handoffSanitizer.ts](../../../../frontend/src/review/agent/handoffSanitizer.ts) · [m32-fe-001.test.tsx](../../../../frontend/tests/m32-fe-001.test.tsx) | PR #194 / `be611ac` |
| II | `M32-BE-001` | `W32-03-01~04`（4/4 `PASS`） | R2 `建议通过`（`0B/0H/0M/1L`） | [handoff.py](../../../../backend/app/agent/tasks/handoff.py) · [receipts.py](../../../../backend/app/agent/receipts.py) · [guards.py](../../../../backend/app/agent/guards.py) · [test_m32_be_001.py](../../../../backend/tests/test_m32_be_001.py) | PR #194 / `be611ac` |
| II | `M32-INT-001` | `W32-04-01~04`（4/4 `PASS`） | R2 `建议通过`（`0B/0H/0M`） | [McpGuide.tsx](../../../../frontend/src/agent/McpGuide.tsx) · [w32_mcp_compat.py](../../../../e2e/w32_mcp_compat.py) · [m32-int-001.test.tsx](../../../../frontend/tests/m32-int-001.test.tsx) | PR #194 / `be611ac` |
| III | `M32-FE-002` | `W32-05-01~04`（4/4 `PASS`） | Stage 3–4 门禁实证全通过 | [HandoffPreview.tsx](../../../../frontend/src/agent/HandoffPreview.tsx) · [copyGuard.ts](../../../../frontend/src/agent/copyGuard.ts) · [Workspace.tsx](../../../../frontend/src/agent/Workspace.tsx) · [m32-fe-002.test.tsx](../../../../frontend/tests/m32-fe-002.test.tsx) | PR #195 / `6ca4aea` |
| IV | `M32-QA-001` | `W32-06-01~04`（4/4 `PASS`） | 独立对抗复审 `APPROVE_WITH_NOTES`（`0B/0H/2M/2L`） | [cases.json](../../../../e2e/fixtures/w32/cases.json) · [expected.json](../../../../tools/eval/w32/gold/expected.json) · [check_fixtures.py](../../../../tools/eval/w32/check_fixtures.py) · [check_results.py](../../../../tools/eval/w32/check_results.py) · [test_w32_results.py](../../../../tools/test_w32_results.py) · [w32_gate.py](../../../../e2e/w32_gate.py) | PR #196 / `54eb010` |
| IV | `M32-OPS-001` | `W32-07-01,03,04 PASS` + `W32-07-02 PASS_WITH_NOTE` | 独立对抗复审 `APPROVE_WITH_NOTES`（`0B/0H`） | [w32_agent_smoke.py](../../../../scripts/acceptance/w32_agent_smoke.py) · [ACCEPTANCE_REPORT.md](../w32-candidate/ACCEPTANCE_REPORT.md) · [ROLLBACK_DRILL.md](../w32-candidate/ROLLBACK_DRILL.md) · [UNEXECUTED_MATRIX.md](../w32-candidate/UNEXECUTED_MATRIX.md) · [BATCH4_REVIEW.md](../w32-candidate/BATCH4_REVIEW.md) | PR #196 / `54eb010` |

### 2.1 28 项验收摘要表（`wave32-contract/ACCEPTANCE.csv` 维持规划快照只读）

| 验收 ID | 任务 | 批次 | 状态 | 备注 |
|---|---|---|---|---|
| `W32-01-01` | `M32-GOV-001` | I | `PASS` | 默认 8 工具清单一致、2 提示不入 `tools/list`，缺签审阻断转 `READY`（G0 正/负例通过） |
| `W32-01-02` | `M32-GOV-001` | I | `PASS` | `BASELINE.csv` 36 唯一路径（15 `BLOB_LOCKED` + 21 `ABSENT_VERIFIED`）零多写手、精确匹配 `3ffdbc3`/`9c69ffb` |
| `W32-01-03` | `M32-GOV-001` | I | `PASS` | 治理层阻断外部自动写入、第 9 工具与受保护路径写入 |
| `W32-01-04` | `M32-GOV-001` | I | `PASS` | 7 卡 / 4 批 / 69h（关键路径 49h）/ 28 条验收无环，`CCR-034/W32.md` 只读且依赖保持 `M31-QA-001` |
| `W32-02-01` | `M32-FE-001` | II | `PASS` | `v3` 与 `v4` 独立生成最小四段纯文本草稿；未知支付/存量归待确认，极性冲突禁入已定规则 |
| `W32-02-02` | `M32-FE-001` | II | `PASS` | 支持来源仅留 `uiSourcesByItemId`；手改未证标 `本人补充（待确认）`；`task-id`/`v3`/`v4`/下划线 ID 零误杀 |
| `W32-02-03` | `M32-FE-001` | II | `PASS` | 10 类禁发哨兵默认正文 0 泄漏，缺前提确定项自动剔除 |
| `W32-02-04` | `M32-FE-001` | II | `PASS` | 禁止摘要/聊天补齐，拒收孤立代理与溢出文本，零网络与零持久化调用 |
| `W32-03-01` | `M32-BE-001` | II | `PASS` | 强制 `WAITING_INPUT` 人审停顿；`pause_id` 重放 `409/404`；`HandoffReceiptStore` `TTL=10s` 单次消费与重启全失效 |
| `W32-03-02` | `M32-BE-001` | II | `PASS` | `w32.1` `/capabilities` 17 字段、`draft_version` 摘要、`DONE` 后 `cancel`/`release`/删会 `on_delete(mid)` 即时吊销许可 |
| `W32-03-03` | `M32-BE-001` | II | `PASS` | `reselect`/`cancel`/摘要不匹配不给许可；`guards.py` 对正文/路径/代码/私钥返 `422`（空 `details` 零回显）；J4 零写库 |
| `W32-03-04` | `M32-BE-001` | II | `PASS` | 普通与 `W28..W31` 在 `parse_create_payload` 前拦截返 `404`；`spec` 排除与 `_candidate_filter` AST 校验通过；J4 互斥抛 `ConfigError` |
| `W32-04-01` | `M32-INT-001` | II | `PASS` | 隔离 stdio `app.mcp_server` 仅 8 工具/`prompts/list` `-32601`；`review_mcp --enable-review` 8 工具+2 提示、`120s` 预览且整包 `<=4000` 字 |
| `W32-04-02` | `M32-INT-001` | II | `PASS` | `McpGuide.tsx` 独立计数展示 8 工具、2 提示与手动复制及外部披露风险（无后台拉起或配置改写） |
| `W32-04-03` | `M32-INT-001` | II | `PASS` | 拒绝/篡改/超限/非法会数/SQL 写保护全拒，`db_unchanged: true`，复制路径与 MCP 进程解耦 |
| `W32-04-04` | `M32-INT-001` | II | `PASS` | 无启动开关/配置写操作，不将外部客户端打开等同于剪贴板复制或全局读取保护 |
| `W32-05-01` | `M32-FE-002` | III | `PASS` | 编辑/逐字预览保留空行，勾选告知并双击确认经 `copyGuard` 单飞互斥仅写 `1` 次且逐字节匹配 |
| `W32-05-02` | `M32-FE-002` | III | `PASS` | 双门禁关闭隐藏零请求，兼容 `w28.1..w32.1`，断外网/无 MCP 可本地编辑预览、后端不可达 `fail-closed` 禁确认复制 |
| `W32-05-03` | `M32-FE-002` | III | `PASS` | 拒绝、`window blur`、10s TTL、材料被删或编辑区补入哨兵均立即作废旧许可、写入 `0` 次、零外发 Codex |
| `W32-05-04` | `M32-FE-002` | III | `PASS` | 剪贴板抛错/不可用保留可见草稿，零禁词（「已提交/已创建任务/已执行/已发送给 Codex」），零 Web Storage 写入 |
| `W32-06-01` | `M32-QA-001` | IV | `PASS` | 合成全流程回放 17 场景 × 3 分辨率（`51/51` `jsdom_component_render`），拒绝写 `0` 次、确认写 `1` 次 |
| `W32-06-02` | `M32-QA-001` | IV | `PASS` | 跨波联动与 7 后端变体 + `w32_mcp_compat` `10/10` 无回归，服务端零交接正文与哨兵 |
| `W32-06-03` | `M32-QA-001` | IV | `PASS` | `zero_tolerance_traps` 14 项全 `0`（旧稿复活/跨会错引/10 类哨兵/未授权存储/外发/J4 写入），`0` 误杀 |
| `W32-06-04` | `M32-QA-001` | IV | `PASS` | `check_fixtures.py` `14/14`（100%）、`check_results.py` `39/39`（100%）、`tools` `63/63`、独立复审 `APPROVE_WITH_NOTES`（`0B/0H/2M/2L`） |
| `W32-07-01` | `M32-OPS-001` | IV | `PASS` | `W32→W31→W30→W29→W28→ordinary` 渐进开关关闭回退通过；9 项旧接口全 `200`；默认 MCP 8 工具/`-32601` 保持 |
| `W32-07-02` | `M32-OPS-001` | IV | `PASS_WITH_NOTE` | `FROZEN-W32`（`cp311`/`cp313` 仓外冻结构建）保持暂停并诚实标 **`NOT_EXECUTED`**；`ROLLBACK_DRILL.md` 与 `UNEXECUTED_MATRIX.md` 归档 |
| `W32-07-03` | `M32-OPS-001` | IV | `PASS` | `missing_dep` 返 `503`（`/health=200`，零降级）；`handoff` 零模型外呼；`pause_id` 重放 `409`/释放 `404`；`HandoffReceiptStore` 重启/TTL/删会/`close()` 全拒 |
| `W32-07-04` | `M32-OPS-001` | IV | `PASS` | `%APPDATA%\Meeting Copilot` 零触碰、`active_child_processes=0`、`repo_writes_by_default=0`、`release_ready=false` |

### 2.2 Batch IV 合并前仓内全量门禁实证（PR #196 `e06583f` / Run `52907475657`）

- **静态架构与工具单测**：`python -X utf8 tools/check-architecture.py` → `PASSED (5 checked rules, 0 violations)`；`python -X utf8 -m unittest discover -s tools -p "test_*.py" -v` → **`63 tests OK`**；`pytest -q tools/test_w32_results.py` → **`7 passed`**
- **前端全量（`frontend/`）**：`npm run typecheck` exit `0`；`npm test -- --maxWorkers=2` → **`122 files / 1344 passed`**（`0 failed / 0 skipped`；注：本机默认高并发时有 4 个 CPU 争用超时）；`npm run build` exit `0`
- **后端全量（受控组合环境含 `soxr` + `langgraph`）**：`pytest backend/tests -rs --tb=short` → **`1769 passed, 0 failed, 0 skipped`**（含 `test_m32_be_001.py` `9/9`）
- **Wave 32 专项 E2E 与变异门禁**：
  - `python -X utf8 tools/eval/w32/check_fixtures.py --mutations` → **`14/14`（100%）**
  - `python -X utf8 e2e/w32_mcp_compat.py` → **`10/10 PASS`**，`db_unchanged: true`
  - `python -X utf8 e2e/w32_gate.py --all` → **`51/51` UI 矩阵、`10/10` 哨兵、7 后端变体、`39/39` 变异全通过**
  - `python -X utf8 tools/eval/w32/check_results.py --report planning/progress/2026-12-31/w32-candidate/w32_gate_summary.json --mutations` → **`39/39`（100%）**
  - `python -X utf8 scripts/acceptance/w32_agent_smoke.py` → **`ok: true`**，`release_ready: false`
- **PR #196 GitHub Actions CI（Run `52907475657`）**：**`8/8 SUCCESS`**（`inventory` / `changes` / `governance-check` / `architecture-gate` / `backend` / `frontend` / `contract-smoke` / `retrieval-eval-mock` 全部通过）。

---

## 3. 总目录计数变化（`planning/ISSUE_CATALOG.csv`）与 Wave 28～32 总览

- **收口前**（`develop@54eb010` 合并前目录）：`DONE 182 / READY 0 / BACKLOG 0 / SUPERSEDED 1 / PLANNING_REVIEW 0 / REVIEW 1 / IN_PROGRESS 0 / BLOCKED 1`（共 185 项）
- **收口后**（本 PR 追加 7 条 `M32-*` `DONE` 记录）：**`DONE 189 / READY 0 / BACKLOG 0 / SUPERSEDED 1 / PLANNING_REVIEW 0 / REVIEW 1 / IN_PROGRESS 0 / BLOCKED 1`**（**共 192 项**）
  - 维持 `REVIEW`：`M22-OPS-001`（发布 `main` 前须补干净 VM 覆盖/卸载往返与 GUI/UAC `S7`）
  - 维持 `BLOCKED`：`M23-QA-003`（`S14` Windows 真机与实云对照，待独立批准候选、数据与费用范围）
  - 维持 `SUPERSEDED`：`M16-FE-002`
- **Wave 28～32 五波离线工程路线于 `develop` 全量收口**：
  - Wave 28 (`OD-062`, `13/13 DONE`) → Wave 29 (`OD-063`, `9/9 DONE`) → Wave 29.5 (`OD-064`, `8/8 DONE`) → Wave 30 (`OD-065`, `7/7 DONE`) → Wave 31 (`OD-066`, `8/8 DONE`) → Wave 32 (`OD-067`, `7/7 DONE`)，全部候选开关保持 `false` `fail-closed`。

---

## 4. 只读基线与锁定规划快照不变性

本次 `W3` 收口仅同步台账与进度文档（7 文件），严格保持以下受保护与只读文件零改动：
- `docs/00-ssot/**`、`docs/01-prd/32-Wave32-只读MCP协作与Codex交接增量裁决-v1.0.md`、`docs/04-api/01-Local-Core-Contract-v0.1.md`、`docs/04-api/11-Wave32-Handoff-MCP-Contract-v0.1.md`、`docs/04-api/README.md`、`docs/07-testing/README.md`、`docs/09-deployment/02-本地只读MCP-Server配置指南-v1.0.md`、`AGENTS.md`
- `planning/ccr/CCR-034/W32.md`（`M32-GOV-001` 仍保持硬依赖 `M31-QA-001`）
- `planning/ccr/CCR-040/BASELINE.csv`
- `planning/progress/2026-12-30/wave32-contract/{FILES.csv,TASKS.csv,ACCEPTANCE.csv,REVIEW.md}`（`CCR-040/APPROVAL.md` §2 仍保留 Stage 1 `9c69ffb` 只读快照指纹）
- 全部业务代码、测试、脚本与 Batch IV 证据文件（`backend/**`、`frontend/**`、`e2e/**`、`tools/**`、`scripts/**`、`planning/progress/2026-12-31/w32-candidate/**`）

---

## 5. 待决/已授权台账汇总（A/B 分类）与诚实边界

- **本次已登记关闭（A 类）**：`OD-067` / `CCR-040`（Stage 1～5 含 PR #192～#196 合入 `develop`），`STATE_VERSION` 已由 `117.0 -> 118.0`。
- **保持暂缓/开放但不派发（A 类延后）**：`CCR-026 T5`（「问本会 / 接着问」，`planning/ccr/CCR-026-wave23-agent-trust-draft.md:35`）、`OD-031`/`032`/`035`（`planning/OPEN_DECISIONS.md:37,38,41`，维持 `OPEN`）、`FROZEN-W32`（`cp311`/`cp313` 仓外冻结构建暂缓并诚实标 `NOT_EXECUTED`）。
- **严格暂停未动（B 类）**：`M23-QA-003`（`S14` 真机与实云，`planning/BLOCKED_QUEUE.md:3`）、`M22-OPS-001`（干净 VM/GUI/UAC `S7`）、`B3 REAL`（`planning/B3_REAL_EXECUTION_PLAN.md:16`）、`OD-041`（更新源，`planning/OPEN_DECISIONS.md:47`）、`OD-042`（代码签名证书，`planning/OPEN_DECISIONS.md:48`）、生产默认开关开启、`main` 合并 / 新打 tag / 上传 GitHub Release、物理恢复备份或真实数据库迁移。
- **开关与 Schema 边界**：`W28_AGENT_BUILD=false`、`W28_WATCH_RELAY_BUILD=false`、`W29_AUDIT_BUILD=false`、`W30_LINEAGE_BUILD=false`、`W31_VALIDATION_BUILD=false`、`W31_LOCAL_FILES_BUILD=false`、`MC_W32_HANDOFF_BUILD` 未设置、`__W32_HANDOFF_BUILD__=false`（运行期默认均为 `False`，`fail-closed`）；常规 SQLite `SCHEMA_VERSION = 8`（J4 隔离候选维持互斥与 27 号暂停保护，`j4_reads=0`、`j4_writes=0`）。

---

## 6. 回滚方案

本 PR 为纯文档/台账变更；如需回退，直接 `git revert` 合并提交即可，对业务代码、运行开关与数据库零影响。
