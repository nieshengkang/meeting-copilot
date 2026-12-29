# M29-BE-502 验证报告（提取共用生命周期并先迁移 `prepare`）

- **工作树 / 分支**：`F:/chongwu-projects/meeting-copilot-w29-5-b3`（`feat/wave29-5-batch3`）
- **基线 / Stage 3 签审前驱**：`origin/develop@49619cdc2504ad59f9512c6f672391eeb81cac38`（PR #176）；Stage 3 `DEV-III` 签审提交 `a95de7ee8598c4774b5af2c2b21df895132b50a5`
- **白名单文件**：
  - `backend/app/agent/runner.py`（限域修改）
  - `backend/tests/test_m29_be_502.py`（新增，覆盖 `W29-55-01..04`）
- **共享文件 `runner.py` 串行交接指纹**：
  - **交接前（BASE）**：`75017204661f23662eed8ad810c46e9ed1419c53`
  - **首轮提交（BE-502 R1）**：`62447e6c5f6b01fdf37da3e7e2e4eefb5c84acc3`（独审发现 `B1/B2/H1/H2/M1-M5`）
  - **二轮提交（BE-502 R2）**：`90e96dbf67fd2e86729a42d6b46bd863e4ea33a3`（独审确认首轮全部闭环，新增 `R2-H1/R2-H2/R2-L1/R2-L5`）
  - **交接后（BE-502 R3）**：`1be510390cdf52b3fba499ba06d59ef002b31b29`
- **迁移边界**：仅迁移 `prepare`（`create_task`、`submit_candidates`、`resume_task`）至私有共用操作 `_execute_create`、`_execute_submit`、`_execute_resume`；`audit`（`create_audit_task`、`submit_audit_candidates`、`resume_audit_task`）保持原路径并共享同一 `_lock`、`_tasks`、`_dedup`、`_session_max_gen`、静默清退与清理失败守卫。
- **未修改**：`prepare.py`、`audit.py`、`state.py`、`scope.py`、`registry.py`、`routes_agent.py`、`main.py`、前端、音频与所有既有测试文件均零改动。

## 核心改动摘要
1. **静默保留期清退与 `C4` 会话最高代次索引清理**（`U4` / `W295-C35`）：新增 `retention_timer`、`_on_retention_timeout`、`_arm_retention_or_purge_single_locked` 及只读诊断属性 `session_index_count` / `active_timer_count`；记录过期清除后自动移除空闲 `_session_max_gen[session_id]`，无需后续请求或重启。
2. **确定性清理结果守卫**：`_run_cleanup_sync` 与 `_finalize_pending_cleanups` 返回 `bool`；高代替换必须先完成旧任务 `aclose()`（失败则停用 `503`，不创建新任务、不发 `201`）；`DONE` / `CANCELLED` 仅在清理成功后才发布。
3. **图调用主动限时取消**（`U4` / `W295-C33`）：新增 `_call_graph_bounded` 通过 `asyncio.wait_for` 严格按剩余主动预算中止挂起 `graph.start()` / `graph.resume()`，抛出 `504 AGENT_TIMEOUT` 并转为 `EXPIRED`。

## 验收矩阵（`W29-55-01` ～ `W29-55-04`）

| 编号 | 结果 | 摘要 |
|---|---|---|
| `W29-55-01` | PASS | 并发同参 `create_task` 命中复读屏障仅占 1 槽并返回同一 `task_id`；提交后重放与同键异参均返 `409 AGENT_CONFLICT` 且原任务不受影响 |
| `W29-55-02` | PASS | 空候选直出 `DONE`（清理一次）；6 候选重复 GET 票据不变且 `remaining_ms` 递减，仅一次 `resume(1, 6)` 成功，二次重放 `409`；空选取消不复读来源；终态 GET 无票无槽号 |
| `W29-55-03` | PASS | 复读屏障并发 `resume` 至多一次认领；屏障内插取消双阻 `409`；高代替换阻塞旧 `aclose()` 时占位不释放且不发新 `201`，旧清理失败则 `503` 停用且不新建；两会话占满全局配额下 C 会话 `429` 且互不影响 |
| `W29-55-04` | PASS | `30s` 主动、`120s` 等待（轮询不续期）边界精准；挂起 `graph.start()` / `graph.resume()` 被主动中止并返 `504 AGENT_TIMEOUT`（终态 GET `200 EXPIRED` 无票无结果）；静默保留期结束后 `retained_count == dedup_count == session_index_count == active_timer_count == 0`，旧任务 GET `404` |

## 实测命令与结果（Round 2 发现修复后）

1. 架构门禁：`cp313-candidate\Scripts\python.exe tools/check-architecture.py`
   - 结果：`Architecture gate PASSED: 5 checked rule(s), 0 skipped, 0 violations.`
2. `cp313-candidate`：`python -m pytest -q backend/tests/test_m29_be_502.py backend/tests/test_m28_be_002.py backend/tests/test_m28_be_003.py backend/tests/test_m29_be_001.py -rs`
   - 结果：`49 passed in 12.88s`（`EXIT=0`）
3. `cp311-candidate`：同上
   - 结果：`49 passed in 16.17s`（`EXIT=0`）
4. `backend/.venv`（无 `langgraph` 标准 CI 镜像）：同上
   - 结果：`44 passed, 5 skipped, 1 warning in 9.58s`（`EXIT=0`；5 个 skipped 均为显式需要可选 `langgraph`）

## Round 2 独审闭环摘要（`R2-H1/R2-H2/R2-L1/R2-L5`）
- `R2-H1`：`_execute_create` 将 `cur_replace = self._pending_replace_sessions.get(session_id)` 检查前移至 `self._prune_locked(now_ms)` 之前，避免走 `wait_replace_ev` 分支时丢弃 `to_cleanup`。
- `R2-H2`：`_run_cleanup_sync` 对 `await graph.aclose()` 增加 `except asyncio.CancelledError:`，零 `await` 同步置 `cleanup_in_flight=False`、`cleanup_failed=True`、`if active_slot_kind is None: active_slot_kind="running"`、`_disabled=True`、`_failure_counts["cleanup_failed"]+=1`、`cleanup_done.set()` 后重抛 `CancelledError`。
- `R2-L1`：`_execute_create` 的 `finally:` 移除 `async with self._lock:`，改为同步弹出 `_pending_replace_sessions` 并 `holding_replace_ev.set()`。
- `R2-L5`：移除 `test_m29_be_502.py` 中未使用的 `t2`/`st2` 变量，并新增 `test_r2_h1_wait_replace_does_not_drop_other_expired_task` 与 `test_r2_h2_cleanup_cancelled_error_never_deadlocks_and_fails_closed`。

## Round 1 独审闭环摘要（`B1/B2/H1/H2/M1-M5/L2-L4`）
- `B1`：`_run_cleanup_sync` 改为 single-flight（`cleanup_in_flight` + `cleanup_done` Event），并发清理等待并保留真实失败结果与占位。
- `B2`：新增定向 `_purge_single_record_locked` / `_arm_retention_or_purge_single_locked`，不再调用 `_prune_locked` 丢弃其他过期任务。
- `H1` + `M3`：`_execute_create` 等待同会话所有未清理完毕的终态任务，并通过 `_pending_replace_sessions` 预留槽位防止跨会话抢槽。
- `H2`：`graph_factory` 后若遇取消/终态且槽位已清空，重新恢复 `active_slot_kind="running"` 并取消 `retention_timer` 再清理，确保清理失败保槽（`prepare` 与 `audit` 两处同步修复）。
- `M1` + `L2`：`_on_retention_timeout` / `_on_op_timeout` / `_on_wait_timeout` 早醒时重新武装定时器。
- `M2`：`new_rec` 在 `CREATED` 状态即挂 `op_timer`；`_execute_create`/`_execute_submit`/`_execute_resume` 捕获 `CancelledError` 立即终态化并 shielded cleanup。
- `M4` / `L3` / `L4`：`create_error` 移入锁内仅当终态转移成功时写入；`_execute_resume` Phase 1 后检查 `clean_ok`；`create_task` 校验 `isinstance(scope, PrepareScopeRef)`。
- `M5`：`test_m29_be_502.py` 补充上述全部定向竞态测试及可控时钟 `resume 30s -1ms/0ms` 精确边界。

## 环境与边界说明
- 本轮全部为**本地合成时钟 / 可控屏障 / 测试替身图**验证，不代表真实声卡、真实云端 Key 或 `CCR-030 B3` 留出资料验收。

## 回退方案
- 回退本提交即可使 `runner.py` 恢复至 `75017204661f23662eed8ad810c46e9ed1419c53` 并移除 `test_m29_be_502.py`。
