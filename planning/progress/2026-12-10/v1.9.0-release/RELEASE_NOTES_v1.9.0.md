# Meeting Copilot `v1.9.0` Release Notes

- **Version**: `v1.9.0`
- **Release Date**: `2026-12-10`
- **Release Branch**: `chore/v1.9.0-release`（基于 `develop` `6bc87f8`，完整合入 Xiaoqi 8 屏重构 PR `#96`）
- **Installer Artifact**: `Meeting-Copilot-Setup-1.9.0-x64.exe`
- **Installer Size**: `261.62 MB`
- **Installer SHA256**: `6BFC398B0531EC39134BD26C99D7FA6B38A29CA680CC212CAC2F904CECF10167`

---

## 1. 本版核心亮点（Xiaoqi Redesign 全量 8 屏 1:1 视觉重构）

1. **全局壳层与统一浮空磨砂侧边栏（Screen 00 ~ 08）**
   - 统一 `Sidebar` 浮空磨砂玻璃卡片形态（`floatingGlass = true`）、蓝色渐变激活胶囊与底部 `DPAPI 数据加密保护中` 蓝盾矢量卡，修复侧边栏悬停收缩按钮（`sidebar-collapse-toggle`）叠层与位置避免被裁切或遮挡品牌标题。
   - 全站统一冷灰蓝浅色基底（`#F4F7FC` / `#FFFFFF`）并同步支持深浅色主题切换，严格保留 Windows 11 右上角原生/模拟窗口控制按钮（无 macOS 圆点）。
2. **实时会议工作台、置顶隐身悬浮窗与历史纪要详情（Screen 01 / 02 / 06）**
   - 会议工作台顶部配流光丝带装饰与通透三栏排版，清晰的说话人徽标与引用溯源胶囊；置顶防共享悬浮窗提供紧凑磨砂玻璃卡片与快捷追问栏。
   - 历史纪要页对齐左侧会议列表卡片与右侧 Hero 卡片顶部基线，Hero 采用天蓝→熏衣草渐变与顶部破边 `16px` 3D 晶透玻璃文档切图，右下角「沉淀到知识库」「导出 Markdown」双胶囊自然压在切图底边前方，下方保持 Bento 四卡布局。
3. **用量统计洞察与多格式知识库三栏预览（Screen 03 / 04）**
   - 用量统计页去除顶部多余 `36px` 白条，全宽 4 张 KPI 卡片内置满宽自适应 29 根细针波形、LLM 折线与 5×20 圆点矩阵，极坐标圆角扇环仪表盘各分段精准分离且琥珀小胶囊独立居中。
   - 知识库页优化顶部 3D 磨砂玻璃文件夹 Hero 缩放比例与左侧渐隐遮罩，配合 7 类文件纯矢量 3D 徽标与三栏常驻切片预览（大表整行切分与表头复写提示清晰）。
4. **首次引导门户、模型与服务商设置中心及启动加载窗（Screen 05 / 07 / 08）**
   - 首次进入欢迎门户还原 3 张浅色渐变 `STEP 01~03` 引导卡与 4 步进度条；系统设置「模型与服务商」重构为透明顶栏、206px 浮空分类卡、火山引擎 Seed-ASR 2.0 主力卡（倾斜 12° 纯 CSS/SVG 晶透声波芯片与单行控件）、等高隔离 LLM/Embedding 双卡及置底操作栏。
   - 同步升级启动加载窗 `public/splash.html` 至 `v1.9.0`；本版为纯前端重构，**零后端接口 / 零 SQLite Schema 变更**。

---

## 2. 安装包下载与校验

> 从 [GitHub Release v1.9.0](https://github.com/nieshengkang/meeting-copilot/releases/tag/v1.9.0) 下载后，建议在 Windows PowerShell 核对 SHA256 与 `SHA256SUMS.txt`：

```powershell
Get-FileHash .\Meeting-Copilot-Setup-1.9.0-x64.exe -Algorithm SHA256
```

| 文件 | 大小 | SHA256 |
| --- | --- | --- |
| `Meeting-Copilot-Setup-1.9.0-x64.exe` | `261.62 MB` | `6BFC398B0531EC39134BD26C99D7FA6B38A29CA680CC212CAC2F904CECF10167` |
| `SHA256SUMS.txt` | — | 同 Release 页面附带校验文本 |

---

## 3. 版本号对齐说明

- `frontend/package.json`：`1.8.0` → `1.9.0`
- `frontend/package-lock.json`：`1.8.0` → `1.9.0`
- `frontend/public/splash.html`：`v1.8.0` → `v1.9.0`
- `frontend/src/App.tsx`：IPC 不可用时兜底版本与欢迎页标题 `'1.8.0'` → `'1.9.0'`
- `frontend/src/utils/figmaDemoSeed.ts`：开发态演示元数据版本 `'1.8.0'` → `'1.9.0'`（仅 `import.meta.env.DEV` 生效）
- `frontend/tests/wave15LoadingAndFirstLaunch.test.tsx`：同步 `1.9.0` 版本断言与 `2.0.0` 未来升级导览校验

---

## 4. 全量门禁与构建实测基线（Version Bump 后实跑）

| 检查项 | 命令 | 结果 |
| --- | --- | --- |
| 架构门禁 | `python tools/check-architecture.py` | **5/5 PASSED**（`NO_RENDERER_NODE_IMPORT` 70 文件，0 skip，0 violation） |
| 治理脚本单测 | `python -m unittest discover -s tools -p "test_*.py" -q` | **10/10 OK** |
| 前端类型检查 | `npm --prefix frontend run typecheck` | **PASS**（`tsconfig.json` + `tsconfig.electron.json`） |
| 前端单测 | `npm --prefix frontend test` | **44 files / 204 passed, 0 skipped** |
| 8 屏严格视觉验收（重构后实跑） | Playwright `--strict`（`1240×820`）+ `1920×1080` 宽屏复核 | **9/9 PASS** |
| PyInstaller 冻结后端真冒烟 | `scripts\build-win-installer.ps1 -SkipBackendBuild` 内 `[2/4]` `scripts\smoke_frozen_backend.py` | **11/11 PASS**（`server.ready in 5.71s`、`wasapi`、`sherpa_onnx`、`.docx/.pdf/.xlsx`、火山 `Seed-ASR` & 百炼 `Qwen3-Realtime`、`/usage/by-provider & /usage/daily`） |
| Windows NSIS 打包 | `powershell -ExecutionPolicy Bypass -File scripts\build-win-installer.ps1 -SkipBackendBuild` | **PASS**（生成 `Meeting-Copilot-Setup-1.9.0-x64.exe`，`261.62 MB`） |

---

## 5. 测试范围与真假边界说明（Anti-Fake Honest Statement）

- **真实冻结与打包链路（REAL）**：使用本地已冻结的 Python 后端产物（`backend/dist/meeting-copilot-backend/meeting-copilot-backend.exe`）实跑 11 项本地服务端冒烟检查（`11/11 PASS`），并由 `electron-builder` 完成 `Meeting-Copilot-Setup-1.9.0-x64.exe` 安装包封装与 SHA256 校验；同时在无头 Chromium 的 `1240×820`（严格 DOM/几何校验 9/9 PASS）与 `1920×1080` 视口下完成 8 屏 1:1 渲染验收。
- **Mock / 合成环境范围（MOCK / SYNTHETIC）**：前端 `44` 个套件 / `204` 项 Vitest 用例运行于 `jsdom` + Mock IPC/API 环境。
