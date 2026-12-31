# Wave 32 审批、基线冻结与 Stage 5 收口记录（M32-GOV-001 / OD-067）

> §1～§2 为 `M32-GOV-001`（PR #193 → `develop@d1d81d1`）冻结的 Stage 0/1 基线与 `HEAD = 9c69ffb` 只读快照指纹（规划只读五表 `BASELINE.csv`/`FILES.csv`/`TASKS.csv`/`ACCEPTANCE.csv`/`REVIEW.md` 与 `CCR-034/W32.md` 至今未改）；Stage 5 W3 收口同步更新 `wave32-contract/APPROVALS.csv` 与本表 §3 签审及交付结果。未列入本波的 `FROZEN-W32`（暂缓 `NOT_EXECUTED`）、`REAL` / `RELEASE` 及 `T5` / `OD-031`/`032`/`035`/`041`/`042` 仍保持暂停或 `OPEN`。

## 1. 基线、授权原文与工作区元数据

- **审批人**：人工 CTO
- **日期**：`2026-12-30`
- **人工 CTO 批复原文（逐字引用）**：
  - `1. 批准将隔离分支 docs/wave32-contract-planning（commit 9c69ffb）推送远端并发起 Wave 32 纯文档规划 PR（CI 全绿后另请或直接批准合入 develop）。`
  - `2. 批准 OD-067 / CCR-040 v0.2 之 Stage 1：签审 BASE=3ffdbc3、T40-1、T40-3、T40-5、T40-6 全部采用方案 A（含 T40-1/2/4 增量技术限制：TTL=10s 复用 7 路由、本机 handoff 后端不可达时仅编辑预览并 fail-closed 禁确认复制），批准启动 DEV-I（仅限 M32-GOV-001 写入 CCR-040/APPROVAL.md 与 BASELINE.csv，严禁改代码与保护基线，B 类继续暂停）。`
- **代码集成基线（`BASE`）**：`3ffdbc33e1f10b3ea73f84446e9a13098a9fcf38`（PR #191 合入 `origin/develop`，Wave 31 W3 台账收口）
- **规划落盘基线（`PLAN_HEAD`）**：`9c69ffbe1342e7e08e535247896abdf3a2ead19b`（`docs/wave32-contract-planning` → PR #192：`https://github.com/nieshengkang/meeting-copilot/pull/192` · CI run `52784799584` `completed/success`：5 项适用检查 `changes`/`architecture-gate`/`inventory`/`contract-smoke`/`governance-check` 全 `SUCCESS`，3 项未涉及模块 `retrieval-eval-mock`/`backend`/`frontend` 为 `SKIPPED`；代码树与 `3ffdbc3` 零差异）
- **隔离分支与工作树**：`feat/wave32-batch1` @ `F:/chongwu-projects/meeting-copilot-w32-b1`
- **主工作区保护**：`f:/chongwu-projects/meeting-copilot`（`feat/wave23-agent-trust-core@719b2b6`，`git status --short` 维持 `69` 行）保持只读未改动
- **前置证据核验**：
  - `M31-QA-001`：`planning/ISSUE_CATALOG.csv`（185 条记录，含表头 186 行）状态 **`DONE`**（`PR #190 → develop@fe59898`；Wave 31 [W3_CLOSEOUT_REVIEW.md](../../progress/2026-12-30/wave31/W3_CLOSEOUT_REVIEW.md) 32 项 `31 PASS + 1 PASS_WITH_NOTE`，`12/12` 夹具变异 + `29/29` 结果变异通过，`0B/0H` 终审通过）；
  - `planning/ccr/CCR-034/W32.md`：只读未改（blob `87781d3bae4ebc0b3a9bed474e3f3ac7a86ccb28`），`M32-GOV-001` 既有硬依赖保持 `M31-QA-001`；
  - 候选号碰撞检查：`M32-GOV-001`、`M32-FE-001`、`M32-BE-001`、`M32-INT-001`、`M32-FE-002`、`M32-QA-001`、`M32-OPS-001` 在 `planning/ISSUE_CATALOG.csv` 中命中数为 **`0`**（无碰撞）。
- **默认开关、Schema 与桌面壳层边界**：`W28_AGENT_BUILD=false`、`W28_WATCH_RELAY_BUILD=false`、`W29_AUDIT_BUILD=false`、`W30_LINEAGE_BUILD=false`、`W31_VALIDATION_BUILD=false`、`W31_LOCAL_FILES_BUILD=false`、`MCP_ACTION_ITEMS_BUILD_ENABLED=False`，Wave 32 `MC_W32_HANDOFF_BUILD` 与 `__W32_HANDOFF_BUILD__` 默认保持 `false`（`fail-closed` 且与 J4 互斥）；常规 SQLite `SCHEMA_VERSION = 8`，隔离 J4 候选 `v9` 保持 27 号裁决暂停写库；**无 `G3` / 无 `DESK-W32`**；Batch I **零业务代码、零保护基线修改、零 Schema 迁移、零数据库操作、零 `main` 合并/发布**。

## 2. 契约、前驱与只读五表指纹（`HEAD = 9c69ffbe1342e7e08e535247896abdf3a2ead19b`）

> `SHA-256` 均基于 `git cat-file -p 9c69ffbe1342e7e08e535247896abdf3a2ead19b:<path>` 原始 UTF-8 LF 字节流计算，避免 Windows CRLF 检出差异。

| 路径 | Git Blob | SHA-256 |
|---|---|---|
| `docs/01-prd/22-Wave20-本地只读MCP-Server增量裁决-v1.0.md` | `bf903bc89f423142c0b968459c6b149caff8eba2` | `4d7161d07c042097a2e6019a82c758806d59e664a59fceaa8b8ccfc2494d896b` |
| `docs/01-prd/24-Wave22-MCP只读行动项查询增量裁决-v1.0.md` | `f40506ccd539d5a1eebce1b5f37858bf62f4b066` | `ab4da1e43bce71b89cb01868bcd3de905c3c8d0a94b947d30426890d3bd768d6` |
| `docs/01-prd/27-会后评审质量与内测保护增量裁决-v1.0.md` | `8e6e2f04625f7e67624a4672066b5a095f17b440` | `2fead85c88c24c3b1f52468de4228c1a468f9cbe876d621f74eafc8cc4119979` |
| `docs/01-prd/28-Wave28-32小聆Agent方案增量裁决-v1.0.md` | `8b0fa1f6df9488be47e9f3955f8976f95ce21765` | `41baa2998af6d76f9d3e80493b7b9a7b671b3d65d85331e9bab3a49c517e7923` |
| `docs/01-prd/31-Wave31-研发影响与测试设计增量裁决-v1.0.md` | `de2ee0457cf49ca5c05a8e742f93d590366e74aa` | `884850b1bc7310c570f890a7a0893fdc7365bc8a3e27ea5c4c39afd4e10d6c6c` |
| `docs/04-api/01-Local-Core-Contract-v0.1.md` | `cad41d501150a6f505cb2e454e97d141c62cb609` | `5c397a8d6ed82eb46d839684bf710e3523d7becf91858eda0264790f7020bdb9` |
| `docs/04-api/07-Wave28-Prepare-Contract-v0.1.md` | `732f2c56702316c898d3969e27f3ef60fb3e76c6` | `404aec31707f5dfc09b6d2abc7b5e8894d885f50b9db1b8a49c04a46b681c311` |
| `docs/04-api/08-Wave29-Audit-Counterexample-Contract-v0.1.md` | `169288ce51a3d3ec2953c48c9221f5f593f25382` | `e60bd397b75afe5424145f250966393d203cb76a94ce2bc8846ee94d4deb764a` |
| `docs/04-api/09-Wave30-Lineage-Coach-Contract-v0.1.md` | `05eb9fc5be2a921cf7881392be7ccf69149fb13e` | `1f612344464829192705040def11a82a98ae7cf8a5e4e7c5b243e9def8e8a2d9` |
| `docs/04-api/10-Wave31-Validation-Impact-Contract-v0.1.md` | `cce4656e2968bb0e9b32c3ab95ca42a2e496d730` | `c6bf551c0f079b11b665b22a310c74bec8d6838b04612c819b604b58d2ebce6e` |
| `docs/09-deployment/02-本地只读MCP-Server配置指南-v1.0.md` | `9b66f9395797b0399ed78a3bf6d63ded579dd8ee` | `ddb89a23ac6cf9669d77834e1acbb4269108483caed7b3cd769f79dc2fa73e32` |
| `planning/ccr/CCR-034/W32.md` | `87781d3bae4ebc0b3a9bed474e3f3ac7a86ccb28` | `a8d0941b8699587789e0f04a30c311b1f55cc1659fd1ab416e2116c30ab368a4` |
| `planning/ccr/CCR-034/PROTOCOL.md` | `d1225e021494a863031107dbd488ab4e1f51b857` | `bd85ba4cc627eee6061b37f948b820b5eb6b5d7c80027c376a10ee59f142bec9` |
| `planning/ccr/CCR-039/APPROVAL.md` | `5bc556e71c1c6cbb4c2bbd3873fc5ca8d0cbce71` | `c2b3e2e09fdb7ff09b1721134f2c1148c3351ded6c7556c690ef9ea453c3f534` |
| `planning/progress/2026-12-30/wave31/W3_CLOSEOUT_REVIEW.md` | `d92f197f8d4a91abd89faf59b8f6a7d011c2f021` | `e8a40602d5765d65c15a6122e8cf0bae76e66b27f8c060e5ce59475d8d4dfa79` |
| `planning/progress/2026-12-30/wave31-contract/APPROVALS.csv` | `1e5a88e5cca2fefdda1d2dc0746c11bec692f4ab` | `a24f4bc017297200d85148a0e7a46fc71ebb6fdc1a588bac89e9c72681e6e943` |
| `planning/WAVE_32_PLAN.md` | `ffcfef84b1a7c1661d22f0fa975af13c0081f20f` | `4506d67548cb7b8a33a3be064264d6c15855e1f689eec35514dace5178eccb14` |
| `planning/ccr/CCR-040-wave32-mcp-codex-handoff-draft.md` | `e77ba2d4dd3a625f2036cf3cac7ea43e5db57882` | `e93e5dd7eb2cf5f09c26dd89255dce34dfc518a3b2c69317ddf091047d79ab17` |
| `planning/ccr/CCR-040/HANDOFF_HTTP.md` | `6f167e2e5ee9395017f3a342f6f7a8f3af7b29ff` | `096a2cd5daa077a89ba2e9882aa2404d8521838a85dc215ef51d2f37288f36e5` |
| `planning/ccr/CCR-040/HANDOFF_DRAFT_AND_MCP.md` | `d89682c0adcd13ffe8bc06d10d191927d66f583a` | `beb80e487fed468e8b2cf0195ba507848e7f00de64b0373343fa06f91ac447e1` |
| `planning/ccr/CCR-040/G-DOC.md` | `6e0eef4583e219c7aeeb1aea2d5babd64a9e40d8` | `1b368657747ccf3b8ee15c47710eb530e9d904497c3a697fc666927eb379acde` |
| `planning/ccr/CCR-040/CARDS.md` | `c80204fbad36659f82f457e3e7a9888b8bf422aa` | `6c16def1b36e72448f9dcbbb6a4c64c02724e70992b81e8c47b044e0630e3b8e` |
| `planning/progress/2026-12-30/wave32-contract/APPROVALS.csv` | `17524b3244128187c2a6c1b050afcffa54064dbc` | `1840efa95b801b44c6738807deeb7d90c6a0ef685dcb427890c1c3bb35f4a23e` |
| `planning/progress/2026-12-30/wave32-contract/FILES.csv` | `04f56c54168e3fb9d03d0545113edde4b9b2ca27` | `47318228080a54bc24dcc87a21ea8be81ded1afcf27b22a123b4b5486070c677` |
| `planning/progress/2026-12-30/wave32-contract/TASKS.csv` | `6fa4ddce94028c7e0ec452f4193a6a08281f5a01` | `e9ec82e1da85195301787302e80f15e3047365389829bcfec599daa594f46b9a` |
| `planning/progress/2026-12-30/wave32-contract/ACCEPTANCE.csv` | `cc251714242a126b9e15cb03c00bc9151203b41b` | `e1c9e1c6b5909d4b10f5f01ec55900ddc1a769bf08303b7f257b727d49aa28db` |
| `planning/progress/2026-12-30/wave32-contract/REVIEW.md` | `20a10776ff5510d28063d0eefc8d53b4a5a0dec2` | `7b8d350e21cd02a9fc4f860c0d0241f99639976d3d4b454611eaae5a640e3ea7` |

## 3. 逐项签审状态表（`OD-067` 19 项完整对照）

> 镜像自 `wave32-contract/APPROVALS.csv`（共 20 行含表头、19 项控制记录；§2 规划快照指纹仍锁定 `9c69ffb`；Stage 5 收口已同步 `APPROVALS.csv` 与本表 §3 签审状态，而 `BASELINE.csv`、`FILES.csv`、`TASKS.csv`、`ACCEPTANCE.csv`、`REVIEW.md` 与 `CCR-034/W32.md` 保持只读未改）。Stage 0～5 中 16 项已确认/已批准并随 PR #192～#196 合入 `develop@54eb010`；`FROZEN-W32` 保持暂停并诚实标 **`暂缓（NOT_EXECUTED）`**；`REAL` 与 `RELEASE` 为 B 类暂停项，仍为 **`不在本波（B 类暂停）`**。Stage 5 人工 CTO 批复原文：「`后续人工审批均自动批准，采用推荐方案持续推进直到最终任务完成。`」

| 项目 | 阶段 | 类型 | 内容 | 状态 | 签审人 / 日期 | 范围指纹 / 说明 |
|---|---|---|---|---|---|---|
| `S` | Stage 0 | 方案选择 | `OD-061`（`D11`～`D12` 全 A） | **已确认** | 人工 CTO / `2026-12-28` | 28 号裁决、`CCR-034` 及 `2026-12-30` W4→W1 编制授权 |
| `BASE` | Stage 1 | 目标基线 | `origin/develop@3ffdbc33e1f10b3ea73f84446e9a13098a9fcf38`（规划落盘 `9c69ffb`，代码树零差异，15 个共享文件 blob 见 `BASELINE.csv`） | **已批准** | 人工 CTO / `2026-12-30` | `3ffdbc3` / PR #192 → `2269ae1`（CI `52784799584`） |
| `T40-1` | Stage 1 | 技术取舍 | 方案 A：`w32.1` 能力契约、独立编译开关与零桌面壳层增量（无 `G3`） | **已批准（A）** | 人工 CTO / `2026-12-30` | `MC_W32_HANDOFF_BUILD` / `__W32_HANDOFF_BUILD__` 默认 `false` 且与 J4 互斥 · PR #194/#195 |
| `T40-3` | Stage 1 | 技术取舍 | 方案 A：最小四段纯文本交接草稿、支持来源 UI 隔离与 10 类哨兵净化 | **已批准（A）** | 人工 CTO / `2026-12-30` | 规则定义前移，Wave 29–31 既有模块只读 · PR #194 |
| `T40-5` | Stage 1 | 技术取舍 | 方案 A：现有只读 MCP 零扩权回归（8 工具 + 显式 2 提示）与独立说明子组件 | **已批准（A）** | 人工 CTO / `2026-12-30` | 提示名不入 `tools/list`，禁止新增第 9 工具 · PR #194 |
| `T40-6` | Stage 1 | 技术取舍 | 方案 A：4 批 7 卡 36 路径零多写手、28 条验收（含 51 项分辨率检查）与一键回退 | **已批准（A）** | 人工 CTO / `2026-12-30` | `CCR-034/W32.md` 只读不改，69h / 关键路径 49h · 7/7 收口 |
| `DEV-I` | Stage 1 | 实施 | `M32-GOV-001`（仅限生成 `CCR-040/APPROVAL.md` 与 `BASELINE.csv`） | **已批准** | 人工 CTO / `2026-12-30` | PR #193 → `d1d81d1`（CI `52859176975` 5/5 适用项 `SUCCESS`；独审 `0B/0H/0M/3L`） |
| `G1` | Stage 2 | 保护基线 | 新增 `docs/01-prd/32-Wave32` 增量裁决与 `AGENTS.md` §6 索引行 | **已批准** | 人工 CTO / `2026-12-31` | PR #194 → `be611ac` |
| `G2` | Stage 2 | 保护基线 | 更新 `01-Local-Core`、新增 `11-Wave32` 合同、更新 README、`07-testing` 与 `09-deployment/02` | **已批准** | 人工 CTO / `2026-12-31` | PR #194 → `be611ac` |
| `T40-2` | Stage 2 | 技术取舍 | 方案 A：后端复用共用单锁 Runner 接入 `kind=handoff`、内存 `HandoffReceiptStore`（`TTL=10s`）与零正文守卫 | **已批准（A）** | 人工 CTO / `2026-12-31` | PR #194 → `be611ac`（保持 7 路由，禁止交接正文/代码/路径进后端或写 J4） |
| `T40-4` | Stage 2 | 技术取舍 | 方案 A：编辑态/预览态隔离、逐字冻结、`copyGuard` 单次写入与 6 类许可废止（后端不可达时 `fail-closed`） | **已批准（A）** | 人工 CTO / `2026-12-31` | PR #195 → `6ca4aea` |
| `APP-W32` | Stage 2 | 文件 | `backend/app/main.py` 限 Agent 启动装配注入 `w32_handoff_enabled`、`on_delete` 吊销与 `HandoffReceiptStore` | **已批准** | 人工 CTO / `2026-12-31` | PR #194 → `be611ac`（前驱 blob `1ee679cc1c859f445012ba1eda456d63157b3acf`） |
| `DEV-II` | Stage 2 | 实施 | `M32-FE-001`、`M32-BE-001`、`M32-INT-001` 三卡并行（零共享文件） | **已批准** | 人工 CTO / `2026-12-31` | PR #194 → `be611ac`（CI `52875221661` 8/8 `SUCCESS`；R2 独审 `0B/0H/0M/2L`） |
| `DEV-III` | Stage 3 | 实施 | `M32-FE-002`（`Workspace` 注入可选 `mcpGuide` 插槽与 `w32.1` 前端双门禁接线） | **已批准** | 人工 CTO / `2026-12-31` | PR #195 → `6ca4aea`（CI `52882655000` 5/5 适用项 `SUCCESS`；push CI `52888317592` 7/7 `SUCCESS`） |
| `DEV-IV` | Stage 4 | 实施 | `M32-QA-001` → `M32-OPS-001`（非实现者独立验收与回退演练） | **已批准** | 人工 CTO / `2026-12-31` | PR #196 → `54eb010`（CI `52907475657` 8/8 `SUCCESS`；独立复审 `APPROVE_WITH_NOTES` `0B/0H/2M/2L`；`51/51` UI 矩阵、`14/14` + `39/39` 变异） |
| `FROZEN-W32` | Stage 4 | 可选隔离构建 | 仓外隔离目录补跑 Wave 32 `cp311`/`cp313` 冻结构建变体矩阵 | **暂缓（NOT_EXECUTED）** | — | 未授权触发 PyInstaller；`frozen_cp311` 与 `frozen_cp313` 诚实标 `NOT_EXECUTED`（仅做 `spec`/`vite` 静态校验） |
| `MERGE` | Stage 5 | 合入 | 指定 PR 逐批合入 `develop`（不含默认开启或发布） | **已批准** | 人工 CTO / `2026-12-31` | PR #192 `2269ae1`、#193 `d1d81d1`、#194 `be611ac`、#195 `6ca4aea`、#196 `54eb010` 全绿合入 `develop` 并完成 W3 收口；严禁合入 `main` 或启用开关 |
| `REAL` | 独立 | 真实验收 | 真实资料、真实外部 Codex/Claude 登录态测试、设备、云端、人员与 `S14`（`M23-QA-003`） | **不在本波（B 类暂停）** | — | 合成结果不得代替 |
| `RELEASE` | 独立 | 启用与发行 | 生产启用、签名（`OD-042`）、更新源（`OD-041`）、`main` 合并及发布 | **不在本波（B 类暂停）** | — | 严禁从规划或开发批准外推 |

## 4. 固化的技术与业务边界（`T40-1` / `T40-3` / `T40-5` / `T40-6` 与治理阻断）

1. **现有本地只读 MCP 零扩权枚举（`T40-5` + 22/24/27 号裁决）**：
   - 默认只读工具清单（严格 8 个，维持 `MCP_ACTION_ITEMS_BUILD_ENABLED = False` 不启用第 9 工具）：`list_meetings`、`get_meeting`、`get_transcript`、`get_summary`、`search_meetings`、`search_kb`、`list_terms`、`get_usage`；
   - 可选评审提示清单（仅 `review_mcp --enable-review` 暴露，提示名绝不进入 `tools/list`）：`prepare_meeting`、`trace_requirement`；
   - SQLite 维持 `mode=ro` + `PRAGMA query_only=ON`，绝不暴露 `explanations`、`meeting_qas`、`utterance_voiceprints`、`app_settings` 原文、密钥或原始音频路径；单条 / 整包截断上限维持 `MCP_MAX_CONTENT_CHARS = 4,000` 字符。
2. **最小四段交接草稿、逐次一次性复制许可与无 `G3` 边界（`T40-1` / `T40-3`）**：
   - 交接草稿固定四段纯文本：`【目标】`（默认「先给影响分析与实施方案」）、`【已明确规则】`、`【验收标准】`、`【待确认事项】`；`v3`/`v4` 独立重建、支持来源仅留界面 `uiSourcesByItemId`、严禁透传 `compare.ts` 含 `「...」`/时间戳原始摘要、10 类禁发哨兵净化；
   - 严格复用既有 7 个 `/api/v1/agent/*` 端点（`POST /resume` 消费 `pause_id` 为 HTTP 单次闸门、`HandoffReceiptStore` 为进程内存 `TTL=10s` 短时许可账本，`< TERMINAL_TTL_MS 30s`）；断外网 / 未装 MCP / 未配置 Codex 不阻塞完整流程，本机 `handoff` 后端不可达时保留编辑预览并 `fail-closed` 禁确认复制；**无 `G3` / 无 `DESK-W32`**（零 Electron IPC/壳层改动）。
3. **治理阻断规则（`W32-01-03`）**：
   - 凡请求直接自动写入外部 Agent（如自动发送给 Codex）、自动拉起 MCP 子进程、新增第 9 个 MCP 工具、开启 `MCP_ACTION_ITEMS_BUILD_ENABLED`、让交接正文/代码/路径进入服务端或持久化存储、或在未签审前提前将候选卡转为 `READY`，**一律在本波治理层阻断并要求单独提交 CCR 裁决**。
4. **7 卡 / 4 批 / 36 路径 / 28 条验收零多写手冻结（`T40-6`）**：
   - `TASKS.csv` 7 卡（69 人时，关键路径 49 人时：`M32-GOV-001 5h → M32-FE-001 12h → M32-FE-002 12h → M32-QA-001 12h → M32-OPS-001 8h`），全部维持 `BLOCKED`；
   - `ACCEPTANCE.csv` 28 条（全部 `NOT_EXECUTED`，1:2 映射 `CCR-034/ACCEPTANCE.csv` 14 组）；
   - `BASELINE.csv` 36 个唯一路径（21 拟新增 `ABSENT_VERIFIED` + 15 限域修改 `BLOB_LOCKED`，0 跨卡共享多写手路径）；`CCR-034/W32.md` 只读未改。

## 5. `W32-01-01 .. W32-01-04` 逐条实测结果与执行命令

| 验收 ID | 正/负例场景 | 实测结果 | 状态 |
|---|---|---|---|
| `W32-01-01` | 正例：8 工具清单、`2` 提示不入 `tools/list`、`OD-067` Stage 1 6 项审批完整、7 卡全 `BLOCKED`；负例 `01a` 撤销 `T40-1`、`01b` 提前将 `M32-FE-001` 改为 `READY` | 正例 `errors=[]`；`01a` 捕获 `W32-01-01:missing_stage1_approval:T40-1`；`01b` 捕获 `W32-01-01:premature_non_blocked:M32-FE-001` | **PASS** |
| `W32-01-02` | 正例：`BASELINE.csv` 36 行（15 `BLOB_LOCKED` + 21 `ABSENT_VERIFIED`）匹配 `3ffdbc3`/`9c69ffb` 且 0 重复写手；负例 `02a` 重复写手、`02b` 篡改 `vite.config.ts` blob | 正例 `errors=[]`；`02a` 捕获 `W32-01-02:duplicate_writer:frontend/src/agent/Workspace.tsx`；`02b` 捕获 `W32-01-02:blob_mismatch:frontend/vite.config.ts` | **PASS** |
| `W32-01-03` | 正例：零 `storage/**`/MCP/Electron/保护基线路径、阻断外部 Agent 写入与第 9 工具；负例 `03a` 注入 `storage/database.py`、`03b` 注入 `list_action_items` | 正例 `errors=[]`；`03a` 捕获 `W32-01-03:forbidden_path:backend/app/storage/database.py`（兼 `unlisted_in_files_csv`）；`03b` 捕获 `W32-01-03:forbidden_mcp_expansion_or_external_write` | **PASS** |
| `W32-01-04` | 正例：7 卡/4 批/69h/49h CP/28 条验收/27 份指纹全匹配、`CCR-034/W32.md` 未改、`M32-GOV-001` 依赖 `M31-QA-001`（`DONE`）、`ISSUE_CATALOG` 0 碰撞；负例 `04a` 注入依赖环、`04b` 篡改依赖/W32 | 正例 `errors=[]`；`04a` 捕获 `W32-01-04:dependency_cycle:M32-FE-001`；`04b` 捕获 `W32-01-04:gov_dep_or_w32_modified` | **PASS** |

- **执行命令与退出码（均于隔离工作树 `F:/chongwu-projects/meeting-copilot-w32-b1` 实测）**：
  - `git -C F:/chongwu-projects/meeting-copilot-w32-b1 rev-parse HEAD` → `9c69ffbe1342e7e08e535247896abdf3a2ead19b`（分支 `feat/wave32-batch1`，exit `0`）
  - `python -X utf8 tools/check-architecture.py` → `Architecture gate PASSED: 5 checked rule(s), 0 skipped, 0 violations.`（exit `0`）
  - `python -m unittest discover -s tools -p "test_*.py" -v` → `Ran 56 tests OK`（exit `0`）
  - `python -X utf8 C:/Users/Lenovo/.gemini/antigravity/brain/1bfc1c3b-9447-4089-b791-58a1705c7fba/scratch/m32_gov_001_verify.py`（SHA-256 `aff9a4605eba538e28a45651cddacffe82cc79f41ed0d8d722be4b765999c022`；起草侧一次性内存 G0 校验脚本，位于会话 scratch 目录未入仓，可复核范围以独立评审员重算为准）→ `POSITIVE 1/1 (fps=27/27, baseline=36), NEGATIVE 8/8 CAUGHT, WHITELIST_ONLY 2 FILES, BOM_CLEAN_AND_LF_ONLY: PASS, MAIN_WORKSPACE 69 LINES: PASS`（exit `0`）

## 6. 台账同步、回退与诚实边界

- **台账说明**：Batch I 仅新增 `planning/ccr/CCR-040/APPROVAL.md` 与 `planning/ccr/CCR-040/BASELINE.csv`；Stage 5 W3 收口同步更新 `WORK_STATE.md`（`v118.0`）、`planning/OPEN_DECISIONS.md`（`OD-067 CLOSED`）、`planning/ISSUE_CATALOG.csv`（追加 `M32-*` 7 卡 `DONE`）、`planning/BLOCKED_QUEUE.md`、`planning/progress/2026-12-30/wave32-contract/APPROVALS.csv`、本文件 §3 及新增 `planning/progress/2026-12-31/wave32/W3_CLOSEOUT_REVIEW.md`；**保持** `CCR-034/W32.md`、`BASELINE.csv`、`FILES.csv`、`TASKS.csv`、`ACCEPTANCE.csv`、`REVIEW.md` 与 §2 Stage 1 规划指纹表只读未改。
- **回退**：保持 `MC_W32_HANDOFF_BUILD=false` 与 `__W32_HANDOFF_BUILD__=false`（生产与 J4 模式强锁 `false`），即关闭全部 Wave 32 运行路径并销毁进程内存草稿与 `HandoffReceiptStore` 许可，零 Schema 与历史数据影响；代码与台账回退可按 PR #196 → #192 逆序 `git revert`。*提示：用户已手动复制到系统剪贴板的文字无法可靠撤回。*
- **诚实边界**：Wave 32 全部 17 场景三档分辨率（51 项记录）、黄金文本、哨兵注入、剪贴板替身、stdio 客户端回环及开关回退演练均为合成工程验证（`synthetic_only: true`、`not_b3_holdout: true`、`real_user_data_linkage: "NONE"`、`release_ready: false`）；`FROZEN-W32`（`cp311`/`cp313`）未执行 PyInstaller 构建并诚实标 `NOT_EXECUTED`；真实留出、真实声卡/云 Key、登录态外部 Codex/Claude 客户端实测、S14、默认开关启用及 `main` 发布均未执行。
