# Meeting Copilot 生产化真实链路改造与验收台账（2026-11-25）

- **分支**：`feat/production-realtime-no-mock-fallback`
- **关联裁决与契约**：
  - [13-Wave9-生产化真实链路增量裁决-v1.0.md](../../../../docs/01-prd/13-Wave9-生产化真实链路增量裁决-v1.0.md)
  - [CCR-002-production-realtime-no-mock-fallback.md](../../../ccr/CCR-002-production-realtime-no-mock-fallback.md)
- **当前验收状态**：`REAL_DESKTOP_LOOPBACK_AND_CLOUD_VERIFIED / MIC_SPOKEN_UTTERANCE_OPTIONAL_RECHECK`
  > **Anti-Fake 声明**：本报告严格区分自动化测试、Windows 真实 WASAPI 双路采集验证与真实桌面端+云端 Key 实测。截至 `2026-11-25 13:09`，已完成独立进程 5 秒真实 WASAPI 双路采集（`loopback` 123 帧、`mic` 122 帧，0 错误，0 APPCRASH）以及桌面端真实会议 `mtg_c8471361bde9`（`source_mode=live`、`status=ended`、`loopback` 6 条实时转写、通义千问 Plus 5 段真实解释与 2395 字真实纪要、`no_raw_audio_persisted=true`、`no_sqlite_secret_leaks=true`）。该次桌面端实测未对着麦克风说话（`mic` 转写 0 条），因此 `hardware_and_privacy_probe.json` 中 `full_live_meeting_e2e_verified` 如实保留 `false`，如需双路均留存桌面转写记录，可在会议中对麦说一句后再重跑校验脚本。

---

## 1. 已完成的生产化闭环改动清单

1. **后端显式运行模式与开关清理**：
   - `RuntimeConfig` 新增 `MC_RUNTIME_PROFILE=production|development` 与 `MC_REAL_AUDIO_CAPTURE` 覆盖项；
   - `FeatureFlags` 移除悬空未使用的 `real_asr_streaming`、`auto_reconnect_upload`，由 `RuntimeConfig` 显式派生 `mock_providers` 与 `real_audio_capture`（消除 `create_app()` 隐式回退默认 `FeatureFlags()` 的行为）。
2. **禁止生产静默降级与原子启动校验**：
   - `ProviderRegistry` 在 `production` 模式下拒绝 `mock` ASR、`mock-gpt`、`mock-embed`（统一返回 `400 PROVIDER_NOT_CONFIGURED`，同时允许冷启动读取设置页及使用 `ollama` 真实本地模型）；
   - `RealtimeService._start_live_or_mock_locked()` 改为**先完成真实校验与握手、再写库创建会议**：任一环节不满足分别返回 `REAL_CAPTURE_DISABLED`、`PROVIDER_NOT_CONFIGURED`、`PROVIDER_AUTH_FAILED`、`PROVIDER_UNREACHABLE`、`AUDIO_DEVICE_UNAVAILABLE`，**0 脏记录落库、绝不静默降级为 Mock 会议**；
   - `WasapiAudioCaptureProvider` 新增 `probe_live_device()`，修复了指定非 `"default"` 设备失效时静默回退系统默认设备的漏洞。
3. **DashScope 实时 ASR 修复与历史脏配置纠偏**：
   - 修复 `DashScopeASRProvider.create_session()` 缺失 `emit_frame_transcripts` 导致真实流式启动必抛 `TypeError` 的隐藏 Bug；
   - 补齐 `DashScopeRealtimeASRSession` 的 `pause()` / `resume()` 状态同步与启动期鉴权错误结构化映射；
   - 将受支持百炼实时模型收敛为 `paraformer-realtime-v2` 与 `fun-asr-realtime`，并将本机数据库中遗留的无效值 `qwen-audio-3.1-asr-flash` 平滑纠偏为 `paraformer-realtime-v2`。
4. **WASAPI / PortAudio 生命周期崩溃修复**：
   - 修复双路采集并发创建 `PyAudio()` / 反复 `pa.terminate()` 导致的 `_portaudiowpatch.cp313-win_amd64.pyd` `0xc0000005` 崩溃问题；
   - `WasapiAudioCaptureProvider` 统一维护共享 `self._pa`、可重入锁 `self._pa_lock` 与 `_open_streams` 集合，设备枚举/探测/开流复用共享实例且将 `_ensure_pyaudio()` 纳入锁保护；单流关闭只关闭 stream，`shutdown()` 在 `RealtimeService.shutdown()` 之后统一关闭全部流并单次 `pa.terminate()`。
5. **Electron 启动注入与前端状态透明化**：
   - `start-desktop.bat` 与打包版桌面端默认启用 `MC_RUNTIME_PROFILE=production`（支持 `start-desktop.bat --dev` 切回开发调试模式）；
   - 生产模式隐藏设置页「启用演示模式」预设、Mock 模型添加按钮、Mock 服务商下拉项以及首次引导弹窗「先用演示模式体验」入口；
   - 拆分顶栏/底栏模糊徽标，明确区分：`演示模式数据`（`source_mode=mock`）、`语音识别待配置/模拟`、`模型待配置/部分模拟（LLM/向量）`；
   - 会议页新增实时链路状态条（展示音频后端 `WASAPI/Mock`、ASR 服务商、输出回采设备、系统音量百分比、双通道 ASR 连接状态）及开始按钮前置条件拦截横幅；
   - 历史纪要页保留历史 `mock` 会议并显式标注 `演示模式数据`。

---

## 2. 已执行验证证据（Mock vs Real 边界明确标注）

| 验证项 | 命令 | 边界类型 | 结果 |
|---|---|---|---|
| 架构红线门禁 | `python tools/check-architecture.py` | Static AST | **PASS**（5 规则 0 违规） |
| 后端 WASAPI 生命周期专项单测 | `pytest backend/tests/test_audio_wasapi_lifecycle.py` | Unit / Stub PyAudio | **PASS**（2 passed） |
| 后端全量单测（含生产模式与生命周期） | `pytest backend/tests` | Unit / Fake WS + Stub WASAPI | **PASS**（200 passed） |
| 跨进程契约与全栈冒烟 | `pytest e2e` | Real Subprocess（开发态 Mock/Replay） | **PASS**（23 passed, 0 skipped） |
| 前端类型检查（Renderer + Electron） | `npm --prefix frontend run typecheck` | TypeScript | **PASS**（0 error） |
| 前端全量单测（含生产前置检查专项） | `npm --prefix frontend test` | Vitest / RTL | **PASS**（36 files / 167 passed） |
| 前端与桌面主进程生产构建 | `npm --prefix frontend run build` | Production Bundle | **PASS** |
| 独立进程 5 秒真实 WASAPI 双路采集验证 | 独立 Python 进程 `WasapiAudioCaptureProvider` 双路 5s | **Real Windows Hardware（双路并发）** | **PASS**（`loopback: 123 帧 / ~24.6fps`，`mic: 122 帧 / ~24.4fps`，`errors: []`，0 新增 WER APPCRASH） |
| 桌面端真机实测 + 真实云端 Key（`start-desktop.bat`） | 启动生产构建桌面端并完成真实会议 `mtg_c8471361bde9` | **Real Desktop + Real WASAPI + Real DashScope ASR + Real Qwen-Plus** | **PASS（Loopback + 云端闭环）**（`source_mode=live`，`status=ended`，`duration_s=59`，`loopback` 6 条定稿，5/5 真实解释含反幻觉规则，1 份 2395 字真实纪要；该次未对麦说话，`mic` 0 条；0 新增 APPCRASH） |
| Windows 真机落库与隐私自动复核 | `python scripts/verify_windows_live_readiness.py` | **Real Windows Hardware + Real AppData DB** | **PASS（硬件与隐私）**（`backend=wasapi, is_mock=False`，`no_raw_audio_persisted=true`，`no_sqlite_secret_leaks=true`，桌面日志 `sk-*` 命中 0 次，详见同目录 `hardware_and_privacy_probe.json`） |

---

## 3. 人工真机实测核对状态

- [x] **步骤 1（连通性与生产守卫）**：桌面端 `MC_RUNTIME_PROFILE=production` 正常启动，无演示模式误触入口；音频后端显示 `WASAPI`，ASR 为阿里云百炼 `paraformer-realtime-v2`，LLM 为通义千问 Plus；
- [x] **步骤 2a（系统输出回采与实时转写）**：`mtg_c8471361bde9` 稳定监听 59 秒无崩溃，产出 6 条 `channel=loopback`（他人声卡）真实 `transcript.final`；
- [ ] **步骤 2b（桌面端对着麦克风说话转写）**：独立 5 秒 WASAPI 硬件双路已验证 `mic` 采集 122 帧且双通道 ASR 均显示 `已连接`，但 `mtg_c8471361bde9` 期间未对麦说话（`mic` 0 条定稿）；如需 `full_live_meeting_e2e_verified: true`，可在一次会议内顺带对麦说一句后重跑 `scripts/verify_windows_live_readiness.py`；
- [x] **步骤 3（人话解释与反幻觉）**：产出 5/5 真实千问解释（`is_mock=0`），无直接命中时严格输出「知识库中未找到相关内容」并附参考文档出处；
- [x] **步骤 4（结束落库与自动纪要）**：结束会议正常落库 `status=ended`，后台自动生成 `qwen / qwen-plus` 真实纪要（`is_mock=0`，2395 字符）；
- [x] **步骤 5（隐私、零音频落盘与零崩溃复核）**：`no_raw_audio_persisted=true`、`no_sqlite_secret_leaks=true`、日志 0 明文密钥、Windows 事件日志 0 新增 `python.exe` APPCRASH。
