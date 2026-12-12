# 01 — 上线部署 Runbook v1.0（Windows 桌面端）

- **适用产物**：`Meeting-Copilot-Setup-<version>-x64.exe`（NSIS，Windows x64）+ `SHA256SUMS.txt`
- **权威依据**：[技术基线](../02-architecture/01-技术基线-v1.0.md)、[Contract 01](../04-api/01-Local-Core-Contract-v0.1.md)、[工程规范](../08-engineering/README.md)、[测试矩阵](../07-testing/README.md)
- **范围**：本机安装、升级、回滚与冒烟验证；不含任何服务端部署（产品为纯本地桌面端，无云端组件）

---

## 1. 交付物与打包形态

| 项 | 内容 |
|---|---|
| 安装包 | `frontend/release/Meeting-Copilot-Setup-<version>-x64.exe`（electron-builder NSIS；非一键安装、per-user、可改安装目录、创建桌面与开始菜单快捷方式、**卸载不删除应用数据**） |
| 校验 | `SHA256SUMS.txt`；安装前用 `Get-FileHash .\Meeting-Copilot-Setup-<version>-x64.exe -Algorithm SHA256` 核对 |
| 冻结后端 | `backend/dist/meeting-copilot-backend/meeting-copilot-backend.exe`（PyInstaller `--onedir`，`console=True`），随包复制到 `<resources>/backend/` |
| 声纹模型 | `pyannote-segmentation-3.0.onnx` + `3dspeaker_speech_campplus_sv_zh-cn_16k-common.onnx`，冻结进 `models/diarization`（运行时 `_MEIPASS/models/diarization`） |
| 签名 | 默认未签名；设置 `CSC_LINK` + `CSC_KEY_PASSWORD` 可启用 Authenticode |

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
| 日志 | **不落盘**：后端写 `stderr`，Electron 保留内存环形日志 | 启动窗「打开日志目录」实际打开数据目录 |

## 4. 环境变量

后端注入（Electron spawn 时设置，Contract 01 §1）：

| 变量 | 值 / 说明 |
|---|---|
| `MC_HOST` | 固定 `127.0.0.1`（非环回直接拒绝启动） |
| `MC_PORT` | `0`（OS 分配随机端口） |
| `MC_AUTH_TOKEN` | 32 字节以上高熵随机串（主进程生成） |
| `MC_DATA_DIR` | `<userData>/data` |
| `MC_LOG_LEVEL` | `DEBUG` / `INFO` / `WARNING` / `ERROR` / `CRITICAL`（默认 `INFO`） |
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
| 6 | 冻结后端真冒烟 | `scripts\build-win-installer.ps1` 内 `[2/4]`（`scripts\smoke_frozen_backend.py`） | 11/11 PASS |
| 7 | Windows 真机链路 | `backend\.venv\Scripts\python.exe scripts\verify_windows_live_readiness.py` | WASAPI 双路探测通过；数据目录零 `.wav`/`.pcm`；零密钥泄漏 |
| 8 | 声纹真模型 | `backend\.venv\Scripts\python.exe scripts\verify_diarization_real_models.py` | 分割 + CAM++ 相似度与延迟证据输出 |
| 9 | 安装包 | 安装 → 启动 → 导入回放开会 → 结束 → 纪要 → 卸载 | 全流程可用；卸载后数据目录保留 |
| 10 | 校验 | `Get-FileHash` 对比 `SHA256SUMS.txt` | 一致 |

> 第 7~9 项为**真机 / 真打包**证据，Linux CI 无法覆盖；未执行时必须在报告中标注 `NOT_EXECUTED`。

## 7. 升级与回滚

**升级**
1. 备份（建议）：复制 `%APPDATA%\Meeting Copilot\data\` 与 `secrets.enc`。
2. 直接安装新版本覆盖旧版本（同一 `appId`）；数据目录与密钥库不变。
3. Schema 只增不改：`Database.initialize()` 幂等执行 `CREATE TABLE IF NOT EXISTS` 与 `PRAGMA table_info` 检查后的 `ALTER TABLE ADD COLUMN`，旧库自动升级，不删数据。
4. 升级后执行第 6 节第 9 项冒烟。

**回滚**
1. 卸载新版本（不勾选删除数据）→ 安装旧版本安装包。
2. 旧版本会忽略新版本新增的表 / 列；若未来引入破坏性迁移，必须在 CCR 中写明回滚脚本与数据备份步骤。
3. 密钥库格式变更需单独评估（当前为单一 `secrets.enc` + DPAPI）。

**不可逆操作预警**

| 操作 | 影响 |
|---|---|
| 删除会议 | 级联删除转写、语义段、解释、追问、纪要与该会议用量记录 |
| 删除知识库 | 级联删除文档、分块、术语，并清理磁盘文件与 LanceDB 向量表（`default` 不可删除） |
| 清空声纹 | 全部 `embedding_blob` 置空，历史转写标签保留 |
| 一键清空密钥 | `secrets.enc` 清空，不可恢复，需重新配置全部服务商密钥 |
| 手动删除数据目录 | 全部业务数据丢失 |

## 8. 开关核对单

- 生产模式（`MC_RUNTIME_PROFILE=production`）：`mock_providers=false`、`real_audio_capture=true`；生产 UI 隐藏演示入口与 Mock Provider 选项。
- 生产态禁止静默降级：真实采集被禁用、设备不可用或 ASR 未配置时，必须返回 `REAL_CAPTURE_DISABLED` / `AUDIO_DEVICE_UNAVAILABLE` / `PROVIDER_NOT_CONFIGURED` / `PROVIDER_AUTH_FAILED` / `PROVIDER_UNREACHABLE`，不得创建 `mock` 会议。
- 新增高风险或未完成验收的能力默认 `fail-closed`（关闭）。
- 网络：禁止 `trust_env=True` 隐式继承环境代理；`auto` 先直连，仅在 DNS / 连接 / TLS 失败时回退系统代理。

## 9. 故障排查

| 现象 | 排查 |
|---|---|
| 启动窗停在第 2 步 / 报错 | 「重新启动引擎」重试；「打开日志目录」查看数据目录；「仍进入界面」后看底部诊断 Popover |
| 开始会议被拦截 | 看错误码：`REAL_CAPTURE_DISABLED`（运行模式 / 开关）、`AUDIO_DEVICE_UNAVAILABLE`（设备拔出或被占用）、`PROVIDER_NOT_CONFIGURED` / `PROVIDER_AUTH_FAILED`（设置页配置密钥） |
| 云端不可达 | 「系统设置 → 网络」运行诊断；按 `NETWORK_DNS_FAILED` / `NETWORK_PROXY_FAILED` / `NETWORK_TLS_FAILED` / `PROVIDER_TIMEOUT` 区分；400/401/403 会附带脱敏的上游错误码与处置建议 |
| 检索报 `KB_REINDEX_REQUIRED` | Embedding 模型或维度变更后在知识库页「重建索引」 |
| 声纹不可用 | `status.diarization_backend=unavailable`：模型缺失或 `sherpa-onnx` 不可用；回退单角色 `spk_other`，不阻断转写 |
| 会议异常中断后残留进行中 | 后端重启时 `finalize_orphaned_meetings()` 自动收口为已结束 |
