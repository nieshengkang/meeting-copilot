# 03-database — 数据库设计与迁移

> 本目录是 Schema 的权威来源（权威链：SSOT > PRD 与裁决 > 技术基线 > **本目录** > API 契约 > 测试 > 工程规范）。
> 事实来源：`backend/app/storage/database.py`（唯一管理 SQLite）、`backend/app/storage/vector_store.py`（LanceDB）。文档与代码冲突时以代码为准，并提交 CCR 修订本文件。

- **当前版本**：`SCHEMA_VERSION = 7`（Wave 18 / CCR-018；上一版 v6 = Wave 10 / v1.4.0，CCR-003）
- **SQLite 路径**：`MC_DATA_DIR/meeting_copilot.db`；`PRAGMA journal_mode=WAL`、`PRAGMA foreign_keys=ON`
- **访问方式**：`Database.connection()` 每次打开独立连接（`timeout=10s`、`row_factory=sqlite3.Row`），成功提交、异常回滚、最终关闭；进程内 `RLock` 串行化；全部使用显式参数化 SQL
- **时间格式**：`created_at` / `updated_at` 为 UTC ISO-8601（`YYYY-MM-DDTHH:MM:SSZ`，`utc_now_iso()`）；`*_at_ms` 为 epoch 毫秒
- **架构约束**：`backend/app/api/*` 禁止直接导入 `sqlite3`（`tools/check-architecture.py` 的 `NO_API_DIRECT_SQLITE` 强制）

---

## 1. 表清单（1 张迁移表 + 14 张业务表）

| 表 | 用途 | 归属域 | 契约 |
|---|---|---|---|
| `schema_migrations` | Schema 版本登记 | 基础设施 | — |
| `app_settings` | 非敏感设置 KV（唯一键 `app_settings_v1`） | core / settings | Contract 01 §3.2~3.3 |
| `knowledge_bases` | 知识库 | kb | Contract 02 §3.1 |
| `kb_documents` | 知识库文档 | kb | Contract 02 §3.1 |
| `kb_chunks` | 文档分块 | kb | Contract 02 §3.1 |
| `meetings` | 会议 | realtime | Contract 03 §3 |
| `speakers` | 说话人（含声纹向量） | realtime | Contract 03 §3 |
| `utterances` | 转写句（`transcript.final`） | realtime | Contract 03 §3 |
| `utterance_voiceprints` | 逐句声纹向量（Schema v7，仅向量不含音频） | realtime | Contract 03 §3 |
| `segments` | 语义段 | explain | Contract 04 §2 |
| `explanations` | 四块解释与出处 | explain | Contract 04 §2 |
| `meeting_qas` | 会中追问 | explain | Contract 04 §2 |
| `summaries` | 会后纪要 | v1enh | Contract 05 §2 |
| `kb_terms` | 知识库术语表 | v1enh | Contract 05 §2 |
| `usage_records` | 本地用量与费用估算 | v1enh | Contract 05 §2 |

## 2. 表结构基线

### 2.1 `schema_migrations`
`version INTEGER PRIMARY KEY` · `applied_at_ms INTEGER NOT NULL`

### 2.2 `app_settings`
`key TEXT PRIMARY KEY` · `value_json TEXT NOT NULL` · `updated_at_ms INTEGER NOT NULL`

> 仅存非敏感配置；`SettingsRepository` 拒绝持久化 `api_key` / `secret_id` / `secret_key` / `embedding_api_key` / `llm_keys` / `password` / `proxy_password` / `auth_token` / `token`，并剥离 `has_*` 瞬时字段。

### 2.3 `knowledge_bases`
`id TEXT PK` · `name TEXT NOT NULL` · `description TEXT NOT NULL DEFAULT ''` · `enabled INTEGER NOT NULL DEFAULT 1` · `embedding_provider TEXT NOT NULL DEFAULT 'mock'` · `embedding_model TEXT NOT NULL DEFAULT 'mock-embed'` · `embedding_dim INTEGER NOT NULL DEFAULT 64` · `created_at` · `updated_at`

### 2.4 `kb_documents`
`id TEXT PK` · `kb_id TEXT NOT NULL → knowledge_bases(id) ON DELETE CASCADE` · `filename` · `version TEXT NOT NULL DEFAULT ''` · `file_ext` · `file_size INTEGER NOT NULL DEFAULT 0` · `file_path` · `content_md TEXT NOT NULL DEFAULT ''` · `status TEXT NOT NULL DEFAULT 'processing'`（`processing|ready|failed`） · `error_message TEXT NOT NULL DEFAULT ''` · `chunk_count INTEGER NOT NULL DEFAULT 0` · `enabled INTEGER NOT NULL DEFAULT 1` · `created_at` · `updated_at`

索引：`idx_kb_documents_kb_filename(kb_id, filename)` · `idx_kb_documents_kb_enabled_status(kb_id, enabled, status)`

### 2.5 `kb_chunks`
`id TEXT PK` · `kb_id → knowledge_bases(id) CASCADE` · `doc_id → kb_documents(id) CASCADE` · `chunk_index INTEGER NOT NULL` · `heading_path TEXT NOT NULL DEFAULT ''` · `content TEXT NOT NULL` · `char_count INTEGER NOT NULL DEFAULT 0` · `created_at`

索引：`idx_kb_chunks_doc_idx(doc_id, chunk_index)` · `idx_kb_chunks_kb(kb_id)`

### 2.6 `meetings`
`id TEXT PK` · `title TEXT NOT NULL DEFAULT ''` · `kb_ids_json TEXT NOT NULL DEFAULT '[]'` · `status TEXT NOT NULL DEFAULT 'active'`（`active|paused|ended`） · `source_mode TEXT NOT NULL DEFAULT 'mock'`（`live|replay|mock`） · `started_at` · `ended_at TEXT`（可空） · `duration_s INTEGER NOT NULL DEFAULT 0` · `created_at`

索引：`idx_meetings_created_at(created_at DESC)` · `idx_meetings_status(status)`

### 2.7 `speakers`
`id TEXT PK` · `name` · `role`（`self|other`） · `color` · `meeting_id TEXT DEFAULT NULL` · `is_persistent INTEGER NOT NULL DEFAULT 0` · `embedding_blob BLOB DEFAULT NULL` · `sample_duration_ms INTEGER NOT NULL DEFAULT 0` · `created_at` · `updated_at`

索引：`idx_speakers_meeting_persistent(meeting_id, is_persistent)`

### 2.8 `utterances`
`id TEXT PK` · `meeting_id → meetings(id) CASCADE` · `speaker_id → speakers(id)`（无级联） · `channel`（`loopback|mic`） · `text` · `start_ms INTEGER NOT NULL DEFAULT 0` · `end_ms INTEGER NOT NULL DEFAULT 0` · `speaker_confidence REAL NOT NULL DEFAULT 1.0` · `created_at`

索引：`idx_utterances_meeting_start(meeting_id, start_ms ASC, created_at ASC)`

### 2.9 `segments`
`id TEXT PK` · `meeting_id → meetings(id) CASCADE` · `seq_num INTEGER NOT NULL` · `speaker_id` · `speaker_name` · `speaker_color` · `start_ms` · `end_ms` · `raw_text` · `utterance_ids_json TEXT NOT NULL DEFAULT '[]'` · `is_merged INTEGER NOT NULL DEFAULT 0` · `status TEXT NOT NULL DEFAULT 'pending'`（`pending|streaming|done|failed`） · `created_at`

索引：`idx_segments_meeting_seq(meeting_id, seq_num ASC, created_at ASC)`

### 2.10 `explanations`
`segment_id TEXT PK → segments(id) CASCADE` · `meeting_id → meetings(id) CASCADE` · `verbosity TEXT NOT NULL DEFAULT 'standard'`（`concise|standard|detailed`） · `talk_md` · `logic_md` · `relation_md` · `questions_md` · `content_md`（均 `TEXT NOT NULL DEFAULT ''`） · `citations_json TEXT NOT NULL DEFAULT '[]'` · `model TEXT NOT NULL DEFAULT ''` · `provider TEXT NOT NULL DEFAULT 'mock'` · `is_mock INTEGER NOT NULL DEFAULT 1` · `used_fallback INTEGER NOT NULL DEFAULT 0` · `latency_ms INTEGER NOT NULL DEFAULT 0` · `feedback INTEGER NOT NULL DEFAULT 0`（`-1|0|1`） · `error_message TEXT`（可空） · `updated_at`

索引：`idx_explanations_meeting(meeting_id)`

### 2.11 `meeting_qas`
`id TEXT PK` · `meeting_id → meetings(id) CASCADE` · `segment_id TEXT`（可空） · `selected_text TEXT`（可空） · `question TEXT NOT NULL` · `answer_md TEXT NOT NULL DEFAULT ''` · `citations_json TEXT NOT NULL DEFAULT '[]'` · `model` · `provider` · `is_mock INTEGER NOT NULL DEFAULT 1` · `status TEXT NOT NULL DEFAULT 'streaming'`（`streaming|done|failed`） · `error_message TEXT` · `created_at`

索引：`idx_meeting_qas_meeting_created(meeting_id, created_at ASC)`

### 2.12 `summaries`
`meeting_id TEXT PK → meetings(id) CASCADE` · `content_md TEXT NOT NULL DEFAULT ''` · `model` · `provider` · `is_mock INTEGER NOT NULL DEFAULT 1` · `used_map_reduce INTEGER NOT NULL DEFAULT 0` · `created_at` · `updated_at`

### 2.13 `kb_terms`
`id TEXT PK` · `kb_id → knowledge_bases(id) CASCADE` · `term TEXT NOT NULL` · `definition TEXT NOT NULL DEFAULT ''` · `source_chunk_id TEXT` · `source_doc_id TEXT` · `source_doc_name TEXT NOT NULL DEFAULT ''` · `source_heading_path TEXT NOT NULL DEFAULT ''` · `created_at` · `updated_at`

索引：`UNIQUE idx_kb_terms_kb_lower_term(kb_id, lower(term))` · `idx_kb_terms_kb(kb_id)`

### 2.14 `usage_records`
`id TEXT PK` · `meeting_id TEXT`（可空，`→ meetings(id) ON DELETE CASCADE`） · `kind TEXT NOT NULL`（`asr|llm|embedding`） · `provider TEXT NOT NULL DEFAULT 'mock'` · `model TEXT NOT NULL DEFAULT ''` · `is_mock INTEGER NOT NULL DEFAULT 1` · `audio_ms INTEGER NOT NULL DEFAULT 0` · `input_tokens INTEGER NOT NULL DEFAULT 0` · `output_tokens INTEGER NOT NULL DEFAULT 0` · `estimated_cost_cny REAL NOT NULL DEFAULT 0.0` · `created_at TEXT NOT NULL`

索引：`idx_usage_records_meeting(meeting_id)` · `idx_usage_records_kind(kind)` · `idx_usage_records_created_at(created_at)`

### 2.15 `utterance_voiceprints`（Schema v7 / CCR-018）
`utterance_id TEXT PK → utterances(id) ON DELETE CASCADE` · `meeting_id TEXT NOT NULL → meetings(id) ON DELETE CASCADE` · `speaker_id TEXT`（可空，写入时为该句当时的说话人；单句改归属与重聚类应用时同步，不设外键） · `embedding_blob BLOB NOT NULL`（L2 归一化 192 维 `float32` 小端向量，768 bytes，**不含任何音频**） · `duration_ms INTEGER NOT NULL DEFAULT 0`（该句时长） · `created_at_ms INTEGER NOT NULL`

索引：`idx_utterance_voiceprints_meeting(meeting_id)`

- 写入条件：仅当 `loopback` 真实音频（非 `mic`、非 Mock、非回放）的一句在在线聚类中算出了有效 192 维向量时，随 `create_utterance` 之后落 1 条；每句最多 1 条（`utterance_id` 主键，重复写入为覆盖）。
- 用途：会议结束（或暂停）后的全局重聚类建议，见 Contract 03 §4.2.1。

## 3. 实体关系

```text
knowledge_bases 1─* kb_documents 1─* kb_chunks
knowledge_bases 1─* kb_terms

meetings 1─* utterances *─1 speakers
utterances 1─1 utterance_voiceprints
meetings 1─* utterance_voiceprints
meetings 1─* segments 1─1 explanations
meetings 1─* meeting_qas
meetings 1─1 summaries
meetings 1─* usage_records
```

- `utterances.speaker_id` 通过外键指向 `speakers`（无级联，删除说话人前需先处理转写）；`segments.speaker_id` 为逻辑引用（无外键），并冗余 `speaker_name` / `speaker_color` 以保证改名后历史卡片可回看。
- `utterance_voiceprints.utterance_id` / `meeting_id` 均为 `ON DELETE CASCADE`；`speaker_id` 为逻辑引用（无外键），随 `utterances.speaker_id` 同步。
- 删除会议级联清除 `utterances` / `utterance_voiceprints` / `segments` / `explanations` / `meeting_qas` / `summaries` / `usage_records`；删除知识库级联清除 `kb_documents` / `kb_chunks` / `kb_terms` 并清理磁盘文件与 LanceDB 表。

## 4. 初始化与迁移约定

1. `Database.initialize()`：创建数据目录 → `WAL` + `foreign_keys=ON` → 全部 `CREATE TABLE IF NOT EXISTS` / `CREATE INDEX IF NOT EXISTS` → v6 幂等补丁 → v7 幂等建表 → 写入默认行 → `schema_migrations` 以 `INSERT OR IGNORE` 登记 `1..7`。
2. **默认行**：`knowledge_bases('default', '默认知识库', enabled=1, mock/mock-embed/64)`；`speakers('spk_self','我','self','#059669')` 与 `speakers('spk_other','他人','other','#2563eb')`。
3. **只增不改**：新增能力只允许加表、加列、加索引；不删列、不改类型、不删历史数据。共享表结构或字段变更必须先走 CCR，说明兼容性与回滚策略。
4. **跨版本兼容**：新增列通过 `PRAGMA table_info(...)` 幂等检查后 `ALTER TABLE ADD COLUMN`，旧库直接升级不丢数据。

### 4.1 Schema v6（Wave 10 / v1.4.0，CCR-003）

`SCHEMA_VERSION = 6`。初始化时通过 `PRAGMA table_info(...)` 幂等检查并执行 `ALTER TABLE`，兼容 v5 及更早历史数据库，不删除任何会议/转写记录。

#### `speakers` 增量列

| 列 | 类型 | 默认 | 说明 |
|---|---|---|---|
| `meeting_id` | TEXT | NULL | 自动新建的临时远端角色绑定当场会议；改名持久化后清空 |
| `is_persistent` | INTEGER | 0 | `1` 表示跨会议持久声纹角色 |
| `embedding_blob` | BLOB | NULL | L2 归一化 192 维 `float32` 小端向量（768 bytes） |
| `sample_duration_ms` | INTEGER | 0 | 累计参与声纹均值更新的有效语音毫秒数 |

#### `utterances` 增量列

| 列 | 类型 | 默认 | 说明 |
|---|---|---|---|
| `speaker_confidence` | REAL | 1.0 | 声纹/启发式归属置信度 `[0,1]`；`mic` 恒为 `1.0` |

### 4.2 Schema v7（Wave 18，CCR-018）

`SCHEMA_VERSION = 7`。在 v6 幂等补丁之后执行 `_apply_schema_v7()`：仅新增 1 张表与 1 个索引（`CREATE TABLE IF NOT EXISTS` / `CREATE INDEX IF NOT EXISTS`），不改任何既有表结构，v6 及更早历史库直接升级不丢数据；重复初始化完全幂等。

#### 新增表 `utterance_voiceprints`

| 列 | 类型 | 默认 | 说明 |
|---|---|---|---|
| `utterance_id` | TEXT PK | — | `→ utterances(id) ON DELETE CASCADE`，一句最多一条 |
| `meeting_id` | TEXT NOT NULL | — | `→ meetings(id) ON DELETE CASCADE` |
| `speaker_id` | TEXT | NULL | 写入时该句的说话人（逻辑引用，无外键） |
| `embedding_blob` | BLOB NOT NULL | — | L2 归一化 192 维 `float32` 小端向量（768 bytes，不含音频） |
| `duration_ms` | INTEGER | 0 | 该句时长（`end_ms - start_ms`） |
| `created_at_ms` | INTEGER NOT NULL | — | epoch 毫秒 |

索引：`idx_utterance_voiceprints_meeting(meeting_id)`。

回滚：停用重聚类入口即可；表可保留（无业务依赖），如需回退 Schema 须另走 CCR。

## 5. LanceDB 向量存储

- **路径**：`MC_DATA_DIR/lancedb/`；每个知识库一张表 `kb_vectors_<kb_id>`（`kb_id` 必须匹配 `^[A-Za-z0-9_-]+$`，`-` 替换为 `_`）。
- **字段**：`chunk_id`、`kb_id`、`doc_id`、`vector`（`FixedSizeList<float32, dim>`）、`heading_path`、`content`。
- **写入**：`upsert_document_vectors()` 先按 `doc_id` 删除再追加；维度不一致且表内仍有其他文档时抛错，由上层转 `409 KB_REINDEX_REQUIRED`；`replace_kb_vectors()` 用于重建索引，`drop_kb_table()` 用于删除知识库。
- **检索**：cosine 相似度，`vector_score = clamp(1 - distance, 0, 1)`，支持 `allowed_doc_ids` 预过滤（仅检索 `doc.enabled` 且 `status='ready'` 的文档）。

## 6. 隐私与清理

- 原始 `.wav` / `.pcm` 永不落盘；声纹切片仅存在于 `RealtimeService` 的 45 秒有界内存环形缓冲。
- `utterance_voiceprints` 只保存 192 维向量（768 bytes / 句），**不保存任何原始音频**；向量仅存本机 SQLite，不进入诊断包、不外发。
- `DELETE /api/v1/speakers/{id}/voiceprint` 与 `DELETE /api/v1/speakers/voiceprints` 会将 `embedding_blob` 置空、`is_persistent=0`、`sample_duration_ms=0`，并同步删除 `utterance_voiceprints` 中该说话人 / 全部的逐句向量（响应附 `utterance_voiceprint_count`），历史转写标签保留。
- `rename_speaker` 对持有 `embedding_blob` 的角色自动升级为跨会议持久角色。
- 密钥永不进入 SQLite（见 §2.2）；设置导出包不含代理密码与本机音频设备 ID。
