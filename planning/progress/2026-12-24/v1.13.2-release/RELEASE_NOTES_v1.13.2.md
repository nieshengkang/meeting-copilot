# Meeting Copilot `v1.13.2` 发布说明

- **发布日期**：`2026-12-24`
- **安装包**：`Meeting-Copilot-Setup-1.13.2-x64.exe`（Windows x64 NSIS，**`274,903,284` 字节 / `262.17 MB`**）
- **SHA-256**：`C1CBB900FF9680C3808BDE62FE25772ADF5245FFDF84A6FFB9AF4D177C033A74`
- **SHA-512（Base64）**：`KWVjmC5BTxjNyiQyD+lK/BbR7QqSNoub2Vgt+SFjzmESl6FbfySeEzp1fcxC/lrcwYFLaDFQLjGaXs4clh94Yg==`
- **签名与自动更新状态**：`AuthenticodeSignature: NotSigned`（`OD-042` 待外部证书）；`app-update.yml url: ""`（`OD-041` 待公开静态更新源，客户端 fail-closed 禁用自动更新请求）

---

## 1. 本次更新内容（合入 PR `#134` / `#135`）

零 SQLite Schema 变更、零 REST/WS 契约变更、零新增依赖、零默认开关变更：

1. **修复 P2 首次导览弹窗遮挡隐私授权弹窗（[PR #135](https://github.com/nieshengkang/meeting-copilot/pull/135)）**：
   - `PrivacyConsentModal` 改用 `ReactDOM.createPortal(..., document.body)` 脱离祖先层叠上下文，层级提升至 `z-[65]`（高于全部 `z-[60]` 弹窗/抽屉，低于 `Toaster` `zIndex: 70`）；
   - 版本升级自动导览仅在 `meetingState === 'idle'` 时触发，且隐私授权弹窗打开时立即让位释放 Radix 焦点锁（不吞掉未确认的 `tourSeenVersion`，取消授权后恢复导览）。
2. **端到端实时解释 TTFT 亚秒级优化（[PR #135](https://github.com/nieshengkang/meeting-copilot/pull/135)）**：
   - 新增 `SharedHttpClientPool`（按 `(event_loop, kind, source, proxy_url, auth_digest)` 隔离、`OrderedDict` 有界 LRU `max_clients=8`、`keepalive_expiry=45s`、`trust_env=False`），Embedding 与 LLM 复用 HTTP/TLS 连接池；陈旧连接 `RemoteProtocolError` 且未吐字前最多 1 次重建连接重试；
   - `KBService.search` 将 BM25 缓存准备/打分与 `embed_texts` 并发重叠（保留 `post_gen_fingerprint` 写并发校验），`LanceVectorStore` 懒缓存连接并移除冗余 `count_rows()`，`search_effective_hits_for_explain` 跳过全量正文读取；
   - `ExplainService` 前移 `prior_segments` 查询并新增零正文/零密钥 `logger.debug("Explain timing ...")` 耗时遥测。
3. **归档 `v1.13.1` 安装版真机补验台账（[PR #134](https://github.com/nieshengkang/meeting-copilot/pull/134)）** 并修复 `e2e/test_m7_kb_scope_smoke.py` 未排空 `stderr` 管道导致的偶发死锁。

---

## 2. 验证与打包 `.exe` 真机抽检结果

- **冻结后端冒烟**（`scripts/smoke_frozen_backend.py`）：**`12/12 PASS`**（`version=1.13.2`、`wasapi`、`sherpa_onnx`、`.docx/.pdf/.xlsx`、全格式导出与 `401`、火山/百炼、用量统计）。
- **隔离前端构建门禁**：`npm ci`、`typecheck`、**`69 files / 412 tests`**、`build` 全 exit `0`。
- **更新资产一致性校验**（`verify-update-assets.ps1`）：**`PASS 12 / FAIL 0 / WARN 0 / SKIP 2`**（安装包、`blockmap`、`latest.yml`、`SHA256SUMS.txt` 三者一致）。
- **新打包 `win-unpacked\Meeting Copilot.exe` 真机真云端抽检**（默认 `production` 模式，无环境变量覆盖，[packaged_exe_spotcheck_evidence.json](packaged_exe_spotcheck_evidence.json)）：
  - 启动：`backend_ready=true`、`runtime_profile='production'`、`version='1.13.2'`、`last_secret_sync_error=null`；
  - 导览/授权弹窗层级：`tour_visible_before_consent=true`、`consent_in_body=true`、`consent_z_index='65'`、`tour_present_during_consent=false`、`confirm_btn_hit_test_ok=true`（[01-v1132-exe-consent-above-tour.png](01-v1132-exe-consent-above-tour.png)）；
  - 实时解释 TTFT（`n=6`，真实 `text-embedding-v4` + `qwen-plus`）：样本 `[1825.8, 943.8, 603.6, 664.2, 721.1, 813.7] ms`，**`P50=767.4 ms`**、**`P90=1,384.8 ms`**（较 `v1.13.0` 的 `5,541.2 ms` 下降 **`75.0%`**），**热态（#2–#6）`P50=721.1 ms` / `P90=891.8 ms`**；`format_compliance_ratio=1.0`、`false_unverified_note_count=0`、`any_mock_explain=false`、`error_45000081_count=0`；
  - 随包 MCP（`meeting-copilot-mcp.cmd`）：`exit_code=0`、`protocol_version='2025-06-18'`、`tool_count=8`、`db_readonly_preserved=true`；
  - 退出清理：`leftover_isolated_pids=[]`、`protected_installed_pids_alive=true`、`prod_appdata_untouched=true`。

---

## 3. 已知边界与升级说明

- **直接覆盖安装**：运行 `Meeting-Copilot-Setup-1.13.2-x64.exe` 可无损覆盖升级旧版本，自动保留 `%APPDATA%\Meeting Copilot\` 下的密钥、配置与历史数据。
- **Anti-Fake 说明**：安装包未签名（`OD-042`）首次运行 Windows SmartScreen 可能提示，请核对上方 SHA-256 后运行；自动更新源未配置（`OD-041`）；`M21-QA-002` 仍保持 `READY`（未覆盖真人物理入麦、OS 级全局热键 `SendInput`、宿主机断 Wi-Fi 与腾讯 ASR 时间语义标定）。
