# Wave 18 真机诊断包抽查记录（2026-12-14）

- **来源**：人工 CTO 在真实 Windows 11 桌面安装 `v1.12.0` 后，通过「设置 → 系统诊断 → 导出诊断包」导出 `meeting-copilot-diagnostics-2026-12-14.zip`（7,291 字节）
- **检查方式**：主控 AI 只读解析 zip（不修改、不上传）；敏感模式扫描（`token=` / `MC_AUTH_TOKEN` / `Bearer` / `Basic` / `Authorization` / `X-MC-Token` / `api_key` / `secret` / `password` / `sk-` / `AKID` / JWT / 长十六进制与 Base64 / 邮箱 / URL 内嵌凭据）与内容特征扫描（连续中文长句）
- **原始包未归档**（含本机路径与业务 ID）；本文件为脱敏结论

## 1. 包内条目

| 条目 | 大小 |
|---|---:|
| `diagnostics.json` | 1,745 B |
| `settings.json` | 1,095 B |
| `logs/backend-2026-12-14.log` | 26,115 B |
| `logs/electron-2026-12-14.log` | 37,240 B |

无音频、转写、知识库、声纹或任何其它文件。

## 2. `diagnostics.json` / `settings.json` 摘要

- `app`：`1.12.0` / Schema `7`；`runtime_profile=production`；`mock_providers=false`、`real_audio_capture=true`
- `runtime`：`log_file_enabled=true`、`logs_included=true`、保留 7 天、上限 50 MB
- `logs.files`：`backend-2026-12-14.log`（`source=backend`）、`electron-2026-12-14.log`（`source=electron`）
- `ws_events`：共 53（`pong` 52、`status` 1）——本次运行未开会；`recent_errors`：0
- `settings.json`：仅 `asr / audio / embedding / explain / llm / network`；无 `api_key` / `secret` / `password` / `token` / `has_*` 字段

## 3. 扫描结果

| 检查项 | 结果 |
|---|---|
| Token | 仅 2 处 `token=`，值均为 `***`（WebSocket 连接行，后端日志与主进程镜像各 1 处） |
| API Key / 密码 / `Bearer` / `Basic` / `Authorization` / JWT | 0 处 |
| 长十六进制 / Base64 串（疑似密钥） | 0 处 |
| 邮箱 | 0 处 |
| URL 内嵌凭据 | 0 处 |
| 转写正文 / 知识库正文（连续中文长句） | 无 |
| 音频 / 声纹 / 其它文件 | 无 |

主进程日志内容（脱敏样例）：`App bootstrap (version=1.12.0, packaged=true, profile=production, dataDir=…, logsDir=…)`、`Backend start requested (mode=managed, profile=production)`、`Backend ready at http://127.0.0.1:<port> (version=1.12.0)`、`Auto-update disabled: no update feed configured (MC_UPDATE_URL / app-update.yml)`、`Opened logs directory …`，以及镜像的后端访问日志。后端日志含 `Runtime secrets synced to memory (asr_configured=True, llm_key_count=1, embedding_configured=True, proxy_configured=False)`——只有布尔值与计数，无密钥值。

## 4. 结论

- **通过**：文件日志在真实桌面上两端都按天落盘；诊断包导出正常，两份日志齐全；包内无敏感信息。
- 独立 Reviewer 要求的「人工抽查一份真实 `electron-*.log`」完成；`M17-QA-003` **AC-5 达成**。
- 自动更新在真机上按设计保持静默（未配置更新源）。

## 5. 已知项与遗留

- 已知项：用户目录路径与会议 / 知识库 ID 属机器可识别信息（非密钥），与验收报告 §7 第 7 条一致。
- 遗留：本次未开会，**重聚类界面尚未在真机上验证**；`M17-QA-003` 其余项（导出物目检、真实 LLM 首 token、真实 Embedding 基线、腾讯时间语义、`θ_v` 标定）仍待人工验收。
