# 03-database — 数据库设计与迁移

> 本目录是 Schema 的权威来源（权威链：SSOT > PRD 与裁决 > 技术基线 > **本目录** > API 契约 > 测试 > 工程规范）。
> 事实来源：`backend/app/storage/database.py`（唯一管理 SQLite）、`backend/app/storage/vector_store.py`（LanceDB）。文档与代码冲突时以代码为准，并提交 CCR 修订本文件。

- **现行实现版本**：`SCHEMA_VERSION = 7`（Wave 18 / `v1.13.3` / CCR-018；上一版 v6 = Wave 10 / `v1.4.0`，CCR-003）
- **目标契约版本（待终审）**：`SCHEMA_VERSION = 8`（Wave 22 / [CCR-024](../../planning/ccr/CCR-024-structured-action-items-and-summary-templates-draft.md)，2026-12-25 **技术契约已按复审整改待终审 · 尚未实施 · 未授权开工**，见 §4.3）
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

> **Wave 22 目标新增表（Schema v8 / CCR-024，`技术契约已按复审整改待终审 · 尚未实施`）**：`action_items`（结构化行动项）、`action_item_requests`（幂等请求摘要与状态）、`action_item_suppressions`（防删后复活最小删除标记），以及 `summaries.template_id`、`summaries.revision`、`meetings.action_revision` 三列，详见 §4.3。现行 `v1.13.3` 数据库仍为 1 张迁移表 + 14 张业务表。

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
- **Wave 22 目标 Schema v8 关系与级联（未实施）**：`meetings 1─* action_items`、`meetings 1─* action_item_requests`、`meetings 1─* action_item_suppressions`、`speakers 1─* action_items`（`ON DELETE SET NULL` + 触发器清失效关联）、`utterances 1─* action_items`（`ON DELETE SET NULL` + 触发器先清快照再让 FK 生效）。删除会议时在删 `utterances` 前**显式删除**本会 `action_items`、`action_item_requests` 与 `action_item_suppressions`（与 `usage_records` 等子表同事务，会议 FK `CASCADE` 兜底），同时清理本会在途提取状态，迟到结果不得重建任何记录；不影响其他会议与全局持久化说话人。

## 4. 初始化与迁移约定

1. `Database.initialize()`：创建数据目录 → `WAL` + `foreign_keys=ON` → 全部 `CREATE TABLE IF NOT EXISTS` / `CREATE INDEX IF NOT EXISTS` → v6 幂等补丁 → v7 幂等建表 → 写入默认行 → `schema_migrations` 以 `INSERT OR IGNORE` 登记 `1..7`。
2. **默认行**：`knowledge_bases('default', '默认知识库', enabled=1, mock/mock-embed/64)`；`speakers('spk_self','我','self','#059669')` 与 `speakers('spk_other','他人','other','#2563eb')`。
3. **只增不改（含 Wave 22 有限例外）**：新增能力原则上只允许加表、加列、加索引；不删列、不改类型、不删历史数据。共享表结构或字段变更必须先走 CCR，说明兼容性与回滚策略。
   - **Wave 22 有限例外（G1-02，CCR-024，2026-12-25 人工 CTO 批准）**：仅限 §4.3 所列「行动项同会归属 / 引文有效性 / 集合版本一致性保护」所需的 **10 个专用触发器**（`ai_guard_insert`、`ai_guard_update`、`ai_source_remove`、`ai_source_identity`、`ai_source_edit`、`ai_speaker_change`、`ai_revision_insert`、`ai_revision_update`、`ai_revision_delete`、`ai_meeting_state`）允许随 Schema v8 创建。**明文禁止泛化扩大其他数据库变更权限或延伸至其他业务域**；后续任何新触发器均须独立 CCR 并获人工 CTO 批准。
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

### 4.3 Schema v8（Wave 22 目标契约，CCR-024，`技术契约已按复审整改待终审 · 未实施`）

> **状态声明**：本节为 2026-12-25 按人工 CTO 批复完成独立复审整改的目标契约（G1-01 / G1-02 / G1-10），**现行 `backend/app/storage/database.py` 仍为 `SCHEMA_VERSION = 7`，尚未实施迁移、未授权开工。**

#### 4.3.1 迁移事务与幂等顺序

1. **升级前备份**：按 [上线部署 Runbook §7](../09-deployment/01-上线部署Runbook-v1.0.md#7-升级与回滚) 停写、识别外部 MCP 读者，通过 SQLite 在线备份 API 或 WAL checkpoint 后取得一致性副本并校验 `integrity_check=ok` 与 `foreign_key_check` 0 行，失败阻断迁移。
2. **事务边界整改（`REV-H-01`）**：针对现行 `backend/app/storage/database.py:453-516` 默认 `isolation_level=""` 会在默认行 `INSERT OR IGNORE` 隐式开启 `DEFERRED` 事务的问题，强制 `Database.initialize()` 改用 `isolation_level=None` 打开初始化连接。
3. **唯一 `BEGIN IMMEDIATE` 与执行顺序**：先执行并核验 `PRAGMA journal_mode=WAL` 与 `PRAGMA foreign_keys=ON`，随后立即执行唯一一次 `BEGIN IMMEDIATE`，严格按「基线建表 → v6/v7 补丁 → `_apply_schema_v8` → 默认行写入 → 全量结构与 `PRAGMA foreign_key_check` 核验 → `schema_migrations` 登记（最后写入 `version = 8`）→ `COMMIT`」顺序执行。禁止嵌套 `BEGIN` 或 `executescript` 隐式提交。使用 `_add_column_if_missing(conn, table=..., column=..., ddl=...)` 幂等增列。首次安装（空库）、v6 升级、v7 升级及重复 `initialize()`（含 `main.py` 两次初始化）均走同一幂等路径。
4. **结构与一致性校验**：逐项核验 `table_info`、`index_list`/`index_info`、`foreign_key_list`、CHECK 约束、10 个触发器定义；缺失且兼容对象补建，**已存在但形状不符、未知高版本（`> 8`）或存在跨会引用必须阻断启动与业务写入**，禁止猜测修复或覆盖。`PRAGMA foreign_key_check` 与业务一致性查询全部通过后，**在同一事务最后**以 `INSERT OR IGNORE INTO schema_migrations (version, applied_at_ms)` 登记 `version = 8` 并 `COMMIT`。任一步失败完整 `ROLLBACK`，不得仅凭 `IF NOT EXISTS` 或版本号宣称升级成功。

#### 4.3.2 新增列（3 列）

| 表 | 列 | 类型与约束 | 说明 |
|---|---|---|---|
| `summaries` | `template_id` | `TEXT NOT NULL DEFAULT 'prd_review'` | 四套固定内置模板之一（`prd_review` / `weekly_sync` / `tech_design` / `brief_followup`）；历史纪要初值仅表示历史生成来源，不证明满足当前标题校验 |
| `summaries` | `revision` | `INTEGER NOT NULL DEFAULT 1 CHECK (revision >= 1)` | 单会纪要整数版本号，仅用于纪要并发控制 |
| `meetings` | `action_revision` | `INTEGER NOT NULL DEFAULT 0 CHECK (action_revision >= 0)` | 单会行动项集合整数版本号（含状态变更触发递增），客户端以整数作 CAS 比较 |

#### 4.3.3 新增表与索引（3 表 7 个显式索引，完整 DDL）

```sql
ALTER TABLE summaries ADD COLUMN template_id TEXT NOT NULL DEFAULT 'prd_review';
ALTER TABLE summaries ADD COLUMN revision INTEGER NOT NULL DEFAULT 1 CHECK (revision >= 1);
ALTER TABLE meetings ADD COLUMN action_revision INTEGER NOT NULL DEFAULT 0 CHECK (action_revision >= 0);

CREATE TABLE IF NOT EXISTS action_items (
  id TEXT PRIMARY KEY NOT NULL,
  meeting_id TEXT NOT NULL REFERENCES meetings(id) ON DELETE CASCADE,
  title TEXT NOT NULL CHECK (title = trim(title) AND length(title) BETWEEN 1 AND 240),
  owner_speaker_id TEXT REFERENCES speakers(id) ON DELETE SET NULL,
  owner_name TEXT NOT NULL DEFAULT '' CHECK (length(owner_name) <= 120),
  due_text TEXT NOT NULL DEFAULT '' CHECK (length(due_text) <= 120),
  priority TEXT NOT NULL DEFAULT 'medium' CHECK (priority IN ('high','medium','low')),
  status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open','done','cancelled')),
  source_utterance_id TEXT REFERENCES utterances(id) ON DELETE SET NULL,
  source_start_ms INTEGER CHECK (source_start_ms >= 0),
  evidence_quote TEXT NOT NULL DEFAULT '',
  evidence_status TEXT NOT NULL DEFAULT 'unverified' CHECK (evidence_status IN ('verified','unverified')),
  origin TEXT NOT NULL CHECK (origin IN ('ai','manual')),
  edited_by_user INTEGER NOT NULL CHECK (edited_by_user IN (0,1)),
  model TEXT NOT NULL DEFAULT '',
  provider TEXT NOT NULL,
  is_mock INTEGER NOT NULL CHECK (is_mock IN (0,1)),
  identity_key TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  CHECK ((origin = 'manual' AND edited_by_user = 1 AND is_mock = 0
          AND provider = 'manual' AND model = '')
      OR (origin = 'ai' AND length(model) > 0 AND identity_key IS NOT NULL
          AND ((is_mock = 1 AND lower(provider) = 'mock')
            OR (is_mock = 0 AND lower(provider) NOT IN ('','mock','manual')))))
);
CREATE INDEX IF NOT EXISTS idx_action_items_meeting_status
  ON action_items(meeting_id, status, created_at, id);
CREATE INDEX IF NOT EXISTS idx_action_items_status_updated
  ON action_items(status, updated_at DESC, id);
CREATE INDEX IF NOT EXISTS idx_action_items_owner ON action_items(owner_speaker_id);
CREATE INDEX IF NOT EXISTS idx_action_items_source ON action_items(source_utterance_id);
CREATE UNIQUE INDEX IF NOT EXISTS idx_action_items_identity
  ON action_items(meeting_id, identity_key) WHERE identity_key IS NOT NULL;

CREATE TABLE IF NOT EXISTS action_item_requests (
  meeting_id TEXT NOT NULL REFERENCES meetings(id) ON DELETE CASCADE,
  request_id TEXT NOT NULL,
  operation TEXT NOT NULL CHECK (operation IN ('create','extract')),
  run_id TEXT NOT NULL,
  request_digest TEXT NOT NULL,
  state TEXT NOT NULL CHECK (state IN ('pending','joined','committed','failed','unknown')),
  owner_instance_id TEXT NOT NULL,
  created_at_ms INTEGER NOT NULL,
  lease_expires_at_ms INTEGER NOT NULL,
  PRIMARY KEY (meeting_id, request_id)
);
CREATE INDEX IF NOT EXISTS idx_action_item_requests_run
  ON action_item_requests(meeting_id, run_id);
CREATE UNIQUE INDEX IF NOT EXISTS idx_action_item_requests_active_extract
  ON action_item_requests(meeting_id) WHERE operation = 'extract' AND state = 'pending';
CREATE TABLE IF NOT EXISTS action_item_suppressions (
  meeting_id TEXT NOT NULL REFERENCES meetings(id) ON DELETE CASCADE,
  identity_key TEXT NOT NULL,
  PRIMARY KEY (meeting_id, identity_key)
);
```

#### 4.3.4 有限例外守卫触发器（10 个，G1-02）

> 仅限行动项同会归属 / 引文有效性 / 集合版本一致性保护，明文禁止泛化扩大其他数据库变更权限或延伸至其他业务域。

```sql
CREATE TRIGGER IF NOT EXISTS ai_guard_insert BEFORE INSERT ON action_items
WHEN (NEW.source_utterance_id IS NULL AND
       (NEW.source_start_ms IS NOT NULL OR NEW.evidence_quote <> '' OR NEW.evidence_status <> 'unverified'))
   OR (NEW.source_utterance_id IS NOT NULL AND NOT EXISTS (
       SELECT 1 FROM utterances u WHERE u.id = NEW.source_utterance_id
       AND u.meeting_id = NEW.meeting_id AND u.start_ms = NEW.source_start_ms
       AND length(trim(NEW.evidence_quote)) > 0 AND instr(u.text, NEW.evidence_quote) > 0))
   OR (NEW.owner_speaker_id IS NOT NULL AND NOT EXISTS (
       SELECT 1 FROM utterances u WHERE u.meeting_id = NEW.meeting_id
       AND u.speaker_id = NEW.owner_speaker_id))
BEGIN
  SELECT RAISE(ABORT, 'invalid_action_reference');
END;

CREATE TRIGGER IF NOT EXISTS ai_guard_update BEFORE UPDATE ON action_items
WHEN NEW.meeting_id <> OLD.meeting_id OR NEW.id <> OLD.id
   OR (NEW.source_utterance_id IS NULL AND
       (NEW.source_start_ms IS NOT NULL OR NEW.evidence_quote <> '' OR NEW.evidence_status <> 'unverified'))
   OR (NEW.source_utterance_id IS NOT NULL AND NOT EXISTS (
       SELECT 1 FROM utterances u WHERE u.id = NEW.source_utterance_id
       AND u.meeting_id = NEW.meeting_id AND u.start_ms = NEW.source_start_ms
       AND length(trim(NEW.evidence_quote)) > 0 AND instr(u.text, NEW.evidence_quote) > 0))
   OR (NEW.owner_speaker_id IS NOT NULL AND NOT EXISTS (
       SELECT 1 FROM utterances u WHERE u.meeting_id = NEW.meeting_id
       AND u.speaker_id = NEW.owner_speaker_id))
BEGIN
  SELECT RAISE(ABORT, 'invalid_action_reference');
END;

CREATE TRIGGER IF NOT EXISTS ai_source_remove BEFORE DELETE ON utterances
BEGIN
  UPDATE action_items SET source_utterance_id = NULL, source_start_ms = NULL,
    evidence_quote = '', evidence_status = 'unverified',
    updated_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now')
    WHERE source_utterance_id = OLD.id;
  UPDATE action_items SET owner_speaker_id = NULL, evidence_status = 'unverified',
    updated_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now')
    WHERE meeting_id = OLD.meeting_id AND owner_speaker_id = OLD.speaker_id
    AND NOT EXISTS (SELECT 1 FROM utterances u WHERE u.meeting_id = OLD.meeting_id
                    AND u.speaker_id = OLD.speaker_id AND u.id <> OLD.id);
END;

CREATE TRIGGER IF NOT EXISTS ai_source_identity BEFORE UPDATE OF id, meeting_id ON utterances
WHEN (NEW.id <> OLD.id OR NEW.meeting_id <> OLD.meeting_id)
  AND (EXISTS (SELECT 1 FROM action_items WHERE source_utterance_id = OLD.id)
    OR EXISTS (SELECT 1 FROM action_items WHERE meeting_id = OLD.meeting_id
               AND owner_speaker_id = OLD.speaker_id))
BEGIN
  SELECT RAISE(ABORT, 'referenced_utterance_identity');
END;

CREATE TRIGGER IF NOT EXISTS ai_source_edit BEFORE UPDATE OF text, start_ms ON utterances
WHEN NEW.text <> OLD.text OR NEW.start_ms <> OLD.start_ms
BEGIN
  UPDATE action_items SET source_utterance_id = NULL, source_start_ms = NULL,
    evidence_quote = '', evidence_status = 'unverified',
    updated_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now')
    WHERE source_utterance_id = OLD.id;
END;

CREATE TRIGGER IF NOT EXISTS ai_speaker_change AFTER UPDATE OF speaker_id ON utterances
WHEN NEW.speaker_id <> OLD.speaker_id
BEGIN
  UPDATE action_items SET evidence_status = 'unverified',
    owner_speaker_id = CASE WHEN owner_speaker_id = OLD.speaker_id AND NOT EXISTS (
      SELECT 1 FROM utterances u WHERE u.meeting_id = OLD.meeting_id
      AND u.speaker_id = OLD.speaker_id) THEN NULL ELSE owner_speaker_id END,
    updated_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now')
    WHERE meeting_id = OLD.meeting_id
      AND (source_utterance_id = OLD.id OR owner_speaker_id = OLD.speaker_id);
END;

CREATE TRIGGER IF NOT EXISTS ai_revision_insert AFTER INSERT ON action_items
BEGIN
  UPDATE meetings SET action_revision = action_revision + 1 WHERE id = NEW.meeting_id;
END;
CREATE TRIGGER IF NOT EXISTS ai_revision_update AFTER UPDATE ON action_items
BEGIN
  UPDATE meetings SET action_revision = action_revision + 1 WHERE id = NEW.meeting_id;
END;
CREATE TRIGGER IF NOT EXISTS ai_revision_delete AFTER DELETE ON action_items
BEGIN
  UPDATE meetings SET action_revision = action_revision + 1 WHERE id = OLD.meeting_id;
END;
CREATE TRIGGER IF NOT EXISTS ai_meeting_state AFTER UPDATE OF status ON meetings
WHEN OLD.status <> NEW.status
BEGIN
  UPDATE meetings SET action_revision = action_revision + 1 WHERE id = NEW.id;
END;
```

#### 4.3.5 `PRAGMA foreign_keys=ON` 下 7 类生命周期行为

1. **单句改派**：同事务触发 `ai_speaker_change`，降标 `evidence_status='unverified'` 并刷新 `updated_at`；若原说话人在本会已无其他原句则清空 `owner_speaker_id` 并保留 `owner_name` 快照，禁止静默改派给新发言人。
2. **批量重聚类（4 步事务顺序，`REV-M-05`）**：`apply_speaker_assignments` 必须按顺序在同一写事务内执行：① 事务内先快照本会全部 `action_items(id, owner_speaker_id)` → ② 执行原句重分配 → ③ 在清理空临时说话人**之前**，按最终参会 `SELECT DISTINCT speaker_id FROM utterances WHERE meeting_id = ?` 恢复仍有效的原 `owner_speaker_id`（保持 `owner_name` 快照与 `edited_by_user` 不变，保持 `evidence_status='unverified'` 并刷新 `updated_at`）→ ④ 再执行空临时说话人清理。
3. **临时说话人删除**：`speakers` 上 `ON DELETE SET NULL` 生效前先核实无剩余原句/分段引用；仅允许删除自动命名、非持久、本会临时空说话人；人工改名与持久化人员不误删。
4. **原句删除/改文**：`ai_source_remove` / `ai_source_edit` 在 FK 生效前清空 `source_utterance_id`、`source_start_ms`、`evidence_quote` 并置 `unverified`；`ai_source_identity` 拒绝变更已被引用原句的 `id` 或 `meeting_id`。
5. **删除整场会议**：`v1enh_repo.delete_meeting_cascade` 在删 `utterances` 前显式删本会 `action_items`、`action_item_requests`、`action_item_suppressions`（同事务，会议 FK `CASCADE` 兜底），清理本会在途状态。
6. **迟到模型结果**：提交短写事务复核会议存在性、`status='ended'`、非活动态、`action_revision` 与输入快照，已删返 404、已活动或版本冲突返 409，绝不重建记录或用量。
7. **禁跨会关联与删后复活**：`ai_guard_insert` / `ai_guard_update` 拒绝任何跨会 `source_utterance_id` / `owner_speaker_id` 或篡改 `meeting_id`；`action_item_suppressions` 阻止普通重提取按相同 `identity_key` 复活已删条目。

#### 4.3.6 升级与回滚保护

详见 [上线部署 Runbook §7](../09-deployment/01-上线部署Runbook-v1.0.md#7-升级与回滚)：**未经兼容验证的旧版本（如裸 v7）不得写入 v8**（旧 UPSERT 会把 7 节正文覆盖进短报且保留旧模板，旧 PUT 不推进 `revision`）；不自动删新增表/列、不自动覆盖主库；物理恢复旧备份须另获人工授权并披露数据丢失与已删内容重现风险。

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
- **Wave 22 目标隐私约束（Schema v8，未实施）**：`action_item_requests` 仅存非正文最小元数据（`operation`、`request_digest`、`owner_instance_id`、`created_at_ms`、`lease_expires_at_ms`），不存密钥、原始请求正文或模型响应；`action_item_suppressions` 仅存最小哈希键 `identity_key`（不拼入原文、不作可外发匿名数据），随删会或有效 `replace_all` 清除；`identity_key`、请求摘要与删除标记严禁对外返回。

## J4 隔离候选（CCR-029）

常规 v8 不变。仅隔离候选显式初始化 v9，启动只验不升，关闭后仍执行删会级联。 详见[接口及存储规范](../04-api/06-Confirmed-Decision-Memory-Contract-v0.1.md)。
