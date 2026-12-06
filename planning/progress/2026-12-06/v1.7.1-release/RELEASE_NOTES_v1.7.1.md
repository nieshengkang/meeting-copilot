# Meeting Copilot `v1.7.1` Release Notes

- **Version**: `v1.7.1`
- **Release Date**: `2026-12-06`
- **Release Branch**: `chore/v1.7.1-release`（基于 `develop` `dc9b024`，完整合入 Wave 14 PR `#89` 与全套 Figma 1:1 UI 对齐 PR `#90`）
- **Installer Artifact**: `Meeting-Copilot-Setup-1.7.1-x64.exe`
- **Installer Size**: `258.41 MB`
- **Installer SHA256**: `4D4E4A3C59F909A5232B16710E349577AB18FC2EB47907B8EE8BA4FD5F952565`

---

## 1. 本版核心亮点（Wave 14 用量洞察 + Figma 全套 13 屏 UI 1:1 深度还原）

1. **Wave 14 本地用量洞察与服务商费用拆分（PR `#89`，Figma Screen L & Screen M）**
   - 新增纯本地统计聚合接口 `/api/v1/usage/by-provider` 与 `/api/v1/usage/daily`，严格按本机自然日时区分桶（空日补零），支持 `近 7 日 / 近 30 日 / 本月 / 全部` 切换与 `预估费用 / ASR 时长 / LLM Token / 向量 Token` 四维指标。
   - 内置各云厂商公开参考单价表（含豆包 Seed-ASR、阿里云百炼 Qwen/Paraformer、DeepSeek 与通用回退透明标注，仅作用于新记录，不篡改历史账单），支持双路 ASR 独立记账、历史切商留痕标识，以及生产态 fail-closed 隔离 Mock 演示用量。
   - 用量趋势柱图补齐悬停浮卡明细、空态「去开始会议 / 检查模型配置」双引导与异常重试提示。
2. **知识库管理 1:1 还原 Figma Screen C & Screen I（PR `#90`）**
   - 升级为**三栏常驻工作区**（左 `236px` 知识库列表 + 中栏文档工作区 + 右侧 `387px` 常驻 inline 切片预览栏，支持一键展开为 `65vw` 宽屏抽屉）。
   - 文档列表精简为 4 列（`文档名称 / 格式 / 切片与规模 / 启用`），移除冗余二级表头，选中文档浅蓝高亮，格式胶囊改为无硬边框软底色，悬浮显现轻量预览/重解析/删除按钮；左侧底部补齐索引维度（`· 1024d`），顶栏术语页签动态显示术语总数。
   - 电子表格切片预览补齐绿色表头复写提示条、Sheet 分组过滤胶囊、浅蓝高亮表格卡与 `表头已复写` 标注；术语热词与混合检索测试子页签统一单卡布局，清除残留原生 `📎` Emoji。
3. **系统设置 1:1 还原 Figma Screen E & Screen J（PR `#90`）**
   - **服务商聚合主页**：重构为「火山引擎 · 豆包实时语音识别（Seed-ASR）」主力推荐大卡（内嵌三级动态热词浅蓝开关条）+「阿里云百炼」统一卡（顶行右侧嵌入 `切换高级混搭模式 ↗`）+ 底部能力汇总条（CAM++ / 网络策略 / 防共享隐身 + 管理全局快捷键）。
   - **网络 / 音频声纹 / 外观与快捷键**：升级 2×2 单选圆点网络策略卡与绿色分项延迟诊断条、WASAPI `16kHz / 40ms PCM 正常` 徽章与本地持久声纹卡、色块横向主题卡、分割线全局快捷键与红底热键冲突高亮行；清除旧版残留「悬浮圆盘」文案。
4. **历史纪要与全局弹窗 1:1 精修（PR `#90`，Screens D / F / H / K）**
   - 历史列表单搜索框、会议卡第二行单行防折行 + 右侧绿色 `已有纪要` 胶囊；右栏按钮顺序对齐 `复制 Markdown · 重新生成 · 导出 .md`；纯白 Granola 纪要纸张卡；**彻底清除历史「人话解释」页签 5 处原生 Emoji（`🗣🧩📚📎❓`）**。
   - 同步升级配置导出双模式卡 / 导入双栏对比卡、产品导览首页 2×2 能力卡 + 3 步流程条、首次上手向导底栏、隐私合规绿底承诺卡、命令面板 `Ctrl+1/2/3` & `Alt+Shift+M` & `F1` 快捷键、页面自适应底部状态栏与暗黑模式图标对比度。

---

## 2. 安装包下载与校验

> 从 [GitHub Release v1.7.1](https://github.com/nieshengkang/meeting-copilot/releases/tag/v1.7.1) 下载后，建议在 Windows PowerShell 核对 SHA256 与 `SHA256SUMS.txt`：

```powershell
Get-FileHash .\Meeting-Copilot-Setup-1.7.1-x64.exe -Algorithm SHA256
```

| 文件 | 大小 | SHA256 |
| --- | --- | --- |
| `Meeting-Copilot-Setup-1.7.1-x64.exe` | `258.41 MB` | `4D4E4A3C59F909A5232B16710E349577AB18FC2EB47907B8EE8BA4FD5F952565` |
| `SHA256SUMS.txt` | — | 同 Release 页面附带校验文本 |

---

## 3. 版本号对齐说明

- `frontend/package.json`：`1.7.0` → `1.7.1`
- `frontend/package-lock.json`：`1.7.0` → `1.7.1`
- `frontend/src/App.tsx`：IPC 不可用时的兜底显示版本 `'1.7.0'` → `'1.7.1'`
- `frontend/src/utils/figmaDemoSeed.ts`：开发态演示元数据版本 `'1.7.0'` → `'1.7.1'`（仅 `import.meta.env.DEV` 生效）

---

## 4. 全量门禁与构建实测基线（Version Bump 后实跑）

| 检查项 | 命令 | 结果 |
| --- | --- | --- |
| 架构门禁 | `python tools/check-architecture.py` | 5/5 规则通过（`NO_RENDERER_NODE_IMPORT` 67 文件），0 skip，0 violation |
| 治理脚本单测 | `python -m unittest discover -s tools -p "test_*.py" -q` | 10/10 OK |
| 后端单测 & 契约 | `backend\.venv\Scripts\python.exe -m pytest backend\tests -q` | **274 passed** |
| E2E 跨进程冒烟 | `backend\.venv\Scripts\python.exe -m pytest e2e -q -rs` | **27 passed, 0 skipped**（合计 `301 passed, 0 skipped`） |
| 前端类型检查 | `npm --prefix frontend run typecheck` | PASS（`tsconfig.json` + `tsconfig.electron.json`） |
| 前端单测 | `npm --prefix frontend test -- --run` | **43 files / 191 passed** |
| PyInstaller 冻结后端真冒烟 | `scripts\build-win-installer.ps1` 内 `[2/4]` `scripts\smoke_frozen_backend.py` | **11/11 PASS**（`server.ready 2.85s`、`wasapi`、`sherpa_onnx`、`.docx/.pdf/.xlsx`、火山 `Seed-ASR` & 百炼 `Qwen3-Realtime`、`/usage/by-provider & /usage/daily`） |
| Windows NSIS 打包 | `powershell -ExecutionPolicy Bypass -File scripts\build-win-installer.ps1` | **PASS**（生成 `Meeting-Copilot-Setup-1.7.1-x64.exe`，`258.41 MB`） |

---

## 5. 测试范围与真假边界说明（Anti-Fake Honest Statement）

- **真实冻结与打包链路（REAL）**：Windows 本机真实构建 PyInstaller `--onedir` 独立后端（内含本地 Pyannote / CAM++ ONNX 声纹模型及多格式文档解析依赖），拉起真实 `meeting-copilot-backend.exe` 执行 11 项全量冒烟（`11/11 PASS`），由 `electron-builder` 打包生成可安装 `Meeting-Copilot-Setup-1.7.1-x64.exe`，并在 `1440×900` 真实 Edge Chromium 桌面视口完成知识库、系统设置、历史纪要、实时会议（浅/暗）与用量统计 11 屏 1:1 实景对比核验。
- **Mock / 合成环境范围（MOCK / SYNTHETIC）**：自动化测试中的 `274` 个后端单测、`27` 个跨进程 E2E 冒烟运行于本地环回模拟服务端与合成音频/文本环境；前端 `43` 个套件 / `191` 项 Vitest 用例运行于 `jsdom` + Mock IPC/API 环境。
