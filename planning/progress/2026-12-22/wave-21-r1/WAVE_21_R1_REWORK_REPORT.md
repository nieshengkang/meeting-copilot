# Wave 21-R1 返工记录（2026-12-22）

- **本轮返工命名：Wave 21-R1**
- 触发：2026-12-22 codex 核对 → 需返工
- 基线：`develop@f337d8e`（v1.12.2，Schema v7）· 未提交工作树 · 主控复验（非独立 Reviewer）
- 口径：本轮只做复核性返工与证据补齐，不新增产品规则、不改变契约/Schema/开关

## 1. 复核与整改（REVIEW_FINDINGS.md）

独立复核结论初判「修改后复审」，共 7 条（详见 [REVIEW_FINDINGS.md](REVIEW_FINDINGS.md)）。逐条处置：

| 编号 | 级别 | 结论 | 整改/证据 |
|---:|---:|---|---|
| R1-01 | High | 已修 | `retryReconnectSync` 的 `getCurrentMeeting` 失败后无 `meetingId` 时重试死路 → `retryContext` + 重走目标解析；新增用例，见 [m21-fe-004_rework.md](m21-fe-004_rework.md) |
| R1-02 | High | 已修 | `retryReconnectSync` 未复核当前会议 → 加 outcome 三守卫、进入新会话清 `reconnectSync`；新增「失败→切会→重试」用例 |
| R1-05 | Medium | 已修 | `mergeReconnectUtterances` 较短快照覆盖长文本 → 文本更长者胜、保留当前非空字段；新增用例 |
| R1-06 | Low | 已修 | 引用校验吞换行 → `_CLAUSE_SPLIT_RE` 加捕获组；新增 3 条多行用例，见 [m21-be-007_rework.md](m21-be-007_rework.md) |
| R1-03 | Medium | 已处置 | 四层超时常量清点为「实现层防挂死上限（非契约值，不作为验收依据）」，D1 预算仍 BLOCKED；见 [R1-03_TIMEOUT_DISPOSITION.md](R1-03_TIMEOUT_DISPOSITION.md) |
| R1-04 | Medium | 已处置 | 本目录新增 R1 全量复验原始输出（`R1_FULL_BACKEND.txt` 等 10 文件），见 [R1_VERIFICATION.md](R1_VERIFICATION.md) |
| R1-07 | Low | 已处置 | 三组早于本轮未跟踪目录列白名单外，不得计入候选；见 [CANDIDATE_SCOPE.md](CANDIDATE_SCOPE.md) |

## 2. 返工后总账（2026-12-22 16:46–16:52 重跑，原始输出见 [R1_VERIFICATION.md](R1_VERIFICATION.md)）

| 命令 | 退出码 | 结果 |
|---|---:|---|
| `python tools/check-architecture.py` | 0 | 5 checked / 0 skipped / 0 violations |
| `python -m unittest discover -s tools -p "test_*.py"` | 0 | Ran 47 tests OK（PYTHONUTF8=1） |
| `python -m pytest backend/tests -q -rs` | 0 | **593 passed**, 1 warning（142.64s） |
| `npm --prefix frontend test` | 0 | **65 files / 386 passed**（76.59s） |
| `python -m pytest e2e -q -rs` | 0 | **34 passed**（104.34s） |
| `npm --prefix frontend run typecheck` | 2 | 仅既有 M21-OPS-001 TS2307（electron-updater），无新增 |

前一轮 590/383 的旧数字已由本轮 593/386 取代（+3 backend +3 frontend 为 R1 回归用例）。

## 3. 本轮其他证据

- 四卡交付：M21-BE-007、M21-BE-009、M21-FE-004、M21-FE-007（原报告在 `wave-21/` 各目录）。
- `REVIEW_FINDINGS.md`、`m21-fe-004_rework.md`、`m21-be-007_rework.md`、`R1-03_TIMEOUT_DISPOSITION.md`、`R1_VERIFICATION.md`、`CANDIDATE_SCOPE.md` 及 `R1_FULL_*.txt`。
- `WORK_STATE.md` 已把 `CURRENT_PHASE` 记为 `WAVE_21_IN_PROGRESS / WAVE_21_R1_REWORK`、`STATE_VERSION 73.0`；`BOARD.md` 四卡状态已更新。

## 4. 未验证/边界（保持原状）

- D1–D6 未裁决涉界项仍 `BLOCKED`；实现层防挂死上限非契约值，不作为 AC 通过依据。
- 真实云端、真机、独立 Reviewer 复核 `NOT_EXECUTED`；以上为自动化自测，不是验收结论。
- 所有改动未 commit / 未 push，无候选 SHA。
