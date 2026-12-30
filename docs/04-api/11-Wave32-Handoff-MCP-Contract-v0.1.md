# 11 · Wave 32 只读 MCP 协作与 Codex 交接合同（v0.1）

- **状态**：已获 `OD-067` Stage 2 授权（`G1` + `G2` 固化，默认编译开关 `MC_W32_HANDOFF_BUILD` / `__W32_HANDOFF_BUILD__` 全部关闭 `fail-closed`；**无 `G3` / 无 `DESK-W32`**）
- **上游来源与 UTF-8 LF SHA-256 指纹**：
  - `planning/ccr/CCR-040/HANDOFF_HTTP.md`：`096a2cd5daa077a89ba2e9882aa2404d8521838a85dc215ef51d2f37288f36e5`
  - `planning/ccr/CCR-040/HANDOFF_DRAFT_AND_MCP.md`：`beb80e487fed468e8b2cf0195ba507848e7f00de64b0373343fa06f91ac447e1`
- **增量关系**：在 [07 · Wave 28 合同](./07-Wave28-Prepare-Contract-v0.1.md)、[08 · Wave 29 合同](./08-Wave29-Audit-Counterexample-Contract-v0.1.md)、[09 · Wave 30 合同](./09-Wave30-Lineage-Coach-Contract-v0.1.md) 与 [10 · Wave 31 合同](./10-Wave31-Validation-Impact-Contract-v0.1.md) 之上向后兼容扩展 `kind="handoff"`，复用 Wave 29.5 共用单锁 `AgentTaskRunner`、`SelectionDependencyTracker` 与既有 7 个 `/api/v1/agent/*` 端点；**零新增 HTTP 路由/端口/WS 事件、零 Electron IPC、零 SQLite Schema 迁移（维持 `v8`）、零新增模型调用、零持久化草稿/许可、零 MCP 工具扩权、零 J4 读写、零交接正文/代码/路径进后端**。

## 1. 能力探测与独立编译门禁（`GET /api/v1/agent/capabilities`）

- **编译门禁链（`fail-closed`）**：
  - 后端：`MC_W32_HANDOFF_BUILD`（隔离 PYZ `_w32_build_flags`，默认 `False`），强制依赖 `MC_W28` + `MC_W29_AUDIT_BUILD=true` + `MC_W30_LINEAGE_BUILD=true` + `MC_W31_VALIDATION_BUILD=true`，与 J4 严格互斥（抛 `ConfigError`/`SystemExit`）；`meeting_copilot_backend.spec` 5 处对称排除 `app.agent.receipts`、`app.agent.tasks.handoff`、`_w32_build_flags`（`_candidate_filter` 必用 `globals().get("w32_handoff_opt_in", False)`）。
  - 前端：`__W32_HANDOFF_BUILD__` 在 `production`/`j4` 强锁 `false`，`--mode w32`/`w32-files` 级联开启 `w28..w31`，与 `J4_BUILD_ENABLED` 互斥抛错，显式保留 `relayRequested`；`--mode w32` 默认不强开 `W31_LOCAL_FILES_BUILD`。
- **能力矩阵**：普通包 `404`；W28..W31 维持 `w28.1`..`w31.1` 且请求 `kind="handoff"` 在 `parse_create_payload` 前拦截返 `404 NOT_FOUND`；W28..W32 隔离候选返回 **17 字段**（新增 `handoff: true`、`handoff_max_items: 64`、`handoff_permit_ttl_sec: 10`，**不含**剪贴板或 MCP 标识）。
- **向后兼容**：`prepare`（`w28.1..w32.1`）、`audit`（`w29.1..w32.1`）、`lineage`/`coach`（`w30.1..w32.1`）、`checks`/`impact`（`w31.1..w32.1`）、`handoff`（`__W32_HANDOFF_BUILD__ === true && version === "w32.1" && handoff === true && handoff_max_items === 64 && handoff_permit_ttl_sec === 10`）。

## 2. 创建任务与零正文守卫（`POST /api/v1/agent/tasks` & `guards.py`）

- 封闭请求体：`request_id`（32-hex）、`kind: "handoff"`、`generation`（正整数）、`scope: { kb_id, old_doc, meeting, new_doc, draft_version }`、`snapshot`（64-hex）。
- 资格、预算与规范摘要：复用三角色资格并额外强制 `draft_version ∈ {"v3", "v4"}`（创建期不符返 `422 VALIDATION_ERROR`）；读前后预算 `<= 400` 切片 / `<= 6,000` 句 / `<= 240,000` 转写 UTF-16 / `<= 600,000` 总 UTF-16（超限返 `413 AGENT_TOO_LARGE`）；`w32.1` 摘要为 `["w32.1", kb_id, old_doc_proj, meeting_proj, new_doc_proj, draft_version]`（含 7 元 `meeting_proj`，漂移返 `409 AGENT_STALE`）。
- 零正文守卫（仅 `handoff` 分支、在未启用 `404` 拦截之后执行）：在 `FORBIDDEN_VALIDATION_KEYS`（16 键）之上对 `handoff` 追加禁收 `handoff_text`/`draft_text`/`preview_text`/`text`/`body`/`content`/`markdown`/`prompt`/`clipboard`/`codex_target`/`mcp_payload`/`user_name`/`email`/`phone` 与凭据正则（含词边界 `(?<![A-Za-z0-9_])sk-(?:proj-)?[A-Za-z0-9_-]{16,}`），命中返 `422 VALIDATION_ERROR`（空 `details: {}`、零输入回显）。

## 3. 不透明候选提交、人审闸门与 `HandoffReceiptStore`（`TTL=10s`）

- `POST /candidates`：封闭 4 键 `{ generation, snapshot, preview_digest, items }`（64-hex `preview_digest`；`items` `1..64`、`section: goal|rule|acceptance|pending`、`verified`、`user_edited`、`old_refs`/`meeting_refs`/`new_refs`、`gap_codes`）；服务端反信任拦截矛盾载荷（`422`）；**固定 `allow_direct_done=False` 强制停于 `WAITING_INPUT` 并签发一次性 `pause_id`（`<= 120s`）**。
- `handoff` 4 节点图（`InMemorySaver`、`16` 次转移上限、检查点零正文/零摘要/零许可 ID）与 `POST /resume`（HTTP 唯一一次性闸门）：请求严格 5 键 `{ generation, snapshot, pause_id, action, preview_digest }`；`action="issue_copy_permit"` 锁外复读来源并校验 `_TaskRecord.preview_digest == preview_digest`（不符返 `409 AGENT_CONFLICT`）后由内存 `HandoffReceiptStore`（单调时钟 `ttl_sec=10` `< TERMINAL_TTL_MS 30_000`、独立 `meeting_id` 索引、同一会话至多 1 张有效许可、`close()` 防止 `shutdown` 竞态）返回 6 键含 `copy_permit: { receipt_id, expires_in_sec: 10, preview_digest }`；`reselect`/`cancel` 返 5 键 `CANCELLED` 并吊销许可；`cancel_task`/`release_task`（含 `DONE` 态）与 `on_delete(mid)` 均即时吊销未消费许可（purge 仅吊销非 `DONE`）。

## 4. 最小四段交接草稿、逐字预览复制守卫与只读 MCP 边界

- **纯前端草稿与 10 类哨兵**：`handoffDraft.ts` 按 `v3`/`v4` 独立重建固定四段（目标/已明确规则/验收标准/待确认事项），严禁透传含 `「...」`/时间戳的 `compare.ts` 原始摘要进正文；支持来源仅留在 `uiSourcesByItemId`；手改未证标「本人补充（待确认）」；10 类哨兵净化并放行 `task-id`/`v3`/`v4`/`doc_sk-20261230_v4_chunk01` 正例。
- **预览/复制守卫与降级规则**：`copyGuard.ts` 在编码前先行拒 `\x00`、孤立代理 `0xD800..0xDFFF` 与 `> 16,384` 字，保留空行规范化为 LF 计算一致 `preview_digest`；`HandoffPreview.tsx` 仅收可选 `mcpGuide?: ReactNode` 插槽；点击预览执行 `createAgentTask → submitAgentCandidates → getAgentTaskStatus` 握手缓存 `pause_id` 方解锁确认复制；6 类事件（返回编辑/改字/失焦与 `Escape`/切题换版或 `STALE`/`10s` 超时/材料变更或补入哨兵）立即废弃许可；双击互斥最多调用可注入 `ClipboardWriter` `1` 次；失败保持草稿；严禁「已提交/已创建任务/已执行」文案；断外网/无 MCP/无 Codex 不阻塞完整流程，本机 `handoff` 后端不可达时保留本地编辑预览并 **`fail-closed` 禁用确认复制**。
- **MCP 零扩权**：维持 `app.mcp_server` 8 工具（`prompts/*` 返 `-32601` 前缀 `"method not found"`）与 `app.review_mcp --enable-review` 同 8 工具 + 2 提示（不入 `tools/list`、`serverInfo.name="meeting-copilot-review"`、仅认 `MC_DATA_DIR`、`120s` `preview_id`、总 JSON 响应 `<= 4,000` 字）；`McpGuide.tsx` 分开计数并告知外部披露风险且零主动进程控制。
