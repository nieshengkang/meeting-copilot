# Wave 31 审批、基线冻结与 Stage 5 收口记录（M31-GOV-001 / OD-066）

> §1～§2 为 `M31-GOV-001`（PR #187 → `develop@509bcb0`）冻结的 Stage 0/1 基线与 `HEAD = 1dd371b` 只读快照指纹（规划只读五表 `BASELINE.csv`/`FILES.csv`/`TASKS.csv`/`ACCEPTANCE.csv`/`REVIEW.md` 与 `CCR-034/W31.md` 至今未改）；Stage 5 W3 收口同步更新 `wave31-contract/APPROVALS.csv` 与本表 §3 签审及交付结果。未列入本波的 `REAL` / `RELEASE` 及 `T5` / `OD-031`/`032`/`035`/`041`/`042` 仍保持暂停或 `OPEN`。

## 1. 基线、授权原文与工作区元数据

- **审批人**：人工 CTO（会话内一次性 A 类授权 + 四项确认回复）
- **日期**：`2026-12-30`
- **人工 CTO 一次性授权原文（逐字引用）**：`需要我人工授权的都按照你推荐的方案来，直接推进后续工作。`
- **会话确认细则（2026-12-30）**：
  - **A1（推进范围）**：合入 `PR #186` 并按推荐全 A 推进完成 Wave 31（`OD-066` / `CCR-039` Batch I–IV + Stage 5 W3 收口）；`CCR-026 T5` 与 `OD-031`/`OD-032`/`OD-035` 按推荐维持暂缓/`OPEN`。
  - **A2（B 类红线与隔离冻结构建）**：B 类动作全部暂停不执行（不调实云/真机、不采购证书 `OD-042`、不开更新源 `OD-041`、不合 `main`/打 tag/发 Release、不启用默认开关、不恢复备份或迁移真库），另允许本机零费用的仓外隔离 `cp311`/`cp313` 冻结构建校验（`FROZEN-W31`）。
  - **A3（合入 `develop` 授权）**：每批独立只读评审 `0 Blocking / 0 High` 且 GitHub PR CI 全绿后，允许合入 `develop` 以连续推进后续批次（严禁合入 `main`）。
  - **A4（并发上限）**：限制最多 3 个子智能体并发。
- **代码集成基线（`BASE`）**：`9f3cfaecabbf77bbe4a07b96afc4864be59f63ab`（`PR #185` 合入 `origin/develop`，Wave 30 W3 收口）
- **规划落盘基线（`HEAD`）**：`1dd371bdb6f19d4302f88416d58a470e0e504eb2`（`PR #186` 合入 `origin/develop`，CI run `52684913673` 全部 5 项适用检查 `SUCCESS`、3 项未涉及模块 `SKIPPED`；代码树 `backend/`、`frontend/`、`e2e/`、`tools/` 与 `9f3cfae` 零差异）
- **隔离分支与工作树**：`feat/wave31-batch1` @ `F:/chongwu-projects/meeting-copilot-w31-b1`
- **主工作区保护**：`F:/chongwu-projects/meeting-copilot`（`feat/wave23-agent-trust-core@719b2b6`，`git status -s` 维持 69 行）保持只读未改动
- **前置证据核验**：
  - `M30-QA-001`：`planning/ISSUE_CATALOG.csv`（177 条记录，含表头 178 行）状态 **`DONE`**；Wave 30 `W3_CLOSEOUT_REVIEW.md` 28 项验收 `27 PASS + 1 PASS_WITH_NOTE`，`10/10` 夹具变异 + `17/17` 结果变异通过；
  - `planning/ccr/CCR-034/W31.md`：只读未改（blob `6d701af979a363f260a7a8a38c2a7ffef71f9aee`），`M31-GOV-001` 既有硬依赖保持 `M30-QA-001`；
  - 候选号碰撞检查：`M31-GOV-001`、`M31-FE-001`、`M31-DESK-001`、`M31-BE-001`、`M31-FE-002`、`M31-FE-003`、`M31-INT-001`、`M31-QA-001` 在 `planning/ISSUE_CATALOG.csv` 中命中数为 **`0`**（无碰撞）。
- **默认开关与 Schema 边界**：`W28_AGENT_BUILD=false`、`W28_WATCH_RELAY_BUILD=false`、`W29_AUDIT_BUILD=false`、`W30_LINEAGE_BUILD=false`、`W31_VALIDATION_BUILD` / `W31_LOCAL_FILES_BUILD` / `MC_W31_VALIDATION_BUILD` 尚未引入（等效关闭，`fail-closed`）；常规 SQLite `SCHEMA_VERSION = 8`，隔离 J4 候选 `v9` 仍受 27 号裁决暂停写库；Batch I **零业务代码、零保护基线修改、零 Schema 迁移、零数据库操作、零 `main` 合并/发布**。

## 2. 契约、前驱与只读五表指纹（`HEAD = 1dd371bdb6f19d4302f88416d58a470e0e504eb2`）

> `SHA-256` 均基于 `git cat-file -p HEAD:<path>` 原始 UTF-8 LF 字节流计算，避免 Windows CRLF 检出差异。

| 路径 | Git Blob | SHA-256 |
|---|---|---|
| `docs/01-prd/27-会后评审质量与内测保护增量裁决-v1.0.md` | `8e6e2f04625f7e67624a4672066b5a095f17b440` | `2fead85c88c24c3b1f52468de4228c1a468f9cbe876d621f74eafc8cc4119979` |
| `docs/01-prd/28-Wave28-32小聆Agent方案增量裁决-v1.0.md` | `8b0fa1f6df9488be47e9f3955f8976f95ce21765` | `41baa2998af6d76f9d3e80493b7b9a7b671b3d65d85331e9bab3a49c517e7923` |
| `docs/01-prd/30-Wave30-跨会决策与业务复习增量裁决-v1.0.md` | `cb815fed0fb739720eeaea4fcd1548dd0051ba59` | `63e5625b8bd79c816212a2f543effd811e49116e5efad2970e3e3674b7e8073b` |
| `docs/04-api/07-Wave28-Prepare-Contract-v0.1.md` | `732f2c56702316c898d3969e27f3ef60fb3e76c6` | `404aec31707f5dfc09b6d2abc7b5e8894d885f50b9db1b8a49c04a46b681c311` |
| `docs/04-api/08-Wave29-Audit-Counterexample-Contract-v0.1.md` | `169288ce51a3d3ec2953c48c9221f5f593f25382` | `e60bd397b75afe5424145f250966393d203cb76a94ce2bc8846ee94d4deb764a` |
| `docs/04-api/09-Wave30-Lineage-Coach-Contract-v0.1.md` | `05eb9fc5be2a921cf7881392be7ccf69149fb13e` | `1f612344464829192705040def11a82a98ae7cf8a5e4e7c5b243e9def8e8a2d9` |
| `planning/ccr/CCR-034/W31.md` | `6d701af979a363f260a7a8a38c2a7ffef71f9aee` | `37dcafe1eb24caf849e276b16b6669f7eb66aaa8d6866e9121444385bec96621` |
| `planning/ccr/CCR-038/APPROVAL.md` | `92af27f2c10a59f5ca59e94eb248eadad69bf7c2` | `b4ad707bf22c1272ae43b9eea36ccc22b526a0683aa60e1644b843b635a97490` |
| `planning/progress/2026-12-30/wave30/W3_CLOSEOUT_REVIEW.md` | `10d1dcbfc50f46723eb57ebfddc8817bb808bf6c` | `c105b11f3f551f9f605c718137d7c9d8f08cab9ae8d21f2b0214c5b32b8b7797` |
| `planning/progress/2026-12-30/wave30-contract/APPROVALS.csv` | `fdef092783d2c4c27c0f69339e62a8fc2be6bd56` | `84d2cab046b216bfb7a21dbf36d906a3f75dd3101f89fe491a468b8671bab09e` |
| `planning/WAVE_31_PLAN.md` | `073d628352533cd0f4d94a1565aa3df0c1aa61ff` | `32d4e6efebc6dd2daa2a9283873f3f3e9b2fbaa325cfda46f604fa33037b316f` |
| `planning/ccr/CCR-039-wave31-impact-checks-draft.md` | `107b00cf2a2842a13f06dfdcec716730db783d1b` | `b2db08abf443521b5a7b1a790bb94db56e954092d78785190ce47c69f5086ec7` |
| `planning/ccr/CCR-039/VALIDATION_HTTP.md` | `a013665d1e232fd33d1d5c7337982da0fa85a6a2` | `fa5353432ad482f5c05f30cfd87b665e4036ae4babb60d4a469db861ae372cc2` |
| `planning/ccr/CCR-039/DESKTOP_MATERIAL_AND_CHECKS.md` | `66c37c804087ad69e40420c082671a0af20cb0e5` | `28ae5ef7853d3e649e91d176107d20d93ac33cce09a8ba07e761688f782b9894` |
| `planning/ccr/CCR-039/G-DOC.md` | `31b0cd1c95d632e8de66a0b1ba0f425665529f28` | `85e8071bc2a5f0bb96145e4ab640bb85e035e83283f4d6c00dd0aa06f5689ae3` |
| `planning/ccr/CCR-039/CARDS.md` | `12cea5b54b8716ab4f9a281c518b37450ec358ee` | `53b61a5ace75779402f98f37b3539b90bace2d3bd13e08a06ac540f1bcf07ab3` |
| `planning/progress/2026-12-30/wave31-contract/APPROVALS.csv` | `a1f72174503987501dd312404da9a2fd6437231d` | `61b1e999b597097fbe294c64918f1c998d6e4e68ecb9e62c3430f876bcf2a842` |
| `planning/progress/2026-12-30/wave31-contract/FILES.csv` | `c97592b473dc20b28a27da38de35ba778fde7418` | `d5c2ee28dc185bf066c6a00af9339240ffe759979a6b18dd5150ce9b9cb47d23` |
| `planning/progress/2026-12-30/wave31-contract/TASKS.csv` | `4ff507b6d35173e29b6739e4bb6e2f21cb3ef21a` | `75560ae1771866372ae4d888c144ac23b131ac2161cb7be3c300f3e126bd7cff` |
| `planning/progress/2026-12-30/wave31-contract/ACCEPTANCE.csv` | `6bfcbc86ca78b8d2c9acd6eb5dc5994fe7a192a0` | `65bf50b2cc50d1e2c00a5a3e119c0657af5cca1362c71ee5142f670caa71977c` |
| `planning/progress/2026-12-30/wave31-contract/REVIEW.md` | `245d7e92bbfbbcf525f01f9a07224b9a7288b669` | `712701f696274a1ece840116e3d1acdef4c4817a6e34b76b24a3edd0e658502a` |

## 3. 逐项签审状态表（`OD-066` 21 项完整对照）

> 21 项清单镜像自 `wave31-contract/APPROVALS.csv`（§2 规划快照指纹仍锁定 `1dd371b`；Stage 5 收口已同步 `APPROVALS.csv` 与本表 §3 签审状态，而 `BASELINE.csv`、`FILES.csv`、`TASKS.csv`、`ACCEPTANCE.csv`、`REVIEW.md` 与 `CCR-034/W31.md` 保持只读未改）。Stage 0～5 共 19 项已确认/已批准并随 PR #186～#190 合入 `develop@fe59898`；`REAL` 与 `RELEASE` 为 B 类暂停项，仍为 **`不在本波`**。

| 项目 | 阶段 | 类型 | 内容 | 状态 | 签审人 / 日期 | 范围指纹 / 说明 |
|---|---|---|---|---|---|---|
| `S` | Stage 0 | 方案选择 | `OD-060`（`D09`～`D10` 全 A） | **已确认** | 人工 CTO / `2026-12-28` | 28 号裁决与 `CCR-034` |
| `BASE` | Stage 1 | 目标基线 | `origin/develop@9f3cfaecabbf77bbe4a07b96afc4864be59f63ab`（规划落盘 `1dd371b`，代码树零差异，19 个共享文件 blob 见 `BASELINE.csv`） | **已批准** | 人工 CTO / `2026-12-30` | `9f3cfae` / PR #186 → `1dd371b`（CI `52684913673`） |
| `T39-1` | Stage 1 | 技术取舍 | 方案 A：四要素可判定用例、同目的去重、双率分离与反例双向定位（规则定义） | **已批准（A）** | 人工 CTO / `2026-12-30` | 逐字授权「`需要我人工授权的都按照你推荐的方案来，直接推进后续工作。`」· 已随 Batch II–III 落地 |
| `T39-2` | Stage 1 | 技术取舍 | 方案 A：受控桌面只读文件代理、`W31_LOCAL_FILES_BUILD` 独立专包与 14 类必拒矩阵（规则定义） | **已批准（A）** | 人工 CTO / `2026-12-30` | 浮窗零桥接 / `RESIDUAL_LIMIT` 明示 · 已随 Batch II 落地 |
| `T39-5` | Stage 1 | 技术取舍 | 方案 A：研发影响双层呈现、注释/同名弱提示降级与 `v4` 全程联动（规则定义） | **已批准（A）** | 人工 CTO / `2026-12-30` | 代码不证生产调用 · 已随 Batch III–IV 落地 |
| `T39-6` | Stage 1 | 技术取舍 | 方案 A：四批无环交付、44 路径零多写手、32 条验收与一键回退 | **已批准（A）** | 人工 CTO / `2026-12-30` | `CCR-034/W31.md` 只读不改 · 8/8 收口 |
| `DEV-I` | Stage 1 | 实施 | `M31-GOV-001`（仅限生成 `CCR-039/APPROVAL.md` 与 `BASELINE.csv`） | **已批准** | 人工 CTO / `2026-12-30` | PR #187 → `509bcb0`（CI `52691798036` 5/5 适用项 `SUCCESS`；独审 `建议通过` `0B/0H/0M/2L`） |
| `G1` | Stage 2 | 保护基线 | 新增 `docs/01-prd/31-Wave31` 增量裁决与 `AGENTS.md` §6 索引行 | **已批准** | 人工 CTO / `2026-12-30` | PR #188 → `98e657c` |
| `G2` | Stage 2 | 保护基线 | 更新 `01-Local-Core`、新增 `10-Wave31` 合同、更新 README 与 `07-testing` | **已批准** | 人工 CTO / `2026-12-30` | PR #188 → `98e657c` |
| `G3` | Stage 2 | 保护基线与壳层 | 桌面文件桥 4 条封闭 IPC、三层主窗独占与沙箱 Preload 合同 | **已批准** | 人工 CTO / `2026-12-30` | PR #188 → `98e657c` |
| `T39-3` | Stage 2 | 技术取舍 | 方案 A：后端复用共用单锁 Runner 接入 `kind="validation"` 与零代码/零路径守卫 | **已批准（A）** | 人工 CTO / `2026-12-30` | PR #188 → `98e657c`（禁代码/路径/`grantId` 进后端） |
| `T39-4` | Stage 2 | 技术取舍 | 方案 A：`w31.1` 能力契约、双端独立编译门禁与向后兼容矩阵 | **已批准（A）** | 人工 CTO / `2026-12-30` | PR #188 → `98e657c`（开关默认关闭且与 J4 互斥） |
| `DESK-W31` | Stage 2 | 文件 | `M31-DESK-001` 的 5 个桌面壳层限域修改文件与 2 个新增桌面模块 | **已批准** | 人工 CTO / `2026-12-30` | PR #188 → `98e657c`（禁触 `secretStore`/`backendManager`/`splash.html`） |
| `APP-W31` | Stage 2 | 文件 | `backend/app/main.py` 限 Agent 启动装配注入 `w31_validation_enabled` | **已批准** | 人工 CTO / `2026-12-30` | PR #188 → `98e657c`（前驱 blob `7b0501cd68776cddd921f99640926e9e739832f4`） |
| `DEV-II` | Stage 2 | 实施 | `M31-FE-001`、`M31-DESK-001`、`M31-BE-001` 三卡并行（零共享文件） | **已批准** | 人工 CTO / `2026-12-30` | PR #188 → `98e657c`（CI `52700898978` 8/8 `SUCCESS`；独审 `建议通过` `0B/0H/0M/2L`） |
| `DEV-III` | Stage 3 | 实施 | `M31-FE-002`、`M31-FE-003` 并行（6 个纯新文件零共享） | **已批准** | 人工 CTO / `2026-12-30` | PR #189 → `1ba171d`（CI `52707900801` 5/5 适用项 `SUCCESS`；R2 独审 `建议通过` `0B/0H/0M/3L`） |
| `DEV-IV` | Stage 4 | 实施 | `M31-INT-001` → `M31-QA-001`（非实现者独立验收） | **已批准** | 人工 CTO / `2026-12-30` | PR #190 → `fe59898`（CI `52724331782` 8/8 `SUCCESS`；终审 `建议通过` `0B/0H/0M/4L`；`12/12` 夹具变异 + `29/29` 结果变异；合成结果不冒充真实留出） |
| `FROZEN-W31` | Stage 4 | 隔离冻结构建 | 仓外隔离目录（`F:/chongwu-projects/_w31_frozen_iso`）补跑 Wave 31 `cp311`/`cp313` 冻结构建变体矩阵（本机零费用） | **已批准并执行（部分完成）** | 人工 CTO / `2026-12-30` | `cp313 PASS`（3+1 变体通过）；`cp311` 因缺离线依赖（`PyInstaller/langgraph/fastapi/uvicorn`）诚实标 **`NOT_EXECUTED`**（已随 PR #190 取证验证，临时构建产物限于仓外目录且不入仓库） |
| `MERGE` | Stage 5 | 合入 | 指定 PR 逐批合入 `develop`（不含默认开启或发布 `main`） | **已批准（A3 授权）** | 人工 CTO / `2026-12-30` | PR #186 `1dd371b`、#187 `509bcb0`、#188 `98e657c`、#189 `1ba171d`、#190 `fe59898` 均在独审 `0B/0H` 与 CI 全绿后合入 `develop`；W3 台账收口后不发布 `main` |
| `REAL` | 独立 | 真实验收 | 真实代码仓库、真实留出资料、设备、云端、人员与 `S14`（`M23-QA-003`） | **不在本波（B 类暂停）** | — | 禁止实云/真机/真实资料 |
| `RELEASE` | 独立 | 启用与发行 | 生产启用、证书采购（`OD-042`）、更新源（`OD-041`）、`main` 合并与发布 | **不在本波（B 类暂停）** | — | 严禁开启开关、打 tag 或合并 `main` |

## 4. 固化的技术与业务边界（`T39-1` / `T39-2` / `T39-5` / `T39-6`）

1. **`T39-1` 四要素可判定用例、同目的去重与双率分离**：保持 `clauses.ts`、`compare.ts`、`evaluate.ts`、`scenarios.ts`、`CounterExample.tsx`、`AuditView.tsx`、`snapshot.ts`、`AgendaDraft.ts` 完全只读；封闭分类 `positive | boundary | exception | pending`，两分判定态 `determinable | pending_supplement`，全部用例固定 `executionStatus='not_executed'`（严禁写入「测试通过 / 已执行」）；仅直接证据齐全且无极性冲突可判 `determinable`（禁 `weakClues`/`assumed`）；五条基准样例在补齐证据下为 `3` 可判定 / `2` 待补且随前提删除动态变化；同目的去重并分开报告可判定率与四要素齐全率，空集判失败。
2. **`T39-2` 受控桌面只读文件代理与 14 类必拒矩阵**：独立编译开关 `W31_LOCAL_FILES_BUILD`（默认 `false`、与 J4 互斥），仅 `createMainWindow` 挂载 `w31MaterialPreload.js`（浮窗/启动窗零文件桥）；4 条封闭 IPC（`w31:material-pick/authorize/match/revoke`，单请求 `<= 8,192 B`，渲染层零路径入参），硬配额 `5` 文件 / `256 KiB` / `1 MiB` / `.ts,.tsx,.js,.py,.java`；14 类必拒矩阵（`DRIVE_FIXED` 与 Win32 `FILE_ATTRIBUTE_HIDDEN` 在零原生依赖/零子进程红线下诚实标 `RESIDUAL_LIMIT / NOT_ENFORCED_WITHOUT_NATIVE_API`；带词边界私钥正则不误杀 `task-id`/`disk-usage`）；`powerMonitor` `lock-screen`/`suspend` 全量撤销。
3. **`T39-5` 研发影响双层呈现与 `v4` 联动**：`timeout_constant`/`payment_status_query`/`inventory_release` 并列呈现规则依据、看到了什么（`displayName` + 行号 + `<= 7` 行片段）、还要验证什么；注释/字符串命中或同名无关文件一律降级为弱提示/未定位；无代码权限时展示纯业务检查清单；`ValidationFlow` 全程锁定 `v4`（禁退回 `v3`），撤权/换版/`stale` 立即清空片段。
4. **`T39-6` 四批无环交付与 44 唯一路径**：8 卡 / 4 批 / `82` 人时（关键路径 `54` 人时）/ `32` 条验收（全 `NOT_EXECUTED`）/ `44` 条写入记录 = `44` 个唯一路径（0 跨批多写手路径）；`CCR-034/W31.md` 只读且 `M31-GOV-001` 原硬依赖保持 `M30-QA-001`。

## 5. `W31-01-01 .. W31-01-04` 逐条实测结果与执行命令

| 验收 ID | 正/负例场景 | 实测结果 | 状态 |
|---|---|---|---|
| `W31-01-01` | 正例：`OD-066 Stage 1` 7 项签审完整、8 候选卡全部 `BLOCKED`；负例 `01a` 撤销 `T39-1` 审批、`01b` 提前将 `M31-FE-001` 改为 `READY` | 正例 `errors=[]`；`01a` 报 `W31-01-01:missing_stage1_approval:T39-1`；`01b` 报 `W31-01-01:premature_non_blocked:M31-FE-001` | **PASS** |
| `W31-01-02` | 正例：`BASELINE.csv` 44 行（19 `BLOB_LOCKED` + 25 `ABSENT_VERIFIED`）精确匹配 `9f3cfae`/`1dd371b` 且 0 重复写手；负例 `02a` 制造重复写手、`02b` 篡改 `vite.config.ts` blob | 正例 `errors=[]`；`02a` 报 `W31-01-02:duplicate_writer:frontend/electron/preload.ts`（含 `files_count:45`、`split_mismatch:20/25`）；`02b` 报 `W31-01-02:blob_mismatch:frontend/vite.config.ts` | **PASS** |
| `W31-01-03` | 正例：无 `storage/**`、无目录扫描/代码进后端、默认开关全关；负例 `03a` 注入 `backend/app/storage/database.py`、`03b` 允许目录扫描/代码进后端 | 正例 `errors=[]`；`03a` 报 `W31-01-03:forbidden_storage_path:backend/app/storage/database.py`；`03b` 报 `W31-01-03:forbidden_dir_or_code_to_backend` | **PASS** |
| `W31-01-04` | 正例：8 卡 / 4 批 / 82h / 32 条验收 / DAG 无环、`CCR-034/W31.md` 未改且 `M31-GOV-001` 硬依赖保持 `M30-QA-001`（`DONE`）、`ISSUE_CATALOG` 零碰撞；负例 `04a` 注入依赖环、`04b` 篡改 `M31-GOV-001` 依赖与 `CCR-034/W31.md` | 正例 `errors=[]`；`04a` 报 `W31-01-04:dependency_cycle:...`；`04b` 报 `W31-01-04:gov_dep_or_w31_modified` | **PASS** |

- **执行命令与退出码**：
  - `git -C F:\chongwu-projects\meeting-copilot-w31-b1 rev-parse HEAD` → `1dd371bdb6f19d4302f88416d58a470e0e504eb2`（exit `0`）
  - `python -X utf8 tools/check-architecture.py` → `Architecture gate PASSED: 5 checked rule(s), 0 skipped, 0 violations.`（exit `0`）
  - `python -X utf8 <scratch>/m31_gov_001_verify.py`（SHA-256 `173b7ab2bbdcd7026462e5cfa23b12b956923b5e3024249f4790d4beca775638`；起草侧一次性内存 G0 校验脚本，未入仓，可复核范围以独立评审员重算为准）→ `POSITIVE 1/1, NEGATIVE 8/8 CAUGHT, WHITELIST_ONLY 2 FILES, BOM_CLEAN_AND_LF_ONLY: PASS, MAIN_WORKSPACE 69 LINES: PASS`（exit `0`）

## 6. 台账同步、回退与诚实边界

- **台账说明**：Batch I 仅新增 `planning/ccr/CCR-039/APPROVAL.md` 与 `planning/ccr/CCR-039/BASELINE.csv`；Stage 5 W3 收口同步更新 `WORK_STATE.md`（`v116.0`）、`planning/OPEN_DECISIONS.md`（`OD-066 CLOSED`）、`planning/ISSUE_CATALOG.csv`（追加 `M31-*` 8 卡 `DONE`）、`planning/BLOCKED_QUEUE.md`、`planning/progress/2026-12-30/wave31-contract/APPROVALS.csv`、本文件 §3 及新增 `planning/progress/2026-12-30/wave31/W3_CLOSEOUT_REVIEW.md`；**保持** `CCR-034/W31.md`、`BASELINE.csv`、`FILES.csv`、`TASKS.csv`、`ACCEPTANCE.csv`、`REVIEW.md` 与 §2 Stage 1 规划指纹表只读未改。
- **回退**：保持 `MC_W31_VALIDATION_BUILD=false`、`W31_VALIDATION_BUILD=false`、`W31_LOCAL_FILES_BUILD=false` 即关闭全部 Wave 31 运行路径；代码与台账回退可按 PR #190 → #186 逆序 `git revert`，零 Schema 与历史数据影响。
- **诚实边界**：Wave 31 全部 5 条样例、3 份合成片段、14 类拒绝矩阵与伪造提权输入均为合成工程验证（`synthetic_only: true`、`not_b3_holdout: true`、`real_user_data_linkage: "NONE"`）；`FROZEN-W31` 仓外隔离构建中 `cp313` 通过、`cp311` 因缺离线依赖包诚实标 `NOT_EXECUTED`；`DRIVE_FIXED` 与 Win32 `FILE_ATTRIBUTE_HIDDEN` 诚实标 `RESIDUAL_LIMIT / NOT_ENFORCED_WITHOUT_NATIVE_API`；未执行任何 B 类实云/真机/真实留出/证书/更新源/生产开启/`main` 合并/发布动作。
