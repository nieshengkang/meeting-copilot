# CCR-003 — 本机网络策略、直连优先与可配置代理

- **状态**：`APPROVED`（2026-11-25 需求发起人明确批准；对应 [14-Wave10-跨电脑网络策略增量裁决-v1.0.md](../../docs/01-prd/14-Wave10-跨电脑网络策略增量裁决-v1.0.md)）
- **提出方**：主控 AI
- **关联分支**：`codex/local-network-policy`
- **涉及契约**：
  - [01-Local-Core-Contract-v0.1.md](../../docs/04-api/01-Local-Core-Contract-v0.1.md) §1, §2.3, §3.2, §3.3, §3.4, §3.5
  - 新增 §3.6 网络诊断
- **实施优先级**：P0 直连优先与错误区分 → P1 系统代理/自定义代理

---

## 1. 发现的问题

1. LLM/Embedding 远端请求使用 `trust_env=True`，DashScope ASR WS 使用 `proxy=True`；二者仅读取环境变量，不等于 Windows 系统代理，且会继承另一台电脑无关的代理环境。
2. `auto` 语义缺失：直连失败后无法按策略回退，也无法避免在 401/403 时错误重试。
3. 网络异常统一映射为 `PROVIDER_UNREACHABLE`，用户无法区分 DNS、代理、TLS、超时与 API Key 问题。
4. 设置导入会整体替换非敏感设置；若不显式保留目标电脑 network，会把源电脑网络配置（若未来加入）带到目标电脑。当前导出虽无 network，但契约必须锁定该边界。
5. 代理密码没有独立的安全存储与运行期同步路径。

## 2. 批准的契约增量

### 2.1 本机 network 设置（非敏感）

`GET /api/v1/settings` 与 `PUT /api/v1/settings` 新增：

```json
{
  "network": {
    "mode": "auto",
    "proxy_url": "",
    "proxy_username": "",
    "no_proxy": "localhost,127.0.0.1",
    "has_proxy_password": false
  }
}
```

- `mode`: `auto | direct | system | custom`，默认 `auto`。
- `proxy_url`: 仅允许 `http://`、`https://`、`socks5://`、`socks5h://`，不得内嵌用户名/密码。
- `proxy_username`: 可选的 HTTP/SOCKS 代理用户名，非敏感。
- `no_proxy`: 逗号分隔的直连主机/域名列表；`localhost`、`127.0.0.1` 永远直连。
- `has_proxy_password`: 只读瞬时字段，不得持久化；客户端传入时忽略。
- `PUT` 时 `network` 可省略（向后兼容旧客户端/导入路径）；省略表示保留目标电脑现有 network。
- 代理密码不属于本接口；仅通过 §2.2 进入 Python 内存。

### 2.2 代理密码安全同步

扩展 `PUT /api/v1/runtime/secrets`：

```json
{
  "asr": null,
  "llm_keys": {},
  "embedding_api_key": null,
  "proxy_password": "optional-runtime-secret"
}
```

`RuntimeSecretsResponse` 向后兼容新增 `proxy_configured: boolean`。

约束：

- Electron 使用 `safeStorage` 持久化代理密码；
- Python 仅内存持有；
- 不得进入 SQLite、日志、错误 details、导出包或诊断响应；
- 导入设置不得覆盖目标电脑现有代理密码。

### 2.3 启动环境变量（Electron → Python）

新增可选：

| 环境变量 | 取值 | 说明 |
|---|---|---|
| `MC_SYSTEM_PROXY_STATE` | `unavailable` / `direct` / `proxy` | Electron 在 spawn 前通过 `session.resolveProxy` 解析；裸进程默认 `unavailable` |
| `MC_SYSTEM_PROXY_URL` | URL | 仅 `state=proxy` 时必填；不含凭据 |

Electron 不得无条件继承 `HTTP_PROXY` / `HTTPS_PROXY` / `ALL_PROXY`（含小写），必须从子进程环境中显式剔除。`NO_PROXY` 仅保留环回保护与用户配置的 `network.no_proxy`（由 NetworkPolicy 消费）。

### 2.4 统一 NetworkPolicy 语义

- `direct`: 单次直连；`trust_env=False`，WS `proxy=None`。
- `system`: 使用 Electron 注入的系统代理状态；`unavailable` 时返回 `NETWORK_PROXY_FAILED`，不得静默直连或报 `PROVIDER_UNREACHABLE`。
- `custom`: 使用 `network.proxy_url` + 内存代理密码；缺 URL 返回 `NETWORK_PROXY_FAILED`。
- `auto`: `[direct]`，仅当系统代理已解析为 `proxy` 时追加 `[system-proxy]`；只有 DNS/连接/TLS 失败才回退。
- 环回地址与 `no_proxy` 命中项始终直连。
- LLM、Embedding 与 DashScope ASR WebSocket 共用同一策略实例语义。

### 2.5 标准错误码增量

| Code | HTTP | 语义 |
|---|---|---|
| `NETWORK_DNS_FAILED` | 502 | 目标或代理解析域名失败（gaierror / getaddrinfo） |
| `NETWORK_PROXY_FAILED` | 502 | 代理未配置、无法连接、认证失败或系统代理解析不可用 |
| `NETWORK_TLS_FAILED` | 502 | TLS 握手/证书错误 |
| `PROVIDER_TIMEOUT` | 504 | 连接或请求超时（现有） |
| `PROVIDER_AUTH_FAILED` | 502 | 上游 401/403/InvalidApiKey（现有） |
| `PROVIDER_UNREACHABLE` | 502 | 其他连接/协议/HTTP 业务错误的最后兜底 |

错误 `details.network` 允许包含：

```json
{
  "mode": "auto",
  "attempt": "direct",
  "proxy_used": false,
  "proxy_source": "system",
  "stage": "dns",
  "exception_type": "gaierror",
  "advice": "检查网络/DNS，或切换到自定义代理"
}
```

严禁包含 API Key、代理密码、Authorization、完整带凭据代理 URL 或请求体。

### 2.6 新增网络诊断

`POST /api/v1/network/diagnose`（鉴权）：

```json
{ "timeout_ms": 5000 }
```

Response：

```json
{
  "mode": "auto",
  "proxy": {
    "configured": true,
    "source": "system",
    "url": "http://127.0.0.1:7890"
  },
  "ok": false,
  "checks": [
    {
      "id": "llm_dns",
      "service": "llm",
      "stage": "dns",
      "status": "failed",
      "latency_ms": 21,
      "code": "NETWORK_DNS_FAILED",
      "message": "LLM 域名解析失败",
      "advice": "检查网络/DNS，或切换到自定义代理",
      "via": "direct"
    }
  ]
}
```

诊断至少覆盖：

- LLM：DNS、TCP 443、HTTPS `/models`；
- Embedding：DNS、TCP 443、HTTPS `/models`；
- DashScope ASR：DNS、TCP 443、WebSocket 握手；
- 当前代理（如有）：DNS、TCP、配置可用性。

### 2.7 导出/导入边界（格式版本不变）

- `PortableAppSettings` 不新增 `network` 字段；
- 导出文档 `settings` 中不得出现 `network`、`proxy_url`、`proxy_username`、`no_proxy` 或代理密码；
- 导出加密秘密块不得包含 `proxy_password`；
- `applySettingsImportBundle` 必须读取并保留目标电脑 `audio.output_device_id`、`audio.input_device_id`、整个 `network` 对象与代理密码；
- 导入后目标电脑可继续使用自己的直连/系统/自定义代理。

### 2.8 SQLite / Schema

- **无数据库 Schema 迁移**；network 作为 `app_settings_v1` JSON 的嵌套节存储。
- 代理密码不写入 SQLite，不新增明文列。

## 3. 影响范围

- 后端：`core/network.py`（新增）、`providers/openai_compat.py`、`providers/dashscope_asr.py`、`providers/registry.py`、设置与诊断 API、内存密钥。
- Electron：`backendManager.ts`、`main.ts`、`secretStore.ts`、`preload.ts`、`types.ts`、系统代理解析模块。
- 前端：设置类型/store、新增网络设置面板、网络诊断、导入导出说明与保留逻辑。
- 文档：Contract 01、本 CCR、14 号增量裁决、验收证据。

## 4. 风险与回滚

- 风险：系统代理依赖 Electron 启动时解析，Windows 代理变更后需重启后端；UI 必须明确提示。
- 风险：部分企业 PAC/代理需要 Windows 凭据，Python 端可能得到 407；映射为 `NETWORK_PROXY_FAILED`，提示使用支持凭据的自定义代理或直连。
- 回滚：前端隐藏网络入口并恢复后端 provider 旧连接逻辑；保留导入/导出不含 network 的兼容性。无需数据迁移回滚。

## 5. 验收边界

- Mock/单元/契约测试可证明策略选择、错误映射、导出脱敏与保留逻辑；
- 真实 Windows 网络验收必须分别记录 Direct / System / Custom 路径，并明确未配置真实 API Key 时 `/models` 的 401 只证明 TLS/网络可达、不证明鉴权成功；
- 不得将 MockTransport、模拟代理或伪造 WebSocket 通过冒充真实 DashScope 联调通过。
