# M29-BE-501 独立只读审查报告（`REVIEW.md`）

- **移交点**：`II → III`
- **工作树 / 分支**：`F:/chongwu-projects/meeting-copilot-w29-5-b2` / `feat/wave29-5-batch2`
- **被审提交**：`59247ed94d2fb6082f551bb2901f8c4232ca855e`（前驱：Stage 2 签审 `466b3e3d455cb68c9078e9f74ba6b0c5b5e9795c`，基线：`origin/develop@432c1a5bfa5213da0cf8cbb4e2aa58f0d3f28de9`）
- **审查结论**：**建议通过**（`Blocking 0 / High 0 / Medium 2 / Low 3`）
- **审查员**：`w29-5-b2-independent-reviewer`（只读子代理，无写权限；会话 `3cb92764-322a-42aa-b83f-9a61a13daacf`）

## 1. 授权与边界核查
- 白名单 4 文件（`registry.py`、`main.py` 325–475 行、`routes_agent.py`、`test_m29_be_501.py`）与追加授权测试同步 `TEST-SYNC-II`（`test_m28_be_003.py:1115-1193` 仅 2 处 `probe_prepare_runtime` mock，原有 `500` 与脱敏断言未削弱）均符合授权。
- 默认开关与 J4 互斥（`main.py:184-213`）保持 `fail-closed`。
- 主控实跑 Git 回执确认：`100644 blob 75017204661f23662eed8ad810c46e9ed1419c53  backend/app/agent/runner.py`（零改动）。

## 2. 逐项验收核验
- `W29-53-01`：**PASS（附 Low 说明）** — 不可变 `AssembledTaskDescriptor`/`AssembledAgentRegistry` 单点装配并投影给 Runner 与 Middleware，四构建模式覆盖完整。
- `W29-53-02`：**PASS（附 Medium `BE-M1`）** — 缺依赖/探测失败返 `503 AGENT_UNAVAILABLE`、未启用返 `404 NOT_FOUND`。
- `W29-53-03`：**PASS WITH NOTE（附 Medium `BE-M2`）** — `get_document_preview` 哨兵零读、零响应泄露、AST 零 `sqlite3`/`app.db`；上游 `kb_repo.list_documents` `SELECT *` 限制已在 `VERIFICATION.md` 如实收敛说明。
- `W29-53-04`：**PASS（附 Low `BE-L3`）** — `candidates`/`resume` 先查 `runner.get_task_kind` 再解析载荷，跨会话统一 `404`，错载荷返 `422` 不推进任务。

## 3. 发现清单
- **Blocking / High**：无（0）
- **Medium（2）**：
  - `BE-M1`：`capabilities_payload()` 按 `is_runtime_available()` 整组判定，`POST /tasks` 按 `_ensure_kind_available_or_raise(kind)` 单 kind 判定；建议后续确认统一整组拒绝或显式记录按 kind 独立降级。
  - `BE-M2`（上游既有 `U2` 限制，非本卡越界问题）：`kb_repo.list_documents` 仍 `SELECT *` 拉取同库哨兵列到内存后过滤；`VERIFICATION.md` 已同步精确表述为 `get_document_preview` 零读。
- **Low（3）**：
  - `BE-L1`：`scope.py` 对缺失 `is_mock` 字段静默回退 `False`（上游文件）。
  - `BE-L2`：`routes_agent.py` `POST /tasks` 在探测 `503` 前先做 `parse_create_payload`（未启用 `audit` 已正确先返 `404`）；无 `registry` 遗留兜底分支未调 `_runtime_probe()`。
  - `BE-L3`：`test_m29_be_501.py` 独立 J4 启动 `try/except` 容忍未预置夹具；`test_w29_53_04` 未额外补同会话 `prepare` 提交 `audit` resume 的 `422` 用例。

## 4. 主控实跑核对回执
- `git ls-tree HEAD backend/app/agent/runner.py`：`100644 blob 75017204661f23662eed8ad810c46e9ed1419c53  backend/app/agent/runner.py`
- `git diff --stat 432c1a5bfa5213da0cf8cbb4e2aa58f0d3f28de9..b4664748f253b1a31fc3cbbc3525ace21b9b99e4`：15 文件，`1916 insertions(+), 77 deletions(-)`，零越界文件；主工作区 `719b2b6e9f728c968ac45d76db1c480bcdc38eaa` 未触碰。

## 5. Round 2 增量复核结论（`d2fbead6ccfdd62715e3148e71b0fb56dda7faa3`）
- **复核结论**：**建议通过**（`Blocking 0 / High 0`；会话 `3cb92764-322a-42aa-b83f-9a61a13daacf`）。
- **`BE-M1`**：**已闭环**（`routes_agent.py:163` 统一校验 `is_runtime_available()`，与 `/capabilities` 完全对称；`test_m29_be_501.py:543-556` 已补 `prepare` `503` 断言）。
- **Windows CRLF**：**已闭环**（`check_cases.py:78` 与 `test_w29_5_cases.py:44` 计算 SHA-256 前 `.replace(b"\r\n", b"\n")`，`21/21` 变异与 `4 passed` 全绿）。
- 遗留非阻断项：`BE-M2`（上游既有 `kb_repo.list_documents` `SELECT *`）、`BE-L1..L3`。
