# 07-testing — 测试矩阵与验收标准

> 权威链位置：SSOT > PRD 与裁决 > 技术基线 > Schema > API 契约 > **本目录** > 工程规范。
> 本目录定义「测什么、怎么测、什么算通过、哪些只能算 Mock」。实测证据归档在 `planning/progress/<YYYY-MM-DD>/<topic>/`。

## 1. Anti-Fake 铁律

1. **Mock / Fixture 通过 ≠ 真实联调通过**；
2. **模拟器 / 桌面浏览器通过 ≠ 物理真机通过**；
3. **单测通过 ≠ 跨模块并发与幂等安全**。

所有核心路径（认证、状态机流转、并发互斥、密钥零明文、音频零落盘）必须落为自动化测试；报告中必须显式标注 `provider=mock` / `is_mock=true` 与 `NOT_EXECUTED` 范围。

## 2. 门禁与命令

| 检查 | 命令 | 范围 | CI Job |
|---|---|---|---|
| 架构静态门禁 | `python tools/check-architecture.py` | 5 条红线（`NO_WILDCARD_BIND` / `NO_CROSS_DOMAIN_IMPORT` / `NO_API_DIRECT_SQLITE` / `NO_PROVIDER_IMPORT_API` / `NO_RENDERER_NODE_IMPORT`） | `architecture-gate`（始终运行） |
| 门禁自测 | `python -m unittest discover -s tools -p "test_*.py"` | 门禁脚本正反例 | `architecture-gate` |
| 治理基线 | 仓库文件存在性与合并冲突标记扫描 | `AGENTS.md` / `WORK_STATE.md` / `WORK_EXECUTION_PROTOCOL.md` / `.ai/OWNERSHIP.md` | `governance-check` |
| 后端测试 | `pytest backend/tests` | 单元 + 契约 + 集成（`TestClient`） | `backend`（Python 3.11） |
| 前端检查 | `npm --prefix frontend run typecheck && npm --prefix frontend test && npm --prefix frontend run build` | TS 类型、Vitest、渲染层与 Electron 主进程构建 | `frontend`（Node 22） |
| 跨进程契约冒烟 | `pytest e2e/ -v -rs` | 真实启动 Python 子进程 + REST / WS / KB / 回放 / 解释 / 追问 / 纪要 / 用量 | `contract-smoke` |

CI 触发：PR 与 push 到 `develop` / `main`；PR 按改动路径分类（宁多跑不漏跑），push 到受保护分支跑全量。

## 3. 测试套件矩阵

### 3.1 `backend/tests/`（32 个文件）

| 领域 | 文件 | 覆盖要点 |
|---|---|---|
| 本地只读 MCP（Wave 20） | `test_mcp_server.py`、`test_mcp_wal_concurrency.py` | JSON-RPC 2.0 stdio 帧（initialize / tools/list / tools/call）、8 个只读工具、只读断言（写 SQL 必须失败）、不暴露字段（explanations / meeting_qas / utterance_voiceprints / app_settings / 密钥）、本地 BM25 仅限、零网络、返回上限、WAL 并发、`python -m app.mcp_server` 子进程 stdio 冒烟 |
| 启动 / 配置 / 安全 | `test_config_and_startup.py`、`test_security_and_logging.py`、`test_settings_and_secrets.py`、`test_connectivity.py`、`test_network_policy.py` | 环回强制、token 鉴权（401 / 4401）、`server.ready` 握手、日志脱敏、设置默认值与密钥零落盘、连通性测试、NetworkPolicy（auto / direct / system / custom、错误分类、上游错误透传） |
| 可观测性（Wave 18） | `test_diagnostics_logging.py`、`test_diagnostics_export.py` | 日志按天滚动、7 天保留与 50 MB 清理（删最旧 / 保留当日）、`MC_LOG_FILE_ENABLED=false` 不落盘、写入期脱敏、诊断包 zip 白名单与黑名单、注入假密钥后包内不出现、无 Token `401`、导出只读、WS 事件按名计数、最近错误摘要脱敏 |
| 声纹重聚类（Wave 18） | `test_recluster.py` | 逐句声纹落库（仅 192 维向量）、Schema v7 迁移与级联、numpy 平均链接聚类、建议只读幂等、应用后归属 / 质心一致、空说话人移除规则（未改名才移除） |
| 知识库 | `test_kb_api.py`、`test_kb_parser_and_chunker.py`、`test_kb_multi_format_parser.py`、`test_kb_large_table_chunking.py`、`test_kb_embedding_and_search.py`、`test_meeting_kb_scope.py` | 多库 CRUD、7 种格式解析、10,000 行保护、`>1,200` 字表格整行切分 + 表头复写、冲突策略、RRF 混合检索、重建索引、会议知识库作用域 |
| 实时链路 | `test_realtime_api_and_replay.py`、`test_realtime_audio_and_asr.py`、`test_audio_wasapi_lifecycle.py`、`test_production_realtime_mode.py`、`test_meeting_startup_recovery.py` | 双路会话、回放、30s 环形缓冲、去重、WASAPI 生命周期与 3 次重试、生产态禁止 Mock 降级、孤儿会议收口 |
| ASR / 声纹 | `test_dashscope_asr_and_proxy.py`、`test_volcengine_asr.py`、`test_asr_hotwords_and_qwen3.py`、`test_wave10_diarization.py` | 百炼 / 火山 / 腾讯协议、热词三级聚合与上限、逐字时间戳、CAM++ 在线聚类与跨会议声纹 |
| 解释 / 追问 | `test_explain_api_and_ws.py`、`test_explain_segmenter_and_rag.py` | 分段阈值、2 路并发、背压合并、超时与备用模型、反幻觉铁律、流式事件 |
| 纪要 / 术语 / 用量 | `test_v1enh_api.py`、`test_v1enh_unit.py`、`test_wave14_usage_insights.py` | 7 段纪要与 Map-Reduce、术语抽取与冲突、按服务商拆分与按日趋势、单价表 |
| WebSocket 网关 | `test_ws_events.py` | 信封校验、ping / pong、control 状态机、错误事件 |

### 3.2 `e2e/`（12 个文件，跨进程契约冒烟）

`test_m1_contract_smoke.py`（握手 / 鉴权 / 设置持久化 / 密钥 / 连通性） · `test_m2_kb_smoke.py`（知识库全链路） · `test_m3_realtime_smoke.py`（设备枚举 / 回放 / 转写 / 去重 / 零音频残留） · `test_m4_mvp_explain_ask_smoke.py`（分段 / 四块流式解释 / 出处 / 追问） · `test_m5_v1_enhancements_smoke.py`（纪要 / 历史搜索 / 术语 / 用量 / 级联删除） · `test_m7_kb_scope_smoke.py`（会议知识库作用域） · `test_wave11_multi_format_kb_smoke.py`（多格式与大表） · `test_wave12_volcengine_asr_and_hotwords_smoke.py`（火山 / 百炼协议与热词） · `test_wave14_usage_insights_smoke.py`（用量洞察） · `test_wave16_retrieval_eval_smoke.py`（检索评测 Mock 端到端） · `test_wave18_diagnostics_export.py`（诊断包导出：401 / zip 结构 / 假密钥与正文不出现 / 导出只读 / 关闭文件日志不落盘） · `test_wave18_recluster.py`（重聚类建议 / 应用 / 409 / 声纹清理覆盖）。

### 3.3 `frontend/tests/`（57 个文件，Vitest + jsdom）

| 分组 | 文件 |
|---|---|
| 契约与服务层 | `apiClient`、`kbApiClient`、`wsClient`、`realtimeContract`、`m4ExplainAskContract`、`m5Contract05Api` |
| 状态仓库 | `kbStore`、`meetingStore`、`settingsStore`、`m4MeetingStore` |
| Electron 主进程 / preload | `backendManager`、`secretStore`、`systemProxy`、`settingsImportMerge`、`settingsTransfer`、`settingsTransferUi`、`windowPrefs`、`preloadSandbox` |
| 页面与组件 | `meetingPage`、`m4MeetingPage`、`m4FloatingOverlay`、`knowledgeBasePage`、`m5HistoryPage`、`m5GlossaryAndHighlight`、`m5UsageAndPolish`、`layoutAndPreviewWidth`、`streamingFollowScroll`、`meetingKbScope`、`settingsPageM3`、`v101SettingsUxAndDashScope`、`networkSettings`、`productTour` |
| 阶段专题 | `m6Phase1ShellAndTheme`、`m6Phase2MeetingFullscreenAndDial`、`m6Phase2SettingsHub`、`m6Phase3KbAndHistory`、`wave8UxRedesign`、`wave10DiarizationUx`、`wave12AsrProvidersUx`、`wave13VisualRefresh`、`wave14UsageInsights`、`wave15LoadingAndFirstLaunch`、`windowChromeAndSplash`、`productionModeAndReadiness` |

### 3.4 `tools/`

`test_check_architecture.py`：门禁脚本的正例与反例夹具（10 项）。
`test_retrieval_eval.py`：检索评测指标与 golden set 校验（28 项，`M16-QA-001`）；`tools/eval/retrieval_eval.py` 为评测主脚本（`--embedding mock|openai`）。

## 4. 验收标准（Definition of Done）

1. 当前任务的 Acceptance Criteria 逐条满足；
2. 第 2 节命令全部通过，并给出**精确命令与真实结果**；
3. 明确标注 Mock / Replay 与真实链路边界（`is_mock`、CI Summary 的 Anti-Fake 披露）；
4. 无未披露的 Contract / Schema / 开关变更；
5. 关键验收证据归档至 `planning/progress/<YYYY-MM-DD>/<topic>/`；
6. 测试未通过时不得声称完成；新增高风险能力默认 `fail-closed`。

## 5. Mock / Real 边界

| 能力 | Linux CI | Windows 真机 | 证据来源 |
|---|---|---|---|
| 进程握手 / 鉴权 / 设置持久化 / 密钥零明文 | **REAL**（真实子进程 + SQLite） | REAL | `e2e/test_m1_contract_smoke.py` |
| 文件日志按天滚动 / 诊断包导出（Wave 18） | **REAL** 子进程 + 真实 zip + 真实 SQLite / KB 上传 / JSON 回放；ASR / LLM / Embedding 为 **Mock**（`is_mock=true`）；Electron 主进程日志 **NOT_EXECUTED**（`M18-FE-001`） | REAL | `e2e/test_wave18_diagnostics_export.py` |
| 逐句声纹 / 全局重聚类（Wave 18） | **REAL** 子进程 + 真实 SQLite / WebSocket；声纹向量为合成 192 维；真实 CAM++ 模型 **NOT_EXECUTED** | REAL | `e2e/test_wave18_recluster.py` |
| 知识库解析 / 分块 / 混合检索 | REAL 解析 + **Mock Embedding**（64 维，`is_mock=true`） | REAL 解析 + 真实 Embedding（需 Key） | `e2e/test_m2_kb_smoke.py` 等 |
| 音频采集 | **NOT_EXECUTED**（Mock 设备） | REAL（WASAPI Loopback / 麦克风） | `scripts/verify_windows_live_readiness.py` |
| 实时 ASR | Replay / Mock ASR | REAL（需火山 / 百炼 / 腾讯 Key） | `e2e/test_m3_realtime_smoke.py`、`scripts/acceptance/` |
| LLM 解释 / 追问 / 纪要 | **Mock LLM** | REAL（需 Key） | `e2e/test_m4_*`、`test_m5_*` |
| 本地声纹分离 | 模型缺失时 `unavailable` | REAL（`sherpa-onnx` + Pyannote + CAM++） | `scripts/verify_diarization_real_models.py` |
| Electron DPAPI / 悬浮窗 / 托盘 / 全局快捷键 | **NOT_EXECUTED** | REAL（人工验收 + Playwright 视觉校验） | `planning/progress/**/ACCEPTANCE_REPORT.md` |
| 冻结后端与安装包 | **NOT_EXECUTED** | REAL（PyInstaller 冻结冒烟 12 项 + NSIS 打包 + SHA256） | `scripts/smoke_frozen_backend.py`、`scripts/build-win-installer.ps1` |

`scripts/smoke_frozen_backend.py` 的 12 项冻结真冒烟：`server.ready` 握手 · `GET /api/v1/health` · `GET /api/v1/audio/devices` · `GET /api/v1/speakers` · WS `status.diarization_backend=sherpa_onnx` · `.docx` 上传 · 混合检索 Top-1 · `.pdf` 上传与检索 · `.xlsx` 上传与多块表格检索 · 转写导出 `srt/vtt/txt/md` 与纪要导出 `md/docx/html` 及无 Token `401`（`M17-QA-001`） · `PUT /api/v1/settings`（火山 Seed-ASR / 百炼 Qwen3-Realtime） · `GET /api/v1/usage/by-provider` 与 `/usage/daily`。

## 6. 本机实测基线（2026-12-11，Windows 10/11 x64，Python 3.13.14，Node 22）

| 检查 | 命令 | 结果 |
|---|---|---|
| 架构门禁 | `python tools/check-architecture.py` | 5/5 PASS，0 违规（66 / 24 / 12 / 12 / 70 文件） |
| 门禁自测 | `python -m unittest discover -s tools -p "test_*.py" -q` | 10/10 OK |
| 后端 | `pytest backend/tests -q` | 276 passed（含工作区在途的 3 项新增用例） |
| 前端 | `npm --prefix frontend test` | 44 files / 203 passed，0 skipped（清理遗留组件后） |
| 契约冒烟 | `pytest e2e -q` | 27 passed（本机代理环境变量保持不变） |
| Wave 16 收口（2026-12-12，worktree `wt-wave-16`） | 架构 + tools + BE + E2E + FE 全量 | 架构 5/5、tools 38、后端 293 passed、e2e 30 passed（0 skip）、前端 typecheck + 48 files / 219 passed + build；证据见 [Wave 16 验收报告](../../planning/progress/2026-12-12/wave-16-acceptance/ACCEPTANCE_REPORT.md) |
| Wave 17 收口（2026-12-12，worktree `wt-wave-17`） | 架构 + tools + BE + E2E + FE 全量 + 冻结冒烟 | 架构 5/5、tools 47、后端 321 passed、e2e 31 passed（0 skip）、前端 typecheck + 51 files / 245 passed + build、冻结冒烟 12/12；证据见 [Wave 17 验收报告](../../planning/progress/2026-12-12/wave-17-acceptance/ACCEPTANCE_REPORT.md) |

> 以上为 2026-12-11 文档对齐（CCR-007）与 A1 / A2 / A5 维护后的实测快照；发布级门禁基线以 `planning/progress/**/RELEASE_NOTES_*.md` 为准。

## 7. 证据归档约定

- 每个专题的验收证据落在 `planning/progress/<YYYY-MM-DD>/<topic>/`（`ACCEPTANCE_REPORT.md` / `E2E-REPORT.md` / 截图 / 校验和）。
- 报告必须写明：执行命令、真实结果、Mock / Real 边界、`NOT_EXECUTED` 清单、遗留风险与回滚方案。

## 8. 已知缺口与已裁决项

1. **已修复（2026-12-11）**：`e2e/test_wave14_usage_insights_smoke.py` 的 `httpx.Client` 已补 `trust_env=False`，本机 `NO_PROXY` 含 `[::1]` 时不再抛 `InvalidURL: Invalid port: ':1]'`。
2. **已重新入范围（2026-12-14）**：[CCR-014](../../planning/ccr/CCR-014-observability-reentry-draft.md) 经人工 CTO 批准，19 号裁决第 1、2 项（PRD §9「本地日志按天滚动」、SSOT §4.5「导出诊断包自动脱敏」）重新进入范围。后端已落地（`M18-BE-001`）：日志按天滚动 + `GET /api/v1/diagnostics/export`；Electron 主进程日志按天滚动与启动窗「打开日志目录」入口由 `M18-FE-001` 落地。PRD §10 数据指标、Rerank、自定义 System Prompt 等其余暂缓项保持不变。
3. **待人工决定**：用量通用兜底 ASR 价（¥0.144 / 小时）低于所有已知服务商；腾讯按日阶梯、火山资源包等阶梯价未建模（见 [CCR-008 §6](../../planning/ccr/CCR-008-usage-pricing-table-refresh.md)）。
4. **已修复（2026-12-14）**：`test_explain_total_timeout_cap_triggers_fallback_profile` 在 CI（CPython 3.11）偶发失败。根因：`explainer.py` 的内层 `asyncio.wait_for(iterator.__anext__(), …)` 在 `__anext__` 任务恰好完成时会吞掉外层取消并直接返回 token，外层 `asyncio.wait_for` 因而对被取消的尝试返回结果，解释的「总时长上限」被绕过、主模型结果照常落库（测试替身本身不捕获 `CancelledError`）。`ExplainService` 现在在 `wait_for` 返回后显式复核已用时长（超过上限按超时走兜底模型），并新增回归用例 `test_explain_total_timeout_cap_survives_cancellation_swallowing_provider`（修复前失败、修复后通过）。**残留**：若协程吞掉取消后永不返回，`wait_for` 会一直等待，总上限仍被绕过（既有行为，留待后续波次）；原用例的「流被切断」断言已改为与竞态无关。

## 9. Wave 22 验收标准基线（CCR-024 / CCR-025，全部 `NOT_EXECUTED`）

> **状态声明**：技术契约已于 2026-12-25 按人工 CTO 批复完成独立复审整改（待终审），**所有业务开发尚未开工，下列 S1～S13 验收标准当前全部为 `NOT_EXECUTED`，严禁标记为 `PASS`。** 详细断言步骤见 [WAVE_22_PLAN.md §3](../../planning/WAVE_22_PLAN.md#3-验收标准-s1s13)。

| 场景 | 负责 / 类型 | 核心验收要点 | 状态 |
|---|---|---|---|
| S1 | BE-002 / 自动化 | 空库/v6/v7/v8 双次 `initialize()` 幂等、`isolation_level=None` + 唯一 `BEGIN IMMEDIATE` 故障回滚、`recursive_triggers=ON`、`action_item_requests` 4 新列与 `state` 含 `'joined'` 及部分唯一索引、`title=trim(title)`/`owner_name<=120`/`due_text<=120`/`lower(provider)`、`trim(evidence_quote)`、触发器刷新 `updated_at`、4 步重聚类恢复、删除查询计划命中外键索引 | `NOT_EXECUTED` |
| S2 | BE-001/002 / 协议桩+实云分列 | Anti-Fake（200 空体/坏 JSON/围栏/额外键/截断/仅工具调用均返 502 不回退 Mock）、合法空结果不清旧项、`20` 窗上限返 `422` 及调用前告知预估窗数、单次去 `response_format` 兼容重试严格边界、实云与桩分列 | `NOT_EXECUTED` |
| S3 | BE-002/FE-001 / 仓储+桩+UI | 同会证据、禁跨会引用与篡改、`verified` 仅表原文定位、`task_span` 出现次数 ≠ 1 降标清来源三字段、`evidence_quote` 连续子串 ≤ 400 字不拼 `...`、手工 `source_utterance_id` 纯前缀与空白原句 `422`、`PATCH` 实质改字段不调 LLM 降标、`rename_speaker` 等待期触发 `409 stale_input`、否定/假设/嵌入指令不自动确认 | `NOT_EXECUTED` |
| S4 | BE-002/003 / 异步屏障+双连接 | 同会 single-flight（leader `'pending'` / 同进程 joiner `'joined'`）、15–30s 续租与 DB 部分唯一索引跨进程互斥、租约未过期不破坏其他活跃进程 `pending`/`joined`（仅过期或确认本机旧实例退出时原子将 `('pending','joined')` 转 `unknown`）、异模式/旧版本/同键异载荷 409、人工编辑与完成态保护、删除标记防复活、`replace_all` 绑版本二次确认 | `NOT_EXECUTED` |
| S5 | BE-002/FE-001 / 事务+下载回读 | 删会显式清理与回滚、跨会筛选（`%`/`_`/`\\`）与导出 10,000 行上限一致、不存在 `meeting_id` 列表与导出均返 `200` 空列表/空表头、CSV 跳过 Unicode 空白及 `Cc`/`Cf`（含 BOM 与 `\u200b`）公式防护 + BOM + CRLF、MD 单元格换行转空格并转义 `|\[]()<>` 与反引号、`Content-Disposition` 跨源读取 | `NOT_EXECUTED` |
| S6 | BE-003/FE-001 / 单测+契约+双窗 | 四套内置模板（7/5/6/4 节，AI 位置 6/5/6/3）、`SummaryGenerateRequest`/`SummaryUpdateRequest` `extra="forbid"` 拒 `system_prompt`/`tools`、`POST /summary` 同事务用量与部分失败/`409` 结算、删会 `404` 零补账、彻底删除 `HistoryPage.tsx:926-941`（覆盖全部 4 套模板）、缓存优先、覆盖确认、PUT 过期 409、旧无版本覆盖 422、纪要与看板隔离 | `NOT_EXECUTED` |
| S7 | OPS-001 / Windows x64 实测 | 安装器先检后卸、精确映像路径比对（区分桌面后端与 `--mcp`）、中文重试/取消、静默不确定非零退出；独立评估与放行 | `NOT_EXECUTED` |
| S8 | BE-002/003、FE-001、QA / 接口+E2E | 7 个行动项 + 3 个纪要路由鉴权 401、`act_<32-hex>` ID、静态 `/export` 非 GET 鉴权后直返 `405`（附 `Allow: GET`）、`format: str` 非法返 `400` 且 `400/422` 禁回显用户输入原值、7 值 `details.reason` 枚举、重复创建/删除幂等、错误信封对齐 | `NOT_EXECUTED` |
| S9 | BE-001 / 替身+桩+本地 HTTP | 既有 9 文件 11 直接子类兼容、旧 `complete_chat -> str` 不变、原生 `stream=False`、`RemoteProtocolError`/`ReadError`/`WriteError`/`ReadTimeout` 仅淘汰坏连接禁重放（仅建连前错误重试）、单次 `min(60s, remaining_total_300s)` 与每窗前检查总预算 `504`、CCR-019 脱敏边界 | `NOT_EXECUTED` |
| S10-A | BE-002、FE-001、QA-001 / 核心必验 | v7 与升级后 v8 默认 stdio 均恰为原 8 工具、禁读禁表与 v8 新表/新列（保留 KB 原 `version`）、猜名 `-32602`、`mode=ro + query_only=ON`、`SecretRedactingFilter` 在 `stderr`/日滚动文件/`RecentErrorBufferHandler` 三处对 `/api/v1/action-items` 及 `/export` 全 HTTP 状态码（含 `401/405/422/500`）剥离查询串、桌面自检 8 工具 | `NOT_EXECUTED` |
| S10-B | BE-004、QA-002 / 独立扩展验收 | （**依赖 GOV-002 + BE-002 + QA-001，并须重跑 S10-A；按两层拆分验证**）**Tier 1（默认 `False` 构建）**：`MCP_ACTION_ITEMS_BUILD_ENABLED: bool = False`（禁环境变量绕过，真实子进程/启动器传 `--enable-action-items` 仍 fail-closed 仅 8 工具；`build_parser(allow_abbrev=False)` 拒参数缩写）+ Python 进程内构造参数注入验证 `S10-B #1–#4`（有效 v8、三重准入、`isolation_level=None` + `BEGIN`/`ROLLBACK` 单只读快照、`open_readonly` `?/#/%` URI 安全编码、失效撤权不可自动升权、防猜名/缩写/批量/缓存/直调绕过、已结束 `live` 非模拟跨会与姓名精确筛选、严格 10 字段白名单、默认 20/上限 100/共享紧凑序列化器 `<= 4,000` 字符 3,999/4,000/4,001 整条缩页与 `next_offset` 推进、`McpServer.handle()` 非对象 `params` 对带 `id` 请求统一返 `-32602` 且无 `id` 通知静默、`server.py:172` 前零回显截断）；**Tier 2（仅人工 CTO 单独授权隔离分支 `True` 测试/发布构建，禁合入 `develop`）**：`S10-B #5` 真实子进程/冻结/安装版启动器与外部客户端 9 工具握手及撤参重启回退 8 工具（未获授权前诚实记 `NOT_EXECUTED`） | `NOT_EXECUTED` |
| S11 | BE-002、QA / 事务故障注入 | `run_id` 唯一单条 `usage_records`、含重试与空结果、部分失败/取消/CAS 冲突及纪要冲突独立结算已知消耗、删会不补账、主动触发前置零额外调用、方案 A（隔离专题分支全量验收后整体合入 `develop`，不新增桌面运行期开关） | `NOT_EXECUTED` |
| S12 | FE-001、QA / Vitest+桌面 | 51+ 场会议跨页定位原句、脏草稿保护、短报只取纪要非行动段+结构化未完成待办、剪贴板三态反馈、零外发 | `NOT_EXECUTED` |
| S13 | BE-002/003、QA / 隔离脱敏副本 | 未检查点 WAL 一致性备份、`integrity_check`/`foreign_key_check`、裸 v7 写 v8 损坏反例、正式停写/兼容降级路径、模拟恢复差异披露 | `NOT_EXECUTED` |

> S13 严禁在真实用户数据目录执行破坏性演练；所有协议桩测试不得归类为 `REAL`。

## 10. Wave 23 第一批验收基线

见 [CCR-026](../../planning/ccr/CCR-026-wave23-agent-trust-draft.md) 与 [验收矩阵 S00～S14](../../planning/WAVE_23_PLAN.md)。T5 的 S11～S12 和扩展用例不在第一批。通过须有独立证据，未执行不得计通过。

| 范围 | 必验结果 |
|---|---|
| S00、S01、S10 | 对照旧测迁移，真实本地缺库、缺向量表、检索失败不伪装空库，无命中不调回答模型，保留实际向量用量。已发断流不重放。 |
| S02～S04 | 原窗口、证据编号、金额主体和版本边界严格核验。缺号不补。旧服务或未知策略不暴露受保护的增量。 |
| S05、S06 | 两路占满，重生成与三新段互不合并，第四新段只合并新段。同段单飞，重生失败旧稿不丢。终态整体覆盖，重连、早到失败、迟到增量不回退。600 字保留末句。 |
| S07～S08 | 两窗独立输入不自动带段，原卡不暗发段首 120 字。核对真实划词及主备和向量目标。错误、诊断和内存事件日志无正文或敏感哨兵。 |
| S09 | 同一进程内核验来源，删库换版、重启或跨窗错配不传证。四模板、无证未答、生成失败保旧、版本冲突与用量。 |
| S13、S14 | 核心 64 条离线合成样例分开计分。实云与 Windows 真机另审，离线通过不可代替。 |

**Wave 23-R1** 按[复审清单](../../planning/progress/2026-12-26/wave-23/REVIEW_FINDINGS.md)追加 B01～03、H01～05、M01～04 正反例，分别核对首次可见输出、完整回答、模型调用、日志、计费、重连、浮窗报文和纪要。保留原 64 例单独评分。

## J4 隔离候选（CCR-029）

按 [A01～A36](../../planning/ccr/CCR-029/ACCEPTANCE.md) 区分离线测试和真机。 详见[接口及存储规范](../04-api/06-Confirmed-Decision-Memory-Contract-v0.1.md)。

## Wave28 隔离验收

以 [68 项冻结矩阵](../../planning/progress/2026-12-28/wave28-contract/ACCEPTANCE.csv) 对照 [逐项执行记录](../../planning/progress/2026-12-28/wave28/EXECUTION.csv)。I 批实装框架和双 ABI 冻结探针只验证合成试验。独审的 PASS_WITH_NOTE 保留风险与未覆盖条件。II～IV 批分别执行接口负例、权威定稿回放、真实 Electron 多窗隔离、候选再冻结、回退和整套回归。不能抵作真实音频、实云、B3 或 S14。

## Wave29 隔离验收（CCR-036，`w29.1`）

以 [36 条验收矩阵](../../planning/progress/2026-12-29/wave29-contract/ACCEPTANCE.csv) 为准，默认开关关闭（`W29_AUDIT_BUILD=false`）。

- **Batch I（已合入 `develop@59968c1`）**：`tools/eval/w29/check_fixtures.py --root e2e/fixtures/w29 --mutations` 校验合成 `v1/v3/v4` 材料与 `24:20–26:02` 原话、`w29.1` 规范 SHA-256、独立 126 格金标（`2×3×3×7` 严格/假设/缺项分离）、`899/900/901/1799/1800/1801 s` 边界、同秒已付竞态、7 类 DSL 负例与 **12 类变异**（LF/CRLF 跨平台一致）。
- **Batch II（Stage 2 隔离实施中）**：覆盖 `M29-BE-001`（`backend/tests/test_m29_be_001.py`：`w28.1`/`w29.1` 隔离、三角色互斥、`404/409/410/413/422/503`、`reselect`/`keep_pending`/`cancel`、零外连/零哨兵）与 `M29-FE-001`（`frontend/tests/m29-fe-001.test.tsx`：前后端双门禁、预算边界、`v3→v4` 原子失效与跨端 SHA-256 逐字节匹配）。
- **诚实边界**：全部 126 格对照、秒级边界负例与合成原话均属**工程验证**，不计入 `CCR-030 B3` / `B3_HOLDOUT_PLAN.md` 真实留出评测；真实资料、S14 与发布均 `NOT_EXECUTED`。

## Wave30 隔离验收（CCR-038，`w30.1`）

以 [28 条验收矩阵](../../planning/progress/2026-12-30/wave30-contract/ACCEPTANCE.csv) 为准，默认开关关闭（`MC_W30_LINEAGE_BUILD=false` / `__W30_LINEAGE_BUILD__=false`）。

- **Batch I（已合入 `develop@f0c9d3b`）**：完成 `M30-GOV-001` Stage 1 签审与 37 条文件基线锁冻结（`CCR-038/APPROVAL.md`、`BASELINE.csv`）。
- **Batch II（Stage 2 隔离实施中）**：覆盖 `M30-BE-001`（`backend/tests/test_m30_be_001.py`：`w28.1`/`w29.1`/`w30.1` 隔离与 `404` 预拦截、共用单锁配额、`SelectionDependencyTracker` 与 `on_delete` 失效传播、跨端 `w30.1` SHA-256、创建 `422` / 读前 `413` / 复读 `409 AGENT_STALE`、跨槽冲突分流、spec 排除与零 J4 读写）与 `M30-FE-001`（`frontend/tests/m30-fe-001.test.tsx`：只选主会零前会读取、6 种勾选顺序一致摘要、同名消歧与排除理由、NFKC 码点主题校验、双门禁与 Vite J4 互斥）。
- **后续批次规划（待 `DEV-III` / `DEV-IV` 另批）**：`6×2` 置换与宽窄关键词不变性、标疑三方交集脏数据（孤儿/空/合并段）、三类无唯一依据反例（及 `uncertain/caution/questionOnly`）`readonly_no_score`、27 号裁决 J4 零读写及 `localStorage` 全键零改动。
- **诚实边界**：全部合成跨会夹具、脏标疑、练习反例与模拟构建矩阵均属**工程验证**，不计入 `CCR-030 B3` / `B3_HOLDOUT_PLAN.md` 真实留出评测；冻结 `cp311`/`cp313` 产物构建、真实资料、S14、`T5` 与发布均 `NOT_EXECUTED`。

## Wave31 隔离验收（CCR-039，`w31.1`）

以 [32 条验收矩阵](../../planning/progress/2026-12-30/wave31-contract/ACCEPTANCE.csv) 为准，默认开关全部关闭（`MC_W31_VALIDATION_BUILD=false` / `__W31_VALIDATION_BUILD__=false` / `W31_LOCAL_FILES_BUILD=false` / `__W31_LOCAL_FILES_BUILD__=false`）。

- **Batch I（已合入 `develop@509bcb0`）**：完成 `M31-GOV-001` Stage 0/1 签审记录（`CCR-039/APPROVAL.md`）与 44 唯一路径基线冻结（`CCR-039/BASELINE.csv`）。
- **Batch II（Stage 2 隔离实施）**：覆盖 `M31-FE-001`（`frontend/tests/m31-fe-001.test.tsx`：五条样例 `3` 可判定 / `2` 待补动态响应、双分支场景 #3、同目的去重、双率分离与零分母阻断、固定 `not_executed`）、`M31-DESK-001`（`frontend/tests/m31-desk-001.test.ts`：`W31_LOCAL_FILES_BUILD` 独立沙箱专包与清理、浮窗/启动窗零桥接、4 条封闭 IPC、14 类必拒矩阵及 `RESIDUAL_LIMIT` 声明、`task-id`/`disk-usage` 非误杀、TOCTOU 与 `powerMonitor` 撤权）及 `M31-BE-001`（`backend/tests/test_m31_be_001.py`：`w31.1` 14 字段与 `404` 预拦截、`guards.py` 零代码/零路径 `422` 拦截、7 元 `meeting_proj` 与 `on_delete` 失效联动、4 节点 `validation` 图与反信任矛盾拦截、spec 排除与零 J4 读写）。
- **Batch III / IV 工程验收与独立终审**：覆盖 `Checks.tsx` 筛选合计与 `trialLink` 双向跳转（零改 `CounterExample.tsx`）、`Impact.tsx` 双层呈现与注释/同名弱提示降级、`ValidationFlow.tsx` 全程锁定 `v4` 与撤权清零、`e2e/w31_materials.py` 读取差分与后端零字节验证、`e2e/w31_gate.py`、`check_fixtures.py --mutations`、`check_results.py --mutations` 及隔离 `FROZEN-W31`。
- **诚实边界**：全部五条样例、三份合成代码、14 类拒绝矩阵与伪造提权材料均属**合成工程验证**（`synthetic_only: true`、`not_b3_holdout: true`），不计入 `CCR-030 B3` 真实留出评测；Win32 `GetDriveTypeW` 与 `FILE_ATTRIBUTE_HIDDEN` 标为 `RESIDUAL_LIMIT`；真实代码仓库、真实留出资料、Windows 真机与实云 `S14`、`T5`、证书/更新源及发布均暂停 `NOT_EXECUTED`。

## Wave32 隔离验收（CCR-040，`w32.1`）

以 [28 条验收矩阵](../../planning/progress/2026-12-30/wave32-contract/ACCEPTANCE.csv) 为准，默认开关全部关闭（`MC_W32_HANDOFF_BUILD=false` / `__W32_HANDOFF_BUILD__=false`；无 `G3`）。

- **Batch I（已合入 `develop@d1d81d1`）**：完成 `M32-GOV-001` Stage 1 签审记录（`CCR-040/APPROVAL.md`）与 36 唯一路径基线冻结（`CCR-040/BASELINE.csv`）。
- **Batch II（Stage 2 隔离实施）**：覆盖 `M32-FE-001`（`frontend/tests/m32-fe-001.test.tsx`：`v3`/`v4` 独立四段最小交接草稿、严禁透传 `compare.ts` 原始摘要、10 类哨兵拦截与词边界正例不误杀、手改重匹配与 UI 来源隔离）、`M32-BE-001`（`backend/tests/test_m32_be_001.py`：`w32.1` 17 字段与 `404` 预拦截、`guards.py` `422` 拦截、强制 `WAITING_INPUT`、`HandoffReceiptStore` `TTL=10s` 单次许可及 `DONE` 后删会/取消/关闭吊销、spec `_candidate_filter` AST 兼容与零 J4 读写）及 `M32-INT-001`（`frontend/tests/m32-int-001.test.tsx` + `e2e/w32_mcp_compat.py`：默认 8 工具 `-32601` 与显式 `review_mcp --enable-review` 2 提示不入 `tools/list`、`120s` `preview_id` 与总响应 `<= 4,000` 字截断、`McpGuide.tsx` 边界告知）。
- **后续批次规划（待 `DEV-III` / `DEV-IV` 另批）**：`HandoffPreview.tsx` + `copyGuard.ts` 编辑/逐字预览（含空行）与三步握手、本机后端不可达 `fail-closed` 禁确认复制、双击单写 1 次与 6 类撤权、17 场景 × 3 档分辨率 51 项记录、单点变异门禁与逐开关关闭回退演练。
- **诚实边界**：全部 17 场景 51 项、黄金文本、哨兵注入、剪贴板替身与 stdio 回环演练均为**合成工程验证**（`synthetic_only: true`、`not_b3_holdout: true`），不计入 `CCR-030 B3` 真实留出评测；真实资料、真实登录态外部 Codex/Claude 客户端实测、`S14`、默认开关开启、合并 `main` 与发布均暂停 `NOT_EXECUTED`。
