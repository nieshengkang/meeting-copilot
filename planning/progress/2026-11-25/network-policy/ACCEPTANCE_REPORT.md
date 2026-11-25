# Meeting Copilot 本机网络策略改造验收报告

- **日期**：2026-11-25
- **范围**：跨电脑模型配置可用性、本机网络策略、直连优先、系统/自定义代理、错误诊断、导入导出边界
- **结论**：`PASS`（P0 + P1 实现完成；Mock/单元/契约/构建门禁与真实 Windows 网络均通过）
- **人工验收**：`PASS`（2026-11-25，需求发起人确认验收通过）
- **CCR**：[CCR-003](../../../ccr/CCR-003-local-network-policy-and-proxy.md)
- **裁决**：[14-Wave10-跨电脑网络策略增量裁决](../../../../docs/01-prd/14-Wave10-跨电脑网络策略增量裁决-v1.0.md)

---

## 1. 最终检查证据

| 检查 | 命令 | 结果 |
|---|---|---|
| 架构门禁 | `backend\.venv\Scripts\python.exe tools\check-architecture.py` | `PASS`，5 条规则、63/23/12/10/62 个文件，0 violation |
| 后端全量测试 | `backend\.venv\Scripts\python.exe -m pytest backend\tests -q` | `224 passed`（1 条既有 Starlette/httpx 弃用 warning） |
| 前端类型检查 | `npm --prefix frontend run typecheck` | `PASS` |
| 前端全量测试 | `npm --prefix frontend test` | `39 files / 176 tests passed` |
| 前端生产构建 | `npm --prefix frontend run build` | `PASS`（仅既有 >500KB chunk warning） |

## 2. 真实网络验收（Windows + DashScope + 真实 Key）

执行方式：

1. Electron 使用本机 `safeStorage` 解密 `%APPDATA%\Meeting Copilot\secrets.enc`；
2. Electron 通过 `session.resolveProxy('https://dashscope.aliyuncs.com')` 得到 Windows 系统代理；
3. 密钥仅通过 stdin 交给 Python 验收进程；
4. Python 使用产品同一套 `NetworkPolicy` / Provider 真实请求 DashScope；
5. 输出仅包含状态、时延、错误码，不含 API Key 或代理密码。

**Electron 系统代理解析结果（正常最终态）**：`DIRECT`

为验证“代理开启”路径，另以验收脚本的 Electron `--proxy-server` 覆盖方式再次运行：

- `session.resolveProxy` 返回 `PROXY 127.0.0.1:7897`；
- 产品代码仍读取 Electron 解析结果并进入 `system` / `custom` 策略；
- 不修改 Windows 系统代理设置，测试结束即退出。

### 2.1 正向路径（真实 DashScope）

| 模式 | LLM `/models` | Embedding `/models` | DashScope ASR WebSocket |
|---|---|---|---|
| `direct` | OK 1136ms | OK 1180ms | OK 1322ms |
| `auto` | OK 1277ms | OK 1326ms | OK 1354ms |
| `system`（Electron 解析为代理） | OK 2238ms | OK 2241ms | OK 1228ms |
| `custom`（显式 `127.0.0.1:7897`） | OK 2166ms | OK 2102ms | OK 2194ms |

结论：**直连优先成功；系统代理解析成功；自定义代理路径成功；LLM、Embedding、ASR 使用同一策略。**

### 2.2 环境代理污染（`HTTP_PROXY` / `HTTPS_PROXY` / `ALL_PROXY` = `127.0.0.1:1`）

| 模式 | LLM | Embedding | ASR |
|---|---|---|---|
| `direct` | OK 1257ms | OK 1064ms | OK 10234ms |
| `auto` | OK 1250ms | OK 1258ms | OK 10239ms |

结论：**产品不再继承环境代理；死代理环境变量不会导致 `PROVIDER_UNREACHABLE`。**

### 2.3 负向错误映射（真实网络/本地网络异常）

| 场景 | 实际错误码 | 说明 |
|---|---|---|
| `.invalid` 目标 DNS | `NETWORK_DNS_FAILED` | `gaierror`，未误报 API Key 错误 |
| 自定义代理 `127.0.0.1:1` | `NETWORK_PROXY_FAILED` | 代理连接/转发失败，未泛化为 `PROVIDER_UNREACHABLE` |
| 本地接受连接但延迟响应 | `PROVIDER_TIMEOUT` | 直连读超时 |
| DashScope 无效 Key | `PROVIDER_AUTH_FAILED` | 真实 HTTPS 401，TLS/网络可达 |

证据文件：

- [real-network-evidence.json](real-network-evidence.json)
- [real-network-proxy-evidence.json](real-network-proxy-evidence.json)
- [real-network-error-evidence.json](real-network-error-evidence.json)

> 上述文件仅含布尔密钥状态、代理解析结果、路径状态与错误码；无 API Key、Authorization 或代理密码。

## 3. 契约与行为

### 3.1 network 设置

- `mode`: `auto | direct | system | custom`，默认 `auto`；
- `proxy_url` / `proxy_username` / `no_proxy`：本机非敏感配置；
- `has_proxy_password`：只读瞬时字段；
- `PUT /api/v1/settings` 省略 network 时保留目标电脑原配置；
- SQLite 无 Schema 迁移。

### 3.2 代理密码

- Electron `safeStorage` 加密持久化；
- 仅通过 `PUT /api/v1/runtime/secrets` 同步到 Python 内存；
- 不写 SQLite、日志、诊断或导出包；
- 导入配置保留目标电脑代理密码。

### 3.3 导入/导出

- 导出格式版本保持 `v1`；
- 保留模型 `base_url`、profile ID 与可选加密 API Key；
- 导出 JSON 不含 `network` / 代理地址 / 代理用户名 / NO_PROXY / 代理密码；
- 加密秘密块不含 `proxy_password`；
- 导入保留目标电脑音频设备 ID、完整 network 与代理密码。

### 3.4 网络诊断

新增 `POST /api/v1/network/diagnose`（鉴权），覆盖：

- LLM DNS / TCP / HTTPS `/models`；
- Embedding DNS / TCP / HTTPS `/models`；
- DashScope ASR DNS / TCP / WebSocket；
- 当前代理 config / DNS / TCP；
- `ok | failed | skipped` 与可操作建议，Mock 服务明确 `skipped`。

## 4. 改动文件（按模块）

**裁决 / 契约 / 基线**

- `docs/01-prd/14-Wave10-跨电脑网络策略增量裁决-v1.0.md`
- `planning/ccr/CCR-003-local-network-policy-and-proxy.md`
- `docs/04-api/01-Local-Core-Contract-v0.1.md`
- `docs/02-architecture/01-技术基线-v1.0.md`
- `AGENTS.md`（增量裁决索引）

**后端**

- `backend/app/core/network.py`（新增）
- `backend/app/providers/openai_compat.py`
- `backend/app/providers/dashscope_asr.py`
- `backend/app/providers/registry.py`
- `backend/app/providers/network_diagnostics.py`（新增）
- `backend/app/api/routes_network.py`（新增）
- `backend/app/api/routes_settings.py`、`routes_secrets.py`、`schemas.py`
- `backend/app/core/config.py`、`secrets.py`、`errors.py`、`logging.py`
- `backend/app/storage/settings_repo.py`、`backend/app/main.py`
- `backend/tests/test_network_policy.py`（新增）与相关测试

**Electron**

- `frontend/electron/systemProxy.ts`（新增）
- `frontend/electron/settingsImportMerge.ts`（新增）
- `frontend/electron/backendManager.ts`、`main.ts`、`preload.ts`
- `frontend/electron/secretStore.ts`、`settingsTransfer.ts`、`types.ts`
- `start-desktop.bat`

**渲染层**

- `frontend/src/components/settings/NetworkSettingsPanel.tsx`（新增）
- `frontend/src/pages/SettingsPage.tsx`
- `frontend/src/stores/settingsStore.ts`
- `frontend/src/services/apiClient.ts`
- `frontend/src/types/contract.ts`、`bridge.ts`
- `frontend/src/components/settings/SettingsTransferModals.tsx`

## 5. Mock / Real 边界

| 验证项 | 性质 |
|---|---|
| NetworkPolicy 选择、回退、401/403/超时/503 不重试 | MockTransport 单元测试 |
| DNS/代理/TLS/超时/鉴权错误映射 | 单元测试 + 真实负向脚本 |
| 导出不含 network/代理密码、导入保留目标机配置 | 纯函数 + Electron SecretStore/merge 测试 |
| Electron 环境代理剔除与系统代理注入 | Node 单测 |
| LLM `/models`、Embedding、DashScope ASR WS | **真实 Windows + 真实 DashScope Key** |
| 真实直连/系统代理/自定义代理与死环境代理污染 | **真实网络** |

## 6. 回滚方案

1. 后端回退 `NetworkPolicy` 接入，恢复各 Provider 旧连接逻辑（无需数据库回滚，network 仅为 settings JSON 嵌套字段）；
2. 前端隐藏「网络」设置页并撤回 `getSystemProxyInfo` / 诊断入口；
3. Electron 恢复 `NO_PROXY` 与旧环境继承逻辑（不建议，会重新引入跨电脑漂移）；
4. 导出/导入本就不含 network，回滚不会破坏用户模型配置。

## 7. 遗留风险与限制

- Windows 系统代理在 Electron 启动后端时解析；修改系统代理后需在 UI 重启本地引擎；
- PAC 当前以 DashScope 目标样例解析；若企业 PAC 按域名返回不同代理，建议使用自定义代理（UI 已提示）；
- Windows 集成代理认证无法转交 Python，407 会明确映射为 `NETWORK_PROXY_FAILED`；
- SOCKS 代理通过 `python-socks[asyncio]` 支持；源码环境若未重新安装依赖，会明确返回 `NETWORK_PROXY_FAILED` 并提示安装，不会误报服务商不可达；本次真实代理验收使用 HTTP 代理路径；
- 生产环境仍需真实用户 Key 验收；本次已使用本机既有真实 DashScope Key，但未记录或输出密钥。
