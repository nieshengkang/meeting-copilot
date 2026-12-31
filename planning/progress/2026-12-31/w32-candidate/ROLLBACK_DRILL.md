# Wave 32 回退演练报告（M32-OPS-001 / ROLLBACK_DRILL）

- **执行日期**：2026-12-31
- **工作树 / 分支**：`F:/chongwu-projects/meeting-copilot-w32-b4`（`feat/wave32-batch4`）
- **关联验收项**：`W32-07-01`、`W32-07-03`、`W32-07-04`
- **边界声明**：`synthetic_only: true`、`not_b3_holdout: true`、`real_user_data_linkage: "NONE"`、`release_ready: false`

## 1. 默认 Fail-Closed 开关与构建隔离基线

所有 Wave 32 开关在默认开发态、默认生产态与冻结规范中均保持关闭（`fail-closed`），与 J4 候选严格互斥：

1. **后端运行与包初始化（[backend/app/agent/__init__.py](file:///F:/chongwu-projects/meeting-copilot-w32-b4/backend/app/agent/__init__.py)）**：
   - `W28_AGENT_BUILD_DEFAULT = False`
   - `W29_AUDIT_BUILD_DEFAULT = False`
   - `W30_LINEAGE_BUILD_DEFAULT = False`
   - `W31_VALIDATION_BUILD_DEFAULT = False`
   - `W32_HANDOFF_BUILD_DEFAULT = False`
   - `is_w32_handoff_build()` 在非冻结态（`getattr(sys, "frozen", False) == False`）或未满足 `is_w31_validation_build()` 时恒返回 `False`，且禁止通过 `SourceFileLoader` 外部松散文件启用，只能由受控 PYZ 内编译模块 `_w32_build_flags.W32_HANDOFF_BUILD` 逐级开启。
2. **后端冻结规范静态核查（[backend/meeting_copilot_backend.spec](file:///F:/chongwu-projects/meeting-copilot-w32-b4/backend/meeting_copilot_backend.spec)）**：
   - 未触发 PyInstaller 真实打包（`pyinstaller_invoked: false`，见 `FROZEN-W32 = NOT_EXECUTED`）。
   - `MC_W28_FREEZE_VARIANT` 默认 `"ordinary"`，`MC_W32_HANDOFF_BUILD` 默认未设置（`False`）；若设为 `true` 但缺 `MC_W29_AUDIT_BUILD=true`、`MC_W30_LINEAGE_BUILD=true` 或 `MC_W31_VALIDATION_BUILD=true` 会立即 `raise SystemExit`。
   - `_W28_EXCLUDED_PACKAGES` 明确包含 `"app.agent.receipts"`、`"app.agent.tasks.handoff"`、`"_w32_build_flags"`；`_candidate_filter` AST 静态检查覆盖 `"w28"`、`"w29"`、`"w30"`、`"w31_missing_w32_global"`、`"w31"`、`"w32"` 共 6 种过滤模态，`ordinary` 及 `w28..w31` 均排除 Wave 32 独占模块。
3. **前端构建开关静态核查（[frontend/vite.config.ts](file:///F:/chongwu-projects/meeting-copilot-w32-b4/frontend/vite.config.ts)）**：
   - 默认 `W32_HANDOFF_BUILD` 未设置（`false`），`__W32_HANDOFF_BUILD__` 在 `development`、`production`、`j4`、`w28`、`w29`、`w30`、`w31` 共 7 个模式下均强锁为 `false`。
   - `mode === 'production'` 与 `isJ4Mode` 强制锁定所有 Agent 编译位为 `false`；同时开启 `W32_HANDOFF_BUILD`（或 `mode='w32'`/`'w32-files'`）与 `J4_BUILD_ENABLED=true`（或 `mode='j4'`）会直接抛出 `Error('W32_HANDOFF_BUILD is mutually exclusive with J4 build')`。
   - `w32` 模式开启 `__W32_HANDOFF_BUILD__ = true` 时不强开 `__W31_LOCAL_FILES_BUILD__`。

## 2. 渐进式开关关闭回退演练（`W32 -> W31 -> W30 -> W29 -> W28 -> ordinary`）

通过 [scripts/acceptance/w32_agent_smoke.py](file:///F:/chongwu-projects/meeting-copilot-w32-b4/scripts/acceptance/w32_agent_smoke.py) 在隔离临时目录 `MC_DATA_DIR` 下依次关闭各级开关，并将结果归档于 [w32_smoke_summary.json](file:///F:/chongwu-projects/meeting-copilot-w32-b4/planning/progress/2026-12-31/w32-candidate/w32_smoke_summary.json)：

| 回退阶段 | 开关配置 | `GET /api/v1/agent/capabilities` | 被拦截/关闭路由行为 | 既有旧能力回归 |
|---|---|---|---|---|
| 基线 `w32` | `w32_handoff_enabled=True`（real `127.0.0.1` loopback） | `200` · `version="w32.1"` · **17 字段**（`handoff=true`, `handoff_max_items=64`, `handoff_permit_ttl_sec=10`） | 未鉴权访问返回 `401` | 9 项旧端点全部 `200` |
| Step 1: `W32 -> W31` | 关闭 `w32_handoff_enabled`，保持 `W31` | `200` · `version="w31.1"` · **14 字段** | `POST /tasks`（`kind="handoff"`，在 `parse_create_payload` 前）返回 `404` | — |
| Step 2: `W31 -> W30` | 关闭 `W31`，保持 `W30` | `200` · `version="w30.1"` · **11 字段** | `POST /tasks`（`validation`、`handoff`）返回 `404` | — |
| Step 3: `W30 -> W29` | 关闭 `W30`，保持 `W29` | `200` · `version="w29.1"` · **7 字段** | `POST /tasks`（`lineage`、`handoff`）返回 `404` | — |
| Step 4: `W29 -> W28` | 关闭 `W29`，保持 `W28` | `200` · `version="w28.1"` · **4 字段** | `POST /tasks`（`audit`、`handoff`）返回 `404` | — |
| Step 5: `W28 -> ordinary` | 全候选开关 `False`（真实 `python -X utf8 -m app.main` `127.0.0.1` 子进程） | `404` | `POST /tasks`（`kind="handoff"`）返回 `404`；链路保护与 J4 互斥均抛 `ConfigError`；子进程干净退出 | 9 项旧端点全部 `200`（`health`, `kbs`, `meetings`, `summary`, `summary/export` md/html/docx, `default_terms`, `explain_segments`） |

- **默认只读 MCP 基线回退验证**（隔离 stdio 子进程 `python -X utf8 -m app.mcp_server`）：
  - `exit_code = 0`，`server_name = "meeting-copilot-mcp"`，`tool_count = 8`（`list_meetings`、`get_meeting`、`get_transcript`、`get_summary`、`search_meetings`、`search_kb`、`list_terms`、`get_usage`），`prompts/list` 返回 JSON-RPC `-32601`，只读 SQLite 文件无任何字节变更（`db_unchanged: true`）。

## 3. 故障注入与 Fail-Closed 生命周期验证（`W32-07-03`）

| 故障 / 重放场景 | 预期机制 | 本次实测结果 |
|---|---|---|
| 运行时依赖缺失（`probe_handoff_runtime` 失败 / 缺 `handoff_receipt_store` 或 `handoff_graph_factory`） | `fail-closed`，不降级至 Mock，不拖垮 `/health` | `/api/v1/health = 200`；`/capabilities = 503`；`POST /tasks (handoff) = 503`；`zero_mock_fallback = true` |
| `runtime_profile="production"` 未配真实模型 | 严禁静默降级至 Mock；`handoff` 零模型外呼 | `llm_mock` / `llm_missing_profile` / `embedding_mock` / `asr_mock` 均抛 `PROVIDER_NOT_CONFIGURED`；`handoff` 触发 `0` 次 LLM / Embedding / ASR 调用 |
| HTTP 重放与释放 | `pause_id` 仅单次有效，释放后立即不可再访问与恢复 | 同一 `pause_id` 重放返回 `409`；`release_task` 返回 `200`，随后 `GET` 与 `POST /resume` 均返回 `404`，`revoked_on_release = true` |
| `HandoffReceiptStore` 一次性许可与重启失效 | 纯内存单调时钟（`TTL=10s`），不写 SQLite/J4/磁盘 | 第 1 次 `consume_permit` 成功，第 2 次拒绝；新实例模拟重启后拒绝旧 `receipt_id`；`revoke_meeting`、`10s` 超时与 `close()` 后均拒绝消费，`close()` 后签发返 `503` |

## 4. 数据回滚成本与不可撤回剪贴板风险提示

1. **零 Schema 与零数据回滚成本**：
   - SQLite `schema_version` 维持 `8`，J4 隔离表计数为 `0`（`j4_tables_count = 0`）。
   - 交接草稿（前端内存态）、逐字预览与 `HandoffReceiptStore` 许可账本均为纯进程内存态，不写 SQLite、不写本地文件、不写浏览器持久化存储，默认用户数据目录（`%APPDATA%\Meeting Copilot`）零触碰。
   - 生产回退操作仅需保持 `MC_W32_HANDOFF_BUILD=false` 与 `W32_HANDOFF_BUILD=false`（或下发无候选开关的 `ordinary`/`w31` 构建）并重启本地服务，即可销毁内存草稿与未消费许可，无任何迁移或数据清理代价。
2. **明确风险提示（无法撤回已复制剪贴板内容）**：
   - **已由用户手动确认复制到操作系统剪贴板的文本无法可靠撤回或销毁**（Windows 剪贴板历史、云剪贴板同步或其他驻留剪贴板监听应用可能已经读取或缓存副本）。关闭功能开关或执行回退仅能停止后续生成与复制许可签发，因此前端界面在「确认复制一次」前必须持续明确提示用户该不可逆风险。
