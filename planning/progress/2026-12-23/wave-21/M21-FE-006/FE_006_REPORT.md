# M21-FE-006 — 收敛会议状态职责（重构说明与依赖表）

- **日期**：2026-12-23
- **分支**：`feat/wave-21-p2-backlog`
- **改动范围**：新增 `frontend/src/stores/meetingStoreHelpers.ts`（纯函数模块）、更新 `frontend/src/stores/meetingStore.ts`（净减 232 行并保持全部导出再导出兼容）、新增 `frontend/tests/meetingStoreHelpers.test.ts`。

## 1. 职责拆分前后对照

| 模块 | 重构前 | 重构后 | 依赖方向 |
|---|---|---|---|
| `frontend/src/stores/meetingStore.ts` | 混合 Zustand Store 状态、WS 事件处理、API 协调、纯数据归并/去重/失败快照/Markdown 拼装（3,691 行） | 仅保留 Store 状态、动作、WS/API 协调与跨窗口意图通道，再导出全部纯函数（零调用方迁移） | `meetingStore.ts` → `meetingStoreHelpers.ts` → `types/contract.ts` |
| `frontend/src/stores/meetingStoreHelpers.ts` | 不存在 | 纯无副作用工具集：`formatDurationMs` / `clampAudioLevel` / `validateReplayFile` / `sortAndDedupeUtterances` / `sortAndDedupeSegments` / `mergeAndDedupeQas` / `createEmptyExplanation` / `normalizeAttempt` / `hasCompletedExplanation` / `cloneExplanation` / `applySegmentFailure` / `buildExplanationMarkdown` | 仅依赖 `../types/contract`（零 Zustand、零循环引用、零 Node API） |

## 2. 边界校验

- 架构门禁 `NO_RENDERER_NODE_IMPORT`（70 文件）：**0 违规**；
- 动作签名、事件负载、持久化键、页面 UI：**零变更**；
- 单测 `meetingStoreHelpers.test.ts` + `wave21MeetingStateIsolation.test.ts` + `wave21ReconnectCatchup.test.tsx`：**30 passed**。
