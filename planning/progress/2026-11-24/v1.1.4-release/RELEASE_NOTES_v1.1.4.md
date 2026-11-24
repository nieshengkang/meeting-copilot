# Meeting Copilot（会议需求评审助手）v1.1.4 发布说明

- **发布版本**：`v1.1.4`（无原生菜单栏一体化标题栏 & 商业级启动开屏动画版）
- **发布日期**：2026-11-24
- **发布分支**：`main`（由 `develop` 经人工 CTO 批准合入发布）
- **基线演进**：在 `v1.1.3`（全宽工作区与 `65vw` 文档预览抽屉）之上合入 **PR `#47`**，对齐飞书 / Linear / Slack 桌面端交互质感；**零后端 / API Contract / SQLite Schema 变更**。

---

## 1. v1.1.4 核心升级内容

### 🪟 一体化桌面标题栏（移除原生标题栏与 `File Edit View Window Help` 菜单栏，PR `#47`）
- **无菜单栏沉浸工作区**（[main.ts](../../../../frontend/electron/main.ts)、[windowChrome.ts](../../../../frontend/electron/windowChrome.ts)）：
  - 移除默认系统标题栏与 Electron 英文菜单栏（`Menu.setApplicationMenu(null)`、`autoHideMenuBar: true`、`titleBarStyle: 'hidden'`）；
  - 在 Windows 10/11 上使用原生透明 `titleBarOverlay`（高度 `51px`，精确贴合 `52px` 顶栏底边线），完整保留 **Windows 11 贴靠分屏（Snap Layouts）**、原生阴影与窗口拖拽缩放；
  - 新增 `copilot:set-title-bar-theme` IPC 通道，在浅色 / 暗黑 / 跟随系统主题切换时实时同步窗口底色与右上角 `— □ ×` 符号色。
- **全应用防遮挡与顶栏拖拽**（[TopStatusBar.tsx](../../../../frontend/src/components/TopStatusBar.tsx)、[Sidebar.tsx](../../../../frontend/src/components/Sidebar.tsx)、[Sheet.tsx](../../../../frontend/src/components/ui/Sheet.tsx)、[MeetingPage.tsx](../../../../frontend/src/pages/MeetingPage.tsx)）：
  - 品牌区与顶栏空白处支持直接拖拽移动窗口，所有交互按钮/搜索框/下拉菜单均配置 `.app-no-drag`，桌面端自动预留右侧 `152px` 避开原生窗口按钮；
  - 文档预览抽屉（`Sheet`）与实时会议全屏模式自动下移避让顶部 `52px` 标题栏，关闭按钮永不与系统按钮冲突。

### ✨ 商业级启动开屏动画（PR `#47`）
- **独立圆角悬浮开屏**（[splash.html](../../../../frontend/public/splash.html) + 沙箱专用 [splashPreload.ts](../../../../frontend/electron/splashPreload.ts)）：
  - 严格零内联脚本 CSP（`default-src 'none'; style-src 'unsafe-inline';`），完整遵循 `sandbox: true` / `contextIsolation: true` / `nodeIntegration: false` 安全红线；
  - 自动适配浅色 / 暗黑模式，展示品牌圆角图标（双环扩散波纹 + 5 柱交错声波律动 + 闪烁 AI 星芒）、动态版本号胶囊、扫光进度条与真实阶段提示文案。
- **平滑无闪烁切换与异常兜底**（[windowChrome.ts](../../../../frontend/electron/windowChrome.ts)）：
  - `SplashStateBuffer` 在 `dom-ready` 前单调缓冲早期进度不丢帧、不回退；
  - `SplashHandoffCoordinator` 保障 `1050ms` 最短优雅展示与 `5500ms` 超时强制切换主窗体，完成后淡出缩放平滑切入主工作区；完整覆盖中途 `Alt+F4` 退出、加载失败降级与退出态二次唤醒竞态防护。

---

## 2. 安装与校验说明

1. 从本页 Release Assets 下载 `Meeting-Copilot-Setup-1.1.4-x64.exe` 与 `SHA256SUMS.txt`（已安装旧版可直接覆盖升级，默认完整保留 `%APPDATA%\Meeting Copilot\` 中的全部本地知识库、配置与历史会话数据）。
2. 建议在 PowerShell 中核对校验和：
   ```powershell
   Get-FileHash .\Meeting-Copilot-Setup-1.1.4-x64.exe -Algorithm SHA256
   ```
3. **关于未签名提示（Windows SmartScreen）**：本版本默认未附加付费 Authenticode 证书，首次运行若弹出“Windows 已保护你的电脑”，点击 **“更多信息” → “仍要运行”** 即可。

---

## 3. 发布前验证记录

| 验证维度 | 结果 | 实证 |
| :--- | :--- | :--- |
| **前端与 Electron 单元测试** | **PASS（133 / 133）** | `npm run typecheck` 0 错；`vitest run` `28/28` 文件、`133/133` 用例全绿（含新增 [windowChromeAndSplash.test.tsx](../../../../frontend/tests/windowChromeAndSplash.test.tsx) 9 条用例与 `splashPreload.ts` 沙箱守卫） |
| **编译产物与架构门禁** | **PASS（0 违规）** | `vite build` + `tsc -p tsconfig.electron.json` 验证产出 `dist/splash.html`、`dist-electron/splashPreload.js`、`dist-electron/windowChrome.js`；`tools/check-architecture.py` 5/5 通过 |
| **冻结后端真冒烟** | **PASS** | `scripts/build-win-installer.ps1` 构建 `v1.1.4` 安装包内嵌 `smoke_frozen_backend.py` 真冒烟通过 |
| **CI & 独立代码审查** | **PASS · APPROVE** | PR `#47` GitHub Actions 全绿，独立 Senior Code Reviewer 二轮复审确认全部边界修复后给出 `APPROVE` |
