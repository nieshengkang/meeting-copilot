# M18-BE-001 后端日志按天滚动与脱敏诊断包导出 — 交付报告

> **未 commit / push**（主控负责集成与提交）。分支 `feat/wave-18-observability-recluster-update`，基线 `develop 9e96ea9`。

- **日期**：2026-12-14
- **依据**：[CCR-014](../../../ccr/CCR-014-observability-reentry-draft.md)（已批准）· [Issue M18-BE-001](../../../issues/wave-18/M18-BE-001.md) · [Contract 01 §3.7](../../../../docs/04-api/01-Local-Core-Contract-v0.1.md)
- **能力选择**：技能目录与 MCP 中无 Python 后端编码相关项，按 DIY 执行（仅用 `pwsh` + `read/write/edit`）。
- **状态**：首轮交付 AC-1~AC-5 通过；主控复审后追加 1 项裁决（开关关闭时 fail-closed），已落实，见 §8。

## 1. 改动清单

| 文件 | 类型 | 内容 |
|---|---|---|
| `backend/app/core/config.py` | 修改 | 新增 `RuntimeConfig.log_file_enabled`（默认 `True`）、`MC_LOG_FILE_ENABLED` 解析（非法值报 `ConfigError`）、`logs_dir` 属性（`MC_DATA_DIR/logs`） |
| `backend/app/core/logging.py` | 修改 | 新增 `DailyRotatingFileHandler`（`backend-YYYY-MM-DD.log` 按本机自然日滚动，惰性建目录）、`prune_log_files`（保留 7 天 + 总量 50 MB 超限删最旧，当日文件不删，非本前缀文件不动）、`iter_dated_log_files` / `is_daily_log_file_name`、`RecentErrorBufferHandler`（WARNING+ 内存环形缓冲）、`attach_handler_to_root`；`configure_logging` 增 `file_enabled` / `log_dir` / `retention_days` / `max_total_bytes` / `extra_handlers`（stderr 保留；文件 Handler 复用同一 `SecretRedactingFilter`；建目录失败只降级 stderr 不阻断启动） |
| `backend/app/domain/diagnostics/__init__.py` | 新增 | 领域包声明（不跨领域导入） |
| `backend/app/domain/diagnostics/ws_counter.py` | 新增 | `WSEventCounter`：线程安全的按事件名内存计数（只计名字，不碰 payload） |
| `backend/app/domain/diagnostics/export.py` | 新增 | 白名单组装：`build_settings_snapshot`（分节字段白名单 + 敏感键名剔除 + URL 凭据剥离 + `redact_text`）、`build_diagnostics_payload`（含 `runtime.log_file_enabled` / `runtime.logs_included` / `logs.included`）、`collect_log_files`（仅保留窗口内日志）、`load_log_file`（导出时二次脱敏 + 单文件 64 MiB 截断保护）、`build_diagnostics_zip`（只接受 `backend-YYYY-MM-DD.log` 名称；`include_logs=False` 时不写任何 `logs/` 条目） |
| `backend/app/api/routes_diagnostics.py` | 新增 | `GET /api/v1/diagnostics/export`（`Depends(require_auth_token)`；`application/zip`；`Content-Disposition: attachment; filename="meeting-copilot-diagnostics-YYYY-MM-DD.zip"`；`Cache-Control: no-store`）。开关关闭时不读取日志、不写 `logs/`（fail-closed）。未定义 Pydantic 模型，未改 `schemas.py` |
| `backend/app/main.py` | 修改 | 注册路由；`_CountingWSConnectionManager`（在 `_WSClient.send_event` 单点累加事件名）；`RecentErrorBufferHandler` 挂根 logger（`weakref.finalize` 随 app 回收摘除）；`run_server` 按 `log_file_enabled` / `logs_dir` 接线文件日志 |
| `backend/tests/test_diagnostics_logging.py` | 新增 | 15 项：滚动、7 天 / 50 MB 清理、开关、写入期脱敏、错误缓冲、`run_server` 接线 |
| `backend/tests/test_diagnostics_export.py` | 新增 | 17 项：401、zip 结构与白名单、注入假密钥、设置快照、正文 / 声纹 / 音频排除、日志窗口、只读、WS 计数、错误摘要、开关关闭（无残留 / 有残留历史日志）、领域纯函数 |
| `e2e/test_wave18_diagnostics_export.py` | 新增 | 2 项跨进程冒烟（真实子进程；关闭开关用例含「磁盘残留历史日志也不导出」） |
| `docs/04-api/01-Local-Core-Contract-v0.1.md` | 修改 | `MC_DATA_DIR` 说明更新、新增 `MC_LOG_FILE_ENABLED`、新增 §3.7 诊断包导出（含 fail-closed 条款）、修订记录 |
| `docs/07-testing/README.md` | 修改 | §3.1 / §3.2 套件矩阵、§5 Mock/Real 边界、§8 已知缺口 #2（CCR-014 重新入范围） |

## 2. Acceptance Criteria 逐条结论

| AC | 结论 | 证据 |
|---|---|---|
| AC-1 日志按天生成、保留 7 天、总量 ≤ 50 MB、`MC_LOG_FILE_ENABLED=false` 不落盘 | PASS | `test_prune_log_files_removes_files_older_than_retention_window`、`test_prune_log_files_deletes_oldest_until_total_within_budget`、`test_prune_log_files_never_deletes_active_file_or_foreign_files`、`test_daily_rotating_handler_writes_one_file_per_day`、`test_daily_rotating_handler_prunes_expired_and_over_budget_files_on_rotation`、`test_configure_logging_file_disabled_writes_nothing_and_keeps_stderr`、`test_run_server_wires_file_logging_switch`；e2e `test_wave18_file_logging_disabled_writes_nothing` |
| AC-2 zip 白名单；注入假密钥（API Key / Token / 代理密码）后包内任何文件都不出现 | PASS | `test_export_never_contains_injected_secrets`（API 同步 5 个假密钥 + 写入期日志行 + 模拟「同步前写入」的原始行 + 外部文件）、`test_settings_snapshot_whitelists_keys_and_strips_url_credentials`、`test_export_settings_snapshot_reflects_saved_settings_without_credentials`；e2e 主用例第 8 / 10 / 11 步。变异校验：把导出期 `redact_text` 置空后同一断言立即失败（实测 `mutated export leaks: True`） |
| AC-3 不含音频 / 转写正文 / 知识库正文 / 声纹向量 | PASS | `test_export_excludes_transcript_kb_voiceprint_and_audio_content`（utterances / segments / kb_chunks / speakers.embedding_blob / `kb_files/diag.txt` / `audio/loopback.wav` 全部落库落盘后断言标记不出现，并回查标记确实存在）；e2e 真实 KB 上传 + JSON 回放 `transcript.final` 文本 + 声纹行 + 音频文件 |
| AC-4 无 Token `401`；会议 / 知识库内容不因导出而改变 | PASS | `test_export_requires_token`（无 / 空 / 错 Token）；`test_export_is_read_only`（7 张表计数 + `/settings` `/meetings` `/kbs` 前后一致）；e2e 第 12 步 |
| AC-5 Contract 01 增补；`docs/07-testing` 同步 | PASS | Contract 01 §1 环境变量表、§3.7、§5 修订记录；`docs/07-testing/README.md` §3.1 / §3.2 / §5 / §8 |
| 复审追加：开关关闭时 fail-closed（无 `logs/`，标志正确） | PASS | `test_export_when_file_logging_disabled`、`test_export_omits_historical_logs_when_file_logging_disabled`（磁盘预置 3 个历史日志 → zip 仅 2 个 JSON，`log_file_enabled=false` / `logs_included=false` / `logs.included=false`）；e2e 关闭开关用例 |

## 3. 真实命令与结果

环境：`F:\chongwu\meeting-copilot\backend\.venv\Scripts\python.exe`（Python 3.13.14，pytest 9.2.0），工作目录 `F:\chongwu\wt-wave-18`。

| 命令 | 结果 |
|---|---|
| `pytest backend/tests/test_diagnostics_logging.py backend/tests/test_diagnostics_export.py -q -rs` | `32 passed, 1 warning in 3.43s`（exit 0） |
| `pytest e2e/test_wave18_diagnostics_export.py -q -rs` | `2 passed in 12.03s`（exit 0，0 skip） |
| `python tools/check-architecture.py` | `Architecture gate PASSED: 5 checked rule(s), 0 skipped, 0 violations.`（74 / 31 / 13 / 12 / 69 文件；exit 0） |
| 关联回归：`pytest backend/tests/test_config_and_startup.py test_security_and_logging.py test_ws_events.py test_settings_and_secrets.py test_explain_api_and_ws.py test_realtime_api_and_replay.py test_production_realtime_mode.py -q` | `87 passed`（exit 0；首轮交付后执行，复审改动仅限 diagnostics 模块 / 测试 / 文档，未重跑） |
| 变异校验（临时脚本，未改仓库文件） | 正常导出 `leaks: False`；置空导出期脱敏后 `leaks: True` |

说明：

- PowerShell 不展开通配符，pytest 9.2 也不代为展开，`pytest backend/tests/test_diagnostics*.py -q` 会报 `file or directory not found`；请用上面的显式文件名，或 `(Get-ChildItem backend/tests/test_diagnostics*.py).FullName`。
- 未跑 `pytest backend/tests` 全量与 `pytest e2e` 全量（按主控指示只跑相关文件，避免并行负载超时）；全量门禁留给 `M18-QA-001`。

## 4. Mock / Real 边界

| 能力 | 本次证据 | 边界 |
|---|---|---|
| 文件日志滚动 / 清理 / 开关 | REAL（真实 Handler、真实文件、真实子进程） | 跨午夜滚动用注入时钟单测；真机跨天长跑 NOT_EXECUTED |
| 诊断包导出 | REAL（真实 HTTP 401、真实 zip、真实 SQLite / KB 上传 / JSON 回放） | — |
| ASR / LLM / Embedding | **Mock**（`development` profile，`is_mock=true`） | 真实云端 Key、真实声卡 NOT_EXECUTED；导出路径本身不调用任何 provider |
| 密钥脱敏 | REAL（`SecretRedactingFilter` 写入期 + 导出期二次脱敏） | 注入的均为假密钥；未用真实 Key |
| Electron 主进程日志 / 启动窗入口 | NOT_EXECUTED | 属 `M18-FE-001` |

## 5. 范围与实现说明

1. **WS 计数落点**（主控裁决：保持现状，不改 `ws_events.py`）：`backend/app/api/ws_events.py` 不在 Allowed Modules 内，未改网关模块；在 `main.py` 用 `_CountingWSConnectionManager.register` 包住 `_WSClient.send_event`（唯一发送收口），发送成功后按事件名累加。契约不变，payload 不被读取。
2. **计数语义**（主控裁决：维持现状）：统计「成功发往客户端的帧」；无客户端连接时被丢弃的事件不计；进程内存计数，重启归零。
3. **50 MB 上限**（主控裁决：维持现状，不分卷）：每写入 1 MiB 及每次跨日时清理；当日文件永不删除。
4. **文档计数**（主控裁决：主控集成时统一回填）：`docs/07-testing/README.md` 中 `backend/tests` 26→28、`e2e` 10→11 为本任务增量，可能与其他 Worker 冲突。
5. 已按 `w18-fe` 的询问回传响应头约定（zip / 文件名 / 标准错误信封），并在 fail-closed 改动后同步了 `diagnostics.json` 的标志字段。

## 6. 遗留与风险

- 单日日志单独超 50 MB 时总量会超限；后端日志量级下不预期发生（主控裁决：不分卷）。
- 开关关闭（`MC_LOG_FILE_ENABLED=false`）时，磁盘上已有的历史日志文件**不会被删除**，只是不进诊断包；重新开启后这些文件会再次进入保留窗口。
- 诊断包不含崩溃 dump / 用户截图（CCR-014 §5 留待后续裁决）。
- `recent_errors` 与日志文件本身可能包含业务错误文本；已做脱敏与长度截断（1000 字符 / 最多 20 条），但未做正文级过滤——依赖现有代码「不记录请求体 / 响应体」的约定。
- 导出为同步内存打包（zip ≤ 约 50 MB 日志 + 64 MiB 单文件截断保护）；极端日志量下的内存峰值未做压测。
- 回滚：`MC_LOG_FILE_ENABLED=false` 关闭落盘（同时诊断包不再含日志）；移除 `app.include_router(diagnostics_router)` 即下线接口。无 Schema / 数据迁移。

## 7. BLOCKER

无。

## 8. 复审 / 裁决落实（2026-12-14，主控复审后）

| 裁决 | 落实 |
|---|---|
| 1. WS 计数落点保持 `main.py` 包 `send_event`，不改 `ws_events.py` | 未改动 `ws_events.py`；实现保持原样 |
| 2. 计数语义维持现状 | 写入 §5 第 2 条 |
| 3. 50 MB 上限维持现状，不分卷 | 写入 §5 第 3 条与 §6 第 1 条 |
| 4. `07-testing` 数量由主控统一回填 | 写入 §5 第 4 条；文档其余内容保留 |
| 5. 开关关闭时 fail-closed：诊断包不含 `logs/`，`diagnostics.json` 记录 `log_file_enabled: false` 与 `logs_included: false` | 已实现：路由在开关关闭时不读取日志；`build_diagnostics_payload` 在 `logs_included=False` 时清空清单；`build_diagnostics_zip(include_logs=False)` 不写任何 `logs/` 条目。字段：`runtime.log_file_enabled`、`runtime.logs_included`、`logs.included`（原 `runtime.file_logging_enabled` 更名为 `log_file_enabled`）。开关开启时行为不变（`logs_included=true`）。Contract 01 §3.7 已补 fail-closed 条款 |

新增 / 调整测试：

- 新增单测 `test_export_omits_historical_logs_when_file_logging_disabled`：磁盘预置 3 个历史日志 → zip 仅 `diagnostics.json` / `settings.json`，无 `logs/` 条目，`log_file_enabled=false` / `logs_included=false` / `logs.included=false`，磁盘文件仍在。
- 调整 `test_export_when_file_logging_disabled`、`test_export_zip_structure_headers_and_whitelist`、`test_collect_log_files_and_zip_whitelist`（新增 `include_logs=False` 分支）。
- e2e 关闭开关用例追加：先断言后端未创建 `logs/`，再预置一个残留日志文件并重新导出，断言 zip 无 `logs/`、标志为 `false`。

真实命令与结果（复审改动后重跑）：

| 命令 | 结果 |
|---|---|
| `pytest backend/tests/test_diagnostics_logging.py backend/tests/test_diagnostics_export.py -q -rs` | `32 passed, 1 warning in 3.43s`（exit 0） |
| `pytest e2e/test_wave18_diagnostics_export.py -q -rs` | `2 passed in 12.03s`（exit 0，0 skip） |
| `python tools/check-architecture.py` | `Architecture gate PASSED: 5 checked rule(s), 0 skipped, 0 violations.`（exit 0） |

仍未 commit / push。
