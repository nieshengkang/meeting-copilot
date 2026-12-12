# M17-FE-002 前端按 `attempt` 复位增量 — 任务报告

- **Worktree / 分支**：`F:\chongwu\wt-wave-17` / `feat/wave-17-streaming-hit-anchor-version`（未 commit / push）
- **日期**：2026-12-12
- **依赖**：CCR-015 已获人工 CTO 批准；契约 `docs/04-api/04-…` §4.2 / §4.3 已由主控修订（本任务未再改动 `docs/04-api/**`）；后端 `M17-BE-001` 并行实现（`service.py`：`attempt` 主模型 `1` / 备用重试 `2` / `regenerate` 重新从 `1` 开始，`explain.delta` / `explain.done` / 带 `segment_id` 的 `error` 均携带）——前端按契约实现并用 mock 事件测试，未等后端。

## 1. 改动文件

| 文件 | 改动 |
|---|---|
| `frontend/src/types/contract.ts` | `WsExplainDeltaPayload` / `WsExplainDonePayload` / `WsErrorPayload` 新增可选 `attempt?: number`（仅类型） |
| `frontend/src/stores/meetingStore.ts` | 新增 `normalizeAttempt()`（缺省 / 非法 → `1`）与状态 `renderedAttempts`（含 `reset()` 清理）；`handleExplainDelta` 在 attempt 变化或 regenerate 首个增量时从空 sections 重新渲染并记录 attempt；`handleExplainDone` 记录 attempt；`handleWsError` 忽略 attempt 早于已渲染 attempt 的陈旧错误；`regenerateSegment` 重置该段 `renderedAttempts` |
| `frontend/tests/wave17AttemptReset.test.ts` | 新增 10 项 |

## 2. 行为

- `attempt` 缺省或非法（非 number / 非有限数 / < 1）一律视为 `1`（向后兼容旧后端）。
- 收到 `explain.delta` 的 `attempt` 与该段已记录值**不同**（增大：主 → 备；减小：attempt 编号重启）时，先清空该段 sections 再渲染；相同 attempt 内按序追加。
- **不使用「区块顺序回退」启发式**：同一 attempt 内区块乱序（如先 `questions` 后 `relation`）不会被误清空。
- `explain.done` 记录其 attempt；`error`（带 `segment_id`）的 attempt 早于已渲染 attempt 时视为陈旧，不改动该段（仍写 `lastError`）；无 attempt 的 error 视为当前 attempt。
- 与 M17-FE-001 组合：regenerate 快照 / pending clear 优先触发清空；新 attempt 从空解释开始，顺带丢弃上一条失败提示。

## 3. Acceptance Criteria 对照

| AC | 结果 | 证据（`wave17AttemptReset.test.ts`） |
|---|---|---|
| AC-1 主模型失败 → 备用模型成功时卡片不出现重复文本 | ✅ | `resets sections when the attempt increases (primary -> fallback) …` |
| AC-2 attempt 变化时旧增量被清空；同一 attempt 内按序追加 | ✅ | `appends deltas within the same attempt …`、`resets when the attempt decreases …` |
| AC-3 无 `attempt` 字段时行为与 M17-FE-001 一致（向后兼容） | ✅ | `treats a missing attempt as attempt 1 …` |
| AC-4 前端全量测试通过，既有 `data-testid` 不变 | ✅ | 全量 50 files / 237 passed |

## 4. 命令与真实结果（2026-12-12，workdir `F:\chongwu\wt-wave-17`）

| 命令 | 结果 |
|---|---|
| `npm --prefix frontend run typecheck` | **PASS**（exit 0） |
| `npm --prefix frontend test -- tests/wave17StreamingFailureState.test.tsx tests/wave17AttemptReset.test.ts` | **2 files / 18 passed**（exit 0） |
| `npm --prefix frontend test` | **50 files / 237 passed**（exit 0） |
| `npm --prefix frontend run build` | **PASS**（exit 0） |

说明：全量首跑时 `tests/v101SettingsUxAndDashScope.test.tsx` 出现 1 次并行负载超时（与本任务无关）；单独跑 2/2 通过，复跑全量全绿。

## 5. 遗留与风险

1. 前端用 mock 事件测试；与后端真实事件流的联调由 `M17-BE-001` 的 e2e 与集成验收覆盖（主控收口）。
2. 陈旧 error 忽略规则仅在 `attempt < 已渲染 attempt` 时生效；后端当前只在全部尝试失败后发 error（携带最后一次 attempt），该分支为防御性。
3. `loadSegments` / `hydrateCurrentMeeting` 不裁剪 `renderedAttempts`（段 id 全局唯一，且 attempt 变化即复位），未做额外处理。
4. attempt 减小即复位属于对「同一段内单调递增」契约的防御；若后端未来允许同段 attempt 复用需重新评估。
5. 未改 `frontend/electron/**`、未改契约文档、未改 planning 台账、未新增依赖。
