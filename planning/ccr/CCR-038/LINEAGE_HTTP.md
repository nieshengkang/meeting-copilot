# CCR-038 附件　Wave30 跨会决策 HTTP 与 `lineage` 图契约（`w30.1`）

**T38-1 / T38-2 / T38-3 推荐方案 · v0.2 送审（已按独立复审 Round 1 整改 `B-1`/`H-1`～`H-3`/`M-3`/`M-4`/`M-6`/`L-1`/`L-4`）· NOT_EXECUTED**

本附件在 [07-Wave28 合同](../../../docs/04-api/07-Wave28-Prepare-Contract-v0.1.md)、[08-Wave29 合同](../../../docs/04-api/08-Wave29-Audit-Counterexample-Contract-v0.1.md) 及 Wave 29.5 共用单锁 Runner（`develop@15ec411`）之上扩展 `kind="lineage"` 跨会决策脉络能力，**复用既有 7 个 `/api/v1/agent/*` 端点、鉴权头（`X-MC-Token`、`X-MC-Agent-Session`、`X-MC-Agent-Generation`）、`30s` 操作时限、`120s` 等待时限、`InMemorySaver`、`16` 次转移上限、`65,536 B` 请求体上限、C4 静默清退与无正文日志约束**，不新增端口、不新增 WS 事件、不修改 SQLite Schema、不新增后端 `coach` kind。

## 1. 能力探测、编译门禁与向后兼容矩阵（`GET /api/v1/agent/capabilities`）

- **编译门禁链（fail-closed，命名对齐 `MC_W28_FREEZE_VARIANT` / `MC_W29_AUDIT_BUILD`）**：
  - 后端冻结编译位：`MC_W30_LINEAGE_BUILD`（生成隔离 PYZ 模块 `_w30_build_flags`，读取函数 `is_w30_lineage_build()`，默认 `false`），**强制要求** `W28_AGENT_BUILD === true && W29_AUDIT_BUILD === true`，与 J4 `memoryBuild` 严格互斥（组合配置在 `main.py` 与 `vite.config.ts` 均直接抛错拒绝启动/构建）。
  - 前端编译位：`__W30_LINEAGE_BUILD__`（`vite.config.ts` 在 `mode === 'w30'`（默认联动开启 W28+W29，与既有 `mode === 'w29'` 一致）或显式 `W30_LINEAGE_BUILD=true` 且非 `production`/非 `j4` 时开启；与 `j4` 组合直接 `throw new Error(...)`；`mode === 'production'` 与 `mode === 'j4'` 强锁 `false`，与既有 `vite.config.ts:16-19` 一致）。
  - **`meeting_copilot_backend.spec` 逐级排除**：在 `_W28_EXCLUDED_PACKAGES` 中显式追加 `app.agent.dependencies`、`app.agent.tasks.lineage`、`_w30_build_flags`；在 `_candidate_filter` 中**取消**对 `app.agent.tasks.*` 的无条件放行——仅在 `MC_W30_LINEAGE_BUILD=true` 时放行 `app.agent.tasks.lineage` 与 `app.agent.dependencies`，确保 `ordinary`、`w28_only`、`w29_only` 冻结包绝不泄漏 Wave 30 模块。
- **服务端能力矩阵**：
  - 普通包（`W28=false`）：HTTP `404`。
  - 仅 W28（`W28=true, W29=false, W30=false`）：返回 `w28.1`（原 4 字段不变）。
  - W28 + W29（`W28=true, W29=true, W30=false`）：返回 `w29.1`（原 7 字段不变）。
  - W28 + W29 + W30 隔离候选（`W28=true, W29=true, W30=true`）：返回：

```json
{
  "version": "w30.1",
  "prepare": true,
  "watch": true,
  "max_topics": 6,
  "audit": true,
  "audit_max_clauses": 120,
  "audit_max_weak_clues": 3,
  "lineage": true,
  "coach": true,
  "lineage_max_meetings": 8,
  "lineage_max_slots": 64
}
```

- **客户端版本兼容表（`frontend/src/agent/registry.ts`）**：
  - `prepare`：`w28.1 | w29.1 | w30.1` 且 `prepare === true && max_topics === 6`；
  - `audit`：`__W29_AUDIT_BUILD__ === true` 且 `w29.1 | w30.1` 且 `audit === true && audit_max_clauses === 120 && audit_max_weak_clues === 3`；
  - `lineage`：`__W30_LINEAGE_BUILD__ === true` 且 `version === "w30.1" && lineage === true && lineage_max_meetings === 8 && lineage_max_slots === 64`；
  - `coach`（纯前端视图，无后端任务）：`__W30_LINEAGE_BUILD__ === true` 且 `version === "w30.1" && coach === true`。
- **前后端既有耦合点精确改造清单（闭环 `M-3`）**：

| 文件 | 必改点 | 约束 |
|---|---|---|
| `frontend/src/agent/api.ts` | `AgentTaskKind` 扩为 `'prepare' \| 'audit' \| 'lineage'`；`isAuditCapabilities` 兼容 `'w29.1' \| 'w30.1'`；新增 `validateLineageResumed`（上限 `64`）与 `isLineageCapabilities`；`extractValidatedCandidateSlots`/`validateStatus` 改三路分派（`6 / 120 / 64`） | 不放宽 `prepare: 6` 或 `audit: 120` |
| `frontend/src/services/apiClient.ts` | 扩展任务联合类型、新增 `resumeLineageTask`（独立校验 `bound.kind === 'lineage'`）；为 `getMeetingSegments(meetingId, signal?)` 增加可选 `AbortSignal` | 向后兼容现有调用方 |
| `frontend/vite.config.ts` | 增加 `mode === 'w30'` / `W30_LINEAGE_BUILD` 互斥与 `__W30_LINEAGE_BUILD__`（`production`/`j4` 强锁 `false`，`j4` 组合抛错） | 默认关闭 |
| `backend/app/agent/registry.py` | 新增 `W30_CAPABILITIES_PAYLOAD`、`lineage_enabled` 字段、`assemble_agent_registry` 依赖链（`lineage` 需 `prepare` + `audit`）、`is_runtime_available()` 整组校验 | 静态不可变描述 |
| `backend/app/agent/runner.py` | 扩展 `_GraphT`/scope/graph 联合类型与 `lineage` 适配器，采用**函数内懒导入** `dependencies` / `tasks.lineage` | 严禁 W28/W29 包顶层导入 W30 模块 |
| `backend/app/api/routes_agent.py` | 在 `parse_create_payload` **之前**显式拦截 `if not self._lineage_enabled and isinstance(body, dict) and body.get("kind") == "lineage": raise AgentError(404, AgentErrorCode.NOT_FOUND)` | 确保未启用返 `404` 而非 `422` |
| `backend/app/main.py` | 新增 `w30_lineage_enabled` 装配（限 `APP-W30`）、J4 互斥校验及 `on_delete` 挂载 `tracker.invalidate_meeting` | 不改监听/鉴权/音频/DB |

## 2. 创建跨会脉络任务（`POST /api/v1/agent/tasks`）

当 `kind === "lineage"` 时封闭请求体（拒绝未知键、重复键、孤立代理码元）：

```json
{
  "request_id": "<32-hex>",
  "kind": "lineage",
  "generation": 1,
  "scope": {
    "current": { "meeting_id": "<ended_live_current_id>", "offset": 0 },
    "prior": [
      { "meeting_id": "<ended_live_prior_1>", "offset": 0 },
      { "meeting_id": "<ended_live_prior_2>", "offset": 0 }
    ],
    "topic": "付款时限"
  },
  "snapshot": "<64-hex-sha256>"
}
```

### 强制校验规则与精确错误码拆分（闭环 `H-1` / `M-4`）

1. **数量、去重与偏移**：`prior` 为数组，`0 <= len(prior) <= 7`（故 `1 + len(prior) <= 8`）；所有 `meeting_id`（含 `current`）互不相同且满足 `_ID_RE = ^[A-Za-z0-9_-]{1,128}$`；`offset` 为 `50` 的非负整数倍且 `0 <= offset <= 2_147_483_600`（对齐 `scope.py` `MAX_OFFSET`）。
2. **创建期资格与时间序（独立判定，返 `422` 而非透传 `_extract_meta_tuple` 的 `409`）**：
   - 在 `ReadOnlyLineageScopeAdapter` 内通过注入的只读 `list_meetings` 独立复核每场会议（**不得**直接透传 `_extract_meta_tuple` 的 `409 AGENT_STALE` 用于创建期参数校验）：
     - 必须 `status === "ended"`、`source_mode === "live"`、`is_mock !== true`、`utterance_count >= 1`；
     - 时间比较统一采用**毫秒截断整数**（Python `int(dt.timestamp()) * 1000 + dt.microsecond // 1000`，避免 IEEE-754 浮点 1ms 舍入误差；TS `Date.parse(iso)`），消除 sub-ms 边界差异；
     - 要求 `started_at_ms <= ended_at_ms <= server_now_ms`，且每场 **`prior.started_at_ms < current.started_at_ms`**；
     - 上述创建期任一不满足返回 **`422 VALIDATION_ERROR`**；而在后续 `POST /candidates` / `POST /resume` 复读阶段发现元数据或正文与创建快照不一致，则返回 **`409 AGENT_STALE`**。
3. **主题归一化与统一码点计长（闭环 `M-4`）**：
   - 两端统一执行 `topic_norm = unicodedata.normalize("NFKC", topic).strip()`（TS：`topic.normalize('NFKC').trim()`）；
   - 统一按 **Unicode 码点数**计长（Python `len(topic_norm)` / TS `[...topic_norm].length`），在 `topicScope.ts` 中独立校验，不依赖 `sources.ts:77` 的原始 UTF-16 `.length`；
   - 当 `len(prior) > 0` 时要求 `1 <= code_points(topic_norm) <= 60`；当 `len(prior) == 0` 时允许 `0 <= code_points(topic_norm) <= 60`。
4. **读正文前预算预检（闭环 `H-1`）**：
   - 在拉取任何会议正文**之前**先校验 `sum(m.utterance_count for m in selected) <= 6_000`；超限立即返回 **`413 AGENT_TOO_LARGE`**（零读取正文）；
   - 读取正文后校验总转写 UTF-16 码元 `<= 240_000`，超限同样返回 **`413 AGENT_TOO_LARGE`**，不截断、不降级。
5. **跨端规范摘要（`w30.1` SHA-256，闭环 `B-1` / `L-4`）**：
   - 结构：`["w30.1", topic_norm, current_meeting_projection, sorted_prior_meeting_projections]`
   - **每场 `meeting_projection` 包含完整元数据以捕获时间/标题变更**：`[meeting_id, offset, title, started_at, ended_at, row_count, rows]`（`title` 缺省归一化为 `""`，`started_at`/`ended_at` 归一化为 UTC ISO-8601 毫秒串 `YYYY-MM-DDTHH:MM:SS.sssZ`）；读正文前后均核验 `meta_before == meta_after`；
   - `rows` 按 `row_index` 数值升序，每行为 `[row_index, utterance_id, speaker_id, start_ms, end_ms, text_sha256]`（缺失 `speaker_id` 归一化为 `""`，`text_sha256` 为单句原文 UTF-8 小写 64 位 SHA-256，不含原文；**有意沿用 `w29.1` 仅哈希 `speaker_id` 不含可变显示名 `speaker_name`**，改名不影响摘要）；
   - `sorted_prior_meeting_projections` 按 `(started_at_ms, meeting_id)` 升序排列（保证 `6` 种勾选顺序生成逐字节一致摘要）；
   - 序列化：Python `json.dumps(..., ensure_ascii=False, separators=(",", ":"))` / TS `JSON.stringify(...)`，UTF-8 小写 64 位 SHA-256。两端摘要不一致返回 **`409 AGENT_STALE`**。

```json
[
  "w30.1",
  "付款时限",
  ["mtg_28", 0, "评审主会", "2026-12-28T06:00:00.000Z", "2026-12-28T06:26:00.000Z", 1, [[0, "utt_28_1", "spk_1", 1000, 3200, "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef"]]],
  [
    ["mtg_21", 0, "前序讨论", "2026-12-21T06:00:00.000Z", "2026-12-21T06:30:00.000Z", 1, [[0, "utt_21_1", "spk_2", 500, 2600, "abcdef0123456789abcdef0123456789abcdef0123456789abcdef0123456789"]]],
    ["mtg_22", 0, "方案复核", "2026-12-22T06:00:00.000Z", "2026-12-22T06:25:00.000Z", 1, [[0, "utt_22_1", "spk_2", 800, 2900, "fedcba9876543210fedcba9876543210fedcba9876543210fedcba9876543210"]]]
  ]
]
```

## 3. 提交跨会不透明引用（`POST /api/v1/agent/tasks/{task_id}/candidates`）

严禁提交转写正文、会议标题、文档内容或 UI 断言文案。封闭结构：

```json
{
  "generation": 1,
  "snapshot": "<64-hex-sha256>",
  "items": [
    {
      "slot": 1,
      "status": "active",
      "refs": [
        { "meeting_id": "<ended_live_prior_1>", "row": 0, "utterance_id": "utt_21_1" },
        { "meeting_id": "<ended_live_current_id>", "row": 0, "utterance_id": "utt_28_1" }
      ],
      "has_unverified_premise": false,
      "same_name_distinct_object": false
    }
  ]
}
```

- **结构与边界（闭环 `L-1`）**：
  - `items` 长度 `1 <= len(items) <= 64`（空数组按 `422` 拒绝）；`slot` 从 `1` 起严格递增且唯一（上界 `64`）；
  - `status` 封闭枚举：`active | superseded | withdrawn | ambiguous | conflict`；
  - `refs` 非空数组（单条 `1 <= len(refs) <= 16`），单条 `refs` 内 `(meeting_id, row, utterance_id)` 严禁重复；`meeting_id` 与 `utterance_id` 须匹配 `_ID_RE = ^[A-Za-z0-9_-]{1,128}$`，`0 <= row <= 5999`；
  - 每条 `ref.meeting_id` 必须属于本次 `scope` 且 `(row, utterance_id)` 真实存在；未选会引用或越界行号整体返 **`422 VALIDATION_ERROR`**；
  - **体积预算提醒**：测试 `64` 槽上限时须使用可装入 `65,536 B` 请求体上限的合法短引用（与 `CCR-037/RUNTIME.md:48` 一致），超限整单返 `413 AGENT_TOO_LARGE`。
- **服务端不透明边界与轻量结构校验（闭环 `M-6`）**：
  - 同 `08-Wave29` §3 原则，服务端不重写语义判定，引用存在不能单独证明客户端报出的业务事实（语义真伪由 TS Worker 与前端重算复核）；
  - 服务端强制分流：① 凡 `status in {"ambiguous", "conflict"}` 或 `has_unverified_premise === true` 或 `same_name_distinct_object === true` 的槽号强行纳入 `pending_slots`；② 若**同一 `(meeting_id, utterance_id)`** 同时出现在 `status="active"` 与 `status in {"withdrawn", "superseded"}` 的不同槽号中，图强制将涉及槽号均纳入 `pending_slots` 触发人审暂停。
- **状态槽号兼容（沿用 `CCR-037 C1-A`）**：两端均按创建绑定类型收紧槽号上界（`prepare: 1..6`、`audit: 1..120`、`lineage: 1..64`），禁止统一放宽。

## 4. `lineage` 图节点与人审分流（`backend/app/agent/tasks/lineage.py`）

单任务独立 `InMemorySaver`，累计转移上限 `16` 次，零正文写入检查点：

1. `validate_selection`：核验 `1..8` 场、时间序、读前预算、引用归属与 `w30.1` 摘要；
2. `build_dependencies_and_classify`：调用 `SelectionDependencyTracker.register(...)`，按 §3 强制分流规则划分（无待核槽号则直接完成）；
3. `human_review_interrupt`（纯节点）：存在待核槽号时调用 `interrupt()`，进入 `WAITING_INPUT`，签发一次性 `pause_id`（`remaining_ms <= 120_000`）；
4. `apply_resolution`：仅在产生业务结果的动作（`keep_pending`）下执行锁外来源复读（一致则继续，任一变更转 `STALE` 返 `409 AGENT_STALE`）。

允许恢复动作（`POST /api/v1/agent/tasks/{task_id}/resume`，沿用 `CCR-037 C3-A`）：
- `action: "reselect"` → 直接撤销（`source_rereads == 0`），终态 `CANCELLED`，`pending_slots: []`；
- `action: "keep_pending"` → 复读来源后终态 `DONE`，回传原待核全集 `pending_slots`（**绝不**升格为已确认事实）；
- `action: "cancel"` → 直接撤销（`source_rereads == 0`），终态 `CANCELLED`，`pending_slots: []`。

## 5. `SelectionDependencyTracker` 接口与失效传播边界（闭环 `H-2`）

纯内存 Python 模块（`backend/app/agent/dependencies.py`），**无持久化、无新 WS/REST 端点、无 J4 读写**：

- **精确接口**：
  - `register(session_id: str, task_id: str, meeting_ids: frozenset[str]) -> None`
  - `unregister(task_id: str) -> None`
  - `invalidate_meeting(meeting_id: str) -> list[str]`（返回受影响并被标记失效的 `task_id` 列表，移除对应依赖边）
  - `is_invalidated(task_id: str) -> bool`
  - `active_count() -> int`（供静默清退基线断言使用）
- **触发点与跨端语义**：
  1. `backend/app/main.py:237` 的既有会议删除回调 `on_delete(mid)` 调用 `tracker.invalidate_meeting(mid)`；
  2. 既有 `candidates` / `resume` / `GET /tasks/{id}` 在复读发现会议摘要漂移或 `tracker.is_invalidated(task_id)` 为真时，将任务转入 `STALE` 并返回 `409 AGENT_STALE`（GET 终态返回 `200 STALE` 且无票无结果）；
  3. **并发范围澄清**：共用单锁 Runner 仍维持**单会话最多 1 个活跃任务**；因此「无关选区保持不受影响」在后端指**跨会话（全局最多 2 活跃图）及 Tracker 内部无关 `task_id` 引用条目不受影响**，在前端指**不同工作区/未含变更会议的临时内存视图引用不受影响**（用例/复习/交接草稿标记由前端内存状态联动废止）。
- **有界生命周期**：随终态保留期（`30s`）及 `C4` 会话最高代次清退同步调用 `unregister`；**零 J4 决策库读写**（`j4_reads == 0`、`j4_writes == 0`）。

## 6. 错误码映射（含跨任务精确映射）

沿用 `07` / `08` 封闭错误壳（固定文案、空 `details: {}`、`Cache-Control: no-store`、无原文与令牌回显）：

| HTTP | 错误码 | 精确触发场景 |
|---|---|---|
| `401` | `UNAUTHORIZED` | 缺失或错误 `X-MC-Token` |
| `404` | `NOT_FOUND` | 构建未开启、`lineage` 未启用（先于 `parse_create_payload` 拦截）、任务不存在、**跨会话**操作或释放后旧票 |
| `409` | `AGENT_STALE` | `candidates`/`resume` 复读证明任一已选会议变更/删除/时间/标题变化、摘要不符、或 `tracker.is_invalidated` |
| `409` | `AGENT_CONFLICT` | 同快照错代次、同键异参、跨类型同键、并发重复恢复、**同会话将 `lineage` 的 `pause_id` 跨任务发往活跃 `prepare`/`audit` 任务** |
| `410` | `AGENT_EXPIRED` | `pause_id` 或任务超过时限 |
| `413` | `AGENT_TOO_LARGE` | 请求体 `>65,536 B`，或读前 `sum(utterance_count) > 6,000`，或读后总转写 `>240,000` UTF-16 码元 |
| `422` | `VALIDATION_ERROR` | 创建期超 `8` 场、重复会、非 `ended`/`live`/模拟、伪造未来或非早于主会时间、未选会引用、空 `items`、`>64` 槽、非法 `action`、`prior` 非空缺 `topic`、`refs` 重复或非法 ID |
| `429` | `AGENT_CAPACITY` | 共用 Runner 全局/会话配额已满（不耗票、不续期） |
| `500` | `INTERNAL_ERROR` | 内部未预期异常（不伪装为 `503`） |
| `503` | `AGENT_UNAVAILABLE` | 已启用但图工厂/依赖缺失、探测失败或清退故障停用（不影响旧会议与原路径） |
