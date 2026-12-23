# Wave 21 开工与基线核验报告

- **日期**：2026-12-22
- **依据**：[WAVE_21_PLAN.md](../../../WAVE_21_PLAN.md)（W1 规划稿，基线 `develop@f337d8e` / v1.12.2 / Schema v7）
- **用户指示**：2026-12-22「codex已制定 Wave 21 — 会议记录完整性、AI 输出可信度与桌面端稳定性专项优化计划，开始工作吧」→ 记为 Wave 21 开工指示
- **基线提交**：`f337d8ef4e4995e7bf1d3b5c95e8f0ea6e925fb9`（`develop`，v1.12.2）
- **环境**：Windows 10.0.26200.9974 · Python 3.13.14（backend/.venv）· Node v22.23.2 · npm 10.9.8

## 1. 开工前门禁基线

| 命令 | 退出码 | 结果 | 备注 |
|---|---:|---|---|
| `python tools/check-architecture.py` | 0 | PASS，5 checked / 0 skipped / 0 violations | 与总计划基线一致 |
| `python -m unittest discover -s tools -p "test_*.py"` | 0 | 47 tests OK（3.0s） | 需 `PYTHONUTF8=1`；否则子进程 GBK 解码抛 10 个错误（环境编码问题，非代码缺陷） |
| `python -m pytest backend/tests -q -rs` | 0 | 446 passed, 1 warning（124.30s） | 与总计划基线一致 |
| `python -m pytest e2e -q -rs` | 0 | 34 passed（117.00s） | 与总计划基线一致，0 skip |
| `npm --prefix frontend run typecheck` | 2 | FAIL：`TS2307: Cannot find module 'electron-updater'`（electron/main.ts:250、tests/wave18Updater.test.ts:3） | **M21-OPS-001 红测：复现成功** |
| `npm --prefix frontend test` | 1 | 1 failed / 297 passed（57 files） | 唯一失败 `tests/wave16ExportMenu.test.tsx` Test timed out in 5000ms；单独重跑 5/5 passed（2.8s）→ 偶发超时，非稳定缺陷 |
| `npm --prefix frontend run build` | 2 | renderer build 通过；`build:electron` 因同上 TS2307 失败 | 与 typecheck 同根因 |
| `python tools/eval/retrieval_eval.py --validate-only` | 0 | golden set OK：58 queries（single_hop 37 / multi_hop 9 / no_hit 12） | 基线可复跑 |
| `python tools/eval/retrieval_eval.py --embedding mock` | 0 | explain 视图 recall@1 0.761 / recall@3 0.935 / recall@5 0.967 / MRR 0.899；无命中 12 条中 10 条误命中（leak 0.8333，词法 0 / 仅向量 10） | Mock 仅回归，不代表真实检索质量 |

## 2. 首轮基线判定（总计划 §1 批次 0）

- **M21-OPS-001**：已复现。原工作区 `frontend/node_modules` 缺 `electron-updater`（`npm ls electron-updater` 为空），是本地 node_modules 环境漂移；在隔离目录用同一 `package-lock.json` 执行 `npm ci` 成功（594 packages，2m）、`npm ls electron-updater` 为 6.8.11、typecheck 通过 → 锁文件本身可安装。
- **锁文件缺陷**：`frontend/package-lock.json` 有 8 条 `resolved` 为 `http://123.232.10.234:8212/nexus/content/groups/npm-public/...` 的内网 HTTP 记录（全部为 electron-updater 依赖树）。逐包与 npmjs 官方元数据核对：6 条 `integrity` 与官方 `dist.integrity` 一致，2 条旧式 `sha1` 与官方 `dist.shasum` 一致；官方 tarball 路径逐条一致。已把这 8 条 `resolved` 改为 `https://registry.npmjs.org/...`（不改版本、不改 integrity）；更新后隔离目录 `npm ci`（官方 registry）成功、`npm ls electron-updater` 6.8.11、typecheck/build/test 复验见 `M21-OPS-001/REPORT.md`。
- **D1–D6**：均未创建正式 CCR、未改现有裁决；按总计划 §3 的「未裁决时可做」边界执行，涉及新增状态/字段/策略的部分记 `BLOCKED`，不进入实现。
- **其它基线**：与总计划 §4 所列一致（后端 446 / E2E 34 / 工具 47 / 架构 5/5）。
- **本轮不启动**：不经批准不改产品规则、不改 Contract/Schema、不合并、不发布。

## 3. 开工状态

按总计划 §1「首轮派单建议」，批次 0（基线）已执行：M21-OPS-001 红测复现、M21-QA-001 原 58 问基线复跑、M21-QA-003 的 S1–S7 场景清单已固化（`M21-QA-003/S1-S7_SCENARIOS.md`）。批次 1 的独立修复按依赖准备就绪（M21-BE-001、M21-BE-004、M21-BE-003 无前置；M21-BE-002 等 BE-001；M21-FE-001 等 OPS-001 环境可用后）。

> 说明：本报告为开工阶段记录，不代表任何 AC 已验收；Mock 与真机边界按总计划 §6 分别标注。
