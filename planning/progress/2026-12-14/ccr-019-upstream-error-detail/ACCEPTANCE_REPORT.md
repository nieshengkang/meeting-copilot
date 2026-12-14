# CCR-019 上游错误详情透传与状态码限定建议 — 验收报告

- **日期**：2026-12-14
- **分支**：`fix/ccr-019-upstream-error-detail`（base `develop` @ `430f25f`）
- **Issue**：[M19-BE-001](../../../issues/wave-19/M19-BE-001.md) · **CCR**：[CCR-019](../../../ccr/CCR-019-upstream-error-detail-and-advice.md)
- **状态**：实现完成，**待人工 CTO 批准 CCR-019（含 §3 `advice` 文案确认）后方可合入 `develop`**

## 1. 交付内容

| 模块 | 变更 |
|---|---|
| `backend/app/core/network.py` | `map_http_status` 接受 `response_text`；`details.network` 扩展 `http_status` / `upstream_code` / `upstream_message`；白名单 JSON 提取（`_extract_upstream_error`）、标量-only + 脱敏 + 截断（`_clean_upstream_snippet`，80 / 240 字符）、`advice` 状态码限定（`DYNAMIC_ADVICE_STATUS_CODES = {400, 401, 403, 429}`）、`MAX_UPSTREAM_ERROR_BODY_BYTES = 8 KB`、`provider_http_status_error` WARNING（**不含 `upstream_message`**）、`NetworkPolicy` 可选 `secret_values_provider` |
| `backend/app/providers/openai_compat.py` | `_read_error_body` 有界读取（流式按块、到 8 KB 即停）；连通性探测 / LLM 流式 / Embedding 三处传入错误体 |
| `backend/app/providers/registry.py` | `build_network_policy` 注入 `secrets.iter_secret_values` 供脱敏使用（密钥仅内存） |
| `backend/tests/test_network_policy.py` | +6 用例（双通道 4xx 透传、非 JSON / 非标量不透传、状态码限定、运行期密钥脱敏、上游 message 不写日志、8 KB 读取上限） |
| `docs/04-api/01-Local-Core-Contract-v0.1.md` | §3.5 字段枚举与白名单 / 脱敏 / 上限 / 状态码限定 / 前端不展示；§5 修订记录 |

## 2. 门禁实测（本机，Windows）

| 命令 | 结果 |
|---|---|
| `python tools/check-architecture.py` | **PASSED** — 5 规则 / 0 违规（74 / 31 / 13 / 12 / 69 文件） |
| `pytest backend/tests -q` | **396 passed**（develop 基线 390 + 本 PR 6） |
| `python -m unittest discover -s tools -p "test_*.py"` | **Ran 47 tests — OK** |
| `pytest e2e/ -q -rs` | **34 passed，0 skipped** |
| `npm --prefix frontend run typecheck && test && build` | 未改动前端，**本地未执行**（CI 仍全量执行） |
| PyInstaller 冻结冒烟 12/12 | **NOT_EXECUTED**（留待发布流程） |

## 3. Mock / Real 边界

- 全部单测使用 `httpx.MockTransport` 构造 4xx 响应体；**真实百炼 / OpenAI 兼容服务商的 4xx 错误体未联调（`NOT_EXECUTED`）**。
- 真实链路（真实 Key、真实网络）下 `advice` 关键字启发式与白名单字段覆盖度需在 `M17-QA-003` 真机验收中抽查。

## 4. 安全与隐私

- 提取值先经 `redact_text(text, 运行期密钥值)`（模式 + `InMemorySecretStore.iter_secret_values()`）再截断；单测证明 `sk-…` 与非 `sk-` 前缀的运行期密钥值都不会出现在 `message` / `details`。
- `upstream_message` **不写日志**（服务商可能回显输入正文；日志会进入诊断包，SSOT §4.5 禁止诊断包含转写 / 知识库正文）；日志仅记录已脱敏的 `upstream_code`。
- 非 JSON / HTML / 非对象错误体与嵌套非标量字段一律不透传；错误体读取上限 8 KB。

## 5. 遗留与回滚

- 遗留：关键字启发式可能误判（已限定状态码，且只影响建议文案）；ASR 三家未透传上游错误体。
- 回滚：还原 `map_http_status` / `_read_error_body` / `registry` 注入；无 Schema / 数据迁移。
