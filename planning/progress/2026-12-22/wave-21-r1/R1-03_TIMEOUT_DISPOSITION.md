# R1-03 处置记录：D1 未裁决「末句确认超时预算」 multilayer timeout constants

- 复核发现：R1-03 [Medium]（REVIEW_FINDINGS.md §R1-03）
- 处置日期：2026-12-22
- 处置结论：**认领；不把实现层防挂死常量当契约预算，相关 AC 的「约定预算」判据继续 BLOCKED**

## 1. 全量清点（均非已批准契约值）

| 层 | 文件:行 | 常量 | 值 | 用途 |
|---|---|---|---:|---|
| Backend ASR stop drain | `backend/app/providers/base.py:22`（4 处默认参数） | `DEFAULT_ASR_STOP_DRAIN_TIMEOUT_S` | 1.0s | stop 后等待厂商终态的防挂死上限 |
| Frontend stop flow | `frontend/src/stores/meetingStore.ts:211` | `STOP_END_CONFIRM_TIMEOUT_MS` | 15s | 结束确认兜底，超时置 `stopFlow.phase=error` |
| Frontend quit bridge | `frontend/src/App.tsx:127` | `QUIT_STOP_WAIT_TIMEOUT_MS` | 20s | 退出停会桥等待上限 |
| Electron quit | `frontend/electron/main.ts:524` | `QUIT_MEETING_STOP_TIMEOUT_MS` | 25s | 主进程等待 renderer 停会结果上限 |

## 2. 整改

1. 以上数值统一记为**实现层防挂死上限（provisional implementation guard）**：D1 未裁决的「末句确认超时预算」语义/数值、不完整风险提示等仍为 `BLOCKED`，不得用这些常量作为 AC 的「预算内」通过依据；任何对外说明不得引用这些值为已批准预算。
2. 明确预算关系：1.0s（provider 读循环） < 15s（stopFlow） < 20s（quit bridge） < 25s（main）——外层不得先于内层判死；D1 裁决后由主控统一替换。
3. 所有相关报告不得再写「D1 全 BLOCKED、未新增契约值」式绝对化表述；统一改为「D1 未裁决；实现层仅保留防挂死上限（非契约值，不作为验收依据）」。本返工记录与主报告已按此改写。
4. 未新增契约字段/状态/事件/缓存版本/设置项；不改变既有行为，不声称超时语义已定。
