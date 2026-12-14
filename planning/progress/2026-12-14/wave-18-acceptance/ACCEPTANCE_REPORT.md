# Wave 18 验收报告（2026-12-14）

- **范围**：`M18-BE-001` / `M18-FE-001` / `M18-BE-002` / `M18-BE-003` / `M18-FE-002` / `M18-FE-003` / `M18-OPS-001` / `M18-QA-001`
- **分支 / worktree**：`feat/wave-18-observability-recluster-update` @ `F:\chongwu\wt-wave-18`（基于 `develop` `9e96ea9`）；PR [#108](https://github.com/nieshengkang/meeting-copilot/pull/108)
- **裁决与契约**：`CCR-014`（日志滚动 + 脱敏诊断包重新入范围）与 `CCR-018`（Schema v7 逐句声纹 + 重聚类接口）已获人工 CTO 批准；`OD-034` 关闭；`OD-041`（更新源托管）与 `OD-042`（签名证书）为外部依赖
- **Schema / 依赖**：`SCHEMA_VERSION = 7`（新增 `utterance_voiceprints`）；前端新增 `electron-updater@6.8.11`；后端零新增依赖

---

## 1. 全量门禁（2026-12-14 本机实测）

| 检查 | 命令 | 结果 |
|---|---|---|
| 架构门禁 | `python tools/check-architecture.py` | **5/5 PASS，0 违规** |
| 门禁与评测单测 | `python -m unittest discover -s tools -p "test_*.py"` | **47 OK** |
| 后端 | `pytest backend/tests -q` | **389 passed** |
| 契约冒烟 | `pytest e2e -q -rs` | **34 passed，0 skip**（首轮 1 条 `test_m1_contract_smoke` 启动握手超时为偶发，单独与全量重跑均通过） |
| 前端类型 | `npm --prefix frontend run typecheck` | **PASS** |
| 前端单测 | `npm --prefix frontend test` | **57 files / 297 passed** |
| 前端构建 | `npm --prefix frontend run build` | **PASS** |
| PyInstaller 冻结后端真冒烟 | `scripts\build-win-installer.ps1` `[3/8]` | **12/12 PASS**（`version=1.11.0`，导出项 `0.91s`） |
| 安装包尾段（签名 / 更新资产 / 一致性核验） | `… -SkipBackendBuild -SkipBackendSmoke` | **Build Succeeded**；`verify-update-assets` **PASS 11 / FAIL 0 / SKIP 3**（`latest.yml` 的 sha512 / size 与安装包一致，blockmap 13,279 块覆盖完整） |

## 2. 逐 Issue 结论

| Issue | 结论 | 证据 |
|---|---|---|
| `M18-BE-001` 后端日志滚动 + 诊断包导出 | `DONE` | [M18-BE-001_REPORT.md](../wave-18-observability/M18-BE-001_REPORT.md) |
| `M18-FE-001` 主进程日志 + 导出入口 | `DONE` | [M18-FE-001_REPORT.md](../wave-18-observability/M18-FE-001_REPORT.md) |
| `M18-BE-002` 逐句声纹 + 重聚类建议（Schema v7） | `DONE` | [M18-BE-002_REPORT.md](../wave-18-recluster/M18-BE-002_REPORT.md) |
| `M18-BE-003` 重聚类接口 + 清理覆盖 | `DONE` | [M18-BE-003_REPORT.md](../wave-18-recluster/M18-BE-003_REPORT.md) |
| `M18-FE-002` 会议页重聚类 diff | `DONE` | [M18-FE-002_REPORT.md](../wave-18-recluster/M18-FE-002_REPORT.md) |
| `M18-FE-003` 自动更新 | `DONE`（端到端安装 `NOT_EXECUTED`，见 §4） | [M18-FE-003_REPORT.md](../wave-18-update/M18-FE-003_REPORT.md) |
| `M18-OPS-001` 发布资产 + 签名接入 | `DONE`（签名验证 `NOT_EXECUTED`，见 §4） | [M18-OPS-001_REPORT.md](../wave-18-update/M18-OPS-001_REPORT.md) |
| `M18-QA-001` 全量门禁与归档 | `DONE` | 本报告 |

## 3. 关键结果

- **可观测性**：后端与 Electron 主进程日志按天滚动（7 天 / 50 MB，沿用脱敏过滤器）；`GET /api/v1/diagnostics/export` 以白名单组装 `diagnostics.json` / `settings.json` / `logs/`；注入假密钥后包内不出现（变异校验：关闭导出期脱敏后假密钥立即出现）；`MC_LOG_FILE_ENABLED=false` 时包内**不含** `logs/`（fail-closed）；启动窗「打开日志目录」指向真实日志目录。
- **全局声纹重聚类**：逐句 192 维向量落库（768 字节 / 句，不存音频）；numpy 平均链接聚类，`N=3000` 建议耗时约 0.33s；建议只读幂等，应用后归属与质心一致；仅移除未改名的空说话人（改名的保留，fail-safe）；声纹清理与会议删除级联覆盖新表。
- **自动更新**：`electron-updater` generic provider，更新源由构建期 `MC_UPDATE_URL` 注入，未配置时不发起任何请求、不内置 Token；后台下载校验 SHA512，会议中推迟安装提示。
- **发布资产**：构建产出并核验 `latest.yml` / `.blockmap`；签名步骤 fail-closed（未配置证书时明确标注未签名）。

## 4. 未达成与外部依赖

- **`OD-041` 更新源托管**：仓库为私有，GitHub provider 需 Token 不能内置；实现按可配置地址先行，**真实更新下载 / 安装 `NOT_EXECUTED`**。
- **`OD-042` 代码签名证书**：未采购，本机无 `signtool.exe`；**签名与验签 `NOT_EXECUTED`**。
- **真实声纹模型（sherpa-onnx CAM++）**：全部测试使用合成 192 维向量；阈值校准与误合并率 `NOT_EXECUTED`。
- 前端与后端诊断包 / 重聚类接口的真实桌面联调 `NOT_EXECUTED`（接口契约已对齐，测试为 jsdom / mock）。

## 5. Mock / Real 边界（Anti-Fake）

- **REAL**：真实 FastAPI 应用与跨进程子进程、真实 SQLite（含 Schema v7 迁移与级联）、真实 zip 导出、真实 WebSocket 会话、冻结 PyInstaller 后端 12 项冒烟、真实 NSIS 打包与更新资产核验、真实前端构建。
- **MOCK / 替身**：LLM / Embedding / ASR（Mock 与回放）、声纹向量（合成 192 维）、前端 Vitest（jsdom + mock 事件 / mock `electron-updater`）。
- **NOT_EXECUTED**：见 §4。

## 6. 遗留与风险

1. 单日日志单独超过 50 MB 时总量会超限（当日文件不删）；后端日志量级下不预期发生。
2. 命名判定为启发式：用户恰好把说话人改成默认形式（如「他人 3」）时，变空仍可能被移除。
3. `N > 4000` 的超长会议走内存更省的实现（`N=5000` 约 6s），超出 AC 范围但功能正确。
4. 主仓库开发环境需 `npm install` 才会带上 `electron-updater`（本 worktree 使用本地 node_modules）。
5. `frontend/src/types/bridge.ts` 未同步渲染层新增的桥接方法（局部类型扩展），建议后续统一。
6. 重聚类建议列表未做虚拟化；诊断包以前端 blob 下载，界面拿不到最终保存路径。
7. 诊断包导出与重聚类的 WS 事件计数为进程内存计数，重启归零。

## 7. 回滚

- 提交可按 Issue revert；`utterance_voiceprints` 表可保留（无业务依赖）；关闭文件日志与清空 `MC_UPDATE_URL` 均为配置级回滚。
