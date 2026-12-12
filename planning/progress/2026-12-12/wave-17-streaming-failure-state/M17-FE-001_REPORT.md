# M17-FE-001 流式解释失败态（纯前端）— 任务报告

- **Worktree / 分支**：`F:\chongwu\wt-wave-17` / `feat/wave-17-streaming-hit-anchor-version`（未 commit / push）
- **日期**：2026-12-12
- **范围**：仅 Issue 的 Allowed Modules；未触碰 `frontend/electron/**`、`backend/**`、planning 台账；未新增依赖

## 1. 改动文件

| 文件 | 改动 |
|---|---|
| `frontend/src/stores/meetingStore.ts` | 新增 `RegenerateSnapshot` 与 `applySegmentFailure()`；新增状态 `regenerateSnapshots` / `regeneratePendingClear`（含 `reset()` 清理）；`regenerateSegment` 开始时快照上一版 explanation 与 status、标记 pending clear，HTTP 抛错时恢复快照；`handleWsError` 首次失败清空 sections / content_md / citations 并保留 `error_message`，regenerate 失败恢复快照并把错误写入 `error_message`；`handleExplainDelta` 在 regenerate 首个增量到达前再次清空 sections；`handleExplainDone` 清理快照与 pending clear |
| `frontend/src/components/meeting/ExplainCardStream.tsx` | 新增 `failed` 卡片分支（`role="alert"` 错误摘要 + 「重新生成」+「原句」折叠）；正常卡片与 peek 卡片顶部新增「重新生成失败，已保留上一版解释」提示（`role="alert"` + 「重试」）；原句块抽为 `rawTranscriptBlock` 供两类卡片复用 |
| `frontend/tests/wave17StreamingFailureState.test.tsx` | 新增 8 项（store 5 + 组件 3） |

`frontend/src/types/contract.ts` 的 `attempt` 字段与 `renderedAttempts` 状态属 M17-FE-002，见该报告。

## 2. 行为

- **首次解释失败**（`error` 带 `segment_id`，无 regenerate 快照）：sections / `content_md` / citations 清空，保留 `error_message`，状态 `failed` —— 恢复真流式之前「失败卡片为空」的行为，半截正文不再以正常样式展示。
- **regenerate**：开始时快照上一版 explanation 与 status，sections 置空并标记 `regeneratePendingClear`；首个增量到达前再次确保 sections 为空（防止 hydrate / `loadSegments` 竞态造成旧 + 新拼接）；失败（WS `error` 或 HTTP 抛错）恢复快照——快照为 `done` 时恢复为 `done` 并把错误写入 `error_message` 作为非阻断提示，快照非 `done` 时落为 `failed` 空卡片；成功仍以 `explain.done` 覆盖并清理快照。
- **快速连点 regenerate**：保留最早快照，最后一次失败仍恢复到最后一份可用解释。

## 3. Acceptance Criteria 对照

| AC | 结果 | 证据（`wave17StreamingFailureState.test.tsx`） |
|---|---|---|
| AC-1 首次失败后 sections 为空、显示失败态与 `error_message`、不展示半截正文 | ✅ | `clears half-streamed sections when the first explain fails …`、`renders a failed card …` |
| AC-2 regenerate 失败保留上一版并提示；再次成功以 `done` 覆盖 | ✅ | `restores the previous explanation and surfaces a failure notice …`、`renders the regenerate failure notice …` |
| AC-3 regenerate 进行中不出现旧 + 新拼接 | ✅ | `never concatenates old and new text …` |
| AC-4 正常路径 / 追问 / 悬浮窗 / 既有 `data-testid` 不变，全量测试通过 | ✅ | 全量 50 files / 237 passed |

## 4. 命令与真实结果（2026-12-12，workdir `F:\chongwu\wt-wave-17`）

| 命令 | 结果 |
|---|---|
| `npm --prefix frontend run typecheck` | **PASS**（exit 0） |
| `npm --prefix frontend test -- tests/wave17StreamingFailureState.test.tsx tests/wave17AttemptReset.test.ts` | **2 files / 18 passed**（exit 0） |
| `npm --prefix frontend test` | **50 files / 237 passed**（exit 0） |
| `npm --prefix frontend run build` | **PASS**（exit 0） |

说明：全量首跑时 `tests/v101SettingsUxAndDashScope.test.tsx`（与本任务无关的设置页用例）出现 1 次并行负载超时（6031ms）；单独跑 2/2 通过，复跑全量 50/237 全绿。该用例在 Wave 16 与 `v1.10.0` 发布期间已有同类偶发记录。

## 5. 设计取舍

- 失败提示复用 `SegmentExplanation.error_message`（恢复快照后写入），未新增组件 prop / 额外 store 字段，因此 `MeetingPage` 与悬浮窗无需改动即生效；提示仅在 `status !== 'failed'` 且 `error_message` 非空时渲染，服务端 `done` 解释的 `error_message` 恒为 `null`，不会误报。
- 失败态样式沿用既有设计令牌（`status-danger`、`Badge variant="danger"`、`Button danger-soft`）与 Lucide 图标，未引入新视觉语言；错误摘要与提示使用 `role="alert"`，图标 `aria-hidden`，恢复入口有可见文字（依据 `ui-ux-pro-max` 的 error-state 检索：错误需被播报、需给出恢复路径）。

## 6. 遗留与风险

1. 失败提示是瞬态的（刷新 / 重新 hydrate 后消失），不落库。
2. WS `error` 与 regenerate HTTP 抛错同时到达的极端时序：先到者恢复快照并删除快照，后到的 `error` 会按「首次失败」清空已恢复的解释（概率极低；如需彻底解决，可让 `handleWsError` 在「已恢复且 `error.attempt === 1`」时忽略）。
3. 失败卡片未提供「复制 / 反馈」（无内容可操作），保留「重新生成」与「原句」。
4. 真实桌面 UI 未验证（jsdom + mock 事件）。
5. 未改 `frontend/electron/**`、未改契约文档、未改 planning 台账。
