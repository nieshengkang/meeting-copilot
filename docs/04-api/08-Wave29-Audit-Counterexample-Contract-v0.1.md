# 08 · Wave 29 三方核查与反例推演接口与规则合同（v0.1）

- **状态**：已获 `OD-063` Stage 1 & Stage 2 批准（`G2` 固化，默认编译开关关闭 `fail-closed`）
- **上游来源与 UTF-8 LF SHA-256 指纹**：
  - `planning/ccr/CCR-036/AUDIT_HTTP.md`：`d02007357c8aae8e62b702a012e431f5b426a7e63827019fa59b6ef8ecfe6f11`
  - `planning/ccr/CCR-036/RULES_DSL.md`：`f7b18a1a2ced8f54274707bb98f3c3a45909f8a70affad523d20e3ea22fcbc86`
- **增量关系**：在 [07 · Wave 28 Prepare 合同](./07-Wave28-Prepare-Contract-v0.1.md) 之上向后兼容扩展 `kind="audit"`，**零新增端口、零新增 WS 事件、零新增 Electron IPC、零 SQLite Schema 迁移（维持 `v8`）、零新增模型调用**。

## 1. 能力探测与双门禁（`GET /api/v1/agent/capabilities`）

- 普通构建（`W28_AGENT_BUILD=false`）：HTTP `404`。
- 仅开 Wave 28 构建（`W28_AGENT_BUILD=true, W29_AUDIT_BUILD=false`）：维持 `w28.1`（`{"version":"w28.1","prepare":true,"watch":true,"max_topics":6}`），不暴露 `audit`；请求 `kind="audit"` 返 `404`。
- 同时开启 Wave 29 隔离构建（`W28_AGENT_BUILD=true, W29_AUDIT_BUILD=true`）：返回
  `{"version":"w29.1","prepare":true,"watch":true,"max_topics":6,"audit":true,"audit_max_clauses":120,"audit_max_weak_clues":3}`。
- 前端双门禁必须同时满足 `__W29_AUDIT_BUILD__ === true` 与服务端 `version === "w29.1" && audit === true`，且与 J4 `memoryBuild` 互斥。

## 2. 创建三方核查任务（`POST /api/v1/agent/tasks`，`kind="audit"`）

- 请求字段封闭：`request_id`（32-hex）、`kind: "audit"`、`generation`（正整数）、`scope: { kb_id, old_doc: { doc_id, version }, meeting: { meeting_id, offset }, new_doc: { doc_id, version } }`、`snapshot`（64-hex 小写 SHA-256）。
- 三角色互斥：`old_doc.doc_id !== new_doc.doc_id`；两文档同属启用且非模拟的 `kb_id`、状态就绪；主会为已结束 `live` 非模拟会议，`utterance_count >= 1`，`offset` 为 50 的非负整数倍。
- 统一预算上限：转写 `<= 6,000` 句 / `<= 240,000` UTF-16；两文档总块 `<= 400`；三方总 UTF-16 `<= 600,000`。超限整体返 `413 AGENT_TOO_LARGE`。
- `w29.1` 规范投影（Python / TS 逐字节一致，无空白、UTF-8、禁止孤立代理码元）：
  - `["w29.1", kb_id, old_doc_projection, meeting_projection, new_doc_projection]`
  - 文档投影：`[doc_id, version, chunks]`，`chunks` 为按 `(chunk_id, heading_path)` 字典序升序的 `[chunk_id, heading_path, content_sha256]`；缺失 `version` 或 `heading_path` 归一化为 `""`。
  - 会议投影：`[meeting_id, offset, row_count, rows]`，`rows` 为按 `row_index` 数值升序的 `[row_index, utterance_id, speaker_id, start_ms, end_ms, text_sha256]`；缺失 `speaker_id` 归一化为 `""`。

## 3. 提交六维不透明引用（`POST /api/v1/agent/tasks/{task_id}/candidates`）

- 禁止提交任何正文/标题/文案。仅接受封闭字段：`generation`、`snapshot`、`items`（`<= 120` 项）。
- 每项包含：`slot`（1..N 连续升序）、`verdict`（`verified | insufficient | conflict`）、`dimensions`（封闭六维非空子集，无重复）、`old_refs`（`doc_id`, `chunk_id`）、`meeting_refs`（`row`, `utterance_id`）、`new_refs`（`doc_id`, `chunk_id`）、`weak_clue_count`（`0..3`）、`gap_codes`。
- 任一跨角色/跨库/越界引用或 `weak_clue_count > 3` 整体返 `422 VALIDATION_ERROR`；摘要不匹配返 `409 AGENT_STALE`；客户端 `verified` 若缺必要维度或含 `gap_codes`，服务端图强制分流至 `insufficient`。

## 4. `audit` 图节点与人审分流（`resume`）

- 节点：`validate_roles → classify_findings → human_review_interrupt（纯中断）→ apply_decision`（单任务 `InMemorySaver`，上限 `16` 步，仅存整型槽位、状态码与代次，严禁存正文/标题/凭据）。
- 仅允许三种恢复动作：`reselect`（`CANCELLED`）、`keep_pending`（`DONE`，附 `pending_slots`，严禁升格为已确认事实）、`cancel`（`CANCELLED`）。禁止强行确认/忽略冲突。

## 5. 错误码映射（固定安全文案，空 `details = {}`）

| HTTP | 错误码 | 触发场景 |
|---|---|---|
| `401` | `UNAUTHORIZED` | 缺失/无效 `X-MC-Token` |
| `404` | `NOT_FOUND` | 未开构建、`audit` 未启用、任务不存在或跨会话 |
| `409` | `AGENT_STALE` / `AGENT_CONFLICT` | 换版/摘要不匹配 / 同键异参、代次或状态冲突 |
| `410` | `AGENT_EXPIRED` | `pause_id` 或任务已过期 |
| `413` | `AGENT_TOO_LARGE` | 请求体 > 65,536 B 或资料超 `w29.1` 预算 |
| `422` | `VALIDATION_ERROR` | 角色相同、跨库、越界引用、`weak_clue_count > 3`、非法 `action` |
| `429` | `AGENT_CAPACITY` | 并发槽位已满 |
| `503` | `AGENT_UNAVAILABLE` | `langgraph` 运行时或 `audit` 只读适配器不可用 |

## 6. 六维条款与受限 DSL 规则引用（规则定义已批准，TS 实现待 `DEV-III`）

- 封闭六维：`subject` / `action` / `condition` / `metric` / `polarity` / `sequence`；「并释放库存」`immediacy` 必为 `"unspecified"`；`MAX_WEAK_CLUES = 3`。
- 封闭 AST：单位仅 `s | min`、比较符仅 `lt | lte | eq | gte | gt`、显式起点 `"order_created"`、订单类 `normal | seckill | stock`、支付态 `unpaid_confirmed | paid | payment_unknown`；零 `eval` / `new Function`；强制分列严格结果、显式假设试算与缺失条件。
