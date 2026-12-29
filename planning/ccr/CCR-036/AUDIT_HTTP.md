# CCR-036 附件　Wave29 三方核查 HTTP 与 `audit` 图契约（`w29.1`）

**T36-1 / T36-2 / T36-3 推荐方案 · v0.3 送审 · NOT_EXECUTED**

本附件在 [07-Wave28 合同](../../../docs/04-api/07-Wave28-Prepare-Contract-v0.1.md) 之上扩展 `kind="audit"` 三方核查能力，**复用既有 7 个 `/api/v1/agent/*` 端点、鉴权头（`X-MC-Token`、`X-MC-Agent-Session`、`X-MC-Agent-Generation`）、`30s` 操作时限、`120s` 等待时限、`InMemorySaver` 与无正文日志约束**，不新增端口、不新增 WS 事件、不修改 SQLite Schema。

> **授权文件映射（v0.2 对齐）**：本附件涉及的全部共享后端文件（`routes_agent.py`、`agent_schemas.py`、`registry.py`、`__init__.py`、`runner.py`、`scope.py`、`state.py`、`meeting_copilot_backend.spec`）与共享前端文件（`vite.config.ts`、`registry.ts`、`api.ts`、`apiClient.ts`、`Workspace.tsx`）均已在 [CARDS.md](CARDS.md) 与 [FILES.csv](../../progress/2026-12-29/wave29-contract/FILES.csv) 逐项授权并标明单写手串行顺序；不得越界修改未列名文件。

## 1. 能力探测与向后兼容（`GET /api/v1/agent/capabilities`）

- 普通构建（`W28_AGENT_BUILD=false`）：维持 HTTP `404`。
- 仅开启 Wave 28（`W28_AGENT_BUILD=true, W29_AUDIT_BUILD=false`）：维持返回 `w28.1`（`{ "version": "w28.1", "prepare": true, "watch": true, "max_topics": 6 }`），不暴露 `audit`。
- 同时开启 Wave 29 隔离候选（`W28_AGENT_BUILD=true, W29_AUDIT_BUILD=true`）：返回：

```json
{
  "version": "w29.1",
  "prepare": true,
  "watch": true,
  "max_topics": 6,
  "audit": true,
  "audit_max_clauses": 120,
  "audit_max_weak_clues": 3
}
```

前端双门禁必须同时校验编译期布尔常量 `__W29_AUDIT_BUILD__ === true` 与服务端 `capabilities.version === "w29.1" && capabilities.audit === true`；任一不满足均隐藏三方核查入口且零发起 `audit` 请求。与 J4 `memoryBuild` 继续互斥。

## 2. 创建三方核查任务（`POST /api/v1/agent/tasks`）

支持向后兼容 `kind: "prepare"` 与新增 `kind: "audit"`。当 `kind === "audit"` 时请求体：

```json
{
  "request_id": "<32-hex>",
  "kind": "audit",
  "generation": 1,
  "scope": {
    "kb_id": "<enabled-kb-id>",
    "old_doc": { "doc_id": "<doc_v1_id>", "version": "v1" },
    "meeting": { "meeting_id": "<ended_live_id>", "offset": 0 },
    "new_doc": { "doc_id": "<doc_v3_id>", "version": "v3" }
  },
  "snapshot": "<64-hex-sha256>"
}
```

### 强制校验规则（任一失败整体拒绝，零读正文或半份结果）

1. **三角色互斥**：`old_doc.doc_id !== new_doc.doc_id`；两份文档必须属于同一启用知识库 `kb_id`、状态就绪、非模拟；禁止以同一文档覆盖后推断旧稿。
2. **主会限制**：`meeting` 必须严格为 1 场已结束的 `live` 真实会议（`status === "ended"`、`source_mode === "live"`、`is_mock !== true`、`utterance_count >= 1`），`offset` 为 50 的非负整数倍。
3. **统一预算上限**：
   - 转写句数 `<= 6,000`；转写 UTF-16 字符 `<= 240,000`；
   - 两份文档总 chunk 数 `<= 400`；
   - 三份材料总 UTF-16 字符 `<= 600,000`；
   - 任一超限返回 `413 AGENT_TOO_LARGE`，不截断、不降级。
4. **统一规范摘要（`w29.1` SHA-256）**：基于 `["w29.1", kb_id, old_doc_projection, meeting_projection, new_doc_projection]` 确定性 JSON 序列化（UTF-8、键序固定、无额外空白、`ensure_ascii=False`、禁止孤立代理码元）计算 64 位小写十六进制 SHA-256；两端计算必须逐字节相等，否则返回 `409 AGENT_STALE`。

### 三种投影的规范结构（Python / TypeScript 跨端逐字节一致）

| 投影数组 | 字段与类型 | 排序规则 | 空值归一化 |
|---|---|---|---|
| `old_doc_projection` / `new_doc_projection` | `[doc_id, version, chunks]`，其中 `chunks` 为 `[[chunk_id, heading_path, content_sha256], ...]` | 按 `(chunk_id, heading_path)` 字典序升序 | 缺失 `version` 或 `heading_path` 统一为 `""`；严禁传 `null` 或省略字段 |
| `meeting_projection` | `[meeting_id, offset, row_count, rows]`，其中 `rows` 为 `[[row_index, utterance_id, speaker_id, start_ms, end_ms, text_sha256], ...]` | 按 `row_index` 数值升序（`0..row_count-1`） | 缺失 `speaker_id` 统一为 `""`；`start_ms` / `end_ms` 为非负整数；`text_sha256` 为单句原文 UTF-8 小写 64 位 SHA-256（不含原文） |

```json
[
  "w29.1",
  "kb_01",
  ["doc_v1", "v1", [["chk_1", "1/下单", "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef"]]],
  ["mtg_01", 0, 1, [[0, "utt_1", "spk_1", 1498000, 1502000, "abcdef0123456789abcdef0123456789abcdef0123456789abcdef0123456789"]]],
  ["doc_v3", "v3", [["chk_9", "2/超时", "fedcba9876543210fedcba9876543210fedcba9876543210fedcba9876543210"]]]
]
```

> 序列化统一使用 `separators=(",", ":")`（Python）/ `JSON.stringify(value)`（TS，数组顺序天然保序），零正文外泄，零浮点误差。

## 3. 提交六维不透明引用（`POST /api/v1/agent/tasks/{task_id}/candidates`）

严禁提交文档正文、转写原文、文档标题、会议标题或 UI 断言文案。仅接受封闭结构：

```json
{
  "generation": 1,
  "snapshot": "<64-hex-sha256>",
  "items": [
    {
      "slot": 1,
      "verdict": "insufficient",
      "dimensions": ["subject", "condition", "metric", "sequence"],
      "old_refs": [{ "doc_id": "<doc_v1_id>", "chunk_id": "<chunk_id>" }],
      "meeting_refs": [{ "row": 12, "utterance_id": "<utt_id>" }],
      "new_refs": [{ "doc_id": "<doc_v3_id>", "chunk_id": "<chunk_id>" }],
      "weak_clue_count": 1,
      "gap_codes": ["missing_scope_subject", "missing_payment_check_step"]
    }
  ]
}
```

- `verdict` 封闭枚举：`verified | insufficient | conflict`。
- `items` 长度 `<= 120`；每条 `weak_clue_count` 必须满足 `0 <= weak_clue_count <= 3`（超限 `422`）。
- 服务端校验所有 `old_refs.doc_id === scope.old_doc.doc_id`、`new_refs.doc_id === scope.new_doc.doc_id`、`meeting_refs` 属于 `scope.meeting.meeting_id` 且行号/ID 存在；任一跨角色/跨库/越界引用整体拒绝（`422`），不输出半份结果。
- 服务端**不采信**客户端的 `verdict: "verified"` 为业务事实；若某项缺必要维度或存在 `gap_codes`，图强制将其分流至 `insufficient` 或 `conflict`。

## 4. `audit` 图节点与人审分流（`backend/app/agent/audit.py`）

- 节点序列（单任务独立 `InMemorySaver`，累计转移上限 `16` 次）：
  1. `validate_roles`：核验三角色互斥、同库、引用归属与预算；
  2. `classify_findings`：按 `verified` / `insufficient` / `conflict` 确定性分流（若全为 `verified` 且零 `gap_codes` 则直接完成）；
  3. `human_review_interrupt`（纯节点）：存在 `insufficient` 或 `conflict` 时调用 `interrupt()`，进入 `WAITING_INPUT`，签发一次性 `pause_id`（`remaining_ms <= 120_000`）；
  4. `apply_decision`：恢复前服务端重新复读三份材料快照（一致则继续，任一变更立即转 `STALE` 返 `409`）。
- 允许的人审恢复动作（`POST /api/v1/agent/tasks/{task_id}/resume`）：
  - `action: "reselect"` → 终态 `CANCELLED`（释放旧任务，引导前端重选材料）；
  - `action: "keep_pending"` → 终态 `DONE`（回传保留待核的 `pending_slots`，绝不将其升格为已确认事实）；
  - `action: "cancel"` → 终态 `CANCELLED`。
- **禁止**提供「强行确认/忽略冲突」动作，防止将弱证据或冲突结论转成事实。

## 5. 换版原子失效（v3 → v4）

- 前端将 `new_doc` 从 v3 切换为 v4（或同名同 ID 内容变化、快照摘要改变）时：
  1. 立即递增 `generation` 并 `abort` 所有在途请求；
  2. 调用 `cancel` + `release` 清理旧任务；
  3. 同步清空旧三方核查列表、证据弹窗、126 格反例推演结果、假设勾选态与临时提纲草稿；
  4. 以新快照重新建立 `audit` 任务；任何迟到响应因 `generation` 不匹配直接丢弃。

## 6. 错误码映射

沿用 `07-Wave28` 封闭错误壳（固定消息、空 `details`、无原文回显）：
- `401`：缺失/错误 `X-MC-Token`
- `404`：构建未开启、`audit` 未启用、任务不存在或跨会话
- `409`：`AGENT_STALE`（任一材料变更/换版/代次冲突）或 `AGENT_CONFLICT`（同键异参/并发状态冲突）
- `410`：`pause_id` 或任务已过期
- `413`：超 `6,000` 句 / `240,000` 转写字符 / `400` 块 / `600,000` 总字符
- `422`：角色相同、跨库、弱线索 `>3`、越界引用或非法 `action`
- `429`：并发槽位已满
- `503`：图运行时缺失/不可用（不影响旧会议与单基准评审）
