# Wave 12 增量裁决：大模型实时 ASR 引擎升级与动态热词全链路闭环（v1.6.0）

- **状态**：`APPROVED`（2026-12-03 人工 CTO 批准全部 4 项产品裁决 `OD-011 ~ OD-014`）
- **目标版本**：`v1.6.0`（Wave 12）
- **适用范围**：Windows x64 Electron 桌面端设置与会议监控页、本地 Python 后端实时 ASR 服务商层与热词聚合链路、网络诊断与 PyInstaller 独立后端打包
- **上位与关联文档**：
  - [01-SSOT-Meeting-Copilot-v1.0.md](../00-ssot/01-SSOT-Meeting-Copilot-v1.0.md) §2 & §4
  - [13-Wave9-生产化真实链路增量裁决-v1.0.md](13-Wave9-生产化真实链路增量裁决-v1.0.md)（生产态零静默降级铁律）
  - [14-Wave10-跨电脑网络策略增量裁决-v1.0.md](14-Wave10-跨电脑网络策略增量裁决-v1.0.md)（统一 NetworkPolicy 代理边界）
  - [14-Wave10-远端多人声纹分离与剧本化解释增量裁决-v1.0.md](14-Wave10-远端多人声纹分离与剧本化解释增量裁决-v1.0.md)（字级时间戳驱动本地 CAM++ 声纹分离）
  - [CCR-005-volcengine-seed-asr-and-dynamic-hotwords.md](../../planning/ccr/CCR-005-volcengine-seed-asr-and-dynamic-hotwords.md)
  - [WAVE_12_PLAN.md](../../planning/WAVE_12_PLAN.md)

---

## 1. 背景与真实用户痛点

1. **传统声学小模型在中英混说与压缩混音场景下准确率不足**：既有默认引擎 `paraformer-realtime-v2` 属于上一代非大模型流式声学架构。当通过 Windows WASAPI Loopback 采集腾讯会议/飞书压缩后的多人混音时，面对互联网与研发需求评审中高频出现的**中英文混说**（如 `API / Schema / Token / Rollback / SLA`）、业务黑话及多人抢话，同音字误判率较高，进而污染下游 AI 人话解释与会后纪要质量。
2. **存量代码存在热词“开关空转”缺陷**：尽管系统设置已提供 `asr.hotwords_enabled` 开关且后端已汇总术语表词条，但现有 `dashscope_asr.py` 与 `tencent_asr.py` 均未在实时 WebSocket 会话握手中真正下发热词参数；同时大量用户只上传了 PRD 知识库文档而未手工逐条维护术语表，导致文档中已明确出现的系统名与专有缩写在转写时仍被误识。

---

## 2. 已批准的人工产品裁决（4 项）

### 2.1 主力实时 ASR 替代选型与双云互备范围（对应 `OD-011`）

1. **新增火山引擎豆包大模型流式语音识别（`volcengine` / `Seed-ASR`）作为主力推荐引擎**：
   - 采用火山引擎豆包大模型流式识别 WebSocket v3 协议（`wss://openspeech.bytedance.com/api/v3/sauc/bigmodel_async`），兼顾第一梯队中英混说/嘈杂抗噪准确率、百毫秒级首字响应与约 ¥1.0 元/小时的高性价比；
   - 纯标准二进制/JSON WebSocket 接入，**零新增原生 C++ SDK 依赖、零安装包体积膨胀**，完整复用既有 `NetworkPolicy` 代理策略、Electron `safeStorage`（DPAPI）密钥加密存储及设置导入导出机制。
2. **修复阿里云百炼与腾讯云存量热词链路，并开放百炼新一代 `qwen3-asr-flash-realtime`**：
   - 补齐百炼（`paraformer-realtime-v2` / `fun-asr-realtime` 定制热词 `vocabulary_id` 缓存透传）与腾讯云（`hotword_list` 内联热词 + `NetworkPolicy` 代理支持）；
   - 在百炼服务商下正式开放端到端语音大模型 **`qwen3-asr-flash-realtime`**（`/api-ws/v1/realtime` 协议，原生支持 `corpus.text` 语境偏置与字级时间戳），与火山豆包构成**双云大模型互备**。
3. **本波明确不引入的重型/高价外部方案**：
   - 暂不引入单价昂贵（约 ¥7.2–11.5 元/小时）且携带数十 MB 原生动态库的 Microsoft Azure Speech SDK；
   - 暂不在桌面客户端内塞入 PyTorch/离线大模型，也不强制用户额外部署内网 GPU 服务器（后续如有政企纯内网私有化需求，再单独评估对接 `FunASR` 远端 WebSocket 服务）。

### 2.2 流式低延迟上屏 + 句尾大模型二遍精修策略（对应 `OD-012`）

1. **默认启用双向流式二遍精修档位（`seedasr_twopass`）**：
   - **说话过程中（流式一遍）**：以 ~200–350ms 低延迟实时输出可变灰字（`transcript.partial`），保证会议跟手感；
   - **停顿断句瞬间（大模型二遍精修）**：结合整句语境、中英混说语法与注入的专业热词自动纠正同音错词，输出最终黑字（`transcript.final`）落库并送入下游语义分段器；
   - 灰字到黑字收敛时偶有 1–2 个同音词被自动修正属于预期纠偏体验。
2. **保留可选档位兼容**：在设置页同时提供纯流式极速档（`seedasr_streaming`）与火山豆包 1.0 资源包兼容档（`bigmodel_twopass`），满足不同火山控制台资源包开通形态。

### 2.3 术语表 + 会议关联知识库自动热词注入与隐私边界（对应 `OD-013`）

1. **开会自动聚合会话级热词（上限 `100` 词）**：
   - 当 `settings.asr.hotwords_enabled == true` 时，启动实时会议或真实 `.wav` 回放时按优先级自动聚合去重：
     1. 用户在术语表中启用的自定义词条（最高优先级）；
     2. 当前会议标题提取的核心专有词；
     3. 当前会议关联且处于启用状态的知识库中，**文档标题与章节/Sheet 标题路径（`heading_path`）**提取的核心专有词与英文缩写。
2. **严格隐私与最小化外发红线**：
   - 自动热词提取**只允许读取文档名与章节标题路径，严禁截取或外发知识库文档正文段落（`kb_chunks.content`）**；
   - 脱敏日志仅允许记录热词条数（如 `hotword_count=42`），不得在普通运行日志中全量打印业务词表或任何密钥；
   - 当用户将 `hotwords_enabled` 置为 `false` 时，所有 ASR 服务商一律停止下发任何热词与上下文提示。

### 2.4 说话人分离分工与零数据库迁移兼容（对应 `OD-014`）

1. **继续沿用「云端逐字时间戳 + 本地 `sherpa-onnx CAM++` 声纹分离」协同架构**：
   - 新接入的火山引擎豆包 `Seed-ASR` 与百炼 `qwen3-asr-flash-realtime` 均须解析并返回流内毫秒级逐字/词时间戳（映射至 `ASRTranscriptEvent.words`），无缝驱动 Wave 10 已落地的本地 45s 内存环形缓冲、`pyannote` 句内 `A→B→A` 换人切分及跨会议实名声纹记忆；
   - 不启用按小时额外加收账单且换场即失忆的云端实时角色盲分。
2. **严守生产态零静默降级与零 Schema 迁移**：
   - 保持 `MC_RUNTIME_PROFILE=production` 下零 Mock 静默降级铁律：火山引擎凭证缺失、资源包未开通或鉴权失败时，必须在开会前握手阶段立即返回结构化错误（`PROVIDER_NOT_CONFIGURED` / `PROVIDER_AUTH_FAILED` / `PROVIDER_UNREACHABLE`），严禁创建空会议或回退模拟数据；
   - 保持 SQLite `SCHEMA_VERSION = 6` 零表结构迁移，保持原始音频 `.wav/.pcm` 零落盘铁律不变。

---

## 3. 明确不做（Out of Scope）

- 不接入腾讯会议/飞书官方 API，不做机器人入会；
- 不保存任何原始会议录音文件（`.wav` / `.pcm`）；
- 本波不接入 Microsoft Azure Speech、科大讯飞云端 API 或本地离线 Whisper/FunASR 模型包；
- 不改变既有 SQLite 表结构（保持 `SCHEMA_VERSION = 6`），不破坏旧版设置文件与加密导出包兼容性。
