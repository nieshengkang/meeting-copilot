# Meeting Copilot `v1.8.0` Release Notes

- **Version**: `v1.8.0`
- **Release Date**: `2026-12-06`
- **Release Branch**: `chore/v1.8.0-release`（基于 `develop` `a7c5b6c`，完整合入 Wave 15 PR `#93`）
- **Installer Artifact**: `Meeting-Copilot-Setup-1.8.0-x64.exe`
- **Installer Size**: `258.45 MB`
- **Installer SHA256**: `3DA2E26E1DED86D10E4BE60C1AAABDFB2D31DBF95E2BFE405F4C673A4194FAB1`

---

## 1. 本版核心亮点（Wave 15 启动加载体验 × 首次加载欢迎页 × 全局骨架屏体系）

1. **桌面启动加载窗 1:1 重构（Figma Screen N，`M15-FE-001`）**
   - `520×340` 浅/暗双主题启动卡片，自动记忆并恢复用户偏好主题（`desktopPrefs.windowTheme`），彻底消除深色用户启动闪白。
   - 展示本地核心 4 个真实启动阶段步进，超过 `4s` 诚实提示冷启预热耗时（`已用 Xs`），启动失败时直接在窗内提供「重新启动引擎 / 打开日志目录 / 仍进入界面」可恢复闭环。
   - `splash.html` 严守 `default-src 'none'; style-src 'unsafe-inline';` 零脚本/零外链 CSP 与 `prefers-reduced-motion` 降级。
2. **首次加载沉浸式欢迎引导页与空态准备清单（Figma Screen O，`M15-FE-003`）**
   - 全工作区沉浸式首次欢迎页（`FirstLaunchWelcome`）1:1 还原 Screen O1 Light / O2 Dark，配套欢迎态左侧栏（`欢迎` / `待配` 角标、外观快捷切换与 F1 帮助入口）、`30px` 顶栏与底部状态栏。
   - 落地 `OD-026` 不连弹保护：首次完成或跳过后直接进入工作台，不再紧接着连弹 6 页产品导览（版本升级自动导览与 `F1` / `Ctrl+K` 手动重看完整保留）。
   - 会议工作台空态提供可收起「开会前准备清单」（Screen O3），清晰区分待配纯白卡与已就绪灰底卡，严守 `11 号裁决` §1.3 绝不拦截空库开会。
3. **全局统一 Loading 与骨架屏体系（Figma Screen P，`M15-FE-002`）**
   - 落地 4 级分层等待策略（Tier 1 `240ms` 温切换静默防闪烁 + Tier 2 等比例 CLS=0 骨架屏 + Tier 3 大表解析/后台生纪要阶段条 + Tier 4 AI 思考态与内联流式光标）。
   - 主壳层首次连核启用精确 `26% / 46% / 28%` `AppShellBootSkeleton` 消除交接空白闪动；实时会议 WASAPI/豆包 Seed-ASR 握手条与流式解释卡去除裸转圈、统一呼吸点与内联光标；知识库大表切块进度卡与独立列表卡片骨架、历史纪要 Map-Reduce 后台生成纸张骨架、用量洞察 KPI 与 Anti-Fake 柱状占位骨架全面对齐浅/暗双主题高对比规范。
4. **零后端 / 零契约 / 零数据库迁移**
   - 本版为纯前端与 Electron 窗口壳层升级，保持 `SCHEMA_VERSION = 6` 与既有 REST/WS 契约 100% 兼容。

---

## 2. 安装包下载与校验

> 从 [GitHub Release v1.8.0](https://github.com/nieshengkang/meeting-copilot/releases/tag/v1.8.0) 下载后，建议在 Windows PowerShell 核对 SHA256 与 `SHA256SUMS.txt`：

```powershell
Get-FileHash .\Meeting-Copilot-Setup-1.8.0-x64.exe -Algorithm SHA256
```

| 文件 | 大小 | SHA256 |
| --- | --- | --- |
| `Meeting-Copilot-Setup-1.8.0-x64.exe` | `258.45 MB` | `3DA2E26E1DED86D10E4BE60C1AAABDFB2D31DBF95E2BFE405F4C673A4194FAB1` |
| `SHA256SUMS.txt` | — | 同 Release 页面附带校验文本 |

---

## 3. 版本号对齐说明

- `frontend/package.json`：`1.7.1` → `1.8.0`
- `frontend/package-lock.json`：`1.7.1` → `1.8.0`
- `frontend/src/App.tsx`：IPC 不可用时的兜底显示版本 `'1.7.1'` → `'1.8.0'`
- `frontend/src/utils/figmaDemoSeed.ts`：开发态演示元数据版本 `'1.7.1'` → `'1.8.0'`（仅 `import.meta.env.DEV` 生效）
- `frontend/tests/wave15LoadingAndFirstLaunch.test.tsx`：同步 `v1.8.0` 版本断言与 `1.9.0` 未来升级导览校验

---

## 4. 全量门禁与构建实测基线（Version Bump 后实跑）

| 检查项 | 命令 | 结果 |
| --- | --- | --- |
| 架构门禁 | `python tools/check-architecture.py` | **5/5 PASSED**（`NO_RENDERER_NODE_IMPORT` 70 文件，0 skip，0 violation） |
| 治理脚本单测 | `python -m unittest discover -s tools -p "test_*.py" -q` | **10/10 OK** |
| 前端类型检查 | `npm --prefix frontend run typecheck` | **PASS**（`tsconfig.json` + `tsconfig.electron.json`） |
| 前端单测 | `npm --prefix frontend test` | **44 files / 204 passed, 0 skipped** |
| PyInstaller 冻结后端真冒烟 | `scripts\build-win-installer.ps1 -SkipBackendBuild` 内 `[2/4]` `scripts\smoke_frozen_backend.py` | **11/11 PASS**（`server.ready in 2.53s`、`wasapi`、`sherpa_onnx`、`.docx/.pdf/.xlsx`、火山 `Seed-ASR` & 百炼 `Qwen3-Realtime`、`/usage/by-provider & /usage/daily`） |
| Windows NSIS 打包 | `powershell -ExecutionPolicy Bypass -File scripts\build-win-installer.ps1 -SkipBackendBuild` | **PASS**（生成 `Meeting-Copilot-Setup-1.8.0-x64.exe`，`258.45 MB`） |

---

## 5. 测试范围与真假边界说明（Anti-Fake Honest Statement）

- **真实冻结与打包链路（REAL）**：复用与 `v1.7.1` 零差异的纯净冻结后端产物（`backend/dist/meeting-copilot-backend/meeting-copilot-backend.exe`）完成 11 项真实本地服务端冒烟（`11/11 PASS`），由 `electron-builder` 打包生成可安装 `Meeting-Copilot-Setup-1.8.0-x64.exe`，并在 `1440×900` 浏览器视口完成 Figma Screen O1/O2/O3 与 P1/P2 1:1 实景对比核验。
- **Mock / 合成环境范围（MOCK / SYNTHETIC）**：前端 `44` 个套件 / `204` 项 Vitest 用例运行于 `jsdom` + Mock IPC/API 环境。
