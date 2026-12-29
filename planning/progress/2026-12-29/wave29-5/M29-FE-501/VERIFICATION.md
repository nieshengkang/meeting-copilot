# M29-FE-501 验证报告（按已创建任务类型校验等待与恢复）

- **工作树 / 分支**：`F:/chongwu-projects/meeting-copilot-w29-5-b2`（`feat/wave29-5-batch2`）
- **前驱提交**：`59247ed94d2fb6082f551bb2901f8c4232ca855e`（`M29-BE-501`）
- **白名单文件**：
  - `frontend/src/agent/api.ts`（新增 `PREPARE_MAX_SLOTS`、`validateSlotArrayStrict`、`areSlotArraysEqual`、`isSlotArraySubset`、`extractValidatedCandidateSlots`、`validatePublicStatus`）
  - `frontend/src/agent/registry.ts`（新增不可变 `CLIENT_AGENT_TASK_DESCRIPTORS`、`getClientTaskDescriptor`、`isClientTaskAvailable`）
  - `frontend/src/services/apiClient.ts`（升级 `agentTaskKinds` 绑定记录 `{ kind, generation, submittedSlots, pauseId, waitingSlots }`；严格强制未绑定拒绝 `submit`/`resume`/`WAITING_INPUT`、公共无槽 `RUNNING`/终态不建绑定、首票与全量槽号绑定及后续防漂移、`keep_pending` 全等校验、取消/重选空数组校验、换版/断连/取消/释放按归属清退、新增 `clearAgentSessionBindings`）
  - `frontend/tests/m29-fe-501.test.ts`（覆盖 `W29-54-01..04`）
- **追加授权同步（人工 CTO `2026-12-29`「授权」）**：
  - `frontend/tests/m29-fe-001.test.tsx`：仅同步 2 处 `U3` 快捷测试块（拆分为独立任务/代次并走完整 `create → submit → WAITING_INPUT → resume` 流程，100% 保留 `U3` 覆盖并严格对齐 `W29-54-03`）。
- **台账更新**：`planning/ccr/CCR-037/APPROVAL.md`（登记 `TEST-SYNC-II` 2 文件同步授权）。
- **未修改**：`backend/app/agent/runner.py` 零改动；未改业务判断、Workspace 页面、Worker、Electron、持久化或线上协议。

## 验收矩阵（`W29-54-01` ～ `W29-54-04`）

| 编号 | 结果 | 摘要 |
|---|---|---|
| `W29-54-01` | PASS | `prepare` 严格限定 `1..6`：`[6]` 通过；`[7]`、重复 `[2,2]`、降序 `[3,1]`、小数 `[1.5]` 与提交 7 项均拒绝；空选 `selected_slots: []` 返回 `CANCELLED` 与 `[]`，不受 `audit` 120 上限影响 |
| `W29-54-02` | PASS | `audit` 提交 120 项后，分别验证 `[7]`、`[120]`、全量 `1..120` 在 `WAITING_INPUT` 与 `keep_pending` 完整往返（不把待核当选中）；`[121]`、重复 `[7,7]`、非整数 `[7.5]` 与提交 121 项均拒绝且不截断 |
| `W29-54-03` | PASS | 无绑定无槽 `RUNNING` GET 保留 `X-MC-Token`/`X-MC-Agent-Session`/`X-MC-Agent-Generation` 与 `no-store`，且不建立绑定；无绑定 `WAITING_INPUT`/`submit`/`resume` 全拒（零 HTTP 请求）；未提交槽号、票据轮换、槽号漂移（`[7,120]→[7]/[8]`）、错动作/错票、部分 `keep_pending`、非空取消/重选及 `prepare` 错回显全部拒绝 |
| `W29-54-04` | PASS | 同工作区 `v3(gen=1)→v4(gen=2)` 换版后迟到 `v3` `WAITING_INPUT` 被拒绝且不覆盖 `v4`；`DELETE`/取消/断连（`status=0`）/会话切换（`clearAgentSessionBindings`）按归属清退；仅开前端构建位或版本不匹配时 `isClientTaskAvailable`/`probe*` 返回不可用 |

## 实测命令与结果

1. `npm --prefix frontend run typecheck`：`EXIT=0`
2. `npm --prefix frontend test -- tests/m29-fe-501.test.ts tests/m28-fe-001.test.tsx tests/m29-fe-001.test.tsx tests/m29-fe-003.test.tsx`：`4 passed (4), 34 passed (34)`（`EXIT=0`）
3. `npm --prefix frontend test`（全量 110 文件 / 1,273 用例）：
   - 首轮：`108 passed | 2 failed (110)`、`1271 passed | 2 failed (1273)`（`tests/releaseReview.test.tsx` 与 `tests/wave27HistoryReview.test.tsx` 并发超时，与 `M29-FE-501` 无关）
   - 单独重跑该 2 文件：`2 passed (2), 12 passed (12)`（`EXIT=0`）
4. `npm --prefix frontend run build`（`build:renderer` + `build:electron`）：`EXIT=0`
5. `cp313-candidate\Scripts\python.exe -X utf8 tools/check-architecture.py`：`Architecture gate PASSED: 5 checked rule(s), 0 skipped, 0 violations.`
6. 已知上游环境差异（未越权修改 Batch I 文件）：
   - `tools/eval/w29_5/check_cases.py --mutations` 及 `pytest -q tools/test_w29_5_cases.py`（`2 failed, 2 passed`）在 Windows `core.autocrlf=true` 新检出工作树上报同一原因 `BINDING:cases_sha256_mismatch`（原文件按 CRLF 检出 SHA 为 `476f4f298542edff364a41695b19ebe3a8938e5d7a2846d0c8db2677bea8b14e`，将 `\r\n` 归一化为 `\n` 后 SHA 为 `71cf13b0658450d0a0ff63dd830443c507cbdf0009872d73e4a12f223f402bfe`，与 `expected.json` 字节级完全一致）。已登记供后续批次 / `.gitattributes` 跟进处理，未在本批越界修改 Batch I 产物。

## 环境与边界说明

- 本轮全部为 **jsdom + 合成夹具 / Mock fetch** 单元测试及本地构建校验，不代表真实 Electron 进程、真实声卡、真实云端 Key 或 `CCR-030 B3` 留出验证通过。

## 回退方案

- 回退本提交即可恢复 `api.ts`、`registry.ts`、`apiClient.ts`、`m29-fe-001.test.tsx` 与 `APPROVAL.md` 并移除 `m29-fe-501.test.ts`，回到 `M29-BE-501` 完成点（`59247ed`）。
