# Work State

> 唯一当前状态入口。严禁靠聊天历史推测项目进度；本文件保持“一页纸”精简，历史版本归档至 `planning/history/`。

- **PROJECT**: `Meeting Copilot（会议需求评审助手 V1.1）`
- **MODE**: `FULL`
- **STATE_VERSION**: `16.0`
- **UPDATED_AT**: `2026-11-24`
- **CURRENT_PHASE**: `V1_1_2_RELEASED`
- **CURRENT_STATUS**: `V1_1_2_PUBLISHED_TO_MAIN_AND_TAGGED`
- **VERIFIED_BASELINE**: `develop & main 已同步发布 v1.1.2（在 v1.1.1 基线上合入 PR #41 Windows x64 NSIS 独立安装包构建链路）；全量自动化（188 BE + 118 FE + 21 E2E 0 skip + 5 Arch 0 violations）+ 冻结态 Python Sidecar 端到端冒烟 + Windows 11 打包态隔离实机冒烟 + 独立 Senior Code Reviewer APPROVE，已获人工 CTO 批准发布 main 并上传安装包至 GitHub Release`
- **NEXT_PHASE**: `v1.1.2 正式运行与桌面安装包分发；后续可按需接入 Windows Authenticode 代码签名证书、推进检索 Top1 排序优化、Q6 确定性冲突检测加固或 M7 离线声纹聚类增强`
- **CURRENT_AUTHORIZATION**: `已获人工 CTO 正式批准将 PR #41 合入 develop、发布至 main 打 v1.1.2 标签并上传 Windows NSIS 安装包至 GitHub Release`

---

## 1. 当前结论与交付状态

- **`v1.1.2` 正式版（`main` + GitHub Release 含 Windows `.exe` 安装包）**：在 `v1.1.1` 基础上合入 **PR `#41`（Windows x64 NSIS 独立安装包）**，**零 API Contract / SQLite Schema / 核心业务运行时破坏**：
  - **自包含 Python 后端 Sidecar**：基于 PyInstaller `--onedir`（`backend/entry_packaged.py` + `backend/meeting_copilot_backend.spec`），目标 Windows 电脑**无需安装 Python**，通过 `console=True` + Electron `windowsHide: true` 保证无黑框且稳定回环 `server.ready` 握手。
  - **Electron 生产态数据隔离与生命周期收口**：打包态自动隔离至 `%APPDATA%\Meeting Copilot\`（不与开发态 `%APPDATA%\meeting-copilot-frontend\` 冲突），配置 Windows `AppUserModelId`，关闭主窗口时同步释放隐藏悬浮窗并在二次唤醒时恢复主窗口；`app.asar` 排除冗余依赖压缩至 `3.63 MB`。
  - **NSIS x64 安装向导与一键构建脚本**：支持自定义安装路径、中文/英文向导、桌面与开始菜单快捷方式、卸载保留用户数据（`deleteAppDataOnUninstall: false`），并预留 `CSC_LINK` / `WIN_CSC_LINK` 代码签名环境变量钩子。
- 总目录计数：**`DONE 18 / READY 0 / IN_PROGRESS 0 / BLOCKED 0 / BACKLOG 0`**。

## 2. 已验证里程碑与证据索引

- `2026-11-20`：**W0 立项校验 & Wave 1~2（M1 骨架 / M2 知识库）** — [W0](planning/W0_BOOTSTRAP_VALIDATION.md) · [Wave 1](planning/progress/2026-11-20/m1-skeleton/WAVE_1_CLOSEOUT_REVIEW.md) · [Wave 2](planning/progress/2026-11-20/m2-knowledge-base/WAVE_2_CLOSEOUT_REVIEW.md)
- `2026-11-21`：**Wave 3~5（M3 实时 / M4 MVP / M5 V1.0）** — [Wave 3](planning/progress/2026-11-21/m3-realtime-audio-asr/WAVE_3_CLOSEOUT_REVIEW.md) · [Wave 4](planning/progress/2026-11-21/m4-mvp-explain-ask-overlay/WAVE_4_CLOSEOUT_REVIEW.md) · [Wave 5](planning/progress/2026-11-21/m5-v1-enhancements/WAVE_5_CLOSEOUT_REVIEW.md)
- `2026-11-23`：**`v1.0.0` / `v1.1.0` / `v1.1.1` 正式发布** — [v1.0.0](planning/progress/2026-11-23/v1.0.0-release/RELEASE_NOTES_v1.0.0.md) · [v1.1.0](planning/progress/2026-11-23/v1.1.0-release/RELEASE_NOTES_v1.1.0.md) · [v1.1.1](planning/progress/2026-11-23/v1.1.1-release/RELEASE_NOTES_v1.1.1.md)
- `2026-11-24`：**`v1.1.2` Windows x64 NSIS 独立安装包正式发布（`main` + Tag + GitHub Release 附件）** — [RELEASE_NOTES_v1.1.2.md](planning/progress/2026-11-24/v1.1.2-release/RELEASE_NOTES_v1.1.2.md)

## 3. 运维与启动速查

- **终端用户安装**：从 GitHub Release `v1.1.2` 下载 `Meeting-Copilot-Setup-1.1.2-x64.exe` 并核对同页 `SHA256SUMS.txt` 后直接安装。
- **开发态启动 & 打包复现**：开发态双击 `start-desktop.bat`；Windows 本地一键重建安装包执行 `powershell -ExecutionPolicy Bypass -File scripts\build-win-installer.ps1`。
- **分支策略**：`main` 与 `develop` 已对齐于 `v1.1.2`；后续新需求继续在 `develop` 通过 PR / CI / Reviewer / CTO 审批流推进。
