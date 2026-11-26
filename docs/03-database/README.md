# 03-database — 数据库设计与迁移

- 存放表结构基线说明、ER 关系与迁移约定。

## Schema v6（Wave 10 / v1.4.0，CCR-003）

`SCHEMA_VERSION = 6`。初始化时通过 `PRAGMA table_info(...)` 幂等检查并执行 `ALTER TABLE`，兼容 v4/v5 历史数据库，不删除任何会议/转写记录。

### `speakers` 增量列

| 列 | 类型 | 默认 | 说明 |
|---|---|---|---|
| `meeting_id` | TEXT | NULL | 自动新建的临时远端角色绑定当场会议；改名持久化后清空 |
| `is_persistent` | INTEGER | 0 | `1` 表示跨会议持久声纹角色 |
| `embedding_blob` | BLOB | NULL | L2 归一化 192 维 `float32` 小端向量（768 bytes） |
| `sample_duration_ms` | INTEGER | 0 | 累计参与声纹均值更新的有效语音毫秒数 |

### `utterances` 增量列

| 列 | 类型 | 默认 | 说明 |
|---|---|---|---|
| `speaker_confidence` | REAL | 1.0 | 声纹/启发式归属置信度 `[0,1]`；`mic` 恒为 `1.0` |

### 隐私与清理

- 原始 `.wav` / `.pcm` 永不落盘；声纹切片仅存在于 RealtimeService 的 45 秒有界内存环形缓冲。
- `DELETE /api/v1/speakers/{id}/voiceprint` 与 `DELETE /api/v1/speakers/voiceprints` 会将 `embedding_blob` 置空、`is_persistent=0`、`sample_duration_ms=0`，历史转写标签保留。
- `rename_speaker` 对持有 `embedding_blob` 的角色自动升级为跨会议持久角色。
- 涉及共享表结构或字段变更时，须先通过 CCR 审阅并说明兼容性与回滚策略。
