# 09 · Wave 30 跨会决策与业务复习接口与规则合同（v0.1）

- **状态**：已获 `OD-065` Stage 1 & Stage 2 批准（`G2` 固化，默认编译开关关闭 `fail-closed`）
- **上游来源与 UTF-8 LF SHA-256 指纹**：
  - `planning/ccr/CCR-038/LINEAGE_HTTP.md`：`6176fb5763d8b786caa391121fdc5ee4f58bd782dd759f967a4835050c5ecdd2`
  - `planning/ccr/CCR-038/COACH_RULES.md`：`d49ff231617388495e0717e354269454cec64671d5b7d92e3e4ea107cc96ffea`
- **增量关系**：在 [07 · Wave 28 Prepare 合同](./07-Wave28-Prepare-Contract-v0.1.md) 与 [08 · Wave 29 Audit 合同](./08-Wave29-Audit-Counterexample-Contract-v0.1.md) 之上向后兼容扩展 `kind="lineage"`，复用 Wave 29.5 共用单锁 `AgentTaskRunner` 与既有 7 个 `/api/v1/agent/*` 端点；**零新增端口、零新增 WS 事件、零新增 Electron IPC、零 SQLite Schema 迁移（维持 `v8`）、零新增模型调用、零持久化学习画像、零 J4 读写**。

## 1. 能力探测与双门禁（`GET /api/v1/agent/capabilities`）

- 编译门禁链（`fail-closed`）：`MC_W30_LINEAGE_BUILD`（后端隔离 PYZ `_w30_build_flags`）/ `__W30_LINEAGE_BUILD__`（前端 `vite.config.ts`）默认 `false`，强制依赖 W28 与 W29 均开启，与 J4 `memoryBuild` 严格互斥（组合直接抛错）。
- 普通构建（`W28=false`）：HTTP `404`。
- 仅 W28（`W28=true, W29=false, W30=false`）：维持 `w28.1`（原 4 字段），请求 `kind="lineage"` 在 `parse_create_payload` 前拦截返 `404 NOT_FOUND`。
- W28 + W29（`W28=true, W29=true, W30=false`）：维持 `w29.1`（原 7 字段），请求 `kind="lineage"` 在 `parse_create_payload` 前拦截返 `404 NOT_FOUND`。
- W28 + W29 + W30 隔离候选：返回 `{"version":"w30.1","prepare":true,"watch":true,"max_topics":6,"audit":true,"audit_max_clauses":120,"audit_max_weak_clues":3,"lineage":true,"coach":true,"lineage_max_meetings":8,"lineage_max_slots":64}`。
- 客户端兼容：`prepare` 兼容 `w28.1 | w29.1 | w30.1`，`audit` 兼容 `w29.1 | w30.1`，`lineage` 与纯前端 `coach` 均要求 `__W30_LINEAGE_BUILD__ === true` 且 `version === "w30.1"`。

## 2. 创建跨会脉络任务（`POST /api/v1/agent/tasks`，`kind="lineage"`）

- 请求体封闭：`request_id`（32-hex）、`kind: "lineage"`、`generation`（正整数）、`scope: { current: { meeting_id, offset }, prior: [{ meeting_id, offset }, ...], topic: string }`、`snapshot`（64-hex 小写 SHA-256）。
- 选区与资格校验：`1..8` 场（`0 <= len(prior) <= 7`）、ID 互不重复且匹配 `^[A-Za-z0-9_-]{1,128}$`、`offset` 为 `50` 的非负整数倍且 `<= 2_147_483_600`；全部已结束 `live` 非模拟、`utterance_count >= 1`；时间统一按整数毫秒截断比较（Python `((d.days * 86400 + d.seconds) * 1000) + d.microseconds // 1000` / TS `Date.parse(iso)`），要求 `started_at_ms <= ended_at_ms <= server_now_ms` 且每场 `prior.started_at_ms < current.started_at_ms`。创建期资格/时间序不符独立返 **`422 VALIDATION_ERROR`**；复读阶段漂移返 **`409 AGENT_STALE`**。
- 主题词归一化：两端统一 `NFKC + trim` 与 Unicode 码点计长；`prior` 非空时 `1..60` 码点，为空时 `0..60` 码点。
- 读前/读后预算：读正文前预检 `sum(utterance_count) <= 6,000`（超限零读正文返 `413 AGENT_TOO_LARGE`）；读后总转写 UTF-16 `<= 240,000`（超限返 `413 AGENT_TOO_LARGE`）。只选主会时前序会读取严格为 `0` 次。
- `w30.1` 规范投影（UTF-8 无空白 JSON 小写 SHA-256）：
  - `["w30.1", topic_norm, current_meeting_projection, sorted_prior_meeting_projections]`
  - `meeting_projection`：`[meeting_id, offset, title, started_at, ended_at, row_count, rows]`（`started_at`/`ended_at` 归一化为 UTC ISO-8601 毫秒串 `YYYY-MM-DDTHH:MM:SS.sssZ`，读前后复核 `meta_before == meta_after`）；
  - `rows`：`[row_index, utterance_id, speaker_id, start_ms, end_ms, text_sha256]`（有意沿用 `w29.1` 仅哈希 `speaker_id` 不含可变 `speaker_name`）；
  - `sorted_prior_meeting_projections` 按 `(started_at_ms, meeting_id)` 升序（6 种勾选顺序摘要一致）。

## 3. 提交跨会不透明引用（`POST /api/v1/agent/tasks/{task_id}/candidates`）

- 禁止提交正文/标题/文案。封闭载荷：`generation`、`snapshot`、`items`（`1..64` 项，`slot` 从 `1` 递增）。
- 每项：`status`（`active | superseded | withdrawn | ambiguous | conflict`）、`refs`（`1..16` 条唯一 `{ meeting_id, row, utterance_id }`，`0 <= row <= 5999`）、`has_unverified_premise`（bool）、`same_name_distinct_object`（bool）。未选会或越界引用返 `422 VALIDATION_ERROR`。
- 服务端反信任与不透明边界：语义真伪由 TS Worker 复核；凡 `status in {"ambiguous","conflict"}`、任一布尔为 `true`、或同一 `(meeting_id, utterance_id)` 跨槽同时出现 `active` 与 `withdrawn`/`superseded` 时，强制入 `pending_slots` 触发人审暂停。
- 槽号按绑定类型严格收紧：`prepare: 1..6`、`audit: 1..120`、`lineage: 1..64`。

## 4. `lineage` 图节点与人审分流（`resume`）

- 4 节点：`validate_selection → build_dependencies_and_classify → human_review_interrupt → apply_resolution`（每任务独立 `InMemorySaver`，上限 `16` 步，零正文/ID/主题写入检查点）。
- 仅允许三种恢复动作（`C3-A`）：`reselect`（零复读，`CANCELLED`）、`cancel`（零复读，`CANCELLED`）、`keep_pending`（锁外来源复读，`DONE` 并回传原 `pending_slots`，严禁升格为已确认事实）。

## 5. `SelectionDependencyTracker` 与失效传播

- 纯内存模块 `backend/app/agent/dependencies.py`，提供 `register` / `unregister` / `invalidate_meeting` / `is_invalidated` / `active_count`。
- 接入 `main.py` 会议删除回调 `on_delete(mid)`，并在 `candidates`/`resume`/`GET /tasks/{id}` 检查失效与复读漂移（失效转 `STALE`，`POST` 返 `409 AGENT_STALE`，`GET` 终态返 `200 STALE`）。
- 并发语义：共用单锁 Runner 维持单会话最多 1 个活跃任务；后端「无关选区不受影响」指跨会话 2 槽及 Tracker 内无关 `task_id` 键隔离，前端由内存联动废止。随终态 TTL（`30s`）及 `C4` 同步 `unregister`。

## 6. 错误码映射（封闭错误壳，空 `details = {}`，`Cache-Control: no-store`）

| HTTP | 错误码 | 触发场景 |
|---|---|---|
| `401` | `UNAUTHORIZED` | 缺失或错误 `X-MC-Token` |
| `404` | `NOT_FOUND` | 构建未开、`lineage` 未启用（先于解析）、任务不存在、跨会话或释放后旧票 |
| `409` | `AGENT_STALE` | 复读漂移、时间/标题变化、摘要不符或 `tracker.is_invalidated` |
| `409` | `AGENT_CONFLICT` | 同快照错代次、同键异参、跨类型同键、并发重复恢复、跨任务发 `pause_id` |
| `410` | `AGENT_EXPIRED` | `pause_id` 或任务超过时限 |
| `413` | `AGENT_TOO_LARGE` | 请求体 `>65,536 B`、读前 `sum(utterance_count) > 6,000` 或读后总转写 `>240,000` UTF-16 |
| `422` | `VALIDATION_ERROR` | 创建期资格/时间序不符、超 `8` 场、重复会、未选会引用、空 `items`、`>64` 槽、非法 `action`、`prior` 非空缺 `topic`、`refs` 重复或非法 ID |
| `429` | `AGENT_CAPACITY` | 共用 Runner 全局/会话配额已满 |
| `500` | `INTERNAL_ERROR` | 内部未预期异常 |
| `503` | `AGENT_UNAVAILABLE` | 已启用但图工厂/依赖缺失、探测失败或清退故障停用 |

## 7. 确定性时间线、标疑交集与业务练习规则引用（TS 实现待 `DEV-III` / `DEV-IV`）

- 保持 `model.ts` / `decisions.ts` 只读；`Speech.id` 定长零填充 `rowIndex`（回跳与 `refs` 前解包还原真实 `utteranceId`），预扫描同组 `>=2` 条 `detached` 修饰句标记 `ambiguous`；全选区先算后筛（`6×2` 不变），`(subject_key, scope_qualifier)` 隔离，未选中间会诚实提示。
- 标疑只读三方交集 `SelectedMeetings ∩ BookmarkedSegments ∩ FinalUtterances`，孤儿零扩查，合并段多原句显式点选，零写回 `localStorage`。
- 3 套本机受限模板练习，仅唯一直接核证 `current` 可评分（对错均同源引用反馈）；三类反例及 `uncertain/caution/questionOnly` 强制 `readonly_no_score`；27 号裁决下 `j4_reads === 0`、`j4_writes === 0`。
