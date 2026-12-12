# M16-BE-003 静音门控（VAD Gating）可行性 Spike 报告

- **Issue**：[M16-BE-003](../../../planning/issues/wave-16/M16-BE-003.md) · **草案**：[CCR-011](../../../planning/ccr/CCR-011-vad-gated-asr.md)
- **执行**：Backend（`be003`）· **日期**：2026-12-12
- **工作区**：`F:\chongwu\wt-wave-16`（分支 `feat/wave-16-streaming-export-eval`，基线 `26c6307`）
- **边界**：`backend/app/**` 与 `frontend/**` **零改动**；实验脚本只在 `scripts/acceptance/**`；无网络、无密钥、无真实 provider 会话、**无音频落盘**；未新增依赖
- **结论（TL;DR）**：**有条件推进**。时间映射在「引擎时间 = 已送音频时长」假设下**可做到 0 ms 误差**，但必须先落「分段映射 + 护栏」并用真实 Key 标定三个未知量（引擎时钟语义 / 前视 / 有效句尾窗口）；在此之前**不提 CCR-011 正式条款**，也**不开 gating**。

---

## 0. 复现命令与产物

```powershell
# 工作目录 F:\chongwu\wt-wave-16
$py = 'F:\chongwu\meeting-copilot\backend\.venv\Scripts\python.exe'
& $py scripts\acceptance\vad_gating_spike.py `
    --json planning\progress\2026-12-12\wave-16-vad-gating\spike_metrics.json `
    --markdown planning\progress\2026-12-12\wave-16-vad-gating\spike_summary.md   # exit 0
& $py scripts\acceptance\test_vad_gating_spike.py                                 # 21 tests OK（exit 0）
& $py tools\check-architecture.py                                                 # 5/5 PASS，0 违规
```

| 产物 | 说明 |
|---|---|
| [vad_gating_spike.py](../../../scripts/acceptance/vad_gating_spike.py) | 原型：`SpeechGate` + `EngineTimelineMapper` + 合成会议 / 误差 / 护栏 / 费用 / RMS 校验 |
| [test_vad_gating_spike.py](../../../scripts/acceptance/test_vad_gating_spike.py) | 21 项合成数据单测（映射、门控、护栏、费用公式、RMS、CLI） |
| [spike_summary.md](spike_summary.md) · [spike_metrics.json](spike_metrics.json) | 60 分钟合成会议（seed `20261212`）的指标汇总与原始数据 |
| [unit_tests_result.txt](unit_tests_result.txt) | 单测输出（`Ran 21 tests ... OK`） |

---

## 1. 时间映射：可以，但有三个前提

### 1.1 问题定义

三个 provider 的结果时间都是 `base_ms + 引擎相对毫秒`，`base_ms` 是会话（重连后）首帧的 `timeline_ms`。全量送帧时「引擎相对毫秒 == 会议时间 − base」，所以现状成立；**门控丢帧后引擎时间不再前进，现状公式会按累计门控时长线性漂移**。

### 1.2 原型

- **`SpeechGate.process(timeline_ms, pcm_frame, is_speech) -> list[(timeline_ms, frame)]`**：逐帧决策。语音帧必发；语音结束后继续发 `hangover` 帧静音；关闭期间缓存最近 `pre-roll` 帧，语音出现时按时间顺序补发；关闭超过 `keep-alive` 周期发 1 帧静音保活。**返回的帧都带各自的 `timeline_ms`**。
- **`EngineTimelineMapper`**：每发一帧 `record(len(frame), timeline_ms)`，把「引擎时间 → 会议时间」维护成**分段线性映射**（一段 = 一段连续送帧；门控缺口另起一段），保留全部历史以便二遍精修的迟到结果仍可映射。
  - `to_meeting(engine_ms)` / `to_engine(meeting_ms)`：点映射（越界返回 `clamped=True`）；
  - `map_interval(engine_start, engine_end, snap_tolerance_ms=600)`：**区间映射**——以 `end` 锚定所在段，`start` 若落在该段之前 ≤ 容差内（引擎前视 / 抖动）则**吸附到段首**并计 `snapped_start`，否则判为真实跨缺口并返回 `spans_gap_ms`；
  - `naive_to_meeting(engine_ms)`：现状公式，用作对照。

### 1.3 合成数据结果（60 分钟，毫秒）

| 画像 | 词数 | 区间映射 max / p99 / mean | 点映射 max | 现状公式（naive）max / mean |
|---|---|---|---|---|
| 多人评审讨论 | 6892 | **0 / 0 / 0** | 0 | **802,920**（13.4 分钟）/ 392,063 |
| 单人讲解 | 8779 | 0 / 0 / 0 | 0 | 610,160（10.2 分钟）/ 314,127 |
| 低活跃 / 旁听 | 2427 | 0 / 0 / 0 | 0 | 2,515,280（41.9 分钟）/ 1,270,319 |
| 高频附和 | 7011 | 0 / 0 / 0 | 0 | 127,080（2.1 分钟）/ 62,744 |

- **门控缺口数** 120 ~ 451 段 / 小时，`gate_misses = 0`（语音帧永不丢）。
- 误差边界（评审讨论画像）：

| 场景 | 区间映射 max / p99 | snapped | 点映射 max | naive max |
|---|---|---|---|---|
| 音频时钟、无抖动 | 0 / 0 | 0 | 0 | 802,920 |
| 引擎时间戳抖动 ±30 ms | 30 / 30 | 0 | 30 | 802,915 |
| 引擎前视 200 ms（pre-roll 300） | 200 / 200 | 0 | 200 | 803,120 |
| 引擎前视 500 ms（pre-roll 300） | **8,220** / 500 | 438 | 22,260 | 803,420 |
| 墙钟引擎（假设错误） | 803,106 / 795,800 | 261 | 802,920 | 0 |

### 1.4 结论与前提

1. **在「引擎时间 = 已送音频时长」假设下，映射是精确的（0 ms）**；不引入映射直接开 gating 会让时间戳在一小时后错 13 ~ 42 分钟，绝对不可接受。
2. **抖动**只造成等量误差（±30 ms → ≤ 30 ms），前提是 pre-roll 吸收了 run 起点附近的偏移。
3. **前视（look-ahead）必须 ≤ pre-roll**：pre-roll 300 ms 时 200 ms 前视被完全吸收；500 ms 前视下，run 起点的词会落进上一段，区间映射把多数情况压到 ≤ 500 ms（p99 = 500），但**整词都落在 run 起点之前的词无法挽回**（max 8,220 ms，438 / 6892 词被吸附）。pre-roll 600 ms 时 500 ms 前视重新回到 ≤ 500 ms。
4. **墙钟引擎**（引擎时间按墙钟走）会让音频时钟映射整体失效（≈ 累计门控时长），而现状公式反而正确——**这是必须用真实 Key 排除的假设**，见 §1.5 护栏。

### 1.5 运行时护栏（原型已验证可区分）

| 护栏 | 原理 | 合成数据结果 |
|---|---|---|
| **漂移检测** | 每条 final 计算 `drift = reported_end − 引擎已送音频时长(收包时)`。音频时钟恒 ≤ 0；墙钟引擎 ≈ 累计门控时长 | 音频时钟漂移恒为 **−700 ms**（窗口 500 + 收包延迟 200）；墙钟引擎最大 **802,220 ms**，在会议开始 **17.8 s**（评审）/ 46.3 s（低活跃）/ 59.9 s（高频）/ 82.3 s（讲解）即超过 1000 ms 阈值 |
| **跨缺口检测** | `map_interval` 的 `spans_gap_ms > 0` 表示一条结果跨过了门控缺口（漏断句） | 正常窗口（500 ms）下 **0 次**（评审画像 538 条结果、7 次合并都发生在门未关闭的真实短停顿，与不门控一致）；把服务器窗口设成 2000 ms（模拟参数未生效）时，**整场会议塌成 1 条结果**、最大跨越缺口 10 s |
| **snapped 计数** | `snapped_start` 比例突增 = pre-roll 不足以覆盖前视 | 前视 200 ms 时 0；500 ms 时 438 |

触发任一护栏的处置：**关闭 gating + 强制重连**（现有重连逻辑会重新锚定 `base_ms`），并上抛 `error` 事件。

### 1.6 对声纹 / 分段的影响（错误预算）

[diarizer.py](../../../backend/app/domain/realtime/diarizer.py) 用 `event.start_ms/end_ms` 从 45 秒内存时间轴切片（`process_final` L640、`_classify_chunk` L485），用词中点相对 `event.start_ms` 做 `A→B→A` 切分（L316）。因此：

- **段内均匀偏移 δ**：切分自洽（切片与词时间一起平移），只影响声纹切片边缘（混入邻人语音 / 丢字头），δ ≤ 300 ms 影响有限；
- **段内非均匀偏移**（一条结果跨门控缺口）：切分与归属失真——这正是护栏要拦的；
- **大偏移**（秒级）：切片取到别人语音或落在 45 秒窗口外（空切片 → 退回单角色）。

结论：映射误差必须控制在 **≤ 数百毫秒且段内一致**，本原型在满足前提时满足该预算。

---

## 2. 三 provider 断流 / 出句行为（代码分析，真实行为 `NOT_EXECUTED`）

| Provider（会话类） | 时间戳推导 | 引擎时间计数 | 句尾断句参数 | 逐字时间戳 | 门控下的风险点 |
|---|---|---|---|---|---|
| 百炼 paraformer / fun-asr（`DashScopeRealtimeASRSession`） | `base_ms + begin_time/end_time`（[L721](../../../backend/app/providers/dashscope_asr.py#L721)、[L753](../../../backend/app/providers/dashscope_asr.py#L753)），`base_ms` = 任务首帧 `timeline_ms`（[L605](../../../backend/app/providers/dashscope_asr.py#L605)），重连重置（[L492](../../../backend/app/providers/dashscope_asr.py#L492)） | 无 | `parameters.max_sentence_silence`，clamp 250~1200（[L229](../../../backend/app/providers/dashscope_asr.py#L229)） | `sentence.words[]`（[L744](../../../backend/app/providers/dashscope_asr.py#L744)） | ① 现状公式必然漂移；② 无引擎计数需新增；③ 句尾静音被门控掉则 `sentence_end` 不触发；④ 服务器窗口 > hangover+pre-roll 时跨缺口合并 |
| 百炼 Qwen3 realtime（`DashScopeQwenRealtimeASRSession`） | `base_ms + 引擎相对`（[L1118](../../../backend/app/providers/dashscope_asr.py#L1118)~[L1192](../../../backend/app/providers/dashscope_asr.py#L1192)） | **有**（`_sent_audio_ms`，[L1024](../../../backend/app/providers/dashscope_asr.py#L1024)） | `turn_detection.server_vad.silence_duration_ms`，clamp 250~1200（[L352](../../../backend/app/providers/dashscope_asr.py#L352)） | `words[]`（若返回） | ① partial 的 `end_ms = base + max(_current_utt_start_ms, _sent_audio_ms)` 断流后与会议时间脱节；② `speech_started.audio_start_ms` 是否含前视未验证；③ VAD 阈值固定 0.2 |
| 火山（`VolcengineRealtimeASRSession`） | `base_ms + start_time/end_time`（[L896](../../../backend/app/providers/volcengine_asr.py#L896)、[L952](../../../backend/app/providers/volcengine_asr.py#L952)），`base_ms` = 会话首帧 `timeline_ms`（[L796](../../../backend/app/providers/volcengine_asr.py#L796)），重连重置（[L707](../../../backend/app/providers/volcengine_asr.py#L707)） | 无 | `request.end_window_size`，clamp 300~5000（[L177](../../../backend/app/providers/volcengine_asr.py#L177)；注册表已先 clamp 到 ≤1200） | `utterances[].words[]`（[L938](../../../backend/app/providers/volcengine_asr.py#L938)） | ① **二遍精修终稿迟到**，映射必须保留历史；② 去重键 `(start_ms, text)` 是引擎时间（[L911](../../../backend/app/providers/volcengine_asr.py#L911)），不可与会议时间混用；③ 窗口参数唯一 |
| 腾讯（`TencentRealtimeASRSession`） | **无 base**：`start_time/end_time` 直接当会议时间（[L441](../../../backend/app/providers/tencent_asr.py#L441)）；`send_frame` 丢弃 `timeline_ms`（[L343](../../../backend/app/providers/tencent_asr.py#L343)） | 无 | **无**（仅 `needvad=1`，[L99](../../../backend/app/providers/tencent_asr.py#L99)），窗口为服务端默认、不可配 | 无 words → 声纹无法 `A→B→A` | ① 门控后时间戳立即漂移；② **既有缺陷**：重连后引擎时间归零而代码无锚点，时间戳回退到 0（与门控无关，建议单独 Issue）；③ 句尾窗口未知，hangover 无法推导 |

共同点与共性风险：

- 三个 provider 的**断句都依赖服务端看到足够长的静音**。门控关闭后引擎只「看见」`min(真实停顿, hangover + pre-roll)` 的静音（原型 `evaluate_span_check` 已建模）。
- **空闲超时未知**：门控关闭期间无音频，服务器是否会在 N 秒后断开会话未验证 → 需要 keep-alive。
- **30 秒断线环形缓冲**只缓存通过门控的帧；重连后按序补发并重新锚定 `base_ms`，映射在新会话内继续成立（需在阶段二回归）。
- `pause/resume` 不受影响：暂停时 [service.py](../../../backend/app/domain/realtime/service.py#L667) 不再摄入帧，会议时间轴与引擎时间同时冻结。

**`NOT_EXECUTED`（无真实 Key，未尝试提取）**：引擎时间语义（音频时钟 / 墙钟）、前视与抖动、各 provider 的有效句尾窗口（含腾讯默认）、门控期间空闲超时、计费是否按实际送入音频时长。

---

## 3. 参数建议

### 3.1 尾音窗口 hangover（必须 ≥ 有效句尾窗口）

推导：引擎看到的静音 = `min(G, hangover + pre-roll)`；若 < 有效窗口 W，引擎把两段语音并成一条并跨过门控缺口（§1.5 已复现「整场塌成 1 条」）。因此 `hangover ≥ W + 1 帧`，留余量后建议：

```text
W_eff   = clamp(audio.asr_max_sentence_silence_ms, 250, 1200)      # registry.py L83-87
hangover = clamp(W_eff + 200, 600, 1500)                           # 原型 recommend_hangover_ms()
```

| `asr_max_sentence_silence_ms` | 250 | **500（默认）** | 800 | 1200 |
|---|---|---|---|---|
| 建议 hangover | 600 | **700** | 1000 | 1400 |

- **门控启用前校验**：`hangover_ms < W_eff + 40` 时拒绝启用（fail-closed）；用户改设置后需重新校验。
- **腾讯**（W 未知）：先实测；实测前要么排除腾讯，要么用上限 1500 ms。
- 与节省的权衡（评审画像）：hangover 500 → 24.88%，**700 → 22.30%**，1200 → 16.98%，1400 → 15.18%。

### 3.2 预卷 pre-roll

- 必须 ≥ 引擎前视 + 时间戳抖动（两者都需实测）。证据：pre-roll 0 + 前视 200 ms → 最大误差 8,440 ms；160 ms → 200 ms（249 次吸附）；**300 ms → 200 ms 且 0 吸附**；300 ms + 前视 500 ms → 仍有 8,220 ms 的整词误归属。
- 建议默认 **300 ms**，可配 160 ~ 1000 ms；标定出前视 L 后取 `pre-roll ≥ L + 100`，或在映射时补偿 `+L`。
- 代价（评审画像）：pre-roll 0 → 300 ms 少省 4.55 pp。

### 3.3 保活 keep-alive

- 关闭期间每 **10 s** 发 1 帧静音（原型默认）。开销可忽略（0 ~ 131 帧 / 小时）。
- 若某 provider 文档明确无空闲超时，可按 provider 关闭。

### 3.4 语音判定（VAD）

RMS 阈值在合成 PCM 上的表现（3 分钟片段，噪声底 0.0008，RMS 来源 = 产品 `compute_pcm_rms`）：

| 语音 RMS | 阈值 | 召回 | 起音延迟 max | 尾音延迟 max |
|---|---|---|---|---|
| 0.08 | 0.003 / 0.005 / 0.006 | 100% | 0 | 0 |
| 0.008 | 0.003 | 99.03% | 0 | 40 ms |
| 0.004 | 0.003 | 97.09% | 40 ms | 80 ms |
| **0.002** | 0.003 | **0%** | — | — |

- **固定 RMS 阈值会整段丢掉轻声发言** → 必须 fail-open：阈值取 `max(0.003, 4 × 噪声底估计)`；噪声底 ≥ 阈值一半（无法区分）时**门常开**；并加滞回。
- 阶段二建议改用 **sherpa-onnx 自带 Silero VAD**（依赖已在，模型未随包 → 本次 `NOT_EXECUTED`），RMS 仅作兜底。
- 双路各自独立门控（loopback / mic）。

### 3.5 作用边界与用量口径

门控**只包 `ASRSession.send_frame`**；[ingest_pcm_frame](../../../backend/app/domain/realtime/service.py#L667) 的音量条、60 秒静音提醒、45 秒声纹时间轴、`_channel_timeline_ms`（会议时长）全部仍吃全量帧。阶段二示意（本次未改）：

```python
# ingest_pcm_frame 内，替换 L695-697 的直接 send_frame
for frame_tl, frame in self._gates[channel].process(timeline_ms, pcm_frame, is_speech=...):
    self._sent_audio_ms[channel] += FRAME_DURATION_MS
    await session.send_frame(frame, timeline_ms=frame_tl)
```

- `usage_records.audio_ms` 改为**实际送入时长**（门控关闭时与现状一致，见 [service.py](../../../backend/app/domain/realtime/service.py#L1217)）；`meetings.duration_s` 仍为墙钟时长；页面注明口径。
- `status` 增加诊断字段：gating 是否启用、已门控毫秒、snapped 计数、护栏告警。

---

## 4. 费用下降 A/B（合成 60 分钟，seed `20261212`）

| 画像 | 语音占比 | 全量送帧 | 门控送帧 | 节省 | 开门次数 | keep-alive 帧 |
|---|---|---|---|---|---|---|
| 多人评审讨论 | 62.74% | 3600 s | 2797 s | **22.30%** | 506 | 4 |
| 单人讲解 + 偶尔提问 | 80.20% | 3600 s | 2990 s | 16.95% | 99 | 19 |
| 低活跃 / 旁听 | 22.06% | 3600 s | 1064 s | **70.43%** | 255 | 131 |
| 高频附和 / 抢话 | 63.07% | 3600 s | 3473 s | 3.53% | 757 | 0 |

按 [CCR-008](../../../planning/ccr/CCR-008-usage-pricing-table-refresh.md) 参考单价（¥/音频小时）折算，每小时费用「全量 → 门控」：

| 画像 | 火山 Seed-ASR 1.00 | 百炼 paraformer 0.864 | 百炼 Qwen3 1.188 | 腾讯 3.20 |
|---|---|---|---|---|
| 多人评审讨论 | 1.000 → **0.777** | 0.864 → 0.671 | 1.188 → 0.923 | 3.200 → 2.486 |
| 单人讲解 | 1.000 → 0.831 | 0.864 → 0.718 | 1.188 → 0.987 | 3.200 → 2.658 |
| 低活跃 / 旁听 | 1.000 → **0.296** | 0.864 → 0.255 | 1.188 → 0.351 | 3.200 → 0.946 |
| 高频附和 | 1.000 → 0.965 | 0.864 → 0.833 | 1.188 → 1.146 | 3.200 → 3.087 |

- **前提**：云厂商按**实际送入的音频时长**计费（文档口径如此，未用真实账单验证 → `NOT_EXECUTED`）。
- 节省只来自 **> hangover + pre-roll 的停顿**（默认 1 s 以上）；高频抢话场景几乎无收益。
- 合成画像不等于真实会议；阶段二需用 1 场真实会议做 A/B（同一场会议双路分别全量 / 门控，或上下半场对照）。

---

## 5. 结论

### 5.1 推进 / 放弃 / 仅限部分 provider

**有条件推进**：

- 方案在技术上成立：映射精确（0 ms）、护栏可区分两类致命假设、节省在典型评审会约 20%、低活跃场景可达 70%。
- **但不能直接进入实现**：三个未知量（引擎时钟语义、前视 L、有效句尾窗口 W）与两个未验证项（空闲超时、计费口径）必须先用真实 Key 标定；任一 provider 标定不通过即排除该 provider。
- **Provider 范围建议**：阶段二试点 = 火山（默认、二遍精修）+ 百炼 paraformer；百炼 Qwen3 realtime 次之（已有引擎计数，改动最小）；**腾讯暂缓**（句尾窗口不可配 + 既有锚点缺陷）。

### 5.2 是否需要先做独立的「时间映射」Issue

**需要**。建议 `M17-BE-001`（零行为变化、可独立合并）：

1. 新增共享模块（如 `backend/app/providers/engine_timeline.py`）：`EngineTimelineMapper`（本原型已验证）+ 区间映射 + `snapped / spans_gap / drift` 计数；
2. 三个会话在 `send_frame` 记录 `(len(frame), timeline_ms)`，结果与逐字时间戳改走 `map_interval`；
3. 顺带修复**腾讯重连后时间戳回退**的既有缺陷；
4. 单测覆盖：分段映射、迟到结果、重连重锚、跨缺口、吸附。

### 5.3 是否提 CCR-011 正式条款

**暂不提**。先把草案按本报告修订（hangover 公式与校验、pre-roll 可配、keep-alive、VAD fail-open 规则、三项护栏与处置、usage 口径、provider 范围），并附真实 Key 标定证据后再提交裁决。

### 5.4 阶段二任务拆分建议

| 任务 | 内容 | 前置 |
|---|---|---|
| `M17-BE-001` | 时间映射 + 护栏（零行为变化） | 无 |
| `M17-QA-001` | 真实 Key 标定：引擎时钟语义 / 前视 L / 有效窗口 W / 空闲超时 / 计费口径（逐 provider） | 真实 Key 授权 |
| `M17-BE-002` | `SpeechGate` 接入 `ingest_pcm_frame`（默认关闭）+ 设置项 + 诊断字段 + 用量口径 | `M17-BE-001`、CCR-011 裁决 |
| `M17-BE-003` | Silero VAD（sherpa-onnx）替换 RMS 判定 | 模型分发裁决 |

---

## 6. 遗留与风险

1. `NOT_EXECUTED` 清单见 §2 末与 §4；本报告**没有任何真实 provider 行为结论**。
2. 合成画像与真实会议分布不同，费用数字只用于量级判断。
3. 原型里的 `snap_tolerance_ms=600` 是经验值，标定出 L 后应改为 `L + 抖动 + 余量`。
4. 门控与「双路独立会话」「30 秒断线缓冲」「暂停 / 恢复」的交互需在阶段二逐项回归。
5. 本 Spike 未改任何生产代码；架构门禁 5/5 通过；工作区中 `backend/`、`frontend/` 的改动均来自其他 Wave 16 Worker。
