# M17-FE-002 前端按 `attempt` 复位增量 — 任务报告

- **Worktree / 分支**：`F:\chongwu\wt-wave-17` / `feat/wave-17-streaming-hit-anchor-version`（已提交并推送（PR #103））
- **日期**：2026-12-12（含独立 Reviewer 复审修复）
- **依赖**：CCR-015 已获人工 CTO 批准；契约 `docs/04-api/04-…` §4.2 / §4.3 已由主控修订（本任务未再改动 `docs/04-api/**`）；后端 `M17-BE-001` 并行实现（`service.py`：`attempt` 主模型 `1` / 备用重试 `2` / `regenerate` 重新从 `1` 开始，`explain.delta` / `explain.done` / 带 `segment_id` 的 `error` 均携带）——前端按契约实现并用 mock 事件测试，未等后端。

## 1. 改动文件

| 文件 | 改动 |
|---|---|
| `frontend/src/types/contract.ts` | `WsExplainDeltaPayload` / `WsExplainDonePayload` / `WsErrorPayload` 新增可选 `attempt?: number`（仅类型） |
| `frontend/src/stores/meetingStore.ts` | 新增 `normalizeAttempt()`（缺省 / 非法 → `1`）与状态 `renderedAttempts`（含 `reset()` 清理）；`handleExplainDelta` 仅在「attempt 大于已记录值 / 尚无记录 / regenerate 首个增量」时清空并渲染，`attempt` 小于已记录值的 delta 视为陈旧直接忽略；`handleExplainDone` 记录 attempt；`handleWsError` 忽略 attempt 早于已渲染 attempt 的陈旧错误；`regenerateSegment` 重置该段 `renderedAttempts` |
| `frontend/tests/wave17AttemptReset.test.ts` | 11 项 |

## 2. 行为

- `attempt` 缺省或非法（非 number / 非有限数 / < 1）一律视为 `1`（向后兼容旧后端）。
- `explain.delta`：
  - `attempt` **大于**已记录值 → 先清空该段 sections 再渲染（主 → 备）；
  - **尚无记录** → 清空并渲染（首个增量；hydrate 后屏幕上有已完成解释时也不会拼接）；
  - **等于**已记录值 → 按序追加；
  - **小于**已记录值 → 视为陈旧增量，**忽略**（与 `handleWsError` 的陈旧 error 策略一致，不清空、不渲染）。
- **不使用「区块顺序回退」启发式**：同一 attempt 内区块乱序（如先 `questions` 后 `relation`）不会被误清空。
- `explain.done` 记录其 attempt；`error`（带 `segment_id`）的 attempt 早于已渲染 attempt 时视为陈旧，不改动该段（仍写 `lastError`）；无 attempt 的 error 视为当前 attempt。
- 与 M17-FE-001 组合：regenerate 快照 / pending clear 同样触发清空；新 attempt 从空解释开始，顺带丢弃上一条失败提示。

## 3. Acceptance Criteria 对照

| AC | 结果 | 证据（`wave17AttemptReset.test.ts`） |
|---|---|---|
| AC-1 主模型失败 → 备用模型成功时卡片不出现重复文本 | ✅ | `resets sections when the attempt increases (primary -> fallback) …` |
| AC-2 attempt 变化时旧增量被清空；同一 attempt 内按序追加 | ✅ | `appends deltas within the same attempt …`、`ignores a stale delta from an older attempt …`、`clears and renders when nothing was recorded yet …` |
| AC-3 无 `attempt` 字段时行为与 M17-FE-001 一致（向后兼容） | ✅ | `treats a missing attempt as attempt 1 …` |
| AC-4 前端全量测试通过，既有 `data-testid` 不变 | ✅ | 全量 51 files / 245 passed |

## 4. 命令与真实结果（2026-12-12，workdir `F:\chongwu\wt-wave-17`）

| 命令 | 结果 |
|---|---|
| `npm --prefix frontend run typecheck` | **PASS**（exit 0） |
| `npm --prefix frontend test -- tests/wave17StreamingFailureState.test.tsx tests/wave17AttemptReset.test.ts tests/wave17FloatingOverlayFailureState.test.tsx` | **3 files / 26 passed**（exit 0） |
| `npm --prefix frontend test` | **51 files / 245 passed**（exit 0） |
| `npm --prefix frontend run build` | **PASS**（exit 0） |

## 5. 复审修复（2026-12-12）

- **M1（复位条件与已批准契约不一致）**：初版用 `attempt !== 已记录值`（减小也复位），且 `handleWsError` 忽略陈旧 error、`handleExplainDelta` 却清空后渲染陈旧 delta。现统一为契约（Contract 04 §4.2 / CCR-015）写法：
  - 仅当 `attempt > 已记录值` 或尚无记录（或 regenerate 首个增量）时清空并渲染；
  - `attempt < 已记录值` 的 delta 视为陈旧、忽略，与 error 策略一致；
  - 用例 `resets when the attempt decreases …` 已替换为 `ignores a stale delta from an older attempt (attempt < recorded), like stale errors`，并新增 `clears and renders when nothing was recorded yet, even if a completed explanation is on screen`（同时断言隐式快照，详见 M17-FE-001 报告 §6 的 H2 对齐）。
- 「尚无记录即清空」使 hydrate 后（屏幕上有已完成解释、无本地记录）的首个增量不会拼接到旧解释上；被清空的已完成解释会先存为隐式快照，供后续失败恢复。

## 6. 遗留与风险

1. 前端用 mock 事件测试；与后端真实事件流的联调由 `M17-BE-001` 的 e2e / 集成验收覆盖（主控收口）。
2. 陈旧 delta / error 的忽略规则依赖后端「同一段内 attempt 单调递增、`regenerate` 由前端发起并重置记录」；若后端在不经前端 `regenerateSegment` 的情况下重启 attempt 编号，新 run 的增量会被当作陈旧忽略（契约未定义该场景）。另：若新 run 首个增量的 `attempt` 与已记录值相等（常见均为 1）且未经 `regenerateSegment` 重置记录，`shouldReset` 为 false，增量会追加到上一版解释上——仅在不经前端 `regenerateSegment` 的重生成下可达（产品内 regenerate 均走 store 并清 `renderedAttempts`），属防御性缺口。
3. `loadSegments` / `hydrateCurrentMeeting` 不裁剪 `renderedAttempts`（段 id 全局唯一，且 attempt 变化即复位）。
4. 未改 `frontend/electron/**`、未改契约文档、未改 planning 台账、未新增依赖。
