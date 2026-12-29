# M29-FE-501 独立只读审查报告（`REVIEW.md`）

- **移交点**：`II → III`
- **工作树 / 分支**：`F:/chongwu-projects/meeting-copilot-w29-5-b2` / `feat/wave29-5-batch2`
- **被审提交**：`b4664748f253b1a31fc3cbbc3525ace21b9b99e4`（前驱：`M29-BE-501` `59247ed94d2fb6082f551bb2901f8c4232ca855e`，基线：`origin/develop@432c1a5bfa5213da0cf8cbb4e2aa58f0d3f28de9`）
- **审查结论**：**建议通过**（`Blocking 0 / High 0 / Medium 1 / Low 4`）
- **审查员**：`w29-5-b2-independent-reviewer`（只读子代理，无写权限；会话 `3cb92764-322a-42aa-b83f-9a61a13daacf`）

## 1. 授权与边界核查
- 白名单 4 文件（`api.ts`、`registry.ts`、`apiClient.ts`、`m29-fe-501.test.ts`）与追加授权测试同步 `TEST-SYNC-II`（`m29-fe-001.test.tsx:475-660` 仅 2 处 `U3` 快捷块补全为完整流程并拆为独立任务/代次，原断言完整保留且更严）均符合授权。
- 双门控与 J4 `memoryBuild` 互斥保持完好；未改 Workspace、Worker、Electron、持久化或线上协议。

## 2. 逐项验收核验
- `W29-54-01`：**PASS** — `prepare` 严格锁 `1..6`，空选 `CANCELLED` + `[]`，不受 `audit` 120 上限影响。
- `W29-54-02`：**PASS** — `audit` 精准往返 `[7]`、`[120]`、全量 `1..120`，`[121]`/重复/非整数全拒零截断。
- `W29-54-03`：**PASS** — 无绑定 `submit`/`resume` 零 HTTP 拒绝；无绑定 `RUNNING` GET 保留鉴权头与 `no-store` 且不建绑定；首票子集、轮询全等防漂移、`keep_pending` 全等、取消/重选空数组全部严检。
- `W29-54-04`：**PASS（附 Medium `FE-M1`）** — `v3→v4` 迟到 GET 拒绝、释放/取消/断连/换会话按归属清退、双门控及版本错配拦截均生效。

## 3. 发现清单
- **Blocking / High**：无（0）
- **Medium（1）**：
  - `FE-M1`：`apiClient.ts:1334-1353,1416-1435` 中迟到低代 `createAgentTask` 响应仍会无条件写入 `agentTaskKinds`（建议后续按会话记录最高已见代次并跳过低代迟到回写）。
- **Low（4）**：
  - `FE-L1`：`submitAgentCandidates` 收到 `DONE` 时未先校验 `agentTaskKinds.get(key) === bound`。
  - `FE-L2`：`clearAgentBindingOnTerminalError` 未在 `401`/`503` 时主动清绑定。
  - `FE-L3`：`agentTaskKinds.size >= 256` FIFO 驱逐（驱逐后 fail-closed，无越权风险）。
  - `FE-L4`：`m29-fe-501.test.ts` 未显式反向断言另一会话在断连后仍可用，及 HTTP 路径无绑定终态 GET 不建绑定。

## 4. 上游环境差异评级（非本批引入）
- **Medium（环境/门禁层）**：Windows `core.autocrlf=true` 检出 `e2e/fixtures/w29_5/cases.json` 为 CRLF 导致 `tools/eval/w29_5/check_cases.py --mutations` / `tools/test_w29_5_cases.py` 报 `BINDING:cases_sha256_mismatch`（LF 字节 SHA-256 为 `71cf13b0658450d0a0ff63dd830443c507cbdf0009872d73e4a12f223f402bfe`，与 `expected.json` 一致）。建议独立授权补 `.gitattributes eol=lf` 或 LF 归一化哈希。

## 5. 主控实跑核对回执
- `git ls-tree HEAD backend/app/agent/runner.py`：`100644 blob 75017204661f23662eed8ad810c46e9ed1419c53  backend/app/agent/runner.py`
- `git diff --stat 432c1a5bfa5213da0cf8cbb4e2aa58f0d3f28de9..b4664748f253b1a31fc3cbbc3525ace21b9b99e4`：15 文件，`1916 insertions(+), 77 deletions(-)`，零越界文件；主工作区 `719b2b6e9f728c968ac45d76db1c480bcdc38eaa` 未触碰。

## 6. Round 2 增量复核结论（`d2fbead6ccfdd62715e3148e71b0fb56dda7faa3`）
- **复核结论**：**建议通过**（`Blocking 0 / High 0`；会话 `3cb92764-322a-42aa-b83f-9a61a13daacf`）。
- **`FE-M1` / `FE-L1` / `FE-L4`**：**均已闭环**（有界 `agentSessionMaxGen` 拦截迟到低代 `createAgentTask` 回写/覆写，`clearAgentSessionBindings` 同步清理；`submitAgentCandidates` `DONE` 增加身份守卫；`SESS_A` 断连后正向断言 `SESS_B` 仍可用）。
- **Windows CRLF**：**已闭环**（`check_cases.py:78` 与 `test_w29_5_cases.py:44` LF 归一化，`21/21` 变异与 `4 passed` 全绿）。
- 遗留非阻断项：`FE-L2`、`FE-L3`。
