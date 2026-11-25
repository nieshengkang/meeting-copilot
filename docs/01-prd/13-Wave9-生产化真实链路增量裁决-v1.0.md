# 13 — Wave 9 生产化真实链路增量裁决补充 v1.0（禁止生产 Mock 静默降级 / 正式启用真实音频+ASR+LLM）

- **裁决日期**：2026-11-25
- **裁决人**：人工 CTO
- **状态**：`APPROVED`（已批准启动编码与本机联调；未完成 Windows 真机 + 腾讯会议 + 真实云端 Key 实测证据归档前，不得声称已完成最终真机验收）
- **关联契约变更**：[CCR-002-production-realtime-no-mock-fallback.md](../../planning/ccr/CCR-002-production-realtime-no-mock-fallback.md)
- **上位依据**：[01-SSOT-Meeting-Copilot-v1.0.md](../00-ssot/01-SSOT-Meeting-Copilot-v1.0.md)、[10-立项前置裁决补充-v1.0.md](10-立项前置裁决补充-v1.0.md)

---

## 1. 裁决背景

早期里程碑（M1~M5）为遵循 `fail-closed` 原则，将后端 `FeatureFlags.real_audio_capture` 默认置为 `False`，并在实时会议启动条件不满足时静默回退至 `source_mode="mock"`。当前项目已完成桌面架构与交互闭环，需正式切换为生产可用的真实端到端链路：
`Windows WASAPI Loopback（他人） + 麦克风（我） → 真实流式 ASR → 转写落库 → 真实 LLM 解释/追问/纪要`。

---

## 2. 核心产品与工程裁决细则

### 2.1 运行模式分层与禁止生产静默降级
1. 引入显式运行模式 `MC_RUNTIME_PROFILE=production | development`：
   - **生产运行态（`production`）**：Windows 安装包（`app.isPackaged === true`）及桌面默认启动入口 `start-desktop.bat` 默认启用 `production`；默认开启 `real_audio_capture=True`、关闭 `mock_providers=False`。
   - **开发与测试态（`development`）**：仅保留给 CI 自动化测试、研发调试（如 `start-desktop.bat --dev`）与显式模拟验证。
2. **生产态零静默降级铁律**：
   - 生产模式下启动实时会议固定请求 `source_mode="live"`；若真实采集被禁用、WASAPI 目标设备不可用/不存在、或 ASR 未配置真实服务商与密钥，必须立即返回明确错误（`REAL_CAPTURE_DISABLED` / `AUDIO_DEVICE_UNAVAILABLE` / `PROVIDER_NOT_CONFIGURED` / `PROVIDER_AUTH_FAILED` / `PROVIDER_UNREACHABLE`），**严禁创建 `mock` 会议冒充启动成功**。
   - 生产模式下执行连通性测试、知识库向量化入库、会中实时解释/追问、会后纪要与术语提取时，只允许真实云端或本地真实离线模型（如 `ollama`），**严禁回退至 `mock-gpt` / `mock-embed` / `MockASR` 产出模拟数据**；冷启动尚未配置密钥时允许正常打开应用与读取设置页（展示为「待配置」而非「演示模式」）。

### 2.2 V1 采集边界与音频设备规则
1. **严守 V1 边界**：继续使用 Windows WASAPI Loopback 抓取系统输出音频（`loopback`=他人，`mic`=我），**不接入腾讯会议官方 API，不做机器人入会**。
2. **音频规格与隐私不变**：保持 `16kHz / 16bit / 单声道 PCM / 40ms` 帧规范；保持**默认不保存原始音频文件**；API 密钥仅在 Electron `safeStorage`（DPAPI）加密存储并同步至 Python 内存，严禁写入 SQLite 或日志。
3. **严格设备校验**：
   - 当 `settings.audio.output_device_id`（或启用麦克风时的 `input_device_id`）指定具体设备 ID 时，启动前必须校验该设备存在且可打开 WASAPI 流；若设备已拔出或失效，直接报 `AUDIO_DEVICE_UNAVAILABLE`，**禁止静默回退到系统默认设备**。
   - 当配置为 `"default"` 时，启动前同样执行默认 WASAPI Loopback / 麦克风可用性与开流探测；会中设备断开重试失败后推送明确错误，不静默继续。

### 2.3 DashScope 实时 ASR 模型范围与历史脏配置纠偏
1. 当前后端 `wss://dashscope.aliyuncs.com/api-ws/v1/inference`（`run-task` 双工二进制 PCM 协议）在 V1 明确支持 `paraformer-realtime-v2`（默认推荐）与 `fun-asr-realtime`。
2. 对于历史数据库中残留的非支持百炼 ASR `engine` 值（如误填的 `qwen-audio-3.1-asr-flash`），读取与保存时平滑纠偏为 `paraformer-realtime-v2`（保留明确日志/前端校验约束），并在开启会议时通过真实流式会话握手（`run-task` → `task-started`）验证云端可用性。

### 2.4 前端状态透明化与历史数据兼容
1. **生产态隐藏演示入口**：`runtime_profile === "production"` 时，隐藏「启用演示模式」快捷预设及 Mock Provider 选项；开始按钮前执行真实前置条件检查，不满足时禁用或拦截并给出直达系统设置的可操作原因。
2. **拆分模糊徽标**：不再用单一「演示模式」徽标混指所有情况，明确区分展示：`当前会议为演示/回放数据`、`语音识别未配置/模拟`、`仅解释或向量模型未配置/模拟`。
3. **会议页真实链路状态可见**：会议页实时展示音频后端（`WASAPI` / `Mock`）、ASR 服务商、当前输出回采设备、Loopback/Mic 实时音量及双通道 ASR 连接状态。
4. **历史与回放兼容**：历史 `mock` 会议保留可回看并明确标注「演示模式数据」；保留本地 `.wav` / `.json` 回放（`source_mode="replay"`）用于离线验证与排障，但**严禁将 `replay` 或 `mock` 当作真实声卡联调验收**。
