# M22-BE-003 验收与脱敏证据报告（四套内置纪要模板与版本保护，CCR-024 G1-07）

- **日期**：2026-12-25
- **岗位**：Backend（M22-BE-003，Wave 22 核心主线第 3 卡，P0）
- **工作区 / 分支**：`F:\chongwu-projects\wt-wave-22` / `feat/wave-22-action-items-templates`
- **前置基线**：`M22-BE-002`（`783d52c` + `a779a14` + `1c9716c`，台账闭合 `7d0f3d9`）
- **隔离解释器**：`F:\chongwu-projects\meeting-copilot\backend\.venv\Scripts\python.exe`，`PYTHONPATH=F:\chongwu-projects\wt-wave-22\backend`
- **导入核对**：`import app` 解析为 `F:\chongwu-projects\wt-wave-22\backend\app\__init__.py`（断言 `'wt-wave-22' in app.__file__` 通过，exit `0`）

## 1. 边界声明（Mock/Stub/Loopback vs 实云）

| 层级 | 覆盖内容 | 是否执行 |
|---|---|---|
| 本地真实 SQLite（`tmp_path` 文件库） | `upsert_summary_cas` 与 `usage_records` 同事务、`update_summary_content_cas` 版本并发、`409 SUMMARY_CONFLICT` 保留人工编辑、Map-Reduce 第 2 阶段失败结算第 1 阶段用量、删会后零补账、纪要与 `action_items` 看板双源隔离 | 已执行（本地文件库） |
| 协议桩 / 鸭子类型替身（`_DuckLLM` / `_StubRegistry`） | 4 套模板 Mock/短会/Map-Reduce 三路径、标题变体与伪标题/错序/多余/空节拒收、并发同目标合并与异目标 `409 inflight_conflict`、在途改稿冲突 | 已执行（Stub，**非 REAL 实云**） |
| 本地 FastAPI `TestClient` | `POST/GET/PUT /api/v1/meetings/{id}/summary` 严格 `extra="forbid"`、缓存优先、非法模板 `422`、旧无版本 `PUT` `422`、`confirm_overwrite` 校验、自由编辑放行 | 已执行（本地回环，**非外网**） |
| 真实云端（qwen-plus / DeepSeek 等付费 API） | 未获调用授权 | **NOT_EXECUTED** |

全程未调用任何外部域名或付费服务；所有测试 Token 均为合成占位串。

## 2. 验收标准逐条结果

### AC-1（S6：四套内置模板与严格语义校验）— PASS
- `backend/app/domain/v1enh/summary.py` 新增统一模板注册表 `SUMMARY_TEMPLATES`（`DEFAULT_SUMMARY_TEMPLATE_ID = "prd_review"`，`VALID_SUMMARY_TEMPLATE_IDS = ("prd_review", "weekly_sync", "tech_design", "brief_followup")`）：
  - `prd_review`：7 个有序 H2，Action Items 位次 `6`（默认，向后兼容 `SUMMARY_SECTION_HEADINGS`）。
  - `weekly_sync`：5 个有序 H2，Action Items 位次 `5`。
  - `tech_design`：6 个有序 H2，Action Items 位次 `6`。
  - `brief_followup`：4 个有序 H2，Action Items 位次 `3`。
- 消除旧 `num == "6"` 特判：`_match_required_heading` 按 `(template.sections, section.role)` 匹配，支持加粗、编号（`n.` / `n、`）、冒号变体，以及 `role == "action_items"` 的大小写与括号后缀变体。
- `_validate_summary_sections` 严格拒收：空输出、空节、代码围栏（`` ``` `` / `~~~`）伪标题、**四空格/Tab 缩进伪标题**、HTML 注释（单行/多行/未闭合）伪标题、重复 H2、**多余 H2**（`extra_sections`）、**错序 H2**（`out_of_order_sections`）；保留外层 `` ```markdown `` 围栏剥离与明确「无 / 暂无」正文。
- `get_summary_template` 遇未知模板直返 `422 VALIDATION_ERROR`（零输入回显，不回落默认值）。
- `_build_mock_summary` 与 `generate_meeting_summary` 覆盖 Mock / 短会 / Map-Reduce 三路径；严格遵守 19 号裁决不开放自定义 System Prompt；PRD 需求变更严禁编造出处；生成失败保留旧正文。

### AC-2（S6、S8：`extra="forbid"`、缓存优先与单版本 CAS）— PASS
- `backend/app/api/schemas.py`：`SummaryGenerateRequest` 与 `SummaryUpdateRequest` 改为 `_StrictModel`（`extra="forbid"`，拒 `system_prompt` / `tools` 等非法字段）；`SummaryUpdateRequest.expected_revision` 必填正整数（旧无版本覆盖返 `422`）；`SummaryResponse` 必返 `template_id`、`revision`（无默认值掩盖）。
- `backend/app/api/routes_v1enh.py`：显式透传 `template_id`、`revision`、`expected_revision`、`confirm_overwrite`。
- `backend/app/domain/v1enh/service.py`：
  - 任何请求先校验合法 `template_id`（`422`，即使已有缓存纪要亦校验）。
  - 已有纪要且 `force_regenerate=False`/缺省时缓存优先，零 LLM 调用、不加入在途重生，返回真实 `template_id` 与 `revision`（即使传入另一合法模板）。
  - 强制重生缺省沿用当前模板，显式指定才切换；覆盖必传 `expected_revision >= 1` 与 `confirm_overwrite=True`（缺则返回 `422`），版本不匹配返 `409 SUMMARY_CONFLICT`（`details.reason="stale_revision"`）。
  - `PUT` 自由编辑不套用严格标题校验，仅更新正文、`updated_at` 与 `revision`，保留原 `template_id` 与生成来源。
  - 在途生成键为 `(target_template_id, force_regenerate, cas_expected_rev)`：同意图合并、异意图返 `409 SUMMARY_CONFLICT`（`details.reason="inflight_conflict"`）。

### AC-3（S4、S6、S13：同事务用量、冲突/失败结算、删会零补账与看板隔离）— PASS
- `generate_meeting_summary` 通过 `SummaryUsageTracker` 在 Mock、每个 Map 阶段、Reduce 阶段完成后**立即**累计已知消耗。
- `service.py` 直接复用 `M22-BE-002` 交付的 `v1enh_repo.upsert_summary_cas`（纪要与 `usage_records` 同事务）和 `update_summary_content_cas`。
- Map-Reduce 部分阶段失败、Reduce 校验失败、在途 `PUT` 导致的 `409 SUMMARY_CONFLICT` 或取消（会议未删时）均通过 `record_usage_if_meeting_exists` 幂等结算已知消耗（`usg_{run_id}`）。
- `delete_meeting` 取消并移除在途纪要任务；删会后返 `404` 且零补账。
- 全程纪要操作不修改 `action_items` 或 `action_revision`。

## 3. 精确命令与退出码 / 通过失败跳过数

工作目录：`F:\chongwu-projects\wt-wave-22`

1. 导入隔离与空白检查：
   - `& $py -c "import app; print(app.__file__); assert 'wt-wave-22' in app.__file__"` → `F:\chongwu-projects\wt-wave-22\backend\app\__init__.py`（exit `0`）
   - `git diff --check` → 无输出（exit `0`）
2. 架构门禁：
   - `& $py tools/check-architecture.py` → `Architecture gate PASSED: 5 checked rule(s), 0 skipped, 0 violations.`（exit `0`）
3. 本卡新增测试（`test_wave22_summary_templates.py`）：
   - `& $py -m pytest backend/tests/test_wave22_summary_templates.py -q -rs` → **`8 passed, 1 warning in 3.45s`**（0 failed / 0 skipped，exit `0`）
4. 全量后端测试：
   - `& $py -m pytest backend/tests -q -rs` → **`774 passed, 1 warning in 219.59s (0:03:39)`**（基线 766 + 新增 8，0 failed / 0 skipped，exit `0`）
   - 唯一 warning 为既有 `fastapi/testclient.py` 的 `StarletteDeprecationWarning`。

## 4. 修改文件清单与边界检查

| 文件 | 变更性质 |
|---|---|
| `backend/app/domain/v1enh/summary.py` | 4 模板注册表、语义匹配、4 空格/Tab/多余/错序拒收、`SummaryUsageTracker`、三路径参数化 |
| `backend/app/domain/v1enh/service.py` | 单版本 CAS 状态机、按意图合并在途任务、冲突/部分失败用量结算、删会取消 |
| `backend/app/api/schemas.py` | `_StrictModel`、`SummaryGenerateRequest`、`SummaryUpdateRequest`（必填 `expected_revision`）、`SummaryResponse` 必返 `template_id`/`revision` |
| `backend/app/api/routes_v1enh.py` | 显式透传模板、版本与覆盖确认字段 |
| `backend/tests/test_wave22_summary_templates.py` | **新增**（8 tests） |
| `backend/tests/test_v1enh_api.py` | 既有 `PUT`/重生成调用点适配 `expected_revision`/`confirm_overwrite` |
| `backend/tests/test_wave21_be001_empty_response_isolation.py` | 适配版本化调用参数 |
| `backend/tests/test_wave21_be002_summary_coverage.py` | 适配版本化 `update_summary` |
| `backend/tests/test_wave21_int001_stop_summary.py` | 适配版本化调用及在途 `PUT` 竞争返 `409 SUMMARY_CONFLICT` |
| `backend/tests/test_wave21_r2_regressions.py` | 适配版本化 `force_regenerate` |

- **Forbidden Modules 检查**：`backend/app/storage/**`、`backend/app/mcp/**`、`backend/app/providers/**`、`backend/app/core/**`、`frontend/**`、`e2e/**`、`scripts/**`、`tools/**`、`docs/00-ssot/**`、`docs/01-prd/**`、`AGENTS.md` 均**零改动**。
- **开关 / 环境变量 / 依赖**：零新增。

## 5. 交接给 M22-FE-001

- `POST /api/v1/meetings/{meeting_id}/summary`：支持可选 `template_id`（4 枚举）、`force_regenerate`、`expected_revision`（首创可省/`0`，覆盖必传 `>=1`）、`confirm_overwrite`（覆盖必 `true`）；`extra="forbid"`。
- `GET /api/v1/meetings/{meeting_id}/summary`：必返 `template_id` 与 `revision`。
- `PUT /api/v1/meetings/{meeting_id}/summary`：必传 `content_md` 与 `expected_revision >= 1`（`extra="forbid"`）；过期返 `409 SUMMARY_CONFLICT`（`details.reason="stale_revision"`、`current_revision`）。
- 行动项 7 个接口与导出接口契约见 `M22_BE_002_ACCEPTANCE_REPORT.md`。

## 6. 独立 Code Review 复核与加固闭环

独立零上下文 Code Review 结论为 **`APPROVE_FOR_HANDOFF`**（0 Blocking / 0 High）。已一并收敛以下审查建议并完成全量复测：

- **严格布尔校验（Medium #1）**：`SummaryGenerateRequest` 对 `force_regenerate` 与 `confirm_overwrite` 增加 `mode="before"` 校验，拒绝 `1` / `"true"` 等宽松布尔转换（返 `422`）。
- **删会取消竞态返 `404` 信封（Medium #2）**：`generate_summary` 捕获 `asyncio.shield(task)` 传播的 `CancelledError`——若会议已删则抛出 `404 MEETING_NOT_FOUND` JSON 信封（零补账），否则原样重抛。
- **单次结算去重与正则收紧（Low）**：移除 `service.py` 中 `MEETING_ALREADY_ACTIVE` / `SUMMARY_CONFLICT` 处重复的 `_settle_partial_usage()` 调用（统一由外层 `except AppError:` 结算一次）；`_NUMBERED_H2_RE` 收紧为 `([1-9]\d*)` 并支持加粗标题外侧冒号剥离。
- **测试补强**：`test_wave22_summary_templates.py` 补齐严格布尔 `422`、首创传 `expected_revision > 0` 返 `409 stale_revision`、非法模板零回显、部分 Map-Reduce 失败 `usage_records` token `> 0` 与删会 `404 MEETING_NOT_FOUND`。
- **已知限制披露（Medium #3，跨模块）**：因 `backend/app/storage/**` 属 `M22-BE-003` 禁改模块，`upsert_summary_cas` 当前未接收 `input_digest`；若后续需在纪要生成在途检测 `rename_speaker` / 转写变更（`stale_input`），须在 `M22-BE-002` 存储接口另行扩参。

### 加固后最终门禁实测（`F:\chongwu-projects\wt-wave-22`）
- `git diff --check` → exit `0`
- `& $py tools/check-architecture.py` → **`Architecture gate PASSED: 5 checked rule(s), 0 skipped, 0 violations.`**（exit `0`）
- `& $py -m pytest backend/tests/test_wave22_summary_templates.py -q -rs` → **`8 passed, 1 warning in 1.96s`**（0 failed / 0 skipped，exit `0`）
- `& $py -m pytest backend/tests -q -rs` → **`774 passed, 1 warning in 220.17s (0:03:40)`**（0 failed / 0 skipped，exit `0`）
- 真实云端调用仍保持 **`NOT_EXECUTED`**。
