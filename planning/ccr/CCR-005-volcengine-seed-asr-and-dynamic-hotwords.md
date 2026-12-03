# CCR-005 — 火山引擎豆包大模型流式 ASR 接入、百炼千问流式扩展与会话动态热词契约变更

- **状态**：`APPROVED`（2026-12-03 人工 CTO 批准实施，已同步更新 [01-Local-Core-Contract-v0.1.md](../../docs/04-api/01-Local-Core-Contract-v0.1.md) 与 [03-Realtime-Audio-ASR-Contract-v0.1.md](../../docs/04-api/03-Realtime-Audio-ASR-Contract-v0.1.md)）
- **提出方**：主控 AI（Work / Orchestrator）
- **目标版本**：`v1.6.0`（Wave 12）
- **关联任务 / Issue**：`M12-BE-001`、`M12-BE-002`、`M12-FE-001`、`M12-QA-001`（见 [WAVE_12_PLAN.md](../WAVE_12_PLAN.md)）
- **当前 Contract**：
  - [01-Local-Core-Contract-v0.1.md](../../docs/04-api/01-Local-Core-Contract-v0.1.md) §3.2、§3.4、§3.5、§3.6
  - [03-Realtime-Audio-ASR-Contract-v0.1.md](../../docs/04-api/03-Realtime-Audio-ASR-Contract-v0.1.md) §1、§2、§5.1
- **是否涉及产品裁决**：`YES`（已于 2026-12-03 由人工 CTO 拍板闭环，见 16 号增量裁决与 `OD-011 ~ OD-014`）

---

## 1. 发现的问题（人话场景描述）

1. **缺少一线大模型流式 ASR 服务商契约定义**：当前 `settings.asr.provider` 仅支持 `mock | dashscope | tencent`，默认引擎 `paraformer-realtime-v2` 在中英混说、压缩混音与多人抢话下同音术语误判率偏高，需按 `OD-011 / OD-012` 引入火山引擎豆包大模型流式 ASR（`volcengine`，默认双向流式二遍精修）并开放百炼 `qwen3-asr-flash-realtime`。
2. **热词配置存在契约与实现断层**：当前 `settings.asr.hotwords_enabled` 虽已持久化，但 Contract 03 未明确“术语表 + 会议标题 + 关联知识库标题/章节词”的聚合上限与各服务商协议映射方式，且后端实现未向百炼/腾讯实际发送热词；同时网络诊断（Contract 01 §3.6）仅覆盖百炼固定推理端点，未覆盖火山引擎与百炼 `/api-ws/v1/realtime` 端点。

---

## 2. 是否已有 SSOT / PRD 支撑

- [01-SSOT-Meeting-Copilot-v1.0.md](../../docs/00-ssot/01-SSOT-Meeting-Copilot-v1.0.md) §3~§4 允许通过本地 Provider 抽象层接入可插拔云端实时 ASR 服务并保持双路 `16kHz / 16bit / 单声道 / 40ms PCM` 规范；
- [16-Wave12-大模型实时ASR替换与动态热词增量裁决-v1.0.md](../../docs/01-prd/16-Wave12-大模型实时ASR替换与动态热词增量裁决-v1.0.md) 已由人工 CTO 正式批准 `OD-011 ~ OD-014` 全部四项业务与隐私边界。

---

## 3. 建议契约变更明细（针对 Contract 01 与 Contract 03）

> **兼容性承诺**：**零 REST 路径/方法变更、零现有字段删除或类型破坏、零新增顶层错误码、零 Electron 设置导出包结构破坏、零 SQLite Schema 迁移（保持 `SCHEMA_VERSION = 6`）**。

### 3.1 `settings.asr` 枚举扩展与平滑纠偏规则（修订 Contract 01 §3.2 & Contract 03 §1）

保持既有 `settings.asr` JSON 键集合完全不变，扩展允许的 `provider` 与 `engine` 取值：

```json
"asr": {
  "provider": "mock | volcengine | dashscope | tencent",
  "app_id": "",
  "engine": "seedasr_twopass | seedasr_streaming | bigmodel_twopass | paraformer-realtime-v2 | fun-asr-realtime | qwen3-asr-flash-realtime | 16k_zh | 16k_zh_large",
  "hotwords_enabled": true,
  "has_credentials": false
}
```

各服务商字段语义与规范化纠偏（读取与保存时幂等生效）：
1. **`provider = "volcengine"`（火山引擎 · 豆包大模型流式语音识别，UI 标注为推荐）**：
   - `app_id`：必填非敏感字段，对应火山引擎控制台语音技术应用的 `APP ID`（握手头 `X-Api-App-Key`）；
   - `engine` 受支持档位（未知/残留跨服务商旧值自动纠偏为 `"seedasr_twopass"`）：
     - `"seedasr_twopass"`（默认推荐）：豆包流式语音识别大模型 2.0（`X-Api-Resource-Id: volc.seedasr.sauc.duration`）+ 双向流式优化端点 `wss://openspeech.bytedance.com/api/v3/sauc/bigmodel_async` + 开启二遍精修（`enable_nonstream: true`）；
     - `"seedasr_streaming"`：豆包流式语音识别大模型 2.0（`volc.seedasr.sauc.duration`）+ `bigmodel_async` 纯流式极速模式（`enable_nonstream: false`）；
     - `"bigmodel_twopass"`：豆包流式语音识别大模型 1.0 兼容档（`X-Api-Resource-Id: volc.bigmodel.sauc.duration`）+ `bigmodel_async` + 开启二遍精修（`enable_nonstream: true`），供仅开通 1.0 小时包的用户一键切换。
2. **`provider = "dashscope"`（含兼容别名 `"aliyun"` / `"alibaba"`）**：
   - `app_id`：忽略（保持 `""`）；
   - `engine` 受支持白名单由 `{"paraformer-realtime-v2", "fun-asr-realtime"}` 扩展为 **`{"paraformer-realtime-v2", "fun-asr-realtime", "qwen3-asr-flash-realtime"}`**（未知残留值仍回退 `"paraformer-realtime-v2"`，完全向后兼容既有配置）。
3. **`provider = "tencent"`**：
   - `app_id`：腾讯云 `AppID`；`engine`：`"16k_zh"`（默认）或 `"16k_zh_large"`；连接时统一纳入 `NetworkPolicy` 代理策略控制。

### 3.2 密钥同步与 `safeStorage` / 导入导出兼容映射（修订 Contract 01 §3.4）

不修改 `PUT /api/v1/runtime/secrets` 请求/响应结构与 Electron `SecretStore` 存储结构（`asr: { secret_id, secret_key }`）：

| `asr.provider` | `asr.secret_id`（内存/DPAPI） | `asr.secret_key`（内存/DPAPI） | 后端校验规则 |
|---|---|---|---|
| `volcengine` | 存入当前 `app_id`（或非空占位符 `"volcengine"`，满足 `SecretStore` 双字段非空约束） | 火山引擎控制台 `Access Token`（握手头 `X-Api-Access-Key`，须为可见 ASCII） | 校验 `settings.asr.app_id` 与 `secret_key` 均非空且为合法 ASCII；缺失返回 `400 PROVIDER_NOT_CONFIGURED` |
| `dashscope` | `"dashscope"`（或任意非空占位） | 百炼 `API Key`（`sk-...`） | 保持既有校验，仅取 `secret_key` |
| `tencent` | 腾讯云 `SecretId` | 腾讯云 `SecretKey` | 校验 `app_id`、`secret_id`、`secret_key` 三者非空 |

> 由于 `PortableAppSettings.asr` 本身已包含 `{ provider, app_id, engine, hotwords_enabled }` 且密钥包已封装 `asr.{secret_id, secret_key}`，现有系统设置加密导出/导入（PR `#50`）与 `AAD` 完整性校验无需改动即可原生支持火山引擎与百炼新模型。

### 3.3 上游流式协议、字级时间戳与动态热词规范（增补 Contract 03 §2）

1. **会话级动态热词聚合规则（`OD-013`）**：
   - 当 `settings.asr.hotwords_enabled == true` 时，后端在会议启动（`live` 或 `.wav` `replay`）时生成有序去重热词表（上限 **`100` 个词条**，单条长度 `2 ~ 32` 字符）：
     1. 启用状态术语表词条（`v1enh` 活跃术语，最高优先）；
     2. 当前会议标题切分出的中英文专有词；
     3. 当前会议关联启用知识库的**文档标题（去后缀与版本号噪音）与章节/Sheet 标题路径（`heading_path`）**核心词。
   - **隐私硬约束**：严禁读取 `kb_chunks.content` 文档正文；`hotwords_enabled == false` 时传空列表，不注入任何词表或上下文。
2. **各服务商实时流式协议与热词/时间戳映射**：
   - **火山引擎（`volcengine`）**：
     - 协议：WebSocket v3 二进制帧协议（4 字节协议头：`version=1, header_size=1`，JSON Full Client Request + Gzip/无压缩可选，40ms 16kHz/16bit/mono PCM Audio-Only Request，结束发 `flags=0b0010` 负包）；
     - 握手与连通性探测：发送首包 Full Client Request（含 `user`, `audio`, `request: { model_name: "bigmodel", enable_itn: true, enable_punc: true, enable_ddc: true, show_utterances: true, result_type: "single", enable_nonstream: <bool>, end_window_size: <asr_max_sentence_silence_ms>, corpus: { context: <hotwords_and_topic_json> } }`）并发送 1 帧静音探测包确认服务端正常响应（若返回错误码如鉴权失败/未开通资源包则精确映射为 `PROVIDER_AUTH_FAILED` / `PROVIDER_UNREACHABLE` 并附中文指引）；
     - 时间戳与中间/最终句：`result.utterances[]` 中 `definite == false` 发射 `transcript.partial`；`definite == true` 发射 `transcript.final`，并将 `utterances[].words[]`（`text, start_time, end_time`）结合任务流时间轴基准转换为 `ASRWordTiming` 元组，100% 驱动本地 `SpeakerDiarizer` 句内 `A→B→A` 切分与 CAM++ 声纹认人。
   - **阿里云百炼（`dashscope`）**：
     - `qwen3-asr-flash-realtime`：连接 `wss://dashscope.aliyuncs.com/api-ws/v1/realtime?model=qwen3-asr-flash-realtime`，发送 `session.update`（`input_audio_format: "pcm"`, `sample_rate: 16000`, `turn_detection: { type: "server_vad", silence_duration_ms: <asr_max_sentence_silence_ms> }`, `input_audio_transcription: { language: "zh", corpus: { text: <hotwords_joined> } }`），流式发送 Base64 `input_audio_buffer.append`，解析增量/完成事件与词级时间戳；
     - `paraformer-realtime-v2` / `fun-asr-realtime`：当 `hotwords` 非空时，通过百炼定制热词 REST 接口（`speech-biasing`，按 `(target_model, hotwords_sha256)` 进程内存缓存复用 `vocabulary_id`）获取词表 ID 注入 `run-task.parameters.vocabulary_id`；若定制词表接口异常则记录脱敏告警并无损回退无词表识别，绝不阻断会议启动。
   - **腾讯云（`tencent`）**：
     - 在 `build_tencent_asr_ws_url` 中将非空 `hotwords` 编码为腾讯云 WS v2 原生内联参数 `hotword_list`（格式 `词1|10,词2|10`，严格限制总长与条数并纳入 HMAC-SHA1 签名排序），同步接入 `NetworkPolicy` 代理连接器。

### 3.4 WebSocket `status.asr_provider` 与网络诊断扩展（修订 Contract 01 §3.6 & Contract 03 §5.1）

1. **Contract 03 §5.1 `status.payload.asr_provider`**：取值说明由 `"dashscope | tencent | mock"` 更新为 `"volcengine | dashscope | tencent | mock"`。
2. **Contract 01 §3.6 `POST /api/v1/network/diagnose`**：
   - 当 `settings.asr.provider == "volcengine"` 时，对 `wss://openspeech.bytedance.com/api/v3/sauc/bigmodel_async` 执行真实 DNS、TCP 443 与受 `NetworkPolicy` 控制的 WebSocket 连通性检查；
   - 当 `settings.asr.provider == "dashscope"` 且 `engine == "qwen3-asr-flash-realtime"` 时，诊断目标 URL 自动匹配 `/api-ws/v1/realtime` 端点；
   - 当 `settings.asr.provider == "tencent"` 时，同样纳入目标域名 DNS / TCP 443 与连通性检查，消除原跳过盲区。

---

## 4. 影响范围评估

- **后端（`M12-BE-001` / `M12-BE-002`）**：新增 `volcengine_asr.py`，扩展 `registry.py`、`settings_repo.py`、`network_diagnostics.py`、`dashscope_asr.py`、`tencent_asr.py`、`v1enh/service.py` 与 `realtime/service.py`；无需新增任何第三方 pip 依赖（复用标准库 `gzip`/`struct`/`base64` + 既有 `websockets`/`httpx`）。
- **前端（`M12-FE-001`）**：更新 `contract.ts` 类型定义、设置页 ASR 服务商选择与火山引擎引导表单、会议态服务商名称映射与单测。
- **QA（`M12-QA-001`）**：新增火山 v3 二进制帧与百炼热词/千问 Realtime 跨进程契约冒烟、PyInstaller 冻结冒烟及真实音频对比评估归档。

---

## 5. 待人工 CTO 审批动作

- 请审阅本契约变更单；批准后主控 AI 将同步修订 `01-Local-Core-Contract-v0.1.md` 与 `03-Realtime-Audio-ASR-Contract-v0.1.md` 并将本单状态置为 `APPROVED`。
