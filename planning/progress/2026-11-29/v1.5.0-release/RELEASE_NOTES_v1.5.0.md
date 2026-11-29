# Meeting Copilot `v1.5.0` Release Notes

- **Version**: `v1.5.0`
- **Release Date**: `2026-11-29`
- **Release Branch**: `chore/v1.5.0-release`（基于 `develop` `f5e8b37` / Wave 11 PR `#78` `3d30a00` + PR `#79` `f5e8b37`）
- **Installer Artifact**: `Meeting-Copilot-Setup-1.5.0-x64.exe`
- **Installer Size**: `258.3 MB`
- **Installer SHA256**: `8F0FFD250D5D1D2C8A1BC9D2EE4A171C22B97E0A4C61DDD0CD54E3116F4E6404`

---

## 1. 本版核心亮点（Wave 11：知识库多格式文档导入与超大表格分块升级）

1. **知识库扩展至 7 种常见办公文档格式**（[CCR-004](../../../ccr/CCR-004-multi-format-kb-upload-and-table-chunking.md) · [15 号增量裁决](../../../../docs/01-prd/15-Wave11-多格式文档导入与大表分块增量裁决-v1.0.md)）
   - 在既有 `.docx` / `.md` 基础上新增原生支持 **`.pdf`**（`pdfplumber` 文本与表格提取）、**`.xlsx` / `.xls`**（`python-calamine` 工作表解析）、**`.csv`**（多编码容错解码 `utf-8-sig` / `utf-8` / `gb18030`）与 **`.txt`**。
   - **纯扫描件 / 空白 PDF、遗留二进制 `.doc` 与超过单表 10,000 行保护阈值的表格**均返回结构化 `422` 错误码（`DOC_EMPTY_OR_SCANNED` / `UNSUPPORTED_DOC_LEGACY` / `DOC_TABLE_ROW_LIMIT_EXCEEDED`），明确引导转存标准 `.docx` / `.xlsx` 或分拆上传，避免静默入库空白内容。
2. **超大表格（`> 1,200` 字符）整行无损分块与表头复写**
   - 当 Markdown 表格分块超过 `1,200` 字符上限时，不再被硬截断或按纯文本拆碎，而是在**整行边界**切分，并在每个续块自动复写表头与分隔行，保证跨多段的大表在 RAG 检索后依然具备完整列名上下文。
   - 保持 `Chunk.metadata` 零新增字段（契约兼容 `v1.4.0` 与既有历史知识库索引）。
3. **前端知识库文档体验升级与统一中文错误引导**
   - `KnowledgeBasePage` 支持 `.docx/.md/.pdf/.xlsx/.xls/.csv/.txt` 上传选择器与拖拽上传、格式徽标展示，并针对常见 `413` / `422` / 超万行错误给出可操作的中文指引。

---

## 2. 安装包下载与校验

> 从 [GitHub Release v1.5.0](https://github.com/nieshengkang/meeting-copilot/releases/tag/v1.5.0) 下载后，建议在 Windows PowerShell 核对 SHA256 与 `SHA256SUMS.txt`：

```powershell
Get-FileHash .\Meeting-Copilot-Setup-1.5.0-x64.exe -Algorithm SHA256
```

| 文件 | 大小 | SHA256 |
| --- | --- | --- |
| `Meeting-Copilot-Setup-1.5.0-x64.exe` | `258.3 MB` | `8F0FFD250D5D1D2C8A1BC9D2EE4A171C22B97E0A4C61DDD0CD54E3116F4E6404` |
| `SHA256SUMS.txt` | — | 同 Release 页面附带校验文本 |

---

## 3. 版本号对齐说明

- `frontend/package.json`：`1.4.0` → `1.5.0`
- `frontend/package-lock.json`：`1.4.0` → `1.5.0`
- `frontend/src/App.tsx`：IPC 不可用时的兜底显示版本 `'1.4.0'` → `'1.5.0'`

---

## 4. 全量门禁与构建实测基线（Version Bump 后重跑）

| 检查项 | 命令 | 结果 |
| --- | --- | --- |
| 架构门禁 | `python tools/check-architecture.py` | 5/5 规则通过，0 skip，0 violation |
| 治理脚本单测 | `python -m unittest discover -s tools -p "test_*.py" -q` | 10/10 OK |
| 后端单测 & 契约 | `backend\.venv\Scripts\python.exe -m pytest backend\tests -q` | **258 passed** |
| E2E 冒烟 | `backend\.venv\Scripts\pytest.exe e2e/ -v -rs` | **25 passed, 0 skipped** |
| 前端类型检查 | `npm --prefix frontend run typecheck` | PASS（`tsconfig.json` + `tsconfig.electron.json`） |
| 前端单测 | `npm --prefix frontend test` | **40 files / 181 passed** |
| PyInstaller 冻结后端真冒烟 | `powershell -ExecutionPolicy Bypass -File scripts\build-win-installer.ps1` 内 `[2/4]` `scripts\smoke_frozen_backend.py` | **9/9 PASS**（含 `.docx` / `.pdf` / `.xlsx` 真实解析建块检索、`server.ready 3.26s`、`sherpa_onnx`） |
| Windows NSIS 打包 | `powershell -ExecutionPolicy Bypass -File scripts\build-win-installer.ps1` | **PASS**（生成 `Meeting-Copilot-Setup-1.5.0-x64.exe`，`258.3 MB`） |

---

## 5. 测试范围与真假边界说明（Anti-Fake Honest Statement）

- **真实冻结与打包链路（REAL）**：Windows 本机真实构建 PyInstaller `--onedir` 独立后端（内含 `pdfplumber`、`python-calamine` 与本地 Pyannote / CAM++ ONNX 声纹模型），拉起真实 `meeting-copilot-backend.exe` 执行 HTTP/WS 健康检查、`sherpa_onnx` 校验及 `.docx` / `.pdf` / `.xlsx` 文档上传与检索回归（9/9 PASS），并由 `electron-builder` 打包生成可安装 `Meeting-Copilot-Setup-1.5.0-x64.exe`。
- **Mock / 合成环境范围（MOCK / SYNTHETIC）**：`258` 个后端单测、`25` 个 E2E 冒烟与冻结冒烟中的文档检索使用测试期构造的合成 `.pdf` / `.xlsx` / `.xls` / `.csv` / `.txt` 样本与 Mock Embedding（避免外网 Key 依赖），前端 `181` 个 Vitest 用例运行于 `jsdom` + Mock IPC/API 环境。
- **未执行项**：本发布周期未在桌面 GUI 安装后手工拖入外部商业复杂排版 PDF / Excel 进行人工视觉走查，亦未在真外网环境下运行实时云端 Embedding 全链路回归；上述链路已通过契约单测与冻结后端真实依赖打包链路验证。
