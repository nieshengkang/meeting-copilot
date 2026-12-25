# M21-QA-002 — Windows 真机与发布缺口验收矩阵（2026-12-23 安装版 `v1.13.0` 实测更新）

- **任务卡**：[M21-QA-002](../../../../issues/wave-21/M21-QA-002.md)
- **完整验收报告**：[REAL_ACCEPTANCE_REPORT.md](REAL_ACCEPTANCE_REPORT.md)
- **实测版本**：已安装 `Meeting Copilot v1.13.0`（`F:\meeting-copilot\Meeting Copilot\Meeting Copilot.exe`，`NotSigned`）
- **环境信息**：
  - OS：`Microsoft Windows 11 家庭版` `10.0.26200`（Build `26200`）
  - Node / Python：`v22.23.2` / `3.13.14`（`backend\.venv`）
  - WASAPI 默认输出：`Realtek HD Audio 2nd output (Realtek(R) Audio) [Loopback]`（`48000 Hz / 2ch`）
  - WASAPI 默认输入：`麦克风 (Realtek(R) Audio)`（`48000 Hz / 2ch`）
  - 真实云端模型：ASR `volcengine / seedasr_twopass` · LLM `qwen-plus`（`dashscope.aliyuncs.com`）· Embedding `text-embedding-v4`（`dashscope.aliyuncs.com`）
  - 隔离方式：独立 `--user-data-dir` 与 `MC_DATA_DIR`（`%TEMP%\mc-qa002-*`，结束后已全量销毁）；正式实例 PID `26080` / `45508` 全程未触碰
  - `OD-041`（自动更新源 `MC_UPDATE_URL`）：**OPEN（未决）**
  - `OD-042`（代码签名证书 `CSC_LINK`）：**OPEN（未决）**

> **Anti-Fake 声明**：本表严格区分 **`PASS（REAL）`**、**`FAIL / 实测缺陷`**、**`PARTIAL`**、**`NOT_EXECUTED`** 与 **`DEFERRED`**。所有测试均未修改业务代码或生产数据，真实发现的缺陷（火山 `45000081` 静音超时断流、结束确认后未自动生纪要、合法引用被标注「待核对」、首次导览 z-index 遮挡及端到端 TTFT `P90 > 5s`）均如实记录，**不得**将整卡标为通过。

## 1. 验收矩阵

| 项 | AC | 范围 / 场景 | 状态 | 实测结果与证据 | 补测 / 后续建议 |
|---|---|---|---|---|---|
| 1 | AC-1 | 安装版 `v1.13.0` 冻结后端全量冒烟（12 项） | **`PASS（REAL 冻结包）`** | `scripts/smoke_frozen_backend.py` 12/12 通过（`version=1.13.0`、`wasapi`、`sherpa_onnx`、`.docx/.pdf/.xlsx`、全格式导出与 `401`、火山/百炼配置、用量接口） | — |
| 2 | AC-1 | 真实 WASAPI 双路并发采集 + 系统 TTS | **`PASS（REAL 硬件）`** | `loopback` `117` 帧（`88` 非零、`max_rms=0.3911`）、`mic` `205` 帧无错，均为 `1280` B/40ms；见 [wasapi_hardware_probe.json](wasapi_hardware_probe.json) | — |
| 3 | AC-1 | 主窗 & 悬浮窗统一隐私授权与外发披露（取消 = 0 采集） | **`PASS（REAL 安装版）`** | 主窗/悬浮窗均弹出 `PrivacyConsentModal` 且展示真实云端目标（豆包/`dashscope.aliyuncs.com`），取消后 `meetings=0`；见 [02-consent-modal.png](02-consent-modal.png)、[03-floating-window.png](03-floating-window.png) | 首跑另发现 `产品导览 (v1.13.0)` 弹窗 z-index 覆盖在授权弹窗上方（UX P2） |
| 4 | AC-1 | 全局快捷键（`Alt+Shift+*`）与托盘菜单入口 | **`NOT_EXECUTED`** | 正式实例 `PID 26080` 已占用全部 6 个全局快捷键（隔离实例正确上报 `conflict: true`），为避免影响用户正在运行的实例未发送 OS 级按键或点击托盘 | 关闭正式实例后单独人工核验托盘菜单与 6 个快捷键 |
| 5 | AC-1 | 实时双路：火山豆包 `seedasr_twopass` 静音/停顿保活 | **`FAIL（REAL 缺陷 P1）`** | 3 分钟会议出现 **10 次** `45000081 Timed out waiting for the next audio packet` + `Volcengine ASR receive closed: ConnectionClosedOK`（loopback 9 次、mic 1 次），横幅反复报红并重连（重连后可继续转写）；见 [04-live-meeting.png](04-live-meeting.png)、[desktop_e2e_real_evidence.json](desktop_e2e_real_evidence.json) | 已在 `fix/v1.13.1-real-acceptance-p1` 源码生产态修复并真云端复验通过（`0` 次 `45000081`），见 [v1.13.1 修复复验报告](../../v1.13.1-real-acceptance-fixes/ACCEPTANCE_REPORT.md)（待合入重建安装包） |
| 6 | AC-1 | 暂停 / 恢复（暂停期间不转写，恢复后继续） | **`PASS（REAL 安装版）`** | `finals_at_pause=5` → 播放 TTS 后 `5` → 恢复后播放新句 `6`；见 [desktop_e2e_real_evidence.json](desktop_e2e_real_evidence.json) | — |
| 7 | AC-1 | 晚开麦（会中开启麦克风） | **`PARTIAL（无崩溃 / 无真人发声）`** | 会中开启无报错、无崩溃；因自动化环境无真人对着物理麦克风说话，`mic_utterances_captured=0`（时间轴单调递增 `True`） | 真人耳麦实测「我」声道发声与混音时间轴 |
| 8 | AC-1 | 双窗并发（悬浮窗同步卡片 + 标重点 + 快问追问） | **`PASS（REAL 安装版）`** | 悬浮窗同步 `6` 张卡片、标记成功、快问触发真实 `qwen-plus` 返回 `60` 分钟答案并附 `2` 条引用（`is_mock=false`）；注：`05-dual-window-floating.png` CDP 截图超时未落盘 | 人工目检悬浮窗实时渲染与防共享隐身效果 |
| 9 | AC-1 | 停录末句接收 + 结束二次确认（取消继续录 / 确认结束） | **`PASS（REAL 安装版）`** | 取消后保持 `listening`；确认后 `8/8` 句单调落库，含末句决策「下周五/回归验证」与结束句；见 [desktop_e2e_real_evidence.json](desktop_e2e_real_evidence.json) | — |
| 10 | AC-1 | 结束后自动生成 7 段式会议纪要 | **`FAIL（REAL 缺陷 P1）`** | `auto-summary-checkbox` 已确认勾选，但等待 `75s` 后 `GET /api/v1/meetings/{id}/summary` 仍 `404`（导致 `summary` 导出 `404`），历史页显示「该会议尚未生成会议纪要」；见 [06-history-summary.png](06-history-summary.png) | 已在 `fix/v1.13.1-real-acceptance-p1` 定位并修复（`qwen-plus` 外层 ` ```markdown ` 围栏与标题变体），源码生产态复验 `200` + `md/docx/html` 导出通过，见 [v1.13.1 修复复验报告](../../v1.13.1-real-acceptance-fixes/ACCEPTANCE_REPORT.md) |
| 11 | AC-1 | 连续两场会议状态隔离 & 同会话不重复弹窗 | **`PASS（REAL 安装版）`** | Meeting 2 未重弹授权、生成新 `meeting_id`（`mtg_426e1fd152c4`）、0 条 Meeting 1 串入 | — |
| 12 | AC-1 | 关闭主窗最小化到托盘、优雅退出清理、PID/端口/设备释放与重启 | **`PASS（REAL 安装版）`** | 关窗后进程保留；退出日志完整记录 `intent confirmed → cleanup started → cleanup complete`；隔离 Electron/后端 PID 与端口全清、`secrets` 零泄漏；正式 PID `26080` / `45508` 完好；退出后 WASAPI `loopback` / `mic` 可立即重开；重启后历史保留（`2` 场）且授权重新弹窗 | — |
| 13 | AC-1 | 弱网中断恢复（OS 级断网） | **`NOT_EXECUTED`** | 未执行 OS 级断网以免中断本机网络与当前会话 | 隔离环境模拟断网/重连后核验重连补拉 |
| 14 | AC-2 | 真实 `qwen-plus` 端到端 TTFT（`segment.created → 首个有效 explain.delta`）与格式服从度 | **`PARTIAL（格式 100% / P90 超标）`** | `8/8` 成功（`0` 失败、`0` Mock）、4 区块服从度 **`100%`**；样本 `[4272.1 ~ 6011.7] ms`，**`P50 = 4,710.2 ms`**、**`P90 = 5,541.2 ms`**（含远端 `text-embedding-v4` 检索），超出 PRD G1 `≤ 5,000 ms` 门槛 `541.2 ms`（纯 LLM 侧 `M17-QA-003` 热态约 `2.5s`） | 考虑检索预取/流式解耦或并行化以压低端到端 P90 |
| 15 | AC-2 | 真实 `qwen-plus` 解释中合法引用校验提示 | **`WARN（REAL 观察 P1）`** | `04-live-meeting.png` 中准确引用 `订单超时自动取消需求-V2.0.md` 的 3 段正文末尾均被追加 **`（引用校验未通过，待核对）`** | 已在 `fix/v1.13.1-real-acceptance-p1` 源码生产态修复（头部版本可见性、极性词与互补多引用联合校验），复验 `4/4` 零误标，见 [v1.13.1 修复复验报告](../../v1.13.1-real-acceptance-fixes/ACCEPTANCE_REPORT.md) |
| 16 | AC-2 | 真实 `text-embedding-v4` 58 问检索基线与 `θ_v` 标定 | **`PASS（沿用 M17-QA-003 AC-3 / CCR-020）`** | `recall@5=0.989`、`MRR=0.935`、`引用覆盖率=1.000`；`VECTOR_THRESHOLD=0.60`（PR `#124`） | 换用其他 Embedding 模型时必须重跑 `retrieval_eval.py` |
| 17 | AC-3 | 导出物（`srt/vtt/txt/md` 实测 `200`；`docx/html` 沿用冒烟与 `M17-QA-003`） | **`PASS（转写实测 / 纪要沿用）`** | 本轮安装版真实会议 `transcript_srt/vtt/txt/md` 全部 `200`（`976–1159 B`）；`summary_md/docx/html` 因 #10 未自动生成纪要返回 `404`（`smoke_frozen_backend.py` 合成会议已验 `200`） | 修复分支源码生产态已补验真实会议自动纪要 `md/docx/html` 全 `200`（见 [v1.13.1 修复复验报告](../../v1.13.1-real-acceptance-fixes/ACCEPTANCE_REPORT.md)）；安装包重建后复核桌面 PDF 打印 |
| 18 | AC-3 | 腾讯 ASR 时间语义标定 | **`DEFERRED / NOT_EXECUTED`** | 主力使用豆包 ASR，2026-12-23 CTO 裁决暂缓 | 如切换主力至腾讯 ASR 按 `M17-QA-003` AC-4 补测 |
| 19 | AC-3 | **安装版** `meeting-copilot-mcp.cmd`（`--mcp`）直接 stdio + 真实 `claude` CLI 握手（临时合成库） | **`PASS（REAL 安装版）`** | `protocol_version="2025-06-18"`、`8/8` 工具、`search_kb` `is_mock: true`、`2` 命中、`sentinel_leaked: false`、`db_readonly_preserved: true`（SHA256 全程未变）；真实 `claude` CLI `exit_code=0` 准确返回合成会议标题、纪要标题与检索结果；见 [mcp_installed_and_claude_evidence.json](mcp_installed_and_claude_evidence.json) | — |
| 20 | AC-3 | 诊断包脱敏抽查 | **`PASS（沿用 2026-12-14 抽查）`** | 见 [REAL_MACHINE_DIAGNOSTICS_CHECK.md](../../../2026-12-14/wave-18-real-acceptance/REAL_MACHINE_DIAGNOSTICS_CHECK.md) | — |
| 21 | AC-3 | 自动更新（`OD-041`）与代码签名（`OD-042`） | **`NOT_EXECUTED`（外部未决）** | `Meeting Copilot.exe` 实测 `Status: NotSigned`；`resources/app-update.yml` `url: ''`（fail-closed） | 外部依赖裁决并配置 `MC_UPDATE_URL` / `CSC_LINK` 后再验 |

## 2. 后续修复复验索引（2026-12-23）

- **3 项 P1 缺陷修复分支**：`fix/v1.13.1-real-acceptance-p1`（PR `#131` 已合入 `develop@897fdcf`；源码态 `production` 模式已通过 7/7 门禁与真实 WASAPI + 真实云端复验），详见 [v1.13.1-real-acceptance-fixes/ACCEPTANCE_REPORT.md](../../v1.13.1-real-acceptance-fixes/ACCEPTANCE_REPORT.md)。
- **`v1.13.1` 打包 `.exe` 抽检（2026-12-24）**：已对新打包的 `v1.13.1` `win-unpacked\Meeting Copilot.exe`（内置冻结后端、`production` 模式）完成真机 WASAPI + 真云端 3 项修复抽检（**3/3 `PASS`**）及内置 MCP 握手（`8/8` 工具、`db_readonly_preserved=true`），详见 [RELEASE_NOTES_v1.13.1.md](../../../2026-12-24/v1.13.1-release/RELEASE_NOTES_v1.13.1.md) 与 [packaged_exe_spotcheck_evidence.json](../../../2026-12-24/v1.13.1-release/packaged_exe_spotcheck_evidence.json)。
- **口径说明**：上表各项状态保持为已发布安装版 `v1.13.0` 的真实实测结论；`v1.13.1` 抽检覆盖 3 项 P1 修复与 MCP 握手，其余 `NOT_EXECUTED` 缺口仍在，`M21-QA-002` 保持 `READY`。

## 3. `v1.13.1` 安装版实测补验索引（2026-12-24）

- **完整补验报告**：[REAL_ACCEPTANCE_V1131_REPORT.md](../../../2026-12-24/wave-21-real/REAL_ACCEPTANCE_V1131_REPORT.md)（已安装 `F:\meeting-copilot\Meeting Copilot\Meeting Copilot.exe`，`FileVersion=1.13.1`）
- **本轮新增/复验通过**：
  - 安装版冻结后端冒烟 `12/12 PASS`（`version=1.13.1`）；
  - 安装版 `meeting-copilot-mcp.cmd` 直连 stdio **`8/8` 工具 `ok: true`** + 真实 `claude.exe` CLI 握手通过（`db_readonly_preserved=true`，[mcp_v1131_installed_evidence.json](../../../2026-12-24/wave-21-real/mcp_v1131_installed_evidence.json)）；
  - **`6/6` 全局快捷键无冲突注册**（`registered=6, conflict=0`）；
  - **悬浮窗防共享属性实测** `GetWindowDisplayAffinity=1`（`WDA_MONITOR`）+ 实时截图 [05-v1131-dual-window-floating.png](../../../2026-12-24/wave-21-real/05-v1131-dual-window-floating.png) + 书签/快问 `qwen-plus` 通过；
  - **Fix 1 / Fix 2 / Fix 3 安装版全通过**：`0` 次 `45000081`、暂停拦截 TTS、自动 7 段式 `qwen-plus` 纪要 `HTTP 200` + `srt/vtt/txt/md/docx/html` 全 `200`、`5/5` 解释零误标；
  - **桌面本地 PDF 导出（`EXPORT_SUMMARY_PDF`）**：原生保存弹窗实测落盘 `202,326 B / 3 页 / 7 章关键词 0 缺失`（[07-v1131-summary-pdf-preview.png](../../../2026-12-24/wave-21-real/07-v1131-summary-pdf-preview.png)、[pdf_export_verification.json](../../../2026-12-24/wave-21-real/pdf_export_verification.json)）；
  - **TTFT（`n=5`）**：`P50=4,037.8 ms`、`P90=4,918.7 ms`（小样本达成 `≤ 5s`，仍建议后续优化余量）；
  - **托盘保活、`Browser.close` 退出无残留 PID、WASAPI 重开 `ok: true`、正式库零改动**。
- **仍未关闭项（`M21-QA-002` 保持 `READY`）**：OS 级 `SendInput` 按键触发（当前会话 `ERROR_ACCESS_DENIED`）、真人对着物理麦克风发声（`mic_utterances=0`）、宿主机 OS 级断开 Wi-Fi（仅完成 CDP 渲染层离线重连，`dups=0`）、首次导览 `z-index=60` 遮挡、`OD-041`/`OD-042` 外部未决及腾讯 ASR `DEFERRED`。

## 4. `v1.13.2` 安装版终验与有条件收口索引（2026-12-24）

- **终验报告**：[REAL_ACCEPTANCE_V1132_FINAL_REPORT.md](../../../2026-12-24/wave-21-real/REAL_ACCEPTANCE_V1132_FINAL_REPORT.md)（已安装 `F:\meeting-copilot\Meeting Copilot\Meeting Copilot.exe`，`FileVersion=1.13.2`，[GitHub Release v1.13.2 Latest](https://github.com/nieshengkang/meeting-copilot/releases/tag/v1.13.2)）
- **自动化实测全部通过**：升级启动健康、安装版冻结后端冒烟 `12/12`（`version=1.13.2`）、P2 导览/隐私弹窗 `z-index=65` 无遮挡（[08-v1132-installed-consent-above-tour.png](../../../2026-12-24/wave-21-real/08-v1132-installed-consent-above-tour.png)）、真实 WASAPI + 豆包 `seedasr_twopass` 静音保活 `0` `45000081`、实云 TTFT `n=6` **`P50=724.0 ms / P90=944.5 ms`（热态 `P90=850.6 ms`）** 且 `0` 误标、自动 7 段式 `qwen-plus` 纪要 `HTTP 200` + `srt/vtt/txt/md/docx/html` 全 `200`、安装版 MCP `8/8` 工具只读、隔离清理零污染。
- **人工真机补测通过（2026-12-24 用户实测确认）**：晚开麦真人发声（#7）、物理键盘 `Alt+Shift+M/R/E/Q/B/H` 全局快捷键（#4）、宿主机断开 Wi-Fi 再恢复（#13）。
- **整卡状态与外部豁免**：`M21-QA-002` 于 `2026-12-24` **有条件收口为 `DONE`**；`OD-041`（自动更新源）、`OD-042`（代码签名证书）**仍保持 `OPEN`（未通过）**，腾讯 ASR 时间语义标定**仍保持 `DEFERRED / NOT_EXECUTED`**，三项均不标为通过，经人工 CTO 豁免单列跟踪。
