# CCR-011 静音门控（VAD Gating）—— 草案，待 Spike 结论

- **提出方**：主控 AI（lead），2026-12-12
- **关联任务 / Issue**：[M16-BE-003](../issues/wave-16/M16-BE-003.md)（Wave 16 Spike）；正式实现另立 Issue
- **当前 Contract**：[03-Realtime-Audio-ASR-Contract-v0.1.md](../../docs/04-api/03-Realtime-Audio-ASR-Contract-v0.1.md) §2.1 ~ §2.2、§5.1；[01-Local-Core-Contract-v0.1.md](../../docs/04-api/01-Local-Core-Contract-v0.1.md) §3.2（`settings.audio`）；[05-Summary-History-Glossary-Usage-Contract-v0.1.md](../../docs/04-api/05-Summary-History-Glossary-Usage-Contract-v0.1.md) §1.4（ASR 用量口径）
- **发现的问题**（人话）：每一帧 40ms 音频都无条件送进云端 ASR（[service.py](../../backend/app/domain/realtime/service.py) `ingest_pcm_frame`），静音也照常计费；目前只有 60 秒静音告警（[silence.py](../../backend/app/domain/realtime/silence.py)）。需求评审会常有较长静默或单人讲解，ASR 账单存在可压缩空间。
- **关键技术风险（Spike 必须先回答）**：
  1. **时间戳会错位。** 三个 provider 的结果时间都是 `base_ms + 引擎相对毫秒`（[dashscope_asr.py](../../backend/app/providers/dashscope_asr.py)、[volcengine_asr.py](../../backend/app/providers/volcengine_asr.py)），`base_ms` 是会话起点；断流后「引擎时间」与「会议时间轴」会越差越远。逐字时间戳直接驱动本地声纹 `A→B→A` 切分与 45 秒音频时间轴取片，错位会让说话人分离失准。
  2. **出句行为未知。** 句尾静音被门控掉后，ASR 是否还能正常 finalize 句子。
  3. **识别质量。** 预卷 / 尾音窗口过短会吞字头字尾。
- **是否已有 SSOT / PRD 支撑**：`NO`——属新增能力（成本 / 质量权衡），需产品裁决。
- **建议变更（分两阶段）**：
  - **阶段一 · Spike（`M16-BE-003`，零契约变更）**：用 `scripts/acceptance/` 下的实验脚本直接驱动 provider 会话，喂带断流的回放音频，回答上述三个问题，并给出预卷 / 尾音参数与费用下降实测。
  - **阶段二 · 正式条款（Spike 通过后补全本 CCR）**：
    - `settings.audio` 新增 `vad_gating_enabled`（默认 `false`，fail-closed）、`vad_preroll_ms`（建议 300）、`vad_hangover_ms`（建议 1200，须 ≥ `asr_max_sentence_silence_ms`）；
    - 门控只作用于 `ASRSession.send_frame`；本地音量条、60 秒静音提醒、45 秒声纹时间轴、会议时长仍按**全量**音频计算；
    - `usage_records.audio_ms` 改为**实际送入 ASR 的时长**（门控关闭时与现状一致）；`meetings.duration_s` 仍为墙钟时长；
    - `status` 事件新增 `vad_gating` 诊断字段（是否启用、已门控毫秒数）。
- **影响范围（阶段二预估）**：
  - 模块影响：`backend/app/domain/realtime/service.py`、三个 ASR provider（时间映射）、`backend/app/domain/v1enh/usage.py`（口径说明）；
  - API 影响：`GET/PUT /api/v1/settings` 新增 3 个 `audio` 字段；
  - Schema / DB 影响：无（复用 `usage_records.audio_ms`）；
  - Event / 异步任务影响：`status` 新增诊断字段；
  - 前端 / 客户端影响：设置页新增开关与说明；用量页注明口径；
  - 测试影响：门控开 / 关两条链路的时间戳一致性、断流出句、用量口径。
- **是否涉及产品裁决**：`YES`

---

## 1. 审批

- **人工 CTO**：待裁决（阶段二）。
- **保护基线变更**：`docs/04-api/01-...md` §3.2、`docs/04-api/03-...md` §2 / §5.1、`docs/04-api/05-...md` §1.4。

## 2. 建议裁决条款（草案）

> 确认「静音门控」作为**默认关闭**的可选能力纳入 V1：开启后仅在检测到语音（含预卷与尾音窗口）时向云端 ASR 送帧；本地音量、静音提醒、声纹时间轴与会议时长仍按全量音频计算；ASR 用量按实际送入时长记账。实施前必须完成 Spike，并证明时间戳映射与出句行为不受影响；任一 provider 无法保证时间戳正确时，该 provider 不得启用门控。

## 3. 验证（待 Spike 与正式实现后补全）

| 检查 | 命令 | 结果 |
|---|---|---|
| Spike 报告 | `python scripts/acceptance/vad_gating_spike.py` | `NOT_EXECUTED` |
| 架构门禁 / 后端 / 契约冒烟 / 前端 | 见 [07-testing](../../docs/07-testing/README.md) §2 | `NOT_EXECUTED` |

## 4. 回滚方案

- 关闭 `vad_gating_enabled` 即恢复现状；阶段一无生产代码变更。

## 5. 遗留

- 本地 VAD 模型选型（sherpa-onnx 自带 Silero VAD vs 现有 RMS 阈值 + hangover）由 Spike 决定。
- 门控与「双路独立会话」「30 秒断线环形缓冲」的交互需在阶段二逐项回归。

## 6. Spike 结论（2026-12-12，`M16-BE-003`）

- **有条件推进**：时间映射原型在「引擎时间 = 已送音频时长」假设下误差 0 ms；不做映射直接门控，一小时后时间戳错 13~42 分钟，绝对不可接受。
- **先做独立「时间映射」Issue**（建议 `M17-BE-001`，零行为变化）：共享 mapper + 区间映射 + 漂移 / 跨缺口护栏，并顺带修复腾讯重连后引擎时间归零的既有缺陷。
- **正式条款暂不提**：待按 [SPIKE_REPORT](../progress/2026-12-12/wave-16-vad-gating/SPIKE_REPORT.md) 修订本草案（hangover = clamp(有效句尾窗口 + 200, 600, 1500)、pre-roll 300ms、keep-alive 10s、VAD fail-open、三项护栏、usage 口径、provider 范围）并补真实 Key 标定后再提。
- **Provider 范围**：试点火山 + 百炼 paraformer；Qwen3 realtime 次之；腾讯暂缓。
- **典型节省**（合成 60 分钟）：多人评审 22.3%、单人讲解 17.0%、低活跃 70.4%、高频附和 3.5%。
