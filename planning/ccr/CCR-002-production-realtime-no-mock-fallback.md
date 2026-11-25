# CCR-002 — 生产运行模式、禁止 Mock 静默降级与实时状态契约扩展

- **状态**：`APPROVED`（2026-11-25 人工 CTO 批准，对应 [13-Wave9-生产化真实链路增量裁决-v1.0.md](../../docs/01-prd/13-Wave9-生产化真实链路增量裁决-v1.0.md)）
- **提出方**：主控 AI（Work / Orchestrator）
- **关联分支**：`feat/production-realtime-no-mock-fallback`
- **涉及契约**：
  - [01-Local-Core-Contract-v0.1.md](../../docs/04-api/01-Local-Core-Contract-v0.1.md) §1, §3.1
  - [03-Realtime-Audio-ASR-Contract-v0.1.md](../../docs/04-api/03-Realtime-Audio-ASR-Contract-v0.1.md) §1, §2.6, §4.4, §5.1, §5.4

---

## 1. 发现的问题

1. `create_app()` 默认构造 `FeatureFlags()`（其中 `real_audio_capture=False`），且未接入环境变量与运行模式，导致桌面端点击「开始」时 `RealtimeService` 永远静默降级为 `source_mode="mock"`。
2. `FeatureFlags` 中同时存在 `real_audio_capture`、`real_asr_streaming`、`auto_reconnect_upload`，后两者在业务代码中无任何引用，存在开关语义重叠与维护歧义。
3. `_start_live_or_mock_locked()` 先在 SQLite 创建 `active` 会议记录再尝试打开 ASR 会话；一旦鉴权失败或设备不可用会残留脏会议记录，且 `WasapiAudioCaptureProvider._open_wasapi_stream()` 在指定设备不存在时会静默回退到系统默认设备。
4. 前端缺少后端权威运行模式（`production` vs `development`）及会议页实时音频后端/输出设备诊断字段。

---

## 2. 批准的契约与架构变更（100% 向后兼容既有字段）

### 2.1 启动环境变量扩展（Contract 01 §1）
- 新增可选环境变量 `MC_RUNTIME_PROFILE`：取值 `production | development`：
  - Python 裸进程未传时默认 `development`（保障既有 CI / 单测 / 离线冻结冒烟脚本向后兼容）；
  - Electron 主进程启动受管后端时显式注入：打包版（`app.isPackaged === true`）及 `start-desktop.bat` 默认传 `production`；`start-desktop.bat --dev` 传 `development`（若外部显式设置 `MC_RUNTIME_PROFILE` 则优先尊重）。
- 新增可选环境变量 `MC_REAL_AUDIO_CAPTURE`：取值 `true | false`（或 `1 | 0`）；未传时由 `runtime_profile` 派生（`production` 默认 `true`，`development` 默认 `false`），允许在单测/排障中显式覆盖。
- 清理 `FeatureFlags`：移除未使用的 `real_asr_streaming` 与 `auto_reconnect_upload`，仅保留清晰的 `mock_providers`（`production` 为 `False`，`development` 为 `True`）与 `real_audio_capture`。

### 2.2 免鉴权健康检查最小化不变（Contract 01 §3.1）
`GET /api/v1/health` 严格维持 `{ "status": "ok", "version": "...", "uptime_ms": ... }` 最小字段集（不向免鉴权端点暴露内部运行模式）；`runtime_profile` 与 `real_audio_capture` 通过 Electron `getAppStatus()` 及受 `MC_AUTH_TOKEN` 保护的 `/ws/events` `status` 事件下发。

### 2.3 新增标准错误码与原子启动语义（Contract 03 §4.4 & §5.4）
1. 新增错误码 `REAL_CAPTURE_DISABLED`（HTTP `503` / WS `error.code = "REAL_CAPTURE_DISABLED"`）：当客户端请求 `source_mode="live"`（或在 `production` 模式下启动实时会议）但当前运行配置禁用了 `real_audio_capture` 时返回。
2. `control(action="start")` 启动判定规则：
   - `production` 模式下拒绝 `source_mode="mock"`（返回 `VALIDATION_ERROR`），未传 `source_mode` 时等同于 `"live"`；
   - 当请求 `"live"` 时，在写入 SQLite `meetings` 表之前依次原子校验：
     1. `feature_flags.real_audio_capture == True`（否则抛 `REAL_CAPTURE_DISABLED`）；
     2. `asr_provider` 非 Mock 且凭证齐全（否则抛 `PROVIDER_NOT_CONFIGURED`）；
     3. WASAPI 真实设备枚举成功、指定 `output_device_id`（及 `mic_enabled` 时的 `input_device_id`）匹配且通过真实流打开探测（否则抛 `AUDIO_DEVICE_UNAVAILABLE`，禁止静默回退默认设备或 Mock）；
     4. 双路真实 ASR 流式会话握手成功（失败时立即关闭已打开通道与流，原样向上抛出 `PROVIDER_AUTH_FAILED` / `PROVIDER_TIMEOUT` / `PROVIDER_UNREACHABLE`，不创建 `meetings` 记录，状态保持 `idle`）。

### 2.4 WebSocket `status` 事件增量只读字段（Contract 03 §5.1）
在既有 `status.payload` 基础上新增向后兼容只读诊断字段，供会议页实时展示：
- `runtime_profile`: `"production" | "development"`
- `audio_backend`: `"wasapi" | "mock"`
- `asr_provider`: `"dashscope" | "tencent" | "mock"`
- `output_device_id`: `string`
- `output_device_name`: `string`

### 2.5 SQLite Schema 影响
- **无 Schema 迁移**（保持 `SCHEMA_VERSION = 5`）。历史 `source_mode="mock"` 会议记录完整保留并只读展示「演示模式数据」标识。
