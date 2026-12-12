# Wave 17 验收报告（2026-12-12）

- **范围**：`M17-FE-001` / `M17-BE-001` / `M17-FE-002` / `M17-BE-002` / `M17-BE-003` / `M17-BE-004` / `M17-QA-001` / `M17-QA-002`
- **分支 / worktree**：`feat/wave-17-streaming-hit-anchor-version` @ `F:\chongwu\wt-wave-17`（基于 `develop` `1ced4d0` + 规划与裁决 `33c914f`）；**未 commit / 未 push**
- **裁决与契约**：`CCR-015` / `CCR-016` / `OD-038` 已获人工 CTO 批准；Contract 04 §1.2 / §4.2 / §4.3 / §6 与 Contract 02 §2.4 / §5 已修订；零 SQLite Schema 迁移、零新增第三方依赖
- **不在本波**：真机与真实 Key 验收（`M17-QA-003`，BACKLOG）

---

## 1. 全量门禁（2026-12-12，本机实测，Python 3.13.14 / Node 22）

| 检查 | 命令 | 结果 |
|---|---|---|
| 架构门禁 | `python tools/check-architecture.py` | **5/5 PASS，0 违规** |
| 门禁与评测单测 | `python -m unittest discover -s tools -p "test_*.py"` | **45 tests OK** |
| 后端 | `pytest backend/tests -q` | **318 passed**（基线 293 + 本波 25） |
| 契约冒烟 | `pytest e2e -q -rs` | **30 passed，0 skip** |
| 前端类型 | `npm --prefix frontend run typecheck` | **PASS** |
| 前端单测 | `npm --prefix frontend test` | **50 files / 237 passed，0 failed** |
| 前端构建 | `npm --prefix frontend run build` | **PASS** |
| PyInstaller 冻结后端真冒烟 | `python -m PyInstaller …` + `scripts/smoke_frozen_backend.py` | **12/12 PASS**（新增导出项） |

## 2. 逐 Issue 结论

| Issue | 结论 | 证据 |
|---|---|---|
| `M17-FE-001` 流式解释失败态 | `DONE` | [M17-FE-001_REPORT.md](../wave-17-streaming-failure-state/M17-FE-001_REPORT.md) |
| `M17-BE-001` 解释尝试序号 `attempt` | `DONE` | [M17-BE-001_REPORT.md](../wave-17-attempt/M17-BE-001_REPORT.md) |
| `M17-FE-002` 前端按 attempt 复位 | `DONE` | [M17-FE-002_REPORT.md](../wave-17-streaming-failure-state/M17-FE-002_REPORT.md) |
| `M17-BE-002` 无命中「有效命中」判定 | `DONE`（**AC-1 未达成**，见 §4） | [M17-BE-002_REPORT.md](../wave-17-effective-hit/M17-BE-002_REPORT.md) |
| `M17-BE-003` 腾讯 ASR 时间锚点 | `DONE` | [M17-BE-003_REPORT.md](../wave-17-tencent-anchor/M17-BE-003_REPORT.md) |
| `M17-BE-004` 版本感知检索 | `DONE` | [M17-BE-004_REPORT.md](../wave-17-version-aware/M17-BE-004_REPORT.md) |
| `M17-QA-001` 冻结冒烟第 12 项 | `DONE` | 本报告 §1 |
| `M17-QA-002` 全量门禁与归档 | `DONE` | 本报告 |

## 3. 关键结果

- **失败态与复位**：首次解释失败清空半截正文并显示失败态；regenerate 失败保留上一版、进行中不拼接；主备切换按 `attempt` 复位，不再重复。
- **有效命中（CCR-016）**：词法分支泄漏 `6/6 → 0/6`；整体 `no_hit` 泄漏率 `1.000 → 0.667`（剩余 4 条为 Mock Embedding 伪相似度 ≥ 0.28 的仅向量泄漏）；recall@1/@3/@5 = 0.688 / 0.925 / 0.963、MRR 0.851，与基线一致。
- **版本感知（OD-038）**：recall@1 `0.688 → 0.738`、MRR `0.851 → 0.884`、期望版本排第 1 `0.875 → 0.925`；权重两档（显式版本 `1.15 / 0.85`，未提版本 `1.005 / 0.995` 仅破近邻并列）。
- **腾讯时间锚点**：重连后时间不回退（`1000–1080 → 1080–1200`）、pause → resume 重锚、缓冲溢出后以首个存活帧锚定；不传 `timeline_ms` 时行为不变。
- **冻结冒烟 12/12**：新增「转写 `srt/vtt/txt/md` + 纪要 `md/docx/html` + 无 Token `401`」。

## 4. 未达成与待裁决

- **`M17-BE-002` AC-1（`no_hit` 泄漏率 0）未达成**：词法泄漏已归零；剩余 4 条为 Mock Embedding 下的仅向量泄漏。要在 Mock 下归零须改规则（向量分支需伴随词法重叠，或提高 `θ_v`），属新裁决；真实 Embedding 下的 `θ_v` 标定在 `M17-QA-003`。已登记 `OD-040`。

## 5. Mock / Real 边界（Anti-Fake）

- **REAL**：真实 FastAPI 应用与跨进程子进程、真实 SQLite + LanceDB + BM25/RRF、冻结 PyInstaller 后端 12 项冒烟、真实前端构建。
- **MOCK / 替身**：LLM（Mock 与测试内替身）、64 维 Embedding、ASR（回放 / 假 WS）；前端 Vitest 为 jsdom + mock 事件。
- **NOT_EXECUTED**：真实云端 LLM / Embedding / 腾讯 ASR 链路、真实 Windows 声卡、Electron 桌面真机。

## 6. 遗留与风险

1. 腾讯引擎时间语义为假设，跨突发迟到结果按最新锚点映射（偏差 = 突发间隔）；通用分段映射留后续。
2. 同一段并发 regenerate 时两次 run 的 `attempt` 各自从 1 开始，事件可能交错（既有并发语义）。
3. regenerate 失败提示为瞬态（刷新后消失）；WS `error` 与 regenerate HTTP 抛错同时到达的极端时序可能清空已恢复解释。
4. 版本权重在 46 条合成样本 + Mock Embedding 上标定，真实 Embedding 下建议复核。
5. `tools/test_retrieval_eval.py` 依赖后端的用例在未安装后端的 CI job 上 skip。
6. `v101SettingsUxAndDashScope.test.tsx` 在并行负载下偶发超时（单独跑与无并行全量均通过）。

## 7. 回滚

- 全部改动未提交，可按 Issue 独立 revert；无 Schema / 数据迁移。
- 放弃本波：`git worktree remove ..\wt-wave-17 --force`（未提交改动会丢失；先移除 `frontend\node_modules` 联接）。
