# M18-FE-002 会议页「重新聚类」建议 diff 与接受 / 放弃 — 任务报告（未 commit / push）

- **Worktree / 分支**：`F:\chongwu\wt-wave-18` / `feat/wave-18-observability-recluster-update`（基线 `develop` `9e96ea9`；**未 commit / push**）
- **日期**：2026-12-14
- **依赖**：CCR-018 已批准；后端 `M18-BE-002` / `M18-BE-003` 并行实现，接口形状已与 w18-be002 对齐（见 §2）。
- **能力选择**：Electron + React 编码；技能目录与 MCP 中无匹配项，按 DIY 执行。

## 1. 改动清单

| 文件 | 改动 |
|---|---|
| `frontend/src/types/contract.ts` | 新增 `ReclusterSuggestion` / `ReclusterSuggestResponse` / `ReclusterAssignment` / `ReclusterApplyRequest` / `ReclusterApplyResponse` 与 `isReclusterChange()`（仅归属变化的句子进入 diff） |
| `frontend/src/services/apiClient.ts` | 新增 `suggestSpeakerRecluster(meetingId)`（`POST …/speakers/recluster`，带 Token）与 `applySpeakerRecluster(meetingId, assignments)`（`POST …/speakers/recluster/apply`） |
| `frontend/src/stores/meetingStore.ts` | 新增 `ReclusterState`（`idle/loading/ready/applying/error` + 建议 / 计数 / 错误 / 已应用条数）、`formatReclusterError()`（409 / 404 / 422 / 401 / 网络可读文案）、`buildReclusterAssignments()`、`requestReclusterSuggestions`（只读）、`applyReclusterSuggestions`（应用后刷新转写 / 派生段 / 追问）、`discardReclusterSuggestions`（仅本地清空） |
| `frontend/src/components/meeting/ReclusterPanel.tsx`（新增） | 说话人「重新聚类」面板：入口按钮、禁用原因、加载态、「无需调整」空态、建议列表（原说话人 → 建议说话人、置信度、文本摘要、新说话人标记、折叠 / 展开）、接受 / 放弃、错误态、已应用提示 |
| `frontend/src/pages/MeetingPage.tsx` | 在转写模块顶部挂载 `ReclusterPanel`；新增请求 / 接受 / 放弃处理函数；接受成功后 `refreshSpeakerOptions()` 刷新说话人列表；会议切换时清空旧建议 |
| `frontend/tests/wave18Recluster.test.tsx`（新增） | 12 项：diff 渲染、过滤未变更行、空建议、接受（assignments + 刷新）、放弃（零请求）、进行中禁用、已结束可用、409 / 404 / 422、apply 409 保留 diff、长列表折叠、apiClient 契约 |

未触碰 `frontend/electron/**`、`backend/**`、其他 Worker 的文件。

## 2. 接口形状（w18-be002 定稿，前端按此实现）

- `POST /api/v1/meetings/{id}/speakers/recluster` → `{ meeting_id, cluster_count, utterance_count, match_threshold?, suggestions: [{ utterance_id, current_speaker_id, current_speaker_name, suggested_speaker_id, suggested_speaker_name, is_new_speaker, confidence(0~1), text_snippet }] }`；`suggestions` 含全部有声纹向量的句子（含无需变更的），新说话人 `suggested_speaker_id` 为占位 key `new_<n>`。
- `POST …/speakers/recluster/apply` 请求 `{ assignments: [{ utterance_id, speaker_id }] }`（`speaker_id` 为真实 id 或 `new_<n>`）→ `{ meeting_id, applied, updated_count, created_speakers, removed_speaker_ids, speakers }`。
- 错误：409 `MEETING_ALREADY_ACTIVE`（仅 `status == 'active'`，暂停 / 已结束可调用，w18-be002 确认与本 Issue 一致）/ 404 `MEETING_NOT_FOUND` / 422 `VALIDATION_ERROR` / 401；标准 `{error:{code,message}}` 信封。
- 应用成功后 WS 广播 `utterance.speaker_updated` 与 `speaker.updated`（既有 handler 处理）。

## 3. Acceptance Criteria 对照

| AC | 结论 | 证据（`wave18Recluster.test.tsx`） |
|---|---|---|
| AC-1 建议列表正确渲染（原 / 建议说话人、置信度、摘要、新说话人标记），空态有提示 | 满足 | `renders only changed suggestions with original → suggested speaker, confidence, snippet and new-speaker marker`（同时断言未变更行 `utt_3` 不出现）；`shows 无需调整 when the backend returns no changed suggestions` |
| AC-2 接受后界面数据与后端一致；放弃后无任何请求副作用 | 满足 | `accept applies the changed assignments and refreshes transcript, explanations and speakers`（断言 assignments 只含变更行、utterances / segments 与说话人列表刷新）；`discard closes the suggestion diff without any request or data change` |
| AC-3 会议进行中入口禁用并说明原因；409 / 404 / 422 有可读错误 | 满足 | `disables the entry while the meeting is listening and explains why`；`shows a readable error for HTTP 409 / 404 / 422`；`keeps the diff and shows a readable error when apply fails with 409` |
| AC-4 既有 `data-testid` 与交互不变，前端全量测试通过 | 满足 | 全量 57 files / 297 passed；既有 `data-testid` 未改动 |

## 4. 真实命令与结果（2026-12-14，workdir `F:\chongwu\wt-wave-18\frontend`，本 worktree 本地 node_modules）

| 命令 | 结果 |
|---|---|
| `npx vitest run tests/wave18Recluster.test.tsx` | **1 file / 12 passed**（exit 0） |
| `npm --prefix frontend run typecheck` | **PASS**（exit 0） |
| `npm --prefix frontend test` | **57 files / 297 passed**（exit 0） |
| `npm --prefix frontend run build` | **PASS**（exit 0） |
| `python tools/check-architecture.py` | **Architecture gate PASSED**（5 rules，0 violations） |

## 5. Mock / Real 边界

- **Mock**：`apiClient`（建议 / 应用 / 列表 / 转写 / 派生段 / 追问）全部为 mock；409 / 404 / 422 用 `ApiClientError` 构造；`apiClient` 契约用例用 mock `fetch` 断言 URL / 方法 / Token / body。
- **Real**：Zustand store 与 React 组件在 jsdom 中真实运行（状态流转、刷新合并、按钮禁用）。
- **NOT_EXECUTED**：与 `M18-BE-002` / `M18-BE-003` 真实后端的联调（建议 → 应用 → 读回一致）、真实 WS `speaker.updated` 广播验证、真实多人声纹数据下的建议质量。

## 6. 遗留与风险

1. 项目原本没有独立的「说话人面板」；本次在转写模块顶部新增 `ReclusterPanel`，仅在已加载会议（`meetingId` 存在）时渲染，无会议时不显示。
2. 接受为整批应用（Issue 要求「接受 / 放弃」二选一），未做逐条勾选；误应用需用既有「单句改归属」修正。
3. 长会议建议条数多：默认折叠 5 条并可展开，列表容器 `max-h-[240px]` 滚动；未做虚拟化，`N` 达数千时展开后 DOM 较多（建议后续按 CCR-018 性能目标评估）。
4. 后端广播的 `speaker.updated` 带 `removed: true` 时，既有 `handleSpeakerUpdated` 只更新名称 / 颜色，被移除的空说话人可能仍留在本地下拉，直到下次 `listSpeakers` 刷新；应用成功后前端已主动刷新说话人列表。
5. 应用成功后若刷新转写 / 派生段失败，面板显示「建议已应用，但刷新界面数据失败：…」，建议 diff 已清空（避免重复应用）。
6. 会议状态以渲染层 `meetingState` 判定（`listening` 禁用）；极端情况下（如后端会话仍在 listening 但前端已是 idle）会收到 409 并显示可读提示。
7. `frontend/src/types/bridge.ts` 未涉及（本 Issue 未新增桥接方法）。
