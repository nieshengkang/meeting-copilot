# 01 — Local Core Contract v0.1（M1 骨架通信契约）

- **状态**：Approved（随 Wave 1 批准生效；2026-12-11 依 [CCR-007](../../planning/ccr/CCR-007-docs-alignment-with-current-implementation.md) 修订，修订点见文末「修订记录」）
- **适用阶段**：Wave 1（M1 骨架：子进程启动、鉴权、设置与密钥同步、连通性测试、WebSocket 基础通道）
- **权威依据**：[01-SSOT-Meeting-Copilot-v1.0.md](../00-ssot/01-SSOT-Meeting-Copilot-v1.0.md)、[01-技术基线-v1.0.md](../02-architecture/01-技术基线-v1.0.md)

---

## 1. 进程启动与发现约定（Electron → Python）

Electron 主进程启动 Python 后端子进程时，通过环境变量注入运行参数：

| 环境变量 | 说明 | 必填 |
|---|---|---|
| `MC_HOST` | 固定 `127.0.0.1`（后端如检测到非环回地址直接拒绝启动） | 是 |
| `MC_PORT` | 监听端口（`0` 表示由 OS 分配随机可用端口；或由主进程探测空闲端口后传入） | 是 |
| `MC_AUTH_TOKEN` | 32 字节以上高熵随机字符串，用于鉴权 | 是 |
| `MC_DATA_DIR` | 本机应用数据目录（`meeting_copilot.db`、`kb_files/`、`lancedb/`、`logs/` 存放位置；后端日志写 `stderr`，并按天滚动落盘到 `logs/backend-YYYY-MM-DD.log`，见 §3.7 与 [CCR-014](../../planning/ccr/CCR-014-observability-reentry-draft.md)） | 是 |
| `MC_LOG_LEVEL` | `DEBUG` / `INFO` / `WARNING` / `ERROR` / `CRITICAL`（默认 `INFO`） | 否 |
| `MC_LOG_FILE_ENABLED` | `true` / `false`（默认 `true`；`false` 时后端日志只写 `stderr`，不创建 `logs/` 目录、不落盘） | 否 |
| `MC_RUNTIME_PROFILE` | `production` / `development`（Electron 打包版与默认桌面启动注入 `production`；裸进程/CI 默认 `development`，见 CCR-002） | 否 |
| `MC_REAL_AUDIO_CAPTURE` | `true` / `false`（未传时由 `MC_RUNTIME_PROFILE` 派生：`production` 为 `true`，`development` 为 `false`） | 否 |
| `MC_SYSTEM_PROXY_STATE` | `unavailable` / `direct` / `proxy`（由 Electron 在 spawn 前通过 Windows `session.resolveProxy` 解析；裸进程默认 `unavailable`，见 CCR-003） | 否 |
| `MC_SYSTEM_PROXY_URL` | 仅 `MC_SYSTEM_PROXY_STATE=proxy` 时必填；不含凭据 | 否 |

> Electron 启动受管后端时必须显式剔除继承的 `HTTP_PROXY` / `HTTPS_PROXY` / `ALL_PROXY`（含小写）。远端请求的代理路径仅由本机 `settings.network` 与上述显式系统代理状态决定，`trust_env=True` 不得作为运行时网络策略。
>
> **Wave 22 约束（CCR-024，2026-12-25，技术契约已按复审整改待终审 · 尚未实施）**：采用随审签方案 A——桌面核心能力在隔离专题分支完成核心全量验收（S1～S6、S8、S9、S10-A、S11～S13）后再整体合入 `develop`，**不新增桌面运行期开关或新环境变量**；未验收代码不合入 `develop`、不打入生产包。`CORSMiddleware` 仅对既有允许本机来源新增 `expose_headers=["Content-Disposition"]`（不放宽来源、方法与鉴权）；查询串剥离须在 `SecretRedactingFilter` 中实现（覆盖 `stderr`、`DailyRotatingFileHandler`、`RecentErrorBufferHandler` 三处出口），对 `/api/v1/action-items` 及 `/api/v1/action-items/export` 的全部 HTTP 状态码（含 `401/405/422/500`）移除完整查询串（防 `q` / `owner` 隐私泄漏）。

Electron 主进程自身读取（不注入后端）与可选覆盖变量：

| 环境变量 | 读取方 | 说明 |
|---|---|---|
| `MC_PYTHON_BIN` | Electron | 源码态指定 Python 解释器（缺省回退 `python`；打包态使用 sidecar exe） |
| `MC_BACKEND_CWD` | Electron | 源码态后端工作目录（缺省 `<repo>/backend`） |
| `MC_BACKEND_URL` | Electron | 外部后端模式：连接已启动的 `http://127.0.0.1:<port>`，不 spawn 子进程 |
| `MC_AUTH_TOKEN` | Electron | 外部后端模式下复用的鉴权 token（≥ 32 字符）；受管模式下由主进程随机生成 |
| `MC_DATA_DIR` | Electron | 覆盖数据目录（缺省 `<userData>/data`） |
| `MC_RENDERER_URL` | Electron | 开发态渲染层 dev server 地址 |
| `MC_DISABLE_SPLASH` | Electron | `=1` 时跳过启动加载窗 |
| `MC_DIARIZATION_MODELS_DIR` | Python | 覆盖本地声纹模型目录（缺省 `backend/models/diarization`；冻结态为 `_MEIPASS/models/diarization`） |

当 `MC_PORT=0` 时，Python 后端在监听就绪后，向 `stdout` 输出单行 JSON 握手信号并 flush：

```json
{"event":"server.ready","host":"127.0.0.1","port":54321,"version":"1.9.0"}
```

Electron 主进程读取该握手信号后，再调用 `GET /api/v1/health` 确认服务存活。

`version` 为产品版本号，与 `frontend/package.json` 保持一致（后端常量 `app.APP_VERSION` 与 `backend/pyproject.toml` 同步更新）；Electron 解析握手时对缺失 `version` 的兜底值同为当前产品版本。

---

## 2. 鉴权与统一响应格式

### 2.1 鉴权
- REST（除 `/api/v1/health`）：请求头必须包含 `X-MC-Token: <MC_AUTH_TOKEN>`；缺失或错误返回 HTTP `401`。
- WebSocket（`/ws/events`）：优先通过子协议或 query `?token=<MC_AUTH_TOKEN>`（仅限 `127.0.0.1` 本机环回）；校验失败立即以 Close Code `4401` 关闭连接。

### 2.2 错误响应格式
```json
{
  "error": {
    "code": "UNAUTHORIZED",
    "message": "Invalid or missing auth token",
    "details": {}
  }
}
```

### 2.3 M1 标准错误码
| Code | HTTP Status | 含义 |
|---|---|---|
| `UNAUTHORIZED` | 401 | Token 缺失或无效 |
| `VALIDATION_ERROR` | 422 | 参数校验失败 |
| `PROVIDER_NOT_CONFIGURED` | 400 | 对应服务商未配置必要参数或密钥 |
| `PROVIDER_AUTH_FAILED` | 502 | 上游服务商鉴权失败（如 API Key 无效） |
| `PROVIDER_TIMEOUT` | 504 | 连通性测试超时 |
| `NETWORK_DNS_FAILED` | 502 | 域名解析失败（gaierror / getaddrinfo） |
| `NETWORK_PROXY_FAILED` | 502 | 代理未配置、连接失败、认证失败或系统代理解析不可用 |
| `NETWORK_TLS_FAILED` | 502 | TLS 握手、证书或企业网络拦截错误 |
| `PROVIDER_UNREACHABLE` | 502 | 其他连接/协议/HTTP 业务错误的最后兜底 |
| `INTERNAL_ERROR` | 500 | 未预期内部错误（严禁泄露密钥或堆栈敏感信息） |
| `METHOD_NOT_ALLOWED` | 405 | HTTP 方法不被允许（如非 `GET` 访问静态保留路径 `/api/v1/action-items/export`，鉴权后直返 `405` 并附 `Allow: GET`；`400/422` 禁回显用户输入原值） |

> 跨契约错误码引用：Wave 22（[CCR-024](../../planning/ccr/CCR-024-structured-action-items-and-summary-templates-draft.md)，尚未实施）在 [Contract 05 §3.5](05-Summary-History-Glossary-Usage-Contract-v0.1.md#35-m5-及-wave-22-新增标准错误码) 新增 `ACTION_ITEM_NOT_FOUND`（404）、`ACTION_ITEM_CONFLICT`（409）、`SUMMARY_CONFLICT`（409），并复用 `TRANSCRIPT_NOT_FOUND`（404）与 `VALIDATION_ERROR`（导出格式 400 / 参数校验与超限 422）。

---

## 3. REST 接口清单（M1）

### 3.1 健康检查（免鉴权，仅状态）
- `GET /api/v1/health`
- Response `200`（严格保持最小免鉴权字段集，运行模式与能力状态经鉴权 WS `status` 下发）：
```json
{
  "status": "ok",
  "version": "1.9.0",
  "uptime_ms": 1234
}
```

### 3.2 获取非敏感设置
- `GET /api/v1/settings`（需鉴权）
- Response `200`（**严禁返回任何明文密钥**，仅返回 `has_secret` 布尔标记）：
```json
{
  "audio": {
    "output_device_id": "default",
    "input_device_id": "default",
    "mic_enabled": true,
    "remote_diarization_enabled": true,
    "diarization_match_threshold": 0.54,
    "asr_max_sentence_silence_ms": 500
  },
  "asr": {
    "provider": "mock",
    "app_id": "",
    "engine": "16k_zh",
    "hotwords_enabled": false,
    "has_credentials": false
  },
  "llm": {
    "primary_profile_id": "default-mock",
    "fallback_profile_id": null,
    "profiles": [
      {
        "id": "default-mock",
        "name": "Mock LLM (本地演示)",
        "provider": "mock",
        "base_url": "",
        "model": "mock-gpt",
        "has_api_key": false
      }
    ]
  },
  "embedding": {
    "provider": "mock",
    "base_url": "",
    "model": "mock-embed",
    "has_api_key": false
  },
  "explain": {
    "verbosity": "standard",
    "explain_self": false,
    "pause_seconds": 2.0,
    "max_chars": 150,
    "max_seconds": 45
  },
  "network": {
    "mode": "auto",
    "proxy_url": "",
    "proxy_username": "",
    "no_proxy": "localhost,127.0.0.1",
    "has_proxy_password": false
  }
}
```

`network` 属于本机配置（非敏感），语义见 CCR-003：
- `mode`: `auto | direct | system | custom`，默认 `auto`；
- `proxy_url` 仅允许 `http://` / `https://` / `socks5://` / `socks5h://`，不得内嵌用户名或密码；
- `proxy_username` 非敏感；代理密码只通过 §3.4 运行时密钥同步；
- SOCKS 代理需要后端安装 `python-socks[asyncio]`（WebSocket）与 `socksio`（httpx）；依赖缺失时返回 `NETWORK_PROXY_FAILED`，不得误报服务商不可达；
- `no_proxy` 为逗号分隔直连规则，`localhost`、`127.0.0.1`、`::1` 永远直连；
- `has_proxy_password` 为只读瞬时字段，不得持久化。

`audio` 新增 Wave 10（CCR-003 / v1.4.0）向后兼容字段：
- `remote_diarization_enabled`: 默认 `true`；关闭后所有 `loopback` 固定归入 `spk_other`，回退 v1.3.0 行为；
- `diarization_match_threshold`: 余弦相似度匹配阈值，范围 `[0.40, 0.75]`，默认 `0.54`；
- `asr_max_sentence_silence_ms`: 实时 ASR 断句静音阈值，范围 `[250, 1200]`，默认 `500`（同时启用标点预测、关闭语义断句）。

`explain` 可选扩展字段（后端 `ExplainSettingsConfig` 读取；默认设置与设置页未暴露，仅 API 层可调）：
- `min_chars`: 寒暄过滤最小字符数，默认 `15`；
- `speaker_switch_min_chars`: 说话人切换成段阈值，默认 `90`。

`asr` 新增 Wave 12（CCR-005 / v1.6.0）向后兼容扩展：
- `provider`: `"mock" | "volcengine" | "dashscope" | "tencent"`（兼容 `"aliyun" | "alibaba"` 别名）；
- `app_id`: 火山引擎存放非敏感 `APP ID`（握手头 `X-Api-App-Key`），腾讯云存放 `AppID`，百炼保持 `""`；
- `engine`:
  - `volcengine`：`"seedasr_twopass"`（默认推荐：`volc.seedasr.sauc.duration` + `bigmodel_async` + 二遍精修）| `"seedasr_streaming"`（2.0 纯流式）| `"bigmodel_twopass"`（1.0 资源包兼容档）；未知残留值自动纠偏为 `"seedasr_twopass"`；
  - `dashscope`：`"paraformer-realtime-v2"`（默认兼容）| `"fun-asr-realtime"` | `"qwen3-asr-flash-realtime"`；未知残留值自动纠偏为 `"paraformer-realtime-v2"`；
  - `tencent`：`"16k_zh"` | `"16k_zh_large"`。

### 3.3 更新非敏感设置
- `PUT /api/v1/settings`（需鉴权）
- Request：同 `GET /api/v1/settings` 结构（忽略客户端传入的 `has_*` 字段），持久化到本机非敏感配置存储（SQLite/settings 表）。
- `network` 可省略：省略表示保留目标电脑当前 network 配置（用于旧客户端与设置导入路径，防止跨电脑覆盖代理）。
- Response `200`：返回更新后的非敏感设置（同 3.2）。

### 3.4 运行时同步密钥到 Python 内存（不落盘）
- `PUT /api/v1/runtime/secrets`（需鉴权）
- 由 Electron 主进程从 `safeStorage` 解密后下发，Python 仅保存在进程内存中，**绝不落盘、绝不写日志**。
- Request:
```json
{
  "asr": {
    "secret_id": "...",
    "secret_key": "..."
  },
  "llm_keys": {
    "profile-id-1": "sk-..."
  },
  "embedding_api_key": "sk-...",
  "proxy_password": "optional-runtime-secret"
}
```
- Response `200`:
```json
{
  "synced": true,
  "asr_configured": true,
  "llm_key_count": 1,
  "embedding_configured": true,
  "proxy_configured": false
}
```
- `proxy_password` 由 Electron 从 `safeStorage` 解密后同步；Python 仅内存持有，绝不写入 SQLite、日志、错误 details 或导出包。
- `asr` 双字段密钥映射（CCR-005）：
  - `volcengine`：`secret_id` 存当前 `app_id`（或非空占位 `"volcengine"`），`secret_key` 存火山控制台 `Access Token`（`X-Api-Access-Key`）；
  - `dashscope`：`secret_id` 存非空占位（如 `"dashscope"`），`secret_key` 存百炼 `API Key`；
  - `tencent`：`secret_id` 存 `SecretId`，`secret_key` 存 `SecretKey`。

### 3.5 服务连通性测试
- `POST /api/v1/connectivity/test`（需鉴权）
- Request:
```json
{
  "target": "asr | llm | embedding",
  "profile_id": "optional-llm-profile-id",
  "timeout_ms": 5000
}
```
- Response `200`:
```json
{
  "target": "llm",
  "provider": "mock",
  "ok": true,
  "latency_ms": 12,
  "message": "Mock LLM provider ready (not real remote API)",
  "is_mock": true
}
```
> **Anti-Fake 约束**：当使用 Mock Provider 时，`is_mock` 必须为 `true`，且 `message` 必须明确标注为模拟模式，前端 UI 须展示「模拟模式」徽标，不得伪装为真实云端连通。

网络异常必须按 §2.3 区分为 `NETWORK_DNS_FAILED` / `NETWORK_PROXY_FAILED` / `NETWORK_TLS_FAILED` / `PROVIDER_TIMEOUT` / `PROVIDER_AUTH_FAILED`；禁止一律返回 `PROVIDER_UNREACHABLE`。错误 `details.network` 可包含 `mode`、`attempt`、`proxy_used`、`proxy_source`、`stage`、`exception_type`、`advice`、`http_status`、`upstream_code`、`upstream_message`，严禁包含 API Key、代理密码或带凭据代理 URL。

`http_status` / `upstream_code` / `upstream_message` 仅出现在 HTTP 状态错误（`stage = "http_status"`）且仅适用于 OpenAI 兼容的 LLM / Embedding 通道（[CCR-019](../../planning/ccr/CCR-019-upstream-error-detail-and-advice.md)）：
- `upstream_code` 只取 JSON 错误体的 `error.code` / `error.type` / `code` / `error_code`；`upstream_message` 只取 `error.message` / `message` / `error_message` / `detail`；字符串 `error`、非 JSON、HTML、非对象错误体与嵌套非标量字段**一律不透传**；
- 提取值按原文经 `redact_text(text, 运行期密钥值)` 脱敏 → 折叠空白 → **再脱敏一次** → 截断（`upstream_code ≤ 80`、`upstream_message ≤ 240` 字符）；运行期密钥的**折叠形态**一并加入脱敏列表；解析上限 `8 KB`（按字节；流式路径同时停止读取，缓冲路径仅限解析与拷贝）；
- **fail-closed**：未注入运行期密钥提供者 / 提供者抛错 / 存在 `< 4` 字符密钥时**完全不透传**上游字段，并在日志中以 `upstream_detail=suppressed`（不含内容）留痕；
- **`message` 不变**（上游详情只在 `details.network`，因此不进入 UI、落库 `error_message` 与下游 `%s` 日志）；错误码映射不变（401/403 → `PROVIDER_AUTH_FAILED`，407 → `NETWORK_PROXY_FAILED`，其余 → `PROVIDER_UNREACHABLE`）；
- `advice` 动态文案仅对 HTTP `400 / 401 / 403 / 429` 生效，其余状态码保持 `ADVICE_BY_CODE` 静态建议；文案清单见 CCR-019 §3；
- 日志 `provider_http_status_error` 只记录已脱敏的 `upstream_code` 与 `upstream_detail` 状态（`extracted` / `none` / `suppressed`），**不记录 `upstream_message`**；
- 前端不展示 `upstream_code` / `upstream_message`（设置页仍为 `[code] message · advice`），不新增 UI。
- **Wave 22 行动项非流式调用兼容重试约束（CCR-024 G1-04，尚未实施）**：行动项提取沿用上述 CCR-019 白名单、`8 KB` 上限、两次脱敏与 fail-closed 机制；**严禁复制 `openai_compat.py:372-375` 对 `httpx.RemoteProtocolError` 的 `stale_retry` 重放**（`RemoteProtocolError` / `ReadError` / `WriteError` / `ReadTimeout` 仅淘汰坏连接后立刻报错，仅建连前错误 `ConnectError` / `ConnectTimeout` / `PoolTimeout` 允许池重建或代理回退）；单次超时取 `min(60s, remaining_total_300s)`，每窗发送前检查总预算耗尽即抛 `504 PROVIDER_TIMEOUT`；仅当 `details.network.stage == "http_status"`、`http_status in {400, 422}` 且白名单脱敏证据明确指出不支持 `response_format` 时，允许同一真实 Provider 每逻辑提取任务执行**一次**去除 `response_format` 的兼容重试；禁止扫描原始响应体或透传 `error.param`，其余错误均不重试。

### 3.6 网络诊断
- `POST /api/v1/network/diagnose`（需鉴权）
- Request：
```json
{
  "timeout_ms": 5000
}
```
- Response `200`：
```json
{
  "mode": "auto",
  "proxy": {
    "configured": true,
    "source": "system",
    "url": "http://127.0.0.1:7890",
    "has_credentials": false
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
      "advice": "检查本机网络与 DNS；若仅代理可用，请切换系统代理或自定义代理",
      "via": "direct"
    }
  ]
}
```
- `checks` 至少覆盖 LLM（DNS、TCP 443、HTTPS `/models`）、Embedding（DNS、TCP 443、HTTPS `/models`）、当前配置的真实 ASR（`volcengine` `openspeech.bytedance.com` / `dashscope` `/api-ws/v1/inference` 或 `/api-ws/v1/realtime` / `tencent` `asr.cloud.tencent.com` 的 DNS、TCP 443 与受 `NetworkPolicy` 管控的连通性握手）与当前代理（config/DNS/TCP，如有）。
- `status`: `ok | failed | skipped`；`via`: `direct | proxy | none`。Mock 服务必须显示 `skipped`，不得伪装真实探测。
- 诊断响应不得包含 API Key、代理密码或完整凭据 URL。

### 3.7 诊断包导出（脱敏，CCR-014）

- `GET /api/v1/diagnostics/export`（需鉴权；无 / 错 Token 返回 HTTP `401` `UNAUTHORIZED`）
- 无查询参数、无请求体；**只读**，不改变会议、知识库或设置数据。
- Response `200`：
  - `Content-Type: application/zip`
  - `Content-Disposition: attachment; filename="meeting-copilot-diagnostics-YYYY-MM-DD.zip"`（导出时的本机日期）
  - `Cache-Control: no-store`
- zip 内容（白名单组装，不读取任何业务正文）：

| 路径 | 内容 |
|---|---|
| `diagnostics.json` | 应用版本 / Schema 版本、OS、Python 版本、运行时 profile、feature flags、ASR / LLM / Embedding 的 provider 与模型名（**无 Key**）、`ws_events`（按事件名计数，仅计数）、`recent_errors`（最近错误摘要，已脱敏）、`runtime.log_file_enabled` / `runtime.logs_included`、日志文件清单（每项 `name` / `source`（`backend` | `electron`）/ `bytes`） |
| `settings.json` | 设置快照（白名单字段 + 既有脱敏；无密钥 / 代理密码；URL 内嵌凭据剥离） |
| `logs/backend-YYYY-MM-DD.log`、`logs/electron-YYYY-MM-DD.log` | 后端与 Electron 主进程最近 7 天日志（主进程写入前已脱敏；导出时两者都再做一次运行期密钥脱敏；开关开启且尚无日志时可为空）。其它前缀的日志文件一律不进包 |

- **不得包含**（SSOT §4.5）：音频、转写正文、知识库正文、任何密钥、声纹向量。
- **fail-closed**：`MC_LOG_FILE_ENABLED=false` 时诊断包**不含 `logs/` 目录**（磁盘上残留的历史日志也不导出），`diagnostics.json` 记录 `runtime.log_file_enabled=false`、`runtime.logs_included=false`、`logs.included=false`；开关开启时行为不变（`logs_included=true`）。
- 后端文件日志：`MC_DATA_DIR/logs/backend-YYYY-MM-DD.log` 按本机自然日滚动，保留 7 天、总量上限 50 MB（超限删最旧；当日文件不删），沿用 `SecretRedactingFilter`；`stderr` 输出保留。导出时对日志再做一次运行期密钥脱敏，覆盖「密钥同步前写入」的漏网行。
- WS 事件计数为进程内存计数器（进程重启归零），只统计事件名，不含 payload。
- 包内日志体积上限约为两个 50 MB（后端与主进程各自限额）；`runtime.log_max_total_bytes` 仅表示后端上限。

### 3.8 本地只读 MCP 进程（stdio，CCR-013）

- 入口：`python -m app.mcp_server`，**stdio** 传输（JSON-RPC 2.0 帧：`initialize` / `tools/list` / `tools/call`），由外部 MCP 客户端（Claude Desktop / Cursor / Codex）自行拉起；**不随桌面端启动**、**不监听任何端口**、**不需要 `MC_AUTH_TOKEN`**。
- 以 `mode=ro` **只读**打开 `MC_DATA_DIR/meeting_copilot.db`（`PRAGMA query_only=ON`）、不写数据、不读取密钥、**不发任何网络请求**（不调 provider / Embedding / LLM）。
- **与 §2.1 鉴权红线的关系**：§2.1 约束的是监听 TCP 的 REST / WS 服务；stdio 进程无端口、无网络面、只读，不构成新的鉴权面。
- **只读工具集（8 个）**：`list_meetings`、`get_meeting`、`get_transcript`、`get_summary`、`search_meetings`、`search_kb`、`list_terms`、`get_usage`（入参 / 返回见 CCR-013 §3）。
- **禁止暴露**：`explanations`、`meeting_qas`、`utterance_voiceprints`、`app_settings` 原文、密钥、原始音频路径。
  - **Wave 22 目标 Schema v8 隔离守卫（CCR-024 S10-A，尚未实施）**：数据库升级至目标 v8 后，上述原 8 个工具**继续严格隔离** `action_items`、`action_item_requests`、`action_item_suppressions`、`summaries.template_id`、`summaries.revision` 及 `meetings.action_revision`（保留 `search_kb` 原有知识库文档 `version`）。
- `search_kb` 仅本地 BM25（`jieba` + `rank_bm25`），返回 `is_mock: true`；**不做向量检索**。
- 返回上限：`get_transcript` 默认 200 句/页；单条 `content` ≤ 4,000 字符。
- 配套：安装包附 `meeting-copilot-mcp.cmd` 启动器 + `docs/09-deployment/` 配置示例；**零新增依赖**（不引官方 `mcp` SDK）。

#### 3.8.1 可选第 9 个只读工具 `list_action_items`（Wave 22 / CCR-025 / 24 号裁决，`技术契约已按复审整改待终审 · 尚未实施`）

> 本节为 2026-12-25 承接 GOV-001 交接并按人工 CTO 批复完成独立复审整改的目标契约（G2-01～G2-05），**现行 `v1.13.3` 安装版仍只有上述 8 个只读工具，尚未实施、未授权开工。**

- **三重准入、唯一构建门控常量与默认关闭（`REV-B-03`）**：仅当**① 代码级门控常量启用**（`backend/app/mcp/tools.py` 中 `MCP_ACTION_ITEMS_BUILD_ENABLED: bool = False`，默认 `False`、**严禁提供环境变量覆盖**，单测经构造参数注入验证，未来正式生产启用须人工 CTO 单独批准改常量）**+ ② 有效 Schema v8**（`schema_migrations.version=8`，真实表 `meetings`/`action_items` 及关键元数据校验通过）**+ ③ 显式完整启动参数 `--enable-action-items`**（`build_parser()` 强制 `allow_abbrev=False`）三者同时满足时，该独立进程才追加 `list_action_items`。拒绝参数缩写及工具参数注入；不随桌面端启动、不新增桌面开关/常驻进程/REST/WS/Schema/第三方依赖。
- **实例级隔离、单只读快照与统一鉴权（`REV-B-03`）**：禁止修改全局 `TOOL_DEFINITIONS` / `TOOL_NAMES`，须按进程实例构造有效工具列表；`tools/list`、`tools/call` 与底层 `dispatch` 共享同一权限校验，`list_action_items` 必须使用 `isolation_level=None` + 显式 `BEGIN`（`finally` 中 `ROLLBACK`），确保 v8 复核与查询在同一只读事务快照完成，失效即本进程撤权且不可自动升权。猜名、缓存调用、批量请求、直调分发及另一进程的授权状态均不得绕过（拒绝返回 `-32602`）。
- **只读、安全 URI 与行范围隔离（`REV-M-02`）**：`open_readonly` 对路径中的 `?`/`#`/`%` 做安全 URI 百分号编码；沿用 `mode=ro` + `PRAGMA query_only=ON`，不监听端口、不联网、不读取密钥、不建库不迁移不解析纪要兜底。仅查询 `action_items a INNER JOIN meetings m ON m.id=a.meeting_id` 中满足 `m.status='ended' AND m.source_mode='live' AND a.is_mock=0` 的行。
- **入参约束**（`additionalProperties=false`，在 `arguments or {}` 归一化前校验；拒绝显式 `null`/布尔/数组/标量/额外键）：
  - `meeting_id?`：字符串（去空白 `1–128` 字符，省略则跨会议）；
  - `status?`：`open | done | cancelled | all`（默认 `open`）；
  - `owner?`：字符串（去空白 `1–120` 字符，负责人姓名快照精确匹配，通配符作字面量）；
  - `limit?`：JSON 整数 `1–100`（默认 `20`）；
  - `offset?`：JSON 整数 `0–2147483647`（默认 `0`）。
- **严格 10 字段返回白名单**（禁止扩充其他字段；`evidence_status="verified"` 仅表原文已定位，不证明承诺成立）：
  `meeting_id`、`title`、`owner_name`、`due_text`、`priority`、`status`、`origin`、`evidence_status`、`source_mode`、`is_mock`。
  - 禁出任务 ID、说话人 ID、原句 ID、时间和引文、模板、模型、服务商、版本、稳定键、请求、删除标记及 §3.8 原有禁止内容。
- **分页、协议、容错与脱敏错误（`REV-B-03`、`REV-M-02`、`F-3`）**：沿用 JSON-RPC 2.0 换行帧；`McpServer.handle()` 校验 `params` 缺省/`None` 或为 `dict`（非对象对带 `id` 请求统一返 **`-32602`**，顶层非对象 `message` 保持 `-32600`；无 `id` 通知即使 `params` 非法也一律静默返回 `None`）；单 `text` 块（`isError=false`），内层唯一键为 `items`、`has_more`、`next_offset`，按 `a.updated_at DESC, a.id ASC` 排序（排序键不外露）；`tools.py` 与 `server.py` 共享唯一紧凑序列化函数（`separators=(",",":")`、`ensure_ascii=False`），装页与回帧共用该函数并硬断言 `len(text) <= 4000`（按 Unicode 码点计），超出按完整记录缩页（禁截断 JSON）；`has_more=true` 时 `next_offset = offset + len(items)` 且严格递增，末页 `false / null`。错误码沿用 `-32700` / `-32600` / `-32601` / `-32602` / `-32603`（其中单条仍超限、存储值不合契约或下一游标溢出时整页返 `-32603`，禁伪空页、死循环或跳行）；批量逐项隔离；`list_action_items` 与权限复核的所有异常均在进入 `server.py:172` 前截断并映射为固定安全文案，**严禁回显 `str(exc)`、异常堆栈、SQL、数据库路径或敏感参数**。
- **禁用与回退**：移除 `--enable-action-items` → 停止并重启外部客户端进程 → 刷新确认仅剩原 8 工具且缓存调用返回 `-32602`；降级业务前须先停扩展，不修改数据库。详见 [CCR-025](../../planning/ccr/CCR-025-mcp-readonly-action-items-draft.md) 与 [本地只读 MCP 配置指南 §7](../09-deployment/02-本地只读MCP-Server配置指南-v1.0.md#7-可选扩展list_action_itemswave-22--ccr-025--24-号裁决技术契约已按复审整改待终审--当前安装版尚未实施)。

---

## 4. WebSocket 事件协议（`/ws/events`）

所有帧均为 JSON，统一外层信封：

```json
{
  "type": "status",
  "ts_ms": 1763620000000,
  "seq": 1,
  "payload": {}
}
```

### 4.1 M1 必须实现的事件
| `type` | 方向 | `payload` 要点 | 说明 |
|---|---|---|---|
| `status` | BE → FE | `{ "state": "idle\|listening\|paused", "backend_ready": true, "ws_connected": true, "audio_levels": { "loopback": 0.0, "mic": 0.0 }, "error": null }` | 连接建立后立即推送一次，状态变化时推送 |
| `ping` / `pong` | 双向 | `{ "client_ts_ms": ... }` | 心跳保活（每 15s） |
| `control` | FE → BE | `{ "action": "start\|pause\|resume\|stop\|toggle_mic\|explain_now", "meeting_title": "...", "kb_ids": [...], "mic_enabled": true, "source_mode": "live\|replay\|mock" }` | 完整语义见 Contract 03 §5.4；M1 阶段仅实现状态机回执与 Mock 回放预留 |
| `error` | BE → FE | `{ "code": "...", "message": "..." }` | 协议错误或业务异常通知 |

### 4.2 后续阶段事件类型（M3~M5 已全部启用，v1.0.0 起为生产事件）

**Wave 23 第一批 · [CCR-026](../../planning/ccr/CCR-026-wave23-agent-trust-draft.md)。** 已鉴权连接中 `explain.delta` 的 relation、`ask.delta` 和对应两个 done 的 payload 增加可选 `citation_policy: "checked_v1"`，标识本次按证据策略处理，安全提示也可带标识。普通解释区块不依赖该标识。无标识或未知值禁止预览受保护增量，不推断历史记录已核验。不改事件名、认证、REST 结构、MCP 或握手。详见契约 04 §4。解释和问答错误仅用固定安全文案与类别，禁止上游正文、凭据及内部地址进入事件、存储及日志。事件日志仅存必要元数据。

**Wave 23-R1** 受保护的会议 LLM、向量查询在映射 HTTP 错误前丢弃上游响应体，仅用 HTTP 状态和本地分类，日志不记录服务商自由文本。其他诊断继续按 CCR-019 执行。
- `transcript.partial`、`transcript.final`（Contract 03 §5.2~5.3）
- `segment.created`（Contract 04 §4.1）
- `explain.delta`、`explain.done`（Contract 04 §4.2~4.3）
- `ask.delta`、`ask.done`（Contract 04 §4.4）
- `utterance.speaker_updated`（Wave 10：单句改归属同步，Contract 03 §5.5）
- `speaker.updated`（Wave 10：说话人改名/声纹状态同步，Contract 03 §5.6）

> 解释生成失败不设独立的 `explain.error` 事件：后端通过通用 `error` 事件下发，`payload` 含 `code`、`message`、`segment_id`、`meeting_id`（Contract 04 §1.2）。

---

## 5. 修订记录

| 日期 | 修订 | 依据 |
|---|---|---|
| 2026-12-11 | 状态 `Draft` → `Approved`；补齐 Electron 侧与声纹模型目录环境变量；`MC_LOG_LEVEL` 补全 5 级；`MC_DATA_DIR` 更正为「日志不落盘」；`control` 动作补全并指向 Contract 03 §5.4；§4.2 由「预留」改为「已启用」并说明解释失败走通用 `error`；`version` 示例由 `0.1.0` 对齐为产品版本 `1.9.0` | [CCR-007](../../planning/ccr/CCR-007-docs-alignment-with-current-implementation.md)（人工 CTO 2026-12-11 批准） |
| 2026-12-14 | 新增 `MC_LOG_FILE_ENABLED` 环境变量与 §3.7 诊断包导出（脱敏 zip）；`MC_DATA_DIR` 补 `logs/` 与按天滚动说明（19 号裁决 #1 / #2 重新入范围） | [CCR-014](../../planning/ccr/CCR-014-observability-reentry-draft.md)（人工 CTO 2026-12-14 批准） |
| 2026-12-15 | §3.5 错误 `details.network` 扩展 `http_status` / `upstream_code` / `upstream_message`（JSON 白名单 + 运行期密钥两次脱敏 + fail-closed + 8 KB 解析上限），`advice` 动态文案限定 `400 / 401 / 403 / 429`，`message` / 错误码映射 / 前端展示不变 | [CCR-019](../../planning/ccr/CCR-019-upstream-error-detail-and-advice.md)（人工 CTO 2026-12-15 批准） |
| 2026-12-19 | 新增 §3.8 本地只读 MCP 进程（stdio）：`python -m app.mcp_server`，只读 SQLite、不监听端口、不要 `MC_AUTH_TOKEN`、8 个只读工具、`search_kb` 仅本地 BM25；禁止暴露 `explanations` / `meeting_qas` / `utterance_voiceprints` / `app_settings` 原文 / 密钥 / 原始音频路径 | [CCR-013](../../planning/ccr/CCR-013-local-mcp-server-draft.md) / [22 号裁决](../01-prd/22-Wave20-本地只读MCP-Server增量裁决-v1.0.md)（人工 CTO 2026-12-19 批准） |
| 2026-12-25 | **GOV-001**（含独立复审整改）：§1 补方案 A（不新增桌面运行期开关/环境变量）、CORS `expose_headers=["Content-Disposition"]` 与 `SecretRedactingFilter` 三出口全 HTTP 状态码（含 `401/405/422/500`）剥离查询串；§2.3 补 `METHOD_NOT_ALLOWED`（405 + `Allow: GET`）及 `400/422` 禁回显用户输入原值；§3.5 补禁 `RemoteProtocolError` 重放、单次 `min(60s, remaining_total_300s)` 与总预算 `504` 及单次去 `response_format` 兼容重试约束；§3.8 补原 8 工具对目标 v8 表/列隔离守卫（目标契约，尚未实施） | [CCR-024](../../planning/ccr/CCR-024-structured-action-items-and-summary-templates-draft.md) / [23 号裁决](../01-prd/23-Wave22-结构化行动项与内置纪要模板增量裁决-v1.0.md)（人工 CTO 2026-12-25 批复） |
| 2026-12-25 | **GOV-002**（承接 GOV-001 交接，含独立复审整改）：更新 §3.8.1 可选第 9 个只读工具 `list_action_items`（冻结 `MCP_ACTION_ITEMS_BUILD_ENABLED: bool = False` 禁环境变量覆盖、`build_parser(allow_abbrev=False)`、`isolation_level=None` + `BEGIN`/`ROLLBACK` 单只读快照、`open_readonly` `?/#/%` 安全 URI 编码、唯一紧凑序列化器硬断言 `<= 4000`、非对象 `params` 对带 `id` 请求统一返 `-32602` 且无 `id` 通知静默、与 `server.py:172` 前零回显截断；标明目标契约、尚未实施） | [CCR-025](../../planning/ccr/CCR-025-mcp-readonly-action-items-draft.md) / [24 号裁决](../01-prd/24-Wave22-MCP只读行动项查询增量裁决-v1.0.md)（人工 CTO 2026-12-25 批复） |
| 2026-12-26 | §4.2 四类事件核验标识及数据保护 | [CCR-026](../../planning/ccr/CCR-026-wave23-agent-trust-draft.md) 第一批 |

## J4 隔离候选（CCR-029）

六个 POST 先验普通令牌再验进程能力，禁止 Origin 和缓存。 详见[接口及存储规范](../04-api/06-Confirmed-Decision-Memory-Contract-v0.1.md)。

## Wave28 隔离候选 · CCR-035

在已签候选构建中，原 127.0.0.1 随机端口仅向持有 X-MC-Token 的客户端提供 /api/v1/agent。能力探测不披露路径、来源或令牌。任务另绑定 X-MC-Agent-Session 和操作代次。POST 携带 generation，任务查询和释放使用 X-MC-Agent-Generation。仅候选预检允许这两个新头。会话与任务不持久化，不开放任意工具或节点名。仅客户端主动选取一场已结束的 live 作为历史资料。本次操作 30 秒、等待 120 秒，重启不恢复。新操作不延长旧授权。出错仅有固定码和消息，不含原始输入。完整字段、失效和终止规则以同版 07 为准。

[07 · Wave28 操作、状态和中继](./07-Wave28-Prepare-Contract-v0.1.md)。本批合入未注册上述能力。

## Wave29 隔离候选 · CCR-036（`w29.1`）

在已同时开启 `W28_AGENT_BUILD` 与独立编译位 `W29_AUDIT_BUILD` 的隔离候选构建中，复用既有 7 个 `/api/v1/agent/*` 端点与鉴权头（零新增端口/WS/IPC/Schema），将 `/api/v1/agent/capabilities` 向后兼容扩展至 `w29.1`（新增 `audit: true`、`audit_max_clauses: 120`、`audit_max_weak_clues: 3`），并支持 `kind="audit"` 三角色核查任务（`old_doc !== new_doc`、同库启用非模拟、`meeting` 为已结束 `live` 主会）。普通包维持 `404`，仅开 W28 构建维持 `w28.1` 且请求 `kind="audit"` 返 `404`。完整契约见 [08 · Wave29 三方核查与反例推演合同](./08-Wave29-Audit-Counterexample-Contract-v0.1.md)。

## Wave30 隔离候选 · CCR-038（`w30.1`）

在已同时开启 `W28_AGENT_BUILD`、`W29_AUDIT_BUILD` 与独立编译位 `MC_W30_LINEAGE_BUILD` 的隔离候选构建中，继续复用既有 7 个 `/api/v1/agent/*` 端点与鉴权头（零新增端口/WS/IPC/Schema/LLM/J4 读写），将 `/api/v1/agent/capabilities` 向后兼容扩展至 `w30.1`（新增 `lineage: true`、`coach: true`、`lineage_max_meetings: 8`、`lineage_max_slots: 64`），并支持 `kind="lineage"` 跨会决策脉络任务（`1..8` 场已结束 `live` 非模拟会、`prior.started_at_ms < current.started_at_ms`、`coach` 纯前端计算）。普通包维持 `404`，仅开 W28/W29 维持 `w28.1`/`w29.1` 且请求 `kind="lineage"` 在解析前拦截返 `404`。完整契约见 [09 · Wave30 跨会决策与业务复习合同](./09-Wave30-Lineage-Coach-Contract-v0.1.md)。

## Wave31 隔离候选 · CCR-039（`w31.1`）

在已同时开启 `W28_AGENT_BUILD`、`W29_AUDIT_BUILD`、`MC_W30_LINEAGE_BUILD` 与独立编译位 `MC_W31_VALIDATION_BUILD` 的隔离候选构建中，继续复用既有 7 个 `/api/v1/agent/*` 端点与鉴权头（零新增端口/WS/Schema/LLM/J4 读写），将 `/api/v1/agent/capabilities` 向后兼容扩展至 `w31.1`（14 字段：新增 `checks: true`、`impact: true`、`validation_max_cases: 64`，**不含**桌面文件桥字段），并支持 `kind="validation"` 纯业务验收核验任务（零代码/零路径/零 `grantId` 进后端，经 `guards.py` 拦截并返回 `422`）。桌面受控只读文件桥由独立的默认关闭构建位 `W31_LOCAL_FILES_BUILD` 控制，仅限主窗沙箱挂载 `w31:material-pick/authorize/match/revoke` 四条封闭 IPC。完整契约见 [10 · Wave31 研发影响与测试设计合同](./10-Wave31-Validation-Impact-Contract-v0.1.md)。

## Wave32 隔离候选 · CCR-040（`w32.1`）

在已同时开启 `W28`、`W29`、`W30`、`W31` 与独立默认关闭编译位 `MC_W32_HANDOFF_BUILD` / `__W32_HANDOFF_BUILD__`（与 J4 互斥）的隔离候选构建中，严格复用既有 7 个 `/api/v1/agent/*` 端点与鉴权头（零新增端口/WS/Electron IPC/Schema/LLM/MCP 工具/J4 读写；无 `G3`），将 `/api/v1/agent/capabilities` 向后兼容扩展至 `w32.1`（**17 字段**：新增 `handoff: true`、`handoff_max_items: 64`、`handoff_permit_ttl_sec: 10`，不含桌面剪贴板或外部 MCP 状态），并支持 `kind="handoff"` 确认与进程内 `HandoffReceiptStore` 短时一次性复制许可（`TTL=10s`，`POST /resume` 为 HTTP 单次确认闸门）。交接正文、代码、路径与凭证禁止进入后端（由 `guards.py` 扩拦截返 `422`）。完整契约见 [11 · Wave32 只读 MCP 协作与 Codex 交接合同](./11-Wave32-Handoff-MCP-Contract-v0.1.md)。
