# 01 — 上线部署 Runbook v1.0（Windows 桌面端）

- **适用产物**：`Meeting-Copilot-Setup-<version>-x64.exe`（NSIS，Windows x64）+ `SHA256SUMS.txt` + 自动更新资产 `latest.yml` 与 `Meeting-Copilot-Setup-<version>-x64.exe.blockmap`
- **权威依据**：[技术基线](../02-architecture/01-技术基线-v1.0.md)、[Contract 01](../04-api/01-Local-Core-Contract-v0.1.md)、[工程规范](../08-engineering/README.md)、[测试矩阵](../07-testing/README.md)
- **范围**：本机安装、升级、回滚与冒烟验证；不含任何服务端部署（产品为纯本地桌面端，无云端组件）

---

## 1. 交付物与打包形态

| 项 | 内容 |
|---|---|
| 安装包 | `frontend/release/Meeting-Copilot-Setup-<version>-x64.exe`（electron-builder NSIS；非一键安装、per-user、可改安装目录、创建桌面与开始菜单快捷方式、**卸载不删除应用数据**） |
| 校验 | `SHA256SUMS.txt`；安装前用 `Get-FileHash .\Meeting-Copilot-Setup-<version>-x64.exe -Algorithm SHA256` 核对 |
| 更新元数据 | `frontend/release/latest.yml`（`version` / `files[0]{url,sha512,size}` / `path` / `sha512` / `releaseDate`；`sha512` 为安装包 SHA-512 的 **Base64**）；发布到更新源时与安装包同目录，见 §8 |
| 差分更新 | `frontend/release/Meeting-Copilot-Setup-<version>-x64.exe.blockmap`（gzip + JSON v2；`offset + sum(sizes)` 必须等于安装包字节数）；与安装包字节强绑定，签名会改变字节 → 签名必须先于 blockmap 生成 |
| 冻结后端 | `backend/dist/meeting-copilot-backend/meeting-copilot-backend.exe`（PyInstaller `--onedir`，`console=True`），随包复制到 `<resources>/backend/` |
| 声纹模型 | `pyannote-segmentation-3.0.onnx` + `3dspeaker_speech_campplus_sv_zh-cn_16k-common.onnx`，冻结进 `models/diarization`（运行时 `_MEIPASS/models/diarization`） |
| 签名 | 默认未签名（构建脚本打印「未签名（OD-042 待采购证书）」）；配置 `CSC_LINK` + `CSC_KEY_PASSWORD` 后启用 Authenticode，流程与证书轮换见 §9 |

## 2. 前置依赖

- **操作系统**：Windows 10 21H2+ / Windows 11，x64（V1 不支持 macOS / Linux）。
- **运行时**：安装包自带 Electron 与冻结 Python 后端，**无需另装 Python**。源码态运行需 Python 3.11+（本机 3.13.14）虚拟环境与 Node 22。
- **云端凭据**（按需）：实时 ASR（火山引擎豆包 / 阿里云百炼 / 腾讯云）、LLM（OpenAI 兼容端点）、Embedding。首次启动后在「系统设置 → 模型与服务商」配置；密钥经 Electron `safeStorage`（Windows DPAPI）加密存于 `secrets.enc`，后端仅内存持有。
- **声纹模型**：安装包内置；源码态用 `backend\.venv\Scripts\python.exe scripts\download_diarization_models.py` 下载并 SHA-256 校验（`--check` 仅校验）。
- **网络**：默认 `auto`（直连优先，失败回退系统代理）；代理只来自本机设置或 Electron 显式解析的 Windows 系统代理，禁止继承环境代理。

## 3. 数据目录与文件

| 路径 | 内容 | 说明 |
|---|---|---|
| `%APPDATA%\Meeting Copilot\` | 打包态 `userData`（源码态为 `%APPDATA%\meeting-copilot-frontend\`；`--user-data-dir` 可覆盖） | `app.setPath('userData', …)` 仅在打包态且未显式指定时生效 |
| `…\secrets.enc` | DPAPI 加密密钥库 | 严禁明文；导出设置包不含代理密码 |
| `…\desktop-prefs.json` | 窗口边界、悬浮窗透明度 / 防共享、快捷键、窗口主题 | 非敏感 |
| `…\data\`（或 `MC_DATA_DIR`） | `meeting_copilot.db`（SQLite，WAL）、`kb_files/<kb_id>/<doc_id><ext>`、`lancedb/` | 业务数据；卸载不删除 |
| 日志 | `logs/backend-YYYY-MM-DD.log`、`logs/electron-YYYY-MM-DD.log`（按本机自然日滚动，各保留 7 天、上限 50 MB；同时写 `stderr`；`MC_LOG_FILE_ENABLED=false` 时关闭落盘） | 启动窗「打开日志目录」打开 `logs/`（未落盘时回退数据目录） |

## 4. 环境变量

后端注入（Electron spawn 时设置，Contract 01 §1）：

| 变量 | 值 / 说明 |
|---|---|
| `MC_HOST` | 固定 `127.0.0.1`（非环回直接拒绝启动） |
| `MC_PORT` | `0`（OS 分配随机端口） |
| `MC_AUTH_TOKEN` | 32 字节以上高熵随机串（主进程生成） |
| `MC_DATA_DIR` | `<userData>/data` |
| `MC_LOG_LEVEL` | `DEBUG` / `INFO` / `WARNING` / `ERROR` / `CRITICAL`（默认 `INFO`） |
| `MC_LOG_FILE_ENABLED` | `true` / `false`（默认 `true`；`false` 时后端日志仅写 `stderr`，不落盘且诊断包不含 `logs/`） |
| `MC_RUNTIME_PROFILE` | `production`（打包态与 `start-desktop.bat` 默认）/ `development`（`--dev`、CI） |
| `MC_REAL_AUDIO_CAPTURE` | 可选显式覆盖；缺省由运行模式派生（production=`true`，development=`false`） |
| `MC_SYSTEM_PROXY_STATE` / `MC_SYSTEM_PROXY_URL` | `unavailable` / `direct` / `proxy`；URL 不得含凭据 |

Electron 侧与可选覆盖：`MC_PYTHON_BIN`、`MC_BACKEND_CWD`（源码态）、`MC_BACKEND_URL` + `MC_AUTH_TOKEN`（外部后端模式，不 spawn）、`MC_DATA_DIR`、`MC_RENDERER_URL`（开发态）、`MC_DISABLE_SPLASH=1`、`MC_DIARIZATION_MODELS_DIR`（覆盖声纹模型目录）。

## 5. 安装与首次启动

1. 双击安装包 → 选择安装目录 → 完成（per-user，无需管理员）。
2. 首次启动：启动加载窗（4 个真实阶段，最短显示 `1050ms`，超过 `4s` 显示慢启安抚）→ 首次欢迎页（3 张 STEP 卡 + 4 步流程条）→ 「系统设置 → 模型与服务商」配置密钥并「测试连接」→ 「知识库」导入 PRD → 会议页开始。
3. 启动自检：底部状态栏圆点为绿（本地引擎就绪）；诊断 Popover 可见服务地址、延迟、WS 状态、后端版本与「重启引擎」。

## 6. 发布前冒烟验证清单

| # | 项 | 命令 / 动作 | 通过标准 |
|---|---|---|---|
| 1 | 架构门禁 | `python tools/check-architecture.py` | 5/5 PASS，0 违规 |
| 2 | 门禁自测 | `python -m unittest discover -s tools -p "test_*.py"` | 全部 OK |
| 3 | 后端 | `pytest backend/tests` | 全绿，无未披露 skip |
| 4 | 前端 | `npm --prefix frontend run typecheck && npm --prefix frontend test && npm --prefix frontend run build` | 全绿 |
| 5 | 契约冒烟 | `pytest e2e/ -v -rs` | 全绿；CI Summary 含 Anti-Fake 披露 |
| 6 | 冻结后端真冒烟 | `scripts\build-win-installer.ps1` 内 `[3/8]`（`scripts\smoke_frozen_backend.py`） | 12/12 PASS |
| 7 | Windows 真机链路 | `backend\.venv\Scripts\python.exe scripts\verify_windows_live_readiness.py` | WASAPI 双路探测通过；数据目录零 `.wav`/`.pcm`；零密钥泄漏 |
| 8 | 声纹真模型 | `backend\.venv\Scripts\python.exe scripts\verify_diarization_real_models.py` | 分割 + CAM++ 相似度与延迟证据输出 |
| 9 | 安装包 | 安装 → 启动 → 导入回放开会 → 结束 → 纪要 → 卸载 | 全流程可用；卸载后数据目录保留 |
| 10 | 校验 | `Get-FileHash` 对比 `SHA256SUMS.txt` | 一致 |
| 11 | 更新资产一致性 | `powershell -NoProfile -ExecutionPolicy Bypass -File scripts\acceptance\verify-update-assets.ps1 -ReleaseDir frontend\release`（发布前可加 `-VerifyBlockChecksums`） | `RESULT: PASS`（exit 0）；`latest.yml` 的 `sha512` / `size`、blockmap 覆盖长度与安装包三者一致 |
| 12 | 代码签名 | 构建脚本 `[4/8]` / `[6/8]` 输出的 `Get-AuthenticodeSignature` 结果 | 已配置证书时安装包与后端 exe 均为 `Valid`；未配置时打印「未签名（OD-042 待采购证书）」并标 `NOT_EXECUTED` |

> 第 7~9 项为**真机 / 真打包**证据，Linux CI 无法覆盖；未执行时必须在报告中标注 `NOT_EXECUTED`。
> 第 11 项可在任意产物目录只读执行（`scripts\acceptance\verify-update-assets.ps1` 不修改文件）；第 12 项在 `OD-042` 证书采购前恒为未签名，签名验证标 `NOT_EXECUTED`。

## 7. 升级与回滚

### 7.1 现行兼容期（Schema v7 及更早，当前 `v1.13.3`）

**升级**
1. 备份（建议）：停写后复制 `%APPDATA%\Meeting Copilot\data\` 与 `secrets.enc`。
2. 直接安装新版本覆盖旧版本（同一 `appId`）；数据目录与密钥库不变。
3. v7 及更早版本只增不改：`Database.initialize()` 幂等执行 `CREATE TABLE IF NOT EXISTS` 与 `PRAGMA table_info` 检查后的 `ALTER TABLE ADD COLUMN`，旧库自动升级，不删数据。
4. 升级后执行第 6 节第 9 项冒烟。

**回滚（仅限 v7 及更早兼容版本之间）**
1. 卸载当前版本（不勾选删除数据）→ 安装目标兼容旧版本安装包（**此快捷步骤不适用于已升级至 Schema v8 的数据库，见 §7.2**）。
2. 密钥库格式变更需单独评估（当前为单一 `secrets.enc` + DPAPI）。

### 7.2 Schema v8 升级、降级保护与灾难恢复（Wave 22 目标规范 / CCR-024 G1-10，`技术契约已按复审整改待终审 · 尚未实施`）

> **严重警告**：本节**适用于未来获准的 v8 升级**。**原“卸载新版直接安装旧版本即可回滚”的笼统描述对 v8 不再成立。** 未经兼容验证的旧版本（如裸 v7）**不得写入 v8 数据库**。

**升级前强制一致性备份**
1. 停止所有桌面写者，识别并停止可能读取同一数据库的外部 MCP 进程。
2. 通过 SQLite 在线备份 API 或停写并完成 WAL checkpoint 后生成完整一致性副本（含 `secrets.enc`）；**严禁直接复制正在写入的主库文件**。
3. 对副本执行：`PRAGMA integrity_check`（必须返回 `ok`）、`PRAGMA foreign_key_check`（必须 0 行）、`schema_migrations` 版本及关键表行数快照核对。**任一校验失败立即阻断升级迁移。** 副本按本机敏感数据管理。

**迁移失败保护**
- v8 迁移在 `isolation_level=None` 初始化连接上通过唯一一次 `BEGIN IMMEDIATE` 事务执行（核验 `PRAGMA journal_mode=WAL` 与 `PRAGMA foreign_keys=ON` 后按「基线建表 → v6/v7 补丁 → `_apply_schema_v8` → 默认行写入 → 全量结构与 `foreign_key_check` 核验 → `schema_migrations` 登记 → `COMMIT`」顺序执行）；任一步失败必须**完整 `ROLLBACK`** 并阻断业务写入，禁止虚报 v8 或带病继续启动。

**降级与回滚规则**
1. **旧版写入风险**：裸 v7 旧 `UPSERT` 会把 7 节正文覆盖进 `weekly_sync / tech_design / brief_followup` 等模板并保留旧 `template_id` 标签，旧 `PUT` 不推进 `summaries.revision`，且旧包无 v8 触发器/业务写保护，直接写 v8 会导致数据损坏。
2. **安全降级顺序**：如已启用获准的 MCP 扩展（CCR-025），先按 [本地只读 MCP 配置指南 §7](02-本地只读MCP-Server配置指南-v1.0.md#7-可选扩展list_action_itemswave-22--ccr-025--24-号裁决技术契约已按复审整改待终审--当前安装版尚未实施) 移除 `--enable-action-items`、停止并重启相关外部进程并复验原 8 工具；再关闭新入口与写入、排空在途任务并另存 v8 一致性副本；按 `FE-001 → BE-003 → BE-002 → BE-001` 逆序回退。
3. **停写兜底**：无经过验证的 v8 兼容版本时**立即停止写入**。
4. **两项严禁**：回滚流程**不得自动删除新增表或列**，**不得自动覆盖现有数据库**。

**灾难恢复（物理恢复升级前备份）**
- 物理覆盖恢复仅作为最后手段，**必须另获人工明确授权**。
- 执行前必须列出时间窗与差异，明确披露：**将丢失升级后全部新增、编辑和删除的数据，且可能重新出现用户已删除的内容（含行动项、纪要修改及删除记录）**。
- 恢复前须先保留当前 v8 库的可逆副本，恢复后复核隐私与一致性，禁止清空用户数据目录。

**不可逆操作预警**

| 操作 | 影响 |
|---|---|
| 删除会议 | 级联删除转写、语义段、解释、追问、纪要与该会议用量记录（**Wave 22 目标 v8**：同事务一并清除本会行动项、请求摘要及删除标记） |
| 删除知识库 | 级联删除文档、分块、术语，并清理磁盘文件与 LanceDB 向量表（`default` 不可删除） |
| 清空声纹 | 全部 `embedding_blob` 置空，历史转写标签保留 |
| 一键清空密钥 | `secrets.enc` 清空，不可恢复，需重新配置全部服务商密钥 |
| 物理恢复旧备份（v8） | 丢失升级后新增/编辑/删除数据，可能恢复已删数据；须另获人工授权 |
| 手动删除数据目录 | 全部业务数据丢失 |

## 8. 更新源发布（自动更新资产）

**前置**

- 更新源托管为 `OD-041`（OPEN）：必须是 **HTTPS 静态目录**（`electron-updater` 的 `generic` provider），客户端按 `<MC_UPDATE_URL>/latest.yml` 与 `<MC_UPDATE_URL>/<安装包文件名>` 取文件；**不内置任何 Token**，也不把私有仓库 Release 当作更新源。客户端仅对本机回环地址（`127.0.0.1` / `localhost` / `::1`）放行明文 HTTP，用于本地联调。
- 更新源地址在**构建期**注入：设置环境变量 `MC_UPDATE_URL` 后执行构建脚本（脚本以 `--config.publish.provider=generic --config.publish.url=<MC_UPDATE_URL>` 传给 electron-builder，并固定 `--publish never`，构建机绝不上传）；未设置时不注入，客户端不发起任何更新请求（fail-closed）。运行时若设置了环境变量 `MC_UPDATE_URL`，它**优先于**打包内 `resources/app-update.yml`（仅用于联调 / 应急；正式发布不设置）。

**发布产物（必须同目录、同版本、原子发布）**

| 文件 | 作用 |
|---|---|
| `Meeting-Copilot-Setup-<version>-x64.exe` | 安装包本体 |
| `Meeting-Copilot-Setup-<version>-x64.exe.blockmap` | 差分更新块映射（与安装包字节强绑定） |
| `latest.yml` | 更新元数据（`version` / `files[0]{url,sha512,size}` / `path` / `sha512` / `releaseDate`；`sha512` 为安装包 SHA-512 的 Base64） |
| `SHA256SUMS.txt` | 人工下载校验用（与自动更新无关，建议同页发布） |

**步骤**

1. 构建：`powershell -ExecutionPolicy Bypass -File scripts\build-win-installer.ps1`（`[7/8]` 确认/补齐 `latest.yml` 与 blockmap，`[8/8]` 执行一致性核验，任一不一致即构建失败）。
2. 发布前核验（只读，可重复执行）：`powershell -NoProfile -ExecutionPolicy Bypass -File scripts\acceptance\verify-update-assets.ps1 -ReleaseDir frontend\release`；可选深度校验追加 `-VerifyBlockChecksums`（需 `node` 与 `frontend/node_modules/@noble/hashes`）。必须 `RESULT: PASS`（exit 0）。
3. 上传：把上述 4 个文件上传到更新源**同一目录**；先传 `exe` 与 `blockmap`，**最后传 `latest.yml`**（或整目录原子替换），确保客户端任何时刻读到的 `latest.yml` 都与同目录安装包匹配。
4. 发布后校验：
   - `Invoke-WebRequest -Uri "$MC_UPDATE_URL/latest.yml" -UseBasicParsing` → 核对 `version` / `sha512` / `size` 与本地构建输出一致；
   - 下载安装包并与 `latest.yml` 的 `sha512`（Base64）比对；
   - `Invoke-WebRequest -Uri "$MC_UPDATE_URL/<安装包文件名>.blockmap" -Method Head` 可访问（若 `latest.yml` 含 `blockMapSize`，长度需一致）。
5. 客户端冒烟：设置页「系统诊断 → 检查更新」→ 发现新版本 → 后台下载并校验 SHA512 → 「立即重启安装」/「稍后」；会议进行中不弹安装提示。

**回滚**

1. 快速止血：删除 / 下架更新源上的 `latest.yml` → 客户端读不到 `latest.yml` 时不更新（保持旧版）。
2. 版本回滚：把上一版本的 `exe` + `blockmap` + `latest.yml` **整套**放回同一目录（`latest.yml.version` 决定客户端看到的目标版本）。
3. 客户端侧回滚：清空 `MC_UPDATE_URL` 重新构建；或卸载新版后安装旧版安装包（数据目录保留，见 §7）。
4. 严禁只替换 `exe` 而不替换 `latest.yml`：会造成 SHA512 不匹配，客户端校验失败并报错。

**风险与约束**

- 更新源必须 HTTPS（本机回环 HTTP 仅限联调）；不得在 URL 中内嵌凭据（客户端会拒绝带 userinfo 的地址；构建日志会隐去 userinfo 与查询串）。
- `latest.yml` 与安装包必须同目录、同版本。
- 签名会改变安装包字节，因此签名必须先于 blockmap / `latest.yml` 生成（构建脚本已保证顺序）；任何重新签名都必须重建 blockmap 与 `latest.yml`。

---

## 9. 代码签名

**现状**：`OD-042`（证书类型与采购）OPEN → 默认未签名；构建脚本在 `[4/8]`（后端 exe）与 `[6/8]`（安装包）打印「未签名（OD-042 待采购证书）」，签名验证在验收报告中标 `NOT_EXECUTED`。

**启用方式（构建机环境变量）**

| 变量 | 说明 |
|---|---|
| `CSC_LINK`（或 `WIN_CSC_LINK`） | 本地 `.pfx` 路径 / `file://` 路径 / Base64 PFX 内容；远程 URL 需先下载到本机 |
| `CSC_KEY_PASSWORD`（或 `WIN_CSC_KEY_PASSWORD`） | PFX 口令；可为空（未设置时按空口令处理并打印提示） |
| `CSC_TIMESTAMP_SERVER` | 可选；默认 `http://timestamp.digicert.com`，`none` / `-` 表示不加时间戳（不推荐） |

**签名范围与顺序**

1. `[4/8]` 打包前：脚本用 `signtool sign /fd SHA256 /tr <时间戳> /td SHA256` 签 `backend/dist/meeting-copilot-backend/meeting-copilot-backend.exe`（`extraResources` 不会被 electron-builder 签名）。
2. `[5/8]` electron-builder 签 app exe（`signAndEditExecutable`）与 NSIS 安装包，随后生成 blockmap 与 `latest.yml`。
3. `[6/8]` 脚本输出安装包与 `win-unpacked/resources/backend/meeting-copilot-backend.exe` 的 `Get-AuthenticodeSignature`，要求 `Valid`，否则构建失败（fail-closed）。

**校验**

- 构建输出中的「签名校验」块含 `状态` / `主体` / `时间戳`，发布前人工复核主体与时间戳证书。
- 命令行复核：`Get-AuthenticodeSignature .\Meeting-Copilot-Setup-<version>-x64.exe | Format-List Status, StatusMessage, SignerCertificate, TimeStamperCertificate`。

**兜底路径（已配置证书但 electron-builder 未完成安装包签名）**

- 脚本显式 `signtool` 签名 → 删除旧 blockmap / `latest.yml` → 用 electron-builder 同一实现（`frontend/node_modules/app-builder-lib/out/targets/blockmap/blockmap.js` + `node`）重建 blockmap → `[7/8]` 重新生成 `latest.yml` → `[8/8]` 核验。
- 若缺少 `node` 或该模块，**构建失败**，不产出「签名与 blockmap 不一致」的安装包。

**证书轮换**

1. 新证书采购 / 续期后，在构建机更新 `CSC_LINK` / `CSC_KEY_PASSWORD`；旧证书文件从构建机移除（**证书与口令禁止入库、禁止写入日志**）。
2. 用新证书构建并发布新版本；**历史已发布版本不重签**（保持发布时的签名与 blockmap 一致）。
3. 复核新版本 `Get-AuthenticodeSignature` 主体为新证书且 `Valid`，时间戳存在。
4. 旧证书到期前，已安装客户端不受影响（验签按签名时证书链）；新版本必须使用新证书。
5. 证书泄露 / 吊销：立即停用旧证书，通知用户手动下载安装包（自动更新在签名失效时按 `electron-updater` 默认行为记录日志并提示），并在发布记录中登记事件。

**风险**

- `signtool /p <口令>` 会出现在进程命令行（本机管理员可见）：构建机应为专用机器、限制登录、构建日志不落口令。
- 未配置证书时不得声称「已签名」；验收报告必须标 `NOT_EXECUTED`。

---

## 10. 开关核对单

- 生产模式（`MC_RUNTIME_PROFILE=production`）：`mock_providers=false`、`real_audio_capture=true`；生产 UI 隐藏演示入口与 Mock Provider 选项。
- 生产态禁止静默降级：真实采集被禁用、设备不可用或 ASR 未配置时，必须返回 `REAL_CAPTURE_DISABLED` / `AUDIO_DEVICE_UNAVAILABLE` / `PROVIDER_NOT_CONFIGURED` / `PROVIDER_AUTH_FAILED` / `PROVIDER_UNREACHABLE`，不得创建 `mock` 会议。
- 新增高风险或未完成验收的能力默认 `fail-closed`（关闭）。
- **Wave 22 开关约束（随审签方案 A，2026-12-25，尚未实施）**：桌面核心能力在后续隔离专题分支完成核心全量验收（S1～S6、S8、S9、S10-A、S11～S13）后再整体合入 `develop`，**不新增桌面运行期开关或新环境变量**；未验收代码不合入 `develop`、不打入生产包。MCP 第 9 工具由代码级门控常量 `MCP_ACTION_ITEMS_BUILD_ENABLED: bool = False`（禁环境变量覆盖）+ 独立进程显式参数 `--enable-action-items` 双重控制（见 [MCP 配置指南 §7](02-本地只读MCP-Server配置指南-v1.0.md#7-可选扩展list_action_itemswave-22--ccr-025--24-号裁决技术契约已按复审整改待终审--当前安装版尚未实施)）。
- 网络：禁止 `trust_env=True` 隐式继承环境代理；`auto` 先直连，仅在 DNS / 连接 / TLS 失败时回退系统代理。

## 11. 故障排查

| 现象 | 排查 |
|---|---|
| 启动窗停在第 2 步 / 报错 | 「重新启动引擎」重试；「打开日志目录」查看数据目录；「仍进入界面」后看底部诊断 Popover |
| 开始会议被拦截 | 看错误码：`REAL_CAPTURE_DISABLED`（运行模式 / 开关）、`AUDIO_DEVICE_UNAVAILABLE`（设备拔出或被占用）、`PROVIDER_NOT_CONFIGURED` / `PROVIDER_AUTH_FAILED`（设置页配置密钥） |
| 云端不可达 | 「系统设置 → 网络」运行诊断；按 `NETWORK_DNS_FAILED` / `NETWORK_PROXY_FAILED` / `NETWORK_TLS_FAILED` / `PROVIDER_TIMEOUT` 区分；400/401/403 会附带脱敏的上游错误码与处置建议 |
| 检索报 `KB_REINDEX_REQUIRED` | Embedding 模型或维度变更后在知识库页「重建索引」 |
| 声纹不可用 | `status.diarization_backend=unavailable`：模型缺失或 `sherpa-onnx` 不可用；回退单角色 `spk_other`，不阻断转写 |
| 会议异常中断后残留进行中 | 后端重启时 `finalize_orphaned_meetings()` 自动收口为已结束 |
| 自动更新不发起任何请求 | 构建期未设置 `MC_UPDATE_URL`（或打包内 `resources/app-update.yml` 的 `url` 为空）→ 按设计 fail-closed；按 §8 重新构建注入 |
| 自动更新报 SHA512 校验失败 | 更新源上 `latest.yml` 与安装包不匹配（常见于只替换了 `exe`）→ 按 §8 回滚并整套重传 |
| 更新资产核验 `RESULT: FAIL` | `latest.yml` 缺失 / `sha512`·`size` 与安装包不一致 / blockmap 覆盖长度不等于安装包字节数 → 重新执行构建脚本 `[7/8]` `[8/8]`，禁止手工拼装资产 |
| 安装包或后端 exe 签名状态非 `Valid` | 证书 / 口令 / 时间戳服务器问题 → 按 §9 排查；未配置 `CSC_LINK` 时「未签名（OD-042 待采购证书）」属预期 |

## J4 隔离候选（CCR-029）

独立资料目录。禁止自动升级。回退关停候选后返回原 v8 树，禁止旧版打开 v9。临时副本七天到期，不自动恢复。 详见[接口及存储规范](../04-api/06-Confirmed-Decision-Memory-Contract-v0.1.md)。
