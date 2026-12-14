# Wave 18 研发计划（可观测性 × 会议结束全局声纹重聚类 × 自动更新与签名）

- **状态**：`IN_PROGRESS`（2026-12-14 人工 CTO 指示开启；`CCR-014` / `CCR-018` 随本波批准；`OD-041` / `OD-042` 为外部依赖）
- **基线版本**：`v1.11.0`（`main = develop = v1.11.0`；`DONE 72`）
- **上位依据**：[SSOT §4.5](../docs/00-ssot/01-SSOT-Meeting-Copilot-v1.0.md)（诊断包脱敏） · [19 号裁决](../docs/01-prd/19-文档承诺能力暂不实施增量裁决-v1.0.md)（#1 / #2 经 CCR-014 重新入范围） · [Contract 03](../docs/04-api/03-Realtime-Audio-ASR-Contract-v0.1.md) · [03-database](../docs/03-database/README.md)（Schema v7）
- **契约与后端影响**：Contract 01 新增诊断包导出接口（CCR-014）；Contract 03 新增重聚类接口、03-database 升 `SCHEMA_VERSION = 7`（CCR-018）；前端新增 `electron-updater` 依赖
- **来源**：`v1.11.0` 发布后的下一步建议（可观测性 / 自动更新与签名 / 声纹重聚类）

---

## 1. 本波做什么 / 明确不做什么

### In Scope

1. **可观测性（`M18-BE-001` / `M18-FE-001`，CCR-014）**
   - 后端与 Electron 主进程日志按天滚动（`MC_DATA_DIR/logs/`，保留 7 天 / 总量 50 MB，沿用既有脱敏过滤器）；
   - 一键导出**脱敏诊断包**（日志 + 版本与环境 + 设置快照 + WS 事件计数；不含音频、转写正文、知识库正文、密钥、声纹）；
   - 启动窗「打开日志目录」改为真实日志目录。
2. **会议结束全局声纹重聚类（`M18-BE-002` / `M18-BE-003` / `M18-FE-002`，CCR-018，Schema v7）**
   - 逐句保存 192 维声纹向量（仅向量，不落音频）；会议结束后对全量向量做平均链接层次聚类，给出「建议归属」diff，用户一键接受 / 放弃；
   - 声纹清理接口与会议删除级联覆盖新表。
3. **自动更新与签名接入（`M18-FE-003` / `M18-OPS-001`）**
   - 引入 `electron-updater`（`generic` provider，更新源由构建期 `MC_UPDATE_URL` 注入；**不内置任何 Token**）；启动静默检查 + 设置页「检查更新」；后台下载并校验 SHA512，提示重启安装；
   - 发布流程补充 `latest.yml` / `.blockmap` 资产与签名步骤（`CSC_LINK` / `CSC_KEY_PASSWORD`）。
4. **全量门禁与验收归档（`M18-QA-001`）**

### Out of Scope（严禁越界）

- 不做 VAD 门控 / 本地 ASR / MCP Server / 屏幕 OCR（`OD-031` / `OD-032` / `OD-033` / `OD-035` 仍 OPEN）；
- 不做 Rerank、文件夹导入、自定义 System Prompt、按块裁剪、PRD §10 产品内指标（19 号裁决其余暂缓项不变）；
- **不保存任何原始音频**；诊断包不得包含音频、转写正文、知识库正文、密钥与声纹向量；
- 不内置 GitHub Token；不把私有仓库 Release 作为更新源；
- 不修改 SSOT / PRD 原文；不触碰 `frontend/electron/{secretStore,settingsTransfer,systemProxy}.ts` 的密钥与代理逻辑。

## 2. 任务队列

| Issue | 角色 | 优先级 | 状态 | Allowed Modules | Forbidden Modules | 依赖 | 核心交付物 |
|---|---|---|---|---|---|---|---|
| [M18-BE-001](issues/wave-18/M18-BE-001.md) | Backend | P0 | `READY` | `backend/app/core/{logging,config}.py`、`backend/app/main.py`、`backend/app/api/routes_diagnostics.py`（新增）、`backend/app/domain/diagnostics/**`（新增）、`backend/tests/test_diagnostics*.py`、`e2e/**`、`docs/04-api/01-…`、`docs/07-testing/**` | `frontend/**`、`backend/app/storage/database.py`、`docs/00-ssot/**`、`docs/01-prd/**` | CCR-014 | 日志滚动 + 诊断包接口 |
| [M18-FE-001](issues/wave-18/M18-FE-001.md) | Frontend | P0 | `READY` | `frontend/electron/{main,backendManager,types,preload}.ts`（日志与 open-logs）、`frontend/src/pages/SettingsPage.tsx`、`frontend/src/services/apiClient.ts`、`frontend/src/types/contract.ts`、`frontend/tests/**` | `frontend/electron/{secretStore,settingsTransfer,systemProxy}.ts`、`backend/**` | `M18-BE-001` | 主进程日志 + 导出入口 |
| [M18-BE-002](issues/wave-18/M18-BE-002.md) | Backend | P0 | `READY` | `backend/app/domain/realtime/{diarizer,recluster,service}.py`、`backend/app/storage/{database,meeting_repo}.py`、`backend/tests/test_*diariz*.py`、`backend/tests/test_recluster.py`、`docs/03-database/**`、`docs/04-api/03-…` | `backend/app/api/**`、`frontend/**`、`docs/00-ssot/**`、`docs/01-prd/**` | CCR-018 | Schema v7 + 逐句声纹 + 重聚类建议 |
| [M18-BE-003](issues/wave-18/M18-BE-003.md) | Backend | P0 | `READY` | `backend/app/api/{routes_realtime,schemas}.py`、`backend/app/domain/realtime/**`、`backend/app/storage/meeting_repo.py`、`backend/tests/**`、`e2e/**` | `frontend/**`、`backend/app/storage/database.py`、`docs/00-ssot/**` | `M18-BE-002` | 重聚类建议 / 应用接口 + 清理覆盖 |
| [M18-FE-002](issues/wave-18/M18-FE-002.md) | Frontend | P1 | `READY` | `frontend/src/pages/MeetingPage.tsx`、`frontend/src/components/meeting/**`、`frontend/src/stores/meetingStore.ts`、`frontend/src/services/apiClient.ts`、`frontend/src/types/contract.ts`、`frontend/tests/**` | `frontend/electron/**`、`backend/**` | `M18-BE-003` | 建议 diff 与接受 / 放弃 |
| [M18-FE-003](issues/wave-18/M18-FE-003.md) | Frontend | P1 | `READY` | `frontend/electron/{main,types,preload,updater}.ts`、`frontend/package.json`、`frontend/electron-builder.yml`、`frontend/src/pages/SettingsPage.tsx`、`frontend/tests/**` | `frontend/electron/{secretStore,settingsTransfer,systemProxy}.ts`、`backend/**` | `OD-041`（更新源） | 自动更新 |
| [M18-OPS-001](issues/wave-18/M18-OPS-001.md) | QA / Ops | P1 | `READY` | `scripts/build-win-installer.ps1`、`scripts/acceptance/**`、`docs/08-engineering/**`、`docs/09-deployment/**` | `backend/app/**`、`frontend/src/**` | `M18-FE-003`、`OD-042`（证书） | 更新资产与签名接入 |
| [M18-QA-001](issues/wave-18/M18-QA-001.md) | QA | P0 | `BACKLOG` | `planning/progress/<date>/wave-18-*/**`、`e2e/**`（仅补测试） | 业务代码实现 | 前 7 项 | 门禁全绿 + 验收报告 |

**专题开发分支**：`feat/wave-18-observability-recluster-update`（独立 worktree）

## 3. 质量门禁（Definition of Done）

1. `python tools/check-architecture.py` 5/5 0 违规；`python -m unittest discover -s tools -p "test_*.py"` 全绿；
2. `pytest backend/tests`、`pytest e2e -v -rs`（0 skip）、前端 `typecheck / test / build` 全绿；
3. 诊断包：注入假密钥后包内**不得出现**；zip 内无音频 / 转写正文 / 知识库正文 / 声纹；无 Token `401`；
4. 重聚类：建议为只读且幂等；应用后转写、派生段与说话人列表一致；`N ≤ 3000` 句建议耗时 < 2s；清理与级联删除覆盖新表；
5. 自动更新：无 `MC_UPDATE_URL` 时不发起任何请求；有更新源时能解析 `latest.yml`、比较版本、下载并校验 SHA512；
6. 验收报告标注 Mock / Real 边界与 `NOT_EXECUTED`（真实更新安装、签名验证、真实声纹模型）。

## 4. 待裁决项与 CCR 清单

| CCR / OD | 主题 | 产品裁决 | 状态 |
|---|---|---|---|
| [CCR-014](ccr/CCR-014-observability-reentry-draft.md) | 日志按天滚动 + 脱敏诊断包重新入范围 | `YES`（19 号裁决 #1 / #2） | **已批准（2026-12-14）** |
| [CCR-018](ccr/CCR-018-utterance-voiceprints-and-recluster.md) | 逐句声纹表（Schema v7）与重聚类接口 | `YES`（Schema + 契约） | **已批准（2026-12-14）** |
| `OD-041` | 自动更新源托管（仓库为私有，不能内置 Token） | — | OPEN |
| `OD-042` | 代码签名证书（类型与采购） | — | OPEN |
| `OD-031` / `OD-032` / `OD-033` / `OD-035` | VAD 门控 / 本地 ASR / MCP / 屏幕 OCR | — | OPEN（不在本波） |

## 5. 后续波次候选（仅登记，不在本波）

| 候选 | 前置 |
|---|---|
| VAD 门控（先做时间映射） | CCR-011 正式条款 + 真实 Key 标定 |
| 本地 ASR 兜底档 / 本地只读 MCP / 屏幕 OCR | CCR-012 / 013 / `OD-035` 裁决 |
| 需求演进时间线 / 未决问题追踪 | 新表 + 新页面 |
| 向量分支 `θ_v` 标定 / CCR-017 后续 | `M17-QA-003` 真实 Embedding 基线 |

## 6. 风险与回滚

| 风险 | 缓解 | 回滚 |
|---|---|---|
| 日志与诊断包泄露敏感信息 | 复用脱敏过滤器；包内容白名单；注入假密钥的回归测试 | 关闭文件日志（`MC_LOG_FILE_ENABLED=false`）并移除入口 |
| 逐句声纹属生物特征数据 | 仅存向量、仅本机、纳入清理与级联删除；不进诊断包 | 删除新表（Schema 回退需 CCR） |
| 重聚类误合并说话人 | 只读建议 + 用户确认；阈值与持久声纹优先 | 放弃应用；建议接口无副作用 |
| 自动更新源被篡改 | HTTPS + `latest.yml` 的 SHA512 校验；签名后启用验签 | 清空 `MC_UPDATE_URL` |
| 更新源 / 证书未就绪 | 实现可配置、默认不检查；端到端安装验证标 `NOT_EXECUTED` | 不影响现有发布流程 |
