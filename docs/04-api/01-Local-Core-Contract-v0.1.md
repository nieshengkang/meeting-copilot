# 01 — Local Core Contract v0.1（M1 骨架通信契约）

- **状态**：Draft（随 Wave 1 批准生效）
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
| `MC_DATA_DIR` | 本机应用数据目录（SQLite、日志存放位置） | 是 |
| `MC_LOG_LEVEL` | `INFO` / `DEBUG`（默认 `INFO`） | 否 |
| `MC_RUNTIME_PROFILE` | `production` / `development`（Electron 打包版与默认桌面启动注入 `production`；裸进程/CI 默认 `development`，见 CCR-002） | 否 |
| `MC_REAL_AUDIO_CAPTURE` | `true` / `false`（未传时由 `MC_RUNTIME_PROFILE` 派生：`production` 为 `true`，`development` 为 `false`） | 否 |

当 `MC_PORT=0` 时，Python 后端在监听就绪后，向 `stdout` 输出单行 JSON 握手信号并 flush：

```json
{"event":"server.ready","host":"127.0.0.1","port":54321,"version":"0.1.0"}
```

Electron 主进程读取该握手信号后，再调用 `GET /api/v1/health` 确认服务存活。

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
| `PROVIDER_UNREACHABLE` | 502 | 上游地址不可达或响应异常 |
| `INTERNAL_ERROR` | 500 | 未预期内部错误（严禁泄露密钥或堆栈敏感信息） |

---

## 3. REST 接口清单（M1）

### 3.1 健康检查（免鉴权，仅状态）
- `GET /api/v1/health`
- Response `200`（严格保持最小免鉴权字段集，运行模式与能力状态经鉴权 WS `status` 下发）：
```json
{
  "status": "ok",
  "version": "0.1.0",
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
    "mic_enabled": true
  },
  "asr": {
    "provider": "mock",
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
  }
}
```

### 3.3 更新非敏感设置
- `PUT /api/v1/settings`（需鉴权）
- Request：同 `GET /api/v1/settings` 结构（忽略客户端传入的 `has_*` 字段），持久化到本机非敏感配置存储（SQLite/settings 表）。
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
  "embedding_api_key": "sk-..."
}
```
- Response `200`:
```json
{
  "synced": true,
  "asr_configured": true,
  "llm_key_count": 1,
  "embedding_configured": true
}
```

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
| `control` | FE → BE | `{ "action": "start\|pause\|stop\|explain_now", "meeting_title": "..." }` | M1 实现状态机回执与 Mock 回放预留，不启动真实声卡 |
| `error` | BE → FE | `{ "code": "...", "message": "..." }` | 协议错误或业务异常通知 |

### 4.2 预留后续阶段事件类型（M3~M4 启用，M1 仅做类型声明）
- `transcript.partial`、`transcript.final`
- `segment.created`
- `explain.delta`、`explain.done`
- `ask.delta`、`ask.done`
