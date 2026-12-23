# Wave 18 验收报告（2026-12-14，独立 Reviewer 复审修复后）

- **范围**：`M18-BE-001` / `M18-FE-001` / `M18-BE-002` / `M18-BE-003` / `M18-FE-002` / `M18-FE-003` / `M18-OPS-001` / `M18-QA-001`
- **分支 / worktree**：`feat/wave-18-observability-recluster-update` @ `F:\chongwu\wt-wave-18`（基于 `develop` `9e96ea9`）；PR [#108](https://github.com/nieshengkang/meeting-copilot/pull/108)
- **裁决与契约**：`CCR-014`（日志滚动 + 脱敏诊断包重新入范围）与 `CCR-018`（Schema v7 逐句声纹 + 重聚类接口）已获人工 CTO 批准；`OD-034` 关闭；`OD-041`（更新源托管）与 `OD-042`（签名证书）为外部依赖
- **Schema / 依赖**：`SCHEMA_VERSION = 7`（新增 `utterance_voiceprints`）；前端新增 `electron-updater@6.8.11`（`dependencies` 仅此一项，渲染层依赖归入 `devDependencies`）；后端零新增依赖

---

## 1. 全量门禁（2026-12-14 本机实测）

| 检查 | 命令 | 结果 |
|---|---|---|
| 架构门禁 | `python tools/check-architecture.py` | **5/5 PASS，0 违规** |
| 门禁与评测单测 | `python -m unittest discover -s tools -p "test_*.py"` | **47 OK** |
| 后端 | `pytest backend/tests -q` | **389 passed** |
| 契约冒烟 | `pytest e2e -q -rs` | **34 passed，0 skip**（首轮 1 条 `test_m1_contract_smoke` 启动握手超时为偶发，单独与全量重跑均通过） |
| 前端类型 | `npm --prefix frontend run typecheck` | **PASS** |
| 前端单测 | `npm --prefix frontend test` | **57 files / 297 passed**（复审修复后 298） |
| 前端构建 | `npm --prefix frontend run build` | **PASS** |
| PyInstaller 冻结后端真冒烟 | `scripts\build-win-installer.ps1` `[3/8]` | **12/12 PASS**（`version=1.11.0`，导出项 `0.78s`；完整构建，含复审修复后的后端）— [证据](evidence/frozen-smoke-12-of-12.txt) |
| 完整构建（重新冻结 + 冒烟 + 打包 + 签名 / 更新资产 / 一致性核验） | `scripts\build-win-installer.ps1` | **Build Succeeded**；`verify-update-assets` **PASS 11 / FAIL 0 / SKIP 3**；`app.asar` **10.8 MB**（依赖拆分前 46.1 MB；`v1.11.0` 为 8.5 MB），安装包 262.04 MB（SHA256 `F6FA2D83…5DB80`，未签名）— [证据](evidence/installer-full-build.txt) |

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

- **可观测性**：后端与 Electron 主进程日志按天滚动（7 天 / 50 MB，沿用脱敏过滤器）；`GET /api/v1/diagnostics/export` 以白名单组装 `diagnostics.json` / `settings.json` / `logs/`，其中 `logs/` 同时包含**后端 `backend-*.log` 与主进程 `electron-*.log` 两份日志**（其它前缀一律不进包）；注入假密钥后包内不出现（变异校验：关闭导出期脱敏后假密钥立即出现）；`MC_LOG_FILE_ENABLED=false` 时包内**不含** `logs/`（fail-closed）；主进程开关解析与后端同口径（`0 / false / no / off`）；启动窗「打开日志目录」指向真实日志目录；日志读取与打包在 `asyncio.to_thread` 中执行，不阻塞事件循环。
- **全局声纹重聚类**：逐句 192 维向量落库（768 字节 / 句，不存音频）；numpy 平均链接聚类，`N=3000` 建议耗时约 0.33s（Reviewer 复测最坏情形 0.41s）；建议只读幂等，应用后归属与质心一致；仅移除未改名的空说话人（改名的保留，fail-safe）；声纹清理与会议删除级联覆盖新表。
- **自动更新**：`electron-updater` generic provider，更新源由构建期 `MC_UPDATE_URL` 注入，未配置时不发起任何请求、不内置 Token；拒绝内嵌凭据的 URL；后台下载校验 SHA512，会议中推迟安装提示。
- **发布资产**：构建产出并核验 `latest.yml` / `.blockmap`；签名步骤 fail-closed（未配置证书时明确标注未签名）。

## 4. 未达成与外部依赖

- **`OD-041` 更新源托管**：仓库为私有，GitHub provider 需 Token 不能内置；实现按可配置地址先行，**真实更新下载 / 安装 `NOT_EXECUTED`**。发布 `v1.12.0` 时不得注入 `MC_UPDATE_URL`，直到 `OD-041` 落地并完成一次端到端验证。
- **`OD-042` 代码签名证书**：未采购，本机无 `signtool.exe`；**签名与验签 `NOT_EXECUTED`**（含签名兜底路径的 blockmap 重建）。
- **真实声纹模型（sherpa-onnx CAM++）**：全部测试使用合成 192 维向量；阈值校准与误合并率 `NOT_EXECUTED`。
- **诊断包导出的真实桌面验证：已通过（2026-12-14，`v1.12.0`）**——真实 Windows 11 桌面导出，两份日志齐全、无敏感信息，见 [真机诊断包抽查记录](../wave-18-real-acceptance/REAL_MACHINE_DIAGNOSTICS_CHECK.md)；`M17-QA-003` AC-5 达成。
- 重聚类界面的真实桌面联调 `NOT_EXECUTED`（接口契约已对齐，测试为 jsdom / mock；抽查时未开会）。

## 5. Mock / Real 边界（Anti-Fake）

- **REAL**：真实 FastAPI 应用与跨进程子进程、真实 SQLite（含 Schema v7 迁移与级联）、真实 zip 导出、真实 WebSocket 会话、冻结 PyInstaller 后端 12 项冒烟、真实 NSIS 打包与更新资产核验、真实前端构建。
- **MOCK / 替身**：LLM / Embedding / ASR（Mock 与回放）、声纹向量（合成 192 维）、前端 Vitest（jsdom + mock 事件 / mock `electron-updater`）。
- **NOT_EXECUTED**：见 §4。

## 6. 主控裁决（复审后；第 1 条待人工 CTO 确认）

1. **文件日志默认开启**（`MC_LOG_FILE_ENABLED` 默认 `true`）：保持开启。理由——写入前已脱敏、仅落本机数据目录、7 天保留、可通过环境变量 `MC_LOG_FILE_ENABLED` 关闭（不是界面开关）；后端链路由真实子进程 e2e 覆盖，主进程链路由真实文件系统单测覆盖；与既往主进程能力（托盘、全局快捷键、PDF 导出窗口）的验证口径一致。真实桌面验证已登记到 `M17-QA-003`（Issue 第 6 项 / AC-5 与台账）。如需改为默认关闭，需改后端默认值（`config.py` 两处）与主进程 `isFileLoggingEnabled` 的 `undefined → true`，并同步 Contract 01 §1 与两处默认开启断言。
2. **诊断包含两份日志**（CCR-014 条款）：已按条款落地，不再收窄为仅后端日志。
3. **渲染层依赖归入 `devDependencies`**：仅 `electron-updater` 留在 `dependencies`，asar 由 46.1 MB 回到 10.8 MB。

## 7. 遗留与风险

1. 单日日志单独超过 50 MB 时总量会超限（当日文件不删）；后端日志量级下不预期发生。
2. 命名判定为启发式：用户恰好把说话人改成默认形式（如「他人 3」）时，变空仍可能被移除。
3. `N > 4000` 的超长会议走内存更省的实现（`N=5000` 约 5~6s），超出 AC 范围但功能正确。
4. 主仓库开发环境需 `npm install` 才会带上 `electron-updater`（本 worktree 使用本地 node_modules）。
5. `frontend/src/types/bridge.ts` 未同步渲染层新增的桥接方法（局部类型扩展），建议后续统一。
6. 重聚类建议列表未做虚拟化；诊断包以前端 blob 下载，界面拿不到最终保存路径。
7. WS 事件计数为进程内存计数，重启归零；`settings.json` 含本机音频设备 ID（非密钥，但属机器可识别信息）。
8. Reviewer Low 观察项（未处理，已记录）：应用接口未校验目标说话人是否属于本会议（`L-3`）；渲染层未处理 `speaker.updated.removed`（`L-4`，apply 后有刷新兜底）；会议进行中陈旧 diff 的「接受」未禁用（`L-5`，点击得 409）；`apply_speaker_assignments` 的逐句读取与按说话人取向量未批量 / 未加索引（`L-2`，`N=3000` 量级可接受）；主进程日志保留窗口按「本地零点 − 6×24h」计算，夏令时切换日多保留一天（`L-10`）；核验脚本在多版本产物并存且未指定安装包时按最新文件核验（`L-8`）。
9. 诊断包日志体积上限约为两个 50 MB（后端与主进程各自限额），`runtime.log_max_total_bytes` 仅表示后端上限；主进程日志的真实桌面样本已于 2026-12-14 抽查通过（见 §4）。

## 8. 独立 Reviewer 审查（2026-12-14）

- **首轮**：无 Blocking；**H-1** 诊断包未包含主进程日志（与 CCR-014「两份日志」条款不一致且未披露）；**M-1** asar 体积 8.5 → 46.1 MB；**M-2** 文件日志默认开启与「未完成验收默认 fail-closed」的张力；**M-3** 台账不一致与证据缺口；**M-4** 主进程与后端的开关解析不一致；另有 10 条 Low。
- **已修复**：H-1（同时收集 `electron-*.log`，其它前缀不进包；Contract 01 §3.7、单测与 e2e 同步）；M-1（依赖拆分，asar 10.8 MB）；M-2（见 §6 裁决 1）；M-3（`ISSUE_CATALOG` 证据列、`WAVE_18_PLAN` 状态、Runbook 冒烟数 12/12、本报告证据归档）；M-4（`isFileLoggingEnabled` 同口径解析 + 单测）；`L-1`（导出组装移入 `asyncio.to_thread`）；`L-6`（更新源 URL 拒绝内嵌凭据 + 单测）。
- **合并建议**：可在 `OD-041` / `OD-042` 未达成的前提下合入（两条链路均 fail-closed，未配置时不产生任何行为）。
- **复审期间另修复 1 处真实缺陷**：`3b70a35`（`wave18FileLogger` 断言硬编码 UTC+8 时间戳，CI 的 UTC 时区会失败）；前端用例数因此由 297 增至 298。
- **复审（第二轮）**：无 Blocking / High；H-1、M-1、M-3、M-4、L-1、L-6 经独立复现确认修复；M-2 降级为「已裁决、待人工 CTO 确认」；新增 M-5（冻结产物与安装包证据来自修复前后端）→ 已补完整构建并重出证据；L-a / L-c / L-d / L-e / L-f / L-g 已处理。
- **CTO 决定（2026-12-14）**：批准合入 PR #108；文件日志默认开启按主控裁决保持现状（未另行指示；如需默认关闭为后续小改动）。
- **真机抽查（2026-12-14）**：人工 CTO 导出 `v1.12.0` 诊断包，主控只读扫描——Token 均为 `***`，无 API Key / 密码 / Bearer / JWT / 邮箱 / URL 凭据，无转写、知识库正文、音频、声纹；两份日志齐全。详见 [真机诊断包抽查记录](../wave-18-real-acceptance/REAL_MACHINE_DIAGNOSTICS_CHECK.md)。

## 9. 回滚

- 提交可按 Issue revert；`utterance_voiceprints` 表可保留（无业务依赖）；关闭文件日志与清空 `MC_UPDATE_URL` 均为配置级回滚。

## 10. 补充真实证据（2026-12-23）

- **真实 ONNX 官方样本推理校验（`scripts/verify_diarization_real_models.py`，exit `0`）**：证据归档于 [verification.json](../../2026-12-23/diarization-real-models/verification.json)。
  - 本地 `pyannote-segmentation-3.0.onnx` 与 `3dspeaker_speech_campplus_sv_zh-cn_16k-common.onnx`（192 维）通过 SHA-256 校验；
  - 官方 4 人中文样本 A→B→A（`[0, 1, 0]`，`aba_detected=true`）与短句 A→B→A（`[1, 2, 1]`，`short_aba_detected=true`）均检出交替说话人；
  - 余弦相似度：`A_vs_A2 = 0.776215`、`A_vs_B = 0.205079`、`A2_vs_B = 0.185008`；
  - CPU 耗时：首次冷启提取（含模型加载）`3099.5 ms`，后续 `embedding_B = 89.2 ms`、`embedding_A2 = 71.2 ms`，`segment_turns_on_aba = 515.0 ms`、`segment_turns_on_short_aba = 71.9 ms`。
- **仍未执行（`NOT_EXECUTED`）**：真实多人会议误合并率与切分阈值校准、Wave 18 会后重聚类界面（`M18-FE-002`）真实桌面联调。
