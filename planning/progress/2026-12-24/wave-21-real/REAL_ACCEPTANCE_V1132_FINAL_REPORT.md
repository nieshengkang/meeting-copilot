# M21-QA-002 — Windows 11 安装版 `v1.13.2` 终验报告与有条件收口记录

- **日期**：`2026-12-24`
- **任务卡**：[M21-QA-002](../../../issues/wave-21/M21-QA-002.md)（**`DONE`（2026-12-24 有条件收口：`OD-041`/`OD-042` 保持 `OPEN`、腾讯 ASR 保持 `DEFERRED`，经人工 CTO 外部豁免）**）
- **基线提交与发布**：
  - `main@b9457fb` / 附注标签 `v1.13.2` / `develop@dd0c759`
  - PR `#136`（`main`）与 PR `#137`（`develop`），CI run `51490670528` **8/8 全绿**
  - [GitHub Release v1.13.2（Latest）](https://github.com/nieshengkang/meeting-copilot/releases/tag/v1.13.2)（4 项资产核验一致）
- **被测安装包**：
  - `F:\meeting-copilot\Meeting Copilot\Meeting Copilot.exe`（`FileVersion: 1.13.2`、`ProductVersion: 1.13.2.0`、`Length: 190,569,984 B`）
  - 安装包 `Meeting-Copilot-Setup-1.13.2-x64.exe`（`274,903,284 B / 262.17 MB`，SHA-256 `c1cbb900ff9680c3808bde62fe25772adf5245ffdf84a6ffb9af4d177c033a74`，`SIGN_STATUS=NotSigned` / `OD-042`，`app-update.yml url: ""` / `OD-041`）
- **前置报告索引（保留原文不覆盖）**：
  - `v1.13.0` 安装版初验：[REAL_ACCEPTANCE_REPORT.md](../../2026-12-23/wave-21/real/REAL_ACCEPTANCE_REPORT.md) · [REAL_ACCEPTANCE_MATRIX.md](../../2026-12-23/wave-21/real/REAL_ACCEPTANCE_MATRIX.md)
  - `v1.13.1` 补验：[REAL_ACCEPTANCE_V1131_REPORT.md](REAL_ACCEPTANCE_V1131_REPORT.md)
  - `v1.13.2` 发布说明与打包态抽检：[RELEASE_NOTES_v1.13.2.md](../v1.13.2-release/RELEASE_NOTES_v1.13.2.md)

---

## 1. 环境与隔离安全边界

- **操作系统**：`Microsoft Windows 11 家庭版` `10.0.26200`
- **真实云端配置**：
  - ASR：`volcengine / seedasr_twopass`（`hotwords_enabled: true`）
  - LLM：`qwen-plus`（`dashscope.aliyuncs.com`）
  - Embedding：`text-embedding-v4`（`dashscope.aliyuncs.com`）
  - 网络模式：`auto`
- **零污染与隔离保障**：
  - 正式实例 PID（`15296 / 30052 / 30148 / 35236 / 42808`）全程保持存活未触碰；
  - 隔离验证使用独立 `--user-data-dir` 与 `MC_DATA_DIR`（`%TEMP%\mc-v1132-inst-*`），结束后已全量删除（`temp_root exists=False`）；
  - 正式库 `%APPDATA%\Meeting Copilot\data\meeting_copilot.db` 指纹前后完全一致（`size=880640`，`prod_appdata_untouched: true`）；
  - 证据 JSON 已将本地临时截图绝对路径替换为相对文件名 `08-v1132-installed-consent-above-tour.png`，不含密钥/Token/敏感原文。

---

## 2. 自动化实测结果（已安装 `v1.13.2`，REAL）

| 验证项 | 状态 | 实测数据与证据 |
| --- | --- | --- |
| 正式版覆盖升级启动健康 | **`PASS`** | 启动日志确认 `version=1.13.2`、`packaged=true`、`profile=production`、`server.ready` ~5.4s、`Runtime secrets synced to memory (asr_configured=True, llm_key_count=1, embedding_configured=True)`、`Auto-update disabled`、正式库无损（`880,640 B`） |
| 已安装冻结后端冒烟 | **`PASS (12/12)`** | `scripts/smoke_frozen_backend.py` 直测 `F:\meeting-copilot\Meeting Copilot\resources\backend\meeting-copilot-backend.exe`：`server.ready 3.06s`（`version=1.13.2`）、`wasapi`、`sherpa_onnx`、`.docx/.pdf/.xlsx`、全格式导出与 `401`、火山/百炼、用量统计 |
| **P2 导览与隐私授权弹窗层级修复** | **`PASS`** | 首次导览先可见 → 点击开始监听后 `privacy-consent-modal` Portal 挂载至 `document.body`、`z-index=65`、`tour_present_during_consent=false`、`confirm_btn_hit_test_ok=true`；见 [08-v1132-installed-consent-above-tour.png](08-v1132-installed-consent-above-tour.png) |
| **WASAPI + 豆包 `seedasr_twopass` 静音保活** | **`PASS`** | SAPI 播放 2 句中文 + `11s` 静音：捕获 `3` 句转写，`error_45000081_count=0`、`asr_reconnecting_count=0`、`ws_error_count=0` |
| **AC-2 实云 TTFT 与引用校验**（`text-embedding-v4` + `qwen-plus`） | **`PASS`** | 6 段实测 `[958.9, 669.5, 673.5, 731.4, 930.1, 716.6] ms`，**`P50=724.0 ms` / `P90=944.5 ms`**（热态 `P50=716.6 ms` / **`P90=850.6 ms`**，远低于 PRD G1 `≤ 5,000 ms` 门槛）；阶段耗时 `kb_search 308–387 ms` + `llm_ttft 326–554 ms`（前一次同版本运行测得 `P50=639.6 ms / P90=648.4 ms`）；`count=8`、`any_mock_explain=false`、`format_compliance_ratio=1.0`、**`false_unverified_note_count=0`** |
| **停录自动 7 段式 `qwen-plus` 纪要 + 7 种导出** | **`PASS`** | `stop→idle=336.4 ms`、`stop→summary=25,887.3 ms`、`HTTP 200`、`is_mock=false`、`1,625` 字、无外层代码围栏、**7 章标题 0 缺失**；`srt/vtt/txt/md`（`212–285 B`）与 `md/docx(PK, 38,464 B)/html(无 <script>, 5,688 B)` 全 `200` |
| **已安装 `meeting-copilot-mcp.cmd` stdio 握手** | **`PASS (8/8)`** | `protocol_version="2025-06-18"`、`8/8` 工具齐全、`db_readonly_preserved=true`（真实 `claude.exe` CLI 握手已在 `v1.13.1` 安装版通过并归档于 [mcp_v1131_installed_evidence.json](mcp_v1131_installed_evidence.json)） |
| **隔离清理与零污染** | **`PASS`** | `leftover_isolated_pids=[]`、`protected_installed_pids_alive=true`、`prod_appdata_untouched=true`、`temp_root exists=false` |

> *备注：首轮隔离脚本运行中曾因脚本自身误写第 4–7 个纪要标题常量（非产品缺陷）返回退出码 `1`，修正为规范标题（`需求变更点 / 待确认问题 / Action Items / 风险与依赖`）后补跑全项 exit `0` 通过；归档证据为补跑结果。*

---

## 3. 人工真机补测记录（2026-12-24 用户实测确认）

在正式安装版 `v1.13.2` 上，人工 CTO/用户于 `2026-12-24` 完成以下 3 项物理交互补测并回复确认「可以 我实测没啥问题。」：

| 项 | AC | 范围 | 状态 | 说明 |
| --- | --- | --- | --- | --- |
| 1 | AC-1 #7 | 晚开麦真人对着物理麦克风说话 | **`PASS（人工真机确认）`** | 会中开启麦克风说话，出现「我」声道转写 |
| 2 | AC-1 #4 | 桌面物理键盘按 `Alt+Shift+M/R/E/Q/B/H` | **`PASS（人工真机确认）`** | 6 个全局快捷键物理触发正常（注：`Alt+Shift+H` 老板键现行设计为单向隐藏，恢复需通过托盘或 `Alt+Shift+M`） |
| 3 | AC-1 #13 | 宿主机 OS 级断开 Wi-Fi 再恢复 | **`PASS（人工真机确认）`** | 断网后恢复连接，可重连继续转写（CDP 渲染层离线重连零重复已在 `v1.13.1` 归档验证） |

---

## 4. 外部未决项豁免与诚实披露（Anti-Fake）

经人工 CTO `2026-12-24` 明确确认接受有条件收口，下列 **3 项外部/暂缓项不标为「通过」**，仅对 `M21-QA-002` 整卡关闭予以**外部豁免**并继续在对应台账独立跟踪：

1. **`OD-041` 自动更新源 `MC_UPDATE_URL` — 保持 `OPEN`（未通过 / 豁免收口）**：`resources/app-update.yml` 为 `url: ""`（fail-closed 禁用），待确定公开静态源后另行验证端到端自动更新。
2. **`OD-042` Windows 代码签名证书 `CSC_LINK` — 保持 `OPEN`（未通过 / 豁免收口）**：安装包实测 `SIGN_STATUS=NotSigned`，待采购证书后消除 SmartScreen 拦截并验签。
3. **腾讯 ASR 时间语义标定 — 保持 `DEFERRED / NOT_EXECUTED`（豁免收口）**：当前主力使用火山豆包 `seedasr_twopass`，如后续切换主力至腾讯 ASR 须按 `M17-QA-003` AC-4 补测。

---

## 5. 安装过程观察项（非阻断）

- **外部 MCP 客户端文件锁**：升级 `v1.13.1 → v1.13.2` 时，外部程序（如 `DeepSeek Harness`）正通过 `resources\meeting-copilot-mcp.cmd` 拉起 `meeting-copilot-backend.exe --mcp`，会锁定安装目录文件导致 NSIS 覆盖失败；临时退出外部 MCP 客户端后即可顺利完成升级（单独强杀子进程会被宿主自动拉起）。后续可作为安装包优化项增加占用中文提示。

---

## 6. 证据文件清单

- [installed_v1132_evidence.json](installed_v1132_evidence.json)
- [08-v1132-installed-consent-above-tour.png](08-v1132-installed-consent-above-tour.png)
- 前置复用证据：[mcp_v1131_installed_evidence.json](mcp_v1131_installed_evidence.json) · [pdf_export_verification.json](pdf_export_verification.json) · [05-v1131-dual-window-floating.png](05-v1131-dual-window-floating.png) · [07-v1131-summary-pdf-preview.png](07-v1131-summary-pdf-preview.png)
