# Wave28 Batch I 审批与范围锁定记录（M28-GOV-001）

> 本文件仅在隔离工作树 `F:/chongwu-projects/meeting-copilot-w28-b1`（分支 `feat/wave28-batch1`）内登记本次人工 CTO 已明示批准的 Batch I 隔离试验范围。未列为「已批准」的项目一律保持未批准 / `BLOCKED`。

## 1. 授权元数据

- **审批人**：人工 CTO（会话内 `ask_question` 显式确认）
- **日期**：`2026-12-28`
- **原始授权原文**：`(Recommended) 批准 Wave 28 I 批隔离试验（确认 BASE=develop@e41b8a3、T35-1/2/6 选 A 及 DEV-I），先在独立分支执行 M28-GOV-001 → QA-001 & BE-001 → OPS-001`
- **目标完整基线 SHA**：`e41b8a39093114097414400665efba83d17009d8`（`develop`，`PR #161` 合并提交）
- **对照主工作区 HEAD SHA**：`719b2b6e9f728c968ac45d76db1c480bcdc38eaa`（`feat/wave23-agent-trust-core`，保持只读未改动）
- **隔离分支与工作树**：`feat/wave28-batch1` @ `F:/chongwu-projects/meeting-copilot-w28-b1`
- **外部隔离根**：`F:/chongwu-projects/.w28-b1-scratch`（离线轮仓、双 ABI 虚拟环境、PyInstaller 隔离 work/dist、冒烟临时目录）
- **Schema 边界**：常规 `SCHEMA_VERSION = 8`（`backend/app/storage/database.py:16`），隔离 J4 候选显式启用 `v9`（`backend/app/storage/release_memory.py`）；Wave 28 Batch I **零 Schema 迁移、零数据库操作**。
- **范围指纹**：
  - `planning/progress/2026-12-28/wave28-contract/FILES.csv`：`372523016a5e74f9b2a03a06588a8fb0219dc7881a543a3ebaeafa244ce5e0fc`
  - `planning/progress/2026-12-28/wave28-contract/ACCEPTANCE.csv`：`4866e1f9f013cd433b020b73843d3da236124be8be448924e1bb1b7d9d2639d4`
  - `planning/ccr/CCR-035-wave28-agent-contract-draft.md`：`bb6c73f2019203908ded62c93424c52ebccdef4e79e50d01f8a5bf44ab4ac578`
  - `planning/WAVE_28_PLAN.md`：`39c651fe2e7fab5b2380713a3e4157bffa08f920e9bffacd9acd118678eb0f1c`
  - `planning/ccr/CCR-035/openapi.json`：`b8cbbf86b86565f89dfb1df7c7753fb3351ea83d705611dd068910aaa2e11121`
  - `planning/ccr/CCR-035/wire-examples.json`：`b240be2239d043827690edf39ffc621f4ad7eb8c8c22f37dabfbee65e1e6475e`
  - `planning/ccr/CCR-035/source-vectors.json`：`847d63c6765e26f0fe8edb212af42f9c25b41e6e3733f4d36f518dd8cc250b85`

## 2. 逐项签审状态

| 项目 | 类型 | 内容 | 状态 | 授权依据 / 说明 |
|---|---|---|---|---|
| `S` | 方案选择 | D01～D12 全 A（OD-057～061 CLOSED） | **已确认** | 2026-12-28 人工确认五波方向，不单独赋予开发权 |
| `BASE` | 目标基线 | `develop@e41b8a39093114097414400665efba83d17009d8` | **已批准** | 2026-12-28 人工确认，仅在独立隔离分支 `feat/wave28-batch1` 作业 |
| `T35-1` | 技术取舍 | 方案 A：可选依赖组 `w28`、双 ABI 锁、同 spec 隔离分支、独立探针 | **已批准** | 2026-12-28 人工确认，仅限 Batch I 试验范围 |
| `T35-2` | 技术取舍 | 方案 A：每任务独占 `InMemorySaver`、纯中断、单次恢复、无持久化 | **已批准** | 2026-12-28 人工确认，仅限 Batch I 探针与运行时封装 |
| `T35-6` | 技术取舍 | 方案 A：四批推进、先探针后接线、关键负例零容忍 | **已批准** | 2026-12-28 人工确认 |
| `DEV-I` | 开发许可 | `M28-GOV-001`、`M28-QA-001`、`M28-BE-001`、`M28-OPS-001`（16 个文件） | **已批准** | 2026-12-28 人工确认，仅限合成夹具、双锁、探针与隔离冻结预检 |
| `T35-3` | 技术取舍 | REST、7 个操作、双端来源指纹与单场历史选题 | **未批准** | 待 Batch I 独审通过后另审 |
| `T35-4` | 技术取舍 | 定稿旁听、本人授权与覆盖边界 | **未批准** | 待 Batch I 独审通过后另审 |
| `T35-5` | 技术取舍 | 主/浮窗定向 IPC 中继与散会核对 | **未批准** | 待 Batch I/II 通过后另审 |
| `G1` | G-DOC | `docs/01-prd/28-*.md` 与 `AGENTS.md` §6 索引 | **未批准** | 本批严禁写入受保护文档 |
| `G2` | G-DOC | 共享契约（01/07/README/技术基线/测试矩阵） | **未批准** | 本批严禁写入受保护文档 |
| `G3` | G-DOC | 中继与窗口壳层合同 | **未批准** | 本批严禁写入受保护文档 |
| `DEV-II` | 开发许可 | `M28-BE-002`、`M28-BE-003`、`M28-FE-001` | **未授权** | 维持 `BLOCKED` |
| `DEV-III` | 开发许可 | `M28-FE-002`、`M28-FE-003`、`M28-FE-004`、`M28-FE-005` | **未授权** | 维持 `BLOCKED` |
| `DEV-IV` | 开发许可 | `M28-INT-001`、`M28-QA-002` | **未授权** | 维持 `BLOCKED` |
| `REAL` | 后续权限 | 真实数据、S14、合并 `develop`/`main`、生产开关、签名、NSIS、发布 | **未授权** | 严禁触达 |

## 3. 登记但本批不实施的后续差异清单

为满足 `M28-GOV-001.2` 冻结开工清单要求，以下拟变更项仅登记追踪，本批**零修改**：

1. **7 个候选 REST 操作（待 `T35-3` + `G2`）**：以 `openapi.json`（SHA-256 `b8cbbf86...11121`）定义的 6 路径 / 7 操作为准；`backend/app/main.py`、`backend/app/api/routes_agent.py`、`backend/app/api/agent_schemas.py` 本批不动。
2. **定稿旁听边界（待 `T35-4` + `G2`）**：`frontend/src/stores/connectionStore.ts` 及 `frontend/src/agent/*` 本批不动。
3. **双窗定向 IPC 权限（待 `T35-5` + `G3`）**：6 个 `w28:watch-*` IPC 通道及 `frontend/electron/*` 本批不动。
4. **受保护基线文档（待 `G1/G2/G3`）**：`AGENTS.md`、`WORK_STATE.md`、`docs/**`、`planning/ISSUE_CATALOG.csv` 本批不动。

## 4. `develop@e41b8a3` vs 主工作区 `HEAD@719b2b6` 差异核对

- 52 个差异文件（`90 insertions(+), 9424 deletions(-)`），主要为 `develop` 已合入的画布工具脚本、`WAVE_PROMPT_GUIDE.md`、`LingToaster` 反馈组件与 `PR #160/#161` 前端界面更新。
- Batch I 涉及的 3 个既有文件（`backend/pyproject.toml`、`backend/meeting_copilot_backend.spec`、`scripts/build-win-installer.ps1`）在 `e41b8a3` 的 git blob SHA 与 `FILES.csv` 登记完全一致，且与 `719b2b6` 之间**无交叉差异**。

## 5. 禁止范围与回退规则

- **严禁触碰**：`AGENTS.md`、`WORK_STATE.md`、`docs/**`、`planning/ISSUE_CATALOG.csv`、`backend/app/main.py`、`backend/entry_packaged.py`、`frontend/**`、Batch II–IV 文件、主工作区 `f:/chongwu-projects/meeting-copilot` 任何文件、真实用户数据目录、签名证书、更新源与远端发布。
- **回退规则**：仅撤销 `feat/wave28-batch1` 上对应任务提交并删除外部隔离根 `F:/chongwu-projects/.w28-b1-scratch`，保留脱敏验证证据；主仓库与常规 `develop` 不受影响。
- **停止条件**：任一 ABI 依赖冲突/许可不清、哈希篡改未拒绝、追踪污染出现非零外连/DNS/模型调用、候选包增量 > `50 MiB`、冷启动中位数增幅 > `10%` 或架构门禁/既有后端测试回归，立即停止后续批次并提交差异报告。

## 6. 2026-12-28 后续独立授权

前五节是 I 批开工时点的范围记录。本次用户另行批准 II～IV 批开发、T35-3/4/5 全 A、G1～G3 和对应文件范围，并授权首批成果与本次授权资料经 PR 合入 develop。[逐项授权和原文](../../progress/2026-12-28/wave28/AUTHORIZATIONS.csv) · [逐项验收](../../progress/2026-12-28/wave28/EXECUTION.csv)。其余批次的代码合并、真实资料、开关和发行仍另审。
