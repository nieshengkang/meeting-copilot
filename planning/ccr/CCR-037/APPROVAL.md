# Wave 29.5 Stage 0/1 审批与基线冻结记录（M29-GOV-501）

> 本文件仅在隔离工作树 `F:/chongwu-projects/meeting-copilot-w29-5-b1`（分支 `feat/wave29-5-batch1`）内冻结已签审的 Wave 29.5（`OD-064` / `CCR-037`）Stage 0/1 基线与范围边界。未列为「已批准」的项目一律保持 `待审` / `不在本波`，严禁越批实施或修改受保护基线。

## 1. 基线与工作区元数据

- **Wave 29 代码集成基线（`BASE`）**：`3a87cf3606f7b6cfb12085f9c3388bddae399afa`（`PR #171`，CI `8/8 PASS` 合入 `origin/develop`）
- **签审落盘提交（`HEAD`）**：`5f124b6afe7648ab0c46c3026bb439c6feb00525`（`PR #172`，CI `5/5` 适用项 `PASS` 合入 `origin/develop`，`OD-063` 已 `CLOSED`）
- **观察样本排除**：`576da37d69331d28563e8d35c800dced47eecda5` 与 `2a375cf9927fec2ba2539fed7846daddba0beab7` 仅作历史规划观察快照，**严禁作为开工 `BASE`**。
- **隔离分支与工作树**：`feat/wave29-5-batch1` @ `F:/chongwu-projects/meeting-copilot-w29-5-b1`
- **主工作区保护**：`F:/chongwu-projects/meeting-copilot`（`feat/wave23-agent-trust-core@719b2b6`）保持只读未改动
- **默认开关与 Schema 边界**：`W28_AGENT_BUILD=false`、`W28_WATCH_RELAY_BUILD=false`、`W29_AUDIT_BUILD=false`、`w29_audit_enabled=False`（fail-closed）；常规 `SCHEMA_VERSION = 8`，J4 隔离候选维持互斥；Batch I 零代码、零 Schema、零 DB 操作。
- **候选号碰撞检查**：`M29-GOV-501`、`M29-QA-501`、`M29-BE-501`、`M29-FE-501`、`M29-BE-502`、`M29-BE-503`、`M29-QA-502`、`M29-QA-503` 在 `planning/ISSUE_CATALOG.csv` 中命中数为 `0`（无碰撞）。

## 2. 合同与前驱证据指纹（`HEAD = 5f124b6`）

| 路径 | Git Blob | SHA-256 | 状态 / 用途 |
|---|---|---|---|
| `docs/04-api/07-Wave28-Prepare-Contract-v0.1.md` | `732f2c56702316c898d3969e27f3ef60fb3e76c6` | `e9d8a300376af67e6eb5c63df43eedb51e205caaaff428ea4ad38285edb0e246` | 正式合同 07（只读冻结） |
| `docs/04-api/08-Wave29-Audit-Counterexample-Contract-v0.1.md` | `169288ce51a3d3ec2953c48c9221f5f593f25382` | `d57bbf13d7e1dcb50b2ea63817f2c7f5e3aa41fa4a87a99b0e1038aced5351fc` | 正式合同 08（只读冻结） |
| `planning/progress/2026-12-29/wave29-contract/ACCEPTANCE.csv` | `da3467acdf377e8b863464072de1395414ec8756` | `40a8f465affcde42d618bcea22f28b142aa721f49a5ffab4b8b86c3e84c8e675` | Wave 29 验收 `36/36 PASS` |
| `planning/progress/2026-12-29/wave29-contract/BATCH4_REVIEW.md` | `536202eeada406b64d9fbd8ae245673a4c2c035b` | `d8d026c50623587854f03911c5d1c830e1a02450ac9d66ce1b3c8271b1047104` | `M29-QA-002` Round 2 `建议通过` |
| `tools/eval/w29/gold/counterfactuals_126.json` | `7feeb7332d643a7f4a37893adb67f327a364d9e9` | `a52679f5ab3080cf092b711ec549935145c452963ffff877ffc6111427ae2876` | Wave 29 合成 126 格独立金标 |
| `planning/progress/2026-12-29/wave29-5-contract/FILES.csv` | `eb80a2cffba2794de3868f061345a4d8c829908f` | `53be6a8948ec845dcf84c6af0160e66844c86e1a24e6d626aaa85df7def38e10` | 21 唯一路径白名单（原表只读） |
| `planning/progress/2026-12-29/wave29-5-contract/TASKS.csv` | `af935b67a5c68a83e9bb52ab8acec8054759dd82` | `93a9a54ea1904389a51bbf041f9260daf9f46734af6ae37ee633c86e6c804550` | 8 卡 / 4 批 / 30 人时（原表只读） |
| `planning/progress/2026-12-29/wave29-5-contract/ACCEPTANCE.csv` | `1236ab25f2bbe79469a8a9b2e529536b77201e15` | `c4ca2c6f35711579a331a06a2c83c93cf32b9a1d11cf7608ef6c801225987a08` | 32 条验收标准（原表只读） |
| `planning/progress/2026-12-29/wave29-5-contract/APPROVALS.csv` | `dfccc124ed2a0912ef2ac086227040bb5fe7c91a` | `88528864857f41ee2d562873daaa7300793401d9ace5d32dfad4b74e2880f8ac` | Stage 0/1 签审记录（原表只读） |

## 3. 上游问题（`U1～U4`）与合同解释（`C1～C4`）冻结结论

- **`U1～U3`（已闭环）**：均在 Wave 29 Batch III（`dcd8859`）修复、经 `BATCH3_REVIEW.md` / `BATCH4_REVIEW.md` 独审并随 `PR #171`（`3a87cf3`）合入 `develop`（`36/36 PASS`、默认关闭回归 `165/0/0`、`8/8` CI PASS）。
- **`U4`（`runner.py` 恢复、主动限时与静默清退）**：经人工 CTO 批准转入 Wave 29.5 Batch III（`M29-BE-502` → `M29-BE-503`），在 `M29-QA-501` 对照包中以 `approved_corrections` 显式区分预期与基线差异。
- **`C1～C4`（全 A 批准）**：
  - `C1`（A）：状态槽号按创建类型收紧为 `prepare: 1..6` / `audit: 1..120`，不改变线上字段，严禁统一放宽至 120；
  - `C2`（A）：维持 `08` 合同口径——同快照错代次返回 `409 AGENT_CONFLICT`，来源真实变更返回 `409 AGENT_STALE`；
  - `C3`（A）：仅产生业务结果的恢复动作（`keep_pending`）复读来源，退出动作（`reselect`/`cancel`）仅撤销，空核查提交返回 `422`；
  - `C4`（A）：会话结束且超过终态保留期后清理无人使用的会话最高代次索引，原任务号与暂停票永不可恢复。

## 4. 逐项签审状态与唯一写手顺序

| 项目 | 阶段 | 状态 | 签审人 / 日期 | 范围指纹 / 依据 |
|---|---|---|---|---|
| `PLAN` | Stage 0 | **已立项** | 人工 CTO / `2026-12-29` | `bb1b2d880b8a8b16b11bb59ee5b040a62f25d8e6cdc84aae978a94ddba72cd28` |
| `T37-1`～`T37-6` | Stage 1–3 | **已选 A** | 人工 CTO / `2026-12-29` | 见 `wave29-5-contract/APPROVALS.csv`（规划指纹不代执行签审） |
| `U` | Stage 0 | **已批准** | 人工 CTO / `2026-12-29` | `3a87cf3606f7b6cfb12085f9c3388bddae399afa`（`U1–U3` 闭环，`U4` 转 Batch III） |
| `C` | Stage 0 | **已批准** | 人工 CTO / `2026-12-29` | `3a87cf3606f7b6cfb12085f9c3388bddae399afa`（`C1–C4` 全 A） |
| `BASE` | Stage 1 | **已批准** | 人工 CTO / `2026-12-29` | `3a87cf3606f7b6cfb12085f9c3388bddae399afa`（7 共享文件 blob 已在 `BASELINE.csv` 锁定） |
| `DEV-I` | Stage 1 | **已批准** | 人工 CTO / `2026-12-29` | `3a87cf3606f7b6cfb12085f9c3388bddae399afa`（仅限 `M29-GOV-501`、`M29-QA-501`） |
| `APP` | Stage 2 | **已批准** | 人工 CTO / `2026-12-29` | `fee8e45e0305ab15993dad198e43827fffad4ecf`（`backend/app/main.py` 限 Agent 启动装配；不改监听/鉴权/音频/数据库/原服务启动） |
| `DEV-II` | Stage 2 | **已批准** | 人工 CTO / `2026-12-29` | `432c1a5bfa5213da0cf8cbb4e2aa58f0d3f28de9`（PR #175 合入 `develop`；仅限 `M29-BE-501`、`M29-FE-501`；禁止提前改 `runner.py`） |
| `TEST-SYNC-II` | Stage 2 补充 | **已批准** | 人工 CTO / `2026-12-29` | 人工 CTO 明确「授权」同步 2 个历史测试文件以对齐 `W29-53-02` / `W29-54-03`：`backend/tests/test_m28_be_003.py`（仅 2 个异常脱敏单测补充 `probe_prepare_runtime` mock）、`frontend/tests/m29-fe-001.test.tsx`（仅 2 处 `U3` 快捷测试块改为完整 `create → submit → WAITING_INPUT → resume` 流程）；零额外产品文件扩权 |
| `REVIEW-FIX-II` | Stage 2 补充 | **已批准** | 人工 CTO / `2026-12-29` | 人工 CTO 指示按上一轮第 1、2、3 步依次执行：修复 `BE-M1`（`routes_agent.py` 统一整组 `is_runtime_available()`）、`FE-M1`/`FE-L1`/`FE-L4`（`apiClient.ts` `agentSessionMaxGen` 拦迟到低代创建 + `DONE` 守卫 + `SESS_B` 隔离断言）、以及 Windows CRLF LF-归一化（`tools/eval/w29_5/check_cases.py`、`tools/test_w29_5_cases.py`），随后推送提 PR、CI 全绿合入并签审 `DEV-III` |
| `DEV-III` | Stage 3 | **已批准** | 人工 CTO / `2026-12-29` | `49619cdc2504ad59f9512c6f672391eeb81cac38`（PR #176 CI 8/8 PASS 合入 `develop`；仅限 `M29-BE-502 → M29-BE-503` 串行单写手改造 `backend/app/agent/runner.py`，前驱 blob `75017204661f23662eed8ad810c46e9ed1419c53`） |
| `DEV-IV` | Stage 4 | **已批准** | 人工 CTO / `2026-12-29` | `0e0322c6e2a78568a133992b217781c08e730ffd`（基于未合入 PR #177，CI 7/7 适用项 PASS，两卡独审均建议通过；切隔离工作树 `feat/wave29-5-batch4`；选项 A 批准隔离环境只读枚举 `/audio/devices`，授权在 `F:/chongwu-projects/.w29-5-b4-scratch/` 隔离构建 `cp311`/`cp313` 冻结变体产物；先做 `M29-QA-502`，独审通过后再由独立 QA 执行 `M29-QA-503`） |
| `MERGE` | Stage 5 | **已批准** | 人工 CTO / `2026-12-29` | `96ee7e8a3e37de424c9ef323e1d80ad61ed10299`（PR #175 `432c1a5`、PR #176 `49619cd`、PR #177 `0631267`、PR #178 `96ee7e8` 逐批 CI 全绿合入 `develop`；默认开关保持 `fail-closed`） |
| `W30` | Stage 5 | **已批准** | 人工 CTO / `2026-12-30` | `15ec411a2ea10ab25c27d9f47e66eed1cf6e2c15`（PR #179 合入 `develop` 完成 W3 收口；批准 Wave 30 规划复用共用 Runner 与静态注册表装配；保持 `CCR-034/W30.md` `M30-GOV-001` 既有依赖不改，Wave 30 开发另审） |
| `REAL`、`RELEASE` | 独立 | **不在本波** | — | 合成验证不计入 `CCR-030 B3` 真实留出，禁止启用生产开关或合并 `main` |

- **唯一共享文件单写手串行**：`backend/app/agent/runner.py`（`BASE` blob `75017204661f23662eed8ad810c46e9ed1419c53`）严格按 `M29-BE-502 → M29-BE-503` 串行交接，其余 20 个路径均为单卡独占。

## 5. 环境与回退说明

- **Python / Node 运行环境**：
  - `cp313-candidate`：`F:/chongwu-projects/.w28-b1-scratch/venvs/cp313-candidate/Scripts/python.exe`（含 `soxr` + `langgraph`）
  - `cp311-candidate`：`F:/chongwu-projects/.w28-b1-scratch/venvs/cp311-candidate/Scripts/python.exe`（含 `soxr` + `langgraph`）
  - 无 `langgraph` 对照环境：`F:/chongwu-projects/meeting-copilot/backend/.venv/Scripts/python.exe`（镜像 GitHub 标准 CI）
- **回退**：仅撤回 `feat/wave29-5-batch1` 上 `M29-GOV-501` 新增的 `BASELINE.csv`、`APPROVAL.md` 与专属证据目录即可无损回退。
