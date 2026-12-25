# M22-QA-001 验收与脱敏证据报告（Wave 22 核心主线集成验收与八工具回归）

- **日期**：2026-12-25
- **岗位**：QA（M22-QA-001，Wave 22 核心主线第 5 卡 / 最终集成验收，P0）
- **工作区 / 分支 / 基准**：`F:\chongwu-projects\wt-wave-22` / `feat/wave-22-action-items-templates` / `e29cd61`
- **前置闭环**：`M22-BE-001`（`4d984ea` + `50264f3`）、`M22-BE-002`（`783d52c` + `a779a14` + `1c9716c`）、`M22-BE-003`（`f08de90` + `aab1107`）、`M22-FE-001`（`2e31056` + `0b9e880`）均已 `DONE` 且通过独立复核 `APPROVE_FOR_HANDOFF`
- **独立轨道状态**：`M22-GOV-002` 保持 `REVIEW`；`M22-BE-004`、`M22-QA-002`、`M22-OPS-001` 均保持 `BLOCKED`（另案放行，未启动）
- **解释器核验**：`F:\chongwu-projects\meeting-copilot\backend\.venv\Scripts\python.exe`（Python `3.13.14`）+ `$env:PYTHONPATH = "F:\chongwu-projects\wt-wave-22\backend"`（断言 `APP_OK: F:\chongwu-projects\wt-wave-22\backend\app\__init__.py`）
- **安全边界声明**：全部测试运行于隔离 `tmp_path` 目录、`127.0.0.1` 随机端口、`httpx.Client(trust_env=False)`；**严禁且未触碰任何真实用户数据目录**。

## 1. Anti-Fake 边界矩阵（MOCK / REPLAY / REAL / NOT_EXECUTED）

| 验证层级 / 外部依赖 | 分类 | 说明 |
|---|---|---|
| 跨进程后端 HTTP 服务、SQLite v7→v8 迁移、WAL 在线备份、级联删除、CORS、鉴权与日志脱敏 | `REAL`（本地进程/存储） | 真实子进程 `python -m app.main` + 真实 SQLite WAL 文件 |
| 本地只读 MCP stdio 握手、8 工具隔离、4 张禁表与 3 张 v8 表隔离 | `REAL`（本地 stdio 进程） | 真实子进程 `python -m app.mcp_server` |
| LLM / Embedding 推理与行动项提取 | `MOCK` | `MC_RUNTIME_PROFILE=development` 确定性 Mock（`is_mock=true`、`estimated_cost_cny=0.0`） |
| 会议回放脚本（M3/M4/M5/M7/W11/W12/W14） | `REPLAY` | 既有 E2E 夹具确定性回放 |
| 前端组件与交互回归（HistoryPage / 4 模板 / 行动项 / 跨会跳转） | `MOCK`（Vitest + jsdom） | `72 files / 432 tests passed` |
| 真实云端 LLM / Embedding / ASR Key（qwen-plus / DeepSeek / 豆包 / 腾讯） | **`NOT_EXECUTED`** | 未授权且未在本次隔离 QA 中调用真实外部 API |
| 真实 Windows WASAPI 声卡采集与麦克风硬件 | **`NOT_EXECUTED`** | 本次不含真机声卡联调 |
| 真实 Electron 桌面 GUI 交互 / 剪贴板粘贴 / 打包安装器 | **`NOT_EXECUTED`** | 桌面渲染与打包安装器验收不在本卡范围 |
| **S7** Windows 安装器进程占用保护（`M22-OPS-001`） | **`NOT_EXECUTED`** | 另案放行，未启动 |
| **S10-B** MCP 第 9 工具 `list_action_items`（`M22-BE-004` / `M22-QA-002`） | **`NOT_EXECUTED`** | 另案放行，未启动；尚未在 `backend/app/mcp/*.py` 定义 `MCP_ACTION_ITEMS_BUILD_ENABLED` 常量（现行 MCP 仅含 8 工具且无该开关） |

## 2. 场景追踪矩阵（S1～S6、S8、S9、S10-A、S11～S13）

| 场景 | 状态 | 核心证据与测试落点 |
|---|---|---|
| **S1** Schema v8 初始化、v7→v8 迁移、7 索引、10 触发器、外键与回滚 | PASS（本地 `REAL`） | `e2e/test_wave22_core_integration.py::test_s1_s13_v7_to_v8_migration_wal_backup_cascade_and_downgrade_hazard` + `backend/tests/test_wave22_action_storage.py`（含 `isolation_level=None`、`BEGIN IMMEDIATE` 原子回滚、高版本拒绝、重聚类 FK 校验） |
| **S2** Anti-Fake、空结果与兼容重试 | PASS（`MOCK` / 协议桩） | `e2e::test_s2_s3_s4_s8_s11_action_items_lifecycle_auth_and_usage`（空转写 `404 TRANSCRIPT_NOT_FOUND`、Mock `{"items":[]}` 返回 `empty` 并保留人工项）+ `backend/tests/test_wave22_action_extract.py` + `test_wave22_provider_non_stream.py` |
| **S3** 同会证据与长会议 | PASS（`MOCK` / 本地 `REAL`） | `e2e::test_s2_s3_s4_s8_s11`（跨会原句 `422`、合法原句 `verified` 且前缀 ≤ 400 字无 `...`、实质 `PATCH` 确定性降 `unverified` 并保留 `source_utterance_id`）+ `backend/tests/test_wave22_action_extract.py`（`task_span` 出现 ≠ 1、假设/否定/改派反例） |
| **S4** 并发、幂等与人工保护 | PASS（`MOCK` / 本地 `REAL`） | `e2e::test_s2_s3_s4_s8_s11`（同 `request_id` 同载荷返 `409 already_processed`、异载荷返 `409 policy_conflict`、陈旧版本 `409`、`replace_all` 缺 `confirm_replace` 返 `422`）+ `backend/tests/test_wave22_action_storage.py`（部分唯一索引租约与 `joined` 状态） |
| **S5** 删会级联、交叉筛选与导出安全 | PASS（本地 `REAL`） | `e2e::test_s5_cross_meeting_filters_wildcards_and_export_security`（`%`/`_`/`\` 字面转义、不存在 `meeting_id` 返 `200 []` 与空 CSV 表头、`=1+1`/`+1`/`-1`/`@SUM` 与经 REST 归一化后的 `'=2+2`/`'=3+3` 公式中和、`csv.reader` 回读行列一致与 10 列白名单、MD `\|`/`\[link\]\(x\)`/`` \`code\` `` 转义与换行压平、无 `<tag>`/`evidence_quote`/内部 ID/请求 ID、UTF-8 `Content-Disposition` + CORS `Access-Control-Expose-Headers`）+ `backend/tests/test_wave22_action_api_export.py`（未剥离原始 `\t`/`\u200b`/`Cc`/`Cf` 直测导出中和） |
| **S6** 四套内置模板、缓存优先、`extra="forbid"` 与 CAS | PASS（`MOCK` / 本地 `REAL`） | `e2e::test_s6_summary_templates_cache_first_strict_schema_and_cas`（默认 `prd_review` 7 H2、`weekly_sync` 5、`tech_design` 6、`brief_followup` 4；缓存优先不切换；`force_regenerate` 缺 `confirm_overwrite` 返 `422`、旧版本 `409`；`extra="forbid"` 拒 `system_prompt`/`tools`；未知模板 `422` 无回显；`PUT` 缺版本 `422`、旧版本 `409`、合法递增；纪要操作不改看板）+ `e2e/test_m5_v1_enhancements_smoke.py::test_m5_summary_generate_edit_and_markdown_export`（已按 D-9 适配 `expected_revision`） |
| **S8** REST 契约与鉴权 | PASS（本地 `REAL`） | `e2e::test_s2_s3_s4_s8_s11`（无 Token 返 `401` 先于 `405`；鉴权后非 GET `/action-items/export` 直返 `405` + `Allow: GET`；非法 `format` 返 `400` 且禁回显；多余查询参数 `422`；删后重复删 `404`、重放创建 `409 already_processed` 不重建）+ `backend/tests/test_wave22_action_api_export.py` |
| **S9** Provider 兼容与连接复用 | PASS（替身 / 本地回环 HTTP） | `backend/tests/test_wave22_provider_non_stream.py`（11 个既有子类实例化兼容、原生 `stream=False`、禁 `RemoteProtocolError` 重放、60s/300s 预算与连接复用） |
| **S10-A** 默认 8 工具 MCP 只读隔离与日志脱敏 | PASS（本地 stdio `REAL`） | `e2e::test_s10a_mcp_stdio_8_tools_v8_isolation_and_log_redaction`（4 张禁表 `explanations`/`meeting_qas`/`utterance_voiceprints`/`app_settings` + 3 张 v8 表全植入哨兵；真实 stdio `tools/list` 恰为 8 工具；8 个获批工具全部 `isError=false` 且 `search_meetings(q="积分")` / `list_meetings` / `get_summary` 实测命中 `mtg_mcp`；递归解析内层 JSON dict 键断言零 `template_id`/`action_revision`/`revision` 与零哨兵泄漏；猜名 `list_action_items` 返 `-32602`；`--enable-action-items` 不扩权或安全非零退出；`search_kb` `is_mock=true`；先 `stop()` 排空后分别校验后端 `stderr` 与 `backend-*.log` 双出口均含 `200/401/405/422` 访问日志且剥离 `q`/`owner`/`action_title` 哨兵）+ `backend/tests/test_wave22_action_api_export.py`（第 3 出口 `RecentErrorBufferHandler` 脱敏单测）+ `backend/tests/test_mcp_server.py` |
| **S11** 费用、来源与失败一致性 | PASS（`MOCK` / 本地 `REAL`） | `e2e::test_s2_s3_s4_s8_s11`（Mock 提取 `estimated_cost_cny == 0.0`、`has_mock_usage == true`）+ `backend/tests/test_wave22_action_extract.py` + `test_wave22_summary_templates.py`（同事务用量结算、删会 `404` 零补账） |
| **S12** 历史页端到端与静态防回归 | PASS（`MOCK` jsdom + 静态） | `frontend/tests/wave22ActionItemsAndTemplates.test.tsx`（8 tests）+ `e2e::test_s12_static_regression_rev_h06_deleted_and_no_electron_mcp_expansion`（`HistoryPage.tsx` 已彻底删除硬编码阈值猜测且零 `dangerouslySetInnerHTML`；`frontend/electron/**` 无 `list_action_items` / `enable-action-items`） |
| **S13** 真实副本 WAL 备份、升级、裸 v7 写风险与回滚 | PASS（隔离副本 `REAL`） | `e2e::test_s1_s13_v7_to_v8_migration_wal_backup_cascade_and_downgrade_hazard`（未检查点 WAL 在线 `backup()` `integrity_check=ok` / `foreign_key_check=[]`；v7→v8 回填 `prd_review v1` 保留正文；隔离副本演示裸 v7 忽略 `template_id`/`revision` 导致的正文/标签错位风险，确认正式回滚须通过停写或兼容版保护） |

## 3. 全量 7/7 质量门禁精确结果（`task-951`）

工作目录：`F:\chongwu-projects\wt-wave-22`（`APP_OK: F:\chongwu-projects\wt-wave-22\backend\app\__init__.py`，总耗时 `6m52s`，总退出码 **`0`**）

| # | 命令 | 退出码 | 结果（通过 / 失败 / 跳过） |
|---|---|---|---|
| 1 | `python tools/check-architecture.py` | `0` | **`PASS 5/5`**（`NO_WILDCARD_BIND: 80`、`NO_CROSS_DOMAIN_IMPORT: 32`、`NO_API_DIRECT_SQLITE: 13`、`NO_PROVIDER_IMPORT_API: 12`、`NO_RENDERER_NODE_IMPORT: 79`，`0 skipped / 0 violations`） |
| 2 | `python -m unittest discover -s tools -p "test_*.py"` | `0` | **`Ran 47 tests in 2.643s — OK`**（`47 passed / 0 failed / 0 skipped`） |
| 3 | `python -m pytest backend/tests -q -rs` | `0` | **`774 passed, 1 warning in 193.74s`**（`0 failed / 0 skipped`；warning 为既有 Starlette/httpx 弃用提示） |
| 4 | `python -m pytest e2e -q -rs` | `0` | **`41 passed in 117.74s`**（`0 failed / 0 skipped`；含 35 项既有 E2E + 6 项新增 Wave 22 跨进程集成用例） |
| 5 | `npm --prefix frontend run typecheck` | `0` | renderer + electron 双 tsconfig 零错误 |
| 6 | `npm --prefix frontend test` | `0` | **`Test Files 72 passed (72) / Tests 432 passed (432)`**（`59.44s`，`0 failed / 0 skipped`；此前并发高负载偶发超时的 `v101SettingsUxAndDashScope.test.tsx` 在本次串行门禁中一次通过） |
| 7 | `npm --prefix frontend run build` | `0` | Vite `1774 modules`（`8.04s`）+ `tsc -p tsconfig.electron.json` |

## 4. 变更文件清单、Forbidden Modules 校验与回滚方案

- **修改文件（仅限 `M22-QA-001` Allowed Modules）**：
  - `e2e/test_m5_v1_enhancements_smoke.py`（适配 D-9：`PUT /summary` 传 `expected_revision`，断言 `template_id == "prd_review"` 与 `revision` 递增）
  - `e2e/test_wave22_core_integration.py`（新增 6 项跨进程 Wave 22 集成验收测试）
  - `planning/progress/2026-12-25/wave-22/core/ACCEPTANCE_REPORT.md`（本报告）
- **Forbidden Modules 核验**：`backend/app/**`、`frontend/src/**`、`frontend/electron/**`、`scripts/**`、`tools/**`、`docs/00-ssot/**`、`docs/01-prd/**`、`AGENTS.md` **零改动**。
- **首轮试跑修正说明（诚实记录）**：
  - 首轮 `test_wave22_core_integration.py` 夹具误用了不存在的 `utterances.is_final` 列、`explanations` 旧列名与 `app_settings.updated_at`（实际为 `updated_at_ms`），以及 `POST` 重放与禁表哨兵先于 `POST /summary` 的顺序问题；修正为严格匹配真实 Schema 与 `v1enh_repo.py:1063` 冻结契约（`409 already_processed` / `policy_conflict`）后一次 `6/6` 通过。未发现 `backend/app/**` 或 `frontend/src/**` 产品缺陷。
- **回滚方案**：本卡仅含测试与验收文档，未合入 `develop`/`main`；若需回滚 Wave 22 核心整线，按 `WAVE_22_PLAN.md §4` 逆序 `FE-001 → BE-003 → BE-002 → BE-001` 回退并保留 v8 保护，严禁直接用裸 v7 写入器覆盖已升级库。
- **已知非阻断遗留**：
  1. `M22-FE-001` Round-2 非阻断备注：`frontend/src/components/history/summaryHelpers.ts:283` 短报头部 `> 数据来源：来源：模拟会议数据` 重复字样（纯文案细节）。
  2. `M22-GOV-002`（`REVIEW`）、`M22-BE-004` / `M22-QA-002`（MCP 第 9 工具 `S10-B`）与 `M22-OPS-001`（安装器 `S7`）均保持未放行/未执行状态。
  3. 真实云端 Key、真实 Windows WASAPI 与真实 Electron 桌面 GUI/安装包终验仍须在合入及发版前另案执行。

## 5. Round-1 独立审查返工与复验（基线 `c52fd07` 之上）

首轮零上下文只读独立审查（`d90f346b-c26c-440c-8d03-bbf084e6db33`）结论为 `NEEDS_REWORK`（`0B / 2H / 2M / 4L`，零产品缺陷、零禁改越界）。已逐项闭环：

- **`H-1`**（`test_wave22_core_integration.py`）：修复双层 JSON 转义盲区，改为逐一 `json.loads(content[0].text)` 后递归收集所有字典键名，严格断言零 `template_id` / `action_revision` / `revision` 键泄漏。
- **`H-2`**（`test_wave22_core_integration.py`）：`search_meetings` 入参由 `{"query": "积分"}` 修正为契约参数 `{"q": "积分"}`；并对 8 个工具调用（`id=3..10`）全部显式断言无 `error`、`isError is False`，以及 `search_meetings` / `list_meetings` / `get_summary` 实际命中 `mtg_mcp`。
- **`M-1`**（`test_wave22_core_integration.py` + 本报告 §2）：在校验日志前显式 `w22_backend.stop()` 排空 `stderr` 线程与刷盘日志文件；强制断言 `log_dir.exists()` 且存在 `backend-*.log`；对 `stderr` 与 `daily_log` 两个出口分别断言非空且含 `/api/v1/action-items` 与 `/export` 的 `200/401/405/422` 访问日志行，再分别校验无哨兵泄漏；并明确第 3 出口 `RecentErrorBufferHandler` 由后端单测 `test_wave22_action_api_export.py` 覆盖。
- **`M-2`**（`test_wave22_core_integration.py` + 本报告 §2）：`test_s5` 补全对经 REST 归一化后的 `'=2+2` / `'=3+3` 断言，并在报告中准确将未剥离原始 `\t`/`\u200b`/`Cc`/`Cf` 导出中和归因于 `backend/tests/test_wave22_action_api_export.py`。
- **`L-1`~`L-4`**：修正 §1 `MCP_ACTION_ITEMS_BUILD_ENABLED` 尚未定义措辞；补齐 `_seed_v7_db_with_wal` 的 `summaries` 外键、真实默认值与 `idx_meetings_*` 索引；删除冗余 `shutil.copy2` 与 `assert item_id is not None` 及未使用 `shutil` 导入；强化 `test_s5` MD 导出 `\[link\]\(x\)`、`` \`code\` ``、换行压平与 10 列白名单表头断言。
- **返工后精确复验（`task-982`）**：
  - `git diff --check` → exit `0`
  - `python -m pytest e2e/test_wave22_core_integration.py -v -rs`（`APP_OK` 指向 `wt-wave-22`）→ **`6 passed in 34.51s`**（`0 failed / 0 skipped`，exit `0`）
