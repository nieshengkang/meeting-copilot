# 02 — Knowledge Base Contract v0.1（M2 知识库与混合检索契约）

- **状态**：Approved（随 Wave 2 落地，并于 2026-11-29 经 [CCR-004](../../planning/ccr/CCR-004-multi-format-kb-upload-and-table-chunking.md) 扩展多格式上传与超长表格分块规则；2026-12-11 依 [CCR-007](../../planning/ccr/CCR-007-docs-alignment-with-current-implementation.md) 修订，修订点见文末「修订记录」）
- **适用阶段**：Wave 2 ~ Wave 11（多知识库管理、`.docx`/`.md`/`.pdf`/`.xlsx`/`.xls`/`.csv`/`.txt` 解析分块、LanceDB + BM25 混合检索、预览与检索测试页）
- **权威依据**：[01-SSOT-Meeting-Copilot-v1.0.md](../00-ssot/01-SSOT-Meeting-Copilot-v1.0.md)、[01-PRD-Meeting-Copilot-v1.0.md §5.6](../01-prd/01-PRD-Meeting-Copilot-v1.0.md)、[15-Wave11-多格式文档导入与大表分块增量裁决-v1.0.md](../01-prd/15-Wave11-多格式文档导入与大表分块增量裁决-v1.0.md)、[01-Local-Core-Contract-v0.1.md](01-Local-Core-Contract-v0.1.md)

---

## 1. 鉴权与通用约定

- 本契约下所有 REST 接口均受 `X-MC-Token` 鉴权保护（缺失/错误返回 `401 UNAUTHORIZED`）；
- 错误响应体沿用 Contract 01 §2.2 标准格式 `{"error": {"code": "...", "message": "...", "details": {}}}`；
- 文件上传单文件大小上限 **`50 MB`**，支持 **`.docx`、`.md`、`.pdf`、`.xlsx`、`.xls`、`.csv`、`.txt`**（大小写不敏感）；禁止信任客户端任意磁盘绝对路径，上传必须走 `multipart/form-data`，原始文件落盘至 `MC_DATA_DIR/kb_files/<kb_id>/<doc_id><ext>`。

### 1.1 标准错误码与诊断 `details`
| Code | HTTP Status | 含义 |
|---|---|---|
| `KB_NOT_FOUND` | 404 | 知识库不存在 |
| `DOC_NOT_FOUND` | 404 | 文档不存在 |
| `CHUNK_NOT_FOUND` | 404 | 片段不存在 |
| `UNSUPPORTED_FILE_TYPE` | 400 | 不支持的文件格式（支持 `.docx`/`.md`/`.pdf`/`.xlsx`/`.xls`/`.csv`/`.txt`）；上传 `.doc` 时返回 `details.legacy_doc_hint=true` |
| `FILE_TOO_LARGE` | 413 | 超过 50MB 单文件上限 |
| `DOC_CONFLICT` | 409 | 同知识库内已存在同名文件且未指定冲突处理策略（`conflict_policy=ask`） |
| `DOC_PARSE_FAILED` | 422 | 文档损坏、无有效文本、加密/纯扫描 PDF（`details.reason` 为 `pdf_encrypted` / `pdf_image_only`）或表格超过 10,000 非空行上限（`details.reason="table_too_many_rows"`, `details.max_rows=10000`） |
| `KB_REINDEX_REQUIRED` | 409 | 当前 Embedding 模型/维度与知识库既有向量维度不一致，须先重建索引 |

---

## 2. 解析、分块与检索业务规则（必须严格实现）

1. **多格式文档解析（`docx` / `md` / `pdf` / `xlsx` / `xls` / `csv` / `txt`）**：
   - `.docx` 转为规范 Markdown：保留 `#` 标题层级、有序/无序列表、**表格转为标准 Markdown 表格**；忽略图片；
   - `.pdf`（仅电子文字版，不做图片 OCR）：逐页提取正文与表格转 GFM Markdown 表格；存在 PDF 书签则组合章节与页码，无书签则生成 `# 第 N 页` 作为章节路径；加密或全篇无文本分别以 `422 DOC_PARSE_FAILED`（`pdf_encrypted` / `pdf_image_only`）拒绝；
   - `.xlsx` / `.xls`：读取公式缓存计算结果值、跳过空白 Sheet 与全空行列、展开合并单元格填充、每个非空 Sheet 以 `# <Sheet名称>` 输出标准 GFM Markdown 表格；
   - `.csv` / `.txt`：按 `utf-8-sig` → `utf-8` → `gb18030` 顺序解码；`.csv` 自动识别分隔符转 GFM 表格，`.txt` 规范化换行与空行；
   - **电子表格行数保护**：单份 `.xlsx`/`.xls`/`.csv` 非空数据行合计上限 **`10,000`** 行，超出返回 `422 DOC_PARSE_FAILED`（`reason="table_too_many_rows"`）；
   - 元信息提取：原文件名、自动识别版本号（从文件名或前 500 字正文中匹配 `V\d+(\.\d+)*` / `v\d+(\.\d+)*`，如 `V2.3`，未命中则为空字符串）、导入与修改时间。
2. **语义分块（Chunking）**：
   - 按 Markdown 标题层级切分；
   - 普通散文段落目标块长 **`300 ~ 800` 字符**，同一节超长切分时相邻块保留 **`50` 字符重叠**；
   - **表格完整性与表头复写铁律（`MAX_TABLE_CHUNK_CHARS = 1200`）**：
     - 单个 Markdown 表格总长 **`≤ 1,200` 字符** 时整体保留在同一个块内，严禁从表格中间切断；
     - 单个 Markdown 表格总长 **`> 1,200` 字符** 时，按**完整数据行边界**拆分为多个连续表格子块（每子块目标 `≤ 1,200` 字符），且**每一个拆分子块顶部必须自动重复携带原表的表头行与分隔行**（`| ... |\n| --- |`）；若单行本身连同表头已超 `1,200` 字符，该行连同表头独占一块（极端超长单行做保列数安全截断，单行上限 `MAX_SINGLE_TABLE_ROW_CHARS = 6000` 字符，严禁破坏管道符列结构）；
      - **超长表头与超宽表例外（[21 号裁决](../01-prd/21-Wave19-超长表头分块增量裁决-v1.0.md)）**：当「表头行 + 分隔行」长度超过单行上限的一半（`MAX_SINGLE_TABLE_ROW_CHARS // 2 = 3000` 字符）时，首个数据子块携带完整表头（无法与首个数据行同块时保列数截断），其余数据子块复写列名摘要表头（预算 `MAX_SINGLE_TABLE_ROW_CHARS // 4 = 1500` 字符、被截断的列名至少保留约 12 字符、列数与管道符不变），不产生纯表头分块；仅有表头 + 分隔行的表整表保留为一块（超 `6000` 字符时保列数截断，分组后逐组再封顶）；当列数使任何行都无法在单行上限内保留列结构（默认列数 > 99）时，先按列分组（每组 ≤ 99 列、每组重复首列作为行标识、列数不一致的行按空单元格补齐）再整行切分；无法分组但分隔行超长时把分隔行归一化为最短 `| --- |`；极端内部参数下最后兜底按字符硬裁到单行上限；保证每个分块 ≤ `MAX_SINGLE_TABLE_ROW_CHARS` 且数据行不丢；表头未超限且整行切分不超限时行为不变；
   - 每块必带 `heading_path`（如 `积分体系 V2 › 3. 规则 › 3.2 过期策略`、`接口字典.xlsx` 中的 `错误码清单` 或 `第 3 页`）、`chunk_index`、`char_count`。
3. **Embedding 与 LanceDB 索引**：
   - `EmbeddingProvider` 扩展 `embed_texts(texts: list[str]) -> EmbeddingBatchResult(vectors, dim, provider, model, is_mock)`；
   - **Mock Embedding（Anti-Fake）**：当 `embedding.provider == "mock"` 时，使用确定性中英文 n-gram 哈希投影生成固定 `64` 维归一化向量，`is_mock` 必为 `true`；
   - **模型/维度切换保护**：每个知识库记录 `embedding_provider`、`embedding_model`、`embedding_dim`。当用户在设置中切换了不同的 Embedding 模型或维度后，对应知识库自动标记 `needs_reindex: true`（在 `GET /api/v1/kbs` 返回），检索时若维度不匹配返回 `409 KB_REINDEX_REQUIRED`，由用户点击「重建索引」显式刷新。
4. **混合检索（Vector + BM25 RRF 融合）**：
   - 仅检索 `kb.enabled == true`（或显式传入 `kb_ids`）且 `doc.enabled == true`、`doc.status == "ready"` 的文档片段；
   - **查询扩写预留**：请求支持可选 `meeting_topic` 与 `terms: list[str]`，将主题与命中术语拼入检索查询词；
   - **融合算法**：向量相似度检索 Top-`(K*3)` + `rank_bm25`（基于 `jieba` 中文分词 + 英文小写词元）检索 Top-`(K*3)`，使用倒数排名融合（RRF，`k=60`）排序输出 Top-`K`（默认 `K=5`，范围 `1..20`）；
   - 每条命中结果必须返回 `chunk_id`、`doc_id`、`kb_id`、`doc_name`、`version`、`heading_path`、`content`、`score`、`vector_score`、`bm25_score`，且顶层返回 `is_mock` 标记。
   - **有效命中过滤仅作用于解释 / 追问链路**（见 Contract 04 §1.2 与 [CCR-016](../../planning/ccr/CCR-016-effective-hit-definition.md) / [CCR-017](../../planning/ccr/CCR-017-lexical-hit-ratio.md)）；`POST /api/v1/kb/search` 返回全部命中与得分；
   - **版本感知加权（Wave 17，`OD-038`）**：RRF 融合后对同族（文件名去版本后缀归一）多版本文档做版本加权——查询显式提到的版本优先，否则同族内最高版本优先，低版本降权但不剔除；加权后的得分覆盖 `score`（`score = RRF 融合得分 × 版本权重`），字段集合不变。

---

## 3. SQLite 与 LanceDB 存储模型

### 3.1 SQLite 表（`backend/app/storage/` 唯一管理）
- `knowledge_bases`：`id`, `name`, `description`, `enabled` (bool), `embedding_provider`, `embedding_model`, `embedding_dim`, `created_at`, `updated_at`（系统首次启动自动确保存在默认知识库 `default` / 名称「默认知识库」）
- `kb_documents`：`id`, `kb_id`, `filename`, `version`, `file_ext`, `file_size`, `file_path`, `content_md`, `status` (`processing|ready|failed`), `error_message`, `chunk_count`, `enabled` (bool), `created_at`, `updated_at`
- `kb_chunks`：`id`, `kb_id`, `doc_id`, `chunk_index`, `heading_path`, `content`, `char_count`, `created_at`

### 3.2 LanceDB 表（存放于 `MC_DATA_DIR/lancedb/`）
- 按知识库或维度隔离表（推荐 `kb_vectors_<kb_id>`），字段：`chunk_id`, `kb_id`, `doc_id`, `vector` (`FixedSizeList<float32>`), `heading_path`, `content`。
- 文档删除、覆盖或重建索引时必须同步清理旧向量，确保 SQLite 与 LanceDB 一致。

---

## 4. REST 接口清单

### 4.1 知识库管理（多知识库）
- `GET /api/v1/kbs`
  - Response `200`:
  ```json
  {
    "items": [
      {
        "id": "default",
        "name": "默认知识库",
        "description": "",
        "enabled": true,
        "doc_count": 3,
        "chunk_count": 42,
        "embedding_provider": "mock",
        "embedding_model": "mock-embed",
        "embedding_dim": 64,
        "needs_reindex": false,
        "created_at": "2026-11-20T10:00:00Z",
        "updated_at": "2026-11-20T10:05:00Z"
      }
    ],
    "active_embedding": {
      "provider": "mock",
      "model": "mock-embed",
      "is_mock": true
    }
  }
  ```
- `POST /api/v1/kbs` — Request: `{ "name": "积分项目", "description": "" }` → Response `201`（返回新建 KB 摘要）
- `PATCH /api/v1/kbs/{kb_id}` — Request: `{ "name"?: "...", "description"?: "...", "enabled"?: true }` → Response `200`
- `DELETE /api/v1/kbs/{kb_id}` — 删除知识库及下属文档、磁盘文件与向量表（`default` 不可删除，其余可删；实现仅保护 `default`，不额外保护「最后一个剩余知识库」） → Response `200` `{ "deleted": true, "kb_id": "..." }`
- `POST /api/v1/kbs/{kb_id}/reindex` — 使用当前设置中的 Embedding 模型重新向量化该库下所有已解析文档 → Response `200` `{ "kb_id": "...", "reindexed_docs": 3, "reindexed_chunks": 42, "embedding_dim": 64, "is_mock": true }`

### 4.2 文档导入与管理
- `GET /api/v1/kbs/{kb_id}/documents` — 返回该知识库文档列表（含 `id, kb_id, filename, version, file_ext, file_size, status, error_message, chunk_count, enabled, created_at, updated_at`）
- `POST /api/v1/kbs/{kb_id}/documents/upload`（`multipart/form-data`）
  - 表单字段：
    - `file`：上传文件（`.docx` / `.md` / `.pdf` / `.xlsx` / `.xls` / `.csv` / `.txt`，≤ 50MB）
    - `conflict_policy`：`ask`（默认，同名返回 `409 DOC_CONFLICT` 并在 `details.existing_doc_id` 给出旧文档 ID）| `overwrite`（覆盖旧文档并重建其分块和向量）| `keep_new_version`（作为新文档保留，自动追加版本或时间戳区分）
  - Response `201`（返回文档对象，含 `status`, `chunk_count`, `version`, `is_mock`）
  - 注：上传为同步解析入库（协程内完成，单文件测试确定性强）；截至 v1.9.0 未实现 WS 进度事件（`kb.document.status` 不存在）。
- `GET /api/v1/documents/{doc_id}` — 文档预览接口，返回 `{ "document": {...}, "content_md": "...", "chunks": [{ "id", "chunk_index", "heading_path", "content", "char_count" }] }`（同时满足前端预览与 M4 点击出处高亮对应片段）
- `PATCH /api/v1/documents/{doc_id}` — Request: `{ "enabled"?: true, "version"?: "V2.3" }` → Response `200`
- `POST /api/v1/documents/{doc_id}/reparse` — 基于本地保存的原始文件重新解析、分块并向量化 → Response `200`
- `DELETE /api/v1/documents/{doc_id}` — 删除文档记录、分块、向量及本地原始文件 → Response `200` `{ "deleted": true, "doc_id": "..." }`

### 4.3 混合检索（检索测试页 & 后续 M4 RAG 共享入口）
- `POST /api/v1/kb/search`
  - Request:
  ```json
  {
    "query": "积分过期是自然年清零还是滚动12个月",
    "kb_ids": ["default"],
    "top_k": 5,
    "meeting_topic": "会员积分 V3 评审",
    "terms": ["滚动12个月", "自然年清零"]
  }
  ```
  （`kb_ids` 省略或为空数组时，自动检索所有 `enabled == true` 的知识库）
  - Response `200`:
  ```json
  {
    "query": "积分过期是自然年清零还是滚动12个月",
    "effective_query": "积分过期是自然年清零还是滚动12个月 会员积分 V3 评审 滚动12个月 自然年清零",
    "latency_ms": 18,
    "is_mock": true,
    "embedding_provider": "mock",
    "embedding_model": "mock-embed",
    "hits": [
      {
        "chunk_id": "chk_xxx",
        "doc_id": "doc_xxx",
        "kb_id": "default",
        "doc_name": "积分体系PRD-V2.docx",
        "version": "V2",
        "heading_path": "积分体系 V2 › 3. 规则 › 3.2 过期策略",
        "content": "...",
        "score": 0.0325,
        "vector_score": 0.88,
        "bm25_score": 6.42
      }
    ]
  }
  ```

---

## 5. 修订记录

| 日期 | 修订 | 依据 |
|---|---|---|
| 2026-12-11 | 删除知识库条款去除草案问号并与实现对齐（仅保护 `default`）；超长单行补充 `MAX_SINGLE_TABLE_ROW_CHARS = 6000` 上限；上传进度说明改为「未实现 `kb.document.status`」 | [CCR-007](../../planning/ccr/CCR-007-docs-alignment-with-current-implementation.md)（人工 CTO 2026-12-11 批准） |
| 2026-12-12 | §2.4 补充「有效命中过滤仅作用于解释 / 追问链路」与「版本感知加权（`OD-038`）」 | [CCR-016](../../planning/ccr/CCR-016-effective-hit-definition.md) / `OD-038`（人工 CTO 2026-12-12 批准） |
| 2026-12-15 | §2.2 表格分块补充「超长表头与超宽表例外」（首块完整表头 + 摘要表头、宽表按 ≤ 99 列分组且每组重复首列、分隔行归一化、极端参数硬裁兜底） | [21 号增量裁决](../01-prd/21-Wave19-超长表头分块增量裁决-v1.0.md)（人工 CTO 2026-12-15 批准） |
