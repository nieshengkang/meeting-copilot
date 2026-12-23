# CCR-019 上游错误详情透传与状态码限定建议 — 验收报告

- **日期**：2026-12-14
- **分支**：`fix/ccr-019-upstream-error-detail`（base `develop` @ `430f25f`）
- **Issue**：[M19-BE-001](../../../issues/wave-19/M19-BE-001.md) · **CCR**：[CCR-019](../../../ccr/CCR-019-upstream-error-detail-and-advice.md)
- **状态**：实现完成并完成**三轮**独立 Reviewer 审查与修复；**CCR-019 已于 2026-12-15 获人工 CTO 批准（含 §3 文案）**，Contract 01 §3.5 / §5 已随本 PR 的 docs-only 提交落地，待人工批准合入 `develop`

## 1. 交付内容

| 模块 | 变更 |
|---|---|
| `backend/app/core/network.py` | `map_http_status` 接受 `response_text`；`details.network` 扩展 `http_status` / `upstream_code` / `upstream_message`；白名单 JSON 提取（`_extract_upstream_error`，含顶层 `error_code` / `error_message`，**不透传字符串 `error`**）、标量-only + **两次脱敏**（原文 → 折叠空白 → 再脱敏）+ 截断（80 / 240 字符）、`advice` 状态码限定（`{400, 401, 403, 429}`）、`MAX_UPSTREAM_ERROR_BODY_BYTES = 8 KB`、`provider_http_status_error` WARNING（含 `upstream_detail=extracted\|none\|suppressed`，**不含 `upstream_message`**）、`NetworkPolicy.secret_values_provider` + **fail-closed**（缺提供者 / 抛错 / `< 4` 字符密钥 → 完全不透传）；**`message` 不变** |
| `backend/app/providers/openai_compat.py` | `_read_error_body` 有界读取（流式按块、到 8 KB 即停；缓冲路径按**字节**截断、`errors="ignore"` 解码）；连通性探测 / LLM 流式 / Embedding 三处传入错误体 |
| `backend/app/providers/registry.py` | `build_network_policy` 注入 `secrets.iter_secret_values` 供脱敏使用（密钥仅内存） |
| `backend/tests/test_network_policy.py` | **+17 用例**（双通道 4xx 透传；非 JSON / HTML / 非标量 / 字符串 `error` / JSON 数组不透传；顶层 `error_code` / `error_message` / `detail`；状态码限定含 407 / 429 / 403 关键字；运行期密钥脱敏（含含空白密钥、**空白变体**与 `upstream_code`）；fail-closed 三种情形 + `suppressed` 日志；空 / 非字符串密钥提供者；`> 8 KB` JSON 无详情；80 / 240 截断与控制字符折叠；上游 message 不进日志与下游 `%s` 日志；流式 / 缓冲 8 KB 字节上限 + 非 UTF-8 body；`response_text=None` 与字段白名单） |
| `planning/ccr/CCR-019-*.md`、`planning/issues/wave-19/M19-BE-001.md` | CCR 草案（含 §3 待确认文案、§6 遗留、§7 批准后落契约文本）与 Issue |
| `docs/04-api/01-Local-Core-Contract-v0.1.md` | §3.5 字段枚举与白名单 / 脱敏 / fail-closed / 上限 / 状态码限定 / 日志 / 前端不展示；§5 修订记录（**2026-12-15 获批后随本 PR 的 docs-only 提交落地**） |

## 2. 门禁实测（本机，Windows）

| 命令 | 结果 |
|---|---|
| `python tools/check-architecture.py` | **PASSED** — 5 规则 / 0 违规（74 / 31 / 13 / 12 / 69 文件） |
| `pytest backend/tests -q` | **407 passed**（develop 基线 390 + 本 PR 17） |
| `python -m unittest discover -s tools -p "test_*.py"` | **Ran 47 tests — OK** |
| `pytest e2e/ -q -rs` | **34 passed，0 skipped** |
| `npm --prefix frontend run typecheck && test && build` | 未改动前端，**本地未执行**（CI 仍全量执行） |
| PyInstaller 冻结冒烟 12/12 | **NOT_EXECUTED**（留待发布流程） |

## 3. Mock / Real 边界

- 全部单测使用 `httpx.MockTransport` 构造 4xx 响应体；**真实百炼 / OpenAI 兼容服务商的 4xx 错误体未联调（`NOT_EXECUTED`）**。
- 真实链路（真实 Key、真实网络）下 `advice` 关键字启发式与白名单字段覆盖度需在 `M17-QA-003` 真机验收中抽查。

## 4. 安全与隐私

- **脱敏**：提取值按**原文**经 `redact_text(text, 运行期密钥值)` 脱敏 → 折叠空白 → **再脱敏一次** → 截断；运行期密钥的**折叠形态**一并加入脱敏列表（覆盖上游以不同空白数量回显的情况）；单测证明 `sk-…`、非 `sk-` 前缀密钥、含双空格密钥及其空白变体都不出现在 `details`（含 `upstream_code`）与日志中。
- **fail-closed**：未注入运行期密钥提供者、提供者抛错、存在 `< 4` 字符密钥时**完全不透传**上游字段，并在日志中以 `upstream_detail=suppressed`（不含内容）留痕。
- **`message` 不变**：上游详情只进 `details.network`，因此不会进入 UI、落库 `error_message`，也不会被下游 `logger.warning("… %s", exc)` 写入日志 / 诊断包（SSOT §4.5）；单测模拟下游 `%s` 日志断言无泄漏。
- 日志仅记录已脱敏的 `upstream_code` + 状态；非 JSON / HTML / 非对象 / 字符串 `error` / 非标量字段一律不透传；解析上限 8 KB（按字节）。

## 5. 独立 Reviewer 审查修复记录

**首轮（结论「不建议合并」）**

| 级别 | 问题 | 修复 |
|---|---|---|
| Blocking | 上游 message 经下游 `%s` 日志进入诊断包 | `message` 不再拼接上游详情，仅保留在 `details.network`；新增下游日志模拟用例 |
| Blocking | 未获批准的契约修订随 PR 合入 | 契约正文改动移出本 PR，改为 CCR-019 §7「批准后 docs-only 落地」 |
| High | 白名单实现与契约文字不一致（缺 `error_code` / `error_message`；字符串 `error` 越界透传） | 补齐顶层字段；删除字符串 `error` 分支；补用例 |
| High | 「8 KB 上限」对缓冲路径不成立、字符切片在 CJK 下超限 | 缓冲路径改按字节截断 + `errors="ignore"`；docstring 与 CCR 改为「解析上限」 |
| Medium | 脱敏 fail-open | `_runtime_secrets` 返回 `None` 即 fail-closed；补三种 fail-closed 用例 |
| Medium | 「前端不展示上游字段」与实现矛盾、落库未披露 | 随 Blocking 1 解决（`message` 不变） |
| Medium | 测试断言范围过窄 | 新增下游 `%s` 日志、407、JSON 数组、非 UTF-8、> 8 KB JSON、截断边界等用例 |

**复审（结论「修改后复审」）**

| 级别 | 问题 | 修复 |
|---|---|---|
| High | 代码已落地未批准的 API 字段扩展与用户可见文案 | **流程门禁**：合并前须 CTO 批准 CCR-019 与 §3 文案（未自行绕过） |
| Medium | 折叠空白在脱敏之前，含空白的运行期密钥可能逃逸 | 改为「原文脱敏 → 折叠 → 再脱敏」；补含双空格密钥用例 |
| Medium | 影响范围与实际效果不符（会议页零改进未披露） | CCR 影响范围改为「设置页 / 连通性测试 `advice` 文案变化；会议页无变化」，§6 遗留补「WS `error` 事件不带 `advice` / `upstream_*`」 |
| Low | 非 UTF-8 字符集错误体不再产生详情 | 记为已知限制（CCR §6），保持 UTF-8 + `ignore` 的安全方向 |
| Low | fail-closed 跨密钥耦合且静默 | 抑制时日志记录 `upstream_detail=suppressed`（不含内容）；补空 / 非字符串密钥提供者用例 |
| Low | `upstream_code` 脱敏未覆盖 | 补 `upstream_code` 脱敏与日志断言 |

**第三轮（结论「建议合并」，代码侧无 Blocking / High）**

| 级别 | 问题 | 修复 |
|---|---|---|
| High | 代码已落地未批准的字段扩展与文案 | **流程门禁**：合并前须 CTO 批准 CCR-019 与 §3 文案，并按 §7 落地契约 docs-only |
| Low | 含空白密钥的「空白变体」仍可逃逸（上游以不同空白数量回显） | 运行期密钥的折叠形态一并加入脱敏列表；补空白变体用例 |
| Low | 台账数字未同步（`+10` / `21 passed`） | CCR / Issue / 验收报告统一为 `+17` / `28 passed` / `407 passed`，并补记 `upstream_detail` 状态 |

## 6. 遗留与回滚

- 遗留：关键字启发式可能误判（已限定状态码，且只影响建议文案）；ASR 三家未透传上游错误体；`details.network.upstream_*` 暂无前端消费者；会议页无用户可见改进；非 UTF-8 字符集错误体无详情；fail-closed 跨密钥耦合（任一 `< 4` 字符密钥会抑制全部上游详情）。
- 回滚：还原 `map_http_status` / `_read_error_body` / `registry` 注入；无 Schema / 数据迁移。

## 7. 补充真实证据（2026-12-23）

- **脚本修复与百炼真实 `401` 实测（`scripts/acceptance/network_error_evidence.py`，exit `0`）**：证据归档于 [real-network-error-evidence.json](../../2026-12-23/ccr-019-upstream-error-detail/real-network-error-evidence.json)（未覆盖 2026-11-25 历史证据）。
  - 脚本补齐：`backend` `sys.path` 引导、注入 `secret_values_provider`（仅限该探测假 Key）、`_capture()` 输出 `http_status / upstream_code / upstream_message`、新增 `--out` 可选输出路径。
  - **百炼真实 `401`（假 Key `sk-invalid-acceptance-key`）**：
    - `code = PROVIDER_AUTH_FAILED`、`http_status = 401`、`stage = http_status`、`proxy_used = false`；
    - `message = "LLM 服务商拒绝凭据（HTTP 401）"`（未污染用户可见消息）；
    - `details.network.upstream_code = "invalid_api_key"`，`upstream_message` 已提取且仅存于 `details.network`；
    - 告警日志仅输出 `upstream_code=invalid_api_key upstream_detail=extracted`，未打印 `upstream_message`（符合 SSOT §4.5）。
  - **同批其余探测**：`proxy_failure` → `NETWORK_PROXY_FAILED`（`stage=timeout`）；`timeout_failure` → `PROVIDER_TIMEOUT`（`500ms`）；`dns_failure` 在当前本机网络环境下返回 `NETWORK_TLS_FAILED`（`SSLEOFError`，未返回 `NETWORK_DNS_FAILED`，如实记录）。
- **仍未执行（`NOT_EXECUTED`）**：真实服务商 `400 / 403 / 429` 响应体透传与含真实密钥场景。
