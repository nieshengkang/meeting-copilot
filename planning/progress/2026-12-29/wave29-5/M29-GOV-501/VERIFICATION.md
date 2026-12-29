# M29-GOV-501 验证与交付证据

- **日期**：`2026-12-29`
- **工作树 / 分支**：`F:/chongwu-projects/meeting-copilot-w29-5-b1`（`feat/wave29-5-batch1`）
- **基线提交**：
  - Wave 29 代码集成 `BASE`：`3a87cf3606f7b6cfb12085f9c3388bddae399afa`（PR #171，CI `8/8 PASS`）
  - 签审落盘 `HEAD`：`5f124b6afe7648ab0c46c3026bb439c6feb00525`（PR #172，CI `5/5` 适用项 `PASS`）
- **允许写入文件（严格 2 交付 + 本证据文档）**：
  - `planning/ccr/CCR-037/BASELINE.csv`（21 数据行，1-to-1 对齐 `FILES.csv`）
  - `planning/ccr/CCR-037/APPROVAL.md`（Stage 0/1 签审与基线冻结记录）
  - `planning/progress/2026-12-29/wave29-5/M29-GOV-501/VERIFICATION.md`

## 1. 验收逐条结果（`W29-51-01 .. W29-51-04`）

| 验收 ID | 测试场景（正/负例） | 实测结果 | 状态 |
|---|---|---|---|
| `W29-51-01` | 正例：`BATCH4_REVIEW.md` 签名 + Wave 29 `36/36 PASS` + `126` 格；负例 `51-01a` 移除签名、`51-01b` 将 1 项改回 `NOT_EXECUTED` | 正例 `errors=[]`；`51-01a` 报 `W29-51-01:missing_m29_qa_002_signature`；`51-01b` 报 `W29-51-01:w29_acceptance_incomplete:35/36` | **PASS** |
| `W29-51-02` | 正例：`BASE=3a87cf3`、14 新路径 `ABSENT`、7 共享文件 blob 与 `HEAD` 一致；负例 `51-02a` 换为 `576da37`、`51-02b` 篡改 `main.py` blob | `51-02a` 报 `W29-51-02:bad_base_sha:576da37...`；`51-02b` 报 `W29-51-02:blob_mismatch:backend/app/main.py` | **PASS** |
| `W29-51-03` | 正例：4 批、8 卡、32 条（每卡 4）、30 人时、21 唯一路径、22 映射、DAG 无环、`runner.py` 串行、`ISSUE_CATALOG` 0 碰撞；负例 `51-03a` 自环依赖、`51-03b` `BE-502/503` 并行写 `runner.py` | `51-03a` 报 `W29-51-03:dependency_cycle_detected`；`51-03b` 报 `W29-51-03:parallel_writer_conflict:backend/app/agent/runner.py:M29-BE-502<->M29-BE-503` | **PASS** |
| `W29-51-04` | 正例：`PLAN`、`T37-1～6`、`U`、`C`、`BASE`、`DEV-I` 均具签审人/日期/依据/指纹，未来阶段未提前放行；负例 `51-04a` 移除 `DEV-I`、`51-04b` 移除 `C` 签审人与指纹 | `51-04a` 报 `W29-51-04:missing_approval:DEV-I`；`51-04b` 报 `W29-51-04:incomplete_signature:C` | **PASS** |

## 2. 执行命令与退出码

- `git rev-parse HEAD` → `5f124b6afe7648ab0c46c3026bb439c6feb00525`（exit `0`）
- `git ls-tree -r HEAD -- backend/app/agent frontend/src/agent` → 完整记录（exit `0`）
- `python -X utf8 tools/check-architecture.py` → `PASSED: 5 checked rule(s), 0 skipped, 0 violations`（exit `0`）
- 内存 G0 正负例脚本（`python -X utf8 -`，零脚本落盘）→ `G0_ALL_CHECKS=PASS (positive 1/1, negative 8/8)`（exit `0`）

## 3. 差异、环境与回退

- **环境**：Windows PowerShell 5.1；`python`（G0 内存校验与架构门禁）。本卡零产品代码、零测试修改、零跳过项。
- **诚实边界**：仅完成治理基线冻结与合成 G0 校验，未执行任何产品运行时测试或真实留出评测。`DEV-II～IV`、`APP`、`MERGE`、`W30` 仍待审，`REAL`/`RELEASE` 不在本波。
- **回退**：仅撤回 `feat/wave29-5-batch1` 上本卡 3 个新增文件即可无损回退。
