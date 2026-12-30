# Wave 30 跨会决策与业务复习 W3 集成复核与台账收口报告

- **日期**：`2026-12-30`
- **基线提交**：`origin/develop@64d494044bd2eaaf29b0035478af33a7814f801d`（`64d4940`）
- **收口分支 / 工作树**：`docs/wave30-w3-closeout-ledger` @ `F:/chongwu-projects/meeting-copilot-w30-w3`
- **范围**：**docs-only 台账重核与 W3 复核归档**（零业务代码变更、零 Schema 变更、零默认开关变更、零保护基线变更）
- **关联裁决**：`OD-065`（本次收口为 `CLOSED`）

## 1. `develop` 合并链路与 CI 实证（PR #180～#184）

| PR | 范围 | 合并提交（`develop`） | PR CI Run | 结论 |
|---|---|---|---|---|
| PR #180 | Wave 30 W4→W1 计划与 `CCR-038` 送审包 | `0073da72fdf8ed0e0da6273062a17e54390ba917` (`0073da7`) | `52566805346` | 5/5 适用项 `SUCCESS`（3 项 `SKIPPED`） |
| PR #181 | Batch I `M30-GOV-001`（`APPROVAL.md` + `BASELINE.csv`） | `f0c9d3b223738ccc981914dbf079de7c9a7916d5` (`f0c9d3b`) | `52634770154` | 5/5 适用项 `SUCCESS`（3 项 `SKIPPED`） |
| PR #182 | Stage 2 `G1/G2` + `APP-W30` + Batch II（`M30-FE-001`、`M30-BE-001`） | `e7bc687bdb5a410af07966f87f3cd447b10cbf04` (`e7bc687`) | `52656303720` | 8/8 `SUCCESS` |
| PR #183 | Batch III（`M30-FE-002`、`M30-FE-003`） | `501de171a1525d8ab8a3c66cf9e915a2fb225992` (`501de17`) | `52660925231` | 5/5 适用项 `SUCCESS`（3 项后端未变更 `SKIPPED`） |
| PR #184 | Batch IV（`M30-FE-004`、`M30-QA-001`） | `64d494044bd2eaaf29b0035478af33a7814f801d` (`64d4940`) | `52666441870` | 8/8 `SUCCESS` |

> 说明：PR #184 合入后查询 `develop` push CI 遇到 GitHub API 瞬时 `EOF`，故本表仅登记已实证的 PR CI run ID；合入后 push CI 请以 GitHub Actions 页面为准。

## 2. Wave 30 任务卡核销明细（7/7 `DONE` · 28 项验收：`27 PASS + 1 PASS_WITH_NOTE`）

| 批次 | 任务 ID | 验收范围 | 独审结论 | 归档证据路径 | 合并点 |
|---|---|---|---|---|---|
| I | `M30-GOV-001` | `W30-01-01~04`（4/4 `PASS`） | `建议通过`（0B/0H/1M/5L 已闭环） | [APPROVAL.md](../../../ccr/CCR-038/APPROVAL.md) · [BASELINE.csv](../../../ccr/CCR-038/BASELINE.csv) | PR #181 / `f0c9d3b` |
| II | `M30-FE-001` | `W30-02-01~04`（4/4 `PASS`） | R2 `建议通过`（0B/0H） | [PriorPicker.tsx](../../../../frontend/src/agent/PriorPicker.tsx) · [topicScope.ts](../../../../frontend/src/agent/topicScope.ts) · [m30-fe-001.test.tsx](../../../../frontend/tests/m30-fe-001.test.tsx) | PR #182 / `e7bc687` |
| II | `M30-BE-001` | `W30-03-01~04`（4/4 `PASS`） | R2 `建议通过`（0B/0H） | [lineage.py](../../../../backend/app/agent/tasks/lineage.py) · [dependencies.py](../../../../backend/app/agent/dependencies.py) · [test_m30_be_001.py](../../../../backend/tests/test_m30_be_001.py) | PR #182 / `e7bc687` |
| III | `M30-FE-002` | `W30-04-01~04`（4/4 `PASS`） | R2 `建议通过`（12/12 项闭环，0B/0H/0M） | [lineage.ts](../../../../frontend/src/review/agent/lineage.ts) · [Timeline.tsx](../../../../frontend/src/agent/Timeline.tsx) · [m30-fe-002.test.tsx](../../../../frontend/tests/m30-fe-002.test.tsx) | PR #183 / `501de17` |
| III | `M30-FE-003` | `W30-05-01~04`（4/4 `PASS`） | R2 `建议通过`（12/12 项闭环，0B/0H/0M） | [bookmarkAdapter.ts](../../../../frontend/src/agent/bookmarkAdapter.ts) · [StudySources.tsx](../../../../frontend/src/agent/StudySources.tsx) · [m30-fe-003.test.tsx](../../../../frontend/tests/m30-fe-003.test.tsx) | PR #183 / `501de17` |
| IV | `M30-FE-004` | `W30-06-01~04`（4/4 `PASS`） | R2 终审 `建议通过`（0B/0H/0M） | [quiz.ts](../../../../frontend/src/review/agent/quiz.ts) · [Coach.tsx](../../../../frontend/src/agent/Coach.tsx) · [m30-fe-004.test.tsx](../../../../frontend/tests/m30-fe-004.test.tsx) | PR #184 / `64d4940` |
| IV | `M30-QA-001` | `W30-07-01,03,04` `PASS` + `W30-07-02` `PASS_WITH_NOTE` | 三角色分离 R2 终审 `建议通过`（10/10 夹具变异 + 17/17 结果变异） | [w30_gate.py](../../../../e2e/w30_gate.py) · [check_fixtures.py](../../../../tools/eval/w30/check_fixtures.py) · [check_results.py](../../../../tools/eval/w30/check_results.py) | PR #184 / `64d4940` |

### 2.1 28 项验收摘要表（`wave30-contract/ACCEPTANCE.csv` 维持规划快照只读）

| 验收 ID | 任务 | 批次 | 状态 | 备注 |
|---|---|---|---|---|
| `W30-01-01` | `M30-GOV-001` | I | `PASS` | G0 正例 1/1、负例 8/8 拦截；Stage 1 签审与 7 候选卡 `BLOCKED` |
| `W30-01-02` | `M30-GOV-001` | I | `PASS` | `BASELINE.csv` 37 行 / 36 唯一路径 blob 锁定；并发写手/错 blob 负例拦截 |
| `W30-01-03` | `M30-GOV-001` | I | `PASS` | 27 号裁决 J4 零读写边界与禁触 `storage/**` 已冻结 |
| `W30-01-04` | `M30-GOV-001` | I | `PASS` | 7 卡 / 4 批 / 73h / 28 项验收无环；`CCR-034/W30.md` 只读且 `M30-GOV-001` 依赖未改 |
| `W30-02-01` | `M30-FE-001` | II | `PASS` | 仅选主会时前序会正文读取 0 次 |
| `W30-02-02` | `M30-FE-001` | II | `PASS` | 6 种前序勾选顺序生成一致 `w30.1` SHA-256，双门禁通过 |
| `W30-02-03` | `M30-FE-001` | II | `PASS` | 同名/未来/未结束/模拟/重复/第 9 场整体拒绝并展示理由 |
| `W30-02-04` | `M30-FE-001` | II | `PASS` | NFKC 码点校验；非 W30 模式 `__W30_LINEAGE_BUILD__` 强锁 `false` 且与 J4 互斥 |
| `W30-03-01` | `M30-BE-001` | II | `PASS` | `SelectionDependencyTracker.invalidate_meeting` 与 `on_delete(mid)` 返 `409 AGENT_STALE` |
| `W30-03-02` | `M30-BE-001` | II | `PASS` | 复用 Wave 29.5 共用单锁 Runner 与配额（进程最多 2 活跃图） |
| `W30-03-03` | `M30-BE-001` | II | `PASS` | 伪造时间/未选会引用/空或 `>64` 槽均返 `422 VALIDATION_ERROR`，J4 读写 0 |
| `W30-03-04` | `M30-BE-001` | II | `PASS` | 跨会话/旧票 `404`、错 `pause_id`/跨类型同键 `409`、未启用构建 pre-parse `404` |
| `W30-04-01` | `M30-FE-002` | III | `PASS` | `6 置换 × 3 主题`（`付款时限`/`15分钟`/`秒杀`）一致，21 日旧提议不复活 |
| `W30-04-02` | `M30-FE-002` | III | `PASS` | 窄词不复活旧值；未选 22 日显式披露「中间 1 场会议未纳入核查」且零补造 |
| `W30-04-03` | `M30-FE-002` | III | `PASS` | `(subject_key, scope_qualifier)` 隔离（含 `会员`/`非会员` 精确匹配）、同刻冲突待核 |
| `W30-04-04` | `M30-FE-002` | III | `PASS` | 前驱缺失/疑似回应待核、原子失效传播、J4 建版暂停提示且 0 调用 |
| `W30-05-01` | `M30-FE-003` | III | `PASS` | 三方交集按 `(meeting_id, segment_id, utterance_id)` 建键；孤儿书签零扩查仅报计数 |
| `W30-05-02` | `M30-FE-003` | III | `PASS` | 空/未定稿/缺失 `utterance_ids` 跳过；合并/多句段强制显式点选 |
| `W30-05-03` | `M30-FE-003` | III | `PASS` | 同窗 store、跨窗 `StorageEvent`（含 `key: null`）、删会与切主题即时失效并 `abort()` |
| `W30-05-04` | `M30-FE-003` | III | `PASS` | `localStorage` 全键集合与值摘要字节级不变，零写回、零画像字段 |
| `W30-06-01` | `M30-FE-004` | IV | `PASS` | 3 套受限模板对/错均展示同源引用解释（错误提示「再看看会议依据」）并支持回跳 |
| `W30-06-02` | `M30-FE-004` | IV | `PASS` | 双门禁开启态挂载 `history-line`/`coach` 支持键盘导航；关闭态隐藏且 0 请求 |
| `W30-06-03` | `M30-FE-004` | IV | `PASS` | `no_source`/`multiple_answers`/`source_withdrawn`/`question_only`/`uncertain`/`unsupported_template` 及极性冲突均 `readonly_no_score` |
| `W30-06-04` | `M30-FE-004` | IV | `PASS` | 换题/退出/清标疑/切主题清空内存状态；J4 建版提示暂停且 0 调用 |
| `W30-07-01` | `M30-QA-001` | IV | `PASS` | `w30_gate.py` 实时 TS `6×2` 置换/宽窄词重放一致，旧值零复活 |
| `W30-07-02` | `M30-QA-001` | IV | `PASS_WITH_NOTE` | 源码/TS/HTTP 变体矩阵（普通/W28/W29/W30/J4 互斥）通过；**`frozen_cp311_cp313: "NOT_EXECUTED"`**（Stage 4 未授权隔离构建目录） |
| `W30-07-03` | `M30-QA-001` | IV | `PASS` | `llm_hits=0`、`tracing_hits=0`、`j4_reads=0`、`j4_writes=0`、`local_storage_writes=0` |
| `W30-07-04` | `M30-QA-001` | IV | `PASS` | `check_fixtures.py --mutations` `10/10`、`check_results.py --mutations` `17/17` 检出；三角色分离 R2 终审 `建议通过` |

## 3. 总目录计数变化（`planning/ISSUE_CATALOG.csv`）

- 收口前（`develop@64d4940`）：`DONE 167 / READY 0 / BACKLOG 0 / SUPERSEDED 1 / PLANNING_REVIEW 0 / REVIEW 1 / IN_PROGRESS 0 / BLOCKED 1`（共 170 项）
- 收口后（本 PR）：`DONE 174 / READY 0 / BACKLOG 0 / SUPERSEDED 1 / PLANNING_REVIEW 0 / REVIEW 1 / IN_PROGRESS 0 / BLOCKED 1`（**共 177 项**）
  - 维持 `REVIEW`：`M22-OPS-001`（发布 `main` 前须补干净 VM 覆盖/卸载往返与 GUI/UAC S7）
  - 维持 `BLOCKED`：`M23-QA-003`（S14 Windows 真机与实云对照，待独立批准候选、数据与费用范围）
  - 维持 `SUPERSEDED`：`M16-FE-002`

## 4. 只读基线与锁定规划快照不变性

本次 `W3` 收口严格保持以下受保护与只读文件零改动：
- `AGENTS.md`、`docs/00-ssot/**`、`docs/01-prd/30-Wave30-跨会决策与业务复习增量裁决-v1.0.md`、`docs/04-api/09-Wave30-Lineage-Coach-Contract-v0.1.md`
- `planning/ccr/CCR-034/W30.md`（`M30-GOV-001` 仍保持硬依赖 `M29-QA-002`）
- `planning/ccr/CCR-038/BASELINE.csv`
- `planning/progress/2026-12-30/wave30-contract/{FILES.csv,TASKS.csv,ACCEPTANCE.csv,REVIEW.md}`（保留 `CCR-038/APPROVAL.md` §2 Stage 1 规划快照指纹）
- 全部业务代码、测试与脚本（`backend/**`、`frontend/**`、`e2e/**`、`tools/**`）

## 5. 诚实边界与未授权事项

- **数据与环境边界**：
  - `synthetic_only: true`、`not_b3_holdout: true`、`real_user_data_linkage: "NONE"`（不计入 `CCR-030 B3` 真实留出评测）；
  - `frozen_cp311_cp313: "NOT_EXECUTED"`（`frozen_build_dir_not_authorized_in_stage4`，未获仓外隔离构建目录许可前未执行 PyInstaller 冻结构建）；
  - 本机双 Python 环境差异：`backend/.venv` 含 `soxr`/`pytest`（执行 `create_app` 探针与 pytest，2 条 `langgraph` 用例跳过），`E:\softWare\Python313\python.exe` 含 `langgraph`（执行真实 HTTP/LangGraph 矩阵）；PR #184 GitHub Linux Py3.11 CI run `52666441870` 全量 8/8 `SUCCESS`。
- **开关与 Schema 边界**：
  - `W28_AGENT_BUILD=false`、`W28_WATCH_RELAY_BUILD=false`、`W29_AUDIT_BUILD=false`、`W30_LINEAGE_BUILD=false` / `MC_W30_LINEAGE_BUILD` 未设置、`w29_audit_enabled=None`、`w30_lineage_enabled=None`（`main.py` 运行期默认均解析为 `False`，全部保持 `fail-closed`）；
  - 常规 SQLite `SCHEMA_VERSION = 8`（J4 隔离候选维持互斥与 27 号暂停保护，`j4_reads === 0`、`j4_writes === 0`）。
- **仍未获授权事项（`REAL` / `RELEASE` 仍为「不在本波」）**：
  - Wave 31（`OD-060` 研发影响与测试设计）契约规划/开工；
  - Wave 30 `cp311`/`cp313` 冻结构建隔离目录；
  - `CCR-026 T5`（「问本会 / 接着问」）；
  - 开启任何默认关闭开关、真实留出资料接入、`M23-QA-003`（S14）、合并 `main` 与正式发布。

## 6. 回滚方案

本 PR 为纯文档/台账变更；如需回退，直接 `git revert` 合并提交即可，对业务代码、运行开关与数据库零影响。
