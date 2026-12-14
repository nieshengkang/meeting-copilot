# CCR-019 服务商上游错误详情透传与状态码限定建议（Upstream Error Detail & Advice）—— 待人工 CTO 批准

- **提出方**：主控 AI（lead），2026-12-14
- **关联任务 / Issue**：[M19-BE-001](../issues/wave-19/M19-BE-001.md)
- **当前 Contract**：[01-Local-Core-Contract-v0.1.md](../../docs/04-api/01-Local-Core-Contract-v0.1.md) §3.5（错误 `details.network` 字段集与脱敏红线）、§3.6（网络诊断 `advice` 语义）、§4.1（通用 `error` 事件）
- **发现的问题**（人话）：LLM / Embedding 走 OpenAI 兼容接口时，服务商返回的业务性 4xx（百炼 `Arrearage` 账户欠费、`AllocationQuota.FreeTierOnly` 免费额度用尽、内容安全审核拦截、429 限流）目前只被折叠成「服务商返回异常状态 HTTP 400」+ 一句通用建议。用户在设置页与会议页看到的都是同一句话，无法判断是欠费、额度、参数还是内容问题，只能反复试错。
- **是否已有 SSOT / PRD 支撑**：部分——[14 号网络裁决](../../docs/01-prd/14-Wave10-跨电脑网络策略增量裁决-v1.0.md) 要求「错误区分 DNS / 代理 / TLS / 超时 / 鉴权」；SSOT §4.5 与 Contract 01 §3.5 要求错误与诊断**严禁包含密钥**；19 号裁决暂缓的「余额不足全局横幅」不在本 CCR 范围（此处只是单次错误的建议文案，不是全局横幅）。
- **建议变更**：
  1. `details.network` 字段集扩展：新增可选 `http_status`、`upstream_code`、`upstream_message`（仅 `stage = "http_status"` 且解析到白名单字段时出现）；
  2. **白名单提取**：`upstream_code` 只取 JSON 体的 `error.code` / `error.type` / `code` / `error_code`；`upstream_message` 只取 `error.message` / `message` / `error_message` / `detail`；非 JSON、HTML、非对象错误体**一律不透传**（删除「原文兜底」）；
  3. **脱敏与上限**：提取值先经 `redact_text(text, 运行期密钥值)`（模式 + `InMemorySecretStore.iter_secret_values()` 注入）再截断（`upstream_code ≤ 80`、`upstream_message ≤ 240` 字符）；错误体读取上限 `8 KB`（流式错误响应按块读取、到上限即停）；
  4. **`advice` 状态码限定**：动态建议仅对 HTTP `400 / 401 / 403 / 429` 生效，其余状态码一律保持 `ADVICE_BY_CODE` 静态建议，避免启发式误判服务端 / 网关故障；
  5. `message` 在有上游字段时追加 `：{upstream_code}: {upstream_message}`；**错误码映射不变**（401/403 → `PROVIDER_AUTH_FAILED`，407 → `NETWORK_PROXY_FAILED`，其余 → `PROVIDER_UNREACHABLE`）；
  6. 新增 `provider_http_status_error` WARNING 日志，**只记录已脱敏的 `upstream_code`，不记录 `upstream_message`**（服务商可能回显输入正文，而日志会进入诊断包；SSOT §4.5 禁止诊断包含转写 / 知识库正文）；日志侧另有 `SecretRedactingFilter` 二次兜底；
  7. 前端不展示 `upstream_code` / `upstream_message`（设置页仍为 `[code] message · advice`），不新增 UI。
- **影响范围**：
  - 模块影响：`backend/app/core/network.py`、`backend/app/providers/openai_compat.py`、`backend/app/providers/registry.py`；
  - API 影响：错误信封 `details.network` 新增 3 个可选字段、`message` 文案变化（`POST /api/v1/connectivity/test` 失败路径、解释 / 追问失败、知识库 Embedding 失败）；
  - Schema / DB 影响：无（`SCHEMA_VERSION` 保持 `7`）；
  - Event / 异步任务影响：通用 `error` 事件的 `message` 文案变化；无新事件类型；
  - 前端 / 客户端影响：无代码改动，展示文案变化；
  - 测试影响：`backend/tests/test_network_policy.py`（+5 用例）。
- **是否涉及产品裁决**：`YES`（用户可见错误文案 + 共享契约字段扩展）

---

## 1. 审批

- **人工 CTO**：**待批准**。2026-12-14 口头指示已确认方向：① 拆成独立 PR；② 脱敏策略由主控定；③ `advice` 限定状态码且**文案须人工确认**；④ 前端不展示上游字段。
- **保护基线变更**：`docs/04-api/01-Local-Core-Contract-v0.1.md` §3.5 字段枚举与脱敏红线、§5 修订记录。

## 2. 建议裁决条款

> 允许 `details.network` 在 HTTP 状态错误上扩展 `http_status` / `upstream_code` / `upstream_message`，前提是：只取 JSON 白名单字段、先脱敏（含运行期密钥值）再截断、错误体读取不超过 `8 KB`、非 JSON 错误体不透传；`advice` 动态文案仅对 `400 / 401 / 403 / 429` 生效；错误码映射与前端展示不变。

## 3. `advice` 文案（**待人工确认**）

| 触发条件（仅 400/401/403/429） | 文案 |
|---|---|
| 上游含 `arrearage` / `good standing` / `insufficient_balance` | 服务商账户可能已欠费或余额不足，请检查账户费用状态或核对当前 API Key 是否已更新 |
| 上游含 `freetier` / `free tier` / `allocationquota` | 该模型免费额度可能已用尽或过期，请在服务商控制台关闭「仅使用免费额度」或检查配额 |
| 上游含 `datainspection` / `inappropriate` / `content_filter` | 部分输入内容触发了服务商内容安全审核，请检查或精简对应文本后重试 |
| HTTP 400（无匹配关键字） | 服务商拒绝了本次请求参数（HTTP 400），请检查模型名称、API Key 所属账户配额/余额及输入长度 |
| HTTP 429（无匹配关键字） | 服务商触发频率或额度限流（HTTP 429），请稍后重试或检查配额上限 |
| 401 / 403（无匹配关键字）及其余状态码 | 保持 `ADVICE_BY_CODE[code]` 既有静态建议 |

## 4. 验证（实现后补全）

- 单测：`test_network_policy.py` 17 passed（白名单提取、非 JSON / 非标量不透传、状态码限定、运行期密钥脱敏、上游 message 不写日志、8 KB 读取上限、LLM 与 Embedding 双通道）。
- 全量门禁：见 PR 描述与 `planning/progress/2026-12-14/ccr-019-upstream-error-detail/`。
- **边界声明**：全部为 `httpx.MockTransport`；真实百炼 / OpenAI 兼容服务商的 4xx 响应体**未联调**（`NOT_EXECUTED`）。

## 5. 回滚方案

- 还原 `map_http_status`（去掉 `response_text` 参数与动态 `advice`）、删除 4 个私有函数与 `_read_error_body`；`registry` 去掉 `secret_values_provider` 注入；无 Schema / 数据迁移，无需数据回填。

## 6. 遗留

- 启发式关键字可能误判（例如文案里偶然出现 `inappropriate`）；已通过状态码限定 + 仅作建议文案（不改变错误码、不阻断流程）降低影响。
- ASR 三家（百炼 / 腾讯 / 火山）仍只走 `map_http_exception`，不透传上游错误体；若后续需要，按新 CCR 扩展。
