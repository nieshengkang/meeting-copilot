# M22-BE-001 验收与脱敏证据报告（非流式模型调用底座，CCR-024 G1-04）

- **日期**：2026-12-25
- **岗位**：Backend（M22-BE-001，Wave 22 核心主线第 1 卡，P0）
- **工作区 / 分支**：`F:\chongwu-projects\wt-wave-22` / `feat/wave-22-action-items-templates`
- **基线**：`origin/develop@6e809b6`（基线提交 `f6ae510`）
- **隔离解释器**：`F:\chongwu-projects\meeting-copilot\backend\.venv\Scripts\python.exe`，`PYTHONPATH=F:\chongwu-projects\wt-wave-22\backend`
- **导入核对**：`import app` 解析为 `F:\chongwu-projects\wt-wave-22\backend\app\__init__.py`（断言 `'wt-wave-22' in app.__file__` 通过，exit `0`）

## 1. 边界声明（协议桩 vs 本机回环 HTTP vs 实云）

| 层级 | 覆盖内容 | 是否执行 |
|---|---|---|
| 协议桩（`httpx.MockTransport` / `AsyncBaseTransport` / monkeypatch 池客户端） | 11 个既有直接子类实例化与默认拒绝、原生 `stream=False` 与可选字段传递/省略、200 空体/坏 JSON/空 choices/拒绝/仅工具调用、Ollama 无 Key、生产注册表拒绝 Mock、格式兼容重试正/反例与 8 KB/fail-closed 脱敏、`RemoteProtocolError`/`ReadError`/`WriteError`/`ReadTimeout`/`WriteTimeout` 零重放与坏连接淘汰、`ConnectError`/`ConnectTimeout`/`PoolTimeout` 建连回退 | 已执行（协议桩，**非 REAL 实云**） |
| 本机回环 HTTP（真实 `127.0.0.1` 临时端口 TCP 服务，**不注入 transport**，真实 `SharedHttpClientPool`） | HTTP/1.1 keep-alive 连接复用（同一客户端源端口）、`stream=False` 报文、对端无响应直接断连（`RemoteProtocolError`）零重放且淘汰池内坏连接、后续独立调用重建连接、单次/总预算 `min(60s, remaining_total_300s)` 超时 `504` 零重放、慢速滴流响应被总预算截断、loopback 绕过不可用自定义代理（代理隔离）、真实 400 触发一次格式重试且复用连接 | 已执行（本机回环，**非外网**） |
| 真实云端（qwen-plus / DeepSeek 等付费 API） | 未获调用授权，保持 `NOT_EXECUTED` | **NOT_EXECUTED** |

全程未调用任何外部域名或付费服务；测试密钥均为合成占位串，报告中不出现任何真实密钥、Token 或用户数据。

## 2. 验收标准逐条结果

### AC-1（S9 既有兼容）— PASS
- `LLMProvider.stream_chat` 签名逐参核对不变（`messages, timeout_ms=15000, temperature=0.2`）；`complete_chat_response` 为非抽象方法（不在 `__abstractmethods__` 中）。
- `OpenAICompatLLMProvider.complete_chat -> str` 签名与行为不变（内部仍聚合 `stream_chat` 返回 `str`），SSE 测试验证 `"foobar"` 返回且请求仍 `stream=True`。
- 动态 AST 扫描 `backend/tests` 精确命中 **9 个文件、11 个直接 `LLMProvider` 子类**，全部成功实例化；对每个替身实例包装 `stream_chat` 计数器后调用 `complete_chat_response`，均明确抛 `AppError`（502 `PROVIDER_UNREACHABLE`，`details.reason="non_stream_not_supported"`），且 `stream_chat` 调用次数为 `0`（不拼流式冒充、不调 Mock）。
- 代码：`backend/app/providers/base.py` 基类默认实现；测试：`test_ac1_legacy_signatures_unchanged_and_11_subclasses_instantiable`、`test_ac1_old_complete_chat_returns_str_unchanged`。

### AC-2（S9 原生非流式、超时预算与禁重放）— PASS
- 原生 `stream=False`（报文含 `"stream": False`，默认 `temperature=0.1`，`response_format`/`tools`/`tool_choice` 仅在显式传入且非 `None` 时发送）；来源字段 `provider/model/is_mock` 一律取自 Provider 属性（测试中上游自报 `model-self-reported-evil` 被忽略）。
- 复用 `NetworkPolicy.iter_attempts` / `acquire_async_client` / `SharedHttpClientPool` / `map_http_status` / `map_http_exception` / `discard_pooled_client`；池键不含超时，每次请求显式传 `httpx.Timeout(min(60, timeout_ms/1000, remaining_total))`，外层 `asyncio.wait_for` 同时约束慢速滴流。
- **严禁重放**：`RemoteProtocolError` / `ReadError` / `WriteError` / `ReadTimeout`（含 `WriteTimeout`）均只执行 `discard_pooled_client(attempt)` 淘汰坏连接后立刻抛映射错误（`RemoteProtocolError`/`ReadError`/`WriteError` → 502 `PROVIDER_UNREACHABLE`；`ReadTimeout` → 504 `PROVIDER_TIMEOUT`），在 `auto + system_proxy` 下也**绝不**直连重放或回退代理（协议桩断言 `post_calls==1`、`proxy_attempts==[]`；真实回环断连测试断言服务端仅收到 1 次请求且池缓存清空）。
- **仅建连前错误回退**：`network.py` 新增 `is_pre_connect_exception`（仅 `ConnectError` / `ConnectTimeout` / `PoolTimeout` 且排除 `ProxyError`）。三者均先淘汰池客户端；`ConnectError` 走既有 `should_retry` 代理回退；针对 `ConnectTimeout` / `PoolTimeout` 被 `_classify_exception` 归为 `stage="timeout"` 的情况显式限定 `mode="auto" && attempt.kind=="direct" && 存在后续代理 attempt` 才回退代理，直连模式直接按原码（`PROVIDER_TIMEOUT` 504 / `PROVIDER_UNREACHABLE` 502）报错，绝不波及 `ReadTimeout`。
- 总预算：每次发送前检查 `budget.remaining_seconds()`（单调时钟 `time.monotonic()`），耗尽（`<=0`）立即抛 504 `PROVIDER_TIMEOUT`（`stage="total_budget"`），零 HTTP 请求发出（测试断言 `sent==0`）。
- 独立计数：`LLMCompletionBudget` 记录 `logical_tasks` / `window_requests` / `format_retries` / `connect_attempts` / `pool_discards`。
- 本机回环 HTTP 未注入 transport（`provider._transport is None` 断言）验证同一 TCP 源端口复用 3 窗、坏连接淘汰（`pool.cached_count()` `1 → 0`）与代理隔离。

### AC-3（S2 Provider 段：Anti-Fake、Mock 隔离、Ollama、CCR-019、格式重试）— PASS
- 传输层严格报错 502 `PROVIDER_UNREACHABLE`（17 组参数化反例全过）：HTTP 200 空字节体、纯空白体、非 JSON、非对象 JSON、200 内嵌 `error` 对象、缺 `choices`、空 `choices`、非列表 `choices`、缺 `message`、空/纯空白 `content`、`content=None` 且无工具、`refusal` 非空、`finish_reason` 为 `refusal` / `content_filter`、未请求工具时返回 `tool_calls`（仅工具调用）。均零 Mock 回退、上游错误文本不进 `message`。
- 工具调用边界：请求携带 `tools` 时传输层可表示仅工具响应（`content=None`、`tool_calls: tuple[LLMToolCall, ...]`），Provider 永不执行工具（HTTP 调用仅 1 次）；行动项路径不传 `tools`，任何非预期 `tool_calls` 直接 502。
- `usage` 可缺省（缺失时 `usage=None` 正常返回）。多模态数组 content 拒绝（422 `VALIDATION_ERROR`），不新增多模态入口。
- 生产隔离：`ProviderRegistry(allow_mock=False)` 选中 Mock 或未配置 profile 均抛 `400 PROVIDER_NOT_CONFIGURED`；真实 Provider 未配置 base_url/model/API Key 抛 `400 PROVIDER_NOT_CONFIGURED`；Ollama 无 Key 例外保留（可成功完成且不带 `Authorization` 头）。
- Mock 显式实现：`MockLLMProvider.complete_chat_response` 返回同形状 `LLMCompletionResponse`（`is_mock=True`、`provider="mock"`、`model` 取属性、`finish_reason="stop"`、`tool_calls=()`；传 `json_object` 时确定性返回 `'{"items": []}'`，供开发态走同一校验器）。
- CCR-019 不变：复用 `map_http_status` 与 `_read_error_body`（8 KB 上限、白名单 JSON 字段、原文/折叠两次脱敏、无密钥源或短密钥 `<4` 字符 fail-closed 抑制、`upstream_message` 不写日志）。400/422/401/407/429/500 映射码与 `details.network.http_status` 原样保留。
- 单次格式兼容重试：仅当 `error.details.network.stage == "http_status"` 且 `http_status in (400, 422)` 且**白名单已脱敏** `upstream_message` 非空并同时包含 `response_format` 参数名与明确“不支持/未知参数”表述、且不含欠费/配额/审核排除词时触发。严禁读取 `error.param`、严禁扫描原始 body；详情抑制（无 secrets provider / 短密钥 / 超 8 KB 截断 / HTML）一律不重试。每逻辑任务（`budget.format_retry_used`）最多 1 次，重试请求与首次仅差去除 `response_format`，成功后 `budget.plain_format_mode=True` 供该任务剩余窗口沿用；第二次失败立即抛出自身错误分类（如 401 → 502 `PROVIDER_AUTH_FAILED`），绝不第三次请求。

## 3. 精确命令与退出码 / 通过失败跳过数

工作目录均为 `F:\chongwu-projects\wt-wave-22`：

1. 导入隔离核对
   - 命令：`$env:PYTHONPATH = "F:\chongwu-projects\wt-wave-22\backend"; $Python = "F:\chongwu-projects\meeting-copilot\backend\.venv\Scripts\python.exe"; & $Python -c "import app; print(app.__file__); assert 'wt-wave-22' in app.__file__"`
   - 输出：`F:\chongwu-projects\wt-wave-22\backend\app\__init__.py`
   - 退出码：`0`

2. 本卡新增测试（PowerShell 不展开裸通配符，使用 `Get-ChildItem` 展开 `test_wave22_provider*.py`；直接指定文件路径同样通过）
   - 命令：`& $Python -m pytest ((Get-ChildItem -Path backend/tests -Filter "test_wave22_provider*.py").FullName) -q -rs`
   - 结果：**`50 passed, 1 warning`**，**`0 failed` / `0 skipped`**，退出码 **`0`**
   - 注：直接执行未展开的 `pytest backend/tests/test_wave22_provider*.py` 在 Windows PowerShell 下因 pytest 不展开通配符报 `file or directory not found`（非测试失败）。

3. 全量后端测试
   - 命令：`& $Python -m pytest backend/tests -q -rs`
   - 结果：**`733 passed, 1 warning in 251.44s (0:04:11)`**，**`0 failed` / `0 skipped`**（基线 683 + 新增 50），退出码 **`0`**
   - 唯一 warning 为既有 `fastapi/testclient.py` 的 `StarletteDeprecationWarning`。

4. 架构门禁
   - 命令：`& $Python tools/check-architecture.py`
   - 结果：`Architecture gate PASSED: 5 checked rule(s), 0 skipped, 0 violations.`（5/5 PASS），退出码 **`0`**

## 4. 修改文件清单与 Contract / Schema / 开关影响

| 文件 | 变更性质 |
|---|---|
| `backend/app/providers/base.py` | 新增 `LLMTextMessage` / `LLMToolCall` / `LLMCompletionResponse` / `LLMCompletionBudget` 与常量；`LLMProvider` 新增非抽象 `complete_chat_response`（默认显式 502 报错）；`stream_chat` 不动 |
| `backend/app/providers/openai_compat.py` | 新增 `OpenAICompatLLMProvider.complete_chat_response` 与 `_send_non_stream_once` 及私有解析/格式重试辅助；`stream_chat` 与 `complete_chat` 未改动（其 `stale_retry` 原行为按要求保留不动） |
| `backend/app/providers/mock.py` | `MockLLMProvider` 显式实现 `complete_chat_response`（`is_mock=True`） |
| `backend/app/core/network.py` | 仅新增模块级纯函数 `is_pre_connect_exception`（12 行），未改动 `_classify_exception`、`map_http_exception`、`should_retry` 既有行为 |
| `backend/tests/test_wave22_provider_non_stream.py` | 新增 50 项测试（单测 + 协议桩 + 本机回环真实 HTTP） |
| `planning/progress/2026-12-25/wave-22/core/M22_BE_001_ACCEPTANCE_REPORT.md` | 本脱敏验收证据 |

- **REST / WS Contract**：本卡不新增或修改任何 REST/WS 字段；仅落地已在 CCR-024 §3.1、Contract 01 §3.5、Contract 05 §1.7.1 登记的 Provider 层接口。
- **Schema**：零变更，现行仍为 `SCHEMA_VERSION = 7`（v8 属 M22-BE-002）。
- **开关 / 环境变量**：零新增桌面运行期开关或环境变量，严格遵循方案 A。
- **依赖**：零新增依赖。`registry.py` 无需修改（其既有 `allow_mock=False` 与未配置分支已满足生产 400 `PROVIDER_NOT_CONFIGURED`）。

## 5. 兼容与回滚说明

- **兼容**：`stream_chat`（含 `openai_compat.py` 原有流式 `stale_retry` 行为）、`complete_chat -> str` 及 11 个既有测试替身行为完全不变；全量 733 项后端测试 0 回归通过证明。
- **回滚**：本卡改动全部位于隔离专题分支单个提交中，直接 revert 该提交或随 Wave 22 方案 A 分支整体撤回即可；不影响现行 `develop`（未 push、未合并），不影响数据库与任何桌面开关。

## 6. 交接给 M22-BE-002 的事项

1. **入口与来源**：通过 `registry.resolve_llm(settings, secrets, profile_id=...)` 获取 Provider 后调用 `await llm.complete_chat_response(messages, response_format={"type": "json_object"}, temperature=0.1, budget=budget)`；`provider/model/is_mock` 直接取返回的 `LLMCompletionResponse` 字段（已保证取 Provider 属性而非模型自报）。
2. **预算与兼容模式共享**：单次逻辑提取任务创建**一个** `LLMCompletionBudget()` 实例并传入每一窗调用（不要在各窗新建 budget），即可自动共享 300s 单调时钟总预算、每任务最多 1 次格式重试以及重试成功后的 `plain_format_mode` 沿用。任务结束记录 `budget.window_requests / format_retries / connect_attempts` 用于审计/用量参考（token 消耗仍应从 `response.usage` 读取）。
3. **首窗参数**：`response_format` 默认 `None`（不自动加），BE-002 首窗必须显式传 `response_format={"type": "json_object"}`。`tools`/`tool_choice` 行动项路径不要传。
4. **BE-002 仍需负责的严格 JSON v1 与完整性校验（传输层刻意不越权）**：
   - `finish_reason == "stop"` 强制校验（例如 `finish_reason="length"` 即使 JSON 可解析也须由 BE-002 判失败 502 `PROVIDER_UNREACHABLE`）；
   - 正文 256 KiB 上限、严格唯一 UTF-8 JSON 对象（`extra=forbid`、拒绝重复键 / NaN / 围栏 / 前后赘文）、七键精确 schema、每窗 0–100 项、20 窗上限（超限 `422 VALIDATION_ERROR`）；
   - `task_span` 唯一定位 / `evidence_quote` / 来源代号映射与跨窗合并、`utterances` 空时 `404 TRANSCRIPT_NOT_FOUND`。
5. **用量与计费幂等**：网络层失败或部分窗口失败时 Provider 已抛错；BE-002 按 CCR-024 §2 对已知消耗（含已成功的窗口与格式重试窗口）结算单条 `usage_records` 并保证全窗通过才进替换事务。

## 7. 独立 Code Review 返工闭环（H-1 / H-2 / M-1 / M-2 / L-1 / L-2）

首轮零上下文独立 Code Review 结论 `NEEDS_REWORK`（0B / 2H / 2M / 2L），已全部精准修复并通过二轮独立复核（结论 **`APPROVE_FOR_HANDOFF`**，0B / 0H / 0M）：

| 编号 | 级别 | 修复摘要 | 落点 |
|---|---|---|---|
| **H-1** | High | `except (TimeoutError, asyncio.TimeoutError)` 改调 `self._network_policy.map_http_exception(..., timeout_ms=max(1, int(per_req_timeout_sec * 1000)))`，代理超时返 `502 NETWORK_PROXY_FAILED`、直连超时返 `504 PROVIDER_TIMEOUT`，绝不输出 `0ms` | `openai_compat.py:838-849`、`test_h1_proxy_timeout_maps_to_502_network_proxy_failed` |
| **H-2** | High | 保持 `asyncio.wait_for` 硬上限 `per_req_timeout_sec`，将 `httpx.Timeout` 的 `connect`/`pool` 设为严格短于 `wait_for`（`max(0.001, per_req_timeout_sec - min(0.05, per_req_timeout_sec * 0.1))`），让真实 `ConnectTimeout`/`PoolTimeout` 先于 `wait_for` 抛出触发 `auto` 代理回退 | `openai_compat.py:806-817,850-878`、`test_h2_delayed_connect_timeout_surfaces_before_wait_for_and_falls_back_to_proxy` |
| **M-1** | Medium | 从 `_RESPONSE_FORMAT_UNSUPPORTED_MARKERS` 移除泛化的 `"invalid parameter"`，防 DashScope 缺 `"json"` 词 400 误触发格式重试 | `openai_compat.py:39-52`、`test_m1_dashscope_missing_json_word_400_does_not_trigger_format_retry` |
| **M-2** | Medium | 新增 `_sanitize_usage(raw)`，仅提取 `prompt_tokens`/`completion_tokens`/`total_tokens` 中非 `bool` 且 `>= 0` 的 `int`，无合法字段返 `None` | `openai_compat.py:93-102,250`、`test_m2_usage_sanitization_drops_invalid_token_values` |
| **L-1** | Low | `finish_reason` 大小写不敏感拦截 `refusal`/`content_filter`；非 `None`/`False`/空白串的 `refusal` 均判 `502` | `openai_compat.py:209-224`、`test_l1_case_insensitive_finish_reason_and_non_string_refusal_rejected` |
| **L-2** | Low | `pool_discards` 仅实际有池（`transport is None and has_http_client_pool`）时递增；`connect_attempts` 移至 `acquire_async_client` 成功后递增；`MockLLMProvider` 补齐纯文本 `422` 与总预算 `504` | `openai_compat.py:818-861`、`mock.py:423-452`、`test_l2_pool_discards_connect_attempts_and_mock_parity` |

### 返工后最终门禁实测（`F:\chongwu-projects\wt-wave-22`）
- `& $Python tools/check-architecture.py` → **`PASSED: 5 checked rule(s), 0 skipped, 0 violations.`**（exit `0`）
- `& $Python -m pytest backend/tests/test_wave22_provider_non_stream.py -q -rs` → **`64 passed, 1 warning in 22.28s`**（0 failed / 0 skipped，exit `0`）
- `& $Python -m pytest backend/tests -q -rs` → **`747 passed, 1 warning in 268.90s (0:04:28)`**（基线 683 + 新增 64，0 failed / 0 skipped，exit `0`）
- 真实云端调用仍保持 **`NOT_EXECUTED`**（未获付费 API 调用授权）。
