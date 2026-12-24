# M21-QA-002 — Windows 11 安装版 `v1.13.0` 真机验收报告

- **日期**：`2026-12-23`
- **任务卡**：[M21-QA-002](../../../../issues/wave-21/M21-QA-002.md)
- **矩阵总表**：[REAL_ACCEPTANCE_MATRIX.md](REAL_ACCEPTANCE_MATRIX.md)
- **结论**：**有条件完成实测 / 暂不建议整卡标为通过**（核心实时采集、双窗并发、安装版 MCP + 真实 Claude CLI 握手、退出清理与重启重置均已真机验证通过；但实测捕获 **2 项 P1 缺陷**、**1 项引用校验提示过严**、**1 项导览弹窗层级遮挡** 以及 **端到端 TTFT P90 超出 PRD G1 `5s` 门槛**，且物理人声入麦、OS 级断网/托盘快捷键与 `OD-041`/`OD-042` 仍未执行）。

---

## 1. 测试环境与隔离安全边界

- **操作系统**：`Microsoft Windows 11 家庭版` `10.0.26200`（Build `26200`）
- **安装包**：`F:\meeting-copilot\Meeting Copilot\Meeting Copilot.exe`（`FileVersion: 1.13.0`，`AuthenticodeSignature: NotSigned`）
- **自动更新配置**：`resources\app-update.yml` → `provider: generic`, `url: ''`（未配置，fail-closed）
- **音频硬件（WASAPI）**：
  - 默认输出（Loopback）：`Realtek HD Audio 2nd output (Realtek(R) Audio) [Loopback]`（`48000 Hz / 2ch`）
  - 默认输入（Mic）：`麦克风 (Realtek(R) Audio)`（`48000 Hz / 2ch`）
- **真实云端服务**：
  - ASR：`volcengine` / `seedasr_twopass`（`hotwords_enabled: true`）
  - LLM：`qwen-plus`（`dashscope.aliyuncs.com/compatible-mode/v1`）
  - Embedding：`text-embedding-v4`（`dashscope.aliyuncs.com/compatible-mode/v1`）
  - 网络策略：`auto`
- **隔离与保密保证**：
  - 全程使用临时 `--user-data-dir` / `MC_DATA_DIR`（`%TEMP%\mc-qa002-*`），结束时已确认目录完全删除（`temp_root exists=False`）；
  - 仅临时拷贝 `secrets.enc` 与 Electron 34 `Local State` 密文文件供产品自身 `safeStorage` 在内存中解密，脚本未解密或输出任何密钥/Token；
  - 正式运行实例 `Meeting Copilot.exe`（`PID 26080`）与 `meeting-copilot-backend.exe`（`PID 45508`）全程未触碰，验收后核查 `Responding = True`；
  - 证据目录文本/JSON 脱敏扫描：**`0` 敏感命中**。

---

## 2. 通过项（REAL 实测）

1. **安装版冻结后端冒烟（12/12 PASS）**：`scripts\smoke_frozen_backend.py` 对已安装 `meeting-copilot-backend.exe` 实测 `version=1.13.0`、`wasapi`、`sherpa_onnx`、`.docx/.pdf/.xlsx`、全格式导出与 `401`、火山/百炼配置、用量接口全部通过。
2. **真实 WASAPI 双路并发 + TTS**：[wasapi_hardware_probe.json](wasapi_hardware_probe.json) 显示并发打开 `loopback`（`117` 帧，`88` 非零，`max_rms=0.3911`）与 `mic`（`205` 帧）均零报错且均为 `1280` B/40ms。
3. **安装版 MCP 启动器 + 真实 Claude CLI 握手（Temp DB）**：[mcp_installed_and_claude_evidence.json](mcp_installed_and_claude_evidence.json) 显示：
   - 直接 stdio 启动 `resources\meeting-copilot-mcp.cmd`：`protocol_version="2025-06-18"`、`8/8` 工具、`search_kb` 返回 `is_mock: true`（`2` 命中）、`sentinel_leaked: false`、`exit_code: 0`；
   - 真实 `claude` CLI（`--strict-mcp-config`）成功连接并准确读取合成会议标题 `M21-QA-002 订单超时取消评审`、纪要标题 `订单超时取消评审纪要` 与 `search_kb` 结果；
   - `meeting_copilot.db` SHA256（`acf36c1f…67876a`）与 mtime 全程未变（严格只读）。
   - *注*：JSON 中 `list_meetings`/`get_transcript`/`search_meetings` 辅助计数字段为 `0` 系脚本误读 `items` 键名所致（工具实际返回 `meetings`/`utterances`/`hits`），不影响 `ok` 与 `claude` CLI 实际读数。
4. **桌面端主窗/悬浮窗统一授权与外发披露**：主窗（[02-consent-modal.png](02-consent-modal.png)）与悬浮窗（[03-floating-window.png](03-floating-window.png)）均路由至主窗授权弹窗并披露真实云端目标，取消后会议数保持 `0`；主窗就绪界面见 [01-main-ready.png](01-main-ready.png)。
5. **暂停/恢复、双窗并发与停录末句**：
   - 暂停期间播放 TTS 转写保持 `5` 句，恢复后新增至 `6` 句；
   - 双窗并发：悬浮窗同步 `6` 张卡片、标重点成功，快问调用真实 `qwen-plus` 准确回答 `60` 分钟并附 `2` 条引用；
   - 停录二次确认取消后保持 `listening`；确认后 `8/8` 句按时间单调落库（含末句决策「下周五/回归验证」与结束句）；`transcript_srt/vtt/txt/md` 导出全部 `200`。
6. **连续两场隔离、托盘隐藏、退出清理与重启重置**：
   - 第二场会议（`mtg_426e1fd152c4`）同会话不再重弹授权，且无 Meeting 1 内容串入；
   - 关主窗后进程保留在托盘；优雅退出日志完整记录 `App quit intent confirmed → cleanup started → cleanup complete`，隔离 Electron/后端 PID（`9264/21984/23984/36944/49604/48728`）与端口 `64064` 全部清空，日志零密钥泄漏；
   - 退出后单独复测 `WasapiAudioCaptureProvider` 重开 `loopback` 与 `mic` 均立即返回 `OK`（注：`desktop_e2e_real_evidence.json` 内 `wasapi_reopen_after_quit_ok: false` 仅因脚本漏传关键字参数）；
   - 重启后历史保留 `2` 场会议，且重新点击开始时正确再次弹出隐私授权弹窗（未跨重启持久化同意）。

---

## 3. 真机实测发现的问题（需后续单开修复卡，本任务未改代码）

1. **`P1` 火山豆包 `seedasr_twopass` 静音超时断流 `45000081`**：
   - 3 分钟会议内触发 **10 次** `45000081`（loopback 9 次、mic 1 次）及 `ASR_RECONNECTING: Volcengine ASR receive closed: ConnectionClosedOK`，UI 顶部反复弹出红条（[04-live-meeting.png](04-live-meeting.png)），详见 [desktop_e2e_real_evidence.json](desktop_e2e_real_evidence.json) `ws_error_events`。
   - **根因线索**：停顿/静音期间未持续向火山会话发送保活静音帧，云端主动结束会话；重连后可恢复转写，但体验受损且有丢首字风险。
2. **`P1` 结束确认后未自动生成纪要**：
   - 勾选 `auto-summary-checkbox` 并点击确认结束后等待 `75s`，`GET /api/v1/meetings/mtg_0f7a611f729d/summary` 仍返回 `404`（导致 `summary` 三种导出 `404`），历史页显示「该会议尚未生成会议纪要」（[06-history-summary.png](06-history-summary.png)）。需单独排查 `handleConfirmStopMeeting` 自动生纪要触发路径与后端日志。
3. **`P1` 真实 `qwen-plus` 合法引用被标注 `（引用校验未通过，待核对）`**：
   - [04-live-meeting.png](04-live-meeting.png) 中，准确引用 `订单超时自动取消需求-V2.0.md` 规则的 3 段正文均被追加该提示（下方引用卡片正常展示）。需复核 `evidence.py` 对 `qwen-plus` 改写/复述文本的校验策略是否过严。
4. **`P2` 新版本首次导览弹窗遮挡隐私授权弹窗**：
   - 首次运行（未点跳过导览前），`产品导览 · 第 1 / 6 页 (v1.13.0)` z-index 高于 `PrivacyConsentModal`，视觉上遮住授权弹窗正文。
5. **AC-2 端到端实时 TTFT（`segment.created → 首个有效 explain.delta`）**：
   - `8/8` 成功（`0` 失败、`0` Mock），4 区块格式服从率 **`100%`**，首区块均为 `talk`；
   - 样本（ms）：`[5339.6, 4534.8, 6011.7, 4553.8, 4459.9, 4272.1, 4866.7, 4876.9]`；
   - **`P50 = 4,710.2 ms`**、**`P90 = 5,541.2 ms`**、**`max = 6,011.7 ms`** → **`prd_g1_p90_le_5000ms = false`**（含远端 `text-embedding-v4` 检索耗时 ~`2.2s` + `qwen-plus` TTFT ~`2.5s`）。

---

## 4. 未执行与暂缓项（Anti-Fake 披露）

- **真人对着物理麦克风发声（晚开麦实效）**：无真人发声，`mic` 声道仅验证无错开启与静音并发；
- **OS 级 6 个全局快捷键与托盘菜单点击**：因正式实例 `PID 26080` 已占用快捷键，隔离实例正确上报 `conflict: true`，未发送 OS 按键以免干扰正式实例；
- **OS 级断网/弱网恢复**：未执行；
- **悬浮窗实时运行截图（`05-dual-window-floating.png`）**：CDP 截屏 `10s` 超时未落盘（DOM 与 REST 数据已实测通过）；
- **自动更新（`OD-041`）与代码签名（`OD-042`）**：外部依赖未决，维持 `NOT_EXECUTED`；
- **腾讯 ASR 时间语义标定**：按 2026-12-23 CTO 决定暂缓（`DEFERRED / NOT_EXECUTED`）。

---

## 5. 证据文件清单

- [REAL_ACCEPTANCE_MATRIX.md](REAL_ACCEPTANCE_MATRIX.md)
- [wasapi_hardware_probe.json](wasapi_hardware_probe.json)
- [mcp_installed_and_claude_evidence.json](mcp_installed_and_claude_evidence.json)
- [desktop_e2e_real_evidence.json](desktop_e2e_real_evidence.json)
- 截图：[01-main-ready.png](01-main-ready.png) · [02-consent-modal.png](02-consent-modal.png) · [03-floating-window.png](03-floating-window.png) · [04-live-meeting.png](04-live-meeting.png) · [06-history-summary.png](06-history-summary.png)

---

## 6. 后续修复复验索引（`fix/v1.13.1-real-acceptance-p1`）

- 上述 3 项 P1 缺陷（#1 火山 `45000081` 断流、#2 自动纪要未生成、#3 合法引用误标「待核对」）已在分支 `fix/v1.13.1-real-acceptance-p1`（PR `#131` → `develop@897fdcf`）完成根因定位与修复，并通过全部 7 项自动化门禁及源码态复验，详见 [v1.13.1-real-acceptance-fixes/ACCEPTANCE_REPORT.md](../../v1.13.1-real-acceptance-fixes/ACCEPTANCE_REPORT.md)。
- **2026-12-24 打包 `.exe` 抽检**：`v1.13.1` 新打包 `Meeting Copilot.exe`（内置 PyInstaller 后端）已完成真实 WASAPI + 真云端 3 项修复抽检（**3/3 `PASS`**）与内置 MCP 握手验证，详见 [RELEASE_NOTES_v1.13.1.md](../../../2026-12-24/v1.13.1-release/RELEASE_NOTES_v1.13.1.md) 与 [packaged_exe_spotcheck_evidence.json](../../../2026-12-24/v1.13.1-release/packaged_exe_spotcheck_evidence.json)。
- **2026-12-24 安装版 `v1.13.1` 全量补验**：用户覆盖升级 `F:\meeting-copilot\Meeting Copilot\Meeting Copilot.exe` 至 `1.13.1` 后完成补验（升级日志健康、冻结冒烟 `12/12`、安装版 MCP `8/8` + 真实 `claude.exe` CLI、`6/6` 热键无冲突注册、悬浮窗 `WDA_MONITOR` 防捕获与截图、Fix 1/2/3 全通过、CDP 离线重连零重复、TTFT `n=5` `P90=4,918.7 ms`、桌面 PDF 导出 `3` 页 `0` 缺章、托盘保活与退出硬件释放），详见 [REAL_ACCEPTANCE_V1131_REPORT.md](../../../2026-12-24/wave-21-real/REAL_ACCEPTANCE_V1131_REPORT.md)。
- *Anti-Fake 边界*：本报告记录的 `v1.13.0` 安装版实测结论原样保留不覆盖；`M21-QA-002` 剩余真人入麦、OS 按键触发/宿主机断网、导览 `z-index=60` 及 `OD-041`/`OD-042` 仍未关闭，保持 `READY`。
