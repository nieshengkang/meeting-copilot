# M29-BE-501 验证报告（统一装配注册表与路由分派）

- **工作树 / 分支**：`F:/chongwu-projects/meeting-copilot-w29-5-b2`（`feat/wave29-5-batch2`）
- **基线 / 签审前驱**：`origin/develop@432c1a5bfa5213da0cf8cbb4e2aa58f0d3f28de9`（PR #175）；Stage 2 签审提交 `466b3e3d455cb68c9078e9f74ba6b0c5b5e9795c`
- **白名单文件**：
  - `backend/app/agent/registry.py`（新增不可变 `AssembledTaskDescriptor`、`AssembledAgentRegistry`、`assemble_agent_registry`）
  - `backend/app/main.py`（限 Agent 启动装配：单点构建 `w28_registry` 并同时投影给 `AgentTaskRunner` 与 `AgentRoutesMiddleware`；`app.state.w28_agent_registry` 只读暴露）
  - `backend/app/api/routes_agent.py`（接受可选 `registry` 参数；`/capabilities` 与 `POST /tasks` 共用 `capabilities_payload`/`is_kind_available` 判定；`candidates`/`resume` 先查 `runner.get_task_kind(session_id, task_id)`，未归属或不存在统一返回 `404 NOT_FOUND`）
  - `backend/tests/test_m29_be_501.py`（覆盖 `W29-53-01..04`）
- **追加授权同步（人工 CTO `2026-12-29`「授权」）**：
  - `backend/tests/test_m28_be_003.py`：仅在 `test_w28_06_08_exception_with_secret_id_never_leaks` 与 `test_m03_unexpected_utterance_read_error_returns_500_without_leak` 中 `monkeypatch` `app.agent.prepare.probe_prepare_runtime` 返回 `True`，使无 `langgraph` 标准 CI 镜像下两项仓库异常脱敏测试仍能进入异常路径断言 `500 INTERNAL_ERROR`，不削弱 `W29-53-02` 的 `503` 门禁。
- **未修改**：`backend/app/agent/runner.py` 保持 `BASE` blob `75017204661f23662eed8ad810c46e9ed1419c53` 零改动；默认开关保持 `fail-closed`；零 Schema / 零 DB 迁移。

## 验收矩阵（`W29-53-01` ～ `W29-53-04`）

| 编号 | 结果 | 摘要 |
|---|---|---|
| `W29-53-01` | PASS | 通过真实 `create_app` 验证普通包（无注册表、子进程零 `registry`/`audit` 导入）、J4 互斥（`ConfigError`）、仅 W28（`w28.1`、不可变注册表、零 `audit` 导入、`kind=audit` 返回 `404`）、W29 候选（`w29.1`、`prepare` 与 `audit` 创建均为 `201`） |
| `W29-53-02` | PASS | 分别抽掉 `graph_factory`/`scope_verifier`/`candidate_verifier` 及 `runtime_probe` 返回 `False`/抛异常，`/capabilities` 与 `POST /tasks` 同步返回 `503 AGENT_UNAVAILABLE`（无 Mock 兜底）；未启用 `audit` 返回 `404 NOT_FOUND` |
| `W29-53-03` | PASS WITH NOTE | 真实 `KBService` + 合成 SQLite（含同库第 3 份未选哨兵文档 `doc_w29_sentinel`）实测：合法三方请求仅对 `doc_w29_v1`、`doc_w29_v3` 调用 `get_document_preview`，哨兵详情调用为 `0`；跨库、禁用库、同文档两角色全拒且响应零泄露；AST 检查 `routes_agent.py` 零 `sqlite3`/`app.db` 导入。（注：底层上游 `kb_repo.list_documents` 仍执行 `SELECT *`，属上游既有 `U2` 元数据投影限制，未在本卡越界改存储） |
| `W29-53-04` | PASS | 既有 `prepare` 任务提交 `audit` 载荷返回 `422 VALIDATION_ERROR` 且任务保持 `RUNNING`；异会话同 `task_id` 的 `GET`/`candidates`/`resume` 统一返回 `404 NOT_FOUND`，原所有者任务不受影响且可正常继续 |

## 实测命令与结果

1. 架构门禁：`cp313-candidate\Scripts\python.exe -X utf8 tools/check-architecture.py`
   - 结果：`Architecture gate PASSED: 5 checked rule(s), 0 skipped, 0 violations.`
2. `cp313-candidate`：`python -m pytest -q backend/tests/test_m29_be_501.py backend/tests/test_m28_be_003.py backend/tests/test_m29_be_001.py -rs`
   - 结果：`30 passed in 21.97s`（`EXIT=0`）
3. `cp311-candidate`：同上
   - 结果：`30 passed in 27.05s`（`EXIT=0`）
4. `backend/.venv`（无 `langgraph` 标准 CI 镜像）：同上
   - 结果：`25 passed, 5 skipped, 1 warning in 23.24s`（`EXIT=0`；5 个 skipped 均为显式需要可选 `langgraph` 的用例）

## 环境与边界说明

- 本轮全部为**本地隔离 SQLite + 合成夹具（`e2e/fixtures/w29`）**验证，不涉及真实用户库、真实声卡、真实云端 Key 或 `CCR-030 B3` 留出资料。
- 无 `langgraph` 环境下 `test_m29_be_501.py::test_w29_53_03` 直接调用从真实 `create_app` 装配出的 `audit` `scope_verifier` 验证哨兵零读；`cp311`/`cp313` 候选环境完整走通 HTTP `POST /tasks` → `201`。

## 回退方案

- 回退本提交即可恢复 `registry.py`、`main.py`、`routes_agent.py`、`test_m28_be_003.py` 并移除 `test_m29_be_501.py`，不影响 Batch I 资产与普通启动路径。
