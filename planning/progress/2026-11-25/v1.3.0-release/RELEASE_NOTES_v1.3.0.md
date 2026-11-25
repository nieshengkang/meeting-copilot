# Meeting Copilot（会议需求评审助手）v1.3.0 发布说明

- **发布版本**：`v1.3.0`（Wave 9：生产化真实链路里程碑版）
- **发布日期**：2026-11-25
- **发布分支**：`main`（由 `develop` 经人工 CTO 批准合入发布）
- **基线演进**：在 `v1.2.1` 之上合入 **PR `#63`** 与 **PR `#64`**，按 [CCR-002](../../../ccr/CCR-002-production-realtime-no-mock-fallback.md) 及 [13 号增量裁决](../../../../docs/01-prd/13-Wave9-生产化真实链路增量裁决-v1.0.md) 完成实时会议链路生产化改造，全面禁止生产环境静默降级为 Mock，并根治 Windows WASAPI 双路采集并发初始化导致的崩溃问题。V1 范围维持不变：仍不接入腾讯会议官方 API / 机器人入会，继续采用本机 Windows WASAPI Loopback（他人）+ 麦克风（我）采集方案。

---

## 1. v1.3.0 核心升级亮点

### 🎙️ 正式启用真实 WASAPI + 真实 ASR + 真实 LLM 生产链路，禁止静默 Mock 降级（PR `#63`）
- **显式运行模式与开关收口**：引入 `MC_RUNTIME_PROFILE=production|development` 与 `MC_REAL_AUDIO_CAPTURE`，桌面打包版与 `start-desktop.bat` 默认启用生产模式（开发调试可运行 `start-desktop.bat --dev`）；移除 `create_app()` 隐式回退默认 `FeatureFlags()` 的逻辑与悬空未使用的 `real_asr_streaming` 开关。
- **启动前原子校验、0 脏记录落库**：生产模式下启动会议显式传 `source_mode="live"`，后端先完成真实采集开关检查、WASAPI 设备探测（含非默认设备严格校验）与真实 ASR 握手，任一条件不满足立即返回结构化错误码（`REAL_CAPTURE_DISABLED` / `PROVIDER_NOT_CONFIGURED` / `AUDIO_DEVICE_UNAVAILABLE` / `PROVIDER_AUTH_FAILED`），绝不静默降级创建 Mock 会议。
- **LLM / Embedding 禁止静默兜底**：生产模式拒绝 `mock-gpt` / `mock-embed` 静默兜底，继续严守知识库出处可点击与无命中反幻觉规则。
- **阿里云百炼实时 ASR 修复与平滑迁移**：补齐 `DashScopeASRProvider` 流式会话参数与暂停/恢复状态同步；引擎选项收敛为受支持的 `paraformer-realtime-v2` 与 `fun-asr-realtime`，自动将历史配置中无效的 `qwen-audio-3.1-asr-flash` 迁移至 `paraformer-realtime-v2`。

### 🛠️ 修复 Windows WASAPI / PortAudio 双路并发崩溃与空读忙等（PR `#63` & `#64`）
- **根治 `0xc0000005` 闪退**：此前同时启动 Loopback 与麦克风采集线程会并发调用 `Pa_Initialize()` / 反复 `pa.terminate()`，导致 `_portaudiowpatch.cp313-win_amd64.pyd` 发生访问违例并拖垮后端。现改为共享 `PyAudio` 实例 + 可重入锁串行化初始化/枚举/探测/开流；单路流关闭仅释放 stream；启动 worker 前调用 `prepare_live_capture()`，FastAPI `lifespan` 在 `realtime_service.shutdown()` 后统一单次 `terminate()`。
- **空读退让防空转**：`DeviceCaptureWorker` 收到空字节读返回时等待 `10ms` 避免 100% CPU/GIL 空转（正常非空 PCM 帧零额外延迟）。

### 🖥️ 生产态前端透明化与启动前置护栏
- **隐藏生产态 Mock 入口**：生产构建自动隐藏设置页「启用演示模式」预设、Mock 服务商/模型入口及引导弹窗演示按钮，保留历史 `mock` 会议查看并显式标注「演示模式数据」，同时保留 `replay`（WAV/JSON 导入回放）能力。
- **细粒度状态徽标与实时链路监控条**：拆分单一「演示模式」徽标，明确区分历史演示数据、ASR 未配置/模拟与 LLM/向量未配置/模拟；会议页顶栏下方新增实时链路监控条，展示音频后端（`WASAPI/Mock`）、ASR 模型、输出回采设备、系统音量百分比及双通道 ASR 连接状态，并在开始按钮前提供可操作的前置条件检查横幅。
- **用户体验**：保留 `tourVersion = 1.2.0`，已看过 `v1.2.0` 产品导览的用户升级本版本后不会重复弹出导览。

---

## 2. 安装与校验说明

1. 从本页 Release Assets 下载 `Meeting-Copilot-Setup-1.3.0-x64.exe` 与 `SHA256SUMS.txt`（已安装旧版可直接覆盖升级，完整保留 `%APPDATA%\Meeting Copilot\` 中的全部本地知识库、配置与历史会话数据）。
2. 建议核对 SHA-256 校验和：
   ```powershell
   Get-FileHash .\Meeting-Copilot-Setup-1.3.0-x64.exe -Algorithm SHA256
   ```
3. **关于 Windows SmartScreen 未签名提示**：首次运行若弹出“Windows 已保护你的电脑”，点击 **“更多信息” → “仍要运行”** 即可。

---

## 3. 发布前验证记录（Mock vs Real 边界明确标注）

| 验证维度 | 边界类型 | 结果 | 实证 |
| :--- | :--- | :--- | :--- |
| **架构静态门禁** | Static AST | **PASS（5/5，0 违规）** | `python tools/check-architecture.py` 5/5 规则 0 违规 |
| **后端单测回归** | Unit / Fake WS + Stub WASAPI | **PASS（200 / 200）** | `pytest backend/tests -q` 全绿（含生产模式与 WASAPI 生命周期专项） |
| **跨进程契约冒烟** | Real Subprocess（开发态 Mock/Replay） | **PASS（23 / 23）** | `pytest e2e -q` 全绿，0 skipped |
| **前端类型、单测与构建** | Vitest + Production Bundle | **PASS（167 / 167）** | `typecheck` 0 错、`vitest run` 36 文件 167 用例全绿、`v1.3.0` 构建通过 |
| **冻结后端真冒烟 & NSIS 打包** | **Real PyInstaller Executable** | **PASS** | `scripts/build-win-installer.ps1` + `smoke_frozen_backend.py` 真冒烟通过，生成 `Meeting-Copilot-Setup-1.3.0-x64.exe` |
| **Windows 真机 WASAPI 双路采集** | **Real Windows Hardware** | **PASS** | 独立进程双路并发 5 秒：`loopback` 123 帧、`mic` 122 帧，`errors: []`，Windows 事件日志 0 新增 `python.exe` APPCRASH |
| **真实桌面端 + 云端 Key 实测** | **Real Desktop + DashScope ASR + Qwen-Plus** | **PASS（Loopback + 云端闭环）** | 会议 `mtg_c8471361bde9`：`source_mode=live`、`status=ended`、`loopback` 6 条真实定稿、5/5 真实解释（遵守无命中反幻觉规则）、2395 字真实纪要；原始音频 0 落盘、SQLite/日志 0 密钥泄露（该次实测未对麦说话，详见 [验收台账](../production-realtime/READINESS_AND_ACCEPTANCE_REPORT.md)） |
| **GitHub Actions CI** | Linux CI Full Matrix | **PASS** | `develop` 提交 `43899e6` 全量 CI（run `45554994027`）全绿 |
