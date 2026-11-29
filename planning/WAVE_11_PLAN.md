# Wave 11 研发计划（v1.5.0：知识库多格式文档导入与超大表格分块升级）

- **状态**：`DONE`（2026-11-29 经 PR `#78` / `3d30a00` 合入 `develop`，CI Run `46216071694` 6/6 全绿；尚未发布 `main`）
- **基线版本**：`v1.4.0`（`develop` `919272c` / `main` `cab0dfe`，已完成 Wave 10 声纹分离与台账收口）
- **上位裁决**：[15-Wave11-多格式文档导入与大表分块增量裁决-v1.0.md](../docs/01-prd/15-Wave11-多格式文档导入与大表分块增量裁决-v1.0.md)（2026-11-29 人工 CTO 批准）
- **契约变更单**：[CCR-004-multi-format-kb-upload-and-table-chunking.md](ccr/CCR-004-multi-format-kb-upload-and-table-chunking.md)
- **核心目标**：打通需求评审高频附件（`.pdf` / `.xlsx` / `.xls` / `.csv` / `.txt`）的一键入库、章节/Sheet/页码出处溯源与会中实时解释引用，并通过「超长表格整行切分 + 表头自动复写」彻底消除大型表格 Embedding 超限报错与长表检索失准痛点。

---

## 1. 本波做什么 / 明确不做什么

### In Scope

1. **知识库 7 种格式导入与解析（后端）**
   - 在原有 `.docx`、`.md` 基础上新增 `.pdf`（电子文字版正文+表格+页码/书签路径）、`.xlsx` / `.xls`（多 Sheet 自动跳过空表 + 读取计算缓存值 + 合并单元格填充 + `# <Sheet名>` 章节映射）、`.csv`（`UTF-8/GB18030` 编码自适应 + 分隔符识别）、`.txt`（编码自适应文本规范化）；
   - 对旧版二进制 `.doc`、加密 PDF、纯图片扫描版 PDF、超 `10,000` 非空数据行表格返回结构化错误详情与清晰中文引导；
   - 保持 `50 MB` 单文件大小上限与 `reparse` 重解析全格式兼容，零 SQLite Schema 迁移。
2. **超大表格「整行切分 + 表头复写」分块升级（后端）**
   - `≤ 1,200` 字的中小表格继续整表保留在同一分块；
   - `> 1,200` 字的超长表格按整行边界切分（目标上限 `1,200` 字），每个后续子块顶部自动复写原表头与 `| --- |` 分隔行；极端超长单行独立成块并带安全上限保护，绝不破坏列管道符结构。
3. **前端知识库上传交互、格式徽标与人话报错引导（前端）**
   - 扩展 `KB_ALLOWED_FILE_EXTENSIONS`、隐藏 `<input accept>` 与全工作区拖拽提示，支持全部 7 种格式；
   - 文档列表与预览抽屉展示清晰格式标签（Word / PDF / Excel / CSV / Markdown / TXT）；
   - 将 `.doc` 转换提示、扫描版/加密 PDF 提示、超 `10,000` 行提示映射为直观中文错误反馈；更新空状态与产品导览第 3 页说明。
4. **Windows 独立后端打包集成与真机大表验收（QA / Release）**
   - 更新 `backend/meeting_copilot_backend.spec`，安全收集 `pdfplumber`（`pdfminer.six` / `pypdfium2`）与 `python-calamine` 依赖，严防污染 `sherpa-onnx`；
   - 扩展 `scripts/smoke_frozen_backend.py` 冻结 `.exe` 冒烟，实测 PDF 与多 Sheet Excel 上传、混合检索与出处校验；补齐跨进程 E2E 与真机验收报告。

### Out of Scope

- 不做扫描版 PDF / 图片 OCR 文字识别，不提取文档内嵌图片与流程图；
- 不直接解析旧版二进制 `.doc`、`.pptx` 或 `.zip` 压缩包；
- 不调大 `50 MB` 单文件体积上限，不放开 `10,000` 行以上海量原始数据明细表导入；
- 不改动 SQLite Schema（保持 `SCHEMA_VERSION = 6`），不新增 REST 端点或 WebSocket 事件。

### 依赖选型与本机 `Python 3.13.14` 预核验结论

- **禁用 `PyMuPDF`（`fitz`）**：本机 `pip install --dry-run` 实测新版 `pymupdf 2.2` 会强拉 `onnxruntime 1.32`，与已内置声纹引擎 `sherpa-onnx` 的原生 ONNX Runtime 动态库存在冲突风险且具 AGPL 传染协议问题；
- **采用方案（均已通过 `Python 3.13.14 win_amd64` 预编译轮子干跑核验）**：
  - PDF：`pdfplumber`（MIT，底层 `pdfminer.six` + `pypdfium2`）；
  - Excel（`.xlsx` + `.xls`）：`python-calamine`（MIT，Rust 预编译 `cp313-win_amd64` wheel，单库同时支持新旧双格式、自动取公式计算值、低内存开销）。

---

## 2. 任务拆分与模块所有权

| Issue | 角色 | 优先级 | 允许修改目录 / 文件 | 依赖 | 核心交付物 |
|---|---|---|---|---|---|
| [M11-BE-001](issues/wave-11/M11-BE-001.md) | Backend | P0 | `backend/app/domain/kb/parser.py`, `backend/pyproject.toml`, `backend/tests/test_kb_multi_format_parser.py` | `CCR-004` 批准 | PDF / Excel / CSV / TXT 解析器、`10,000` 行保护、`.doc` / 扫描 / 加密 PDF 结构化报错与单元测试 |
| [M11-BE-002](issues/wave-11/M11-BE-002.md) | Backend | P0 | `backend/app/domain/kb/chunker.py`, `backend/tests/test_kb_large_table_chunking.py` | `CCR-004` 批准（与 `M11-BE-001` 零生产文件冲突，可并行） | `> 1,200` 字表格整行切分 + 表头复写 + 超长单行兜底，完整回归既有分块与检索单测 |
| [M11-FE-001](issues/wave-11/M11-FE-001.md) | Frontend | P0 | `frontend/**` | `CCR-004` 批准（可与 BE 并行） | 7 种后缀上传校验与拖拽提示、文件类型徽标、结构化错误中文提示、导览文案与 Vitest 单测 |
| [M11-QA-001](issues/wave-11/M11-QA-001.md) | QA | P0 | `e2e/**`, `scripts/smoke_frozen_backend.py`, `backend/meeting_copilot_backend.spec`, `planning/progress/**` | `M11-BE-001` / `M11-BE-002` / `M11-FE-001` 完成 | PyInstaller spec 更新、冻结后端 PDF+Excel 真冒烟、跨进程 E2E 与真机大表问答验收归档 |

### 共享文件冲突控制

- `WORK_STATE.md`、`planning/ISSUE_CATALOG.csv`、`planning/WAVE_11_PLAN.md` 由主控 AI 统一维护；
- [02-Knowledge-Base-Contract-v0.1.md](../docs/04-api/02-Knowledge-Base-Contract-v0.1.md) 仅在人工 CTO 批准 `CCR-004` 后由主控先行同步，Backend / Frontend Worker 不得私自改动契约文件；
- `M11-BE-001` 独占 `parser.py` 与 `pyproject.toml`，`M11-BE-002` 独占 `chunker.py`，各自新增独立测试文件，零并发互踩。

---

## 3. 执行顺序与质量门禁

```text
人工 CTO 批准 CCR-004 & 批准启动 Wave 11 开发
  → 主控同步更新 docs/04-api/02-Knowledge-Base-Contract-v0.1.md
    → M11-BE-001 + M11-BE-002 + M11-FE-001（三路零文件冲突并行，或单专题分支按序提交）
      → M11-QA-001（跨进程 E2E + PyInstaller 冻结冒烟 + 真实多格式文档问答验收）
        → 独立 Reviewer 只读复审 → 人工 CTO 批准合入 develop → 单独授权发版 v1.5.0
```

### 质量门禁（Definition of Done）

1. 架构静态门禁：`python tools/check-architecture.py`（5/5 规则，0 违规）；
2. 后端全量测试：`backend\.venv\Scripts\python.exe -m pytest backend\tests -q` 100% 通过（兼容 Linux CI Python 3.11 与 Windows Python 3.13）；
3. 前端检查：`npm --prefix frontend run typecheck && npm --prefix frontend test && npm --prefix frontend run build` 全绿；
4. 跨进程契约冒烟：`backend\.venv\Scripts\python.exe -m pytest e2e -q` 全绿，0 skip；
5. 冻结后端真冒烟：`backend\.venv\Scripts\python.exe scripts\smoke_frozen_backend.py backend\dist\meeting-copilot-backend\meeting-copilot-backend.exe` 全绿（覆盖 `.docx` + `.pdf` + `.xlsx` 上传检索与 `sherpa-onnx` 无冲突共存）；
6. 验收证据归档至 `planning/progress/<YYYY-MM-DD>/wave-11-multi-format-kb/`，明确披露 Mock Embedding 与真实云端 LLM/Embedding 的测试边界。
