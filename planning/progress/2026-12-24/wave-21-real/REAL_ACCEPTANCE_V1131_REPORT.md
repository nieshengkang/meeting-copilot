# M21-QA-002 — Windows 11 安装版 `v1.13.1` 真机补验报告

- **日期**：`2026-12-24`
- **任务卡**：[M21-QA-002](../../../issues/wave-21/M21-QA-002.md)（保持 **`READY`**，诚实披露未关闭外部/人工缺口）
- **基线提交**：`main@ed68d16`（tag `v1.13.1`）/ `develop@e19a278` / [GitHub Release v1.13.1 Latest](https://github.com/nieshengkang/meeting-copilot/releases/tag/v1.13.1)
- **被测安装包**：`F:\meeting-copilot\Meeting Copilot\Meeting Copilot.exe`（`FileVersion: 1.13.1`、`ProductVersion: 1.13.1.0`、`AuthenticodeSignature: NotSigned`、`app-update.yml url: ''`）
- **前置 `v1.13.0` 安装版报告（保留原文不覆盖）**：[REAL_ACCEPTANCE_REPORT.md](../../2026-12-23/wave-21/real/REAL_ACCEPTANCE_REPORT.md) · [REAL_ACCEPTANCE_MATRIX.md](../../2026-12-23/wave-21/real/REAL_ACCEPTANCE_MATRIX.md)

---

## 1. 环境与隔离安全边界

- **操作系统**：`Microsoft Windows 11 家庭版` `10.0.26200`
- **音频设备（WASAPI）**：
  - Loopback：`Realtek HD Audio 2nd output (Realtek(R) Audio) [Loopback]`
  - Mic：`麦克风 (Realtek(R) Audio)`
- **真实云端配置**：
  - ASR：`volcengine / seedasr_twopass`（`hotwords_enabled: true`）
  - LLM：`qwen-plus`（`dashscope.aliyuncs.com`）
  - Embedding：`text-embedding-v4`（`dashscope.aliyuncs.com`）
  - 网络模式：`auto`
- **零污染与零泄漏保证**：
  - 覆盖升级后正式实例启动日志核验通过（`version=1.13.1`、`Runtime secrets synced to memory`、`Auto-update disabled`），临时关闭空闲实例后再执行隔离测试；
  - 桌面全流程使用独立 `--user-data-dir` 与 `MC_DATA_DIR`（`%TEMP%\mc-qa002-v1131-*`，结束已删除 `temp_root exists=False`），仅只读拷贝 `secrets.enc` 与 `Local State` 密文；
  - 正式库 `%APPDATA%\Meeting Copilot\data\meeting_copilot.db` 指纹前后完全一致（`size=880640`，`mtime_ns=1797816982545740000`，`prod_appdata_untouched: true`）；
  - 验收结束后已重新拉起正式安装版 `Meeting Copilot.exe`；
  - 脱敏正则扫描（`planning/progress/2026-12-24/wave-21-real/`）：**`SECRET_SCAN_HITS=0`**。

---

## 2. 实测通过项（REAL 安装版 `v1.13.1`）

| 场景 | 状态 | 实测数据与证据 |
| --- | --- | --- |
| NSIS 覆盖升级启动健康（`v1.13.0 → v1.13.1`） | **`PASS`** | 日志确认 `profile=production`、`version=1.13.1`、`asr/llm/embedding` 密钥同步成功、未配更新源 fail-closed、老数据库无损保留（`880,640 B`） |
| 安装版冻结后端全量冒烟 | **`PASS (12/12)`** | `scripts/smoke_frozen_backend.py` 直测已安装 `meeting-copilot-backend.exe`：`server.ready 3.83s (version=1.13.1)`、`wasapi`、`sherpa_onnx`、`.docx/.pdf/.xlsx`、全格式导出与 `401`、火山/百炼、用量统计 |
| 安装版 `meeting-copilot-mcp.cmd` 直连 stdio + 真实 `claude.exe` CLI | **`PASS (8/8 + CLI)`** | `protocol_version="2025-06-18"`、`8/8` 工具全部 `ok: true`、`search_kb` `is_mock: true`（2 命中）、哨兵零泄漏、`db_readonly_preserved: true`（SHA-256 `b2a16dba...6e8` 全程不变）；真实 `claude.exe` CLI `exit_code=0`、`num_turns=6`、`18.7s` 正确返回会议标题、纪要标题与检索结果；见 [mcp_v1131_installed_evidence.json](mcp_v1131_installed_evidence.json) |
| 6 个全局快捷键注册（无冲突） | **`PASS (6/6)`** | 关闭正式实例后，`window.copilotBridge.getGlobalShortcuts()` 返回全部 `6/6`（`Alt+Shift+M/R/E/Q/B/H`）`registered: true`、`conflict: false` |
| 悬浮窗 IPC 开关、防共享属性与快问 | **`PASS`** | `toggleFloatingWindow` 开/隐/开均正常；Win32 `GetWindowDisplayAffinity` 返回 `1`（`WDA_MONITOR`，Electron 34 在 Win11 下实测防捕获属性）；补齐实时截图 [05-v1131-dual-window-floating.png](05-v1131-dual-window-floating.png)（绿徽标「防共享隐身」、3 条引用胶囊、零误标）；书签点击与快问 `qwen-plus`（`is_mock: false`，3 引用）均通过 |
| **Fix 1**：火山豆包 `seedasr_twopass` 静音保活 + 暂停拦截 | **`PASS`** | 含 `13s` 静音与 `13s` 暂停（暂停期间播放 TTS：`utts_at_pause=2 → utts_during_pause=2`，`blocked: true`），全程 `error_45000081_count=0`、`asr_reconnecting_count=0`、`all_ws_errors=[]` |
| **Fix 2**：停录与自动 7 段式 `qwen-plus` 纪要 + 7 种文件导出 | **`PASS`** | `stop_to_idle_ms=2423.8`、`stop_to_summary_ready_ms=31324.2`、`HTTP 200`、`is_mock=false`、`1,679` 字、无外层代码围栏、7 章无缺失、包含最终上线决策；转写 `srt/vtt/txt/md`（`668–785 B`）与纪要 `md/docx/html`（`4,216 B` / `38,736 B PK` / `5,998 B no <script>`）全部 `200`；见 [06-v1131-history-summary.png](06-v1131-history-summary.png) |
| **Fix 3**：真实 `qwen-plus` 解释与引用校验 | **`PASS`** | `5/5` 解释均为真实云端（`any_mock_explain: false`）、格式服从率 **`100%`**、`5/5` 含有效 `[#n]` 引用标记、`false_unverified_note_count=0`；见 [04-v1131-live-meeting.png](04-v1131-live-meeting.png) |
| **AC-2** 端到端实时 TTFT（`n=5`） | **`PASS（本轮样本）`** | 样本 `[5056.0, 4712.7, 3778.3, 3914.5, 4037.8] ms`，`P50=4,037.8 ms`、**`P90=4,918.7 ms`**、`max=5,056.0 ms`（`prd_g1_p90_le_5000ms: true`）。*注：样本量较小（`n=5`），`v1.13.0` 的 `n=8` 批次曾测得 `P90=5,541.2 ms`，端到端余量偏紧，仍建议后续优化。* |
| **桌面本地 PDF 导出（`EXPORT_SUMMARY_PDF`）** | **`PASS`** | 原生保存弹窗正常弹出并按默认名保存 `Documents\未命名会议-会议纪要.pdf`（`202,326 B`、`%PDF-`、`3` 页、`1,571` 提取字符、7 个中文章节关键词 **0 缺失**、无残留临时 HTML）；首页渲染已目检排版清晰无乱码（[07-v1131-summary-pdf-preview.png](07-v1131-summary-pdf-preview.png)）；测试后已删除 `Documents` 下合成 PDF；详见 [pdf_export_verification.json](pdf_export_verification.json) |
| **托盘保活、优雅退出与 WASAPI 硬件释放** | **`PASS`** | 主窗 `WM_CLOSE` 后进程保持存活且主窗隐藏（`tray_keepalive_on_close_ok: true`）；`Browser.close` 后 `leftover_isolated_pids=[]`；退出后独立进程重新打开 `loopback` 与 `mic` 均立即返回 `ok: true` |

---

## 3. `PARTIAL` / `NOT_EXECUTED` / 观察项（Anti-Fake 诚实披露）

1. **OS 级 `SendInput` 触发 6 个全局快捷键 — `NOT_EXECUTED`**：当前非交互执行会话中 `GetForegroundWindow()=0`，Win32 `SendInput` 返回 `ret=0 / ERROR_ACCESS_DENIED (5)`；仅确认 `6/6` 无冲突注册，**未**伪造 OS 按键触发。另外源码核查发现 `frontend/electron/main.ts:675` 的 `handleBossHideAll()`（`Alt+Shift+H`）为**单向隐藏**（不负责二次按键恢复，需通过托盘/重启或 `Alt+Shift+M` 恢复）。
2. **会中晚开麦（#7）— `PARTIAL（无崩溃 / 无真人发声）`**：`meeting-mic-toggle-btn` 中途开启无错、时间轴单调递增（`start_ms_monotonic: true`），但无真人在物理麦克风前发声，`mic_utterances_captured=0`。
3. **断网重连（#13）— `PARTIAL（CDP 渲染层离线通过 / 宿主机断 Wi-Fi `NOT_EXECUTED`）`**：在主窗与悬浮窗双 CDP 目标同时启用 `Network.emulateNetworkConditions(offline=True)` 期间，后端继续落库 2 句新转写（`pre=3 → after_db=5`）；恢复在线后 UI 完整补齐全部 `5` 句且 **`ui_seg_duplicates=0`**（见 [04-v1131-live-meeting.png](04-v1131-live-meeting.png)）。**未**执行宿主机 OS 级断开 Wi-Fi。
4. **首次导览弹窗层级（P2 观察项）**：`v1.13.1` 首次启动导览层实测 `z-index=60`，仍需单独排期调整低于隐私授权弹窗。
5. **PDF 小细节观察（非阻断）**：`1. 会议信息` 的 `开始时间` 显示 UTC ISO（`2026-12-24T00:54:07Z`），后续可优化为本地时区显示。
6. **外部未决与暂缓项**：`OD-041`（自动更新源）、`OD-042`（代码签名证书）仍为 `OPEN`；腾讯 ASR 时间语义标定维持 `DEFERRED / NOT_EXECUTED`。

---

## 4. 证据文件清单

- [v1131_installed_acceptance_evidence.json](v1131_installed_acceptance_evidence.json)（脚本原始输出；PDF 项说明见下）
- [pdf_export_verification.json](pdf_export_verification.json)（默认文件名落盘后的 `pdfplumber` 与 `pypdfium2` 复核证据）
- [mcp_v1131_installed_evidence.json](mcp_v1131_installed_evidence.json)
- 截图：[04-v1131-live-meeting.png](04-v1131-live-meeting.png) · [05-v1131-dual-window-floating.png](05-v1131-dual-window-floating.png) · [06-v1131-history-summary.png](06-v1131-history-summary.png) · [07-v1131-summary-pdf-preview.png](07-v1131-summary-pdf-preview.png)
