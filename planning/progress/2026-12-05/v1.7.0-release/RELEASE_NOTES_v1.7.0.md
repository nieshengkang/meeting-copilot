# Meeting Copilot `v1.7.0` Release Notes

- **Version**: `v1.7.0`
- **Release Date**: `2026-12-05`
- **Release Branch**: `chore/v1.7.0-release`（基于 `develop` `f131694` / Wave 13 PR `#86` `f131694`）
- **Installer Artifact**: `Meeting-Copilot-Setup-1.7.0-x64.exe`
- **Installer Size**: `258.37 MB`
- **Installer SHA256**: `623E3A389A19CD0683BF8E2BE1DCD1E242195899B27783568FFB93448DEC38DE`

---

## 1. 本版核心亮点（Wave 13：前端视觉全面焕新与 Figma Screen A~K 1:1 还原）

1. **统一极简办公视觉体系与双主题语义令牌（`M13-FE-001`）**
   - 1:1 对齐 Figma 概念稿（Wave 13 Screen A ~ Screen K 全部 11 块展板），将全部 33 个静态 SVG 图标资源本地化打包至渲染产物（0 外部临时资源链接）。
   - 升级浅色 / 暗黑双主题语义色板（`--bg-callout`、`--bg-success-soft`、`--bg-warning-soft`、`--bg-danger-soft`、说话人语义色点、`shadow-card` / `shadow-hud`）与 `Inter / Noto Sans SC / Microsoft YaHei UI` 字体栈，并内置 `prefers-reduced-motion` 无障碍降级保护。
   - 统一 `28px` 无边框桌面顶栏与非会议页跨页录音胶囊；修复底栏 `volcengine`（豆包实时精修 / 纯流式 / 1.0 精修）与 `qwen3-asr-flash-realtime`（千问实时 ASR）友好中文映射，补齐动态热词开启状态摘要。
2. **实时会议主工作台与防共享隐身悬浮窗三态升级（`M13-FE-002`）**
   - 实时会议主工作台升级为无缝 Edge-to-Edge 画布、`54px` 贴顶主控条与 **`26% / 46% / 28%`** 非对称主次三栏（保持用户可自由拖拽与三模块独立全屏），并优化防误触结束会议二次确认弹窗（Screen H）。
   - 人话解释卡片流彻底去套娃与去 Emoji：`14px / 24px` 扫读正文、单一 `3px` 品牌蓝左竖线「和以往需求的关系」浅蓝 Callout、圆润出处胶囊与「建议追问」一键追问胶囊。
   - 防共享隐身悬浮窗三态重构（Screen B）：`280×44` 收起胶囊（5 条微声波 + 防共享绿盾 + 极简展开）、标准磨砂 HUD 卡片（单行极简顶栏 + 内联原文出处展开）与上滑快问抽屉。
3. **知识库、历史纪要、系统设置、用量统计与核心弹窗视觉统一（`M13-FE-003`）**
   - **知识库管理（Screen C & I）**：`54px` 顶栏 + 分段 Tab + `236px` 左侧知识库列表、紧凑虚线拖拽上传条、Wave 12 术语热词同步横幅与 Excel/CSV 大表切块表头复写提示条。
   - **历史纪要与复盘（Screen D）**：`318px` 检索侧栏 + 柔和胶囊页签 + Granola 文档阅读纸张质感排版。
   - **系统设置（Screen E & J）**：`54px` 顶栏绿色本机加密保护徽章 + 导入/导出/保存更改按钮 + `252px` 六大类双行导航 + 动态热词浅蓝卡片与快捷键冲突提示。
   - **用量与费用统计（Screen G）**：`54px` 账期顶栏、4 张真实核心 KPI 卡、本机累计 Token 真实结构分布、最近会议占比与计费透明披露及汇总表尾（严守 `OD-015` Anti-Fake 红线，零虚构 7 日假图表与零分项假账单）。
   - **全局弹窗与浮层（Screen H & K）**：统一 `STEP 01/02/03` 首次引导弹窗、防共享隐私授权弹窗、命令面板与配置导入/导出弹窗视觉层次。
4. **零后端破坏与安全边界保持**
   - 100% 纯前端视觉与交互呈现升级，**零后端 API/WS 契约改动、零 SQLite Schema 迁移（保持 `SCHEMA_VERSION = 6`）、零 Electron 主进程安全边界改动**，既有本机知识库、历史纪要、声纹库与加密密钥无损平滑升级。

---

## 2. 安装包下载与校验

> 从 [GitHub Release v1.7.0](https://github.com/nieshengkang/meeting-copilot/releases/tag/v1.7.0) 下载后，建议在 Windows PowerShell 核对 SHA256 与 `SHA256SUMS.txt`：

```powershell
Get-FileHash .\Meeting-Copilot-Setup-1.7.0-x64.exe -Algorithm SHA256
```

| 文件 | 大小 | SHA256 |
| --- | --- | --- |
| `Meeting-Copilot-Setup-1.7.0-x64.exe` | `258.37 MB` | `623E3A389A19CD0683BF8E2BE1DCD1E242195899B27783568FFB93448DEC38DE` |
| `SHA256SUMS.txt` | — | 同 Release 页面附带校验文本 |

---

## 3. 版本号对齐说明

- `frontend/package.json`：`1.6.0` → `1.7.0`
- `frontend/package-lock.json`：`1.6.0` → `1.7.0`
- `frontend/src/App.tsx`：IPC 不可用时的兜底显示版本 `'1.6.0'` → `'1.7.0'`
- `frontend/src/utils/figmaDemoSeed.ts`：开发态演示元数据版本 `'1.6.0'` → `'1.7.0'`（仅 `import.meta.env.DEV` 生效，生产构建默认 fail-closed 关闭）

---

## 4. 全量门禁与构建实测基线（Version Bump 后实跑）

| 检查项 | 命令 | 结果 |
| --- | --- | --- |
| 架构门禁 | `python tools/check-architecture.py` | 5/5 规则通过（`NO_RENDERER_NODE_IMPORT` 64 文件），0 skip，0 violation |
| 治理脚本单测 | `python -m unittest discover -s tools -p "test_*.py" -q` | 10/10 OK |
| 后端单测 & 契约 | `backend\.venv\Scripts\python.exe -m pytest backend\tests -q` | **269 passed** |
| E2E 跨进程冒烟 | `backend\.venv\Scripts\python.exe -m pytest e2e -q -rs` | **26 passed, 0 skipped**（合计 `295 passed, 0 skipped`） |
| 前端类型检查 | `npm --prefix frontend run typecheck` | PASS（`tsconfig.json` + `tsconfig.electron.json`） |
| 前端单测 | `npm --prefix frontend test -- --run` | **42 files / 187 passed** |
| `develop` 合并全量 CI | GitHub Actions Run `#47528383319` | **6/6 作业全绿**（`architecture-gate` / `inventory` / `governance-check` / `backend` / `contract-smoke` / `frontend`） |
| PyInstaller 冻结后端真冒烟 | `scripts\build-win-installer.ps1` 内 `[2/4]` `scripts\smoke_frozen_backend.py` | **10/10 PASS**（`server.ready 3.32s`、`wasapi`、`sherpa_onnx`、`.docx/.pdf/.xlsx`、火山 `Seed-ASR` & 百炼 `Qwen3-Realtime` 配置持久化） |
| Windows NSIS 打包 | `powershell -ExecutionPolicy Bypass -File scripts\build-win-installer.ps1` | **PASS**（生成 `Meeting-Copilot-Setup-1.7.0-x64.exe`，`258.37 MB`） |

---

## 5. 测试范围与真假边界说明（Anti-Fake Honest Statement）

- **真实冻结与打包链路（REAL）**：Windows 本机真实构建 PyInstaller `--onedir` 独立后端（内含本地 Pyannote / CAM++ ONNX 声纹模型及多格式文档解析依赖），拉起真实 `meeting-copilot-backend.exe` 执行 10 项全量冒烟（`10/10 PASS`），由 `electron-builder` 打包生成可安装 `Meeting-Copilot-Setup-1.7.0-x64.exe`，并在 1440×900 真实 Chromium 桌面视口完成浅/暗模式与多页面视觉及 0 报错 / 0 破损资源核验。
- **Mock / 合成环境范围（MOCK / SYNTHETIC）**：自动化测试中的 `269` 个后端单测、`26` 个跨进程 E2E 冒烟运行于本地环回模拟服务端与合成音频/文本环境；前端 `42` 个套件 / `187` 项 Vitest 用例运行于 `jsdom` + Mock IPC/API 环境。
