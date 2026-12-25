# Wave 22 研发计划｜会后行动项、内置纪要模板、MCP 只读查询与安装包占用提示

**REWORK_PENDING_FINAL_REVIEW · 2026-12-25 · 独立复审整改已完成 · 10 张 Issue 卡已建卡 · 保护基线已同步 · GOV-001/002 保持 REVIEW · 未授权开工**

人工 CTO 确认 **D-4 选 B，其余全部选 A**。[23 号裁决](../docs/01-prd/23-Wave22-结构化行动项与内置纪要模板增量裁决-v1.0.md)、[OD-044](OPEN_DECISIONS.md) 和 [CCR-024 §6](ccr/CCR-024-structured-action-items-and-summary-templates-draft.md#6-人工-cto-裁决记录) 同步登记。人工 CTO 随后确认 **M-1～M-4 全部选 A**，见 [24 号裁决](../docs/01-prd/24-Wave22-MCP只读行动项查询增量裁决-v1.0.md) 与 [CCR-025 §6](ccr/CCR-025-mcp-readonly-action-items-draft.md#6-人工-cto-裁决记录)。OD-044 CLOSED，OD-045 CLOSED。**2026-12-25 按人工 CTO 批复完成 CCR-024 / CCR-025 全部 3 Blocking + 6 High + 5 Medium + 2 Low 独立复审整改、随审签方案 A 开关策略与 10 张 Wave 22 Issue 卡建卡，同步限定保护基线（见 [GOV_001_002_REWORK_SUMMARY.md](progress/2026-12-25/wave-22/GOV_001_002_REWORK_SUMMARY.md)）；`M22-GOV-001/002` 保持 `REVIEW` 待下一轮独立对抗式复审，仍未授权任何代码实施、数据库迁移、合并、生产启用或发布。**

| 核对对象 | 修订时的真实基线 |
|---|---|
| 产品和安装包 | [WORK_STATE.md](../WORK_STATE.md) 登记 v1.13.3、Schema v7、DONE 108。发布标签 `v1.13.3@1f8c073`，本次工作区 `1d3a557`，二者分别记录。 |
| 开发起点 | `origin/develop@7cdd843` 的 `frontend/package.json` 仍为 1.13.2。获准开工后核对最新 develop，记录实际基准 SHA、测试 SHA、安装包版本和散列，不混用发布证据。 |
| 范围依据 | [AGENTS.md](../AGENTS.md)、[执行协议](../WORK_EXECUTION_PROTOCOL.md)、[工程规范](../docs/08-engineering/README.md)、[未决台账](OPEN_DECISIONS.md)、[CCR-023](ccr/CCR-023-manual-explain-default-and-mcp-panel.md)。产品裁决 13、19、20、22、23、24 及契约边界见 CCR-024 §1、CCR-025 §1 和 §6。 |

## 1. 已裁决范围与准入

**目标**是让用户在会后主动提取并核对任务、跨会议跟进待办，按场景生成纪要。Windows 安装器占用提示单独评估和放行。

- **行动项**按 D-1、D-2、D-5～D-8 提供第五个详情 Tab、手工增删改、完成与取消、原句定位、跨会筛选、本机 MD/CSV 和短报复制。仅主动提取并在调用前告知字段、目标模型与费用。看板与纪要各自保存。默认 `keep_edited`，全部替换绑定版本和二次确认，空结果不清旧项。
- **纪要**按 D-3、D-9 保留首次默认七节 `prd_review`，增加 `weekly_sync`、`tech_design`、`brief_followup`。每会一个当前版本，旧无版本覆盖受限。原有自动生成纪要路径保留，不触发行动项提取。解释默认暂停且无自动分段时仍能使用最终转写。
- **MCP**按 D-4 B 另立 24 号裁决，M-1～M-4 均选 A。现行版本、旧配置与桌面自检保留 22 号八工具。未来仅获准构建、有效 v8、可信客户端显式选择三者同时满足时，该独立进程才增加 `list_action_items`。不随桌面能力或迁移自动启用。核心验 S10-A，扩展另验 S10-B。
- **不纳入**外部推送、跨会语义问答、会中 Agent 工具执行、多模态输入、实时提醒、MCP 写入、自动更新源、签名证书和 19 号裁决的九项暂缓能力。保持平台及安全边界、零新增第三方依赖、无新 WS 事件。D-10 保留 OD-031/032/035/041/042 为 OPEN。
- **审批先后**。产品取舍已登记，技术契约与保护基线已于 2026-12-25 按 GOV-001 → GOV-002 串行同步并进入 `REVIEW`（见 [核验报告](progress/2026-12-25/wave-22/TECH_CONTRACT_APPROVAL_REVIEW.md)）。**文档完成与技术契约批准不授予实施权。** Owner、Allowed / Forbidden Modules、测试和依赖齐备、阻塞清零且单独获准开工后才能编码。届时使用隔离 worktree，禁止直接 push main/develop。
- **开关与发布门控（随审签方案 A，2026-12-25 人工 CTO 确认）**。桌面核心能力在后续隔离专题分支完成核心全量验收（S1～S6、S8、S9、S10-A、S11～S13）后再整体合入 `develop`，**不新增桌面运行期开关或新环境变量**；未验收代码不合入 `develop`、不打入生产包。MCP 第九工具由 `backend/app/mcp/tools.py` 唯一代码级门控常量 **`MCP_ACTION_ITEMS_BUILD_ENABLED: bool = False`**（默认关闭、**严禁提供环境变量覆盖**；单测经构造参数注入；未来正式生产启用须人工 CTO 单独批准改常量）+ `--enable-action-items`（`build_parser(allow_abbrev=False)`）双重控制。迁移、合并、启用和发布分别审批。

## 2. 任务依赖、所有权与交接

下表是后续拟申请的写入范围。后端路径相对 `backend/app/`，前端路径相对 `frontend/`。每卡禁止修改未列模块。研发卡禁改保护基线、台账、依赖清单和无关域。只有另案放行的 BE-004 可改 MCP 实现。条件性改动先写入获批 Issue。状态以 [任务目录](ISSUE_CATALOG.csv) 和 [阻断队列](BLOCKED_QUEUE.md) 为准，**`M22-GOV-001` 与 `M22-GOV-002` 处于 `REVIEW`，其余八卡 `BLOCKED`，零 `READY`。**

| 任务 / 唯一负责人 | 依赖与交付 | 拟允许的文件及验收 |
|---|---|---|
| [`M22-GOV-001`](issues/wave-22/M22-GOV-001.md) 主控（契约审核人复核），P0 | **待终审（`REVIEW`）**。OD-044 已登记，已完成复审整改、限定保护基线同步与 7 张核心 Issue 建卡并向 GOV-002 交接 | 仅逐项获批的 CCR-024 §1.1 核心文档、Issue 和验收矩阵。交付 v8（7 索引）、Contract 01/05、UI v1.2、Runbook、Testing、Engineering 与 S1～S13 核心追踪（S10 限 A）。无业务写入权 |
| [`M22-GOV-002`](issues/wave-22/M22-GOV-002.md) 主控（契约审核人复核），P0 条件项 | **待终审（`REVIEW`）**。已承接 GOV-001 交接，完成 CCR-025 复审整改、共享基线同步与 3 张扩展 Issue 建卡 | Contract 01 §3.8.1/§5、配置指南 §7、Testing §9 `S10-B`、Engineering §5/§7 及 3 张 MCP 扩展卡。对照 CCR-025 §5 和 S10-B 复核。无业务写入权，不阻断核心 |
| [`M22-BE-001`](issues/wave-22/M22-BE-001.md) Backend，P0 | GOV-001 及开工许可。保留流式及旧 `complete_chat -> str`，新增非抽象 `complete_chat_response` 和 `LLMCompletionResponse`，原生 `stream=False`，严禁 `RemoteProtocolError` 重放，不执行工具 | `providers/{base,openai_compat,mock}.py`，需要时限定 `providers/registry.py`、`core/network.py` 为注入或共用错误处理。S2、S9 |
| [`M22-BE-002`](issues/wave-22/M22-BE-002.md) Backend，P0 | BE-001 + 获批 v8。唯一负责迁移（`isolation_level=None` + `BEGIN IMMEDIATE`）、同会约束、租约与部分唯一索引、用量、级联、行动项 API、导出、三出口日志脱敏及纪要记录全部新列读写和版本比较 | `storage/{database,v1enh_repo,meeting_repo}.py`、`domain/v1enh/{action_items,service,export,usage}.py`、`api/{routes_v1enh,schemas}.py`、`core/{errors,logging}.py`。`main.py` 限注入、CORS `expose_headers` 和日志（按方案 A 不改 `core/{feature_flags,config}.py`）。S1～S5、S8、S10-A、S11、S13 |
| [`M22-BE-003`](issues/wave-22/M22-BE-003.md) Backend，P0 | BE-002 交付 v8 及纪要仓储接口后接线。统一模板、`extra="forbid"`、同事务纪要用量、Mock、Map/Reduce、缓存、版本化 PUT 及响应映射 | `domain/v1enh/{summary,service}.py`、`api/{routes_v1enh,schemas}.py`。不直接修改仓储。S4、S6、S8、S13 |
| [`M22-BE-004`](issues/wave-22/M22-BE-004.md) Backend，P0 条件项 | GOV-002 + BE-002 的获批 v8、读取字段和八工具夹具 + 扩展单独开工许可。冻结 `MCP_ACTION_ITEMS_BUILD_ENABLED: bool = False`、`allow_abbrev=False`、单只读快照、共享紧凑序列化器与异常零回显截断 | `mcp/{__init__,server,tools}.py` 及 §2.1 专属测试。按 S10-B 补后端自动化并回归 S10-A。禁止写库、调用业务写服务、改 REST/WS 或启动器 |
| [`M22-FE-001`](issues/wave-22/M22-FE-001.md) Frontend，P0 | BE-002 + BE-003 接口就绪。实际请求、历史详情、汇总、模板确认与草稿、彻底删除 `HistoryPage.tsx:926-941`、跨页跳转、下载及复制 | `src/types/contract.ts`、`src/services/apiClient.ts`、`src/pages/HistoryPage.tsx`、`src/components/history/*`、`tests/**/*.test.{ts,tsx}`。`src/components/meeting/PrivacyConsentModal.tsx` 限获批告知。S3～S6、S8、S10-A、S11、S12 |
| [`M22-OPS-001`](issues/wave-22/M22-OPS-001.md) Frontend / Electron 打包负责人，P1 | 单独获准后可并行，先验证下述钩子可行性。无权修改更新源、签名策略、客户端会话或 vendor 模板 | `electron-builder.yml`、`resources/installer-mcp.nsh`。仅 S7 与安装包门禁，证据不足顺延 |
| [`M22-QA-001`](issues/wave-22/M22-QA-001.md) QA（Reviewer 独立复核），P0 | BE-002 + BE-003 + FE-001。核心场景实测与独立反例，无需等待 BE-004 或 OPS-001 | 仓库根 `e2e/` 及实施期 `planning/progress/<日期>/wave-22/core/`。S1～S6、S8、S9、S10-A、S11～S13。S7 随 OPS 独立验收 |
| [`M22-QA-002`](issues/wave-22/M22-QA-002.md) QA（Reviewer 独立复核），P0 条件项 | BE-004 + QA-001，另获验收授权。重跑 S10-A，再验 S10-B 的授权、协议、数据隔离、安装包与回退 | 交接后仅 `e2e/` 的 MCP 场景、共享夹具及 `planning/progress/<日期>/wave-22/mcp/`。禁止变更实现或放宽验收 |

**依赖顺序**。GOV-001 → BE-001 → BE-002 → BE-003 → FE-001 → QA-001 为核心主线。GOV-002 等待 GOV-001 交接，BE-004 同时依赖 GOV-002 和 BE-002，QA-002 同时依赖 BE-004 和 QA-001。OPS-001 独立。关闭 OD-045 只解决产品取舍。核心可单验 S10-A，纳入扩展的交付须通过两组 S10，均须另获相应授权。

### 2.1 共享写入交接

- `database.py`、`v1enh_repo.py`、`meeting_repo.py` 由 BE-002 唯一写入，交付含 `template_id/revision` 的读取、创建、条件更新和迁移夹具。`service.py`、`routes_v1enh.py`、`schemas.py` 按 BE-002 → BE-003 串行，接口不足退回 BE-002。BE-003 不得提前写共享文件。
- `backend/tests/` 限 Backend 写入。新文件按 `test_wave22_provider*`、`test_wave22_action*`、`test_wave22_summary*` 分属 BE-001、002、003。老文件按同序交接，尤其 `test_v1enh_unit.py` 的替身、版本断言及模板用例，不并行改同一夹具。BE-002 同步负责迁移、重聚类、MCP 原八工具隔离、用量和诊断反例，BE-001 负责网络、连接池及既有替身兼容。QA 提交独立场景和失败证据。
- `backend/tests/test_mcp_server.py` 及 v8 只读夹具按 BE-002 → BE-004 串行，后者新建 `backend/tests/test_wave22_mcp*.py`。保留八工具测试，另加第九工具测试。BE-004 只消费 v8，不改 `database.py` 和业务仓储。Contract 01、验收矩阵由主控按 GOV-001 → GOV-002 串行交接。
- `contract.ts`、`apiClient.ts` 和 `frontend/tests/` 仅 FE-001 写。`frontend/vitest.config.ts:10` 只收集 `tests/**/*.test.{ts,tsx}`。更新 `m5Contract05Api.test.ts` 和历史页测试，确认新增用例确实被执行。桌面 MCP 自检只回归默认配置。`e2e/` 及共享 fixture 仅 QA-001 → QA-002 串行写，旧冒烟按获批 D-9 兼容规则调整。不得以缺接口自动 skip 代替通过。
- 保持 `tools/check-architecture.py` 的五条检查。通过 `main.py` 回调读取活动态，领域不互导，路由不碰 SQLite，Provider 不导入 API，渲染层不导入 Node/Electron 原生模块。

### 2.2 OPS-001 的可行性门槛

核对 `frontend/electron-builder.yml:6-8,16-25,34-46` 与 `frontend/package-lock.json:3406-3408`。当前 `app-builder-lib 26.18.0` 使用辅助安装、`perMachine:false`、允许修改目录。`.gitignore:24` 忽略 build 目录。拟以 `buildResources: resources` 下可跟踪的 `installer-mcp.nsh` 显式配置 `nsis.include: installer-mcp.nsh`。以下模板均相对 `frontend/node_modules/app-builder-lib/templates/nsis/`，只读核查。

1. `assistedInstaller.nsh:18-46` 在目录页后仍可能补子目录。`installer.nsi:77-81` 的 `customInit` 太早，`installSection.nsh:33-38,52-66,81-83` 的 `customInstall` 在卸旧、复制之后。先证明能在最终目录确定后、任何终止进程、卸旧或复制之前检查，覆盖 UAC 内外实例及静默路径。
2. `include/allowOnlyOneInstallerInstance.nsh:32-42,64-77,93-141` 默认分支会按路径前缀匹配，可能调用 `Stop-Process` 或 `taskkill`。评估 `customCheckAppRunning` 替换时须保留主程序安全退出检查。`uninstaller.nsh:18-35,145-160` 中静默检查早于 `customUnInit`，交互检查早于 `customUnInstall`。
3. `include/installUtil.nsh:155-175,205-230` 会从注册表取得旧路径并执行旧卸载器。新钩子不能改写已交付的旧卸载器。须预检旧目录和新目标目录，验证旧 `/S --updated` 路径不会误伤相邻目录、重启的 MCP 或无关会话。无法证明时阻断该升级路径或顺延 OPS，禁止继续进入危险默认分支。
4. 以规范化的完整映像路径精确比对 `resources\backend\meeting-copilot-backend.exe`，结合文件占用及 PID 复核。`--mcp` 与桌面后端共享映像。不能只看进程名、命令行、路径前缀或可见用户。安全传递含特殊字符路径，不拼接可执行命令。无法读取或权限不足时交互模式提供中文重试/取消，静默模式非零退出，不提供跳过继续。重试须重新枚举并验证。

## 3. 验收标准 S1～S13

以下是**待执行**的验收设计。每个场景记录前置数据、操作、断言和证据。单测、契约、E2E 指自动化，实机及真实服务商单列。每个失败场景均比较操作前后主数据，区分请求元数据、已知用量和业务写入。S7 与 S10-B 独立放行。全部验收当前均为 NOT_EXECUTED。

### S1　Schema 初始化、迁移与外键｜BE-002，自动化

- 从空库、真正的 v6、v7 脱敏副本和含自定义纪要的 v8 分别启动，连续两次 `initialize()`。断言先有父表和 `summaries`，再迁移并登记版本。旧纪要首次为 `prd_review`，正文、来源、时间、行数不变，已有非默认模板及版本不被重置。
- 在增列、建表、建索引、登记版本前逐点故障注入。验证 `Database.initialize()` 使用 `isolation_level=None` + 唯一 `BEGIN IMMEDIATE`（失败完整 `ROLLBACK`），`recursive_triggers=ON` 下 `DELETE FROM meetings` 级联清零且 `foreign_key_check` 0 行。失败不得虚报 v8 或进入业务写入。再次启动可补齐已知兼容缺项，同名错列、错误索引、错误 FK 和未知高版本必须停止。核查 `action_item_requests` 4 新列、`state` 含 `'joined'` 与部分唯一索引、`title = trim(title)` / `owner_name <= 120` / `due_text <= 120` / `lower(provider)`、`length(trim(evidence_quote)) > 0` 及 3 个失效触发器刷新 `updated_at`。
- 在 `foreign_keys=ON` 下执行真实 `apply_speaker_assignments`（验证 4 步事务恢复顺序）和单句改归属。临时空说话人可删除，快照姓名保留、失效负责人 ID 置空并降标，人工改名和持久化人员不误删。两位临时说话人交换原句后仍参会的原绑定不丢失。来源删除或改文同时清 ID、时间和引文并刷新 `updated_at`。查看删除查询计划能使用两个外键索引。
- 核对 `backend/tests/test_v1enh_unit.py:125`、`test_wave10_diarization.py:190`、`test_wave14_usage_insights.py:60`、`test_recluster.py:370-379`。升级版本断言并证明 v6 夹具没有 v7/v8 专属对象、列和版本行，禁止只改数字。

### S2　Anti-Fake、空结果与兼容重试｜BE-001/002，协议桩及实云分列

- 预置人工、已完成和未编辑 AI 项。模拟 200 空正文、空 choices、错误对象、非 JSON、围栏、缺键、额外键、越界、类型错误、空白标题、有效与结构非法项混合、全部结构非法、拒绝、仅工具调用、`finish_reason=length` 但 JSON 完整。逐例断言 `502 PROVIDER_UNREACHABLE`，旧行动项不变，零 Mock 回退。
- 五窗中任一窗失败整次不替换。超过 `20` 窗上限返回 `422 VALIDATION_ERROR`，调用前弹窗告知预估窗口数。全部显式 `{"items":[]}` 在两种模式下返回 `empty` 且保留旧项，普通提取全部被抑制返回 `unchanged`，含待核对项时只增补不覆盖，全部替换遇到待核对项则 409。无转写但有旧分段返回 `404 TRANSCRIPT_NOT_FOUND`，请求数为零。
- 上游 400/422 被映射后，只有白名单证据明确为不支持 `response_format` 时才允许一次去参数重试。比较两次请求除该字段外一致，后续窗口沿用兼容模式。第二次格式失败停止。再次 401/403、407、429、直连超时按原码及上游状态核对。
- 普通参数错误、欠费、审核、鉴权、限流、DNS、TLS、代理、超时、坏 JSON、仅 `error.param` 或详情被抑制均不得触发格式重试。生产 Mock 配置被拒绝。获授权的 qwen-plus 和 DeepSeek 各记录实际结果，严禁把桩数据归为 REAL。

### S3　同会证据与长会议｜BE-002/FE-001，仓储、模型桩和 UI

- 两场会议放入同名人员、未参会持久化人员及真实跨会 ID。手工 POST/PATCH 越界引用或绑定空白原句返回 422（手工有效绑定派生纯连续前缀 ≤ 400 字且不拼 `...`，初始 `verified`），守卫拒绝跨会 INSERT/UPDATE、仅空白 `evidence_quote`、篡改行动项所属会议、迁移已被引用的原句到另一会议以及原文不包含的引文。AI 伪造、跨会、`task_span` 在同句出现次数 ≠ 1（0 次或 ≥ 2 次）或引用未送入本窗的原句时，来源三字段全清并待核对；合法 `evidence_quote` 取连续原文子串 ≤ 400 字、不拼 `...`。非法负责人不得保留关联或冒充已确认姓名。
- 用“本周先不做”配“本周完成”、真实但无关 ID、假设、原句中嵌入指令、发言人与经办人不同、同名和无依据日期做反例。不得自动确认为事实。合法示例的原文、时间、原句跳转逐字比对。`PATCH` 实质改 `title`/`owner_name`/`owner_speaker_id`/`due_text` 时不调 LLM 确定性降 `unverified`（保留有效 `source_utterance_id`）；等待期 `rename_speaker` 触发提交冲突 `409 stale_input`；标题改写和重聚类后重核。
- 使用关闭自动解释且无分段的会议夹具，按最终转写提取。单句超窗仍覆盖尾部，重叠片段同一任务只保留一条，同句两个独立任务保留两条。依次提出、改派、取消不得产生三条开放任务，有歧义时验证保留原数据及显式冲突。

### S4　并发、幂等与人工保护｜BE-002/003，异步屏障及双连接

- 在模型响应前设置屏障，两个相同基线和模式的请求共享一个运行。单窗正常一次调用，N 窗正常 N 次，格式兼容最多额外一次。在途提取每 `15–30s` 续租（总租期 ≤ `300s`），leader 登记 `state='pending'` 由 DB 部分唯一索引 `idx_action_item_requests_active_extract` 保证跨进程单会议仅一个 `pending` 提取；同进程（同 `owner_instance_id`）joiner 以各自 `request_id` 写入 `state='joined'` 绑定同一 `run_id` 后等待共享任务，提交/失败原子更新全部 `('pending','joined')` 行；仅当 `lease_expires_at_ms < now_ms` 或确认本机已退出旧实例时才把该过期 `(meeting_id, run_id)` 下全部 `('pending','joined')` 行原子转为 `unknown`（绝不破坏其他活跃进程的 `pending`/`joined`）。异模式、旧版本、同键异载荷和无法合并的跨进程请求返回 409，不另启动计费任务。
- 人工新建、AI 改标题及勾选后重提取。断言原 ID、人工字段、完成态、来源和 Mock 标记保留，不另生相同开放项。先 DELETE 后普通重提取命中标记不复活。检查一句多项与无来源弱键的边界。
- 分别在两种模式等待期执行 PATCH、DELETE、新建、重聚类、同秒连续改动、重新开启再结束。旧提交冲突 409，不覆盖、不复活。活动/暂停返回 `MEETING_ALREADY_ACTIVE`。会议已删返回 404，所有从表仍为空。全部替换漏确认 422，旧确认 409，只有新版本明确确认且结果满足 CCR-024 §3.3 才可替换。
- 取消发起者及单个等待者，验证其余等待者获得一致结果，任务完成、失败、取消后 inflight 为空。提交后同 ID 重放和模拟崩溃重启均不重复请求、写入或记账。不同目标模板的并发写入见 S6。

### S5　删会、筛选与导出｜BE-002/FE-001，事务、下载和文件回读

- 在两场会议分别插入同名任务，检查跨会错引不能落库。对异常历史副本注入错引，迁移须拒绝。正常删除后仅目标会议的行动项、标记、请求、引文和用量归零。中途故障完整回滚，不影响另一会议或全局说话人。
- 会议、负责人、状态、关键词交叉筛选，含 `%`、`_`、反斜线和相同秒时间；不存在的 `meeting_id` 在列表与导出均返回 `200` 空列表 / 空表头。核对总数、稳定分页、全部匹配导出和零结果。超限拒绝，禁止把当前页或其他负责人的记录误作全部。D-5 已批准范围；桌面核心按方案 A 在隔离专题分支全量验收后再合入 `develop`（不新增桌面运行期开关）。
- 逐列注入 `=1+1`、`+1`、`-1`、`@SUM`、前导空格、Tab、BOM、零宽字符 `\u200b`（及 `Cc`/`Cf` 控制符）、LF、CR、CRLF 及其组合，混入中文、双引号、逗号、嵌入换行。按标准 CSV 解析回读，行列不变，危险字段首字符为文本前缀，普通文本不被改写。MD 导出将单元格内换行转为空格并转义 `|`、`\`、`[`、`]`、`(`、`)`、`<`、`>`、`` ` ``。核对 MD/CSV 字段白名单及来源标识，原句引文、内部 ID 与请求信息的专用标记不得出现。MD 不产生可执行 HTML 或外链加载。
- 验证媒体类型、UTF-8、扩展名、无 CRLF 注入、ASCII fallback 与 `filename*=UTF-8''`。从实际允许的前端源读取 `Content-Disposition` 并核对中文文件名和备用名，全程无外网请求。

### S6　模板生成、缓存与编辑｜BE-003/FE-001，单测、契约和双窗口

- 首次无模板为七节 PRD。按获批模板逐套跑短会、Map/Reduce、确定性 Mock。核对 7/5/6/4 个有序 H2、Action Items 分别在 6/5/6/3，支持历史大小写、括号、加粗和冒号变体。拒绝空节、伪标题、代码块、四空格缩进、HTML 注释、重复、错序和额外 H2。失败保留旧正文，PRD 不虚构出处。
- 已有短报时，缺省或显式请求其他合法模板且未强制均返回短报原版本，不再调用 LLM，也不等待在途强制重生。未知模板即使有缓存仍 422。`SummaryGenerateRequest` 与 `SummaryUpdateRequest` 须 `extra="forbid"`，拒绝 `system_prompt`/`tools` 等额外字段。无可编辑 Prompt，客户端注入的指令或工具配置不得透传。`POST /summary` 的 `upsert_summary` 与 `usage_records` 同事务，Map-Reduce 部分失败与 `409 SUMMARY_CONFLICT`（会议未删时）按已知消耗结算用量，删会 `404` 零补账。彻底删除 `HistoryPage.tsx:926-941` 的关键词硬编码阈值分支（覆盖 `prd_review` 及全部 3 套非 PRD 模板）。
- 先有人工 PRD，取消切换后正文及版本不变。确认切换后 POST/GET/PUT 与重启读取均返回真实模板。强制但未指定时沿用当前模板。两个窗口不同模板写入只允许一个成功，PUT 与重生双向竞争、旧草稿分别断言 409 冲突，旧客户端无版本覆盖写入按 D-9 及 CCR-024 §4.2 断言 422。冲突不能显示成功。纪要操作不改看板，反向操作不改纪要。

### S7　安装器占用保护｜OPS-001，Windows x64 安装包实测

- 使用已知旧版安装包覆盖、同版本覆盖、自定义新旧目录、普通卸载和静默卸载。含空格、中文、单引号、相邻同前缀目录、同名不同路径、UAC、权限不足和进程重启。分别运行桌面端及由外部客户端启动的真实 `--mcp`，区分主程序占用。
- 记录首次检测、旧卸载器调用和复制顺序，比较前后 PID、映像路径、会话可用性和文件散列。占用时提示中文关闭指引，取消不改文件，重试必须重新检测，手动解除后才能继续。静默检查不确定即非零退出，不误杀、不强制终止其他会话。仅检查脚本文字或模拟锁不算实测。
- 无法验证旧卸载器、UAC 内层或静默分支的安全性则本卡不放行。记录 `NOT_EXECUTED` 或实际失败，不阻断已明确拆出的其他卡。

### S8　REST 契约与鉴权｜BE-002/003、FE-001、QA，接口与 E2E

- 对 CCR-024 §4.3 每条有效路由验证缺失、错误和正确 Token，未授权 401 且无副作用。核对 200/201、字段类型、可空性、统计数与统一错误信封。不存在的会议、纪要、原句集和行动项分别返回对应 404。
- 表驱动测试 ID（`act_<32-hex>`）、枚举、字符串边界、分页 0/1/200/201、负 offset、空 PATCH、显式 null、伪造来源、非法受保护字段、姓名与 ID 冲突及缺版本。`format: str` 非法导出格式返 `400 VALIDATION_ERROR`（`400/422` 的 `message`/`details` 均禁回显用户输入原值），参数校验 422；冻结 7 值 `details.reason` 枚举。GET 静态 export 可下载，非 GET 访问 `/export` 在任何 payload/query 下均于鉴权后直返 `405`（附 `Allow: GET`）且不进仓储。
- 重发创建 POST 即使原行已删除也不重建，同键不同内容 409，重复 DELETE 404。无实质变更不误置编辑标志。真实前端请求体、附件和错误码联合与 Contract 01/05 逐项核对。

### S9　Provider 兼容及连接复用｜BE-001，替身、协议桩与本地 HTTP

- 检索既有直接子类，验证 9 个文件内 11 个替身均可实例化，原流式解释、追问、纪要及旧 `complete_chat` 字符串调用不变。对仅支持流式的旧替身调用新方法须明确失败。Mock 与真实实现的响应形状一致，来源取 Provider 属性。
- 捕获原生 `stream=False`、可选字段的传递及省略。测试无 choices、空 content、缺 usage、仅工具调用及 Ollama 无 Key。行动项不执行任何工具。协议桩之外启动本机回环 HTTP 测试服务，不注入 transport，识别同一连接复用、单次 `min(60s, remaining_total_300s)`、每窗前检查总预算耗尽即抛 `504 PROVIDER_TIMEOUT`、池失效与代理隔离。严禁复制 `RemoteProtocolError` `stale_retry` 重放：`RemoteProtocolError` / `ReadError` / `WriteError` / `ReadTimeout` 仅淘汰坏连接后立刻报错（仅建连前 `ConnectError` / `ConnectTimeout` / `PoolTimeout` 允许池重建或代理回退）。
- CCR-019 覆盖 8 KB 边界、无法取得密钥、短密钥、HTML、嵌套非标量、回显敏感值。只允许经脱敏白名单详情，正文和未批准字段不进入日志或错误消息。

### S10　MCP 只读隔离与隐私｜两组独立判定

#### S10-A　核心必验，BE-002、FE-001、QA-001（M-1 默认边界）

1. 用 v7 和升级后的 v8 隔离库，通过真实 stdio 完成 `initialize → tools/list → tools/call`。默认及未放行版本恰为 `list_meetings, get_meeting, get_transcript, get_summary, search_meetings, search_kb, list_terms, get_usage` 八个。按 CCR-013 §3 核对语义，以 v7 的真实 `tools/list`、八工具响应和 `backend/tests/test_mcp_server.py:169–192` 为对照，逐个比对参数 schema 和返回键。猜名 `list_action_items` 须拒绝（`-32602`），批量和直调分发也不得读新表。旧版若不识别新启动参数可安全退出，不能启动扩展。
2. 在两版隔离库的解释、追问、声纹、设置分别植入独有标记。用设置夹具存放虚构的密钥和音频路径标记，不创建音频文件或虚构表列。仅在 v8 的 `action_items`、`action_item_requests`、`action_item_suppressions` 增加独有标记。测试进程用 SQLite 授权回调核验读取的表列，独立 stdio 验返回。八工具均不读禁表、不泄漏标记、`template_id`、`action_revision`、纪要 `revision` 或请求信息。保留知识库原有 `version`。`get_summary` 可返回原纪要行动段，`get_usage` 可返回原聚合，两者不混入看板数据。验证转写默认及上限 200 句、单条内容 4,000 字符上限、`search_kb` 仅本地 BM25 且 `is_mock=true`。
3. 对同一数据库并发桌面 WAL 写和 MCP 读。在测试夹具中核验连接 URI 的 `mode=ro` 和 `PRAGMA query_only` 返回 1，尝试写入必须失败。单独核对 MCP 进程无业务写入、无 DDL、无迁移、无监听端口、无网络、无 Provider 或额外记账。桌面自检仍独立启动、如实报告八项并退出。
4. 单独在 REST 的 `q/owner`、引文、标题、密钥与上游回显注入标记，覆盖 URL 编码、重复值和全部 HTTP 状态码（含 `401/405/422/500`）。验证 `SecretRedactingFilter` 在 `stderr`、`DailyRotatingFileHandler`、`RecentErrorBufferHandler` 三处出口均剥离 `/api/v1/action-items` 及 `/api/v1/action-items/export` 的完整查询串。访问日志、诊断、异常及前端错误不得泄漏正文。截获提取请求，确认无外会内容、知识库、追问、解释或声纹。

#### S10-B　独立扩展，BE-004、QA-002（M-1～M-4）

**当前 BLOCKED / NOT_EXECUTED**。产品预期取自 [24 号裁决](../docs/01-prd/24-Wave22-MCP只读行动项查询增量裁决-v1.0.md) §2，技术契约已按复审整改待终审（待下一轮独立对抗式复审后报 CTO 终审，见 [CCR-025](ccr/CCR-025-mcp-readonly-action-items-draft.md) §7）。BE-004 仅在 BE-002 完成并获独立开工和测试许可后开展后端验证。QA-002 待 BE-004、QA-001 完成并另获授权后按两层独立复验，须同时提供 S10-A 和 S10-B 证据。未执行不得计通过。

1. **M-1 · 准入与失效（Tier 1 默认 `False` 构建）**。验证默认 `MCP_ACTION_ITEMS_BUILD_ENABLED=False` 严禁环境变量绕过（真实子进程/启动器传入完整 `--enable-action-items` 仍 fail-closed 仅 8 工具；`build_parser(allow_abbrev=False)` 拒缩写）。在 Python 进程内经构造参数注入门控对同一有效 v8 库验证启用与禁用实例分别返回 9 和 8 个工具，前者仅多 `list_action_items`，桌面自检仍为 8。逐项回归原八工具。无选择、门控为 `False`、v7、超前版本、半迁移、错列、视图替表及运行中失效均不能发现或调用新工具；验证 `isolation_level=None` + 显式 `BEGIN`/`ROLLBACK` 单只读快照（复核与查询同快照）及路径含 `?/#/%` 的 `open_readonly` URI 安全编码。仍可握手时只列原八工具，新工具按未知工具拒绝（`-32602`），不得读取行动项业务行。检查名称猜测、缓存、批量、直调、参数缩写和请求内伪造开关。拒绝增删改及提取。缺库允许安全退出，不得建库。失效后即使库恢复，原进程也不能自动升权。
2. **M-2、M-3 · 行范围与筛选**。用两场同名同秒、已结束的 live 会议，另备活动会、Mock 和 Replay 会、模拟条目及已删会。混入手工项、AI 项、人工改过的 AI 项、待核对项及与旧纪要冲突的项。省略参数只得跨会非模拟 open 项。指定会议、`open/done/cancelled/all`、负责人单独及组合筛选，逐项比对交集。同名均匹配，姓名按快照精确匹配，引号、`%`、`_` 及反斜线按字面处理。未知会议、无命中和已删会议查询均为空页。改派、完成、单项删除及删会在提交后的新查询中生效，其他条目和会议不受影响。
3. **M-3、M-4 · 字段与协议**。校验发现 schema、请求 id、`isError=false` 和可二次解析的单个 text 块。内层仅 `items/has_more/next_offset`，每项严格等于 `meeting_id, title, owner_name, due_text, priority, status, origin, evidence_status, source_mode, is_mock` 十键。验证未知姓名和期限为空串、人工修改 AI 项仍为 ai、`live` 与布尔 `false`。定位原文不代表确认承诺。测默认 20、合法 1/100、非法负数与 0/101、offset 边界、超长或空字符串、非法枚举、额外键、布尔、浮点及显式 `null/false/[]/0` 参数；验证 `McpServer.handle()` 对带 `id` 请求的非对象 `params` 统一返 `-32602`（顶层非对象 `message` 保持 `-32600`；无 `id` 通知即使 `params` 非法亦静默 `None`）。非法入参 `-32602`，损坏值或查询故障 `-32603`，解析失败、无效请求、未知方法分别 `-32700/-32600/-32601`。合法通知无回帧，批量逐项隔离。用不同标记验证 `list_action_items` 与权限复核的所有异常在进入 `server.py:172` 前已截断为固定安全文案，检查 stderr、诊断及错误帧不泄漏 `str(exc)`、参数、正文、SQL 或路径。
4. **M-4 · 字符预算与隔离**。用中文、表情、引号和换行构造内层 JSON 为 3,999/4,000/4,001 字符的候选页，验证 `tools.py` 与 `server.py` 共用唯一紧凑序列化器（`separators=(",",":")`、`ensure_ascii=False`）并硬断言 `len(text) <= 4000`，计入转义、标点及分页信息。4,000 可完整返回，超出时按整条缩页。即使请求 100 条也不得超限或删字段。`has_more=true` 时 `next_offset=offset+实际返回条数` 且严格前进，末页 `false/null`。静态库按 `updated_at DESC, id ASC` 排序无重漏，翻页间有修改则从头刷新。异常夹具单行装不下时报错，不能裁断 JSON 或伪造空页。仅用 CCR-025 §2、§3 规定的列，禁止读辅助表内容或回查原句。禁出引文、内部 ID（允许会议 ID）、时间戳、模型、模板、版本、请求或删除标记。任务指令作为文本，不执行、不外发。重跑 WAL、禁止写入、MCP 零网络和零计费断言。
5. **M-1 · 真机和回退（Tier 2 隔离 `True` 构建）**。仅在人工 CTO 单独授权隔离分支将 `MCP_ACTION_ITEMS_BUILD_ENABLED` 设为 `True` 构建测试/发布包（严禁把 `True` 直接合入 `develop`）后执行；未获 Tier 2 授权前诚实记为 `NOT_EXECUTED`。配置前核对接收方、跨会范围、字段、留存及可能计费风险和关闭方法的告知。仅用隔离合成数据，分别验证源码、冻结入口、安装版 `meeting-copilot-mcp.cmd` 的参数传递与外部客户端 9 工具握手。自检不替代外部验收。撤去参数、停止并重启相关进程，刷新后仅八工具，旧缓存调用失败，库不变。保存脱敏帧、SQL 表列清单、退出及版本证据。已交付客户端的副本无法撤回。

### S11　费用、来源与失败一致性｜BE-002、QA，事务故障注入

- 建立已知各窗 token 数的响应，含缺失用量的估算、兼容重试、空结果和多个等待者。检查每个逻辑运行最多一条汇总、提供商和模型准确，已知消耗总数及费用符合 CCR-024 §3.5。无实际消耗不得重复记账。
- 模拟部分成功后失败、取消、旧版本冲突和提交内记账失败。原业务记录不被破坏，已知消耗按批准口径幂等补记，未知扣费不冒充零消耗。删除后迟到结果不重建用量。Mock 金额为零，真实模型处理 Mock/Replay 历史时会议与模型来源独立显示。
- 按 D-6，启动、结束会议、自动纪要、缓存命中、模板变化和重进历史页的额外提取调用均为零。按方案 A，桌面核心在隔离专题分支全量验收后再整体合入 `develop`，不新增桌面运行期开关。

### S12　历史页端到端｜FE-001、QA，Vitest 和桌面验证

- 断言实际网络请求包含目标模板、版本、确认和正确 Token。切会议、切模板、并行窗口、冲突及请求迟到均不能污染当前详情。未保存草稿可取消，不能被静默丢弃。
- 准备至少 51 场会议，跨会筛选后访问首页以外的目标，加载目标详情，切转写 Tab，滚动并高亮正确原句。缺原句、失效 ID 和已删会议不得跳往其他会议。列表勾选、取消和编辑后刷新集合版本及筛选结果。
- 纪要旧负责人、看板新负责人、已完成、已取消、待核对及 Mock 项混合时，短报只呈现获批范围且不重复。无安全分节时提示，不从“降级”“10%”构造 200ms 或 Redis 配额。检查知识库沉淀仍只用纪要。用夹具验证剪贴板成功、不可用和拒绝，桌面复核实际粘贴内容。复制与导出网络记录中无额外外发。

### S13　真实副本升级、回滚和再升级｜BE-002/003、QA，隔离演练

- 在授权脱敏副本制造未检查点 WAL 写入。验证一致性备份能读到最后一条已提交数据，记录版本、行数、摘要、`integrity_check=ok` 和 `foreign_key_check` 无行。备份失败阻断迁移。禁用实际用户数据目录做破坏性演练。
- v7 → v8 → 写入短报、手工编辑、待办和删除记录 → 隔离副本用裸 v7 读写 → 再升级。反例应能识别旧七节正文仍挂短报标签和 PUT 不推进版本。正式回滚路径必须通过兼容版或停止写入阻止该损坏。原库及兼容路径对比无错标、无人工状态丢失、无已删内容复活。
- 注入迁移失败、模拟恢复旧备份，列出恢复将丢失或重新出现的数据。未经额外恢复授权不得覆盖现有库。保留验证结果和回滚顺序，不归档真实正文或密钥。

## 4. 质量门禁与回滚

下列命令仅在后续获准实施与验收时从仓库根目录执行。先核对解释器及依赖，示例使用仓库的 Windows 虚拟环境。每步单独记录退出码、收集数、通过、失败、跳过和原因，确认关键反例实际运行。

```powershell
$Python = (Resolve-Path -LiteralPath '.\backend\.venv\Scripts\python.exe').Path
& $Python tools/check-architecture.py
& $Python -m pytest backend/tests -q -rs
& $Python -m pytest e2e -q -rs
& $Python -m unittest discover -s tools -p "test_*.py"
npm --prefix frontend run typecheck
npm --prefix frontend test
npm --prefix frontend run build
```

发布包、QA-002 安装版验收或 OPS-001 放行时追加下列检查，并在 Windows 隔离环境完成对应实测。

```powershell
.\scripts\build-win-installer.ps1 -PythonBin $Python
.\scripts\acceptance\verify-update-assets.ps1 -ReleaseDir .\frontend\release
& $Python scripts/smoke_frozen_backend.py .\frontend\release\win-unpacked\resources\backend\meeting-copilot-backend.exe
```

- **证据**。按 `planning/progress/<YYYY-MM-DD>/wave-22/` 归档场景、环境、命令、版本、实际调用数、断言和脱敏结果。每项注明 `REAL / MOCK / REPLAY / NOT_EXECUTED` 及 PASS/FAIL/跳过原因。真实连接协议桩只证明传输行为，模型仍是模拟。真实云端须有授权 Key。实云、真实声卡、Windows 进程和安装器结论互不替代。跳过不得计通过。
- **放行**。P0 自动化、契约、集成与架构门禁通过后方可建议合并，按纳入范围核对全部场景。未验收能力保持关闭或从发布范围移除，单独记录剩余风险与授权，不继承其他波次豁免。PR 写明范围、版本、影响、开关、测试、回滚及未决项。
- **回滚**。若有扩展，先按 CCR-025 §5 撤去参数、停用 BE-004 并复验原八工具。再按 CCR-024 §5 停新入口和写入、确认在途任务收尾、保存 v8 一致副本。按 FE-001 → BE-003 → BE-002 → BE-001 逆序回退并保留 v8 保护。旧安装包忽略新列不等于写入安全。物理恢复须单独授权。OPS 回退需恢复配置、移除自定义引用并重建后验证实际生成脚本，防止自动发现默认 `installer.nsh`。回退包也须复核占用风险。

## 5. CTO 裁决与任务追踪

2026-12-25 人工 CTO 先确认 [23 号裁决](../docs/01-prd/23-Wave22-结构化行动项与内置纪要模板增量裁决-v1.0.md) 和 OD-044。原备选见 [CCR-024 §6](ccr/CCR-024-structured-action-items-and-summary-templates-draft.md#6-人工-cto-裁决记录)。下表为 D-1～D-10，MCP 另案记录紧随其后，均未授权开工。

| 编号 | 选择 | 落地边界 | 受影响任务及验收 |
|---|---|---|---|
| D-1 | A | 独立看板、第五 Tab、跨会视图、v8 及最小辅助数据随会删除 | BE-002、BE-003、FE-001，S1、S4、S5、S13 |
| D-2 | A | 提取独立请求，失败隔离 | BE-001、BE-002、BE-003，S2、S4、S11 |
| D-3 | A | 四套内置模板，首次默认 PRD | BE-003、FE-001，S6、S12 |
| D-4 | B | 24 号已裁决，旧八工具不扩权，CCR-025 技术契约独立审签 | BE-002、FE-001、QA-001 验 S10-A。GOV-002、BE-004、QA-002 另验 S10-B |
| D-5 | A | 全部匹配项按白名单本机导出，短报只复制 | BE-002、FE-001，S5、S8、S12 |
| D-6 | A | 仅主动提取，调用前告知，已知消耗幂等结算 | BE-001、BE-002、FE-001，S2、S9、S11 |
| D-7 | A | 最小删除标记防同键复活，版本确认全替换，空结果不清空 | BE-002、FE-001，S2、S4、S5 |
| D-8 | A | 原文定位不证明承诺，歧义待核对，缺依据不指派 | BE-002、FE-001，S3、S12 |
| D-9 | A | 每会单一当前版本，覆盖确认，拒绝旧无版本覆盖写入 | BE-002、BE-003、FE-001，S4、S6、S8、S13 |
| D-10 | A | 会后跟进优先，五个既有 OD 仍 OPEN，安装器独立放行或顺延 | GOV-001、OPS-001，S7、§2、§4 |

**MCP 另案**。下表 M-1～M-4 为 CCR-025 裁决编号。§6 的 M-01～M-06 是首轮评审问题，保留前导零分开追踪。2026-12-25 人工 CTO 在 D-4 B 基础上确认 [24 号裁决](../docs/01-prd/24-Wave22-MCP只读行动项查询增量裁决-v1.0.md)，OD-045 CLOSED。[CCR-025 §6](ccr/CCR-025-mcp-readonly-action-items-draft.md#6-人工-cto-裁决记录) 保留未采纳的备选项。

| 编号 | 选择 | 产品规则 | 复验 |
|---|---|---|---|
| M-1 | A | 默认关闭，显式选择且满足准入条件才增加第九个只读工具 | S10-A、S10-B 第 1、5 项 |
| M-2 | A | 可跨会议，只查已结束的 live 会议非模拟项，默认未完成，可筛状态及负责人 | S10-B 第 2 项 |
| M-3 | A | 十字段含负责人快照和截止原文，允许按姓名筛选 | S10-B 第 2～4 项 |
| M-4 | A | 默认 20 条，最多请求 100 条，每页 JSON 文本 ≤ 4,000 字符，按完整记录缩页 | S10-B 第 3、4 项 |

**剩余审批**。CCR-024（G1-01～G1-10）与 CCR-025（G2-01～G2-05）技术契约及 G1-DOC/G2-DOC 保护基线已按独立复审整改待终审（GOV-001/002 保持 `REVIEW`，待下一轮独立对抗式复审通过后报 CTO 终审）。**各研发/QA/OPS 任务的独立开工授权、合并、数据库迁移、生产启用及发布仍待 CTO 另行审批。**

## 6. 首轮评审问题追踪

此表保留首轮 23 项设计处置和复验入口。产品规则以 §5 为准。技术契约已按复审整改待终审，代码实施与验收结果均未产生。

| 编号 | 修订落点及裁决依据 | 复验入口 |
|---|---|---|
| B-01 | 计划 §1、§5 与 CCR §1.1 登记 23 号裁决、保护基线、导出范围和分离审批 | GOV-001、D-1～D-10 |
| B-02 | CCR §2.3–2.4 在全部写路径校验同会、清除失效引用及派生快照 | S1、S3、S5 |
| B-03 | CCR §3.3–3.4 以版本和稳定键防重复、丢更新及删除复活，按 D-7 A 确定标记保留 | S4、S8、S11 |
| B-04 | CCR §3.2 严格完整性校验，合法空、错误和去重分开，按 D-7 A 确定空结果语义 | S2、S4 |
| H-01 | CCR §2.1 父表先建、事务、结构验证及登记顺序 | S1、S13 |
| H-02 | CCR §5 降级写保护、WAL 一致副本及恢复风险 | S13 |
| H-03 | CCR §3.3 来源可定位与事实核实分开，按 D-8 A | S3 |
| H-04 | CCR §3.2–3.3 分窗预算、片段定位、全局合并、改派及撤销 | S2～S4 |
| H-05 | CCR §3.1 保留旧方法和子类兼容，新方法独立类型 | S9 |
| H-06 | CCR §3.1 仅依据已脱敏上游状态重试，保留错误分类 | S2、S9 |
| H-07 | CCR §3.1 连接池、请求超时、总预算及重放限制 | S9、S11 |
| H-08 | CCR §4.2 缓存优先、按版本确认与 PUT 竞争，按 D-9 A | S4、S6、S8 |
| H-09 | CCR §4.1、§4.4 标题语义归一化及多路径安全展示 | S6、S12 |
| H-10 | 计划 §2.1 客户端实参、测试目录及真实收集 | S8、S12 |
| H-11 | 计划 §2.2 先检后卸、路径权限与旧卸载器门槛 | S7 |
| M-01 | CCR §4.3 固定路由、输入、状态码及幂等协议 | S8 |
| M-02 | CCR §4.4 全列公式防护、附件与跨源读取 | S5 |
| M-03 | CCR §4.3–4.4 筛选与导出同口径，访问日志去查询串 | S5、S10-A |
| M-04 | CCR §2.2–2.4 默认值、外键索引、单句改归属及重聚类 | S1、S3 |
| M-05 | CCR §3.5、§4.5 用量和默认关闭，D-6 A 仅主动触发 | S2、S11 |
| M-06 | 计划 §2.1、CCR §4.2–4.4 双数据源、跨页跳转与共享写入 | S6、S12 |
| L-01 | 计划开头分列开发 SHA、发布标签、工作区与安装包 | GOV-001、S13 |
| L-02 | 计划 §5、CCR §1 统一裁决编号，限定 OD-022 引用 | GOV-001、S5 |
