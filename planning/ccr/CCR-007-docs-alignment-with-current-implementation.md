# CCR-007 文档与实现对齐（Docs Alignment with Current Implementation）

- **提出方**：主控 AI（lead），2026-12-11
- **关联任务 / Issue**：文档审计与对齐专题（docs-only + 版本号对齐，无新增 Issue 编号）
- **当前 Contract**：`docs/04-api/01 ~ 05`、`docs/02-architecture/02-企业级UI设计规范-v1.1.md`、`AGENTS.md`、`README.md`、`start-desktop.bat`、`.github/workflows/ci.yml`（注释）、`docs/03-database/README.md`、`docs/07-testing/README.md`、`docs/08-engineering/README.md`、`docs/09-deployment/README.md`
- **发现的问题**（人话）：多份文档停留在早期里程碑，与已发布的 `v1.9.0` 功能不一致——UI 规范仍把已废除的 360° 圆盘写成规范、契约里的快捷键 / 事件 / 环境变量 / 热词规则与实现不符、权威链上的数据库 / 测试 / 工程 / 部署文档仍是占位、后端上报版本号 `0.1.0` 与产品版本 `1.9.0` 不一致。照这些文档开发或验收会做错。
- **是否已有 SSOT / PRD 支撑**：`YES`——12 / 15 / 16 / 17 / 18 号裁决与 `v1.9.0` 发布说明已定义现状；SSOT 与 PRD 原稿按制度**不修改**。
- **建议变更**：见下文「变更清单」。
- **影响范围**：
  - 模块影响：无业务逻辑变更；仅后端版本常量与 Electron 握手兜底常量；
  - API 影响：`GET /api/v1/health` 与 `server.ready` 的 `version` **字段值**由 `0.1.0` 变为 `1.9.0`，字段结构与语义不变；
  - Schema / DB 影响：无（`SCHEMA_VERSION` 仍为 `6`）；
  - Event / 异步任务影响：无（无新增 / 删除事件类型）；
  - 前端 / 客户端影响：`backendManager.parseServerReadyLine()` 缺失 `version` 时的兜底值改为 `1.9.0`；
  - 测试影响：无新增 / 删除用例；现有断言使用符号常量（`APP_VERSION`）或 mock 值，不受影响。
- **是否涉及产品裁决**：`NO`（仅技术契约遗漏与文档陈旧；产品规则以既有裁决为准）。

---

## 1. 审批

- **人工 CTO（操作者）**：2026-12-11 在本会话批准「修复这些」。
- **保护基线文件变更**（`.ai/OWNERSHIP.md` / `.github/CODEOWNERS`）：`docs/04-api/01 ~ 05`（状态、条目与文末修订记录）、`AGENTS.md`（标题、检查命令说明、13 / 18 号索引注解、尾注）、`docs/02-architecture/02`（状态横幅）、新增 `docs/02-architecture/03-企业级UI设计规范-v1.2.md`。
- **未修改**：`docs/00-ssot/**` 与既有 `docs/01-prd/**` 原稿（含 13 号裁决状态行）。后续追加：2026-12-11 人工 CTO 就本 CCR 遗留项 3 作出 [19 号增量裁决](../../docs/01-prd/19-文档承诺能力暂不实施增量裁决-v1.0.md)，为独立审批项。

## 2. 变更清单

| 文件 | 变更 |
|---|---|
| `docs/04-api/01-Local-Core-Contract-v0.1.md` | 状态 `Draft` → `Approved`；`MC_DATA_DIR` 更正为「日志不落盘」；`MC_LOG_LEVEL` 补全 5 级；新增 Electron 侧与 `MC_DIARIZATION_MODELS_DIR` 环境变量表；`control` 动作补全并指向 Contract 03 §5.4；§4.2 由「预留」改为「已启用」，说明解释失败走通用 `error`；`version` 示例对齐 `1.9.0` 并写明版本同步规则；补 `explain.min_chars` / `speaker_switch_min_chars` 可选字段；新增「修订记录」 |
| `docs/04-api/02-Knowledge-Base-Contract-v0.1.md` | 删除知识库条款去除草案问号并与实现对齐（仅保护 `default`）；超长单行补 `MAX_SINGLE_TABLE_ROW_CHARS = 6000`；上传进度说明改为「未实现 `kb.document.status`」；新增「修订记录」 |
| `docs/04-api/03-Realtime-Audio-ASR-Contract-v0.1.md` | 状态 `Draft` → `Approved`；适用阶段去除单厂商表述；§4.3 回放 provider 列表与 `ProviderRegistry` 对齐；§5.1 `status` 补 `real_audio_capture`；§5.6 `speaker.updated` 补 `updated_at`；新增「修订记录」 |
| `docs/04-api/04-Semantic-Explain-Ask-Overlay-Contract-v0.1.md` | 状态 `Draft` → `Approved`；§1.1 阈值「可配置」限定为 API 层；§1.2 `explain.error` 更正为通用 `error`；§5 悬浮窗契约按 Wave 8 实现更新（`Alt+Shift+M`、`contentProtection` / `collapsed` / `focusMain`、尺寸与透明度默认值）；新增「修订记录」 |
| `docs/04-api/05-Summary-History-Glossary-Usage-Contract-v0.1.md` | 状态 `Draft` → `Approved`；§1.3 热词规则更新为 Wave 12 三级聚合并指向 Contract 03 §2.7；新增 §1.6 会议沉淀回知识库；新增「修订记录」 |
| `docs/02-architecture/03-企业级UI设计规范-v1.2.md`（新增） | 以 Xiaoqi 8 屏与 Wave 8 / 13 / 15 现状重写：令牌表、壳层尺寸、启动与首次进入、八屏要点、快捷键、骨架屏体系、文案表、遗留组件 |
| `docs/02-architecture/02-企业级UI设计规范-v1.1.md` | 状态改为 `SUPERSEDED` 并加取代横幅（保留为历史稿） |
| `docs/03-database/README.md` | 补齐 14 张表基线、索引、实体关系、初始化与迁移约定、LanceDB 存储模型、隐私与清理 |
| `docs/07-testing/README.md` | 补齐门禁命令、套件矩阵、DoD、Mock / Real 边界、本机实测基线、证据归档与已知缺口 |
| `docs/08-engineering/README.md` | 补齐治理文件、分支策略、架构门禁、CI 流水线、开关清单、所有权、CCR 流程、设计稿映射、发布流程 |
| `docs/09-deployment/01-上线部署Runbook-v1.0.md`（新增）+ `README.md` | 交付物、前置依赖、数据目录、环境变量、安装、10 项冒烟清单、升级 / 回滚、开关核对单、故障排查 |
| `AGENTS.md` | 标题注明「规则基线 SSOT v1.0，现行产品版本以 WORK_STATE 为准」；「检查命令」去掉 M1 时态；13 号索引标注模型范围已被 16 号扩展；18 号索引标注已随 `v1.8.0` 落地；尾注说明 SSOT §5 索引范围、CCR 台账与现行 UI 规范 |
| `README.md` | 补版本号、快速开始、构建发布、门禁命令、目录结构与完整真相源入口 |
| `start-desktop.bat` | 虚拟环境缺失提示改为 `pip install -e .\backend[dev]`（仓库无 `requirements.txt`） |
| `.github/workflows/ci.yml` | 契约冒烟注释与步骤名补齐 Wave 7 / 11 / 12 / 14（仅注释） |
| `backend/app/__init__.py`、`backend/pyproject.toml` | `APP_VERSION` 与包版本 `0.1.0` → `1.9.0` |
| `frontend/electron/backendManager.ts` | 握手缺失 `version` 时的兜底值 `0.1.0` → `1.9.0` |

## 3. 验证（2026-12-11，本机 Windows x64，Python 3.13.14，Node 22）

| 检查 | 命令 | 结果 |
|---|---|---|
| 架构门禁 | `python tools/check-architecture.py` | 5/5 PASS，0 违规 |
| 门禁自测 | `python -m unittest discover -s tools -p "test_*.py" -q` | 10/10 OK |
| 后端 | `pytest backend/tests -q` | 276 passed |
| 前端类型 | `npm --prefix frontend run typecheck` | PASS |
| 前端单测 | `npm --prefix frontend test` | 44 files / 204 passed，0 skipped |
| 前端构建 | `npm --prefix frontend run build` | PASS |
| 契约冒烟 | `pytest e2e -q`（清空 `HTTP_PROXY` / `HTTPS_PROXY` / `ALL_PROXY` / `NO_PROXY`） | 27 passed |

**Mock / Real 边界**：本轮为文档与版本常量对齐，未执行 Windows 真机音频、真实云端 Key、PyInstaller 冻结与安装包打包（`NOT_EXECUTED`）；CI 口径仍为 Mock LLM / Embedding + Replay。

## 4. 回滚方案

- 文档：`git checkout -- docs/ AGENTS.md README.md start-desktop.bat .github/workflows/ci.yml`（新增文件直接删除）。
- 版本常量：`backend/app/__init__.py`、`backend/pyproject.toml`、`frontend/electron/backendManager.ts` 改回 `0.1.0`。
- 无数据与 Schema 影响，无需数据回滚。

## 5. 遗留风险与后续项

1. SSOT §4.2「30 字」、§2 M3「腾讯云 ASR」、M6 已交付项与 §5 裁决索引（仅到 10 号）仍与现状不一致；按制度不改原文，仅在 `AGENTS.md` §6 标注。
2. PRD 仍为「待评审」状态且含 `keytar`、`Ctrl+Shift+*`、单厂商 ASR 等历史条款；同上不改原文。
3. 文档承诺但未实现：日志按天滚动与诊断包导出（PRD §9 / SSOT §4.5）、PRD §10 数据指标、Rerank、自定义 System Prompt、输出区块按块裁剪、文件夹导入、余额不足全局横幅、「是否保留音频 / 一键清空业务数据」。**已由 [19 号增量裁决](../../docs/01-prd/19-文档承诺能力暂不实施增量裁决-v1.0.md)（2026-12-11）裁定 V1 暂不实施**；重新进入范围须新裁决。
4. `e2e/test_wave14_usage_insights_smoke.py` 未设 `trust_env=False`，本机 `NO_PROXY` 含 `[::1]` 时失败。**已于 2026-12-11 修复（A1）**。
5. `MeetingActionDial.tsx` 与 `OnboardingModal.tsx` 为无生产引用的遗留组件，仍被历史单测引用。**已于 2026-12-11 清理（A2）**：组件与仅覆盖它们的单测用例已删除，`mc.ui.dialPosition` 作为历史键保留。
6. 工作区另有未提交的在途改动（`network.py` 上游错误透传、`chunker.py` 表头截断及对应测试），不在本 CCR 范围内。
