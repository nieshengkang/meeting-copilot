# Meeting Copilot（会议需求评审助手）v1.1.2 发布说明

- **发布版本**：`v1.1.2`（Windows x64 独立安装包分发版）
- **发布日期**：2026-11-24
- **发布分支**：`main`（由 `develop` 经人工 CTO 批准合入发布）
- **基线演进**：在 `v1.1.1` 基线之上合入 **PR `#41`**，正式交付开箱即用的 Windows x64 NSIS 安装程序（内嵌自包含 Python 后端 Sidecar），**零 API Contract / SQLite Schema / 核心业务能力破坏**。

---

## 1. v1.1.2 核心交付内容

### 📦 Windows x64 独立安装包（`Meeting-Copilot-Setup-1.1.2-x64.exe`）
- **零 Python 环境依赖**：新增 [entry_packaged.py](../../../../backend/entry_packaged.py) 与 [meeting_copilot_backend.spec](../../../../backend/meeting_copilot_backend.spec)，将 FastAPI + LanceDB + Jieba + PyAudioWPatch + python-docx 等后端依赖打包为独立 `meeting-copilot-backend.exe`（`--onedir`），通过 Electron `windowsHide: true` 静默拉起且稳定完成 `127.0.0.1` 回环握手。
- **标准 NSIS 安装向导**（[electron-builder.yml](../../../../frontend/electron-builder.yml)）：
  - 支持自定义安装路径（默认按当前用户安装，无需管理员权限）；
  - 默认中文安装界面（支持中/英文），自动创建桌面快捷方式与开始菜单快捷方式；
  - 卸载默认保留用户知识库与历史会话数据（`deleteAppDataOnUninstall: false`）；
  - 配套品牌多分辨率图标（[icon.ico](../../../../frontend/resources/icon.ico)），并排除冗余 `node_modules` 将 `app.asar` 精简至 `3.63 MB`。
- **生产态数据严格隔离与单实例修复**（[main.ts](../../../../frontend/electron/main.ts)、[backendManager.ts](../../../../frontend/electron/backendManager.ts)）：
  - 打包态默认数据目录隔离至 `%APPDATA%\Meeting Copilot\`，与开发态 `%APPDATA%\meeting-copilot-frontend\` 互不干扰（仍保留 `--user-data-dir` 与 `MC_PYTHON_BIN` 覆盖能力）；
  - 注册 Windows `AppUserModelId`（`com.meetingcopilot.desktop`），主窗口关闭时同步释放隐藏悬浮窗，二次唤醒自动恢复主窗口。
- **可复现一键构建与冻结后端真冒烟**（[build-win-installer.ps1](../../../../scripts/build-win-installer.ps1)、[smoke_frozen_backend.py](../../../../scripts/smoke_frozen_backend.py)）：
  - 一条命令依次完成 PyInstaller 构建 → 冻结后端真冒烟（`/health`、`wasapi` 设备、`.docx` 上传、RAG 检索） → 前端编译 → NSIS 打包并打印 SHA256；
  - 预留 `CSC_LINK` / `WIN_CSC_LINK` + `CSC_KEY_PASSWORD` 环境变量钩子，后续接入 Authenticode 证书即可无缝签名。

---

## 2. 安装与校验说明

1. 从本页 Release Assets 下载 `Meeting-Copilot-Setup-1.1.2-x64.exe` 与 `SHA256SUMS.txt`。
2. 建议在 PowerShell 中核对校验和：
   ```powershell
   Get-FileHash .\Meeting-Copilot-Setup-1.1.2-x64.exe -Algorithm SHA256
   ```
3. **关于未签名提示（Windows SmartScreen）**：本版本默认未附加付费 Authenticode 代码签名证书，首次运行若弹出“Windows 已保护你的电脑”，点击 **“更多信息” → “仍要运行”** 即可继续安装。

---

## 3. 发布前验证记录

| 验证维度 | 结果 | 实证 |
| :--- | :--- | :--- |
| **冻结后端端到端真冒烟** | **PASS** | `scripts/smoke_frozen_backend.py` 实测 `server.ready`（`127.0.0.1`）、`/api/v1/health` 200、`/api/v1/audio/devices`（`wasapi`）、`.docx` 解析入库与 `/api/v1/kb/search` Top-1 命中 `15:00` 口径规则 |
| **Windows 11 打包态实机启动** | **PASS** | 无环境变量启动内嵌后端，自动生成 `%APPDATA%\Meeting Copilot\data\meeting_copilot.db`（与开发态零冲突），退出后残留 sidecar 进程 `0` |
| **架构静态门禁** | **PASS（0 违规）** | `python tools/check-architecture.py` 5/5 规则全部通过 |
| **自动化回归（BE / FE / E2E）** | **PASS** | 后端 `188/188` PASS、前端 `26/26` 文件 `118/118` PASS（含新增打包启动配置单测）、E2E `21/21` PASS（`0 skip`） |
| **CI & 独立代码审查** | **7/7 PASS · APPROVE** | PR `#41` GitHub Actions 7/7 门禁全绿，独立 Senior Code Reviewer 二轮复审 `APPROVE` |
