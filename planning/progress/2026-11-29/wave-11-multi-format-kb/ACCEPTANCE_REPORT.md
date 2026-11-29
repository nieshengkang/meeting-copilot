# Wave 11 验收报告（知识库多格式文档导入与超大表格分块升级）

- **日期**：2026-11-29
- **专题分支**：`feat/wave-11-multi-format-kb`
- **上位裁决与契约**：
  - [15-Wave11-多格式文档导入与大表分块增量裁决-v1.0.md](../../../../docs/01-prd/15-Wave11-多格式文档导入与大表分块增量裁决-v1.0.md)
  - [CCR-004-multi-format-kb-upload-and-table-chunking.md](../../../ccr/CCR-004-multi-format-kb-upload-and-table-chunking.md)
  - [02-Knowledge-Base-Contract-v0.1.md](../../../../docs/04-api/02-Knowledge-Base-Contract-v0.1.md)

---

## 1. 交付范围与实现摘要

| Issue | 角色 | 核心交付 |
|---|---|---|
| `M11-BE-001` | Backend | `backend/pyproject.toml` 引入 `pdfplumber` + `python-calamine`（排除 `PyMuPDF`）；`backend/app/domain/kb/parser.py` 扩展支持 `.docx / .md / .pdf / .xlsx / .xls / .csv / .txt` 7 种格式、PDF 书签+页码映射、Excel 多 Sheet/公式缓存值/合并单元格/首行横幅处理、`10,000` 非空行保护、`.doc`/`pdf_encrypted`/`pdf_image_only`/`table_too_many_rows` 结构化错误详情 |
| `M11-BE-002` | Backend | `backend/app/domain/kb/chunker.py` 升级：`≤ 1,200` 字表格整表保留；`> 1,200` 字表格按整行切分并在每个后续子块顶部自动复写表头行与分隔行；单行超长独立成块及保列数安全截断 |
| `M11-FE-001` | Frontend | 扩展 `KB_ALLOWED_FILE_EXTENSIONS`、隐藏文件框 `accept` 与全屏拖拽提示；文档列表与预览抽屉展示格式徽标（Word / PDF / Excel / XLS / CSV / Markdown / TXT）；映射 `.doc`、加密/扫描 PDF、超万行表格为人话中文引导；同步产品导览第 3 页及新手指引说明 |
| `M11-QA-001` | QA | 更新 `backend/meeting_copilot_backend.spec`、`scripts/smoke_frozen_backend.py`（冻结 `.exe` 真跑 `.docx` + `.pdf` + `.xlsx` 上传与检索）及 `e2e/test_wave11_multi_format_kb_smoke.py` |

---

## 2. 质量门禁与真实运行结果

| 检查项 | 精确命令 | 真实结果 |
|---|---|---|
| 静态架构门禁 | `python tools/check-architecture.py` | **PASSED**：5/5 规则，0 skipped，0 违规 |
| 门禁自身正反例单测 | `python -m unittest discover -s tools -p "test_*.py" -q` | **PASSED**：10/10 OK |
| 后端全量测试 | `backend\.venv\Scripts\python.exe -m pytest backend\tests -q` | **258 passed**（含新增 `test_kb_multi_format_parser.py` 与 `test_kb_large_table_chunking.py`） |
| 跨进程契约冒烟 | `backend\.venv\Scripts\python.exe -m pytest e2e -v -rs` | **25 passed, 0 skipped**（含 `test_wave11_multi_format_kb_smoke.py`） |
| 前端类型检查 | `npm --prefix frontend run typecheck` | **PASSED**（renderer + electron 双 tsconfig 0 error） |
| 前端单元测试 | `npm --prefix frontend test` | **40 files / 181 passed** |
| 前端生产构建 | `npm --prefix frontend run build` | **PASSED**（Vite + Electron tsc 编译成功） |
| PyInstaller 冻结后端冒烟 | `scripts/smoke_frozen_backend.py backend/dist/meeting-copilot-backend/meeting-copilot-backend.exe` | **PASSED**：9/9 检查通过（`server.ready` 3.55s、`wasapi`、`sherpa_onnx`、`.docx`、`.pdf`、`.xlsx` 多块复写表头与检索命中）；冻结后端目录体积 `484.46 MB`（未压缩 `--onedir`） |

---

## 3. Anti-Fake 边界声明（Mock vs Real）

- **真实运行部分**：
  - `pdfplumber`（`pdfminer.six` + `pypdfium2`）真实解析电子版 PDF 正文/表格/书签/加密错误/空白扫描件；
  - `python-calamine` 真实解析 OOXML `.xlsx` 与 BIFF8 `.xls` 工作簿、多 Sheet、合并单元格与公式缓存值；
  - 真实 SQLite（Schema v6 无迁移）、LanceDB、中文 `jieba` + `rank_bm25` 混合检索及 Windows PyInstaller `--onedir` 冻结可执行文件启动与进程通信；
  - 真实 Windows WASAPI 设备枚举与 `sherpa_onnx` ONNX 模型共存验证通过。
- **Mock / 合成数据部分**：
  - 后端单测、跨进程 E2E 与冻结后端冒烟中的向量化均使用确定性 64 维 **Mock Embedding（`is_mock: true`）**，未在自动化套件中调用真实云端百炼 Embedding API；
  - 测试用 `.pdf` / `.xlsx` / `.xls` 样本由纯 Python 测试构造器生成（非外部商业涉密文档），尚未在本轮构建最终 Windows NSIS `.exe` 安装包与图形窗口点按实测（NSIS 打包留待合入 `develop` / 发版授权后执行）。
