# Wave 17 验收报告（2026-12-12，复审修复后）

- **范围**：`M17-FE-001` / `M17-BE-001` / `M17-FE-002` / `M17-BE-002` / `M17-BE-003` / `M17-BE-004` / `M17-QA-001` / `M17-QA-002`
- **分支 / worktree**：`feat/wave-17-streaming-hit-anchor-version` @ `F:\chongwu\wt-wave-17`（基于 `develop` `1ced4d0` + 规划与裁决）；**已推送并开 PR #103**（首轮 CI 8/8 全绿）
- **裁决与契约**：`CCR-015` / `CCR-016` / `OD-038` 已获人工 CTO 批准；`CCR-017`（词法门槛随查询长度伸缩）为草案、待裁决（`OD-040`）；零 SQLite Schema 迁移、零新增第三方依赖
- **不在本波**：真机与真实 Key 验收（`M17-QA-003`，BACKLOG）

---

## 1. 全量门禁（复审修复后，2026-12-12 本机实测）

| 检查 | 命令 | 结果 |
|---|---|---|
| 架构门禁 | `python tools/check-architecture.py` | **5/5 PASS，0 违规** |
| 门禁与评测单测 | `python -m unittest discover -s tools -p "test_*.py"` | **47 tests OK** |
| 后端 | `pytest backend/tests -q` | **321 passed** |
| 契约冒烟 | `pytest e2e -q -rs` | **31 passed，0 skip** |
| 前端类型 | `npm --prefix frontend run typecheck` | **PASS** |
| 前端单测 | `npm --prefix frontend test` | **51 files / 245 passed，0 failed** |
| 前端构建 | `npm --prefix frontend run build` | **PASS** |
| PyInstaller 冻结后端真冒烟 | `python -m PyInstaller …` + `scripts/smoke_frozen_backend.py` | **12/12 PASS**（导出项耗时 `0.76s`） |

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

- **失败态与复位**：首次解释失败清空半截正文并显示失败态（主窗口与悬浮窗）；regenerate 失败保留上一版（前端内存 + **后端已落库**，hydrate / 重启 / 历史回看后仍在）；按 `attempt` 复位（仅 `attempt >` 已记录值时清空，陈旧 delta 忽略）。
- **有效命中（CCR-016）**：短问句 `no_hit` 泄漏 `0.667`（词法 0 / 仅向量 4）；转写风格 `no_hit` 泄漏 `1.000`（词法 5 / 仅向量 1）；可回答类 recall@1/@3/@5 = `0.738 / 0.925 / 0.963`、MRR `0.884`，与基线一致。
- **版本感知（OD-038）**：期望版本排第 1 `0.875 → 0.925`；权重两档（显式 `1.15 / 0.85`，未提版本 `1.005 / 0.995`）。
- **腾讯时间锚点**：重连 / 恢复 / 缓冲补发后时间不回退、不漂移（含「重连中 `pause → resume`」路径）。
- **冻结冒烟 12/12**：新增「转写 `srt/vtt/txt/md` + 纪要 `md/docx/html` + 无 Token `401`」，耗时 `0.76s`。

## 4. 未达成与待裁决

- **`M17-BE-002` AC-1（`no_hit` 泄漏率 0）未达成**：固定门槛 `N = 2` 只对短问句成立；转写风格长句（解释链路的真实查询形态）仍有 5/6 词法泄漏。要闭合需 `CCR-017`（门槛随实词数伸缩）或真实 Embedding 标定 `θ_v`（`M17-QA-003`）。已登记 `OD-040`。

## 5. Mock / Real 边界（Anti-Fake）

- **REAL**：真实 FastAPI 应用与跨进程子进程、真实 SQLite + LanceDB + BM25/RRF、冻结 PyInstaller 后端 12 项冒烟、真实前端构建。
- **MOCK / 替身**：LLM（Mock 与测试内替身）、64 维 Embedding、ASR（回放 / 假 WS）；前端 Vitest 为 jsdom + mock 事件。
- **NOT_EXECUTED**：真实云端 LLM / Embedding / 腾讯 ASR 链路、真实 Windows 声卡、Electron 桌面真机。

## 6. 遗留与风险

1. 腾讯跨突发迟到结果按最新锚点映射（偏差 = 突发间隔）；补发与新帧交错时有瞬时偏差；真实腾讯链路 `NOT_EXECUTED`。
2. 同一段并发 regenerate 时两次 run 的 `attempt` 各自从 1 开始（既有并发语义）。
3. regenerate 失败提示为瞬态（刷新后消失）；上一版解释已持久化保留。
4. 悬浮窗失败态为最小实现（无「原句」折叠）。
5. 版本权重在 52 条合成样本 + Mock Embedding 上标定，真实 Embedding 下建议复核。
6. `tools/test_retrieval_eval.py` 依赖后端的用例在未安装后端的 CI job 上 skip。
7. 前端 `v101SettingsUxAndDashScope` / `m5HistoryPage` 在并行负载下偶发超时（单独跑与无并行全量均通过）。

## 7. 回滚

- 提交可整体或按 Issue revert；无 Schema / 数据迁移。
- 放弃本波：关闭 PR #103 并删除分支。

## 8. 独立 Reviewer 审查（2026-12-12）

- **首轮**（本地 `1ced4d0..45d8772`）：无 Blocking；「修改后复审」——H1 腾讯「重连中 `pause → resume`」丢失重锚（已复现）、H2 regenerate 失败覆盖已落库上一版且披露不实、H3 词法门槛对转写风格长句仍泄漏；另有 11 条 Medium。
- **已修复**：H1（保留 resume 意图 + 补发后重锚 + 突发内不连续检测，+2 用例）；H2（后端失败时保留既有解释并恢复 `done`，+单测 / e2e；前端 hydrate 对齐）；H3（golden set 增加 6 条转写风格 `no_hit` 并分列泄漏率；规则未改，提 `CCR-017`）；M1（`attempt` 仅 `>` 复位、陈旧 delta 忽略）；M2（HTTP 抛错后仍先清空再渲染）；M3（悬浮窗失败态）；M4（契约补 `score` 语义）；M5（docstring / AC 表述）；M7（Issue 补授权）；M8（冒烟导出项计时）；M9（台账 / 计划 / CCR 标题同步）。
- **记录后续**：M6（补发与新帧交错的瞬时偏差）、M10（并行负载下前端偶发超时）、M11（单词查询只能依赖向量分支）。
- **复审（2026-12-12）**：`建议合并`——H1 / H2 经独立复现验证已修复，H3 已量化披露；前提是 CTO 批准时明确接受 `M17-BE-002` AC-1 未达成（短问句 0.667 / 转写风格 1.000）并对 `CCR-017` 作出裁决或排期。二轮 Medium 跟进：`_resume_during_disconnect` 标志位语义（改为仅断线时置位）、冒烟导出项耗时断言（`< 15s`）、台账与报告回写、范围授权补记、`attempt` 相等时的防御性缺口（已记录）。

- **CTO 决定（2026-12-12）**：批准合入 PR #103，明确接受 `M17-BE-002` AC-1 未达成；`CCR-017` / `OD-040` 待裁决。
