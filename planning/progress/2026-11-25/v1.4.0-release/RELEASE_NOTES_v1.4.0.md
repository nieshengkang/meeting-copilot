# Meeting Copilot（会议需求评审助手）v1.4.0 发布说明

- **发布版本**：`v1.4.0`（跨电脑网络策略版本）
- **发布日期**：2026-11-25
- **发布分支**：`main`（由 release 分支经 PR 合入）
- **基线演进**：在 `v1.3.0` 之上合入 **PR `#67`**，按 [CCR-003](../../../ccr/CCR-003-local-network-policy-and-proxy.md) 与 [14 号增量裁决](../../../../docs/01-prd/14-Wave10-跨电脑网络策略增量裁决-v1.0.md) 完成本机网络策略、直连优先、系统/自定义代理、代理凭据安全、网络诊断与导入导出边界改造。V1 产品范围不变：仍不接入腾讯会议官方 API，不修改双路音频采集链路。

---

## 1. v1.4.0 核心升级亮点

### 🌐 模型配置跨电脑可迁移，网络配置严格本机化
- **导出继续保留模型配置**：`base_url`、profile ID 与可选加密 API Key 不变；新增边界确保 `network`、代理地址、代理用户名、NO_PROXY 与代理密码永远不进入导出包。
- **导入保留目标电脑环境**：导入只覆盖模型/解释参数与麦克风开关，保留目标电脑音频设备 ID、完整 network 策略和代理密码。
- **本机网络模式**：设置页新增「网络」，支持 `auto`（直连优先）、`direct`、`system`（Windows 系统代理/PAC）与 `custom`（HTTP/HTTPS/SOCKS）。

### 🔐 代理凭据与 Electron/Python 边界
- 代理密码只经 Electron `safeStorage`（Windows DPAPI）加密保存，运行期仅同步至 Python 内存；不写 SQLite、日志、诊断响应或导出包。
- Electron 启动 Python 时显式剔除继承的 `HTTP_PROXY` / `HTTPS_PROXY` / `ALL_PROXY`（含小写），防止目标电脑环境代理漂移。
- Windows 系统代理由 Electron `session.resolveProxy` 解析；修改系统代理后可在设置页重启本地引擎生效。

### 🧭 统一 NetworkPolicy 与可操作错误码
- LLM、Embedding、DashScope ASR WebSocket 共用同一套网络策略，不再各自硬编码 `trust_env=True` / `proxy=True`。
- `auto` 仅对 DNS/连接/TLS 网络失败回退系统代理；`401/403`、业务 HTTP 错误与超时不重试。
- 新增并区分 `NETWORK_DNS_FAILED`、`NETWORK_PROXY_FAILED`、`NETWORK_TLS_FAILED`、`PROVIDER_TIMEOUT`、`PROVIDER_AUTH_FAILED`；`PROVIDER_UNREACHABLE` 仅作兜底。
- 新增 `POST /api/v1/network/diagnose` 与设置页「网络诊断」，分别展示 DNS、TCP、HTTPS `/models`、DashScope ASR WebSocket 与代理路径结果。

---

## 2. 安装与校验

本地构建产物：

```text
frontend/release/Meeting-Copilot-Setup-1.4.0-x64.exe
Size: 205.02 MB
SHA256: 75B462A1FB15F50A13242EEC2CCF26987437E3FEC614C17A3DBA269D7F1848F6
```

校验：

```powershell
Get-FileHash .\Meeting-Copilot-Setup-1.4.0-x64.exe -Algorithm SHA256
```

> 本次已完成生产分支合并与本地 NSIS 打包；GitHub Release 上传尚未执行。安装包未配置 Authenticode 签名，Windows SmartScreen 可能提示“更多信息 → 仍要运行”。

---

## 3. 发布前验证记录（Mock vs Real 边界明确标注）

| 验证维度 | 边界类型 | 结果 | 实证 |
| :--- | :--- | :--- | :--- |
| **架构门禁** | Static AST | **PASS（5/5，0 违规）** | `python tools/check-architecture.py` |
| **后端全量测试** | Unit / MockTransport / Fake WS | **PASS（224 / 224）** | `pytest backend/tests -q` |
| **前端全量测试** | Vitest + Production Bundle | **PASS（39 files / 176 tests）** | `npm --prefix frontend test` |
| **PR #67 CI** | GitHub Actions Full Matrix | **PASS（7/7）** | PR head 与合并提交 `809d8c9` 均成功 |
| **冻结后端真冒烟** | Real PyInstaller Executable | **PASS** | `scripts/build-win-installer.ps1` + `smoke_frozen_backend.py`：health、WASAPI 设备、`.docx` 解析、LanceDB 搜索均通过 |
| **Windows NSIS 打包** | Real electron-builder x64 | **PASS** | 生成 `Meeting-Copilot-Setup-1.4.0-x64.exe`，205.02 MB |
| **真实 DashScope 网络** | Real Windows + DashScope Key | **PASS（direct/auto/system/custom）** | LLM `/models`、Embedding `/models`、DashScope ASR WebSocket 全部真实连通；死环境代理污染下 direct/auto 仍成功 |
| **真实错误映射** | Real DNS / Proxy / Timeout / HTTP 401 | **PASS** | 分别命中 `NETWORK_DNS_FAILED` / `NETWORK_PROXY_FAILED` / `PROVIDER_TIMEOUT` / `PROVIDER_AUTH_FAILED` |
| **双路音频回归** | Unit / Fake WASAPI | **PASS** | 未修改音频采集代码；后端全量测试通过 |

真实网络与导入导出证据：

- `planning/progress/2026-11-25/network-policy/ACCEPTANCE_REPORT.md`
- `planning/progress/2026-11-25/network-policy/real-network-evidence.json`
- `planning/progress/2026-11-25/network-policy/real-network-proxy-evidence.json`
- `planning/progress/2026-11-25/network-policy/real-network-error-evidence.json`
