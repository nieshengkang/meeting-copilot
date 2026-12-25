# M22-BE-002 验收与脱敏证据报告（v8 存储、行动项接口、本机导出与日志脱敏）

- **日期**：2026-12-25
- **岗位**：Backend（M22-BE-002，Wave 22 核心主线第 2 卡，P0）
- **工作区 / 分支**：`F:\chongwu-projects\wt-wave-22` / `feat/wave-22-action-items-templates`
- **前置基线**：`M22-BE-001`（`4d984ea` + `50264f3`，台账闭合 `6394fdf`）
- **隔离解释器**：`F:\chongwu-projects\meeting-copilot\backend\.venv\Scripts\python.exe`，`PYTHONPATH=F:\chongwu-projects\wt-wave-22\backend`
- **导入核对**：`import app` 解析为 `F:\chongwu-projects\wt-wave-22\backend\app\__init__.py`（断言 `'wt-wave-22' in app.__file__` 通过，exit `0`）

## 1. 边界声明（Mock/Stub/Loopback vs 实云）

| 层级 | 覆盖内容 | 是否执行 |
|---|---|---|
| 本地真实 SQLite（`tmp_path` 文件库） | 空库 / v6 / v7 / v8 幂等升级、高版本拒启、`isolation_level=None` + WAL + `foreign_keys=ON` + 单次 `BEGIN IMMEDIATE`、故障注入完整回滚、7 个显式索引 + 10 个有限例外触发器、4 步重聚类互换恢复、`delete_meeting_cascade` 删会事务清理、`register_extract_leader_or_joiner` 租约与部分唯一索引互斥、`upsert_summary_cas` / `update_summary_content_cas` 原子 CAS | 已执行（本地文件库） |
| 协议桩 / 内存替身（`_StubLLM` / `_StubRegistry`） | 严格 JSON v1 解析、20 窗上限 `422`、`task_span` 唯一定位与反幻觉降级、输入快照含 `(speaker_id, name)`、同进程单飞与 `20s` 续租、`keep_edited`/`replace_all`/删后防复活/空结果不清旧项、`run_id` 单条用量幂等结算 | 已执行（Stub，**非 REAL 实云**） |
| 本地 FastAPI `TestClient` + 只读 SQLite MCP | 7 个 REST 接口鉴权 `401`、`/action-items/export` 非 GET `405` + `Allow: GET`、CORS `OPTIONS` 放行与 GET `Content-Disposition` 暴露、`400`/`422` 零输入回显、`10,000` 行导出上限、CSV/MD 注入转义、三出口查询串脱敏、S10-A 原八工具只读隔离 | 已执行（本地回环，**非外网**） |
| 真实云端（qwen-plus / DeepSeek 等付费 API） | 未获调用授权 | **NOT_EXECUTED** |

全程未调用任何外部域名或付费服务；所有测试密钥、Token 均为合成占位串。

## 2. 验收标准逐条结果

### AC-1（S1、S13：Schema v8 迁移、守卫触发器与纪要仓储接口）— PASS
- `backend/app/storage/database.py` 升级至 `SCHEMA_VERSION = 8`：
  - `initialize()` 改用 `isolation_level=None`，先开启并核验 `PRAGMA journal_mode=WAL` 与 `PRAGMA foreign_keys=ON`，再在唯一 `BEGIN IMMEDIATE` 事务内执行建表、v6/v7 补丁、`_apply_schema_v8`、默认行写入、`_verify_schema_v8`、`schema_migrations` 最终登记、`COMMIT`；任意异常完整 `ROLLBACK`；数据库版本 `> 8` 拒绝启动。
  - 提供 `write_transaction()` 辅助上下文管理器。
  - 落地 3 新列、3 新表（`action_items`、`action_item_suppressions`、`action_item_requests`，`state IN ('pending','joined','committed','failed','unknown')`）、7 个显式索引（含 `idx_action_item_requests_active_extract` 部分唯一索引）与 10 个有限例外触发器（含 `length(trim(NEW.evidence_quote)) > 0` 与 `updated_at` 刷新）。
- `backend/app/storage/meeting_repo.py`：`MeetingRecord` 增加 `action_revision: int = 0`；`apply_speaker_assignments` 使用 `write_transaction()` 并按 **`[REV-M-05]` 4 步事务顺序**执行（快照 `action_items(id, owner_speaker_id)` → 重绑句子/段落/质心 → 清理前恢复仍有效绑定并保持 `owner_name`/`edited_by_user` 不变、`evidence_status='unverified'`、刷新 `updated_at` → 清理空自动临时说话人）。
- `backend/app/storage/v1enh_repo.py`：`delete_meeting_cascade` 改用 `write_transaction()`，在删 `utterances` 与 `meetings` 前显式清理 `action_item_requests`、`action_item_suppressions`、`action_items`。同时交付 `M22-BE-003` 所需纪要 CAS 接口（见 §6）。
- 测试：`test_wave22_action_storage.py`（7 tests）及既有 `test_v1enh_unit.py`、`test_wave10_diarization.py`、`test_wave14_usage_insights.py`、`test_recluster.py` 版本断言更新全绿。

### AC-2（S2、S3、S4：提取编排、反幻觉定位、租约互斥与合并）— PASS
- `backend/app/domain/v1enh/action_items.py`（新增）：`make_action_item_id()`（`act_<32-hex>`）、`strip_unicode_whitespace()`、`normalize_provider_name()`、`compute_request_digest()`、`compute_input_snapshot_digest` / `_from_conn`（纳入 `status`、句子与参与 `(speaker_id, name)`）、`6,000` 字窗口切分（单句重叠 + `20` 窗上限超限 `422`）、严格 JSON v1 解析器（`finish_reason=="stop"`、`<=256 KiB`、拒重复键 / `NaN` / 代码围栏 / 额外文本 / 多余字段）、`verify_window_candidate`（`task_span` 出现次数 ≠ 1 清三字段、连续原文子串 `<=400` 字不拼 `...`、同名/非法负责人/截止/否定/假设降级）、`reconcile_candidates`、`build_merge_plan`（`keep_edited` / `replace_all` / 删后防复活 / 空结果不清旧项）。
- `backend/app/domain/v1enh/service.py`：接线 7 个行动项方法、同进程 `_action_extract_inflight` 单飞、`asyncio.shield` joiner 复用 leader 结果、`20s` 周期续租（`<=300s`），leader 记 `'pending'`、同进程 joiner 记 `'joined'`、跨进程冲突返 `409 inflight_conflict`；复用 `M22-BE-001` 的 `LLMCompletionBudget` + `complete_chat_response(..., response_format={"type": "json_object"}, temperature=0.1, budget=budget)`。
- 测试：`test_wave22_action_extract.py`（4 tests，覆盖窗口/解析/反幻觉、单飞/改名 `stale_input`/计费、删后防复活等）。

### AC-3（S5、S8：7 个 REST 接口、401-before-405、导出安全与 CORS）— PASS
- `backend/app/api/schemas.py`：新增严格行动项请求/响应模型（`extra="forbid"`、非 bool 非负整数校验、UUID 校验、零输入回显）。
- `backend/app/api/routes_v1enh.py`：挂载 7 个行动项接口；静态 `/action-items/export` 注册在 `/action-items/{item_id}` 前，并显式挂载带 `require_auth_token` 鉴权的 `POST/PUT/PATCH/DELETE` 处理器（不拦 `OPTIONS`），鉴权后直返 `405` + `headers={"Allow": "GET"}`；`GET /export` 与 `DELETE /{item_id}` 显式检查 `request.query_params` 拒未知/重复参数返 `422`；`^act_[0-9a-f]{32}$` 路径校验。
- `backend/app/core/errors.py`：新增 `ACTION_ITEM_NOT_FOUND`、`ACTION_ITEM_CONFLICT`、`SUMMARY_CONFLICT`、`CONFLICT_REASONS`（7 值冻结），`AppError.headers` 与 `_handle_http_exception` 的 `exc.headers` 原样透传。
- `backend/app/main.py`：`CORSMiddleware` 增加 `expose_headers=["Content-Disposition"]`。
- `backend/app/domain/v1enh/export.py`：新增 `ACTION_ITEMS_EXPORT_FORMATS = ("md", "csv")`、`CSV_MEDIA_TYPE`、10 列白名单导出（无原文/内部 ID）、双条件 `_escape_csv_formula`（原始 `\t/\r/\n` 或跳过 Unicode 空白与 `Cc`/`Cf` 含 BOM/`\u200b` 后遇 `= + - @` 前置 `'`）、`_escape_md_cell`（换行转空格并转义 `\ | [ ] ( ) < >` 和反引号）、UTF-8 BOM + CRLF CSV、`10,000` 行上限。
- 不存在的 `meeting_id` 查询与导出均返 `200` 空结果；`format` 非法返 `400` 且零回显用户输入。
- 测试：`test_wave22_action_api_export.py`（5 tests）。

### AC-4（S10-A、S11：用量幂等、三出口脱敏与 MCP 隔离）— PASS
- `backend/app/domain/v1enh/usage.py`：新增 `compute_llm_usage_spec`（`record_id=f"usg_{run_id}"`），配合 `record_usage_if_meeting_exists` 实现 `run_id` 唯一幂等记账、删会零补账。
- `backend/app/core/logging.py`：`_SECRET_PATTERNS` 增加 `(/api/v1/action-items(?:/[^\s?"'#]*)?)\?[^\s"'#]+` → `\1`，覆盖可选尾斜杠及子路径，在 `stderr`、`DailyRotatingFileHandler`、`RecentErrorBufferHandler` 三出口全状态码剥离查询串。
- 未改动 `backend/app/mcp/**` 原八工具代码；`test_s10a_original_8_mcp_tools_never_read_v8_tables_or_columns` 实测原八工具在 v8 库上零读取新增表/列。

## 3. 精确命令与退出码 / 通过失败跳过数

工作目录：`F:\chongwu-projects\wt-wave-22`

1. 导入隔离与空白检查：
   - `& $py -c "import app; print(app.__file__); assert 'wt-wave-22' in app.__file__"` → `F:\chongwu-projects\wt-wave-22\backend\app\__init__.py`（exit `0`）
   - `git diff --check` → 无输出（exit `0`）
2. 架构门禁：
   - `& $py tools/check-architecture.py` → `Architecture gate PASSED: 5 checked rule(s), 0 skipped, 0 violations.`（exit `0`）
3. 本卡新增测试（`test_wave22_action_storage.py` 7 项、`test_wave22_action_extract.py` 4 项、`test_wave22_action_api_export.py` 5 项）：
   - `& $py -m pytest ((Get-ChildItem -Path backend/tests -Filter "test_wave22_action*.py").FullName) -q -rs` → **`16 passed, 1 warning in 5.10s`**（exit `0`）
4. BE-001 兼容性核对（确认未引入第 12 个 `LLMProvider` 直接子类）：
   - `& $py -m pytest backend/tests/test_wave22_action_extract.py backend/tests/test_wave22_provider_non_stream.py -q -rs` → **`68 passed, 1 warning in 21.67s`**（exit `0`）
5. 全量后端测试：
   - `& $py -m pytest backend/tests -q -rs` → **`763 passed, 1 warning in 219.13s (0:03:39)`**（基线 747 + 新增 16，**`0 failed` / `0 skipped`**，exit `0`）
   - 唯一 warning 为既有 `fastapi/testclient.py` 的 `StarletteDeprecationWarning`。

### 自测期间修复的小问题
- 新测试夹具补齐 `RuntimeConfig(host="127.0.0.1", port=0, ...)`、`_StubLLM.test_connectivity`、`create_speaker(speaker_id=...)` 与 `apply_speaker_assignments(meeting_id=..., assignments=...)`；
- `test_s8` 改为在 `GET /api/v1/action-items/export?format=csv` 响应上校验 `Access-Control-Expose-Headers: content-disposition`（Starlette `CORSMiddleware` 仅在非预检响应返回该头）；
- `_StubLLM` 移除直接 `(LLMProvider)` 继承，避免干扰 `M22-BE-001` 的 `test_wave22_provider_non_stream.py` 对 11 个历史直接子类的动态 AST 断言（零改动 BE-001 测试文件）；
- 恢复 `backend/app/domain/v1enh/export.py` 既有空行并清除 EOF 多余空行。

## 4. 修改文件清单与 Contract / Schema / 开关影响

| 文件 | 变更性质 |
|---|---|
| `backend/app/core/errors.py` | 新增错误码、7 值 `CONFLICT_REASONS`、`AppError.headers` 与 `_handle_http_exception` 透传 |
| `backend/app/core/logging.py` | 三出口剥离 `/api/v1/action-items` 查询串正则 |
| `backend/app/main.py` | `CORSMiddleware` 增加 `expose_headers=["Content-Disposition"]` |
| `backend/app/storage/database.py` | `SCHEMA_VERSION = 8`、`_apply_schema_v8`、`_verify_schema_v8`、`isolation_level=None` 单事务迁移、`write_transaction()` |
| `backend/app/storage/meeting_repo.py` | `MeetingRecord.action_revision`、`apply_speaker_assignments` 4 步恢复 |
| `backend/app/storage/v1enh_repo.py` | Action Item CRUD、租约/单飞、筛选导出、删会清理、`SummaryRecord` CAS 接口 |
| `backend/app/domain/v1enh/action_items.py` | **新增**：ID、空白/供应商规范化、快照摘要、切窗、JSON v1 解析、反幻觉校验、合并计划 |
| `backend/app/domain/v1enh/export.py` | MD/CSV 10 列白名单本机导出与双条件公式/MD 转义 |
| `backend/app/domain/v1enh/usage.py` | `compute_llm_usage_spec`（`usg_{run_id}`） |
| `backend/app/domain/v1enh/service.py` | 行动项 7 方法编排、单飞与续租、导出校验 |
| `backend/app/api/schemas.py` | 行动项严格 Pydantic 模型 |
| `backend/app/api/routes_v1enh.py` | 7 个 REST 接口、`/export` 401-before-405、`Allow: GET`、查询参数严格校验 |
| `backend/tests/test_wave22_action_storage.py` | **新增**（7 tests） |
| `backend/tests/test_wave22_action_extract.py` | **新增**（4 tests） |
| `backend/tests/test_wave22_action_api_export.py` | **新增**（5 tests） |
| `backend/tests/test_v1enh_unit.py` | 版本断言更新至 v8 |
| `backend/tests/test_wave10_diarization.py` | 版本断言更新至 v8 |
| `backend/tests/test_wave14_usage_insights.py` | 版本断言更新至 v8 |
| `backend/tests/test_recluster.py` | 构造真实 v6 夹具并验证升级至 v8 |

- **Forbidden Modules 检查**：`backend/app/core/{feature_flags,config}.py`、`backend/app/mcp/**`、`backend/app/providers/**`、`backend/app/domain/v1enh/summary.py`、`frontend/**`、`e2e/**`、`scripts/**`、`tools/**`、`docs/00-ssot/**`、`docs/01-prd/**`、`AGENTS.md` 均**零改动**。
- **开关 / 环境变量 / 依赖**：零新增。

## 5. 回滚说明

- 代码全部位于隔离专题分支 `feat/wave-22-action-items-templates`，未 `push`、未合并至 `develop`/`main`。
- 物理库回滚遵循 Runbook §7.2：停写并保存 v8 一致副本，禁止自动删列/删表。

## 6. 交接给 M22-BE-003 与 M22-BE-004

### 交接给 `M22-BE-003`（内置纪要模板与 CAS 编辑）
- **`v1enh_repo.py`**：
  - `SummaryRecord` 字段：`['meeting_id', 'content_md', 'model', 'provider', 'is_mock', 'used_map_reduce', 'created_at', 'updated_at', 'template_id', 'revision']`
  - `upsert_summary_cas(self, *, meeting_id: str, content_md: str, template_id: str, model: str, provider: str, is_mock: bool, used_map_reduce: bool, expected_revision: int | None, usage_spec: UsageWriteSpec | None = None) -> SummaryRecord`（原子 CAS + 同事务写 `usage_records`）
  - `update_summary_content_cas(self, meeting_id: str, content_md: str, *, expected_revision: int) -> SummaryRecord | None`
  - `record_usage_if_meeting_exists(self, spec: UsageWriteSpec) -> UsageRecord | None`
  - `SummaryConflictError`（及 `CONFLICT_REASONS = ['already_processed', 'evidence_conflict', 'inflight_conflict', 'policy_conflict', 'replace_not_eligible', 'stale_input', 'stale_revision']`）
  - 向后兼容保留 `upsert_summary(..., template_id='prd_review')` 与 `update_summary_content(...)`（已改用 `write_transaction()`）。
- 共享文件交接：`service.py`、`routes_v1enh.py`、`schemas.py`、`errors.py`（已就绪，BE-003 可直接在此基础上接通模板选择、CAS 生成与编辑接口）。

### 交接给 `M22-BE-004`（MCP 只读行动项查询，另案放行）
- Schema v8 夹具与验证入口：`backend/app/storage/database.py` + `backend/tests/test_wave22_action_storage.py`（及 `test_s10a_original_8_mcp_tools_never_read_v8_tables_or_columns`）。
- 原八工具未作任何修改。

## 7. 首轮独立 Code Review 返工闭环（H-1/H-2、M-1～M-5、L-1～L-7）

首轮零上下文独立 Code Review 结论为 `NEEDS_REWORK`（0B / 2H / 5M / 7L + 测试缺口），已在 `F:\chongwu-projects\wt-wave-22` 逐条精准修复并通过全量回归：

| 编号 | 级别 | 修复摘要 | 落点 |
|---|---|---|---|
| **H-1** | High | `parse_action_items_json_v1` 新增 `tool_calls` 入参并拒绝任何非空 `tool_calls`（`502 PROVIDER_UNREACHABLE`, `details.reason="unexpected_tool_calls"`）；`_run_extract_leader` 传入 `response.tool_calls` | `action_items.py`、`service.py`、`test_wave22_action_extract.py` |
| **H-2** | High | `_run_extract_leader` 增加 `except asyncio.CancelledError:` 分支：若已消耗任意窗口 token 则结算已知消耗，调用 `finalize_extract_terminal(..., state="unknown", usage_spec=usage_spec)` 后重抛 `CancelledError` | `service.py`、`test_wave22_action_extract.py` |
| **M-1** | Medium | `_verify_schema_v8` 升级为严格结构校验：核验列 `(type, notnull, pk)`、表 `CHECK` 约束（含 `state IN ('pending','joined','committed','failed','unknown')` 与 `title = trim(title)`）、7 个显式索引的 `unique`/列序/部分 `WHERE`、全部 3 张新表外键、10 个触发器规范化定义 SQL | `database.py`、`test_wave22_action_storage.py` |
| **M-2** | Medium | `export_action_items_route` 显式检查 `_ALLOWED_EXPORT_QUERY_KEYS` 重复参数（`len(getlist(k)) > 1`），返 `422 VALIDATION_ERROR` 且零回显 | `routes_v1enh.py`、`test_wave22_action_api_export.py` |
| **M-3** | Medium | `verify_window_candidate` 要求 `cand_spk_id == sl.speaker_id` 或 `cand_spk_name in sl.full_text`，否则清空 `owner_speaker_id`/`owner_name` 并降为 `unverified` | `action_items.py`、`test_wave22_action_extract.py` |
| **M-4** | Medium | `reconcile_candidates` 对未核验的 `reassign`（命中已有任务）与未关联的未核验 `cancel` 均抛 `409 ACTION_ITEM_CONFLICT`（`details.reason="evidence_conflict"`），严禁静默覆盖或忽略 | `action_items.py`、`test_wave22_action_extract.py` |
| **M-5** | Medium | 提取单飞 `request_digest` 纳入 `input_digest`、`primary_profile_id` 与规范化 `base_url` | `service.py`、`test_wave22_action_extract.py` |
| **L-1** | Low | `DELETE /action-items/{item_id}` 校验 `raw_rev.isascii() and raw_rev.isdigit()`，防 Unicode 上标数字（如 `%C2%B2`）引发 `500` | `routes_v1enh.py`、`test_wave22_action_api_export.py` |
| **L-2** | Low | `logging.py` 查询串脱敏正则扩展覆盖 `/api/v1/meetings/{id}/action-items*` | `logging.py`、`test_wave22_action_api_export.py` |
| **L-3** | Low | `PATCH` 传入 `owner_speaker_id` 且 `owner_name=""` 时对齐 `POST`，解析为权威 `auth_name` | `v1enh_repo.py`、`test_wave22_action_storage.py` |
| **L-4** | Low | 手工 `source_utterance_id` 空白句校验改用 `_strip_unicode_ws()`，拦截纯零宽/BOM（`"\u200b\ufeff "`）句子 | `v1enh_repo.py`、`test_wave22_action_storage.py` |
| **L-5** | Low | `keep_edited` 删除 SQL 增加 `AND origin = 'ai' AND edited_by_user = 0` 纵深守卫 | `v1enh_repo.py` |
| **L-6** | Low | `delete_meeting` 取消并移除在途 leader 任务；joiner 无法挂载内存任务时调 `finalize_extract_terminal_request(..., state="failed")` 收口 `'joined'` 行 | `service.py`、`v1enh_repo.py` |
| **L-7** | Low | `register_extract_leader_or_joiner` 初始 `lease_ttl_ms` 封顶 `MAX_ACTION_EXTRACT_LEASE_MS`（`300_000` ms） | `v1enh_repo.py`、`test_wave22_action_storage.py` |
| **测试补强** | Low | 补齐真实有数据 `v7 → v8` 升级默认值断言、`tampered` 索引拒启、`DailyRotatingFileHandler` + `StreamHandler` 三出口脱敏、绕过 strip 直接测 `render_action_items_csv` 对 `\ufeff\u200b=1+1` / `\t@SUM(A1)` / `\r+1` / `\n-1` / `\u00a0-1` 的双条件公式防御 | `test_wave22_action_{storage,extract,api_export}.py` |

*注：未改动 `HEAD /api/v1/action-items/export`（契约要求覆盖 `POST/PUT/PATCH/DELETE`）。*

### 返工后最终门禁实测（`F:\chongwu-projects\wt-wave-22`）
- `git diff --check` → exit `0`（仅修改 9 个 Allowed-Module 文件，零 Forbidden Module 变更）
- `& $py tools/check-architecture.py` → **`Architecture gate PASSED: 5 checked rule(s), 0 skipped, 0 violations.`**（exit `0`）
- `& $py -m pytest ((Get-ChildItem -Path backend/tests -Filter "test_wave22_action*.py").FullName) -q -rs` → **`19 passed, 1 warning in 6.08s`**（0 failed / 0 skipped，exit `0`）
- `& $py -m pytest backend/tests -q -rs` → **`766 passed, 1 warning in 274.14s (0:04:34)`**（基线 747 + 新增 19，0 failed / 0 skipped，exit `0`）
- 真实云端调用仍保持 **`NOT_EXECUTED`**。

### 二轮复核（`M-NEW-1`）补强（仅测试文件，零生产代码变更）
- 将 `test_wave22_action_extract.py` 中的 `_test_m5` 替换为通过 `service.extract_action_items()` 端到端验证 `request_digest` 敏感性：
  - 等价规范化 `base_url`（`HTTPS://EXAMPLE.COM/v1/` vs `https://example.com/v1`）生成同一摘要并成功 `joined`；
  - 变更 `base_url`、`primary_profile_id` 或 `rename_speaker`（变更 `input_digest`）均返回 `409 inflight_conflict`；
  - leader 与 joiner 在途改名后双双收到 `409 stale_input`。
- 补充 `H-1` 端到端（`extract_action_items` 遇 `tool_calls` 返 `502 unexpected_tool_calls`）及 `L-6`（孤儿 joiner 收口为 `failed`、`delete_meeting` 取消在途 leader 且 `usage_records` 为 `0`）。
- 复测：`tools/check-architecture.py` `5/5 PASS`；`test_wave22_action*.py` → **`19 passed, 1 warning in 3.52s`**（0 failed / 0 skipped，exit `0`）。因零生产代码改动，全量 `766 passed` 基线有效。
