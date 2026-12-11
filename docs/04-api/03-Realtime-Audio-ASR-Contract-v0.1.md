# 03 — Realtime Audio & ASR Contract v0.1（M3 实时双路音频、转写与模拟回放契约）

- **状态**：Approved（随 Wave 3 规划 PR 批准生效；2026-12-11 依 [CCR-007](../../planning/ccr/CCR-007-docs-alignment-with-current-implementation.md) 修订，修订点见文末「修订记录」）
- **适用阶段**：Wave 3 起（M3 实时链路：双路音频采集与重采样、实时 ASR / Mock 回放、实时转写事件流与持久化、音频文件模拟会议；Wave 10 声纹与 Wave 12 火山引擎/动态热词增量见 §2.7、§5.5~5.6）
- **权威依据**：[01-SSOT-Meeting-Copilot-v1.0.md](../00-ssot/01-SSOT-Meeting-Copilot-v1.0.md)、[01-PRD-Meeting-Copilot-v1.0.md §5.1~5.3 & §7.1](../01-prd/01-PRD-Meeting-Copilot-v1.0.md)、[01-Local-Core-Contract-v0.1.md](01-Local-Core-Contract-v0.1.md)

---

## 1. 向后兼容的增量设置扩展（对 Contract 01 §3.2 增补，含 CCR-005 更新）

`settings.asr` 统一支持火山引擎豆包大模型流式 ASR（推荐）、阿里云百炼实时 ASR 与腾讯云实时 ASR，字段保持完全向后兼容：

```json
"asr": {
  "provider": "mock | volcengine | dashscope | tencent",
  "app_id": "",
  "engine": "seedasr_twopass | seedasr_streaming | bigmodel_twopass | paraformer-realtime-v2 | fun-asr-realtime | qwen3-asr-flash-realtime | 16k_zh | 16k_zh_large",
  "hotwords_enabled": false,
  "has_credentials": false
}
```

> 安全红线不变：火山 `Access Token`、百炼 `API Key`、腾讯 `SecretId` / `SecretKey` 依然仅由 Electron `safeStorage` 加密存储，通过 `PUT /api/v1/runtime/secrets` 同步到 Python 内存，严禁出现在 `settings` 持久化或日志中。

---

## 2. 音频与实时 ASR 核心业务规则

1. **双路采集与 PCM 规范**：
   - `loopback`（Windows WASAPI Loopback 默认/指定输出设备）→ 说话人默认「他人」（`spk_other`，固定色 `#2563eb`）；
   - `mic`（默认/指定麦克风）→ 说话人默认「我」（`spk_self`，固定色 `#059669`）；`audio.mic_enabled == false` 时不建立 `mic` 采集与 ASR 会话；
   - 任意采样率/声道数的原始音频（如 48kHz 立体声）统一经 `soxr` + `numpy` 重采样并混音为 **`16kHz / 16bit signed little-endian / 单声道 PCM`**，按 **`40ms`**（640 samples = 1280 bytes）固定帧长切分推送；
   - 每帧计算归一化 RMS 音量 `0.0 ~ 1.0` 节流推送到 `status.audio_levels`（约 5~10Hz，避免 WS 洪泛）。
2. **双路独立会话与断线缓冲**：
   - `loopback` 与 `mic` 各自独立建立 `ASRSession`，互不阻塞；
   - ASR WebSocket 异常断线时触发自动重连（指数退避），重连期间新产生的 40ms PCM 帧写入每通道独立有界环形缓冲（上限 **30 秒 = 750 帧 ≈ 960KB**），重连成功后按序补发，超出上限丢弃最旧帧并计数告警。
3. **设备容错与 60 秒静音提醒**：
   - 采集设备被占用或拔出时自动重试最多 `3` 次；均失败则暂停该通道并通过 WS 推送 `error` 事件（`code: "AUDIO_DEVICE_UNAVAILABLE"`）与 `status` 更新；
   - 监听状态（`state == "listening"`）下若 `loopback` 连续 `60` 秒 RMS 低于静音阈值（默认 `< 0.005`，支持测试注入缩短阈值），推送 `status.silence_warning = true`（声音恢复后自动归 `false`）。
4. **回声文本去重**：
   - 若 `loopback` 产生的 `transcript.final` 与最近 `3000ms` 内 `mic` 通道的 `transcript.final` 规范化文本高度相似（字符相似度 ≥ `0.80` 或完全包含），丢弃该条 `loopback` 重复结果，以 `mic`（「我」）为准。
5. **隐私与默认不落音频铁律**：
   - 监听过程中**默认不保存任何原始音频文件**；
   - 模拟回放上传的临时音频文件在解析完 PCM 帧后即删除（绝不长期留盘）。
6. **高风险能力开关（Fail-Closed）**：
   - 真实 Windows WASAPI 硬件采集与真实云端外网推流受后端配置与 `provider` 选择控制：当 `asr.provider == "mock"` 或处于非 Windows / 无硬件环境时，绝不静默伪装真实声卡/云端，必须明确标注 `is_mock: true`；生产模式（`MC_RUNTIME_PROFILE=production`）严禁静默降级至 Mock（见 CCR-002）。
7. **动态热词聚合与逐字时间戳协同（CCR-005 / Wave 12）**：
   - 当 `asr.hotwords_enabled == true` 时，开会建连自动按优先级聚合去重：`① 启用术语表词条 → ② 当前会议标题核心专有词 → ③ 当前会议关联启用知识库的文档标题与章节路径（heading_path）核心专有词`（上限 **`100` 词**，单条 `2 ~ 32` 字符），**严禁读取或外发知识库文档正文（`kb_chunks.content`）**；关闭 `hotwords_enabled` 时不注入任何热词或语料；
   - 火山引擎（`volcengine`）通过 v3 二进制协议首包 `request.corpus.context` 注入会话热词并按档位启用二遍精修（`enable_nonstream`），百炼 `qwen3-asr-flash-realtime` 通过 `/api-ws/v1/realtime` `session.update` 的 `input_audio_transcription.corpus.text` 注入，百炼 `paraformer-realtime-v2 / fun-asr-realtime` 通过 `speech-biasing` 内存缓存 `vocabulary_id` 注入（定制接口异常时优雅降级无词表），腾讯云通过 `hotword_list` 内联签名参数注入；
   - 火山引擎与百炼流式会话均输出流内逐字/词时间戳映射至 `ASRTranscriptEvent.words`，无缝驱动本地 `sherpa-onnx`（`pyannote + CAM++`）完成句内 `A→B→A` 切分与跨会议声纹认人。

---

## 3. SQLite 持久化模型（Schema v6，`backend/app/storage/` 唯一管理）

- `meetings`：`id`, `title`, `kb_ids_json`, `status` (`active|paused|ended`), `source_mode` (`live|replay|mock`), `started_at`, `ended_at`, `duration_s`, `created_at`
- `speakers`：`id`, `name`, `role` (`self|other`), `color`, `meeting_id`, `is_persistent`, `embedding_blob`, `sample_duration_ms`, `created_at`, `updated_at`（初始化自动写入 `spk_self`「我」与 `spk_other`「他人」）
- `utterances`：`id`, `meeting_id`, `speaker_id`, `channel` (`loopback|mic`), `text`, `start_ms`, `end_ms`, `speaker_confidence`, `created_at`

Wave 10 Schema v5→v6 使用 `PRAGMA table_info(...)` 检查并幂等 `ALTER TABLE`，保留全部历史数据：
- `speakers.meeting_id`：当场临时远端角色绑定 `meeting_id`；改名后若持有声纹则清空为跨会议角色；
- `speakers.is_persistent`：`1` 表示跨会议持久声纹角色；
- `speakers.embedding_blob`：L2 归一化 192 维 `float32` 小端向量（768 bytes，不可逆还原语音）；
- `speakers.sample_duration_ms`：累计参与声纹均值更新的有效语音毫秒数；
- `utterances.speaker_confidence`：`[0,1]` 归属置信度，`mic` 恒为 `1.0`。

---

## 4. REST 接口清单（全部需 `X-MC-Token` 鉴权）

### 4.1 音频设备枚举
- `GET /api/v1/audio/devices`
- Response `200`:
```json
{
  "outputs": [
    { "id": "default", "name": "跟随系统默认输出设备", "is_default": true, "is_loopback": true, "sample_rate": 48000, "channels": 2 }
  ],
  "inputs": [
    { "id": "default", "name": "跟随系统默认麦克风", "is_default": true, "is_loopback": false, "sample_rate": 48000, "channels": 1 }
  ],
  "backend": "wasapi | mock",
  "is_mock": false
}
```
> Linux CI 或未检测到真实 WASAPI 设备时，明确返回 `backend: "mock", is_mock: true` 及占位默认项，不崩溃、不伪装真机设备。

### 4.2 当前/历史会议与转写查询
- `GET /api/v1/meetings/current` — 返回当前进行中（或最近一场）会议摘要（无则返回 `{ "meeting": null }`）
- `PUT /api/v1/meetings/{meeting_id}/kb-scope` — 更新会议持久化的知识库作用域（CCR-001 批准增补）
  - Request：`{ "kb_ids": ["default", "kb_project_a"] }`（允许空数组 `[]`，语义为「检索全部 `enabled=true` 的知识库」；去重并保持首次出现顺序）
  - Response `200`：`{ "meeting_id": "mtg_xxx", "kb_ids": ["default", "kb_project_a"] }`
  - 错误码：会议不存在 → `404 MEETING_NOT_FOUND`；知识库不存在 → `404 KB_NOT_FOUND`（`details.kb_id`）；知识库已停用 → `422 VALIDATION_ERROR`（`details.disabled_kb_ids`）；不新增 `KB_SCOPE_REQUIRED`
  - 行为：仅更新 `meetings.kb_ids_json`（无 Schema 迁移），不新增 WS 事件，不做 ASR 热词热更新；仅影响更新后新建的解释、手动 `regenerate` 与追问，不改写已完成或在途流式解释
- `GET /api/v1/meetings/{meeting_id}/utterances` — 返回该场会议按 `start_ms` 升序排列的全部已持久化 `transcript.final` 列表（含 `utterance_id, meeting_id, speaker_id, speaker_name, speaker_color, channel, text, start_ms, end_ms, speaker_confidence`）
- `PATCH /api/v1/speakers/{speaker_id}` — 改名（Request: `{ "name": "产品-张三" }`）→ Response `200`；若该说话人持有 `embedding_blob`，自动置 `is_persistent=1` 并广播 WS `speaker.updated`
- `PATCH /api/v1/meetings/{meeting_id}/utterances/{utterance_id}/speaker`（Wave 10）
  - Request（二选一）：`{ "target_speaker_id": "spk_xxx", "new_speaker_name": null, "rebind_voiceprint": false }`
  - Response `200`：更新后的 `Utterance`（`speaker_confidence` 重置为 `1.0`），并广播 WS `utterance.speaker_updated`
  - `rebind_voiceprint=true` 时，仅当该句音频仍在活跃会议 45s 内存时间轴内且有效语音 ≥ `1.0s`，才把声纹并入目标角色
  - 错误码：`404 MEETING_NOT_FOUND` / `404 VALIDATION_ERROR`（转写不存在）/ `404 SPEAKER_NOT_FOUND`
- `GET /api/v1/speakers?scope=persistent|meeting&meeting_id=...`（Wave 10）— 返回 `items[]`，字段含 `id, name, role, color, meeting_id, is_persistent, has_voiceprint, sample_duration_ms`
- `DELETE /api/v1/speakers/{speaker_id}/voiceprint`（Wave 10）— 清除单个声纹向量，返回 `{ "cleared": true, "speaker_id": "...", "cleared_count": 1 }`
- `DELETE /api/v1/speakers/voiceprints`（Wave 10）— 一键清空全部本地声纹向量，返回 `cleared_count`

### 4.3 音频文件 / 剧本模拟会议（PRD §4 调试 P1 & §12 M3）
- `POST /api/v1/meetings/replay`（`multipart/form-data`）
  - 表单字段：
    - `file`：本地 `.wav`（PCM WAV，≤ 50MB）或 `.json` 模拟转写剧本（用于零费用全链演示与自动化测试）；
    - `meeting_title`：可选会议主题（默认文件名）；
    - `channel`：默认 `loopback`（若 `.json` 剧本内自带 `channel`，以条目为准）；
    - `speed`：回放倍率，默认 `1.0`（范围 `0.5 ~ 20.0`，自动化测试可传 `20.0` 加速执行）。
  - 行为：
    - 上传 `.wav` 时：真实经 `soxr` 重采样为 `16kHz / 16bit / mono PCM` 并切分 40ms 帧流式送入当前 `ASRProvider`（`volcengine` / `dashscope` / `tencent` / `mock`，由 `ProviderRegistry` 按设置解析）与音量计量管道；
    - 上传 `.json` 剧本时：按条目构造对应时长的合成测试波形帧（保证音量条真实跳动）并经同一管道推送 `partial` / `final` 事件；
    - 立即返回 `202 Accepted`：`{ "meeting_id": "mtg_xxx", "source_mode": "replay", "is_mock": true, "frame_count": 50, "duration_ms": 2000 }`，随后通过 `/ws/events` 实时流式推送 `status`、`transcript.partial`、`transcript.final`。

### 4.4 M3 新增标准错误码
| Code | HTTP Status | 含义 |
|---|---|---|
| `MEETING_NOT_FOUND` | 404 | 会议不存在 |
| `SPEAKER_NOT_FOUND` | 404 | 说话人不存在 |
| `MEETING_ALREADY_ACTIVE` | 409 | 已有正在进行的监听或回放会话 |
| `AUDIO_DEVICE_UNAVAILABLE` | 503 | 音频采集设备不可用、指定设备不存在或重试 3 次均失败 |
| `REAL_CAPTURE_DISABLED` | 503 | 请求 `source_mode="live"` 但当前运行配置未启用真实音频采集（CCR-002） |
| `UNSUPPORTED_AUDIO_FORMAT` | 400 | 不支持的模拟音频格式（仅支持 PCM `.wav` 或 `.json` 剧本） |

---

## 5. WebSocket 事件协议扩展（`/ws/events`，复用 Contract 01 信封）

### 5.1 `status` 事件增量字段（完全向后兼容 M1）
```json
{
  "type": "status",
  "ts_ms": 1763620000000,
  "seq": 2,
  "payload": {
    "state": "listening",
    "backend_ready": true,
    "ws_connected": true,
    "runtime_profile": "production | development",
    "real_audio_capture": true,
    "audio_backend": "wasapi | mock",
    "asr_provider": "volcengine | dashscope | tencent | mock",
    "output_device_id": "default",
    "output_device_name": "跟随系统默认输出设备 (Realtek Audio [Loopback])",
    "meeting_id": "mtg_xxx",
    "meeting_title": "会员积分 V3 评审",
    "elapsed_ms": 12400,
    "source_mode": "live | replay | mock",
    "is_mock": false,
    "mic_enabled": true,
    "silence_warning": false,
    "audio_levels": { "loopback": 0.42, "mic": 0.05 },
    "asr_status": { "loopback": "connected", "mic": "connected" },
    "diarization_backend": "sherpa_onnx | disabled | unavailable",
    "error": null
  }
}
```

### 5.2 `transcript.partial`（BE → FE，灰色可变中间结果）
```json
{
  "type": "transcript.partial",
  "ts_ms": 1763620001200,
  "seq": 3,
  "payload": {
    "meeting_id": "mtg_xxx",
    "channel": "loopback",
    "speaker_id": "spk_other",
    "speaker_name": "他人",
    "speaker_color": "#2563eb",
    "text": "这次积分过期改成滚动",
    "start_ms": 1200,
    "is_mock": true
  }
}
```

### 5.3 `transcript.final`（BE → FE，黑色固定最终结果并已持久化至 SQLite）
```json
{
  "type": "transcript.final",
  "ts_ms": 1763620002500,
  "seq": 4,
  "payload": {
    "utterance_id": "utt_xxx",
    "meeting_id": "mtg_xxx",
    "channel": "loopback",
    "speaker_id": "spk_other",
    "speaker_name": "他人",
    "speaker_color": "#2563eb",
    "text": "这次积分过期改成滚动12个月，和V2的自然年清零不一样。",
    "start_ms": 1200,
    "end_ms": 2500,
    "speaker_confidence": 0.93,
    "is_mock": true
  }
}
```

`diarization_backend` 语义：`sherpa_onnx` 模型就绪；`disabled` 用户关闭远端声纹分离；`unavailable` 模型未下载或运行时不可用。后两者均回退单角色 `spk_other`，不阻断主转写、不伪造多人 ID。

`real_audio_capture` 表示当前运行配置是否启用真实音频采集（由 `MC_REAL_AUDIO_CAPTURE` 显式覆盖或 `MC_RUNTIME_PROFILE` 派生），用于前端区分「真实声卡链路」与「模拟/回放链路」。

单句若在句内检测到 `A → B → A` 换人，后端按子句顺序依次落库并发送多条标准 `transcript.final`，前端无需改变列表数据结构。

### 5.4 `control`（FE → BE，沿用并扩展）
- `action: "start"`：可携带 `meeting_title`、`kb_ids`、`mic_enabled`、`source_mode`（默认按设置走真实 WASAPI 或 Mock）；创建 `meetings` 记录并启动双路采集/ASR 管道；
- `action: "pause"` / `"resume"`：暂停/恢复音频推流（保留当前 `meeting_id`）；
- `action: "stop"`：优雅结束两路采集与 ASR 会话，落库 `ended_at` 与 `duration_s`，推送 `state: "idle"`；
- `action: "toggle_mic"`：运行中动态开关麦克风通道（`payload.mic_enabled: bool`）。

### 5.5 `utterance.speaker_updated`（BE → FE，Wave 10）
```json
{
  "type": "utterance.speaker_updated",
  "payload": {
    "utterance_id": "utt_xxx",
    "meeting_id": "mtg_xxx",
    "channel": "loopback",
    "speaker_id": "spk_zhou",
    "speaker_name": "产品-周云",
    "speaker_color": "#E5484D",
    "speaker_confidence": 1.0,
    "text": "这句话其实是我说的。",
    "start_ms": 1200,
    "end_ms": 2500
  }
}
```

### 5.6 `speaker.updated`（BE → FE，Wave 10）
```json
{
  "type": "speaker.updated",
  "payload": {
    "speaker_id": "spk_zhou",
    "id": "spk_zhou",
    "name": "产品-周云",
    "speaker_name": "产品-周云",
    "role": "other",
    "color": "#E5484D",
    "meeting_id": null,
    "is_persistent": true,
    "has_voiceprint": true,
    "sample_duration_ms": 12340,
    "updated_at": "2026-11-26T09:00:00Z"
  }
}
```

主窗口与置顶悬浮窗都必须监听这两个事件并即时刷新已渲染气泡的名称、颜色与归属。

---

## 6. 修订记录

| 日期 | 修订 | 依据 |
|---|---|---|
| 2026-12-11 | 状态 `Draft` → `Approved`；适用阶段去除「腾讯云」单厂商表述；§4.3 回放 provider 列表与 `ProviderRegistry` 对齐；§5.1 `status` 补 `real_audio_capture`；§5.6 `speaker.updated` 补 `updated_at` | [CCR-007](../../planning/ccr/CCR-007-docs-alignment-with-current-implementation.md)（人工 CTO 2026-12-11 批准） |
