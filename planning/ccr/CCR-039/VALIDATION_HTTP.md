# CCR-039 附件　Wave31 研发影响与测试设计 HTTP 与 `validation` 图契约（`w31.1`）

**T39-3 / T39-4 推荐方案 · v0.2 送审（已按独立复审 Round 1 整改 `H-3`/`H-4`/`H-5`/`M-1`/`M-2`/`M-3`/`L-1`） · NOT_EXECUTED**

本附件在 [07-Wave28 合同](../../../docs/04-api/07-Wave28-Prepare-Contract-v0.1.md)、[08-Wave29 合同](../../../docs/04-api/08-Wave29-Audit-Counterexample-Contract-v0.1.md)、[09-Wave30 合同](../../../docs/04-api/09-Wave30-Lineage-Coach-Contract-v0.1.md) 及 Wave 29.5 共用单锁 Runner（`develop@9f3cfae`）之上扩展 `kind="validation"` 纯业务验收核验能力，**复用既有 7 个 `/api/v1/agent/*` 端点、鉴权头（`X-MC-Token`、`X-MC-Agent-Session`、`X-MC-Agent-Generation`）、`30s` 操作时限、`120s` 等待时限、`InMemorySaver`、`16` 次转移上限、`65,536 B` 请求体上限、C4 静默清退与无正文日志约束**。**铁律：代码片段、文件名、本地绝对路径与桌面 `grantId`/`materialRef` 严禁进入 Python 服务端、图检查点、日志、MCP 或模型链路。**

## 1. 能力探测、编译门禁链与向后兼容矩阵（`GET /api/v1/agent/capabilities`）

- **编译门禁链（`fail-closed`）**：
  - 后端冻结编译位：`MC_W31_VALIDATION_BUILD`（workpath 生成隔离 PYZ `_w31_build_flags.py`，读取函数 `is_w31_validation_build()`，默认 `False`），**强制要求** `MC_W28` + `MC_W29_AUDIT_BUILD=true` + `MC_W30_LINEAGE_BUILD=true` 全部开启，与 J4 `candidate`/`official` 严格互斥（组合配置在 `main.py` 直接抛 `ConfigError`）。
  - **`meeting_copilot_backend.spec` 逐级排除与对称修改**：① `_W28_EXCLUDED_PACKAGES` 追加 `app.agent.guards`、`app.agent.tasks.validation`、`_w31_build_flags`；② `_write_isolated_build_flags(..., w31_validation_enabled=False)` 仅在三者全真时生成 `_w31_build_flags.py`；③ `MC_W31_VALIDATION_BUILD=true` 若缺 `MC_W29_AUDIT_BUILD=true` 或 `MC_W30_LINEAGE_BUILD=true` 直接 `raise SystemExit(...)`；④ `_candidate_filter` 显式拦截 `app.agent.guards`（不在 `app.agent.tasks.*` 子树下）与 `app.agent.tasks.validation`；⑤ `hiddenimports` / `else: excludes += [...]` 对称管理上述三模块，确保 `ordinary`、`w28`、`w29`、`w30` 冻结包绝不泄漏 Wave 31 模块。
  - **前端编译位布尔推导（由 `M31-INT-001` 写入 `frontend/vite.config.ts`，对齐既有 `isLockedMode`）**：
    - `isJ4Mode = mode === 'j4' || process.env.J4_BUILD_ENABLED === 'true'`
    - `validationRequested = mode === 'w31' || mode === 'w31-files' || process.env.W31_VALIDATION_BUILD === 'true' || process.env.W31_LOCAL_FILES_BUILD === 'true'`（与 `isJ4Mode` 同时为真直接 `throw new Error(...)`）
    - `isLockedMode = mode === 'production' || isJ4Mode`
    - `w31ValidationBuild = !isLockedMode && (mode === 'w31' || mode === 'w31-files' || (w30LineageBuild && process.env.W31_VALIDATION_BUILD === 'true'))`（注意：`--mode w31-files` 自动开启 `w31ValidationBuild`；`w30LineageBuild` 同步涵盖 `mode === 'w31' || mode === 'w31-files'`，从而级联开启 `w29AuditBuild` 与 `w28AgentBuild`）
    - `w31LocalFilesBuild = !isLockedMode && w31ValidationBuild && (mode === 'w31-files' || process.env.W31_LOCAL_FILES_BUILD === 'true')`（强制依附 `w31ValidationBuild`；`production`/`j4` 强锁 `false`）
    - 与 `W28_WATCH_RELAY_BUILD=true` 组合：`w28WatchRelayBuild = !isLockedMode && relayRequested`（当 `relayRequested = mode === 'w28-relay' || ((mode === 'w28' || mode === 'w31' || mode === 'w31-files') && process.env.W28_WATCH_RELAY_BUILD === 'true')`），显式保留浮窗中继能力而不向浮窗注入文件桥。
- **服务端能力矩阵**：
  - 普通包（`W28=false`）：HTTP `404`。
  - W28 / W28+W29 / W28+W29+W30：分别维持 `w28.1`（4 字段）/ `w29.1`（7 字段）/ `w30.1`（11 字段），请求 `kind="validation"` 在 `parse_create_payload` **之前**拦截返 `404 NOT_FOUND`。
  - W28 + W29 + W30 + W31 隔离候选（返回 **14 字段，不含桌面 `local_files` 字段**，因后端不感知桌面文件桥）：

```json
{
  "version": "w31.1",
  "prepare": true,
  "watch": true,
  "max_topics": 6,
  "audit": true,
  "audit_max_clauses": 120,
  "audit_max_weak_clues": 3,
  "lineage": true,
  "coach": true,
  "lineage_max_meetings": 8,
  "lineage_max_slots": 64,
  "checks": true,
  "impact": true,
  "validation_max_cases": 64
}
```

- **客户端向后兼容表与精确耦合改造点（`M31-INT-001` 必须逐项修改）**：
  - `prepare`：`w28.1 | w29.1 | w30.1 | w31.1` 且 `prepare === true && max_topics === 6`；
  - `audit`：`__W29_AUDIT_BUILD__ === true` 且 `w29.1 | w30.1 | w31.1`；
  - `lineage` / `coach`：`__W30_LINEAGE_BUILD__ === true` 且 `w30.1 | w31.1`；
  - `checks` / `impact`：`__W31_VALIDATION_BUILD__ === true` 且 `version === "w31.1" && checks === true && impact === true && validation_max_cases === 64`（桌面文件匹配控件**另行**要求 `__W31_LOCAL_FILES_BUILD__ === true && Boolean(window.copilotBridge?.agentMaterial)`）。

| 文件 | 必须改造的具体函数 / 符号 | 约束 |
|---|---|---|
| `frontend/src/agent/api.ts` | `AgentTaskKind` 扩 `'validation'`；`AgentCapabilities`/`AuditCapabilities`/`LineageCapabilities` 的 `version` 扩 `'w31.1'`；`isAuditCapabilities` 扩 `w29.1\|w30.1\|w31.1`；`isLineageCapabilities` 扩 `w30.1\|w31.1`；新增 `ValidationCapabilities`、`isValidationCapabilities`、`validateValidationResumed(64)`；`extractValidatedCandidateSlots` 与 `validateStatus` 扩 `'validation'` 分支（上界 `64`，避免静默回退 `PREPARE_MAX_SLOTS=6`） | 不放宽 `prepare:6`、`audit:120`、`lineage:64` |
| `frontend/src/agent/registry.ts` | 新增 `isW31ValidationBuildEnabled` 与 `isW31LocalFilesBuildEnabled`（两者均须先判断 `if (memoryBuild) return false;`）；`isClientTaskAvailable` 中 `prepare` 扩 `w31.1` 且显式分派 `kind === 'lineage'` vs `kind === 'validation'`（消除末尾 fallback 误归类 `lineage`）；`getRegisteredAgentViews` 挂载 `'checks'`/`'impact'` | 默认构建与 J4 构建零探测 |
| `frontend/src/services/apiClient.ts` | `createAgentTask` 与 `submitAgentCandidates` 入参联合类型扩 `ValidationCreateRequest` / `ValidationCandidatesRequest`；新增 `resumeValidationTask`（校验 `bound.kind === 'validation'`） | 保持现有调用方兼容 |
| `backend/app/agent/runner.py` | 依赖追踪判定抽为 `in ("lineage", "validation")`（覆盖 `runner.py:778,878,960,963,1065,1123,1216,1226,1304,1397,1516` 共 11 处及 line `264` 初始化检查）；扩充类型联合（`_GraphT:151`、`_TaskRecord.scope:168`、`_TaskRecord.graph:183`）与 `validation` 适配器（函数内懒导入） | 严禁新建第二份配额表 |
| `backend/app/api/routes_agent.py` | `AgentRoutesMiddleware.__init__` 扩 `validation_enabled: bool \| None = None` 与 `registry.validation_enabled` 读取；`_ensure_kind_available_or_raise` 与 `POST /tasks`、`POST /candidates`、`POST /resume` 补 `self._validation_enabled` 分支（`parse_create_payload` **前**拦未启用 `validation` 返 `404`） | 不改变既有 7 路由与错误壳 |

## 2. 创建纯业务验收核验任务（`POST /api/v1/agent/tasks`）

当 `kind === "validation"` 时封闭请求体（拒绝未知键、重复键、孤立代理码元及 `guards.py` 命中项）：

```json
{
  "request_id": "<32-hex>",
  "kind": "validation",
  "generation": 1,
  "scope": {
    "kb_id": "<enabled_non_mock_kb_id>",
    "old_doc": { "doc_id": "<old_doc_id>", "version": "v1" },
    "meeting": { "meeting_id": "<ended_live_meeting_id>", "offset": 0 },
    "new_doc": { "doc_id": "<new_doc_id>", "version": "v4" }
  },
  "snapshot": "<64-hex-sha256>"
}
```

### 校验规则与错误码分离

1. **三角色选区与资格（创建期返 `422`）**：复用 `AuditScopeRef` 资格约束——同一启用非模拟知识库、`old_doc.doc_id !== new_doc.doc_id`、两份文档均为启用且就绪非模拟、主会为已结束 `live` 非模拟且 `utterance_count >= 1`、`offset` 为 `50` 的非负整数倍且 `<= 2_147_483_600`。创建期任一不满足在 `ReadOnlyValidationScopeAdapter` 独立返回 **`422 VALIDATION_ERROR`**（不透传 `409`）。
2. **读前/读后预算**：读正文前预检 `old_chunk_count + new_chunk_count <= 400` 且 `utterance_count <= 6,000`，超限返 **`413 AGENT_TOO_LARGE`**（零读正文）；读后校验总转写 UTF-16 `<= 240,000`、三方材料总 UTF-16 `<= 600,000`，超限同样返 **`413 AGENT_TOO_LARGE`**。
3. **`w31.1` 规范摘要（7 元 `meeting_proj`，捕获标题与时间变更）**：
   - 顶层结构：`["w31.1", kb_id, old_doc_proj, meeting_proj, new_doc_proj]`
   - `old_doc_proj` / `new_doc_proj`：`[doc_id, version, [[chunk_id, heading_path, content_sha256], ...]]`（按 `(chunk_id, heading_path)` 升序）；
   - **`meeting_proj`（含完整元数据，区别于旧 `w29.1` 4 元结构）**：`[meeting_id, offset, title, started_at, ended_at, row_count, rows]`（`title` 缺省归一化为 `""`，`started_at`/`ended_at` 归一化为 UTC ISO-8601 毫秒串 `YYYY-MM-DDTHH:MM:SS.sssZ`，读正文前后均核验 `meta_before == meta_after`）；
   - `rows`：`[row_index, utterance_id, speaker_id, start_ms, end_ms, text_sha256]`（按 `row_index` 升序，不含原文与可变 `speaker_name`）；
   - 序列化：UTF-8 无空白 JSON 小写 64 位 SHA-256。两端摘要不符或复读漂移返回 **`409 AGENT_STALE`**。
4. **依赖失效联动（对齐真实 `runner.py` 语义）**：创建成功时复用既有 `SelectionDependencyTracker`（`register(session_id, task_id, frozenset({scope.meeting.meeting_id}))`），联动 `backend/app/main.py:256` `on_delete(mid)`；**进入任意终态时立即调用 `_unregister_dependency(rec.task_id)`（`runner.py:473`），并在 purge（`440`）、shutdown（`1708`）及 C4 清退路径兜底清理**。

## 3. 零代码 / 零路径守卫（`backend/app/agent/guards.py`）

在 `routes_agent.py` 未启用 `404` 拦截**之后**，仅在 `kind === "validation"` 分支（`parse_create_payload` / `parse_validation_candidates_payload` / `parse_validation_resume_payload`）及 `ReadOnlyValidationScopeAdapter` 中执行封闭守卫（严禁挂到全局 `read_strict_json` 上，以免未启用构建收到含 `code` 的 `validation` 请求误返 `422` 而非 `404`）。**命中任一即返 `422 VALIDATION_ERROR`（固定文案、空 `details: {}`、零输入回显）**：
1. **禁收代码与桌面代理键**：拒绝任何未知字段（显式威胁例包括 `code`、`snippet`、`source_code`、`file_path`、`path`、`local_path`、`grant_id`、`material_ref`、`command`、`script`、`shell`）；
2. **解码后字符串路径/代码/命令哨兵拦截（大小写不敏感）**：对解析后的全部递归字符串值拒绝命中：
   - Windows 盘符路径：`[A-Za-z]:\\` 或 `[A-Za-z]:/`；
   - UNC 网络盘 / 设备路径：`\\\\`、`\\.\` 或 `\\?\`；
   - URL 文件协议：`file://`；
   - POSIX 宿主路径前缀：`/Users/`、`/home/`、`/etc/`、`/var/`、`/proc/`；
   - Markdown 代码围栏：```` ``` ```` 或常见命令注入关键字组合（`rm -rf`、`powershell `、`cmd.exe`、`subprocess`、`os.system`、`eval(`）。
3. **受控 `gap_codes` 标识符**：每条 `gap_code` 必须匹配 `^[a-z][a-z0-9_]{1,63}$`（单条最多 `8` 个唯一码），彻底封堵借 `gap_codes` 偷带路径或代码片段。
4. **运行期哨兵零泄漏**：验证无代码与有桌面代码两种前端路径下，服务端请求体、检查点、错误响应、日志均含 **`0` 条**代码哨兵、文件名与绝对路径。

## 4. 提交纯业务不透明引用（`POST /api/v1/agent/tasks/{task_id}/candidates`）

封闭载荷（拒绝 `65,536 B` 超限）：

```json
{
  "generation": 1,
  "snapshot": "<64-hex-sha256>",
  "items": [
    {
      "slot": 1,
      "category": "positive",
      "determinable": true,
      "four_tuple_complete": true,
      "old_refs": [{ "doc_id": "<old_doc_id>", "chunk_id": "<old_chunk_id>" }],
      "meeting_refs": [{ "row": 0, "utterance_id": "<utt_id>" }],
      "new_refs": [{ "doc_id": "<new_doc_id>", "chunk_id": "<new_chunk_id>" }],
      "gap_codes": []
    }
  ]
}
```

- **结构边界与体积说明**：`items` 长度 `1..64`（空数组返 `422`）；`slot` 从 `1` 严格递增；`category` 封闭枚举 `positive | boundary | exception | pending`；至少含一类非空引用（`old_refs` / `meeting_refs` / `new_refs`，单类上限 `32` 条、**数组内严禁重复**且须真实归属本次 `scope` 与行号）；`gap_codes` 上限 `8` 项、**严禁重复**且匹配受控标识符正则。注：现实短 ID 用例远低于 `65,536 B`；若构造理论满配（`64` 槽 × `96` 引用 × `128` 字符 ID），将按契约提前触发 `413 AGENT_TOO_LARGE`（与 `audit` 同策）。
- **服务端反信任与矛盾载荷拦截（判定归属明确）**：
  - 业务四要素与三方证据充分性判定由前端 `testCases.ts` 负责，服务端不重写语义解析；
  - 服务端强制结构防矛盾：若 `determinable === true` 且满足任一矛盾条件（`four_tuple_complete === false`、`category === "pending"`、或 `len(gap_codes) > 0`），直接返 **`422 VALIDATION_ERROR`**；
  - 若 `determinable === false`、`category === "pending"` 或 `len(gap_codes) > 0`，图强制将该槽号纳入 `pending_slots` 触发人审暂停（绝不允许静默升格为可判定）。

## 5. `validation` 图节点与人审分流（`backend/app/agent/tasks/validation.py`）

单任务独立 `InMemorySaver`，累计转移上限 `16` 次，检查点仅保存整数槽号、类别码、布尔标志、计数与 `generation`，**零正文、零 ID、零代码、零路径**：
1. `validate_business_inputs`：复核槽位连续性、反信任矛盾标志与边界；
2. `classify_cases`：划分为 `determinable_slots` 与 `pending_slots`（无 `pending_slots` 则直接 `DONE`）；
3. `human_review_interrupt`（纯节点）：存在 `pending_slots` 时调用 `interrupt()`，进入 `WAITING_INPUT`，签发一次性 `pause_id`（`remaining_ms <= 120_000`）；
4. `apply_resolution`：仅允许 `reselect`（零复读，`CANCELLED`）、`cancel`（零复读，`CANCELLED`）、`keep_pending`（锁外来源复读，`DONE` 并回传原 `pending_slots`，严禁升格为 `determinable`）。**`POST /resume` 响应封闭 5 键**：`{ "task_id", "generation", "state", "action", "pending_slots" }`（与 `AuditResumedResult` / `LineageResumedResult` 同构）。

## 6. 错误码映射（封闭错误壳，空 `details: {}`，`Cache-Control: no-store`）

| HTTP | 错误码 | 精确触发场景 |
|---|---|---|
| `401` | `UNAUTHORIZED` | 缺失或错误 `X-MC-Token` |
| `404` | `NOT_FOUND` | 构建未开启、`validation` 未启用（先于 `parse_create_payload` 拦截）、任务不存在、跨会话或释放后旧票 |
| `409` | `AGENT_STALE` | `candidates`/`resume` 复读漂移、标题/时间变化、摘要不符或 `tracker.is_invalidated` |
| `409` | `AGENT_CONFLICT` | 同快照错代次、同键异参、跨类型同键、并发重复恢复、跨任务发 `pause_id` |
| `410` | `AGENT_EXPIRED` | `pause_id` 或任务超过时限 |
| `413` | `AGENT_TOO_LARGE` | 请求体 `>65,536 B`，读前 `>400` 切片或 `>6,000` 句，读后 `>240,000` 转写 UTF-16 或 `>600,000` 总 UTF-16 |
| `422` | `VALIDATION_ERROR` | 创建期资格不符、未知键/代码/路径/命令哨兵、非法 `gap_codes`、矛盾载荷（`determinable=true` 且缺要素/有缺口）、空 `items`、`>64` 槽、越界引用或非法 `action` |
| `429` | `AGENT_CAPACITY` | 共用 Runner 全局/会话配额已满 |
| `500` | `INTERNAL_ERROR` | 内部未预期异常 |
| `503` | `AGENT_UNAVAILABLE` | 已启用但图工厂/依赖缺失、探测失败或清退故障停用 |
