# CCR-001 — 会议知识库作用域会中更新

- **状态**：`APPROVED`（2026-11-24 人工 CTO 批准，已同步更新 Contract 03 与 Contract 04）
- **提出方**：主控 AI（Work / Orchestrator）
- **关联任务 / Issue**：`M7-BE-001`、`M7-FE-001`
- **当前 Contract**：
  - [03-Realtime-Audio-ASR-Contract-v0.1.md](../../docs/04-api/03-Realtime-Audio-ASR-Contract-v0.1.md) §5.4：`start` 控制可携带 `kb_ids`
  - [04-Semantic-Explain-Ask-Overlay-Contract-v0.1.md](../../docs/04-api/04-Semantic-Explain-Ask-Overlay-Contract-v0.1.md) §1.2：解释与会中追问读取会议关联的 `kb_ids`
- **发现的问题**：
  - 用户进入会议后再次勾选知识库，前端只更新本地 `selectedKbIds`，当前会议记录中的 `kb_ids_json` 不会变化。
  - 解释与追问读取的是会议记录里的旧 `kb_ids`，因此新勾选的知识库不会参与当前会议的 RAG 检索；用户会误以为已选中但引用仍来自旧范围。
- **是否已有 SSOT / PRD 支撑**：
  - v1.0 PRD §5.6 已有多知识库按项目启用、会议开始时选择知识库的能力。
  - [11-Wave7-增量裁决-v1.0.md](../../docs/01-prd/11-Wave7-增量裁决-v1.0.md) §1.2 已由人工 CTO 裁决：会中新增/取消知识库必须更新当前会议作用域，仅影响后续解释与追问。
- **建议变更**：
  - 新增 `PUT /api/v1/meetings/{meeting_id}/kb-scope`。
  - Request：

```json
{
  "kb_ids": ["default", "kb_project_a"]
}
```

  - Response `200`：

```json
{
  "meeting_id": "mtg_xxx",
  "kb_ids": ["default", "kb_project_a"]
}
```

  - 允许 `kb_ids=[]`，语义为「检索所有 `enabled=true` 的知识库」，与既有会议启动时不传 `kb_ids` 的语义保持一致。
  - 校验规则：
    - 去重并保持首次出现顺序；
    - 会议不存在 → `404 MEETING_NOT_FOUND`；
    - 知识库 ID 不存在 → `404 KB_NOT_FOUND`，`details.kb_id` 指明具体 ID；
    - 知识库已停用 → `422 VALIDATION_ERROR`，`details.disabled_kb_ids` 返回停用 ID 列表；不新增错误码；
    - 空数组合法，不返回 `KB_SCOPE_REQUIRED`。
  - 行为规则：
    - 更新 `meetings.kb_ids_json`，不做 SQLite Schema 迁移；
    - 适用于任意已存在的会议（含 `active` / `paused` / `ended`），使会中后续解释/追问以及会后手动追问/重新生成（`POST /api/v1/segments/{segment_id}/regenerate`）均读取最新持久化作用域；
    - 只影响更新成功之后新建的语义段解释、手动重新生成与追问；
    - 已完成解释不追溯改写；正在流式输出的段落保持启动时的作用域；
    - V1 不新增 WebSocket 事件；前端通过 REST 同步，解释/追问仍使用既有 WS 事件；
    - ASR 热词不热更新，新知识库术语从下一场会议生效。
- **影响范围**：
  - 模块影响：`backend/app/main.py`（仅 DI 注入只读 KB 校验回调，严守 `NO_CROSS_DOMAIN_IMPORT`）、`backend/app/api/routes_realtime.py`、`backend/app/api/schemas.py`、`backend/app/storage/meeting_repo.py`、`backend/app/domain/realtime/service.py`（或等价服务层）、`frontend/src/services/apiClient.ts`、`frontend/src/stores/meetingStore.ts`、`frontend/src/pages/MeetingPage.tsx`。
  - API 影响：新增 1 个 REST 端点；既有接口字段不变。
  - Schema / DB 影响：无迁移；仅更新既有 `meetings.kb_ids_json`。
  - Event / 异步任务影响：无新增事件；不影响 `explain.delta` / `ask.delta` 结构。
  - 前端 / 客户端影响：新增乐观更新、防抖、失败回滚与作用域生效提示。
  - 测试影响：新增后端 API/仓储/解释链路测试、前端 store/UI 测试、E2E 会中切库场景。
- **是否涉及产品裁决**：`NO`（产品规则已由 11 号增量裁决确认；本 CCR 只落技术契约）

---

## 审批规则

- 本 CCR 属于已封板规则的技术契约扩展，但仍属于共享 API 契约变更，必须由人工 CTO / 契约审核人明确批准。
- 批准后先更新 `docs/04-api/03-Realtime-Audio-ASR-Contract-v0.1.md` 与 `docs/04-api/04-Semantic-Explain-Ask-Overlay-Contract-v0.1.md`，再开始 `M7-BE-001` 编码。
- 未批准前，任何 Worker 不得在代码中私自定义端点、字段或错误码。
