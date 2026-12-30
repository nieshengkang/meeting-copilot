# CCR-040 附件　Wave32 只读 MCP 协作与 Codex 交接 HTTP 与一次性许可契约（`w32.1`）

**T40-1 / T40-2 推荐方案 · v0.2 整改版（纯文档草案） · NOT_EXECUTED**

本附件在 [07-Wave28 合同](../../../docs/04-api/07-Wave28-Prepare-Contract-v0.1.md)、[08-Wave29 合同](../../../docs/04-api/08-Wave29-Audit-Counterexample-Contract-v0.1.md)、[09-Wave30 合同](../../../docs/04-api/09-Wave30-Lineage-Coach-Contract-v0.1.md)、[10-Wave31 合同](../../../docs/04-api/10-Wave31-Validation-Impact-Contract-v0.1.md) 及 Wave 29.5 共用单锁 Runner（`develop@3ffdbc3`）之上扩展 `kind="handoff"` 交接确认与一次性短时复制许可能力，**严格复用既有 7 个 `/api/v1/agent/*` 端点、鉴权头（`X-MC-Token`、`X-MC-Agent-Session`、`X-MC-Agent-Generation`）、`30s` 操作时限、`120s` 等待时限、`InMemorySaver`、`16` 次转移上限、`65,536 B` 请求体上限、C4 静默清退与无正文日志约束（零新增 HTTP 路由）**。

**核心边界澄清**：
1. **HTTP 单次闸门 vs 进程内许可账本**：既有 7 路由中，[`POST /resume`](#5-handoff-图节点与-handoffreceiptstore-一次性短时许可tasks-handoffpy--receiptspy)（消费一次性 `pause_id` 并转入 `DONE`）为 HTTP 层唯一一次性确认闸门；[`HandoffReceiptStore`](#5-handoff-图节点与-handoffreceiptstore-一次性短时许可tasks-handoffpy--receiptspy) 为进程内一次性短时复制许可账本（`TTL=10s`，对齐 `CCR-034/PROTOCOL.md:35,54` 且 `< TERMINAL_TTL_MS 30s`），由后端签发/吊销并在单测及本地核销验证中执行 `consume_permit` 消费与重启/失效校验。
2. **零正文铁律**：交接草稿全文、剪贴板文字、代码片段、文件名、本地绝对路径与桌面私有状态严禁进入 Python 服务端、图检查点、日志、MCP 或模型链路；服务端仅校验不透明出处引用与 `preview_digest`（64-hex）。

## 1. 能力探测、编译门禁链与向后兼容矩阵（`GET /api/v1/agent/capabilities`）

- **编译门禁链（`fail-closed`）**：
  - 后端冻结编译位：`MC_W32_HANDOFF_BUILD`（workpath 生成隔离 PYZ `_w32_build_flags.py`，读取函数 `is_w32_handoff_build()`，默认 `False`），**强制要求** `MC_W28` + `MC_W29_AUDIT_BUILD=true` + `MC_W30_LINEAGE_BUILD=true` + `MC_W31_VALIDATION_BUILD=true` 全部开启，与 J4 `candidate`/`official` 严格互斥（组合配置在 `backend/app/main.py` 直接抛 `ConfigError`）。
  - **`backend/meeting_copilot_backend.spec` 对称修改（5 处）**：
    1. `_W28_EXCLUDED_PACKAGES`（基线 `spec:29-56`）追加 `app.agent.receipts`、`app.agent.tasks.handoff`、`_w32_build_flags`；
    2. `_write_isolated_build_flags(..., w32_handoff_enabled: bool = False)`（基线 `spec:126-161`，保留默认 `False`）仅在 `enabled && w29_audit_enabled && w30_lineage_enabled && w31_validation_enabled && w32_handoff_enabled` 全真时生成 `_w32_build_flags.py`；
    3. `MC_W32_HANDOFF_BUILD=true`（基线 `spec:330-338`）若缺 `MC_W29_AUDIT_BUILD=true`、`MC_W30_LINEAGE_BUILD=true` 或 `MC_W31_VALIDATION_BUILD=true` 直接 `raise SystemExit(...)`；
    4. `_candidate_filter`（基线 `spec:340-373`）**必须沿用 `spec:341` 的 `globals().get(...)` 安全读取模式**（`w32_opt = bool(globals().get("w32_handoff_opt_in", False))`），显式拦截 `app.agent.receipts` 与 `app.agent.tasks.handoff`，绝不可直接 bare-read 未注入变量导致 `test_m30_be_001.py` / `test_m31_be_001.py` 的 AST 沙箱测试抛 `NameError`；
    5. `hiddenimports` / `else: excludes += [...]`（基线 `spec:390-410`）对称管理上述三模块，确保 `ordinary`、`w28`、`w29`、`w30`、`w31` 冻结包绝不泄漏 Wave 32 模块。
  - **前端编译位布尔推导（由 Batch III `M32-FE-002` 写入 `frontend/vite.config.ts`，对齐基线 `vite.config.ts:5-64`）**：
    - `isJ4Mode = mode === 'j4' || process.env.J4_BUILD_ENABLED === 'true'`
    - `handoffRequested = mode === 'w32' || mode === 'w32-files' || process.env.W32_HANDOFF_BUILD === 'true'`（与 `isJ4Mode` 同时为真直接 `throw new Error('W32_HANDOFF_BUILD is mutually exclusive with J4 build')`）
    - `isLockedMode = mode === 'production' || isJ4Mode`
    - `relayRequested`（基线 `vite.config.ts:6-9`）同步涵盖 `mode === 'w32' || mode === 'w32-files'`，保持 `W28_WATCH_RELAY_BUILD` 组合行为一致；
    - `w30LineageBuild` 与 `w31ValidationBuild` 同步涵盖 `mode === 'w32' || mode === 'w32-files'`（级联开启 `w28AgentBuild`、`w29AuditBuild`、`w30LineageBuild`、`w31ValidationBuild`）；
    - `w31LocalFilesBuild = !isLockedMode && w31ValidationBuild && (mode === 'w31-files' || mode === 'w32-files' || process.env.W31_LOCAL_FILES_BUILD === 'true')`（`--mode w32` 默认不强开 `W31_LOCAL_FILES_BUILD`；`--mode w32-files` 供全功能回归使用）；
    - `w32HandoffBuild = !isLockedMode && (mode === 'w32' || mode === 'w32-files' || (w31ValidationBuild && process.env.W32_HANDOFF_BUILD === 'true'))`（`production`/`j4` 强锁 `false`），注入 `define.__W32_HANDOFF_BUILD__`。
- **服务端能力矩阵**：
  - 普通包（`W28=false`）：HTTP `404`。
  - W28 / W28+W29 / W28+W29+W30 / W28..W31：分别维持 `w28.1`（4 字段）/ `w29.1`（7 字段）/ `w30.1`（11 字段）/ `w31.1`（14 字段），请求 `kind="handoff"` 在 `parse_create_payload` **之前**拦截返 `404 NOT_FOUND`。
  - W28..W32 隔离候选（返回 **17 字段**，不含桌面剪贴板权限或外部 MCP 进程字段）：

```json
{
  "version": "w32.1",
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
  "validation_max_cases": 64,
  "handoff": true,
  "handoff_max_items": 64,
  "handoff_permit_ttl_sec": 10
}
```

- **客户端向后兼容表与精确耦合改造点（全 15 个限域修改文件逐一对应）**：
  - `prepare`：`w28.1 | w29.1 | w30.1 | w31.1 | w32.1`；
  - `audit`：`__W29_AUDIT_BUILD__ === true` 且 `w29.1 | w30.1 | w31.1 | w32.1`；
  - `lineage` / `coach`：`__W30_LINEAGE_BUILD__ === true` 且 `w30.1 | w31.1 | w32.1`；
  - `checks` / `impact`：`__W31_VALIDATION_BUILD__ === true` 且 `w31.1 | w32.1`；
  - `handoff`：`__W32_HANDOFF_BUILD__ === true` 且 `version === "w32.1" && handoff === true && handoff_max_items === 64 && handoff_permit_ttl_sec === 10`。

| 文件（唯一写手） | 必须改造的具体函数 / 符号（基于 `3ffdbc3` 真实行号） | 约束 |
|---|---|---|
| `backend/app/main.py`（`M32-BE-001`） | `create_app`（始于 `159`，参数 `169-172` 新增 `w32_handoff_enabled: bool \| None = None`）；校验链（`~248`）强制 `w28 && w29 && w30 && w31` 并与 `candidate \| official` 互斥抛 `ConfigError`；`on_delete`（`275-280`）同时通知 `_dependency_tracker` 与 `handoff_receipt_store.revoke_meeting(mid)`；`397-439` 装配 `ReadOnlyHandoffScopeAdapter`、`create_handoff_graph`、`probe_handoff_runtime` 与进程内唯一 `HandoffReceiptStore` 传入 `assemble_agent_registry` | 不改监听、鉴权、音频或数据库路径 |
| `backend/app/agent/__init__.py`（`M32-BE-001`） | 新增 `W32_HANDOFF_BUILD_DEFAULT = False` 与 `is_w32_handoff_build()`（依赖 `is_w31_validation_build()` + `_read_compiled_flag("_w32_build_flags", "W32_HANDOFF_BUILD", ...)`） | 模块顶层零 `langgraph` 导入 |
| `backend/app/agent/registry.py`（`M32-BE-001`） | 新增 `HANDOFF_MAX_ITEMS = 64`、`HANDOFF_PERMIT_TTL_SEC = 10`、`W32_CAPABILITIES_PAYLOAD`（17 字段）、`SUPPORTED_KINDS_W32`、`is_w32_handoff_build()`；扩展 `AssembledAgentRegistry`（含 `handoff_enabled`、`handoff_receipt_store`、`is_runtime_available`（`176-185`：当 `kind == "handoff"` 时须校验 `handoff_graph_factory`、`handoff_scope_verifier`、`handoff_candidate_verifier` 与 `handoff_receipt_store` 全部非 `None`，否则返 `False` -> `503`）、`capabilities_payload`、`build_runner_kwargs`）、`assemble_agent_registry`、`get_registered_entry`、`get_capabilities_payload` | `w28.1`..`w31.1` 行为零变化 |
| `backend/app/agent/runner.py`（`M32-BE-001`） | `_GraphT`（`183-189`）扩 `HandoffGraphHandle`；`_DEPENDENCY_TRACKED_KINDS`（`200`）扩至 `frozenset({"lineage", "validation", "handoff"})`（自动覆盖 `830,930,1012,1015,1117,1175,1271,1281,1359,1452,1571`）；`_TaskRecord`（`203-236`）扩 `scope` / `graph` / **`preview_digest: str \| None = None`**；`__init__`（`268-341`）新增 `handoff_*` 与 `handoff_receipt_store`，并更新 `316` 行为 `if (self._lineage_enabled or self._validation_enabled or self._handoff_enabled) and dependency_tracker is None:`；`submit_handoff_candidates` / `_execute_submit` 写入并校验 `rec.preview_digest`；`_execute_resume`（`1230-1473`）校验 `preview_digest` 并关闭态安全签发许可；`_purge_single_record_locked`（`481-492`，仅对**非 `DONE`** 记录调用 `revoke_task`）、`_transition_terminal_locked`（`515-539`，对非 `DONE` 终态调用 `revoke_task`）、`cancel_task`（`1677-1712`，即使 `rec.state is TaskState.DONE` 亦显式吊销未消费许可）、`release_task`（`1714-1743`，即使 `rec.state is TaskState.DONE` 亦显式吊销未消费许可）与 `shutdown`（`1745-1765`，调用 `handoff_receipt_store.close()` 阻塞 `build_done_result` 后置写入）；函数内懒导入 `app.agent.tasks.handoff` | 严禁新建第二套运行器或第二份配额表 |
| `backend/app/agent/scope.py`（`M32-BE-001`） | 新增 `HANDOFF_CANONICAL_VERSION = "w32.1"`、`HANDOFF_ALLOWED_DRAFT_VERSIONS = frozenset({"v3", "v4"})`、`HandoffScopeSpec`、`ReadOnlyHandoffScopeAdapter` 与 `canonical_handoff_digest`（含 `draft_version` 及 7 元完整 `meeting_proj`） | 仅以只读适配核验存在与摘要，零写库 |
| `backend/app/agent/state.py`（`M32-BE-001`） | 新增 `HANDOFF_MAX_ITEMS = 64`、`HANDOFF_PERMIT_TTL_SEC = 10`、`HANDOFF_ACTIONS = frozenset({"issue_copy_permit", "reselect", "cancel"})`、`CopyPermitSpec` 与 `HandoffResumedResult` | 保持 `TERMINAL_TTL_MS = 30_000`（`16`）不变 |
| `backend/app/agent/guards.py`（`M32-BE-001`） | 新增 `FORBIDDEN_HANDOFF_KEYS` 及紧缩版词边界私钥模式 `(?<![A-Za-z0-9_])sk-(?:proj-)?[A-Za-z0-9_-]{16,}`，仅挂 `kind === "handoff"` 解析入口 | 禁止改全局 `read_strict_json` 与 `_ID_RE` 正例 |
| `backend/app/api/agent_schemas.py`（`M32-BE-001`） | 扩展 `parse_create_payload`（`kind="handoff"` 与 `draft_version ∈ {"v3","v4"}`）、`parse_candidates_payload`（`preview_digest` 64-hex、`items` `1..64`、`gap_codes`、`verified=true` 反信任）与 `parse_resume_payload`（严格 5 键，含 `action` 与 `preview_digest`） | 非 `handoff` 种类拒收 `preview_digest` |
| `backend/app/api/routes_agent.py`（`M32-BE-001`） | `AgentRoutesMiddleware.__init__`（`129-161`）同步扩展 `registry is not None` 与 `else:` 级联分支（`150-161`）新增 `handoff_enabled`；`_capabilities_or_raise`（`163-177`）透传 `handoff_enabled`；`_ensure_kind_available_or_raise`（`179-192`）补 `kind == "handoff"`；`POST /tasks`（`238-289`，在 `parse_create_payload` **前**拦未启用 `handoff` 返 `404`）；`POST /candidates`（`291-338`）与 `POST /resume`（`340-393`）补 `self._handoff_enabled and task_kind == "handoff"` 分支 | 不改既有 7 路由、鉴权与错误壳 |
| `backend/meeting_copilot_backend.spec`（`M32-BE-001`） | 完成上文 §1 所列 5 处 `MC_W32_HANDOFF_BUILD` / `_w32_build_flags` / `_candidate_filter`（`globals().get("w32_handoff_opt_in", False)`）对称改造 | 默认/旧包构建测试零回归 |
| `frontend/vite.config.ts`（`M32-FE-002`） | lines `5-64` 按上文布尔推导注入 `define.__W32_HANDOFF_BUILD__`（默认 `false`、`production`/`j4` 强锁 `false`、`w32` 级联开启 `w31..w28`） | `vite:5-64` 既有行为无变化 |
| `frontend/src/agent/api.ts`（`M32-FE-002`） | `AgentTaskKind`（`29`）扩 `'handoff'`；`AgentCapabilities`/`AuditCapabilities`/`LineageCapabilities`/`ValidationCapabilities` `version` 扩 `'w32.1'`；**`validateCapabilities`（`417-553`，`hasExactKeys` 放行 `'w32.1'` 17 字段并校验 `handoff_max_items=64`/`handoff_permit_ttl_sec=10`）**；`isAuditCapabilities`/`isLineageCapabilities`/`isValidationCapabilities`（`555-587`）向后兼容 `'w32.1'`；**`validateSubmitted`（`716-730`）** 保持边界核对；新增 `HandoffCapabilities`、`isHandoffCapabilities`、`HandoffCreateRequest`、`HandoffCandidatesRequest`、`HandoffResumeRequest`、`HandoffResumedResponse`、`validateHandoffResumed`；`extractValidatedCandidateSlots`（`896-933`）与 `validateStatus`（`958-1006`）补 `'handoff'`（上限 `64`） | 不放宽上游 `6`/`120`/`64` 限制 |
| `frontend/src/agent/registry.ts`（`M32-FE-002`） | 声明 `__W32_HANDOFF_BUILD__`；新增 `isW32HandoffBuildEnabled`（首行 `if (memoryBuild) return false;`）、`probeHandoffCapabilities`、`CLIENT_AGENT_TASK_DESCRIPTORS.handoff`；`ClientAgentTaskDescriptor.requiredVersion`（`225`）扩 `'w32.1'`；`isClientTaskAvailable`（`257-305`，扩展 `options.handoffBuildEnabled?: boolean`、`prepare` 扩 `'w32.1'` 并显式分派 `handoff`）；`AgentWorkspaceViewId`（`307`）与 `getRegisteredAgentViews`（`309-338`，扩展 `options.handoffBuildEnabled?: boolean` 并补 `'handoff'`）；保持 `isW31LocalFilesBuildEnabled`（`75-95`）不变 | 默认构建与 J4 构建零探测 |
| `frontend/src/services/apiClient.ts`（`M32-FE-002`） | `createAgentTask`（`1446`）扩 `HandoffCreateRequest`；`submitAgentCandidates`（`1467-1513`）当 `bound.kind === 'handoff'` 时校验 `preview_digest` 为 64-hex 并透传、当非 `'handoff'` 时拒绝携 `preview_digest`；复用 `getAgentTaskStatus`（`1515-1573`）在 `1562-1564` 写入 `bound.pauseId`；新增 `resumeHandoffTask`（校验 `bound.kind === 'handoff'`、请求 `action ∈ {'issue_copy_permit','reselect','cancel'}` 及回包 `copy_permit.preview_digest === payload.preview_digest` 且 `expires_in_sec === 10`） | 保持既有调用方完全兼容 |
| `frontend/src/agent/Workspace.tsx`（`M32-FE-002`） | `AgentPrepareWorkspaceProps`（`71-86`）新增 `handoffBuildEnabled?: boolean` 与 `w32Props?: AgentWorkspaceW32Props`（含可选 `mcpGuide?: ReactNode`）；`VIEW_TAB_LABELS`（`123`）补 `handoff: 'Codex 交接'`；在 Batch II `M32-INT-001` 就绪并通过 Stage 3 门禁时由 `Workspace.tsx` 传入 `<McpGuide />` 至 `<HandoffPreview mcpGuide={...} />`（若 `M32-INT-001` 按 `P1` 暂缓，则不硬导入 `./McpGuide` 仅保留可选 `w32Props?.mcpGuide` 插槽）；关闭工作区或 `Escape` 时失效交接许可 | 不改默认构建与 J4 路径 |

## 2. 创建交接确认任务（`POST /api/v1/agent/tasks`，`kind="handoff"`）

当 `kind === "handoff"` 时封闭请求体（拒绝未知键、重复键、孤立代理码元及 `guards.py` 命中项）：

```json
{
  "request_id": "<32-hex>",
  "kind": "handoff",
  "generation": 1,
  "scope": {
    "kb_id": "<enabled_non_mock_kb_id>",
    "old_doc": { "doc_id": "<old_doc_id>", "version": "v1" },
    "meeting": { "meeting_id": "<ended_live_meeting_id>", "offset": 0 },
    "new_doc": { "doc_id": "<new_doc_id>", "version": "v4" },
    "draft_version": "v4"
  },
  "snapshot": "<64-hex-sha256>"
}
```

### 校验规则与 `w32.1` 规范摘要

1. **选区资格与版本校验（创建期返 `422`）**：复用三角色资格约束（同一启用非模拟知识库、`old_doc.doc_id !== new_doc.doc_id`、两份文档启用就绪非模拟、主会已结束 `live` 非模拟且 `utterance_count >= 1`、`offset` 为 `50` 的非负整数倍且 `<= 2_147_483_600`），并额外要求 **`draft_version ∈ {"v3", "v4"}`**。创建期任一不满足在 `ReadOnlyHandoffScopeAdapter` 独立返 **`422 VALIDATION_ERROR`**。
2. **读前/读后预算**：复用 `old_chunk_count + new_chunk_count <= 400`、`utterance_count <= 6,000`、总转写 UTF-16 `<= 240,000`、三方材料总 UTF-16 `<= 600,000`，超限返 **`413 AGENT_TOO_LARGE`**。
3. **`w32.1` 规范摘要**：`["w32.1", kb_id, old_doc_proj, meeting_proj, new_doc_proj, draft_version]`（其中 `meeting_proj` 复用 `w31.1` 7 元完整元数据 `[meeting_id, offset, title, started_at, ended_at, row_count, rows]`，读前读后核验 `meta_before == meta_after`）。两端摘要不符或复读漂移返 **`409 AGENT_STALE`**。
4. **依赖失效与许可吊销联动**：创建成功调用 `SelectionDependencyTracker.register(session_id, task_id, frozenset({scope.meeting.meeting_id}))`；任意终态立即 `_unregister_dependency(rec.task_id)`；**由于 `_unregister_dependency` 在 `DONE` 时即注销tracker 索引，`HandoffReceiptStore` 独立维护 `meeting_id -> task_id/receipt_id` 反向索引，联动 `main.py:275-280` `on_delete(mid)`，保证 `DONE` 后 `10s` 内删会仍能即时吊销许可**。

## 3. 零正文 / 零代码 / 零路径守卫（`backend/app/agent/guards.py`）

在 `routes_agent.py` 未启用 `404` 拦截**之后**，仅在 `kind === "handoff"` 与 `kind === "validation"` 分支执行（严禁挂到全局 `read_strict_json`）。Wave 32 在现有 `FORBIDDEN_VALIDATION_KEYS`（`16` 键）之上，在独立的 `FORBIDDEN_HANDOFF_KEYS` 中追加交接正文与外部传输禁收键：**`handoff_text`、`draft_text`、`preview_text`、`text`、`body`、`content`、`markdown`、`prompt`、`clipboard`、`codex_target`、`mcp_payload`、`user_name`、`email`、`phone`**（大小写不敏感）。所有字符串值继续套用 `_SENTINEL_PATTERNS`（盘符、`\\`/`\\.\`/`\\?\`、`file://`、POSIX 路径前缀、```` ``` ````、命令哨兵）并新增私钥/凭据前缀拦截（`-----BEGIN`、**`(?<![A-Za-z0-9_])sk-(?:proj-)?[A-Za-z0-9_-]{16,}`**、`Bearer\s+[A-Za-z0-9._-]{8,}`，避免误杀合法含下划线 `_ID_RE` ID 如 `doc_sk-20261230_v4_chunk01`）。命中一律返 **`422 VALIDATION_ERROR`（空 `details: {}`、零输入回显）**。

## 4. 提交不透明交接结构与预览摘要（`POST /api/v1/agent/tasks/{task_id}/candidates`）

封闭请求体（上限 `65,536 B`，绝不含交接正文、用户补充文字或出处原文）：

```json
{
  "generation": 1,
  "snapshot": "<64-hex-sha256>",
  "preview_digest": "<64-hex-sha256>",
  "items": [
    {
      "slot": 1,
      "section": "rule",
      "verified": true,
      "user_edited": false,
      "old_refs": [{ "doc_id": "<old_doc_id>", "chunk_id": "<old_chunk_id>" }],
      "meeting_refs": [{ "row": 0, "utterance_id": "<utt_id>" }],
      "new_refs": [{ "doc_id": "<new_doc_id>", "chunk_id": "<new_chunk_id>" }],
      "gap_codes": []
    }
  ]
}
```

- **结构边界**：`preview_digest` 为桌面端先校验无控制符/孤立代理码元且长度 `<= 16,384`、再对归一化逐字预览文本（`\r\n`/`\r` → `\n`，保留全部空行）计算的 64 位小写 SHA-256；`items` 长度 `1..64`，`slot` 从 `1` 严格递增；`section` 封闭枚举 `goal | rule | acceptance | pending`；`verified` 与 `user_edited` 为布尔；每项至少含一类非空出处引用（每类 `<= 32`、数组内禁重复、真实归属 `scope`）**或**当 `section === "pending"` 且 `verified === false` 时允许仅携合法 `gap_codes`（上限 `8`、禁重复、匹配 `^[a-z][a-z0-9_]{1,63}$`）；
- **服务端反信任**：若 `verified === true` 且满足 `section === "pending"` 或 `len(gap_codes) > 0` 或三类引用全空，直接返 **`422 VALIDATION_ERROR`**；`_execute_submit` 将 `preview_digest` 存入 `_TaskRecord.preview_digest`（不进图检查点）。
- **强制人审停顿铁律**：**`kind="handoff"` 在 `submit_handoff_candidates` 中固定传 `allow_direct_done=False`**，无论 `verified` 全真与否，**图绝不自行放行**，必须进入 `WAITING_INPUT` 并签发一次性 `pause_id`（`remaining_ms <= 120_000`），前端紧接调用 `GET /tasks/{id}` 取回并缓存 `pause_id`。

## 5. `handoff` 图节点与 `HandoffReceiptStore` 一次性短时许可（`tasks/handoff.py` & `receipts.py`）

- **`handoff` 4 节点图（`InMemorySaver`，累计转移上限 `16`，检查点零正文/零摘要/零许可 ID）**：
  1. `validate_handoff_items`：复核槽位连续性、反信任结构规则与 `preview_digest` 绑定标志；
  2. `await_human_confirmation`：始终标记需人审等待（传出原 `slots`）；
  3. `human_confirm_interrupt`：调用 `interrupt()` 进入 `WAITING_INPUT`；
  4. `apply_handoff_resolution`：仅允许 `reselect` / `cancel`（零复读，`CANCELLED`）或 `issue_copy_permit`（锁外复读全部三角色来源与 `snapshot` 后才返回 `DONE`；若确认期 `preview_digest` 与提交期 `_TaskRecord.preview_digest` 不匹配直接返 `409 AGENT_CONFLICT` 而不签发许可；若期间 `HandoffReceiptStore` 已 `close()` 则拒绝签发返 `503 AGENT_UNAVAILABLE`）。
- **`POST /resume` 封闭载荷与响应（HTTP 唯一一次性确认闸门）**：
  - 请求体：`{ "generation", "snapshot", "pause_id", "action": "issue_copy_permit" | "reselect" | "cancel", "preview_digest": "<64-hex>" }`（严格 5 键）。
  - `action === "issue_copy_permit"` 成功响应（**6 键**）：
    ```json
    {
      "task_id": "<32-hex>",
      "generation": 1,
      "state": "DONE",
      "action": "issue_copy_permit",
      "pending_slots": [],
      "copy_permit": {
        "receipt_id": "<32-hex>",
        "expires_in_sec": 10,
        "preview_digest": "<64-hex>"
      }
    }
    ```
  - `action === "reselect" | "cancel"` 响应（**5 键，无 `copy_permit`**）：`{ "task_id", "generation", "state": "CANCELLED", "action", "pending_slots": [] }`，同时吊销关联未消费许可。
- **`HandoffReceiptStore`（`backend/app/agent/receipts.py`，纯进程内存，零 SQLite / 零文件持久化）**：
  - 使用单调时钟（`clock: Callable[[], float] = time.monotonic`），默认 **`ttl_sec = 10`**（`< TERMINAL_TTL_MS 30_000`，消除 `runner.py:563` 清理误杀且对齐 `CCR-034/PROTOCOL.md:35,54`）、`max_entries = 128`；
  - `issue_permit(session_id, task_id, generation, meeting_id, preview_digest)`：若 `_closed` 为真直接拒签；签发前自动清除同一 `(session_id, task_id)` 及同会话更旧代次的未消费记录并写入 `meeting_id -> task_id` 独立索引，确保**同一时刻同一会话至多 1 张有效许可**；
  - `consume_permit(receipt_id, session_id, task_id, generation, preview_digest)`：严格校验进程内存在、未关闭、归属同一 `(session_id, task_id, generation)`、未过期（`now < expires_at`）、`preview_digest` 逐字节相等且未消费；通过即原子置 `consumed=True` 并返回成功，否则拒绝（单次消费/失效/过期/重启后再次调用必拒）；
  - `revoke_task(task_id)` / `revoke_meeting(meeting_id)` / `revoke_session(session_id)` / `close()` / `clear()`：在 `cancel_task`（含 `DONE` 态）、`release_task`（含 `DONE` 态）、非 `DONE` 终态/清理、`on_delete(mid)` 删会及 `runner.shutdown()`（调用 `close()` 清空并封锁写入）即时执行；进程重启后内存全空，历史 `receipt_id` 100% 失效。

## 6. 错误码映射（封闭错误壳，空 `details: {}`，`Cache-Control: no-store`）

| HTTP | 错误码 | 精确触发场景 |
|---|---|---|
| `401` | `UNAUTHORIZED` | 缺失或错误 `X-MC-Token` |
| `404` | `NOT_FOUND` | 构建未开启、`handoff` 未启用（先于 `parse_create_payload` 拦截）、任务不存在、跨会话或释放后旧票 |
| `409` | `AGENT_STALE` | `candidates`/`resume` 复读漂移、`draft_version`/标题/时间变化、摘要不符或 `tracker.is_invalidated` |
| `409` | `AGENT_CONFLICT` | 同快照错代次、同键异参、跨类型同键、重复恢复确认（含对 `DONE` 重放旧 `pause_id`）、`resume` 的 `preview_digest` 与提交期不符、跨任务发 `pause_id` |
| `410` | `AGENT_EXPIRED` | `pause_id` 或任务超过时限 |
| `413` | `AGENT_TOO_LARGE` | 请求体 `>65,536 B`，读前 `>400` 切片或 `>6,000` 句，读后 `>240,000` 转写 UTF-16 或 `>600,000` 总 UTF-16 |
| `422` | `VALIDATION_ERROR` | 创建期资格或 `draft_version` 不符、未知键/交接正文键/路径/代码/命令/密钥哨兵、非法 `gap_codes`、矛盾载荷（`verified=true` 且缺引用或属 `pending`）、空 `items`、`>64` 槽、非法 `action` |
| `429` | `AGENT_CAPACITY` | 共用 Runner 全局/会话配额已满 |
| `500` | `INTERNAL_ERROR` | 内部未预期异常 |
| `503` | `AGENT_UNAVAILABLE` | 已启用但图工厂/`handoff_receipt_store`/依赖缺失、探测失败、store 已关闭或清退故障停用 |
