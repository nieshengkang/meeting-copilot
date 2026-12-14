# CCR-018 逐句声纹表（Schema v7）与会议结束全局重聚类 —— 已批准（2026-12-14）

- **提出方**：主控 AI（lead），2026-12-14
- **关联任务 / Issue**：[M18-BE-002](../issues/wave-18/M18-BE-002.md) / [M18-BE-003](../issues/wave-18/M18-BE-003.md) / [M18-FE-002](../issues/wave-18/M18-FE-002.md)（Wave 18）
- **当前 Contract**：[03-Realtime-Audio-ASR-Contract-v0.1.md](../../docs/04-api/03-Realtime-Audio-ASR-Contract-v0.1.md) §3、§4、§5.5~5.6；[03-database](../../docs/03-database/README.md)（`SCHEMA_VERSION = 6`）
- **发现的问题**（人话）：多人声纹分离目前只有 45 秒内存时间轴上的**在线聚类**，漂移不可逆，归属错了只能逐句手改；逐句声纹向量用完即弃，无法在会议结束后整体重算。
- **是否已有 SSOT / PRD 支撑**：部分——PRD §5.3「远端多人分离、说话人改名并持久化」；本 CCR 新增「会议结束后全局重聚类」与逐句声纹存储。
- **建议变更**：
  1. **Schema v7**：新增 `utterance_voiceprints` 表（仅 192 维向量，不含音频）：

     ```sql
     CREATE TABLE IF NOT EXISTS utterance_voiceprints (
       utterance_id TEXT PRIMARY KEY REFERENCES utterances(id) ON DELETE CASCADE,
       meeting_id TEXT NOT NULL REFERENCES meetings(id) ON DELETE CASCADE,
       speaker_id TEXT,
       embedding_blob BLOB NOT NULL,
       duration_ms INTEGER NOT NULL DEFAULT 0,
       created_at_ms INTEGER NOT NULL
     );
     CREATE INDEX IF NOT EXISTS idx_utterance_voiceprints_meeting
       ON utterance_voiceprints(meeting_id);
     ```

     `SCHEMA_VERSION = 7`；迁移幂等；删除会议级联删除；`DELETE /api/v1/speakers/voiceprints` 与 `DELETE /api/v1/speakers/{id}/voiceprint` 同步清理该表。
  2. **重聚类接口**（Contract 03 §4 新增）：
     - `POST /api/v1/meetings/{meeting_id}/speakers/recluster` — 只读建议：平均链接层次聚类（余弦距离阈值 = `1 − match_threshold`），簇按「持久声纹优先」映射到既有说话人，否则标记为新说话人；返回 `{ cluster_count, utterance_count, suggestions: [{ utterance_id, current_speaker_id, suggested_speaker_id, is_new_speaker, confidence, text_snippet }] }`；
     - `POST /api/v1/meetings/{meeting_id}/speakers/recluster/apply` — Request `{ assignments: [{ utterance_id, speaker_id }] }` → 更新 `utterances.speaker_id` 与派生段说话人、重算说话人质心、创建新说话人、移除空说话人，并广播 `speaker.updated`；会议进行中返回 `409 MEETING_ALREADY_ACTIVE`。
  3. 建议接口幂等且无副作用；应用必须由用户显式触发。
- **影响范围**：
  - 模块影响：`backend/app/domain/realtime/{diarizer,recluster,service}.py`、`backend/app/storage/{database,meeting_repo}.py`、`backend/app/api/{routes_realtime,schemas}.py`；
  - API 影响：新增 2 个接口；
  - Schema / DB 影响：`SCHEMA_VERSION = 7`，新增 1 张表与 1 个索引；
  - Event / 异步任务影响：应用后广播 `speaker.updated`；
  - 前端 / 客户端影响：会议页说话人面板新增「重新聚类」建议 diff 与接受 / 放弃；
  - 测试影响：迁移、清理与级联、聚类正确性与性能、接口契约。
- **是否涉及产品裁决**：`YES`（Schema 变更 + 新能力）

---

## 1. 审批

- **人工 CTO**：**2026-12-14 批准**（指示开启 Wave 18，范围含本 CCR 的 Schema v7 与重聚类接口）。
- **保护基线变更**：`docs/03-database/README.md`（Schema v7）、`docs/04-api/03-...md` §3 / §4 / §5.6。

## 2. 隐私与边界

- 仅保存 192 维声纹向量（768 字节 / 句），**不保存任何原始音频**；
- 向量仅存本机 SQLite，不进入诊断包、不外发；
- 纳入既有声纹清理接口与会议删除级联。

## 3. 验证（待实现后补全）

Wave 18 实现与门禁见 [M18-BE-002 报告](../progress/2026-12-14/wave-18-recluster/M18-BE-002_REPORT.md) / [M18-BE-003 报告](../progress/2026-12-14/wave-18-recluster/M18-BE-003_REPORT.md)：相关单测 44 passed、e2e 1 passed、架构 5/5、全量后端 389 passed；`N = 3000` 句建议耗时约 0.33s；应用后仅移除未改名的空说话人（改名的保留）。真实 CAM++ 声纹模型下的阈值校准 `NOT_EXECUTED`。

## 4. 回滚方案

- 关闭建议入口；`utterance_voiceprints` 表可保留（无业务依赖）或经新 CCR 回退 Schema；已应用的归属变更可通过「单句改归属」逐条修正。

## 5. 遗留

- 聚类算法为自实现平均链接（numpy），不引入 scipy；阈值需用真实会议样本校准。
- 会议进行中不做重聚类（45 秒内存时间轴与落库向量并存，避免歧义）。
