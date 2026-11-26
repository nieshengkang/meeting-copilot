# CCR-003 — 远端多人声纹角色分离、字级时间戳切分与多角色剧本化解释契约扩展（v1.4.0）

- **状态**：`APPROVED`（2026-11-26 人工 CTO 批准实施；实施时同步落入 `docs/01-prd/14-Wave10-远端多人声纹分离与剧本化解释增量裁决-v1.0.md`、`docs/03-database/` 与 `docs/04-api/`）
- **提出方**：主控 AI（Work / Orchestrator）
- **目标版本**：`v1.4.0`（Wave 10）
- **涉及基线与契约**：
  - [01-PRD-Meeting-Copilot-v1.0.md](../../docs/01-prd/01-PRD-Meeting-Copilot-v1.0.md) §5.2, §5.3（P1 远端多人分离与声纹持久化）, §5.4, §5.5
  - [01-Local-Core-Contract-v0.1.md](../../docs/04-api/01-Local-Core-Contract-v0.1.md) §3.2（`settings` 增量字段）
  - [03-Realtime-Audio-ASR-Contract-v0.1.md](../../docs/04-api/03-Realtime-Audio-ASR-Contract-v0.1.md) §2, §3, §4.2, §5.1, §5.3, §5.5
  - [04-MVP-Explain-Ask-Overlay-Contract-v0.1.md](../../docs/04-api/04-MVP-Explain-Ask-Overlay-Contract-v0.1.md) §1.1, §1.2

---

## 1. 背景与发现的真实生产痛点

在 `v1.3.0` 生产真机会议实测中发现：
1. **远端多人混为一谈**：Windows WASAPI Loopback 采集的是腾讯会议混音后的单路系统音频，而后端 `RealtimeService._on_transcript()` 将所有 `channel="loopback"` 固定映射到单一 `spk_other`（“他人”），无法区分发言人 A、B、C（如 `A 先说 → B 插话反问 → A 继续回答`）。
2. **快速接话粘连成超长单句**：阿里云百炼 `paraformer-realtime-v2` 默认静音断句阈值为 `800ms` 且开启语义断句时倾向合并上下文，导致多人在 `< 500ms` 间隔内的一问一答被合并进同一条 `transcript.final`。
3. **单人假设误导大模型解释**：`SemanticSegmenter` 拼接文本未保留多说话人角色前缀，且 `explainer.py` 提示词将整段输入视作单一说话人发言（`说话人：他人`），导致多人问答或抢话被模型误判为单人逻辑混乱。
4. **云端流式接口限制**：百炼 WebSocket 实时流式接口（`paraformer-realtime-v2` / `fun-asr-realtime`）官方不支持实时 `diarization_enabled` 参数（该参数仅离线文件转写开放），必须在本地结合字级时间戳与轻量声纹模型完成实时角色切分与音色聚类。

---

## 2. 拟批准的架构与契约变更（100% 向后兼容既有客户端与历史数据）

### 2.1 产品边界与隐私红线确认（严守 SSOT v1.0）
1. **继续严守“不保存原始音频”铁律**：声纹提取所需的 16kHz 单声道 PCM 仅保存在 `RealtimeService` 内存有界时间轴环形缓冲（上限 **45 秒 ≈ 1.44 MB**）中，随窗口滑动即时覆盖，会议暂停/结束立即清空；SQLite 仅存储已命名说话人的 **192 维归一化声纹特征向量（768 字节浮点数摘要，不可逆还原语音）**，且支持用户在设置页一键清空全部本地声纹档案。
2. **V1 外部边界不变**：不接入腾讯会议官方 API / 机器人入会，不引入 PyTorch / CUDA 重型运行时，统一使用预编译跨平台 `sherpa-onnx`（CPU ONNX Runtime）加载轻量开源模型：
   - 说话人切换检测：`pyannote-segmentation-3.0.onnx`（约 6 MB）
   - 中文 16kHz 音色嵌入：阿里达摩院 `3dspeaker_speech_campplus_sv_zh-cn_16k-common.onnx`（CAM++，约 28 MB，192 维）

### 2.2 设置项增量扩展（Contract 01 §3.2，`settings.audio`）
在非敏感 `settings.audio` 下新增向后兼容默认字段（旧数据库读取时自动补齐默认值）：
```json
"audio": {
  "output_device_id": "default",
  "input_device_id": "default",
  "mic_enabled": true,
  "remote_diarization_enabled": true,
  "diarization_match_threshold": 0.54,
  "asr_max_sentence_silence_ms": 500
}
```
- `remote_diarization_enabled`：默认 `true`；关闭时回退 `v1.3.0` 行为（所有 `loopback` 归入 `spk_other`）。
- `diarization_match_threshold`：取值范围 `[0.40, 0.75]`，默认 `0.54`（余弦相似度匹配阈值）。
- `asr_max_sentence_silence_ms`：取值范围 `[250, 1200]`，默认 `500`（传给百炼 `paraformer-realtime-v2` 的 VAD 断句静音阈值）。

### 2.3 SQLite Schema 迁移（`SCHEMA_VERSION: 5 -> 6`）
通过幂等 `ALTER TABLE` / `CREATE INDEX` 升级至 Schema v6，零破坏保留全部历史会议与转写数据：

1. **`speakers` 表新增列**：
   - `meeting_id TEXT DEFAULT NULL`：未手动改名的临时远端说话人（如 `他人 1`、`他人 2`）绑定当前 `meeting_id`，仅在本场会议参与聚类并在历史详情页正常回显，避免未认领的临时音色跨场累积污染；
   - `is_persistent INTEGER NOT NULL DEFAULT 0`：当用户将某远端说话人手动改名（如改为 `产品-周云`）时自动置为 `1`（`meeting_id` 清为 `NULL` 或保留来源记录），成为跨会议持久声纹角色，后续新会议自动优先匹配；
   - `embedding_blob BLOB DEFAULT NULL`：L2 归一化的 192 维 `float32` 小端向量（768 bytes）；
   - `sample_duration_ms INTEGER NOT NULL DEFAULT 0`：累计参与声纹均值更新的有效语音毫秒数（用于加权 EMA 更新）。
2. **`utterances` 表新增列**：
   - `speaker_confidence REAL NOT NULL DEFAULT 1.0`：声纹/启发式归属置信度（`[0.0, 1.0]`；`mic` 通道恒为 `1.0`，短句低置信启发式归属约 `0.45 ~ 0.65`）。

### 2.4 REST 接口增量扩展（Contract 03 §4.2）
1. **单条转写手动改归属说话人**（落地 PRD §5.3 异常纠偏）：
   - `PATCH /api/v1/meetings/{meeting_id}/utterances/{utterance_id}/speaker`
   - Request：
     ```json
     {
       "target_speaker_id": "spk_xxx",
       "new_speaker_name": null,
       "rebind_voiceprint": false
     }
     ```
     （二选一：传已有 `target_speaker_id`，或传 `new_speaker_name` 新建说话人并归属；当 `rebind_voiceprint=true` 且该句对应音频仍在当前活跃会议内存时间轴内且时长 `≥ 1.0s` 时，同步将该句声纹并入目标说话人模板。）
   - Response `200`：返回更新后的 `Utterance` 对象（含最新 `speaker_id, speaker_name, speaker_color, speaker_confidence=1.0`）。
   - 错误码：会议不存在 `404 MEETING_NOT_FOUND`；转写不存在 `404 VALIDATION_ERROR`；说话人不存在 `404 SPEAKER_NOT_FOUND`。
2. **持久声纹角色列表与清理接口**：
   - `GET /api/v1/speakers?scope=persistent|meeting&meeting_id=...`：查询已保存的持久声纹角色及当场会议活跃说话人列表（供转写单句改归属下拉菜单与设置页声纹管理使用）；
   - `DELETE /api/v1/speakers/{speaker_id}/voiceprint`：清除指定说话人的声纹向量（降为普通历史标签，不再参与后续会议自动声纹匹配）；
   - `DELETE /api/v1/speakers/voiceprints`：一键清空全部本地持久声纹向量（隐私合规兜底）。
3. **既有 `PATCH /api/v1/speakers/{speaker_id}` 增强**：
   - 对远端自动分离出的说话人改名成功后，若该说话人持有 `embedding_blob`，自动将 `is_persistent` 置为 `1`（若存在同名持久说话人则支持合并声纹或提示去重），并通过 WebSocket 广播 `speaker.updated` 事件使主窗与悬浮窗同步刷新名字。

### 2.5 WebSocket 事件增量扩展（Contract 03 §5）
1. **`status` 事件新增只读诊断字段**：
   - `diarization_backend`: `"sherpa_onnx" | "disabled" | "unavailable"`（前端状态条可透明展示 `声纹分离: 已启用 (CAM++) / 已关闭 / 模型未就绪`）。
2. **`transcript.final` 新增可选字段**：
   - `speaker_confidence`: `number`（默认 `1.0`，向后兼容）。
   - 注：若一条 ASR `sentence_end` 在句内检测到换人（如 `A → B → A`），后端按切分后的子句顺序依次落库并依次发送多条标准 `transcript.final` 事件，前端无需改动列表渲染数据结构即可天然展示多条分角色气泡。
3. **新增轻量同步事件 `utterance.speaker_updated`（BE → FE）**：
   - 当用户调用单句改归属或说话人改名时推送，主窗与置顶悬浮窗实时同步对应气泡的名称与颜色。

### 2.6 语义分段与解释/纪要剧本化契约（Contract 04 §1.1 & §1.2）
1. **多说话人对话剧本化拼接**：
   - 当一个 `Segment` 聚合了 `≥ 2` 位不同 `speaker_id` 的 `utterances` 时，`segments.raw_text` 按行格式化为带角色标签的对话剧本：
     ```text
     [产品-周云]：那你就说这个还是要加到特殊证券类别里。
     [他人 2]：这个就是说加到哪里？加到我们的表里是吧？
     [产品-周云]：对，加呀，更新立案调查的时候这个就要更新了。
     ```
   - 单一说话人段落保持原有纯文本格式不变，确保 100% 兼容既有单测与展示。
2. **`speaker_switch` 触发阈值优化**：
   - `DEFAULT_SPEAKER_SWITCH_MIN_CHARS` 从 `30` 调整为 `90`（可配置），使围绕同一业务细节的短促一问一答（`A 问 25 字 + B 答 30 字 + A 确认 20 字`）保留在同一个语义段内完整送入 LLM 解读，避免问答被腰斩成无头无尾的碎片卡片。
3. **反幻觉铁律不变**：
   - `explainer.py` 升级系统提示词以识别多角色对话/抢话逻辑（区分提问方、确认方、已达成共识与待确认分歧），但 `relation` 区块**严格维持仅依据知识库片段标注 `[#编号]`、无命中原样输出「知识库中未找到相关内容」**的铁律不变。
