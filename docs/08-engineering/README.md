# 08-engineering — 工程规范与门禁说明

> 权威链末端：SSOT > PRD 与裁决 > 技术基线 > Schema > API 契约 > 测试 > **本目录**。
> 本目录说明「怎么协作、怎么拦、怎么发」，不定义产品规则。

## 1. 仓库治理文件

| 文件 | 作用 | 唯一编辑者 |
|---|---|---|
| `AGENTS.md` | AI 红线、技术基线、DoD、裁决索引 | 保护基线（CCR + 人工 CTO 批准） |
| `WORK_STATE.md` | 唯一当前状态入口（一页纸） | 主控 AI |
| `WORK_EXECUTION_PROTOCOL.md` | W0~W4 阶段状态机与 6 项人工审批门禁 | 保护基线 |
| `.ai/OWNERSHIP.md` | 目录所有权与共享文件交接规则 | 主控 AI |
| `.ai/roles/{backend,frontend,qa}.md` | 岗位范围与红线 | 主控 AI |
| `.ai/templates/` | 任务、CCR、Reviewer 提示词模板 | 主控 AI |
| `HUMAN-CTO-GUIDE.md` | 人类决策者操作手册 | 主控 AI |
| `planning/` | Wave 计划、Issue 台账、CCR、OPEN_DECISIONS、progress 证据 | 主控 AI（Worker 只交报告） |
| `.github/CODEOWNERS` | 代码与契约审核人（`@nieshengkang`；`AGENTS.md`、`WORK_EXECUTION_PROTOCOL.md`、`docs/00-ssot/`、`docs/02-architecture/`、`docs/04-api/`、`.github/` 显式列出） | 仓库管理员 |

## 2. 分支策略与保护

- **`main`**：正式发布分支；**`develop`**：集成分支；两者在发布后保持同一棵树（`v1.9.0`：`main` = `a9c5a38`，`develop` = `bc9ec1d`，tree 相同）。
- 专题分支命名：`feat/<task>-<slug>`、`fix/<slug>`、`slice/<date>-<topic>`、`chore/<version>-release`、`test/<slug>`（见 `scripts/New-TaskWorktree.ps1`）。
- **禁止直接 push `main` / `develop`**；合并必须经 PR + CI 全绿 + Reviewer 无 Blocking / High + 人工 CTO 批准（`AGENTS.md` §2、`WORK_EXECUTION_PROTOCOL.md` §3）。
- 仓库内不存放分支保护配置文件（GitHub 侧设置），约定以上述文档为准。
- Worktree 脚本：`scripts/New-TaskWorktree.ps1`、`Remove-TaskWorktree.ps1`、`List-Worktrees.ps1`、`Init-LocalGit.ps1`。

## 3. 架构静态门禁（`tools/check-architecture.py`）

零外部依赖（仅标准库），退出码：`0` 全部通过 · `1` 存在违规或 Python 解析失败 · `2` 根目录不存在。

| 规则 | 扫描范围 | 拦截内容 |
|---|---|---|
| `NO_WILDCARD_BIND` | `backend/app/**/*.py` | 任何 `0.0.0.0` 监听地址（含 f-string 片段） |
| `NO_CROSS_DOMAIN_IMPORT` | `backend/app/domain/**` | `domain/<a>` 直接导入 `app.domain.<b>` |
| `NO_API_DIRECT_SQLITE` | `backend/app/api/**` | 直接导入 `sqlite3` / `aiosqlite` |
| `NO_PROVIDER_IMPORT_API` | `backend/app/providers/**` | 反向依赖 `app.api.*` |
| `NO_RENDERER_NODE_IMPORT` | `frontend/src/**/*.{ts,tsx,js,jsx}` | 导入 `electron` / `fs` / `child_process`（含 `node:` 前缀、动态 `import()`、`require`、相对路径指向 `frontend/electron` 或 `dist-electron`） |

门禁自测：`python -m unittest discover -s tools -p "test_*.py"`（正反例夹具，10 项）。CI 中**始终运行**，不随路径过滤跳过。

## 4. CI 流水线（`.github/workflows/ci.yml`）

| Job | 触发 | 内容 |
|---|---|---|
| `changes` | 仅 PR | `dorny/paths-filter` 分类：`backend` / `frontend` / `contract` / `architecture` / `ci` / `other`（未归类路径触发全量） |
| `inventory` | 始终 | 探测 `backend/pyproject.toml`、`frontend/package.json` 是否存在 |
| `governance-check` | 始终 | 4 个治理文件存在性 + 合并冲突标记扫描 |
| `architecture-gate` | 始终 | 门禁自测 + 5 条红线 |
| `backend` | 路径命中或 push 全量 | Python 3.11，`pip install -e "./backend[dev]"`，`pytest backend/tests -v` |
| `frontend` | 路径命中或 push 全量 | Node 22，`npm ci`，`typecheck` → `test` → `build` |
| `contract-smoke` | 路径命中或 push 全量 | `pytest e2e/ -v -rs`，并在 Step Summary 写入 Anti-Fake 披露（Linux CI 为 Mock LLM / Embedding + Replay 范围） |

并发策略：同一 PR 的过期 run 取消；push 到 `develop` / `main` 的 run 独立分组且不取消。

## 5. 部署开关清单（Feature Flags）

`backend/app/core/feature_flags.py` 由 `RuntimeConfig` 显式派生，无隐式默认：

| 开关 | development | production | 说明 |
|---|---|---|---|
| `health` / `settings` / `connectivity_test` / `ws_gateway` | `true` | `true` | 基础能力 |
| `mock_providers` | `true` | `false` | 生产态禁止 Mock ASR / LLM / Embedding（CCR-002） |
| `real_audio_capture` | `false` | `true` | 可由 `MC_REAL_AUDIO_CAPTURE` 显式覆盖 |

原则：新增高风险或未完成验收的能力默认 `fail-closed`（关闭）；生产态严禁静默降级到 Mock。**Wave 22 随审签方案 A（2026-12-25）**：桌面核心能力在后续隔离专题分支完成核心全量验收（S1～S6、S8、S9、S10-A、S11～S13）后再整体合入 `develop`，**不新增桌面运行期开关或新环境变量**；未验收代码不合入 `develop`、不打入生产包。MCP 第 9 工具由 `backend/app/mcp/tools.py` 代码级门控常量 `MCP_ACTION_ITEMS_BUILD_ENABLED: bool = False`（默认关闭、严禁环境变量覆盖；正式启用须 CTO 单独批准改常量）与独立进程显式参数 `--enable-action-items`（`allow_abbrev=False`）双重控制。运行模式与全部环境变量见 [Contract 01 §1](../04-api/01-Local-Core-Contract-v0.1.md) 与 [部署 Runbook](../09-deployment/01-上线部署Runbook-v1.0.md)。

## 6. 所有权与并行

- `backend/**` → Backend；`frontend/**`（含 `frontend/electron/**`）→ Frontend；`tools/**`、`e2e/**`、`.github/workflows/**` → QA；`planning/` 台账 → 主控 AI。
- 保护基线：`docs/00-ssot/**`、`docs/01-prd/**`、`AGENTS.md`、`docs/04-api/**`（以及 CODEOWNERS 列出的 `docs/02-architecture/**`、`.github/**`）——任何变更走 CCR + 人工 CTO 批准。
- 共享文件交接：跨前后端的 REST / WS 字段变动禁止在代码里私自加字段，先提 CCR 更新 `docs/04-api/`。
- 执行粒度：单任务模式（1 Issue → 1 分支 / Worktree → 1 PR）与垂直专题切片模式（同一分支内「裁决与契约 → 后端 → 前端 → 联调证据」）。

## 7. 契约变更流程（CCR）

2026-12-26 · [CCR-026](../../planning/ccr/CCR-026-wave23-agent-trust-draft.md) 第一批已批准 T1～T4、T6～T8 方案 A 与开工。分支 `feat/wave23-agent-trust-core`，契约 01/04/05、UI 和测试矩阵同步。T5 保留待审，禁止顺带加入接口、开关或入口。

1. 用 `.ai/templates/ccr-template.md` 写清：人话问题、是否已有 SSOT / PRD 支撑、建议变更、影响范围（模块 / API / Schema / Event / 前端 / 测试）、是否涉及产品裁决。
2. `YES`（新产品行为或规则冲突）→ 人工 CTO 裁决 → 记入 `docs/01-prd/` 编号裁决 → 再落契约；`NO`（已封板规则的技术契约遗漏）→ 审核人批准后同步契约文档。
3. 编号顺延：现有 `CCR-001` ~ `CCR-006`（会议知识库作用域、生产禁 Mock、网络策略、声纹分离、多格式知识库、火山 ASR 与热词、用量洞察），`CCR-007` 文档与实现对齐，`CCR-008` 用量参考单价表更新，`CCR-009` ~ `CCR-023` 为 Wave 16～21 契约演进；`CCR-024`（2026-12-25，Wave 22 会后行动项与四套纪要模板，**`技术契约已按复审整改待终审 · 尚未实施`**，含 [03-database §4](../03-database/README.md#4-初始化与迁移约定) 规定的 **10 个行动项一致性触发器有限例外**，明文禁止泛化至其他业务域）；`CCR-025`（2026-12-25，Wave 22 可选第 9 个只读 MCP 工具 `list_action_items`，**`技术契约已按复审整改待终审 · 尚未实施`**，承接 GOV-001 交接，冻结 `MCP_ACTION_ITEMS_BUILD_ENABLED: bool = False` 常量与 `allow_abbrev=False` 等 4 条硬契约）。
4. 契约修订后在本目录与对应契约文末「修订记录」留痕。

## 8. 设计稿来源映射

| 范围 | 来源 |
|---|---|
| 视觉规范 | [03-企业级UI设计规范-v1.2.md](../02-architecture/03-企业级UI设计规范-v1.2.md)（现行）；v1.1 为历史稿 |
| Wave 13 概念稿 | Figma `84iYANWc1KyiFAMAo1ToSP` Screen A~K（11 屏） |
| Wave 14 用量页 | Figma Screen L（`node-id=57-88`）/ Screen M（`node-id=59-117`） |
| Wave 15 启动与首次进入 | Figma Screen N（`node-id=75-132`）/ O（`node-id=77-139`）/ P（`node-id=79-153`） |
| v1.9.0 Xiaoqi 8 屏 | 见 `planning/progress/2026-12-10/v1.9.0-release/RELEASE_NOTES_v1.9.0.md` 与 `frontend/src/assets/xiaoqi/` |
| 未跟踪目录 | `design-system/` 不是视觉依据（`OD-016`），禁止提交进业务分支 |

## 9. 发布流程

1. 版本号同步：`frontend/package.json` + `package-lock.json` + `frontend/public/splash.html` + `frontend/src/App.tsx` 兜底版本 + **后端 `backend/app/__init__.py` 的 `APP_VERSION` 与 `backend/pyproject.toml`**（Contract 01 §1）。
2. 构建：`powershell -ExecutionPolicy Bypass -File scripts\build-win-installer.ps1`，共 8 步：声纹模型校验 → PyInstaller 冻结 → 冻结真冒烟 → 冻结后端 exe 签名（仅证书已配置）→ 前端构建 + electron-builder NSIS（固定 `--publish never`；`MC_UPDATE_URL` 非空时注入 `generic` 更新源）→ 安装包签名校验 → 更新资产（`latest.yml` + `.blockmap`）确认/补齐 → 三者一致性核验（不一致即构建失败）；结尾输出 SHA256 / SHA512。
3. 发布：
   - GitHub Release（人工下载）：上传 `Meeting-Copilot-Setup-<version>-x64.exe` 与 `SHA256SUMS.txt`；发布说明归档 `planning/progress/<YYYY-MM-DD>/<version>-release/`；
   - 更新源（自动更新，`OD-041`）：原子发布 `exe` + `.blockmap` + `latest.yml`（建议同带 `SHA256SUMS.txt`），发布前必须 `scripts\acceptance\verify-update-assets.ps1` 输出 `RESULT: PASS`；步骤、校验与回滚见 [部署 Runbook §8](../09-deployment/01-上线部署Runbook-v1.0.md)；
   - 代码签名（`OD-042`）：证书环境变量、校验与轮换见 [部署 Runbook §9](../09-deployment/01-上线部署Runbook-v1.0.md)；未配置证书时构建打印「未签名（OD-042 待采购证书）」，验收报告标 `NOT_EXECUTED`。
4. 分支同步：发布分支经 PR 合入 `main` 与 `develop`，并更新 `WORK_STATE.md` 与 `planning/ISSUE_CATALOG.csv`。

## 10. 更新资产与签名门禁（脚本）

| 脚本 | 作用 | 退出码 |
|---|---|---|
| `scripts/acceptance/verify-update-assets.ps1` | **只读**核验 `latest.yml` / `<installer>.blockmap` / 安装包三者一致（`sha512` Base64、`size`、版本与文件名、blockmap 结构与覆盖长度、`SHA256SUMS.txt`；可选 `-VerifyBlockChecksums` 逐块 blake2b-18），输出 `RESULT: PASS / FAIL` | `0` PASS · `1` FAIL · `2` 参数错误 |
| `scripts/acceptance/ensure-update-assets.ps1` | NSIS 打包后确认 blockmap 存在；`latest.yml` 缺失或与当前安装包不一致时按真实产物生成（electron-builder 产物优先保留）；`-Strict` 时不生成、缺失即失败 | `0` 成功 · `1` 失败 · `2` 参数错误 |
| `scripts/acceptance/update-assets-common.ps1` | 上述脚本与构建脚本共用的函数（Base64 SHA-512、latest.yml YAML 子集解析、blockmap gzip+JSON 读取、安装包解析、原生程序调用封装） | — |

- 三个脚本均为 **UTF-8 with BOM** 保存：Windows PowerShell 5.1 读取无 BOM 文件按 ANSI 解析，中文会乱码并导致解析失败。
- 兼容 Windows PowerShell 5.1 与 PowerShell 7（未使用三元、`??`、`&&`）。

## J4 隔离候选（CCR-029）

普通、review、候选分树构建，禁止复用资料。 详见[接口及存储规范](../04-api/06-Confirmed-Decision-Memory-Contract-v0.1.md)。
