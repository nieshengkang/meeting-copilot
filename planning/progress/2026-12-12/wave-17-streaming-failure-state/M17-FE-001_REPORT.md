# M17-FE-001 流式解释失败态（纯前端）— 任务报告

- **Worktree / 分支**：`F:\chongwu\wt-wave-17` / `feat/wave-17-streaming-hit-anchor-version`（未 commit / push）
- **日期**：2026-12-12（含独立 Reviewer 复审修复）
- **范围**：Issue 的 Allowed Modules + 复审授权的 `frontend/src/components/meeting/FloatingOverlayView.tsx`；未触碰 `frontend/electron/**`、`backend/**`、`docs/04-api/**`、planning 台账；未新增依赖

## 1. 改动文件

| 文件 | 改动 |
|---|---|
| `frontend/src/stores/meetingStore.ts` | `RegenerateSnapshot`、`hasCompletedExplanation()`、`cloneExplanation()`、`applySegmentFailure()`；状态 `regenerateSnapshots` / `regeneratePendingClear`（`reset()` 一并清理）；`regenerateSegment` 开始时快照上一版 explanation 与 status、标记 pending clear，HTTP 抛错时恢复并**保留**快照 / pending clear；`handleWsError` 三分支（有快照恢复 / 已完成解释保留 + 瞬态提示 / 首次失败清空）；`handleExplainDelta` 在 regenerate 首个增量前清空，并为「无快照但屏幕上是已完成解释」建立隐式快照；`handleExplainDone` 清理快照与 pending clear |
| `frontend/src/components/meeting/ExplainCardStream.tsx` | 新增 `failed` 卡片分支（`role="alert"` 错误摘要 + 「重新生成」+「原句」折叠）；正常 / peek 卡片顶部新增「重新生成失败，已保留上一版解释」提示（`role="alert"` + 「重试」）；原句块抽为 `rawTranscriptBlock` 复用 |
| `frontend/src/components/meeting/FloatingOverlayView.tsx` | 悬浮窗失败态：`failed` 分支（错误摘要 + 「重新生成」，`role="alert"`）与「重新生成失败，已保留上一版解释」瞬态提示（+「重试」）；接入 store `regenerateSegment` |
| `frontend/tests/wave17StreamingFailureState.test.tsx` | 12 项（store 9 + 主窗口组件 3） |
| `frontend/tests/wave17FloatingOverlayFailureState.test.tsx` | 3 项（悬浮窗失败态 / 提示 / 健康卡片） |

`frontend/src/types/contract.ts` 的 `attempt` 字段与 `renderedAttempts` 状态属 M17-FE-002，见该报告。

## 2. 行为

- **首次解释失败**（`error` 带 `segment_id`，无快照、且屏幕上的解释不是已完成解释）：sections / `content_md` / citations 清空，保留 `error_message`，状态 `failed` —— 恢复真流式之前「失败卡片为空」的行为，半截正文不再以正常样式展示。
- **regenerate**：开始时快照上一版 explanation 与 status，sections 置空并标记 `regeneratePendingClear`；首个增量到达前再次确保 sections 为空（防止 hydrate / `loadSegments` 竞态造成旧 + 新拼接）；失败（WS `error` 或 HTTP 抛错）恢复快照——快照为 `done` 时恢复为 `done` 并把错误写入 `error_message` 作为非阻断提示；成功仍以 `explain.done` 覆盖并清理快照。
- **快速连点 regenerate**：保留最早快照，最后一次失败仍恢复到最后一份可用解释。
- **无快照但屏幕上是已完成解释**（如 hydrate 后、或 hydrate 中途新 run 的增量清空了上一版）：失败时保留该解释、状态置 `done`、只留瞬态 `error_message`，不显示失败卡片（与后端 H2「regenerate 全部失败时保留已落库的上一版解释」对齐）。

## 3. Acceptance Criteria 对照

| AC | 结果 | 证据 |
|---|---|---|
| AC-1 首次失败后 sections 为空、显示失败态与 `error_message`、不展示半截正文 | ✅ | `clears half-streamed sections when the first explain fails …`、`renders a failed card …`（主窗口 + 悬浮窗各 1 项） |
| AC-2 regenerate 失败保留上一版并提示；再次成功以 `done` 覆盖 | ✅ | `restores the previous explanation and surfaces a failure notice …`、`renders the regenerate failure notice …` |
| AC-3 regenerate 进行中不出现旧 + 新拼接 | ✅ | `never concatenates old and new text …`、`clears before the next delta when the regenerate HTTP call failed but the backend accepted …` |
| AC-4 正常路径 / 追问 / 悬浮窗 / 既有 `data-testid` 不变，全量测试通过 | ✅ | 全量 51 files / 245 passed |

## 4. 命令与真实结果（2026-12-12，workdir `F:\chongwu\wt-wave-17`）

| 命令 | 结果 |
|---|---|
| `npm --prefix frontend run typecheck` | **PASS**（exit 0） |
| `npm --prefix frontend test -- tests/wave17StreamingFailureState.test.tsx tests/wave17AttemptReset.test.ts tests/wave17FloatingOverlayFailureState.test.tsx` | **3 files / 26 passed**（exit 0） |
| `npm --prefix frontend test` | **51 files / 245 passed**（exit 0） |
| `npm --prefix frontend run build` | **PASS**（exit 0） |

说明：首轮实现的全量首跑中 `tests/v101SettingsUxAndDashScope.test.tsx`（与本任务无关的设置页用例）出现 1 次并行负载超时；单独跑 2/2 通过，复跑全量全绿。该用例在 Wave 16 与 `v1.10.0` 发布期间已有同类偶发记录。

## 5. 设计取舍

- 失败提示复用 `SegmentExplanation.error_message`（恢复快照后写入），未新增组件 prop / 额外 store 字段，因此 `MeetingPage` 无需改动即生效；提示仅在 `status !== 'failed'` 且 `error_message` 非空时渲染，服务端 `done` 解释的 `error_message` 恒为 `null`，不会误报。
- **悬浮窗有独立的卡片渲染**（不走 `ExplainCardStream`），首轮未改它会继续把失败显示成「暂无 / 知识库中未找到相关内容」；复审 M3 已为其补最小失败态与提示（见 §6）。本报告初稿中「悬浮窗无需改动即生效」的表述已更正。
- 失败态样式沿用既有设计令牌（`status-danger`、`Badge variant="danger"`、`Button danger-soft`）与 Lucide 图标，未引入新视觉语言；错误摘要与提示使用 `role="alert"`，图标 `aria-hidden`，恢复入口有可见文字（依据 `ui-ux-pro-max` 的 error-state 检索：错误需被播报、需给出恢复路径）。

## 6. 复审修复（2026-12-12）

- **M2（regenerate HTTP 抛错但后端已受理）**：`regenerateSegment` 的 catch 不再删除 `regenerateSnapshots` 与 `regeneratePendingClear`，并删除该段 `renderedAttempts`——后续新 run 的增量会先清空再渲染（不拼到已恢复的旧解释上）；该 run 失败时仍恢复快照。新增用例：`clears before the next delta when the regenerate HTTP call failed but the backend accepted …`、`restores the snapshot again when the late-accepted run fails …`；原「HTTP 失败即删除快照」的断言已更新。
- **M3（悬浮窗没有失败态）**：`FloatingOverlayView.tsx` 新增 `failed` 分支（错误摘要 `role="alert"` + 「重新生成」，沿用 `status-danger` 令牌与主窗口失败态语义）与「重新生成失败，已保留上一版解释」提示（+「重试」）；新增 `wave17FloatingOverlayFailureState.test.tsx`（3 项）。
- **与后端 H2 对齐**：
  - `handleWsError` 在「有快照」时恢复快照并保持该段 status 为上一版状态（`done` → `done`）；
  - 无快照但屏幕上是已完成解释（`content_md` / `model` / citations 任一非空）时，保留该解释、status 置 `done`、只留瞬态 `error_message`，不显示失败卡片；
  - `handleExplainDelta` 在清空一个已完成解释前建立隐式快照，保证「hydrate 中途 → 新 run 增量 → 失败」仍能恢复上一版；
  - 新增用例：`keeps a hydrated completed explanation with a transient notice …`、`implicitly snapshots a completed explanation cleared by a new run …`。
- 初稿「WS `error` 与 regenerate HTTP 抛错同时到达会清空已恢复解释」的极端时序已被上述规则覆盖：先到者恢复快照，后到者在快照已删时走「已完成解释保留」分支。

## 7. 遗留与风险

1. 失败提示是瞬态的（刷新 / 重新 hydrate 后消失），不落库。
2. 失败卡片未提供「复制 / 反馈」（无内容可操作）；悬浮窗失败态为最小实现（无「原句」折叠），与主窗口卡片的功能差异保留。
3. 真实桌面 UI 未验证（jsdom + mock 事件）。
4. 「HTTP 失败且后端未受理」时 `regenerateSnapshots` / `regeneratePendingClear` 会保留到下一次 `done` / `error` / regenerate / `reset()`，属 M2 的有意设计。
5. 未改 `frontend/electron/**`、未改契约文档、未改 planning 台账。
