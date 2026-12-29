# M29-BE-503 验证报告（类型化 `audit` 适配器迁移与统一运行器）

- **工作树 / 分支**：`F:/chongwu-projects/meeting-copilot-w29-5-b3`（`feat/wave29-5-batch3`）
- **前置交接**：`M29-BE-502` Round 3 独审 **`建议通过`**（归档提交 `efe49cbca43fb978e95f82b94b91163771b80e91`）
- **白名单文件**：
  - `backend/app/agent/runner.py`（限域修改；R1 较 `BE-502` 为 `+142 / -555` 净减 `413` 行，R2 追加 `M1/M2` 守卫）
  - `backend/tests/test_m29_be_503.py`（新增，覆盖 `W29-56-01..04`、真实 `AuditGraphSession` 冒烟、懒加载隔离与 `R2-L2`）
- **共享文件 `runner.py` 串行交接指纹**：
  - **BASE（`origin/develop@49619cd` / Stage 3 `a95de7e`）**：`75017204661f23662eed8ad810c46e9ed1419c53`
  - **BE-502 PASS（`2d22512` / `efe49cb`）**：`1be510390cdf52b3fba499ba06d59ef002b31b29`
  - **BE-503 R1（`9d61629`）**：`db91ad78c0bffd3898fdf8a2584037ca08d4e284`（独审 `有条件通过`：`M1/M2/M3`）
  - **BE-503 R2（本提交）**：`aeb93ee0de091f888ce10e6d4e95d227180ff0ee`
- **未修改**：`prepare.py`、`audit.py`、`state.py`、`scope.py`、`registry.py`、`routes_agent.py`、`main.py`、前端、音频与所有既有测试文件均零改动。

## 核心改动摘要
1. **类型化 `audit` 适配器（消除 `start_fn: Any = graph.start`）**：新增冻结 `@dataclass(frozen=True) _AuditStartPayload`、`AuditGraphHandle(Protocol)`、`AuditGraphFactory` 及约束泛型 `_GraphT` / `_ResumeResT`；`_TaskRecord.graph` 显式收窄为 `GraphHandle | AuditGraphHandle | None`，公共生命周期零任意字典透传。
2. **三入口薄封装迁移**：`create_audit_task`、`submit_audit_candidates`、`resume_audit_task` 全部委托至共用 `_execute_create`、`_execute_submit`、`_execute_resume`；保留 `_require_audit_ready()` 之后的延迟导入 `from app.agent.audit import VERDICT_VERIFIED, classify_verdict_code`。
3. **清理冗余与备忘闭环**：删除原 `audit` 重复协调逻辑与死代码 `_schedule_cleanup`（`R2-L4`）；`_execute_submit` 的 `candidate_verify_fn` 补齐 `except asyncio.CancelledError:` 对称即时终态化与 shielded cleanup（`R2-L2`）。`_execute_resume` 认领前 `scope_verifier` 遇 `CancelledError` 故意不取消 `WAITING_INPUT`，保留未认领票据。

## 保留的 `prepare` vs `audit` 必要差异表

| 维度 | `prepare` | `audit` | 原因 |
|---|---|---|---|
| `scope` 类型与指纹 | `PrepareScopeRef`（5 元组） | `AuditScopeRef`（10 元组含 `kb_id`、双文档、会议） | 不同授权来源范围 |
| 空候选提交 | `allow_direct_done=not slots`（直达 `DONE`） | `items` 为空拒 `422`；仅全证实 `all_clean=True` 允许直达 `DONE` | 反幻觉与 `C3` 契约 |
| 等待槽回退 | `fallback_wait_slots=slots` | `fallback_wait_slots=()`（空 `out_slots` 报 `500`） | 禁将空待核当合法挂起 |
| 摘要不匹配错误码 | `409 AGENT_CONFLICT`（`mismatch_snapshot_stale=False`） | `409 AGENT_STALE`（`mismatch_snapshot_stale=True`；同摘要错代次仍 `409 AGENT_CONFLICT`） | `C2` 既签契约 |
| 恢复动作与即时取消 | `selected_slots`（空选即时取消） | `reselect` / `cancel` 即时取消（0 复读）；`keep_pending` 复读三方并精确回显 `pending_slots` | 人审语义差异 |
| 图启动载荷 | `slots` + `generation` | `_AuditStartPayload`（含分类码、缺口、六维完整性、弱线索计数） | 严防客户端伪造 `verified` |

## 清理失败与超时处理（`U4` / `W295-C33` / `W295-C35`）
- **图调用主动中止**：`audit` 的 `graph.start()` 与 `graph.resume()` 现已通过 `_call_graph_bounded` 在 `op_timeout_ms` 预算内主动取消并返 `504 AGENT_TIMEOUT`（终态 `GET` 返 `200 EXPIRED` 且无 `pause_id`/`slots`）。
- **清理失败守卫（含 `M1` / `M2` 闭环）**：`aclose()` 返回 `False`、抛异常或遭 `CancelledError` 均通过单飞 `_run_cleanup_sync` 置 `cleanup_failed=True`、将 `DONE` 改写为 `FAILED`、保留槽位占用、置 `_disabled=True`、累加 `cleanup_failed` 计数，对外仅返安全文案 `503 AGENT_UNAVAILABLE`（零正文/异常泄露）；`get_status` 在 `DONE` 且 `cleanup_failed` 时返 `FAILED`、在 `DONE` 且 `cleanup_in_flight or graph is not None` 时返 `RUNNING`（绝不提前或错误发布 `DONE`）；`_execute_create` 与 `_execute_submit` 均无条件检查 `_finalize_pending_cleanups(to_cleanup)` 返回值及锁内 `_disabled / _shutting_down` 状态，禁止在清理失败后继续创建/建图/启动。
- **静默清退**：混合 `prepare` + `audit` 终态记录在保留期结束后通过 `retention_timer` 自动清退任务、去重键与空闲 `_session_max_gen` 索引。

## 验收矩阵（`W29-56-01` ～ `W29-56-04`）

| 编号 | 结果 | 摘要 |
|---|---|---|
| `W29-56-01` | PASS | 全证实直达 `DONE`（`close_calls == 1`）；缺维报证实、带缺口报证实、冲突均重分类入 `WAITING_INPUT`；弱线索 `3` 通过、`4` 拒 `422`；空候选拒 `422`；`cp313`/`cp311` 通过真实 `AuditGraphSession` 冒烟（`backend/.venv` 因无可选 `langgraph` 按预期 skip） |
| `W29-56-02` | PASS | `keep_pending` 精确返回原 `pending_slots`；来源变更/摘要不匹配返 `409 AGENT_STALE` 且终态 `STALE`（同摘要错代次返 `409 AGENT_CONFLICT`）；`reselect`/`cancel` 返回 `CANCELLED`、`pending_slots=()` 且 `0` 复读；非法动作拒 `422` |
| `W29-56-03` | PASS | `prepare`+`audit` 共享去重、代次高水位、替换屏障与全局配额（无跨类型翻倍）；跨类型同键/同代返 `409`；跨类型误用 `submit`/`resume` 返 `422`；高代替换等待旧 `aclose()` 且不扰动其他会话；恢复遇 `429 AGENT_CAPACITY` 不耗票、不续期（放开后原票成功） |
| `W29-56-04` | PASS | 挂起 `start`/`resume` 主动中止返 `504 AGENT_TIMEOUT`；`aclose` 返回 `False`/抛错返 `503` 停用且保槽、无正文泄露；成功样本清理一次；混合静默 `C4` 清退归零；`audit_enabled=False` 独立子进程验证返 `404` 且零导入 `app.agent.audit`；`R2-L2` 取消候选校验即时转 `CANCELLED` 归零占位 |

## 实测命令与结果（Round 1 发现 `M1/M2/M3` 修复后）

1. 架构门禁：`cp313-candidate\Scripts\python.exe tools/check-architecture.py`
   - 结果：`Architecture gate PASSED: 5 checked rule(s), 0 skipped, 0 violations.`
2. `cp313-candidate`
   - 必测（`test_m29_be_503.py test_m29_be_502.py test_m29_be_001.py test_m28_be_002.py`）：`38 passed in 10.71s`
   - 回归（`test_m28_be_003.py test_m29_be_501.py`）：`21 passed in 10.42s`
3. `cp311-candidate`
   - 必测：`38 passed in 12.02s`
   - 回归：`21 passed in 13.19s`
4. `backend/.venv`（无 `langgraph` CI 镜像）
   - 必测：`34 passed, 4 skipped, 1 warning in 8.74s`（4 skipped 均为显式需要可选 `langgraph`）
   - 回归：`19 passed, 2 skipped, 1 warning in 9.64s`（2 skipped 均为显式需要可选 `langgraph`）
5. `eval` 门禁：`tools/eval/w29_5/check_cases.py --mutations`
   - 结果：`w29_5 check_cases: PASS (errors=0)`；`w29_5 mutations: 21/21 detected (PASS)`
6. 工具测试：`pytest -q tools/test_w29_5_cases.py`
   - 结果：`4 passed in 7.56s`

## Round 1 独审闭环摘要（`M1/M2/M3`）
- `M1`：`_run_cleanup_sync` 在 `CancelledError` 与 `not ok` 分支下同步将 `TaskState.DONE` 改写为 `TaskState.FAILED`；`get_status` 在 `DONE and cleanup_failed` 时返 `FAILED`、在 `DONE and (cleanup_in_flight or graph is not None)` 时返 `RUNNING`。
- `M2`：`_execute_create` 无条件检查 `_finalize_pending_cleanups(to_cleanup)` 返回值（失败时终态化 `new_rec` 并唤醒 `create_done` 后抛 `503`），并在 `scope_verifier` 后锁内复检 `_disabled/_shutting_down`；`_execute_submit` 检查 `clean_ok`（失败时终态化 `rec` 并清理后抛 `503`），并在 `graph_factory` 后锁内复检 `_disabled/_shutting_down`（附着并清理新图、保槽、抛 `503`）。
- `M3`：`test_m29_be_503.py` 补齐 `weak_clue_count=4` 未建图断言、恶意图 `all_clean=False` 返 `DONE` 与空 `out_slots=()` 报 `500`、`submit_audit_candidates` 摘要/代次错误码、`fail_stale` `resume_calls==0`、`reselect`/`cancel` `close_calls==1`、跨类型 `submit_candidates` `422`、反向 `prepare` 替换 `audit`、`submit(all_clean=True)` 与 `resume(keep_pending/cancel)` 清理失败后 `get_status()`/计数器/零泄露、在途 `DONE` `GET=="RUNNING"`、`M2` 跨会话过期清理失败阻断 `create`/`submit` 以及非空懒加载入参。

## 环境与边界说明
- 除 `cp313`/`cp311` 上真实 `AuditGraphSession`（`langgraph` + `InMemorySaver`）冒烟外，其余并发/故障/超时用例均采用**本地可控替身图与合成时钟**，不代表真实声卡、真实云端 Key 或 `CCR-030 B3` 留出资料验收。

## 回退方案
- 仅回退本提交即可恢复至 `M29-BE-502` 交接基线（`efe49cb`，`runner.py` blob `1be510390cdf52b3fba499ba06d59ef002b31b29`）并移除 `test_m29_be_503.py`。
