# Wave 10 研发计划（v1.4.0：百炼字级时间戳 + 本地 CAM++ 声纹角色分离与持久化 + 多人对话剧本化解释）

- **状态**：`APPROVED`（2026-11-26 人工 CTO 批准启动实施）
- **基线版本**：`v1.3.0`（`develop` `8c3589f` / `main` `7c8cd33`，已完成生产真实链路改造与 WASAPI 生命周期修复）
- **关联裁决草案**：[CCR-003-remote-speaker-diarization-and-scripted-prompt.md](ccr/CCR-003-remote-speaker-diarization-and-scripted-prompt.md)
- **核心目标**：解决远端声卡混音（Loopback）下「多人轮流说话/插话无法区分 A、B、C 角色」与「多人快速问答粘连导致大模型语义解释错乱」两大核心痛点，在不保存任何原始录音文件、不增加任何云端 API 费用的前提下，实现本地 CPU 毫秒级声纹分离、跨会议角色音色记忆与多人剧本化语义解读。

---

## 1. 本波做什么 / 明确不做什么

### In Scope

1. **百炼实时 ASR 字级时间戳提取与断句优化**
   - 解析 `paraformer-realtime-v2` / `fun-asr-realtime` 返回的 `output.sentence.words[]`（`text, begin_time, end_time, punctuation`）并透传至 `ASRTranscriptEvent.words`；
   - 支持可配置 VAD 静音断句阈值（默认 `500ms`，配合标点预测），减少多人交替发言被粘成百字长句的概率；
   - 精确维护每个 `ASRSession` 的流内已发送毫秒偏移与内存 PCM 时间轴的映射关系（妥善处理 `pause/resume` 与断线重连后的时间轴对齐）。
2. **本地 ONNX 句内换人切分 + 阿里 CAM++ 192 维声纹在线聚类**
   - 新增 `SpeakerDiarizationProvider` 抽象与基于 `sherpa-onnx` 的本地 CPU 实现（`pyannote-segmentation-3.0.onnx` + `3dspeaker_speech_campplus_sv_zh-cn_16k-common.onnx`）；
   - `RealtimeService` 为 `loopback` 维护纯内存 **45 秒有界 PCM 时间轴缓冲**（约 1.44 MB，绝不落盘）；
   - 对长句做句内音色突变检测，结合 `words` 字级时间戳在换人边界切分为多条子句（完整支持 `A 先说 → B 插话 → A 继续说` 拆为 3 条独立转写）；
   - 双阈值余弦相似度在线聚类 + 短句（`< 1.0s`）防漂移保护：正常句（`≥ 1.0s`）提取 CAM++ 声纹匹配已有角色或自动创建 `他人 1 / 他人 2 / 他人 3`；极短附和/反问（如“对”、“是吧？”）禁止新建假说话人、禁止污染声纹均值，结合问答轮次启发式归属并标记低置信度。
3. **声纹角色持久化、单句纠偏与隐私清理（Schema v6）**
   - SQLite 幂等迁移至 `SCHEMA_VERSION = 6`：扩展 `speakers`（`meeting_id, is_persistent, embedding_blob, sample_duration_ms`）与 `utterances`（`speaker_confidence`）；
   - 用户点击 `他人 1` 改名为真实角色（如 `产品-周云`）时自动升级为跨会议持久声纹档案，后续新会议自动优先认人；
   - 转写气泡支持**单条切换归属说话人**（修正偶发误判），系统设置页提供「已记忆声纹角色列表」与「一键清空全部声纹」入口。
4. **多人对话剧本化分段、人话解释与纪要 Prompt 升级**
   - `SemanticSegmenter` 将 `speaker_switch_min_chars` 默认优化至 `90` 字，保留短促问答在同一语义段内，并对多说话人段落自动生成 `[角色名]：发言内容` 剧本格式；
   - 升级 `explainer.py`、`asker.py`、`summary.py` 提示词：原生理解多方问答、反问与残留叠音抢话，准确剥离「提问方诉求 / 解答方结论 / 未决争议」，同时严守知识库反幻觉铁律不变。
5. **模型资产自动拉取校验与 Windows NSIS 打包集成**
   - 新增 `scripts/download_diarization_models.py`（固定 SHA-256 校验，支持 ModelScope 国内源 + HuggingFace 镜像）；
   - 更新 `backend/meeting_copilot_backend.spec`、`scripts/build-win-installer.ps1` 与 `scripts/smoke_frozen_backend.py`，确保冻结后端真冒烟覆盖 `sherpa-onnx` 加载与声纹推理。

### Out of Scope

- **不做单通道纯叠音盲源波形分离（Speech Separation，如 `MossFormer2`）**：CPU 实时算力与延迟过高且伪影会降低 ASR 识别率；10%~15% 的完全同时抢话交由大模型对话语义纠偏兜底。
- **不接腾讯会议官方 API / 机器人入会**：严守 SSOT V1 边界。
- **不落盘任何原始 `.wav` / `.pcm` 会议录音**：不支持导出或回听原始人声切片。
- **不做麦克风通道（“我”）的多人分离**：`mic` 通道仍默认对应本机用户「我」（`spk_self`）。

---

## 2. 任务拆分与模块所有权

| Issue | 角色 | 优先级 | 涉及目录 | 依赖 | 核心交付物 |
| --- | --- | --- | --- | --- | --- |
| `M10-BE-001` | Backend | P0 | `backend/app/providers/**`, `scripts/download_diarization_models.py` | `CCR-003` 批准 | DashScope `words` 字级时间戳与 `max_sentence_silence`；`SpeakerDiarizationProvider` 接口与 `sherpa-onnx`（Pyannote + CAM++）实现及单测 |
| `M10-BE-002` | Backend | P0 | `backend/app/storage/**`, `backend/app/domain/realtime/**`, `backend/app/api/**` | `M10-BE-001` | Schema v6 迁移、45s 内存 PCM 时间轴对齐、句内换人切分、`A→B→A` 在线声纹聚类、短句防漂移、单句改归属/声纹管理 API 与 WS 事件 |
| `M10-BE-003` | Backend | P0 | `backend/app/domain/explain/**`, `backend/app/domain/v1enh/**` | `CCR-003` 批准（可与 BE-002 并行） | `SemanticSegmenter` 多角色剧本化拼接与阈值优化；解释/追问/纪要多人混音对话感知 Prompt 与反幻觉回归测试 |
| `M10-FE-001` | Frontend | P0 | `frontend/src/**` | `M10-BE-002` | 多说话人徽标与低置信提示、单条转写点击切换说话人 Popover、会议监控条声纹状态展示、设置页声纹灵敏度与声纹库管理/清空 UI |
| `M10-QA-001` | QA / Release | P0 | `backend/tests/**`, `frontend/tests/**`, `e2e/**`, `backend/*.spec`, `scripts/**`, `docs/**` | BE + FE 完成 | 契约文档同步、双人/三人 `A→B→A` 合成与真实双声纹音频 E2E 测试、PyInstaller 冻结冒烟与真机腾讯会议验收归档 |

### 架构门禁红线核对（`tools/check-architecture.py`）
- `sherpa-onnx` 模型封装严格置于 `backend/app/providers/diarization.py`，禁止 `domain/realtime` 与 `domain/explain` 互相导入；
- 新增 REST 路由仅在 `backend/app/api/routes_realtime.py` 调用 Service 层，严禁直连 SQLite；
- 前端渲染层严禁导入任何 Node/Electron 原生模块。

---

## 3. 执行顺序与质量门禁

```text
CTO 审阅批准 CCR-003 & WAVE_10_PLAN
  → 落盘 14 号增量裁决并同步 docs/03-database & docs/04-api 契约
    → M10-BE-001（ASR 字级时间戳 + sherpa-onnx CAM++ Provider）+ M10-BE-003（剧本化分段与 Prompt）并行
      → M10-BE-002（内存时间轴 + 在线聚类 + Schema v6 + REST/WS）
        → M10-FE-001（转写单句纠偏 + 设置页声纹库管理 + 状态条）
          → M10-QA-001（全量单测 + E2E + 冻结后端冒烟 + 真机腾讯会议多人验收）
            → PR 合入 develop（CI 全绿）→ CTO 授权发版 v1.4.0
```

### 必过门禁与真机验收标准（Definition of Done）
1. `python tools/check-architecture.py`：5/5 规则，0 违规；
2. `pytest backend/tests -q` & `pytest e2e -q`：100% 通过，Linux CI（Python 3.11）与 Windows（Python 3.13）双平台兼容；
3. `npm --prefix frontend run typecheck && npm --prefix frontend test && npm --prefix frontend run build`：全绿；
4. **声纹分离专项验收**：
   - 使用两段不同真实人声组成的 `A → B → A` 连续对话音频，系统自动切分并稳定归属为 `他人 1 → 他人 2 → 他人 1`（第 3 段准确认回 `他人 1`）；
   - 将 `他人 1` 改名为 `产品-周云` 后结束会议，新开第二场会议播放同一人声音，首句（`≥ 1.2s`）自动识别为 `产品-周云`；
   - 插入 `< 0.8s` 短促回应（“对”、“是的”），不会额外分裂出虚假的 `他人 3 / 他人 4`；
   - 单条转写手动切换说话人即时生效并持久化；一键清空声纹后 `embedding_blob` 全部置空；
   - 全程 `%APPDATA%` 数据目录 `.wav/.pcm` 文件数为 `0`。
