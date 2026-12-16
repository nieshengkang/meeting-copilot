# CCR-019 服务商上游错误详情透传与状态码限定建议（Upstream Error Detail & Advice）—— 已批准（2026-12-15）

- **提出方**：主控 AI（lead），2026-12-14
- **关联任务 / Issue**：[M19-BE-001](../issues/wave-19/M19-BE-001.md)
- **当前 Contract**：[01-Local-Core-Contract-v0.1.md](../../docs/04-api/01-Local-Core-Contract-v0.1.md) §3.5（错误 `details.network` 字段集与脱敏红线）、§3.6（网络诊断 `advice` 语义）、§4.1（通用 `error` 事件）
- **发现的问题**（人话）：LLM / Embedding 走 OpenAI 兼容接口时，服务商返回的业务性 4xx（百炼 `Arrearage` 账户欠费、`AllocationQuota.FreeTierOnly` 免费额度用尽、内容安全审核拦截、429 限流）目前只被折叠成「服务商返回异常状态 HTTP 400」+ 一句通用建议。设置页只看到这句通用建议、会议页只看到基础文案，用户无法判断是欠费、额度、参数还是内容问题，只能反复试错。
- **是否已有 SSOT / PRD 支撑**：部分——[14 号网络裁决](../../docs/01-prd/14-Wave10-跨电脑网络策略增量裁决-v1.0.md) 要求「错误区分 DNS / 代理 / TLS / 超时 / 鉴权」；SSOT §4.5 与 Contract 01 §3.5 要求错误与诊断**严禁包含密钥**、诊断包**不得包含转写 / 知识库正文**；19 号裁决暂缓的「余额不足全局横幅」不在本 CCR 范围（此处只是单次错误的建议文案，不是全局横幅）。
- **建议变更**：
  1. `details.network` 字段集扩展：新增可选 `http_status`、`upstream_code`、`upstream_message`（仅 `stage = "http_status"` 且解析到白名单字段时出现）；
  2. **白名单提取**：`upstream_code` 只取 JSON 体的 `error.code` / `error.type` / `code` / `error_code`；`upstream_message` 只取 `error.message` / `message` / `error_message` / `detail`；**字符串 `error`、非 JSON、HTML、非对象 body、嵌套非标量字段一律不透传**；
  3. **脱敏、上限与 fail-closed**：提取值先按**原文**经 `redact_text(text, 运行期密钥值)` 脱敏 → 折叠空白 → **再脱敏一次** → 截断（`upstream_code ≤ 80`、`upstream_message ≤ 240` 字符）；两次脱敏是为了防止含空白的运行期密钥（如代理密码 `ab  cd`）被折叠破坏匹配，且运行期密钥的**折叠形态**会一并加入脱敏列表（覆盖上游以不同空白数量回显的情况）；错误体**解析上限 `8 KB`（按字节）**——流式路径同时停止读取，缓冲路径只限解析与拷贝（传输内存由 httpx 决定）；**未注入运行期密钥提供者 / 提供者抛错 / 存在 `< 4` 字符密钥时完全不透传上游字段**（`redact_text` 无法保证清洗，宁可不透传），并在日志中以 `upstream_detail=suppressed`（不含内容）留痕；
  4. **`advice` 状态码限定**：动态建议仅对 HTTP `400 / 401 / 403 / 429` 生效，其余状态码一律保持 `ADVICE_BY_CODE` 静态建议；
  5. **`message` 保持不变**（不拼接上游详情）：上游详情只出现在 `details.network`。理由：`message` 会进 UI、落库 `error_message`，并被下游 `logger.warning("… %s", exc)` 写入日志与诊断包，而服务商可能回显输入正文（内容审核类错误会引用输入），SSOT §4.5 禁止诊断包含转写 / 知识库正文；
  6. 新增 `provider_http_status_error` WARNING 日志，**只记录已脱敏的 `upstream_code`，不记录 `upstream_message`**，另记 `upstream_detail=extracted|none|suppressed` 状态（不含内容）；日志侧另有 `SecretRedactingFilter` 二次兜底；
  7. 前端不展示 `upstream_code` / `upstream_message`（设置页仍为 `[code] message · advice`），不新增 UI；错误码映射不变（401/403 → `PROVIDER_AUTH_FAILED`，407 → `NETWORK_PROXY_FAILED`，其余 → `PROVIDER_UNREACHABLE`）。
- **影响范围**：
  - 模块影响：`backend/app/core/network.py`、`backend/app/providers/openai_compat.py`、`backend/app/providers/registry.py`；
  - API 影响：仅错误信封 `details.network` 新增 3 个可选字段；**`message` 文案不变**；
  - Schema / DB 影响：无（`SCHEMA_VERSION` 保持 `7`）；无落库内容变化；
  - Event / 异步任务影响：无（通用 `error` 事件 `message` 不变，无新事件类型）；
  - 前端 / 客户端影响：无代码改动；**设置页与连通性测试的 `advice` 文案会变化**；会议页无变化（通用 `error` 事件只携带 `code` + `message`，不带 `advice` / `upstream_*`）；
  - 测试影响：`backend/tests/test_network_policy.py`（+17 用例）。
- **是否涉及产品裁决**：`YES`（共享契约字段扩展 + 用户可见 `advice` 文案）

---

## 1. 审批

- **人工 CTO**：**2026-12-15 批准**（采纳 §2 建议裁决条款，§3 `advice` 文案按原文生效）。2026-12-14 口头指示已确认方向：① 拆成独立 PR；② 脱敏策略由主控定；③ `advice` 限定状态码且文案须人工确认；④ 前端不展示上游字段。
- **保护基线变更**：`docs/04-api/01-Local-Core-Contract-v0.1.md` §3.5 字段枚举与脱敏红线、§5 修订记录 —— 已按 §7 以 docs-only 提交随本 PR 落地（2026-12-15）。

## 2. 建议裁决条款

> 允许 `details.network` 在 HTTP 状态错误上扩展 `http_status` / `upstream_code` / `upstream_message`，前提是：只取 JSON 白名单字段、先脱敏（含运行期密钥值）再截断、无法保证清洗时 fail-closed 不透传、解析上限 `8 KB`、非 JSON 与字符串 `error` 不透传；`advice` 动态文案仅对 `400 / 401 / 403 / 429` 生效；`message`、错误码映射与前端展示均不变；上游 `message` 不写日志。

## 3. `advice` 文案（**已人工确认，2026-12-15**）

| 触发条件（仅 400/401/403/429） | 文案 |
|---|---|
| 上游含 `arrearage` / `good standing` / `insufficient_balance` | 服务商账户可能已欠费或余额不足，请检查账户费用状态或核对当前 API Key 是否已更新 |
| 上游含 `freetier` / `free tier` / `allocationquota` | 该模型免费额度可能已用尽或过期，请在服务商控制台关闭「仅使用免费额度」或检查配额 |
| 上游含 `datainspection` / `inappropriate` / `content_filter` | 部分输入内容触发了服务商内容安全审核，请检查或精简对应文本后重试 |
| HTTP 400（无匹配关键字） | 服务商拒绝了本次请求参数（HTTP 400），请检查模型名称、API Key 所属账户配额/余额及输入长度 |
| HTTP 429（无匹配关键字） | 服务商触发频率或额度限流（HTTP 429），请稍后重试或检查配额上限 |
| 401 / 403（无匹配关键字）及其余状态码 | 保持 `ADVICE_BY_CODE[code]` 既有静态建议 |

## 4. 验证（实现后补全）

- 单测：`test_network_policy.py` 28 passed（白名单含顶层 `error_code` / `error_message`；非 JSON / HTML / 非标量 / 字符串 `error` / JSON 数组不透传；状态码限定含 407 / 429 / 403 关键字；运行期密钥脱敏（含含空白密钥、空白变体与 `upstream_code`）；缺提供者 / 抛错 / 短密钥 fail-closed + `suppressed` 日志；空 / 非字符串密钥提供者；> 8 KB JSON 无详情；80 / 240 截断与控制字符折叠；上游 message 不进日志与下游 `%s` 日志；流式与缓冲 8 KB 字节上限、非 UTF-8 body；`response_text=None` 与字段白名单）。
- 全量门禁：见 PR 描述与 [验收报告](../progress/2026-12-14/ccr-019-upstream-error-detail/ACCEPTANCE_REPORT.md)。
- **边界声明**：全部为 `httpx.MockTransport`；真实百炼 / OpenAI 兼容服务商的 4xx 响应体**未联调**（`NOT_EXECUTED`）。

## 5. 回滚方案

- 还原 `map_http_status`（去掉 `response_text` 参数与动态 `advice`）、删除 3 个私有函数与 `_read_error_body`；`registry` 去掉 `secret_values_provider` 注入；无 Schema / 数据迁移，无需数据回填。

## 6. 遗留

- 启发式关键字可能误判（例如文案里偶然出现 `inappropriate`）；已通过状态码限定 + 仅作建议文案（不改变错误码、不阻断流程）降低影响。
- **会议页无用户可见改进**：通用 `error` 事件只携带 `code` + `message`，不带 `advice` / `upstream_*`；如需在会议页展示上游原因，另开前端 Issue（不在本 CCR 范围）。
- **非 UTF-8 字符集**（如 `gbk` / `gb18030`）的错误体按 UTF-8 + `errors="ignore"` 解码，不会产生上游详情（方向安全，属能力回退）。
- **fail-closed 的耦合**：`iter_secret_values()` 覆盖 ASR / LLM / Embedding 密钥与代理密码，任一值 `< 4` 字符会让全部上游详情消失；抑制时日志记录 `upstream_detail=suppressed`（不含内容）便于排查。
- ASR 三家（百炼 / 腾讯 / 火山）仍只走 `map_http_exception`，不透传上游错误体；若后续需要，按新 CCR 扩展。
- `details.network.upstream_*` 目前无前端消费者；若未来要在设置页展示上游错误码，需另开前端 Issue。

## 7. 契约修订（已于 2026-12-15 随本 PR 的 docs-only 提交落地）

`docs/04-api/01-Local-Core-Contract-v0.1.md` §3.5 末尾追加：

> `http_status` / `upstream_code` / `upstream_message` 仅出现在 HTTP 状态错误（`stage = "http_status"`）且仅适用于 OpenAI 兼容的 LLM / Embedding 通道（CCR-019）：`upstream_code` 只取 JSON 错误体的 `error.code` / `error.type` / `code` / `error_code`，`upstream_message` 只取 `error.message` / `message` / `error_message` / `detail`，字符串 `error`、非 JSON、HTML、非对象错误体与嵌套非标量字段一律不透传；提取值按原文经 `redact_text(text, 运行期密钥值)` 脱敏 → 折叠空白 → 再脱敏一次 → 截断（`upstream_code ≤ 80`、`upstream_message ≤ 240` 字符），运行期密钥的折叠形态一并加入脱敏列表，解析上限 `8 KB`（按字节），未注入运行期密钥提供者 / 提供者抛错 / 存在 `< 4` 字符密钥时 fail-closed 完全不透传并以 `upstream_detail=suppressed`（不含内容）留痕；`message` 与错误码映射不变；`advice` 动态文案仅对 `400 / 401 / 403 / 429` 生效，其余保持 `ADVICE_BY_CODE`；日志只记录已脱敏的 `upstream_code` 与 `upstream_detail` 状态、不记录 `upstream_message`；前端不展示 `upstream_code` / `upstream_message`。

§5 修订记录追加一行：

> | 2026-12-15 | §3.5 错误 `details.network` 扩展 `http_status` / `upstream_code` / `upstream_message`（JSON 白名单 + 运行期密钥两次脱敏 + fail-closed + 8 KB 解析上限），`advice` 动态文案限定 `400 / 401 / 403 / 429`，`message` / 错误码映射 / 前端展示不变 | [CCR-019](../../planning/ccr/CCR-019-upstream-error-detail-and-advice.md)（人工 CTO 2026-12-15 批准） |
