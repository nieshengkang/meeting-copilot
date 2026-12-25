# Wave 22｜准入核查矩阵与岗位启动提示词草稿（Step 11–12，开工前预置）

> **状态声明**：全部 8 张实施/QA/OPS 卡当前均为 **`BLOCKED`**（`READY = 0`）。本文档仅完成准入核查与**待授权草稿**起草，**不构成派发、建分支或开工许可**。每段提示词均面向全新会话，未获 CTO 独立开工授权前仅准只读核查。

---

## 1. 准入核查矩阵（执行协议 §4）

| 任务卡 | 岗位 | 优先级 | 前置依赖 | 共享文件锁 / 交接 | 技术条件 | CTO 开工授权 | 当前状态 |
|---|---|---|---|---|---|---|---|
| [`M22-BE-001`](../../../issues/wave-22/M22-BE-001.md) | Backend | `P0` | `M22-GOV-001` 终审通过 | 无共享写冲突（`providers/*`） | 契约已整改待终审 | **未授权** | `BLOCKED` |
| [`M22-BE-002`](../../../issues/wave-22/M22-BE-002.md) | Backend | `P0` | `M22-BE-001` | 唯一写 `storage/{database,v1enh_repo,meeting_repo}.py`；完后移交 `v1enh_repo.py` 接口、`service.py`、`routes_v1enh.py`、`schemas.py` 给 BE-003，移交 v8 夹具给 BE-004 | 依赖 BE-001 + 终审 | **未授权** | `BLOCKED` |
| [`M22-BE-003`](../../../issues/wave-22/M22-BE-003.md) | Backend | `P0` | `M22-BE-002` | 串行接手 `service.py`、`routes_v1enh.py`、`schemas.py` 与 `test_v1enh_unit.py` | 依赖 BE-002 交付 | **未授权** | `BLOCKED` |
| [`M22-FE-001`](../../../issues/wave-22/M22-FE-001.md) | Frontend | `P0` | `M22-BE-002`、`M22-BE-003` | 唯一写 `src/types/contract.ts`、`apiClient.ts`、`frontend/tests/` | 依赖后端接口交付 | **未授权** | `BLOCKED` |
| [`M22-QA-001`](../../../issues/wave-22/M22-QA-001.md) | QA | `P0` | `M22-BE-002`、`M22-BE-003`、`M22-FE-001` | 唯一写 `e2e/`（核心段）→ 移交 QA-002 | 依赖核心三卡交付 | **未授权** | `BLOCKED` |
| [`M22-BE-004`](../../../issues/wave-22/M22-BE-004.md) | Backend | `P0`（条件） | `M22-GOV-002`、`M22-BE-002` | 唯一写 `mcp/{__init__,server,tools}.py`；串行接手 `test_mcp_server.py` | 依赖 GOV-002 + v8 夹具 | **未授权**（另案） | `BLOCKED` |
| [`M22-QA-002`](../../../issues/wave-22/M22-QA-002.md) | QA | `P0`（条件） | `M22-BE-004`、`M22-QA-001` | 串行接手 `e2e/` MCP 场景 | Tier 1 需默认 `False` 构建；Tier 2 需隔离 `True` 构建授权 | **未授权**（另案） | `BLOCKED` |
| [`M22-OPS-001`](../../../issues/wave-22/M22-OPS-001.md) | Frontend / 打包 | `P1`（独立） | 无前置研发卡 | 唯一写 `electron-builder.yml`、`resources/installer-mcp.nsh` | 需先验证计划 §2.2 4 项门槛 | **未授权**（独立） | `BLOCKED` |

### 投放顺序与并行建议
- **核心主线（隔离专题分支，方案 A 不新增桌面运行期开关）**：`M22-BE-001 → M22-BE-002 → M22-BE-003 → M22-FE-001 → M22-QA-001`（严格串行，避免 `storage/` 与 `service.py`/`routes_v1enh.py`/`schemas.py` 互踩）。
- **独立并行项**：`M22-OPS-001` 可在单独获准后与核心主线并行，先验证 NSIS 钩子可行性，证据不足可顺延。
- **条件扩展线**：`M22-BE-004` 待 `M22-GOV-002` 终审通过 + `M22-BE-002` v8 夹具交付 + 单独开工许可后启动；`M22-QA-002` 待 `M22-BE-004` + `M22-QA-001` 后启动（Tier 1 / Tier 2 分层验收）。

---

## 2. 逐卡独立岗位启动提示词草稿（8 份）

> 以下每段代码块均可独立复制至新会话。**获准开工后**，主控将补入隔离 Worktree 路径、基准 SHA 及上游交接证据，移除「待授权」标记后方可正式投放。

### 2.1 `M22-BE-001` — Backend（兼容既有接口的非流式模型调用）

```text
【待终审与开工授权 · 当前仅准只读核查】
项目：Meeting Copilot
岗位：Backend（先读 .ai/roles/backend.md）
任务编号：M22-BE-001（Wave 22 核心主线第 1 卡，P0）
用户目标：为会后主动行动项提取提供兼容既有接口的非流式 LLM 调用底座，防止断流误重放导致双倍计费，并严守反幻觉与脱敏边界。

必读文件与章节：
1. AGENTS.md、WORK_STATE.md、WORK_EXECUTION_PROTOCOL.md、.ai/OWNERSHIP.md
2. .ai/roles/backend.md 与 planning/issues/wave-22/M22-BE-001.md
3. planning/ccr/CCR-024-structured-action-items-and-summary-templates-draft.md §3.1
4. docs/04-api/01-Local-Core-Contract-v0.1.md §3.5
5. docs/04-api/05-Summary-History-Glossary-Usage-Contract-v0.1.md §1.7.1

当前版本与授权：
- 现行基线：v1.13.3 / Schema v7 / 8 MCP 工具；本卡当前 BLOCKED，未获 CTO 独立开工授权。
- 若未收到隔离 Worktree 路径、基准 SHA、GOV-001 终审通过证明与明确开工许可，仅做只读核查并汇报阻断后停止。

允许与禁止范围：
- Allowed：backend/app/providers/{base,openai_compat,mock}.py、backend/tests/test_wave22_provider*.py（必要时限定 backend/app/providers/registry.py、backend/app/core/network.py 为注入或共用错误处理）。
- Forbidden：backend/app/api/**、backend/app/storage/**、backend/app/domain/**、backend/app/mcp/**、frontend/**、e2e/**、scripts/**、tools/**、保护基线与台账。

工作清单与关键契约/实施注意：
1. 保留 LLMProvider.stream_chat 与 OpenAICompatLLMProvider.complete_chat -> str 签名与行为不变；新增非抽象 complete_chat_response(...) -> LLMCompletionResponse（原生 stream=False，不执行工具）。
2. 严禁复制 openai_compat.py:372-375 对 httpx.RemoteProtocolError 的 stale_retry 重放！RemoteProtocolError / ReadError / WriteError / ReadTimeout 仅淘汰坏连接后立刻报错；仅建连前错误（ConnectError / ConnectTimeout / PoolTimeout）允许重建连接或按策略代理回退。
3. 实施注意：backend/app/core/network.py:225-229,619 当前将 ConnectTimeout/PoolTimeout 映射为 stage="timeout"，如需建连超时代理回退须显式区分，不可误放行 ReadTimeout 重放。
4. 单次超时 min(60s, remaining_total_300s)，每窗发送前检查单调时钟总预算，耗尽立即抛 504 PROVIDER_TIMEOUT。
5. 仅当 details.network.stage=="http_status"、http_status in {400, 422} 且白名单脱敏证据明确不支持 response_format 时，允许每逻辑任务执行一次去除 response_format 的兼容重试。
6. 严禁静默回退 Mock；保留 Ollama 无 Key 例外与 CCR-019 8 KB 解析上限和两次脱敏。

验收与测试命令（获准后执行）：
- 覆盖 S2（Provider 段）与 S9（既有 9 文件 11 个直接子类兼容、本机回环 HTTP 不注入 transport 验证连接复用/超时/禁重放）。
- $Python = (Resolve-Path -LiteralPath '.\backend\.venv\Scripts\python.exe').Path
- & $Python -m pytest backend/tests/test_wave22_provider*.py -q -rs
- & $Python -m pytest backend/tests -q -rs
- & $Python tools/check-architecture.py

交付要求：逐条回报 AC-1~AC-3 结果、修改清单、精确命令与退出码、协议桩 vs 实云边界（未授权不调付费服务）、脱敏证据归档至 planning/progress/<日期>/wave-22/core/、兼容与回滚说明。禁止修改台账、合并或发布。
```

### 2.2 `M22-BE-002` — Backend（v8 存储、行动项接口、导出与日志脱敏）

```text
【待终审与开工授权 · 当前仅准只读核查】
项目：Meeting Copilot
岗位：Backend（先读 .ai/roles/backend.md）
任务编号：M22-BE-002（Wave 22 核心主线第 2 卡，P0）
用户目标：交付 Schema v8 存储、行动项同会证据与人工保护、7 个 REST 接口、本机 MD/CSV 导出、三出口查询串脱敏，以及 BE-003 所需的纪要仓储新接口。

必读文件与章节：
1. AGENTS.md、WORK_STATE.md、WORK_EXECUTION_PROTOCOL.md、.ai/OWNERSHIP.md
2. .ai/roles/backend.md 与 planning/issues/wave-22/M22-BE-002.md
3. docs/03-database/README.md §4 & §4.3
4. planning/ccr/CCR-024-structured-action-items-and-summary-templates-draft.md §2–§4
5. docs/04-api/05-Summary-History-Glossary-Usage-Contract-v0.1.md §1.7, §2, §3.5, §3.6

当前版本与授权：
- 前置要求：M22-BE-001 已完成交付 + GOV-001 终审通过 + CTO 独立开工授权 + 隔离 Worktree。条件不全仅做只读核查并停止。

允许与禁止范围：
- Allowed：backend/app/storage/{database,v1enh_repo,meeting_repo}.py、backend/app/domain/v1enh/{action_items,service,export,usage}.py、backend/app/api/{routes_v1enh,schemas}.py、backend/app/core/{errors,logging}.py、backend/app/main.py（限注入、CORS expose_headers=["Content-Disposition"] 和日志接线）；backend/tests/test_wave22_action*.py 及既有版本夹具（按计划 §2.1 串行）。
- Forbidden：backend/app/core/{feature_flags,config}.py（方案 A 不新增桌面运行期开关/环境变量）、backend/app/mcp/**、backend/app/providers/**、backend/app/domain/v1enh/summary.py（属 BE-003）、frontend/**、e2e/**、scripts/**、tools/**、保护基线与台账。

工作清单与关键契约/实施注意：
1. Database.initialize() 改用 isolation_level=None：先验证 PRAGMA journal_mode=WAL 与 foreign_keys=ON（注意：:memory: 下 journal_mode 返回 "memory"，WAL 验证必须使用 tmp_path 文件库），再唯一一次 BEGIN IMMEDIATE 完成建表→v6/v7→_apply_schema_v8→默认行→全量校验与 foreign_key_check→登记 version=8→COMMIT。
2. DDL 严格对齐 03-database §4.3：3 列、3 表、7 个显式索引、10 个有限例外触发器（明文禁泛化），action_item_requests.state 含 'pending'|'joined'|'committed'|'failed'|'unknown'：leader 写 'pending'（部分唯一索引保跨进程互斥），同进程 joiner 写 'joined' 绑定 run_id，提交/失败/过期回收原子更新全部 ('pending','joined')。
3. 领域层写入前对 title 做全 Unicode/控制空白 .strip()（SQLite trim() 仅去 ASCII 0x20）；lower(provider) 规范化；手工绑定 source_utterance_id 纯连续前缀 ≤400 字（不拼 ...、空白原句 422、初始 verified）；固化 MeetingRepository.apply_speaker_assignments 4 步事务恢复顺序。
4. 静态 /api/v1/action-items/export 必须在 {item_id} 前显式挂载带 require_auth_token 的非 GET 处理器（methods=["POST","PUT","PATCH","DELETE"]，不拦 CORS OPTIONS）返回 405 + headers={"Allow": "GET"}（严禁仅靠 Starlette Path Converter 替代 405）；在 core/errors.py:153-169 _handle_http_exception 中若 exc.headers 非空须原样透传；自定义 Pydantic validator 禁把用户输入原值拼入 msg。
5. GET /export 与 DELETE /{item_id} 显式检查 request.query_params 拒未知查询参数返 422；format: str 由 service 校验返 400 禁回显原值；act_<32-hex> 独立 ID；冻结 7 值 details.reason；不存在 meeting_id 列表与导出均返 200 空。
6. SecretRedactingFilter 在 stderr / DailyRotatingFileHandler / RecentErrorBufferHandler 三出口全状态码（含 401/405/422/500）剥离 /api/v1/action-items（含可选尾斜杠及 /export、/{item_id} 子路径）查询串。
7. CSV 跳过 Unicode 空白与 Cc/Cf（含 BOM 与 \u200b）双条件公式防护 + BOM + CRLF；MD 换行转空格并转义 |\[]()<> 与反引号。
8. 必交 BE-003 纪要仓储接口：v1enh_repo.py 中 SummaryRecord（含 template_id/revision）、原子 CAS upsert_summary + 同事务 usage_records 写入、CAS update_summary_content。

验收与测试命令（获准后执行）：
- 更新 test_v1enh_unit.py:125、test_wave10_diarization.py:190、test_wave14_usage_insights.py:60、test_recluster.py:370-379（证明 v6 夹具不含 v7/v8 对象）。
- 覆盖 S1～S5、S8、S10-A、S11、S13 自动化；交付 v8 只读夹具供 BE-004 复用。
- & $Python -m pytest backend/tests -q -rs && & $Python tools/check-architecture.py

交付要求：逐条回报 AC-1~AC-4、修改清单、共享文件交接清单（v1enh_repo.py / service.py / routes_v1enh.py / schemas.py → BE-003；v8 夹具 → BE-004）、精确命令与退出码、MOCK vs REAL 边界与证据路径。禁止修改台账、合并或发布。
```

### 2.3 `M22-BE-003` — Backend（四套内置纪要模板与版本保护）

```text
【待终审与开工授权 · 当前仅准只读核查】
项目：Meeting Copilot
岗位：Backend（先读 .ai/roles/backend.md）
任务编号：M22-BE-003（Wave 22 核心主线第 3 卡，P0）
用户目标：交付四套内置固定纪要模板（prd_review / weekly_sync / tech_design / brief_followup）、单版本 CAS 保护、严格 extra="forbid" 入参校验与纪要同事务用量结算。

必读文件与章节：
1. AGENTS.md、WORK_STATE.md、WORK_EXECUTION_PROTOCOL.md、.ai/OWNERSHIP.md
2. .ai/roles/backend.md 与 planning/issues/wave-22/M22-BE-003.md
3. planning/ccr/CCR-024-structured-action-items-and-summary-templates-draft.md §4.1–§4.2
4. docs/04-api/05-Summary-History-Glossary-Usage-Contract-v0.1.md §1.1 & §3.1

当前版本与授权：
- 前置要求：M22-BE-002 已完成交付并交接 v1enh_repo.py 纪要仓储接口与 service.py/routes_v1enh.py/schemas.py + CTO 独立开工授权。条件不全仅做只读核查并停止。

允许与禁止范围：
- Allowed：backend/app/domain/v1enh/{summary,service}.py、backend/app/api/{routes_v1enh,schemas}.py、backend/tests/test_wave22_summary*.py（及交接后的 test_v1enh_unit.py）。
- Forbidden：backend/app/storage/**（仓储接口不足须退回 BE-002，禁止自行改库）、backend/app/mcp/**、backend/app/providers/**、backend/app/core/**、frontend/**、e2e/**、scripts/**、tools/**、保护基线与台账。

工作清单与关键契约：
1. 注册表统一 4 套内置固定模板（有序 H2 数量 7/5/6/4，Action Items 位置 6/5/6/3）；严禁开放自定义 System Prompt（19 号裁决第 5 项）。
2. 语义角色归一化校验拦截空节、代码围栏/四空格缩进/HTML 注释伪标题、重复、错序与多余 H2；短会/Map-Reduce/Mock 三路径统一；失败保留旧正文；PRD 不编造出处。
3. SummaryGenerateRequest 与 SummaryUpdateRequest 由 _IgnoreExtraModel（schemas.py:682-687）改为 extra="forbid"，拒收 system_prompt/tools 等额外字段。
4. 缓存优先返回真实 template_id/revision；覆盖需 expected_revision + confirm_overwrite=true；旧无版本覆盖返 422；冲突返 409 SUMMARY_CONFLICT（使用统一 7 值 details.reason）。
5. POST /summary 调用 BE-002 提供的原子 CAS upsert_summary + 同事务 usage_records；Map-Reduce 部分失败与 409（会议未删时）按已知消耗结算，删会 404 零补账；纪要与看板互不回写。

验收与测试命令（获准后执行）：
- 覆盖 S4（纪要竞争段）、S6、S8（纪要段）、S13（纪要段）。
- & $Python -m pytest backend/tests/test_wave22_summary*.py backend/tests/test_v1enh_unit.py -q -rs
- & $Python tools/check-architecture.py

交付要求：逐条回报 AC-1~AC-3、修改清单、向 M22-FE-001 的接口交接说明、精确命令与退出码、兼容与回滚说明（旧客户端无版本覆盖 422 属 D-9 A 已接受限制）。禁止修改台账、合并或发布。
```

### 2.4 `M22-FE-001` — Frontend（历史待办、多模板交互、本机导出与短报）

```text
【待终审与开工授权 · 当前仅准只读核查】
项目：Meeting Copilot
岗位：Frontend（先读 .ai/roles/frontend.md）
任务编号：M22-FE-001（Wave 22 核心主线第 4 卡，P0）
用户目标：在历史页交付第 5 Tab「行动项」、跨会待办汇总与 51+ 场会议原句高亮跳转、四套纪要模板切换与版本保护、主动提取前置告知、MD/CSV 下载与短报复制。

必读文件与章节：
1. AGENTS.md、WORK_STATE.md、WORK_EXECUTION_PROTOCOL.md、.ai/OWNERSHIP.md
2. .ai/roles/frontend.md 与 planning/issues/wave-22/M22-FE-001.md
3. docs/02-architecture/03-企业级UI设计规范-v1.2.md §5–§6
4. docs/04-api/05-Summary-History-Glossary-Usage-Contract-v0.1.md §1.7 & §3.6

当前版本与授权：
- 前置要求：M22-BE-002 与 M22-BE-003 接口交付完成 + CTO 独立开工授权 + 隔离 Worktree。条件不全仅做只读核查并停止。

允许与禁止范围：
- Allowed：frontend/src/types/contract.ts、frontend/src/services/apiClient.ts、frontend/src/pages/HistoryPage.tsx、frontend/src/components/history/*、frontend/tests/**/*.test.{ts,tsx}、frontend/src/components/meeting/PrivacyConsentModal.tsx（限获批告知）。
- Forbidden：frontend/electron/**（MCP 自检保持 8 工具不扩权）、backend/**、e2e/**、scripts/**、tools/**、保护基线与台账。

工作清单与关键契约/实施注意：
1. 彻底删除 frontend/src/pages/HistoryPage.tsx:926-941 关键词硬编码阈值推测分支（覆盖 prd_review 及全部 3 套非 PRD 模板）。
2. 实施注意：HistoryPage.tsx:917-924 的 parseBentoSummary 目前仅匹配 PRD 结论标题（核心结论|已拍板|结论与决策），删除 926-941 后须确保其余 3 套模板在详情视图渲染正常且不降级报错。
3. 以服务端真实 template_id 与 revision 驱动；切换/覆盖二次确认保护脏草稿；409 冲突绝不显示成功；旧请求迟到不得污染当前会议。
4. 主动提取前告知发送字段、目标模型、预估窗口数（上限 20 窗）及潜在费用；证据徽标仅称「原文已定位 / 待核对」；51+ 场会议跨页定位并高亮目标原句，失效 ID 不错跳。
5. apiClient.ts 正确传 X-MC-Token、request_id、expected_revision、confirm_replace / confirm_overwrite；读取 Content-Disposition 中文文件名与安全备用名下载 MD/CSV；短报不拼接旧纪要行动段且剪贴板三态反馈真实；全程零额外外发、零 dangerouslySetInnerHTML、严守 NO_RENDERER_NODE_IMPORT。

验收与测试命令（获准后执行）：
- 更新 frontend/tests/m5Contract05Api.test.ts 与历史页单测，确认 vitest.config.ts 实际收集执行。
- npm --prefix frontend run typecheck && npm --prefix frontend test && npm --prefix frontend run build
- python tools/check-architecture.py

交付要求：逐条回报 AC-1~AC-3、修改清单、实际收集测试数与命令结果、脱敏界面证据归档至 planning/progress/<日期>/wave-22/core/、Mock vs 真机边界与回滚说明。禁止修改台账、合并或发布。
```

### 2.5 `M22-QA-001` — QA（会后功能集成与八工具回归）

```text
【待终审与开工授权 · 当前仅准只读核查】
项目：Meeting Copilot
岗位：QA（先读 .ai/roles/qa.md）
任务编号：M22-QA-001（Wave 22 核心主线第 5 卡，P0）
用户目标：在隔离环境中独立验证 Wave 22 核心交付全部场景（S1～S6、S8、S9、S10-A、S11～S13），不等待 M22-BE-004 或 M22-OPS-001。

必读文件与章节：
1. AGENTS.md、WORK_STATE.md、WORK_EXECUTION_PROTOCOL.md、.ai/OWNERSHIP.md
2. .ai/roles/qa.md 与 planning/issues/wave-22/M22-QA-001.md
3. planning/WAVE_22_PLAN.md §3–§4 与 docs/07-testing/README.md §9

当前版本与授权：
- 前置要求：M22-BE-002、M22-BE-003、M22-FE-001 交付完成 + CTO 独立开工/验收授权 + 隔离环境。条件不全仅做只读核查并停止。

允许与禁止范围：
- Allowed：e2e/**（核心场景）、planning/progress/<日期>/wave-22/core/**。
- Forbidden：backend/app/**、frontend/src/**、frontend/electron/**、保护基线与台账。

工作清单：
1. 逐项实测并设计独立对抗式反例覆盖 S1～S6、S8、S9、S10-A、S11～S13（重点核查 leader 'pending'/joiner 'joined'、isolation_level=None 回滚、RemoteProtocolError 禁重放、20 窗上限、task_span≠1、/export 非 GET 401 先于 405 且附 Allow: GET、format 400 禁回显、三出口全状态码查询串脱敏、CSV Cc/Cf、MD 转义、HistoryPage.tsx:926-941 已删、原八工具对 v8 新表/新列隔离）。
2. S7 归 OPS-001，S10-B 归 QA-002；不得以缺接口自动 skip 代替通过；S13 严禁操作真实用户数据目录。
3. 执行 WAVE_22_PLAN.md §4 全部门禁命令，记录精确退出码、通过/失败/跳过数，严格区分 REAL / MOCK / REPLAY / NOT_EXECUTED。

交付要求：归档脱敏报告至 planning/progress/<日期>/wave-22/core/ACCEPTANCE_REPORT.md，列出缺陷复现步骤与交接条件（供 QA-002 串行接手 e2e/）。禁止修改业务代码、台账、合并或发布。
```

### 2.6 `M22-BE-004` — Backend（MCP 只读行动项查询 · 条件项）

```text
【待终审与开工授权 · 当前仅准只读核查】
项目：Meeting Copilot
岗位：Backend（先读 .ai/roles/backend.md）
任务编号：M22-BE-004（Wave 22 MCP 扩展第 1 卡，P0 条件项，不阻断核心线）
用户目标：在严格保留原 8 个只读工具常量与契约不变的前提下，实现受三重准入保护的第 9 只读工具 list_action_items。

必读文件与章节：
1. AGENTS.md、WORK_STATE.md、WORK_EXECUTION_PROTOCOL.md、.ai/OWNERSHIP.md
2. .ai/roles/backend.md 与 planning/issues/wave-22/M22-BE-004.md
3. docs/01-prd/24-Wave22-MCP只读行动项查询增量裁决-v1.0.md
4. planning/ccr/CCR-025-mcp-readonly-action-items-draft.md
5. docs/04-api/01-Local-Core-Contract-v0.1.md §3.8 & §3.8.1

当前版本与授权：
- 前置要求：M22-GOV-002 终审通过 + M22-BE-002 v8 夹具交付 + CTO 对扩展线的独立开工许可。条件不全仅做只读核查并停止。

允许与禁止范围：
- Allowed：backend/app/mcp/{__init__,server,tools}.py、backend/tests/test_wave22_mcp*.py、backend/tests/test_mcp_server.py（仅按 BE-002 → BE-004 串行增补，保留原八工具断言）。
- Forbidden：backend/app/storage/database.py 与业务仓储、backend/app/api/**、backend/app/domain/**、backend/app/providers/**、frontend/**、scripts/acceptance/meeting-copilot-mcp.cmd、保护基线与台账。

工作清单与关键契约/实施注意：
1. 在 backend/app/mcp/tools.py 冻结唯一代码级门控常量 MCP_ACTION_ITEMS_BUILD_ENABLED: bool = False（默认 False、严禁环境变量覆盖；单测经构造参数注入）。
2. build_parser()（位于 backend/app/mcp/server.py:255-266）强制 allow_abbrev=False。
3. list_action_items 使用 isolation_level=None + 显式 BEGIN（finally 中 ROLLBACK）完成 v8 元数据复核与业务查询单只读快照。
4. open_readonly（tools.py:58）URI 编码顺序：必须先编码 '%' -> '%25'，再编码 '?' -> '%3F'、'#' -> '%23'，保留 Windows 盘符 'C:/'。
5. 实施注意：严禁把 len(text) <= 4000 硬断言套用到原 8 工具（server.py:198 的 get_transcript 最大可返回 200×4000 字）！共享紧凑序列化函数（separators=(",",":")、ensure_ascii=False）与 4000 字符硬断言仅作用于 list_action_items。
6. 实施注意：保留原 8 工具的 arguments or {} 归一化（test_mcp_server.py:156,410 传 arguments=None）；仅 list_action_items 在 or {} 前严格校验 arguments 类型与额外键，且绝不落入 tools.py:506-507 的 TypeError 回显。
7. McpServer.handle() 对非对象 params：带 id 请求统一返确定性 -32602（顶层非对象 message 保持 -32600）；无 id 通知即使 params 非法亦静默返回 None。所有异常在进入 server.py:172 前截断为固定安全文案。

验收与测试命令（获准后执行）：
- & $Python -m pytest backend/tests/test_wave22_mcp*.py backend/tests/test_mcp_server.py -q -rs
- & $Python tools/check-architecture.py

交付要求：逐条回报 AC-1~AC-3、常量保持默认 False 证明、S10-A 回归与 S10-B #1–#4 进程内注入测试证据（归档至 planning/progress/<日期>/wave-22/mcp/），移交 M22-QA-002。禁止修改台账、合并、启用或发布。
```

### 2.7 `M22-QA-002` — QA（MCP 只读扩展独立验收与回退 · 条件项）

```text
【待终审与开工授权 · 当前仅准只读核查】
项目：Meeting Copilot
岗位：QA（先读 .ai/roles/qa.md）
任务编号：M22-QA-002（Wave 22 MCP 扩展第 2 卡，P0 条件项）
用户目标：在核心验收与 BE-004 交付完成后，独立重跑 S10-A 并按 Tier 1 / Tier 2 分层验收 S10-B。

必读文件与章节：
1. AGENTS.md、WORK_STATE.md、WORK_EXECUTION_PROTOCOL.md、.ai/OWNERSHIP.md
2. .ai/roles/qa.md 与 planning/issues/wave-22/M22-QA-002.md
3. planning/WAVE_22_PLAN.md §3 S10、docs/07-testing/README.md §9 S10-B、docs/09-deployment/02-本地只读MCP-Server配置指南-v1.0.md §7

当前版本与授权：
- 前置要求：M22-BE-004 与 M22-QA-001 完成并交接 e2e/ + CTO 独立验收授权。条件不全仅做只读核查并停止。

允许与禁止范围：
- Allowed：e2e/**（MCP 场景与共享夹具）、planning/progress/<日期>/wave-22/mcp/**。
- Forbidden：backend/app/**、frontend/**、保护基线与台账。

工作清单（严格分层）：
1. 重跑 S10-A 全部通过（v7/v8 默认 8 工具、禁表/新表列隔离、桌面自检 8 工具、mode=ro + query_only=ON）。
2. Tier 1（默认 False 构建）：验证真实子进程与启动器传 --enable-action-items 仍 fail-closed 仅 8 工具、allow_abbrev=False 拒缩写；Python 进程内构造注入验 S10-B #1–#4（单只读快照、?/#/% 路径、10 字段严格白名单、3,999/4,000/4,001 字符边界、带 id 非对象 params 返 -32602 且无 id 通知静默、零回显截断、零网络/零写库）。
3. Tier 2（仅在 CTO 单独授权隔离分支改常量为 True 的测试/发布构建后执行）：S10-B #5 真实子进程、冻结入口、安装版 meeting-copilot-mcp.cmd 与外部客户端 9 工具握手及撤参重启回退 8 工具；未获 Tier 2 授权前诚实记为 NOT_EXECUTED。

交付要求：归档脱敏帧、SQL 表列清单、退出与版本证据至 planning/progress/<日期>/wave-22/mcp/ACCEPTANCE_REPORT.md，严格区分 REAL / MOCK / NOT_EXECUTED。禁止修改业务源码、台账、合并、启用或发布。
```

### 2.8 `M22-OPS-001` — Frontend / Electron 打包（Windows 安装器进程占用保护 · 独立项）

```text
【待独立开工授权 · 当前仅准只读核查】
项目：Meeting Copilot
岗位：Frontend / Electron 打包负责人（先读 .ai/roles/frontend.md）
任务编号：M22-OPS-001（Wave 22 独立评估项，P1，不阻断核心线）
用户目标：在 Windows 覆盖安装/卸载前精确检测外部 --mcp 与桌面后端进程占用，避免误杀其他会话或覆盖半损坏目录。

必读文件与章节：
1. AGENTS.md、WORK_STATE.md、WORK_EXECUTION_PROTOCOL.md、.ai/OWNERSHIP.md
2. planning/issues/wave-22/M22-OPS-001.md
3. planning/WAVE_22_PLAN.md §2.2 与 S7

当前版本与授权：
- 依赖：无前置研发卡，但须 CTO 独立开工授权。未获授权前仅做只读核查并停止。

允许与禁止范围：
- Allowed：frontend/electron-builder.yml、frontend/resources/installer-mcp.nsh、planning/progress/<日期>/wave-22/ops/**。
- Forbidden：更新源、签名策略、外部客户端会话、node_modules/app-builder-lib vendor 模板、backend/**、frontend/src/**、frontend/electron/**、保护基线与台账。

工作清单与硬门槛：
1. 先验证 WAVE_22_PLAN.md §2.2 全部 4 项门槛（assistedInstaller.nsh 最终目录时机、customCheckAppRunning 保留主程序安全退出、旧卸载器 /S --updated 风险、规范化完整映像路径精确比对与权限不足处理）。
2. 覆盖空格、中文、单引号、相邻同前缀目录、同名不同路径、UAC、权限不足、进程重启，区分桌面后端与真实 --mcp；交互提供中文重试/取消，静默不确定即非零退出。
3. 无法证明旧卸载器、UAC 内层或静默分支安全时不得放行，如实记录 NOT_EXECUTED 或失败并建议顺延。仅静态检查脚本文字不算实测。

验收与构建命令（获准后执行）：
- .\scripts\build-win-installer.ps1 -PythonBin $Python
- .\scripts\acceptance\verify-update-assets.ps1 -ReleaseDir .\frontend\release
- & $Python scripts/smoke_frozen_backend.py .\frontend\release\win-unpacked\resources\backend\meeting-copilot-backend.exe
- 叠加 S7 全场景 Windows x64 真实安装包实测。

交付要求：归档检测顺序/PID/映像路径/散列证据至 planning/progress/<日期>/wave-22/ops/，给出放行或顺延建议。禁止修改台账、合并、配置更新源或签名发布。
```
