# Wave 10（v1.4.0）验收记录：百炼字级时间戳 + 本地 CAM++ 声纹分离与剧本化解释

- 日期：2026-11-26
- 分支：`feat/wave-10-speaker-diarization-v1.4`
- 依据：`CCR-003`、`planning/WAVE_10_PLAN.md`（均已人工 `APPROVED`）
- 本机：Windows 11 / Python 3.13.14 / CPU ONNX Runtime（无 CUDA）

## 1. 改动与新增文件

### 后端核心

- `backend/app/providers/base.py`：`ASRWordTiming`、`ASRTranscriptEvent.words`、`BoundedPCMFrameBuffer` 时间轴元数据、`SpeakerDiarizationProvider` 抽象。
- `backend/app/providers/dashscope_asr.py`：`max_sentence_silence`、`words[]` 解析、任务基准偏移与重连重放锚定。
- `backend/app/providers/diarization.py`（新增）：sherpa-onnx Pyannote + CAM++ CPU 实现，L2 归一化 192 维向量。
- `backend/app/domain/realtime/diarizer.py`（新增）：45s 内存时间轴、句内 `A→B→A` 切分、双阈值在线聚类、短句防漂移。
- `backend/app/domain/realtime/service.py`：loopback 时间轴接线、多子句落库/广播、声纹状态、单句改归属、声纹清理。
- `backend/app/storage/database.py`：`SCHEMA_VERSION=6` 与幂等 v5→v6 迁移。
- `backend/app/storage/meeting_repo.py`：声纹字段、候选匹配、EMA 更新、改名持久化、单句改归属。
- `backend/app/api/schemas.py`、`backend/app/api/routes_realtime.py`：设置增量字段、单句改归属、声纹列表/清理 API、WS 事件类型。
- `backend/app/main.py`、`backend/app/providers/registry.py`：Provider 注入与 ASR 静音阈值透传。

### 分段 / Prompt

- `backend/app/domain/explain/segmenter.py`：阈值 `30→90`、多说话人剧本格式、单人纯文本兼容。
- `backend/app/domain/explain/explainer.py`、`asker.py`、`backend/app/domain/v1enh/summary.py`：多人对话、抢话与未决争议感知 Prompt；`relation` 反幻觉铁律不变。

### 前端

- `frontend/src/components/meeting/TranscriptPanel.tsx`：多角色颜色、低置信虚线/Tooltip、说话人操作面板（改名、改归已有/新建）。
- `frontend/src/pages/MeetingPage.tsx`：声纹状态监控条、说话人选项加载、单句改归属接线。
- `frontend/src/pages/SettingsPage.tsx`：远端声纹开关、灵敏度滑块、ASR 静音滑块、跨会议声纹列表/删除/一键清空。
- `frontend/src/stores/meetingStore.ts`、`connectionStore.ts`、`services/apiClient.ts`、`services/wsClient.ts`、`types/contract.ts`：API/WS 增量与主窗/悬浮窗同步。

### 脚本 / 打包 / 文档 / 测试

- `scripts/download_diarization_models.py`（新增）：ModelScope/HuggingFace/GitHub 多源、固定 SHA-256、tar.bz2 自动解包。
- `scripts/verify_diarization_real_models.py`（新增）：真实 ONNX `A→B→A` 与余弦/CPU 耗时证据。
- `backend/meeting_copilot_backend.spec`、`scripts/build-win-installer.ps1`、`scripts/smoke_frozen_backend.py`：sherpa 动态库/模型收集、构建前校验下载、冻结冒烟声纹状态。
- `backend/tests/test_wave10_diarization.py`（新增）与既有测试增量；`frontend/tests/wave10DiarizationUx.test.tsx`（新增）。
- `docs/01-prd/14-Wave10-远端多人声纹分离与剧本化解释增量裁决-v1.0.md`（新增）、`AGENTS.md`、`docs/03-database/README.md`、`docs/04-api/01/03/04/05`。
- `backend/pyproject.toml`：`sherpa-onnx==1.13.8`（Python 3.11 Linux / 3.13 Windows 预编译 wheel）。
- `.gitignore`：忽略 `backend/models/`。

> 编号说明：仓库已有 `14-Wave10-跨电脑网络策略增量裁决-v1.0.md`。为不覆盖已批准文档，本次按任务要求新增同前缀的 `14-Wave10-远端多人声纹分离与剧本化解释增量裁决-v1.0.md`，两者并列登记于 `AGENTS.md`。

## 2. Schema v6 与契约核对

### Schema

- `speakers`：新增 `meeting_id TEXT NULL`、`is_persistent INTEGER NOT NULL DEFAULT 0`、`embedding_blob BLOB NULL`、`sample_duration_ms INTEGER NOT NULL DEFAULT 0`。
- `utterances`：新增 `speaker_confidence REAL NOT NULL DEFAULT 1.0`。
- 迁移：`PRAGMA table_info(...)` + `ALTER TABLE`，重复执行幂等；v4/v5 历史数据保留。
- 测试覆盖：`test_schema_v5_to_v6_idempotent_migration_preserves_data`、既有 `test_sqlite_smooth_migration_from_v4_to_v6`。

### REST

- `PATCH /api/v1/meetings/{meeting_id}/utterances/{utterance_id}/speaker`
- `GET /api/v1/speakers?scope=persistent|meeting&meeting_id=...`
- `DELETE /api/v1/speakers/{speaker_id}/voiceprint`
- `DELETE /api/v1/speakers/voiceprints`
- `PATCH /api/v1/speakers/{speaker_id}`：持有声纹时自动 `is_persistent=1`。

### WebSocket

- `status.diarization_backend`: `sherpa_onnx | disabled | unavailable`
- `transcript.final.speaker_confidence`
- `utterance.speaker_updated`
- `speaker.updated`

## 3. 门禁命令与精确结果

| 命令 | 结果 | 日志 |
|---|---|---|
| `.\backend\.venv\Scripts\python.exe tools\check-architecture.py` | PASS，5 条规则，0 violation | `01-architecture.log` |
| `.\backend\.venv\Scripts\python.exe -m pytest backend/tests -q` | `237 passed, 1 warning` | `02-backend-tests.log` |
| `.\backend\.venv\Scripts\python.exe -m pytest e2e -q` | `23 passed` | `03-e2e.log` |
| `npm --prefix frontend run typecheck` | exit 0 | `04-frontend-typecheck.log` |
| `npm --prefix frontend test` | `40 files / 179 tests passed` | `05-frontend-tests.log` |
| `npm --prefix frontend run build` | exit 0（renderer + electron） | `06-frontend-build.log` |
| `.\backend\.venv\Scripts\python.exe scripts\download_diarization_models.py` | 两模型 SHA-256 verified | `07-model-download-check.log` |
| PyInstaller `meeting_copilot_backend.spec` | Build complete | `09-pyinstaller-build.log` |
| `scripts/smoke_frozen_backend.py` | 全部 PASS（含 `diarization_backend=sherpa_onnx`） | `10-frozen-smoke.log` |

架构门禁明细：
```text
[PASS] NO_WILDCARD_BIND: checked 65 file(s), 0 violation(s)
[PASS] NO_CROSS_DOMAIN_IMPORT: checked 24 file(s), 0 violation(s)
[PASS] NO_API_DIRECT_SQLITE: checked 12 file(s), 0 violation(s)
[PASS] NO_PROVIDER_IMPORT_API: checked 11 file(s), 0 violation(s)
[PASS] NO_RENDERER_NODE_IMPORT: checked 62 file(s), 0 violation(s)
Architecture gate PASSED: 5 checked rule(s), 0 skipped, 0 violations.
```

## 4. 真实 ONNX 模型实测（本机 Windows / CPU）

命令：
```powershell
.\backend\.venv\Scripts\python.exe scripts\verify_diarization_real_models.py
```

模型：
- Pyannote segmentation：`220ad67ca923bef2fa91f2390c786097bf305bceb5e261d4af67b38e938e1079`
- CAM++：`e6af4d4c444f3dab01d991bb9b7d5af98eb979e329f6c8880a19d5553561ed25`
- embedding 维度：`192`

`A→B→A` 结果（真实公开四人中文样本的干净单人片段拼接）：

| 拼接时长 | Pyannote turn 标签序列 | 是否检出 A→B→A | 耗时 |
|---|---|---|---|
| `4.92s` | `1 → 2 → 1` | 是 | `52.7ms`（模型已热） |
| `10.36s` | `0 → 1 → 0` | 是 | `381.3ms` |

CAM++ 余弦相似度：
- 同一人 `A vs A2`：`0.776215`
- 不同人 `A vs B`：`0.205079`
- 不同人 `A2 vs B`：`0.185008`

CPU 耗时：
- 首次 embedding（含模型加载）：`1607.4ms`
- 后续 embedding：`61.8ms` / `51.6ms`
- `A→B→A` 分段：`381.3ms`（10.36s）/ `52.7ms`（4.92s）

## 5. 隐私与边界

- `%APPDATA%\Meeting Copilot` 下 `.wav/.pcm` 计数：`0`（`11-no-raw-audio-check.log`）。
- 声纹切片仅存在于 45s 有界内存时间轴；`pause/stop` 清空。
- SQLite 仅保存 192 维归一化浮点向量，支持单角色与一键清空。
- **Mock 边界**：`237` 个后端测试与 `23` 个 e2e 使用 Mock/Fake ASR、Fake Diarization Provider 或 Mock Audio，不代表真实百炼/腾讯会议联调。
- **Real 边界**：真实 ONNX 推理使用公开中文四人样本验证；未使用真实百炼 API Key，未进行真实腾讯会议多人真机验收（需人工 CTO 环境）。
- 冻结后端冒烟使用真实 WASAPI 设备枚举与真实 sherpa 模型文件检查，但不录制真实会议音频。

## 6. 剩余风险

1. **极短句内换人**：算法从 `1.8s` 起尝试 Pyannote 切分；实际 4.92s 样本已稳定，但 1.8~2.5s 的极短重叠抢话仍可能保留为单条（符合“残留抢话交由大模型语义纠偏”的设计边界）。
2. **静音/纯音乐段**：无声纹信息时回退 `spk_other` 或上一角色并标记低置信，不创建假角色。
3. **同名持久角色**：改名时若与已有持久角色同名，当前不会自动合并声纹；需要人工确认，后续可增补显式合并 API。
4. **ModelScope 资产**：脚本优先尝试 ModelScope，但当前确认可下载的精确 ONNX 资产来自 HuggingFace/GitHub Release；脚本对最终字节做固定 SHA-256 校验后才使用。
5. **真机腾讯会议**：仍需人工按 WAVE_10_PLAN §3 执行双人/三人真实会议验收。

---

## 7. 独立审查与加固补丁（2026-11-26 Reviewer 复验）

在独立代码审计、Linux CI 无本地模型模拟（`MC_DIARIZATION_MODELS_DIR` 空目录）及本机真实 Windows WASAPI + ONNX 复验中，发现并同步修补了 4 处边界问题：

1. **修复空闲扬声器下阻塞式 `stream.read()` 挂起导致停止时 `AUDIOSES.DLL` `0xc0000005` 崩溃**（`backend/app/providers/audio_wasapi.py`）：
   - 当 Windows 扬声器完全空闲（无程序播放声音）时，PortAudio 阻塞 `read_stream` 不会返回，导致 `stop(timeout=2.0)` 超时后 `shutdown()` 调用 `close()` 引发 `AUDIOSES.DLL` 访问违例，且空闲期间 60s 静音告警与 DashScope 保活帧停摆；
   - 真实 `pyaudiowpatch` 切换为非阻塞 `stream_callback` + 40ms 有界队列（空闲扬声器自动产出 40ms 静音保活帧，设备失效检查 `is_active()`），并在采集线程与探测入口包裹 `_win32_com_scope()`（`CoInitializeEx` MTA）；实测空闲扬声器下双路 3 秒采集 `loopback=73, mic=73`，停止+释放耗时 `96.9ms`，Windows 事件日志 `0` 新增崩溃。
2. **修复 `list_speakers` 在 `scope="meeting"` / 指定 `meeting_id` 下的转正角色漏查**（`backend/app/storage/meeting_repo.py`）：
   - 角色改名转正（`is_persistent=1, meeting_id=NULL`）或跨会议持久角色在本场命中后，仅查 `meeting_id = ?` 会漏掉本场已发言角色；现已合并 `utterances.speaker_id` 子查询。
3. **统一单句「新建参会人 + 绑定声纹」的持久化提升语义**（`backend/app/domain/realtime/service.py`）：
   - 通过 `new_speaker_name` + `rebind_voiceprint=True` 成功提取绑定声纹后，自动提升 `is_persistent=True`，与 `rename_speaker` 行为保持一致。
4. **修复 `MeetingPage.tsx` 会中新增远端说话人后下拉选项未即时刷新的问题**（`frontend/src/pages/MeetingPage.tsx`）：
   - 监听 `utterances` 中角色集合变化自动重拉 `listSpeakers` 并与当前转写列表角色实时合并，确保 `他人 1 / 他人 2` 刚出现即可在「仅将本句改归」菜单中选择。
5. **复验结果**：后端测试增至 `239 passed`（含无模型 CI 模拟全绿）、`e2e` `23 passed`、前端 `40 files / 179 passed` + 构建通过、架构门禁 `5/5 PASS (0 violations)`。
