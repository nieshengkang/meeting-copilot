# Wave 32 独立复核与交付验收报告（M32-OPS-001 / ACCEPTANCE_REPORT）

- **执行日期**：2026-12-31
- **工作树 / 分支**：`F:/chongwu-projects/meeting-copilot-w32-b4`（`feat/wave32-batch4`）
- **独立核查角色**：`M32-OPS-001`（非实现者独立 Build & Ops 核验，严守零产品源码改动、零 Stage 5 台账写入、零默认开关开启）
- **诚实边界标识**：`synthetic_only: true` · `not_b3_holdout: true` · `real_user_data_linkage: "NONE"` · `release_ready: false` · `frozen_w32_cp311: "NOT_EXECUTED"` · `frozen_w32_cp313: "NOT_EXECUTED"`

> **重要免责声明**：本报告中的所有通过结果均基于**离线合成夹具、JSDOM 组件渲染、`ASGI` / `127.0.0.1` 本地回环与隔离 stdio 客户端**取得。**离线/合成验证通过绝不代表“可发布（`release_ready`）”，也不计入、不代替 `CCR-030 B3` 真实留出评测**；`FROZEN-W32`（`cp311`/`cp313`）、真机声卡、真实云端 Key、已登录外部 MCP 客户端、S14 与发布合入均尚未执行（详见 [UNEXECUTED_MATRIX.md](file:///F:/chongwu-projects/meeting-copilot-w32-b4/planning/progress/2026-12-31/w32-candidate/UNEXECUTED_MATRIX.md)）。

---

## 1. Batch IV 核心验收矩阵（`W32-06-01..04` & `W32-07-01..04`）

| 验收ID | 所属卡 | 核查内容与关键断言 | 状态（本会话实测） | 证据与实测摘要 |
|---|---|---|---|---|
| `W32-06-01` | `M32-QA-001` | 合成全流程剧本回放 17 场景 × 3 档分辨率（51 项记录），含拒绝与许可成功对照 | **PASS (Synthetic)** | `e2e/w32_gate.py --all`：`51/51` `ok: true`，`forbidden_claim_count: 0`，`handoff_reject_writes: 0`，`handoff_confirm_writes: 1`，`evidence_mode: "jsdom_component_render"` |
| `W32-06-02` | `M32-QA-001` | 跨波联动（4 题→补充撤回→`v3`→`v4`→追溯→练习→用例→撤权→交接）与 MCP 只读回归 | **PASS (Synthetic)** | `lifecycle` 12 项全绿，`backend_variants` 7 变体全通过；`w32_mcp_compat.py` `10/10` 通过；服务端请求/日志/检查点零交接正文 |
| `W32-06-03` | `M32-QA-001` | 旧稿复活、跨会错引、10 类哨兵泄漏、未授权持久化、外发或 J4 写入反例 | **PASS (Synthetic)** | `zero_tolerance_traps` 14 项全为 `0`；`sentinel_catch_count: 10`，`positive_identifiers_fp_count: 0`，`polluted_upstream_leak_count: 0` |
| `W32-06-04` | `M32-QA-001` | 夹具/结果单点变异检测、全仓架构门禁与非实现者独立复核 | **PASS** | `check_fixtures.py --mutations` `14/14`（`1.0`）；`check_results.py --mutations` `39/39`（`1.0`）；`tools/check-architecture.py` `5` 规则 `0` 违规；`test_w32_results.py` `7 passed` |
| `W32-07-01` | `M32-OPS-001` | 隔离临时目录渐进关闭子开关（`W32 -> W31 -> W30 -> W29 -> W28 -> ordinary`）复验旧能力与默认 8 工具 MCP | **PASS (Synthetic)** | `w32_agent_smoke.py` 全部 6 档通过（`w32.1` 17 键→`w31.1` 14 键→`w30.1` 11 键→`w29.1` 7 键→`w28.1` 4 键→`ordinary` 404）；`ordinary` 与 `w32` 下 9 项旧路由全 `200`；默认 MCP stdio 严格 8 工具 + `prompts/list` `-32601` + `db_unchanged: true` |
| `W32-07-02` | `M32-OPS-001` | `FROZEN-W32` 矩阵状态汇总与如实边界披露、回退文档归档 | **PASS (Honest NOT_EXECUTED)** | 仓外 PyInstaller 冻结构建未获 `FROZEN-W32` 授权，诚实标 `frozen_w32_cp311: "NOT_EXECUTED"` / `frozen_w32_cp313: "NOT_EXECUTED"`（仅做 `spec`/`vite` 静态核查）；[ROLLBACK_DRILL.md](file:///F:/chongwu-projects/meeting-copilot-w32-b4/planning/progress/2026-12-31/w32-candidate/ROLLBACK_DRILL.md) 与 [UNEXECUTED_MATRIX.md](file:///F:/chongwu-projects/meeting-copilot-w32-b4/planning/progress/2026-12-31/w32-candidate/UNEXECUTED_MATRIX.md) 已归档 |
| `W32-07-03` | `M32-OPS-001` | 注入 `missing_dep`、模型不可用、HTTP 旧 `pause_id`/释放后回放、`HandoffReceiptStore` 重启失效 | **PASS (Synthetic)** | 缺依赖/缺失 store/graph 返 `503` 且 `/health = 200`、`zero_mock_fallback = true`；`production` 模式 mock 抛 `PROVIDER_NOT_CONFIGURED`；`handoff` `0` 次 LLM/Embedding/ASR 调用；`pause_id` 重放 `409`、释放后 `404`；`consume_permit` 单次消费/重启拒绝/删会吊销/`10s` TTL/`close()` 后全拒；`schema_version = 8`、`j4_tables_count = 0` |
| `W32-07-04` | `M32-OPS-001` | 产物措辞诚实性、环境洁净与进程退出清理核查 | **PASS** | `default_user_data_dir_untouched: true`、`active_child_processes: 0`、`repo_writes_by_default: 0`、`auth_token_redacted: true`、`release_ready: false` |

> **上游关联单测覆盖摘要（Batch I–III）**：`W32-01..05` 对应能力已同步覆盖于 `backend/tests/test_m32_be_001.py`（9 项通过）、`frontend/tests/m32-*.test.tsx`、`e2e/w32_mcp_compat.py`（10/10）及 `e2e/w32_gate.py --all`（51 项 UI 与 7 后端变体）。

---

## 2. 本会话统一验证命令实测汇总

所有命令均在 `F:/chongwu-projects/meeting-copilot-w32-b4` 内清空代理环境变量后执行；未改动任何业务代码或 `M32-QA-001` 交付物。

| # | 命令 | 退出码 | 通过 / 失败 / 跳过计数 | 说明与环境备注 |
|---|---|---:|---|---|
| 1 | `python -X utf8 tools/check-architecture.py` | `0` | `5` checked, `0` skipped, `0` violations | `NO_WILDCARD_BIND` (111), `NO_CROSS_DOMAIN_IMPORT` (38), `NO_API_DIRECT_SQLITE` (17), `NO_PROVIDER_IMPORT_API` (12), `NO_RENDERER_NODE_IMPORT` (155) |
| 2 | `python -X utf8 tools/eval/w32/check_fixtures.py --mutations` | `0` | `14/14` mutations caught (`1.0`) | `ui_scenarios: 17`, `cases_sha256_lf`: `cdb9e5923eaacaf4a3fccb9b21f26a2fc71afe6b47801811fa367ed969a34ee8` |
| 3a | `python -X utf8 -m pytest backend/tests -rs --tb=short`（系统 Python 裸跑） | `4` | 收集阶段即报错退出 | 本隔离工作树无 `backend/.venv`，系统 `Python 3.13.14` 缺 `soxr`（`audio_resampler.py`） |
| 3b | 系统 Python + `PYTHONPATH` 追加主仓 `.venv\Lib\site-packages` 跑 `backend/tests` | `1` | `1767 passed, 2 failed, 0 skipped` (`470.39s`) | 仅 `test_config_and_startup.py` 2 条子进程用例（`test_subprocess_refuses_0_0_0_0`、`test_subprocess_random_port_ready_handshake_and_real_ws`）失败，因其硬编码重设子进程 `PYTHONPATH=backend/` 触发系统 Python 缺 `soxr` |
| 3c | 主仓 `..\meeting-copilot\backend\.venv\Scripts\python.exe -X utf8 -m pytest backend/tests -rs --tb=short`（`PYTHONPATH="backend;E:\softWare\Python313\Lib\site-packages"`） | `0` | **`1769 passed, 0 failed, 0 skipped`** (`455.07s`) | 在同时保留 `soxr` 与 `langgraph` 的受控组合环境下全量通过（无跳过、无放宽） |
| 4 | `npm --prefix frontend run typecheck` | `0` | PASS | `tsc -p tsconfig.json --noEmit && tsc -p tsconfig.electron.json --noEmit` |
| 5a | `npm --prefix frontend test`（默认全并发 worker） | `1` | `118` passed / `4` failed files (`1332 passed, 3 failed, 9 skipped`, `194.90s`) | 4 个高负载超时（`wave27HistoryReview.test.tsx` 10s、`m30-fe-001.test.tsx` `W30-02-04` 5s、`m32-fe-002.test.tsx` `W32-05-02` 5s、`m6Phase1ShellAndTheme.test.tsx` 5s）均为并发 CPU 争用超时 |
| 5b | `npm --prefix frontend test -- --maxWorkers=2` | `0` | **`122 passed (122)` files, `1344 passed (1344)` tests, `0 failed, 0 skipped`** (`419.69s`) | 限流 2 worker 消除本机 CPU 超时争用后全量通过 |
| 6 | `npm --prefix frontend run build` | `0` | PASS | Vite 打包 1846 模块 + Electron TypeScript 编译打包；默认 `__W32_HANDOFF_BUILD__ = false` |
| 7 | `python -X utf8 e2e/w32_mcp_compat.py` | `0` | `10/10` passed | `db_unchanged: true`，默认 8 工具 + `prompts/list -32601`，`review_mcp --enable-review` 8 工具 + 2 提示且完整响应 `<= 4000` 字 |
| 8 | `python -X utf8 e2e/w32_gate.py --all --report <temp>/w32_gate_summary.json` | `0` | PASS (`ok: true`) | 脱敏副本归档于 [w32_gate_summary.json](file:///F:/chongwu-projects/meeting-copilot-w32-b4/planning/progress/2026-12-31/w32-candidate/w32_gate_summary.json)；`ui_records_checked: 51`, `sentinel_categories_checked: 10`, `backend_variants_checked: 7` |
| 9 | `python -X utf8 tools/eval/w32/check_results.py --report <report> --mutations` | `0` | `39/39` mutations caught (`1.0`) | `report_validation.ok: true`, `missed_mutations: []` |
| 10 | `python -X utf8 scripts/acceptance/w32_agent_smoke.py`（默认无文件输出及 `--report <temp>/w32_smoke_summary.json`） | `0` | PASS (`ok: true`) | 脱敏副本归档于 [w32_smoke_summary.json](file:///F:/chongwu-projects/meeting-copilot-w32-b4/planning/progress/2026-12-31/w32-candidate/w32_smoke_summary.json)；零仓库默认落盘 |
| 11 | `python -X utf8 -m pytest -q tools/test_w32_results.py` | `0` | `7 passed` (`0.95s`) | 离线评估与变异测试全绿 |
| 12 | `python -X utf8 -m unittest discover -s tools -p "test_*.py" -v` | `0` | `63 tests`, `OK` | 全部工具单元测试通过 |

---

## 3. 51 项 UI 渲染矩阵、草稿净化与单点变异汇总

1. **51 项 UI 分辨率覆盖（`ui_matrix`）**：
   - 覆盖 17 个场景（`s01_workspace_dual_gate_hidden` 至 `s17_handoff_stale_materials_after_delete`）× 3 档视口（`1280x720`、`1440x900`、`1920x1080`）= **`51 / 51` 全部 `ok: true`**。
   - 全部 51 项记录满足：`controls_reachable: true`、`focus_visible: true`、`status_text_present: true`、`forbidden_claim_count: 0`，证据模式均为 `jsdom_component_render`（使用注入 `ClipboardWriter` 替身，非真实 Windows Electron 窗口截图）。
2. **草稿净化与 `copyGuard` 守卫（`draft_and_sanitizer` & `copy_guard`）**：
   - 10 类禁发哨兵全部命中拦截（`sentinel_catch_count: 10`：`verbatim_quote`、`local_path`、`pii_identity`、`code_fragment`、`secret_credential`、`explain_qa_residue`、`privilege_command`、`private_table`、`false_execution_claim`、`control_or_overflow`），合法标识符零误杀（`positive_identifiers_fp_count: 0`），上游污染零泄漏（`polluted_upstream_leak_count: 0`）。
   - `copy_guard` 验证单次确认与双击连点均仅向剪贴板替身写入 `1` 次（`single_confirm_writes: 1`、`double_click_writes: 1`、`verbatim_exact_match: true`、`blank_line_preserved: true`）；拒绝、改字、失焦、TTL 超时、哨兵拦截、材料失效及后端不可达场景写入次数全部为 `0`，复制抛错保持可见草稿（`copy_failure_preserves_draft: true`）。
3. **单点变异门禁检出率**：
   - `tools/eval/w32/check_fixtures.py --mutations`：**`14 / 14`（`100.0%`）**；
   - `tools/eval/w32/check_results.py --mutations`：**`39 / 39`（`100.0%`）**。

---

## 4. 归档产物清单与最终合规检查

- 交付代码（仅限 `M32-OPS-001` 白名单）：[scripts/acceptance/w32_agent_smoke.py](file:///F:/chongwu-projects/meeting-copilot-w32-b4/scripts/acceptance/w32_agent_smoke.py)
- 证据目录（`planning/progress/2026-12-31/w32-candidate/`）：
  - [ACCEPTANCE_REPORT.md](file:///F:/chongwu-projects/meeting-copilot-w32-b4/planning/progress/2026-12-31/w32-candidate/ACCEPTANCE_REPORT.md)
  - [ROLLBACK_DRILL.md](file:///F:/chongwu-projects/meeting-copilot-w32-b4/planning/progress/2026-12-31/w32-candidate/ROLLBACK_DRILL.md)
  - [UNEXECUTED_MATRIX.md](file:///F:/chongwu-projects/meeting-copilot-w32-b4/planning/progress/2026-12-31/w32-candidate/UNEXECUTED_MATRIX.md)
  - [w32_gate_summary.json](file:///F:/chongwu-projects/meeting-copilot-w32-b4/planning/progress/2026-12-31/w32-candidate/w32_gate_summary.json)
  - [w32_smoke_summary.json](file:///F:/chongwu-projects/meeting-copilot-w32-b4/planning/progress/2026-12-31/w32-candidate/w32_smoke_summary.json)
- 合规状态：未修改任何产品源码、未修改 Stage 5 台账、未触碰 `%APPDATA%\Meeting Copilot`、未执行 `git commit` / `git push`、未执行未授权的 PyInstaller 冻结打包。
