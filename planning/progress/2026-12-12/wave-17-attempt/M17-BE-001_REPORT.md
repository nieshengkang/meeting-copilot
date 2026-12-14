# M17-BE-001 解释尝试序号 `attempt`（后端，CCR-015）— 任务报告

- **Worktree / 分支**：`F:\chongwu\wt-wave-17` / `feat/wave-17-streaming-hit-anchor-version`
- **日期**：2026-12-12
- **契约依据**：[CCR-015](../../ccr/CCR-015-explain-attempt-and-reset.md)（已获人工 CTO 批准）；[Contract 04 §4.2 / §4.3](../../docs/04-api/04-Semantic-Explain-Ask-Overlay-Contract-v0.1.md)（主控已修订，本任务未再改 `docs/04-api/**`）
- 首轮改动已由主控提交（`481c3af` 等）；本次复审修复（H2，见 §6）已提交并推送（PR #103）；只改 Allowed Modules；未升 Schema、未加依赖、未加开关

## 1. 改动文件

| 文件 | 变更 |
|---|---|
| `backend/app/domain/explain/service.py` | +8 行：`_execute_explanation_with_fallback` 维护本次 run 的 `current_attempt`（`_run_attempt` 进入即 `+1`）；`explain.delta` / `explain.done` / 带 `segment_id` 的 `error` payload 增加 `attempt` |
| `backend/tests/test_explain_api_and_ws.py` | +329 行：2 个新测试 + 3 个既有测试补充 `attempt` 断言；新增 `_FailOnceTokenStreamLLMProvider` / `_AlwaysFailingTokenStreamLLMProvider` / `_CountingTokenStreamLLMProvider` 与 4 个辅助函数 |
| `e2e/test_m4_mvp_explain_ask_smoke.py` | +18 行：空知识库、带引用、简洁档位 regenerate 三处断言 `attempt`（delta 与 done 均为 1；regenerate 重新从 1 开始） |

## 2. 实现要点

- `attempt` 是**每次 explain run 的局部计数**（主模型 `1`，备用模型重试 `2`）；`regenerate` 触发新的 run，因此重新从 `1` 开始；同一 run 内单调递增。
- 计数在 `_run_attempt` 入口递增，所以主模型在推送部分增量后失败 / 触发 60 秒总兜底时，已推送的增量带 `1`，备用模型的增量带 `2`；`explain.done.attempt` 为成功那次，`error.attempt` 为最后一次尝试。
- 字段始终为 `int ≥ 1`；不新增 `explain.reset` 事件；四块结构、反幻觉铁律、详略档位、2 路并发与背压合并、REST 与 Schema 均未改动。

## 3. 测试命令与真实结果

环境：`F:\chongwu\meeting-copilot\backend\.venv\Scripts\python.exe`，workdir `F:\chongwu\wt-wave-17`。

| 检查 | 命令 | 结果 |
|---|---|---|
| 架构门禁 | `python tools/check-architecture.py` | **5/5 PASS，0 违规** |
| Issue 指定后端测试 | `pytest backend/tests/test_explain_api_and_ws.py -q` | **13 passed**（原 11 + 新增 2），8.56s |
| Issue 指定 E2E | `pytest e2e/test_m4_mvp_explain_ask_smoke.py -q -rs` | **4 passed**，0 skip，8.14s |
| 附加：后端全量 | `pytest backend/tests -q` | **300 passed**，113.14s（含其他 Worker 在途改动） |

### AC 对应证据

- **AC-1**（主→备 `1 → 2`、同 attempt 内按序）：`test_explain_attempt_increments_on_fallback_and_resets_on_regenerate` —— 主模型替身首次调用推送 1 条 `talk` 增量后抛错，备用模型成功；断言 `attempts[0] == 1`、`attempts[-1] == 2`、`attempts == sorted(attempts)`、`done.attempt == 2`、`done.used_fallback is True`。
- **AC-2**（全部失败时 `error` 带最后一次 attempt）：`test_explain_error_event_carries_last_attempt_when_all_attempts_fail` —— `error.attempt == 2`、无 `explain.done`、增量 attempt 序列 `[1, 2]`、`GET /segments` 状态为 `failed`。
- **AC-3**（regenerate 重新从 1）：同上测试的 regenerate 段（主模型第二次调用成功，全部增量与 `done` 的 attempt 均为 `1`、`used_fallback is False`）；另有生命周期测试与 e2e 简洁档位 regenerate 的 `attempt == 1` 断言。
- **AC-4**（字段可选 / 向后兼容）：后端在 mock、token-stream、备用、失败四条路径均发送 `int ≥ 1` 的 `attempt`（`_is_attempt_int` 断言，排除 `bool`）；「缺省视为 1」是前端兼容规则，由 `M17-FE-002` 承接。Contract 04 已由主控按 CCR-015 修订。

## 4. Mock / Real 边界

- **REAL**：真实 FastAPI 应用 + 真实 WS 事件流（TestClient）、真实跨进程 Python 子进程（e2e）。
- **MOCK / 替身**：LLM 为测试内非 Mock 替身（`is_mock=False`，按 token 吐字 / 抛错）与 Mock LLM；Embedding 为 Mock；ASR 为回放。
- **NOT_EXECUTED**：真实云端 LLM 的主备切换行为；真实桌面 UI 对 `attempt` 的消费（`M17-FE-002`）。

## 5. 遗留与风险

1. **同一段并发 regenerate**：旧 run 仍在流式时再次 regenerate，两次 run 各自从 `1` 计数，事件 `attempt` 可能交错不单调。属既有并发语义，契约未覆盖，本任务未处理。
2. **备用模型最多重试一次**，`attempt` 上界为 `2`（现状逻辑）。
3. **e2e 未覆盖主→备切换**：m4 共享 fixture 的默认设置没有 fallback profile，为避免改动共享设置未新增该场景；该路径由 TestClient 集成测试覆盖。
4. **前端尚未按 attempt 复位**（`M17-FE-002`）：在此之前主备切换仍会短暂重复，`explain.done` 覆盖后纠正。
5. `ask.delta` / `ask.done` 不带 `attempt`（不在本 Issue 范围）。

---

## 6. 复审修复（H2，2026-12-12）

**问题**（独立 Reviewer 复审）：regenerate 失败时后端走与首次解释相同的失败路径 `upsert_explanation(talk_md="", …, segment_status="failed")`，而 upsert 是 `ON CONFLICT DO UPDATE` → 已落库的上一版解释被清空并置 `failed`。前端「保留上一版」只在内存，重新 hydrate / 重启 / 切到历史回看后上一版解释不可恢复。

**修复**（`backend/app/domain/explain/service.py`）：全部尝试失败时先用 `get_segment` 读取既有 explanation：

- 既有 explanation **有内容**（regenerate 场景）→ **不再调用 `upsert_explanation`**：`talk / logic / relation / questions / content_md / citations / model / provider / feedback / is_mock / used_fallback / latency_ms / error_message` 全部保持原值，仅 `update_segment_status(segment_id, "done")` 恢复状态；仍通过带 `segment_id` 与 `attempt` 的 `error` 事件通知前端。
- 既有 explanation 为空或不存在（首次解释失败，或对已失败的空解释再次 regenerate）→ 保持现状：空解释 + `failed`。

**新增用例**

- `backend/tests/test_explain_api_and_ws.py::test_regenerate_failure_preserves_previous_explanation_and_restores_done`：先成功解释（attempt `1`）→ `feedback=1` → regenerate 触发主、备全部失败 → `error.attempt == 2`、无 `explain.done`、增量 attempt `[1, 2]` → `GET /segments` 状态 `done`，且 `sections / content_md / citations / model / provider / is_mock / used_fallback / latency_ms / feedback / verbosity / error_message` 与 regenerate 前逐项相等。
- 同文件首次失败用例补充断言：落库 sections 全为空 + `failed`（现状不变）。
- `e2e/test_m4_mvp_explain_ask_smoke.py::test_m4_regenerate_failure_preserves_previous_explanation`：真实子进程；把唯一 LLM profile 指向无运行时密钥的 provider 使 regenerate 真实失败（`finally` 还原设置）→ `error.attempt == 1`、无 `explain.done` → `GET /segments` 仍为 `done` 且解释逐字段不变。

**测试结果（2026-12-12，H2 修复后）**

| 检查 | 命令 | 结果 |
|---|---|---|
| 架构门禁 | `python tools/check-architecture.py` | **5/5 PASS，0 违规** |
| 后端 | `pytest backend/tests/test_explain_api_and_ws.py -q` | **14 passed**，6.20s |
| E2E | `pytest e2e/test_m4_mvp_explain_ask_smoke.py -q -rs` | **5 passed，0 skip**，5.57s |
| 附加：后端全量 | `pytest backend/tests -q` | **319 passed**，83.63s（含其他 Worker 在途改动） |

**遗留**：regenerate 失败后前端仍会收到 `error` 事件（`M17-FE-001` / `M17-FE-002` 的内存快照恢复上一版）；持久层现在同样保留上一版，刷新 / 重启 / 历史回看一致。若上一版本身是空解释（此前首次失败），再次 regenerate 失败仍为 `failed` + 空解释（不覆盖既有语义）。
