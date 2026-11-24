# Meeting Copilot（会议需求评审助手）v1.1.5 发布说明

- **发布版本**：`v1.1.5`（系统设置一键跨电脑加密导入/导出迁移版）
- **发布日期**：2026-11-24
- **发布分支**：`main`（由 `develop` 经人工 CTO 批准合入发布）
- **基线演进**：在 `v1.1.4`（无原生菜单栏一体化标题栏 & 商业级启动开屏动画）之上合入 **PR `#50`**，正式提供系统设置一键导出与一键导入能力，支持跨电脑安全迁移模型、分段、外观偏好及加密 API 密钥；**零后端 API Contract / SQLite Schema 变更**。

---

## 1. v1.1.5 核心新功能

### 🔐 系统设置一键导出 / 导入（PR `#50`）
- **设置页顶部操作栏直达入口**（[SettingsPage.tsx](../../../../frontend/src/pages/SettingsPage.tsx)、[SettingsTransferModals.tsx](../../../../frontend/src/components/settings/SettingsTransferModals.tsx)）：
  - 在「系统设置」右上角与「刷新 / 保存设置」并排提供 **「导入」「导出」** 按钮，任意设置分类下均可一键操作。
- **双模式导出（加密含密钥 / 脱敏不含密钥）**（[settingsTransfer.ts](../../../../frontend/electron/settingsTransfer.ts)）：
  - **口令加密导出（默认推荐）**：在 Electron 主进程内使用 Node.js 原生 `scrypt` + `AES-256-GCM`（`AAD` 绑定全量 `settings` 摘要，阻断传输途中篡改模型 `base_url` 劫持密钥）将 API 密钥加密封装进 `.mc-settings.json`；**全程永不明文落盘、绝不向渲染进程暴露明文密钥**。
  - **脱敏导出**：关闭密钥开关即可导出不含密钥的纯净配置，方便分享模型和分段参数给团队成员。
  - **跨电脑硬件音频自动保护**：导出自动剔除本机硬件音频设备 ID；导入时主进程自动读取目标电脑 SQLite 中的真实扬声器/麦克风设备 ID 合并保留，避免跨机录音失效。
- **原子化导入预览与失败自动回滚**（[main.ts](../../../../frontend/electron/main.ts)、[backendManager.ts](../../../../frontend/electron/backendManager.ts)、[settingsStore.ts](../../../../frontend/src/stores/settingsStore.ts)）：
  - 选择文件后先展示清晰摘要预览（版本、导出时间、ASR / 主模型 / 向量模型、主题、是否含密钥），确认后一键生效；
  - 一次性不透明 `importToken` 隔离文件路径（限制 `<= 2 MiB`、拒绝符号链接、防止选择到应用期间文件篡改）；
  - 口令错误时保留原配置并允许直接重输；同步密钥或保存设置任一步失败均自动回滚目标机原有 `secrets.enc` 与后端内存密钥，杜绝数据丢失或脑裂。

---

## 2. 安装与校验说明

1. 从本页 Release Assets 下载 `Meeting-Copilot-Setup-1.1.5-x64.exe` 与 `SHA256SUMS.txt`（已安装旧版可直接覆盖升级，默认完整保留 `%APPDATA%\Meeting Copilot\` 中的全部本地知识库、配置与历史会话数据）。
2. 建议在 PowerShell 中核对校验和：
   ```powershell
   Get-FileHash .\Meeting-Copilot-Setup-1.1.5-x64.exe -Algorithm SHA256
   ```
3. **关于未签名提示（Windows SmartScreen）**：本版本默认未附加付费 Authenticode 证书，首次运行若弹出“Windows 已保护你的电脑”，点击 **“更多信息” → “仍要运行”** 即可。

---

## 3. 发布前验证记录

| 验证维度 | 结果 | 实证 |
| :--- | :--- | :--- |
| **加密 / 边界 / UI 单元测试** | **PASS（144 / 144）** | `npm run typecheck` 0 错；`vitest run` `30/30` 文件、`144/144` 用例全绿（含 [settingsTransfer.test.ts](../../../../frontend/tests/settingsTransfer.test.ts) 7 条密码学与篡改测试 + [settingsTransferUi.test.tsx](../../../../frontend/tests/settingsTransferUi.test.tsx) 4 条完整 UI 流程测试） |
| **生产构建与架构门禁** | **PASS（0 违规）** | `vite build` + `tsc -p tsconfig.electron.json` 全通过；`tools/check-architecture.py` 5/5 规则 0 违规 |
| **冻结后端真冒烟** | **PASS** | `scripts/build-win-installer.ps1` 构建 `v1.1.5` 安装包内嵌 `smoke_frozen_backend.py` 真冒烟通过 |
| **CI & 独立安全代码审查** | **PASS · APPROVE** | PR `#50` GitHub Actions 全绿，独立 Senior Security & Code Reviewer 二轮复审确认所有加密、原子回滚与竞态加固后给出 `APPROVE` |
