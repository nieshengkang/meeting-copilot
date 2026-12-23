# Meeting Copilot `v1.13.1` 发布说明（2026-12-24）

- **版本**：`v1.13.1`（基于 `v1.13.0` 热修补丁）
- **核心主题**：**修复 `v1.13.0` 安装版真机验收（`M21-QA-002`）捕获的全部 3 项 P1 缺陷**
- **数据库 Schema**：保持不变（`SCHEMA_VERSION = 7`，零迁移）
- **依赖 / 开关 / 契约**：零新增依赖，零新增环境变量或默认开关变更，零 REST/WS 契约字段变更

## 1. 主要修复（PR `#131`）

1. **火山豆包 `seedasr_twopass` 静音超时断流 `45000081` 与反复重连**
   - 监听静音期每 `3.0s` 发送 40ms 静音保活帧并推进时间轴（下一真实帧自动重锚）；
   - 暂停期间取消保活并抑制空闲 `45000081` 报错/重连（保留 WebSocket 供 `stop()` 收尾），恢复时自动重连。
2. **结束确认后自动纪要未生成（`GET /summary` `404`）**
   - 针对 `qwen-plus` 将完整 7 段纪要包裹在外层 ```` ```markdown ... ``` ```` 代码围栏内导致误报 `502 missing_sections` 的根因，仅剥离显式 `markdown`/`md` 整篇外层围栏（严禁裸围栏绕过校验）并规范化无害 H2 标点/加粗/括号变体（H3 仍严格拒绝）；
   - 校验失败仅记录不含正文的结构化告警日志，加固 Reduce Prompt，默认 `timeout_ms` `30s → 60s`；
   - 并行停止双路采集 worker，`STOP_END_CONFIRM_TIMEOUT_MS` 调至 `25s`。
3. **合法 `qwen-plus` 引用误标 `（引用校验未通过，待核对）`**
   - 校验覆盖模型可见文档头部（`doc_name` / `version` / `heading_path`）与正文，修正极性词判断；
   - 新增联合互补引用校验（如单分句 `[#2][#1]` 合并支撑无冲突且提供独有锚点/领域词时放行，同时严格保留 R9 冗余/冲突附注剔除不变量），并补充单分句单引用提示。

## 2. 安装包与校验（本机干净隔离构建通过）

- 安装包：`Meeting-Copilot-Setup-1.13.1-x64.exe`（`274,896,189 bytes` / **`262.16 MB`**）
- SHA256：`9BBCD0ACA660384BCB597100B9E45290F6809B07D201CA1D9B90C564E04D8673`
- SHA512：`9MpLeY/TwpXUkHJZ/2iTMTB4qiVy49+TH2RPmE/f6WcEncm8AXQz4HjwxyAh8JYgFbPnJGzTQfi+XqaCHqDpDQ==`
- 更新资产：`Meeting-Copilot-Setup-1.13.1-x64.exe.blockmap`（`287,344 bytes`）+ `latest.yml` + `SHA256SUMS.txt`
- 更新资产一致性核验：`verify-update-assets.ps1` → **`PASS 11 / FAIL 0 / WARN 0 / SKIP 3`**
- 冻结后端冒烟：`smoke_frozen_backend.py` → **`12/12 PASS`**（`version=1.13.1`、`wasapi`、`sherpa_onnx`、`.docx/.pdf/.xlsx`、全格式导出与 `401`、火山/百炼、用量统计）
- 签名状态：**未签名（`OD-042` 待采购代码签名证书，Windows SmartScreen 可能拦截）**
- 自动更新源：**未配置（`OD-041` 待定，fail-closed）**

## 3. 打包 `.exe` 真机与真云端抽检（全部 PASS）

运行打包产物 `win-unpacked\Meeting Copilot.exe`（无环境变量覆盖，默认 `production` 模式拉起内置 PyInstaller 后端），实测真实 Windows 11 WASAPI 双路 + 火山豆包 `seedasr_twopass` + `qwen-plus` + `text-embedding-v4`：

- **Boot**：`version=1.13.1`、`runtime_profile=production`、`backend_ready=true`
- **Fix 1（保活与暂停）**：两次 `13s` 静音 + `15s` 暂停 → `error_45000081_count=0`、`asr_reconnecting_count=0`、`all_ws_errors=[]`
- **Fix 2（停会→自动纪要→导出）**：`stop_to_idle_ms=10,910.4`、`stop_to_summary_ready_ms=37,046.1`、`summary_http_status=200`（`is_mock=false`、`1,541` 字、`has_outer_code_fence=false`、`missing_headings=[]`、含「下周五/回归」）；导出 `md`（`200 / 3,871 B`）、`docx`（`200 / 38,450 B / PK=true`）、`html`（`200 / 5,644 B / no_script=true`）
- **Fix 3（引用一致性）**：`4/4` 解释含有效引用，`false_unverified_note_count=0`，`any_mock_explain=false`
- **内置 MCP 启动器**：`resources\meeting-copilot-mcp.cmd` stdio 握手 `exit_code=0`、`protocol_version="2025-06-18"`、`8/8` 工具、`db_readonly_preserved=true`
- 证据与截图：[packaged_exe_spotcheck_evidence.json](packaged_exe_spotcheck_evidence.json) · [01-v1131-exe-live-clean.png](01-v1131-exe-live-clean.png) · [02-v1131-exe-history-summary.png](02-v1131-exe-history-summary.png)

## 4. 已知未决与剩余缺口（Anti-Fake 披露）

- `M21-QA-002` 保持 **`READY`**：真人物理耳麦入麦、OS 级 6 个全局快捷键/托盘点击、OS 级断网恢复、桌面 PDF 打印目检以及 `OD-041`/`OD-042` 仍未关闭；
- 既有非本次热修范围观察项：P2 首次导览弹窗层级遮挡隐私授权框、端到端 TTFT `P90 > 5s` 优化，后续单开任务处理；
- 腾讯 ASR 时间语义标定维持 `DEFERRED / NOT_EXECUTED`。
