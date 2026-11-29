# CCR-004 — 知识库多格式文档上传（PDF / Excel / CSV / TXT）与超长表格表头复写分块契约变更

- **状态**：`PENDING_APPROVAL`（关联的 4 项产品规则已于 2026-11-29 获人工 CTO 批准落入 [15-Wave11-多格式文档导入与大表分块增量裁决-v1.0.md](../../docs/01-prd/15-Wave11-多格式文档导入与大表分块增量裁决-v1.0.md)；待人工 CTO 批准本 CCR 后同步回写 Contract 02 并启动开发）
- **提出方**：主控 AI（Work / Orchestrator）
- **目标版本**：`v1.5.0`（Wave 11）
- **关联任务 / Issue**：`M11-BE-001`、`M11-BE-002`、`M11-FE-001`、`M11-QA-001`（见 [WAVE_11_PLAN.md](../WAVE_11_PLAN.md)）
- **当前 Contract**：
  - [02-Knowledge-Base-Contract-v0.1.md](../../docs/04-api/02-Knowledge-Base-Contract-v0.1.md) §1、§1.1、§2.1、§2.2、§4.2
- **是否涉及产品裁决**：`YES`（已于 2026-11-29 由人工 CTO 拍板闭环，见 15 号增量裁决与 `OD-007 ~ OD-010`）

---

## 1. 发现的问题（人话场景描述）

1. **常见评审附件无法直接上传**：当前契约锁死仅接收 `.docx` 与 `.md`。用户拿到电子版 `.pdf` 需求书、`.xlsx`/`.xls`/`.csv` 接口字典与错误码清单、`.txt` 补充说明时无法直接拖入知识库；误传旧版 `.doc` 时也缺少清晰转换指引。
2. **超长表格“整表不分块”在 Excel 与大型 PRD 表格下会导致失败或失准**：
   - 当前 Contract 02 §2.2 规定“单个 Markdown 表格整体保留在一个块内，单表超 800 字时允许该块无限超长”；
   - 一旦导入几百行的 Excel Sheet（可达数万字），单块会直接触发云端 Embedding 接口单条输入超长报错（HTTP 400）；且此前在 [资产权限 PRD 检索评估](../progress/2026-11-24/asset-permission-prd/ACCEPTANCE_EVALUATION.md) 中已验证，`6,258` 字的单块大表会导致局部规则行被稀释、回答准确率下降。

---

## 2. 是否已有 SSOT / PRD 支撑

- [01-SSOT-Meeting-Copilot-v1.0.md](../../docs/00-ssot/01-SSOT-Meeting-Copilot-v1.0.md) §2 已将 `pdf/txt` 等多格式文档支持列为 `V1.x` 演进方向；
- [15-Wave11-多格式文档导入与大表分块增量裁决-v1.0.md](../../docs/01-prd/15-Wave11-多格式文档导入与大表分块增量裁决-v1.0.md) 已由人工 CTO 明确批准 7 种格式范围、电子版 PDF 非 OCR 边界、Excel 多 Sheet 章节映射、`10,000` 非空行上限及 `> 1,200` 字表格「整行切分 + 表头复写」规则。

---

## 3. 建议契约变更明细（针对 Contract 02）

> **兼容性承诺**：**零 REST 路径/方法变更、零请求体字段破坏、零 WebSocket 事件变更、零 SQLite Schema 迁移**。既有 `ApiErrorEnvelope.error.details` 本身即为可扩展字典（`Record<string, unknown>`）。

### 3.1 允许上传的扩展名扩展（修订 Contract 02 §1 & §4.2）

- `KB_ALLOWED_FILE_EXTENSIONS` 由 `[".docx", ".md"]` 扩展为（大小写不敏感）：
  ```json
  [".docx", ".md", ".pdf", ".xlsx", ".xls", ".csv", ".txt"]
  ```
- 单文件上传上限保持 **`50 MB`**（`52,428,800` bytes）不变；原始文件按原扩展名落盘至 `MC_DATA_DIR/kb_files/<kb_id>/<doc_id><ext>`，`POST /api/v1/documents/{doc_id}/reparse` 原生支持全部 7 种格式重解析。

### 3.2 错误码保持不变，结构化扩展 `error.details` 诊断细分（修订 Contract 02 §1.1）

不新增顶层 `ApiErrorCode` 枚举值，复用既有 `UNSUPPORTED_FILE_TYPE (400)` 与 `DOC_PARSE_FAILED (422)`，并在 `error.details` 中约定稳定子原因字段供前端精确渲染人话引导：

| HTTP | `error.code` | 触发场景 | `error.details` 约定字段 | 推荐用户提示文案 |
|---|---|---|---|---|
| `400` | `UNSUPPORTED_FILE_TYPE` | 上传 `.doc`（旧版二进制 Word） | `{"supported_extensions": [...], "detected_ext": ".doc", "legacy_doc_hint": true}` | 暂不支持旧版 `.doc`，请在 Word/WPS 中另存为 `.docx` 或 `.pdf` 后上传 |
| `400` | `UNSUPPORTED_FILE_TYPE` | 上传其他不支持后缀（如 `.pptx`/`.png`） | `{"supported_extensions": [...], "detected_ext": "<ext>", "legacy_doc_hint": false}` | 不支持的文件格式，支持 `.docx` / `.md` / `.pdf` / `.xlsx` / `.xls` / `.csv` / `.txt` |
| `422` | `DOC_PARSE_FAILED` | PDF 受密码保护加密 | `{"reason": "pdf_encrypted"}` | 该 PDF 已加密保护，请移除密码或导出无密码电子版后上传 |
| `422` | `DOC_PARSE_FAILED` | PDF 全篇无可提取文字（纯图片扫描件） | `{"reason": "pdf_image_only"}` | 该 PDF 为扫描图片版，暂不支持图片 OCR，请上传可复制文字的电子版文档 |
| `422` | `DOC_PARSE_FAILED` | Excel / CSV 非空数据行超过 `10,000` 行 | `{"reason": "table_too_many_rows", "max_rows": 10000, "actual_rows": <int>}` | 表格非空数据行超过 10,000 行上限，请拆分或筛选核心业务规则表后上传 |
| `422` | `DOC_PARSE_FAILED` | 空文件、全空工作簿、损坏文件或编码无法识别 | `{"reason": "empty_file" \| "no_extractable_text" \| "corrupted_file"}` | 文档内容为空或文件已损坏，无法提取有效文本 |

### 3.3 多格式转规范 Markdown 规则（修订 Contract 02 §2.1）

1. **`.pdf`（电子文字版）**：
   - 逐页提取表格与文本段落，表格转为标准 GFM Markdown 表格；忽略页内位图；
   - 页码与章节映射：若存在 PDF 大纲书签且映射到页码，生成对应层级 `#` 标题并附页码标注（如 `## 3.2 结算规则（第 8 页）`）；若无大纲书签，按页生成 `# 第 N 页`，保证 `heading_path` 必含页码出处。
2. **`.xlsx` / `.xls`（Excel 工作簿）**：
   - 读取单元格计算结果值（而非公式源码），格式化日期/布尔/数值避免无意义浮点尾数（如 `100.0` 整数化显示或保留有效小数）；
   - 跳过无任何非空单元格的空白 Sheet；跳过首尾全空行列；展开合并单元格（左列/表头合并向子行/子列合理继承填充，防止拆块后丢失所属分类）；
   - 每个非空 Sheet 以 `# <Sheet名称>` 作为一级章节标题，下方输出标准 GFM Markdown 表格；若 Sheet 首行前存在独立说明标题行，保留为段落后再起表头。
3. **`.csv`**：
   - 按 `utf-8-sig` → `utf-8` → `gb18030` 顺序解码并自动识别常见分隔符（`,` / `\t` / `;`），跳过全空行，首行非空行作为表头转为标准 GFM Markdown 表格。
4. **`.txt`**：
   - 按 `utf-8-sig` → `utf-8` → `gb18030` 顺序解码并规范化换行与多余空行（与 `.md` 解码规则一致）。

### 3.4 超长表格「整行切分 + 表头复写」分块规则（修订 Contract 02 §2.2）

- 引入常量 `MAX_TABLE_CHUNK_CHARS = 1200`：
  1. 当单个 GFM Markdown 表格总字符数 **`≤ 1,200`** 时：保持原子性，整张表完整保留在同一分块内（与既有契约一致）；
  2. 当单个 GFM Markdown 表格总字符数 **`> 1,200`** 时：
     - 提取前两行 `header_prefix = "<表头行>\n<分隔行>"`；
     - 按**完整数据行**顺序累加组装子块，使每个子块（含 `header_prefix`）长度不超过 `1,200` 字符；
     - 每个子块顶部均包含 `header_prefix`（即第 2、3…N 个表格子块均自动复写原表头与 `| --- |` 分隔行）；
     - **超长单行兜底**：若某一行数据加上 `header_prefix` 本身已超过 `1,200` 字符，则该单行连同 `header_prefix` 独立成为一个分块（若极端单行超 `6,000` 字符，做安全字符截断保护以防单条 Embedding 溢出），严禁破坏列管道符个数；
     - 同一 Sheet/章节拆出多个表格子块时，`heading_path` 保持该章节路径不变（前端与引用天然兼容）。

---

## 4. 影响范围评估

- **模块影响**：
  - 后端：`backend/app/domain/kb/parser.py`、`backend/app/domain/kb/chunker.py`、`backend/pyproject.toml`
  - 前端：`frontend/src/types/contract.ts`、`frontend/src/stores/kbStore.ts`、`frontend/src/pages/KnowledgeBasePage.tsx`、`frontend/src/components/kb/DocumentManagerTab.tsx`、`frontend/src/components/OnboardingModal.tsx`
  - 打包与测试：`backend/meeting_copilot_backend.spec`、`scripts/smoke_frozen_backend.py`、`backend/tests/**`、`frontend/tests/**`、`e2e/**`
- **API 影响**：端点与 JSON 字段名零破坏；扩展支持上传后缀与错误 `details` 诊断键值。
- **Schema / DB 影响**：**无**（保持 `SCHEMA_VERSION = 6` 不变）。
- **Event / 异步任务影响**：**无**（解析与分块继续通过 `asyncio.to_thread` 在后台线程执行，不阻塞实时音频与 WebSocket 事件循环）。
- **依赖与安全影响**：选用 MIT/BSD/Apache 宽松协议且具 `Python 3.13 win_amd64` 预编译轮子的 `pdfplumber` + `python-calamine`；显式禁用含 AGPL 协议及 `onnxruntime` DLL 冲突风险的 `PyMuPDF`。
