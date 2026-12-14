# CCR-019 上游错误详情透传与状态码限定建议 — 验收报告

- **日期**：2026-12-14
- **分支**：`fix/ccr-019-upstream-error-detail`（base `develop` @ `430f25f`）
- **Issue**：[M19-BE-001](../../../issues/wave-19/M19-BE-001.md) · **CCR**：[CCR-019](../../../ccr/CCR-019-upstream-error-detail-and-advice.md)
- **状态**：实现完成并完成一轮独立 Reviewer 复审修复，**待人工 CTO 批准 CCR-019（含 §3 `advice` 文案确认）后方可合入 `develop`**

## 1. 交付内容

| 模块 | 变更 |
|---|---|
| `backend/app/core/network.py` | `map_http_status` 接受 `response_text`；`details.network` 扩展 `http_status` / `upstream_code` / `upstream_message`；白名单 JSON 提取（`_extract_upstream_error`，含顶层 `error_code` / `error_message`，**不透传字符串 `error`**）、标量-only + 脱敏 + 截断（`_clean_upstream_snippet`，80 / 240 字符）、`advice` 状态码限定（`DYNAMIC_ADVICE_STATUS_CODES = {400, 401, 403, 429}`）、`MAX_UPSTREAM_ERROR_BODY_BYTES = 8 KB`、`provider_http_status_error` WARNING（**不含 `upstream_message`**）、`NetworkPolicy.secret_values_provider` + **fail-closed**（缺提供者 / 抛错 / `< 4` 字符密钥 → 完全不透传）；**`message` 不变** |
| `backend/app/providers/openai_compat.py` | `_read_error_body` 有界读取（流式按块、到 8 KB 即停；缓冲路径按**字节**截断、`errors="ignore"` 解码）；连通性探测 / LLM 流式 / Embedding 三处传入错误体 |
| `backend/app/providers/registry.py` | `build_network_policy` 注入 `secrets.iter_secret_values` 供脱敏使用（密钥仅内存） |
| `backend/tests/test_network_policy.py` | +10 用例（双通道 4xx 透传；非 JSON / HTML / 非标量 / 字符串 `error` / JSON 数组不透传；顶层 `error_code` / `error_message` / `detail`；状态码限定含 407；运行期密钥脱敏；fail-closed 三种情形；`> 8 KB` JSON 无详情；80 / 240 截断与控制字符折叠；上游 message 不进日志与下游 `%s` 日志；流式 / 缓冲 8 KB 字节上限 + 非 UTF-8 body） |
| `planning/ccr/CCR-019-*.md`、`planning/issues/wave-19/M19-BE-001.md` | CCR 草案（含 §3 待确认文案、§7 批准后落契约文本）与 Issue |
| `docs/04-api/01-Local-Core-Contract-v0.1.md` | **本 PR 不改**（保护基线；批准后按 CCR-019 §7 以 docs-only 提交落地） |

## 2. 门禁实测（本机，Windows）

| 命令 | 结果 |
|---|---|
| `python tools/check-architecture.py` | **PASSED** — 5 规则 / 0 违规（74 / 31 / 13 / 12 / 69 文件） |
| `pytest backend/tests -q` | **400 passed**（develop 基线 390 + 本 PR 10） |
| `python -m unittest discover -s tools -p "test_*.py"` | **Ran 47 tests — OK** |
| `pytest e2e/ -q -rs` | **34 passed，0 skipped** |
| `npm --prefix frontend run typecheck && test && build` | 未改动前端，**本地未执行**（CI 仍全量执行） |
| PyInstaller 冻结冒烟 12/12 | **NOT_EXECUTED**（留待发布流程） |

## 3. Mock / Real 边界

- 全部单测使用 `httpx.MockTransport` 构造 4xx 响应体；**真实百炼 / OpenAI 兼容服务商的 4xx 错误体未联调（`NOT_EXECUTED`）**。
- 真实链路（真实 Key、真实网络）下 `advice` 关键字启发式与白名单字段覆盖度需在 `M17-QA-003` 真机验收中抽查。

## 4. 安全与隐私

- **脱敏**：提取值先经 `redact_text(text, 运行期密钥值)`（模式 + `InMemorySecretStore.iter_secret_values()` 注入）再折叠空白并截断；单测证明 `sk-…` 与非 `sk-` 前缀的运行期密钥值都不出现在 `details`。
- **fail-closed**：未注入运行期密钥提供者、提供者抛错、存在 `< 4` 字符密钥时**完全不透传**上游字段（`redact_text` 无法保证清洗）。
- **`message` 不变**：上游详情只进 `details.network`，因此不会进入 UI、落库 `error_message`，也不会被下游 `logger.warning("… %s", exc)` 写入日志 / 诊断包（SSOT §4.5 禁止诊断包含转写 / 知识库正文）；单测模拟下游 `%s` 日志断言无泄漏。
- 日志仅记录已脱敏的 `upstream_code`；非 JSON / HTML / 非对象 / 字符串 `error` / 非标量字段一律不透传；解析上限 8 KB（按字节）。

## 5. 独立 Reviewer 复审修复记录（首轮「不建议合并」→ 修复）

| 级别 | 问题 | 修复 |
|---|---|---|
| Blocking | 上游 message 经下游 `%s` 日志进入诊断包 | `message` 不再拼接上游详情，仅保留在 `details.network`；新增下游日志模拟用例 |
| Blocking | 未获批准的契约修订随 PR 合入 | 契约正文改动移出本 PR，改为 CCR-019 §7「批准后 docs-only 落地」 |
| High | 白名单实现与契约文字不一致（缺 `error_code` / `error_message`；字符串 `error` 越界透传） | 补齐顶层字段；删除字符串 `error` 分支；补用例 |
| High | 「8 KB 上限」对缓冲路径不成立、字符切片在 CJK 下超限 | 缓冲路径改按字节截断 + `errors="ignore"`；docstring 与 CCR 改为「解析上限」并说明传输内存由 httpx 决定 |
| Medium | 脱敏 fail-open | `_runtime_secrets` 改为返回 `None` 即 fail-closed；补三种 fail-closed 用例 |
| Medium | 「前端不展示上游字段」与实现矛盾、落库未披露 | 随 Blocking 1 一并解决（`message` 不变 → UI / DB 均无上游文本） |
| Medium | 测试断言范围过窄 | 新增下游 `%s` 日志、407、JSON 数组、非 UTF-8、> 8 KB JSON、截断边界等用例 |
| Low | 台账 / 文档不自洽 | CCR 用例数、Issue AC / DoD 勾选、Allowed Modules、验收报告同步 |

## 6. 遗留与回滚

- 遗留：关键字启发式可能误判（已限定状态码，且只影响建议文案）；ASR 三家未透传上游错误体；`details.network.upstream_*` 暂无前端消费者。
- 回滚：还原 `map_http_status` / `_read_error_body` / `registry` 注入；无 Schema / 数据迁移。
