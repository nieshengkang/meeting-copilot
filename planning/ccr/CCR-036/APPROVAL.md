# Wave29 Batch I 审批与范围锁定记录（M29-GOV-001）

> 本文件仅在隔离工作树 `F:/chongwu-projects/meeting-copilot-w29-b1`（分支 `feat/wave29-batch1`）内登记本次人工 CTO 已明示签审的 Wave 29 `OD-063` `Stage 1`（`Batch I`）范围。未列为「已批准」的项目一律保持未批准 / `BLOCKED`，严禁越批开工或修改受保护基线。

## 1. 授权元数据

- **审批人**：人工 CTO（会话内显式指令确认）
- **日期**：`2026-12-29`
- **原始授权原文**：`合并 PR #169（Wave 28 补强）与 PR #168（Wave 29 契约 v0.3）；开工 Wave 29 Batch I，请在合入后显式签审 OD-063（BASE、T36-1、T36-4、T36-5、T36-6、DEV-I）`
- **前置合并验证（`Stage 0`）**：
  - `PR #169`（Wave 28 三项补强，round-4 双 ABI 严格校验，CI 8/8 通过）已合入 `origin/develop`，合并提交 `8abcce33bedd0ec6d6c9bd81764115fa49c7d929`；
  - `PR #168`（Wave 29 `CCR-036` 契约 `v0.3`，适用 CI 全绿）已合入 `origin/develop`，合并提交 `fd1a6afb75d829843a9fdc88e2e02f568ff476f6`。
- **目标完整基线 SHA**：`fd1a6afb75d829843a9fdc88e2e02f568ff476f6`（`origin/develop`，由规划基线 `dba30fe59cca2aa2c0028902cf806cc190b447aa` 刷新）
- **隔离分支与工作树**：`feat/wave29-batch1` @ `F:/chongwu-projects/meeting-copilot-w29-b1`
- **主工作区保护**：`F:/chongwu-projects/meeting-copilot`（`feat/wave23-agent-trust-core@719b2b6e9f728c968ac45d76db1c480bcdc38eaa`）保持只读未改动
- **Schema 边界**：常规 `SCHEMA_VERSION = 8`（`backend/app/storage/database.py:16`），隔离 J4 候选显式启用 `v9`（`backend/app/storage/release_memory.py`）；Wave 29 Batch I **零 Schema 迁移、零数据库操作、零业务代码改动**。
- **默认开关状态**：`W28_AGENT_BUILD=false`、`W28_WATCH_RELAY_BUILD=false`、`W29_AUDIT_BUILD` 尚未引入（等效关闭，fail-closed）。
- **范围指纹（`HEAD = fd1a6afb75d829843a9fdc88e2e02f568ff476f6`）**：
  - `planning/progress/2026-12-29/wave29-contract/FILES.csv`：`3c544c743e9927c961cf27f7d798a7dcd5aace60a279a04767610f31d02325d8`
  - `planning/progress/2026-12-29/wave29-contract/ACCEPTANCE.csv`：`cad340cce11b953b9a687129febece47f75eae21fe30e7803332cdc75cd79eec`
  - `planning/progress/2026-12-29/wave29-contract/APPROVALS.csv`：`c56afa6b3cb1d276cc6eced3a3a39e1eaf6eed8b4a8f7edb21e49ff6f8609b45`
  - `planning/progress/2026-12-29/wave29-contract/TASKS.csv`：`b088f08d41a2439c16eee9fdd2d5a20eb9203efe2aad0bf7cd4a0a74d87c585d`
  - `planning/ccr/CCR-036-wave29-audit-counterexample-draft.md`：`7cc6355760283a71241fda4fd79c1c59c2c6877466a436ab2344e132dea53b91`
  - `planning/WAVE_29_PLAN.md`：`818f09d81af81b0befba6c1d3a89ca80111596e5bbc4ef4dcdc872cfd452793e`
  - `planning/ccr/CCR-036/AUDIT_HTTP.md`：`d02007357c8aae8e62b702a012e431f5b426a7e63827019fa59b6ef8ecfe6f11`
  - `planning/ccr/CCR-036/RULES_DSL.md`：`f7b18a1a2ced8f54274707bb98f3c3a45909f8a70affad523d20e3ea22fcbc86`
  - `planning/ccr/CCR-036/CARDS.md`：`b4afe84e6d911222d5cbf55a1094c71c9736b264613c5205b4547bc58b47b66a`
  - `planning/ccr/CCR-036/G-DOC.md`：`c4954936f4be3aca67e04b5c7df4d1c9c4db796c065c64adcb0aef25b1d13480`
  - `planning/ccr/CCR-034/COUNTERFACTUALS.csv`：`05290996211d8127477c7e349129db7d7e47d0aa784387892848e68162d2b87a`
  - `planning/ccr/CCR-034/W29.md`：`9bdd4bc9dbcadb5956e312478630ddbf02d2234c06448d602c9d616634b1cecf`

## 2. 逐项签审状态（`OD-063`）

| 项目 | 阶段 | 类型 | 内容 | 状态 | 授权依据 / 说明 |
|---|---|---|---|---|---|
| `S` | Stage 0 | 方案选择 | `OD-058`（`D05`～`D06` 全 A） | **已确认** | 2026-12-28 人工确认方向 |
| `PR169` | Stage 0 | 前置补强 | Wave 28 三项补强 PR #169 合入 `develop` | **已合入** | 2026-12-29 merge `8abcce33bedd0ec6d6c9bd81764115fa49c7d929` |
| `PR168` | Stage 0 | 契约基线 | Wave 29 `CCR-036 v0.3` PR #168 合入 `develop` | **已合入** | 2026-12-29 merge `fd1a6afb75d829843a9fdc88e2e02f568ff476f6` |
| `BASE` | Stage 1 | 目标基线 | `origin/develop@fd1a6afb75d829843a9fdc88e2e02f568ff476f6` | **已批准** | 2026-12-29 显式签审，并刷新 `frontend/vite.config.ts` blob 为 `f0e6ff3252467777037e3193ade831edb7e8ac23` |
| `T36-1` | Stage 1 | 技术取舍 | 方案 A：三角色身份（`old_doc / meeting / new_doc`）与同库版本隔离 | **已批准** | 2026-12-29 显式签审，严禁同文件覆盖推断版本先后 |
| `T36-4` | Stage 1 | 技术取舍 | 方案 A：条款六维拆分与弱线索预算（`MAX_WEAK_CLUES = 3`）规则定义 | **已批准** | 2026-12-29 显式签审（仅规则定义；TS 业务实现仍须 `DEV-III` 授权） |
| `T36-5` | Stage 1 | 技术取舍 | 方案 A：受限规则 DSL 白名单与 126 格金标规则定义 | **已批准** | 2026-12-29 显式签审（仅规则定义；TS 业务实现仍须 `DEV-III` 授权） |
| `T36-6` | Stage 1 | 技术取舍 | 方案 A：四批实施、36 条验收与一键回退 | **已批准** | 2026-12-29 显式签审 |
| `DEV-I` | Stage 1 | 开发许可 | `M29-GOV-001`、`M29-QA-001`（6 个新文件，零业务代码） | **已批准** | 2026-12-29 显式签审，仅限基线记录、合成夹具、独立金标与变异检测脚本 |
| `G1` | Stage 2 | G-DOC | 产品增量裁决与 `AGENTS.md` §6 索引 | **已批准** | 2026-12-29 显式签审（Batch I 独审「建议通过」后授权于 Batch II 分支同步） |
| `G2` | Stage 2 | G-DOC | 共享技术与测试契约（`01/08/README/07-testing`） | **已批准** | 2026-12-29 显式签审（Batch I 独审「建议通过」后授权于 Batch II 分支同步） |
| `T36-2` | Stage 2 | 技术取舍 | `audit` 后端图与人审分流 | **已批准** | 2026-12-29 显式签审 |
| `T36-3` | Stage 2 | 技术取舍 | `w29.1` 能力位与三角色契约 | **已批准** | 2026-12-29 显式签审 |
| `DEV-II` | Stage 2 | 开发许可 | `M29-FE-001`、`M29-BE-001` | **已批准** | 2026-12-29 显式签审，默认开关保持关闭（`fail-closed`） |
| `DEV-III` | Stage 3 | 开发许可 | `M29-FE-002`、`M29-FE-003`、`M29-FE-004` | **已批准** | 2026-12-29 显式签审（Batch II 第二轮独审「建议通过」后放行） |
| `DEV-IV` | Stage 4 | 开发许可 | `M29-FE-005`、`M29-QA-002` | **已批准** | 2026-12-29 显式签审（Batch III 复审「建议通过」且 `BATCH3_REVIEW.md` 已归档；`U4` 继续留待 Wave 29.5） |
| `REAL` | 不在范围 | 后续权限 | 真实留出资料、S14、生产开关启用、合并 `main` 与发布 | **未授权** | 严禁触达 |

## 3. 固化的业务规则与硬约束（`T36-1` / `T36-4` / `T36-5`）

1. **三角色互斥（`T36-1`）**：同库（`enabled === true`、`is_mock !== true`）两份不同 `doc_id`（`old_doc.doc_id !== new_doc.doc_id`）+ 1 场已结束 `live` 真实会议（`status === "ended"`、`source_mode === "live"`、`is_mock !== true`、`utterance_count >= 1`）。任一缺失、跨库、禁用、模拟、同文件覆盖或超预算（6,000 句 / 240,000 转写字符 / 400 文档块 / 600,000 总字符）整体阻断，严禁推断版本先后或生成半份报告。
2. **六维条款与弱线索预算（`T36-4`）**：封闭六维（`subject` / `action` / `condition` / `metric` / `polarity` / `sequence`）；`24:58 + 25:14` 成对支持 15/30 分钟对象差异，`25:47` 支持先查支付，`26:02` 仅证待补（`pending`）；原文仅有「并释放库存」时 `sequence.immediacy` 必须为 `"unspecified"`；`MAX_WEAK_CLUES = 3` 且与直接旧值严格隔离；相反极性或冲突版本输出 `conflict`，不擅自确立唯一旧值。
3. **受限 DSL 与未确认前提（`T36-5`）**：封闭 AST 白名单（时间单位仅 `s`/`min`、比较符仅 `lt`/`lte`/`eq`/`gte`/`gt`、计时起点仅显式 `"order_created"`、订单类仅 `normal`/`seckill`/`stock`、支付态仅 `unpaid_confirmed`/`paid`/`payment_unknown`），零 `eval`/`new Function`/文档脚本。未写明边界等号、存量过渡或时限优先级时返回 `missing_condition`，不得据原型直接立业务断言；输出严格分离「严格结果 / 假设试算 / 缺失条件」三列，假设试算严禁流入直接证据或可判定事实。
4. **共享文件单写手串行**：`FILES.csv` 全部 41 条记录无同批并发写手；`frontend/src/agent/registry.ts` 按 `M29-FE-001 → M29-FE-003` 跨批串行交接。

## 4. `dba30fe` → `fd1a6af` 授权共享文件 Blob 刷新核对

- 全部 13 个 `限域修改` 共享文件中，**仅 1 个文件**因合入 `PR #169` 发生 blob 变更：
  - `frontend/vite.config.ts`：`75930c4732dead49a13fc9f0a9585425f8645d76` → **`f0e6ff3252467777037e3193ade831edb7e8ac23`**
- 其余 12 个共享文件 blob 与 `planning/progress/2026-12-29/wave29-contract/FILES.csv` 完全一致（逐项记录见 [BASELINE.csv](BASELINE.csv)）。

## 5. 禁止范围、台账边界与回退规则

- **本批严格限定 6 个新文件**：`planning/ccr/CCR-036/APPROVAL.md`、`planning/ccr/CCR-036/BASELINE.csv`、`e2e/fixtures/w29/materials.json`、`e2e/fixtures/w29/transcript.jsonl`、`tools/eval/w29/gold/counterfactuals_126.json`、`tools/eval/w29/check_fixtures.py`。
- **严禁触碰**：一切业务源码（`backend/app/**`、`frontend/**`、`e2e/*.py` 门禁除外）、受保护基线文档（`AGENTS.md`、`WORK_STATE.md`、`docs/**`）、正式 `planning/ISSUE_CATALOG.csv`、规划包只读契约文件（`planning/OPEN_DECISIONS.md`、`planning/progress/2026-12-29/wave29-contract/APPROVALS.csv` 拟待 Batch I 独立评审与合并时统一同步）、真实用户库与主工作区 `F:/chongwu-projects/meeting-copilot`。
- **诚实边界**：Wave 29 全部 126 格、原话夹具与变异检测均属合成工程验证，**不计入 `CCR-030 B3` / `B3_HOLDOUT_PLAN.md` 真实留出质量评测**。
- **回退**：仅撤回 `feat/wave29-batch1` 上本批 6 个新增文件即可无损回退，主仓库、`develop` 与 SQLite Schema 零影响。

## 6. Stage 2 独立签审（2026-12-29）

- **授权原文**：`推送 feat/wave29-batch1 开 PR 合入 develop（并同步 planning/OPEN_DECISIONS.md 与 APPROVALS.csv 台账）   签审 Stage 2（G1、G2、T36-2、T36-3、DEV-II） 以开工 Batch II（M29-FE-001、M29-BE-001）`
- **前置满足**：Wave 29 Batch I 第二轮独立只读复核结论为 **`建议通过`**（`check_fixtures.py --mutations` `12/12` 全检出、跨平台 LF/CRLF PASS、架构门禁 `5/5` 零违规）。
- **已放行**：`G1`、`G2`、`T36-2`、`T36-3`、`DEV-II`（`M29-FE-001`、`M29-BE-001`）；`DEV-III`、`DEV-IV`、`REAL` 仍保持未授权。

## 7. Stage 3 独立签审（2026-12-29）

- **授权原文**：`签审 Stage 3（DEV-III） 以开工 Batch III（M29-FE-002、M29-FE-003、M29-FE-004）`
- **前置满足**：Wave 29 Batch II（`feat/wave29-batch2@2a27ef3`）第二轮独立只读复核结论为 **`建议通过`**（架构 `5/5`、`cp313-candidate` `42 passed`、`cp311-candidate` `7 passed`、前端 `typecheck` / `17 passed` / `build` 全绿、Vite 互斥校验通过），且 Stage 1 已签审 `T36-4`/`T36-5` 规则定义。
- **已放行**：`DEV-III`（`M29-FE-002`、`M29-FE-003`、`M29-FE-004`，共 12 个文件，`registry.ts` 承接 `M29-FE-001` 串行交接）；`DEV-IV`、`REAL` 仍保持未授权。

## 8. Stage 4 独立签审（2026-12-29）

- **授权原文**：`提交 feat/wave29-batch3 上的本轮修复；签审 Wave 29 Stage 4（DEV-IV）开工 Batch IV（M29-FE-005、M29-QA-002），U4 继续留待 Wave 29.5。  （归档 Batch III 独审报告再开 Batch IV）`
- **前置满足**：
  - Wave 29 Batch III 修复提交（`dcd8859`，`B3-H1/H2/M1/L1` 及 `U1/U2/U3`；`C1～C4` 全 A）经独立只读复审第二轮结论为 **`建议通过`**（0/0/0/0）；
  - 独审报告已先归档于 `planning/progress/2026-12-29/wave29-contract/BATCH3_REVIEW.md`（基线 `afd6f8450592db0236e944f9f5294ff033bafd8f`）。
- **已放行**：`DEV-IV`（`M29-FE-005`、`M29-QA-002`，严格限定 6 个新增文件：`frontend/src/agent/AgendaDraft.ts`、`frontend/src/agent/CounterExample.tsx`、`frontend/tests/m29-fe-005.test.tsx`、`tools/eval/w29/verify/check_isolation.py`、`tools/eval/w29/verify/check_results.py`、`e2e/w29_gate.py`）。
- **延后与禁止边界**：`U4`（`backend/app/agent/runner.py`）继续留待 Wave 29.5 处理；`M29-QA-002` 期间零修改既有业务源码，且须非实现者独立复核；`W29_AUDIT_BUILD` 与后端 `w29_audit_enabled` 默认保持关闭；`REAL`（真实留出资料、S14、生产开关启用、合并 `main` 与发布）仍未授权。
