# 05 — Summary, History Search, Glossary & Usage Contract v0.1（M5 V1.0 增强收官契约）

- **状态**：Approved（随 Wave 5 规划 PR 批准生效；2026-12-11 依 [CCR-007](../../planning/ccr/CCR-007-docs-alignment-with-current-implementation.md) 修订；2026-12-25 依 [CCR-024](../../planning/ccr/CCR-024-structured-action-items-and-summary-templates-draft.md) 增补 Wave 22 目标契约，**`技术契约已按复审整改待终审` · 尚未实施 · 未授权开工**）
- **适用阶段**：Wave 5（M5 V1.0 收官：会后一键纪要与 `.md` 导出、历史会议回看与跨会议全文搜索、术语表自动抽取/会中高亮/热词同步、本地用量与费用估算）
- **权威依据**：[01-SSOT-Meeting-Copilot-v1.0.md](../00-ssot/01-SSOT-Meeting-Copilot-v1.0.md)、[01-PRD-Meeting-Copilot-v1.0.md §5.7, §5.9, §5.10, §9](../01-prd/01-PRD-Meeting-Copilot-v1.0.md)

---

## 1. 核心业务规则

### 1.1 会后一键纪要与 `.md` 导出（PRD §5.9）

**Wave 23 · [CCR-026](../../planning/ccr/CCR-026-wave23-agent-trust-draft.md) T6。** 新生成纪要仅使用本进程可证明的成功终稿绑定的原出处。逐条核实原会议、文档版本、分块及当前允许范围，候选、失效来源、进程重启后缺凭证的旧记录不背书。凭证仅在进程内存保留，最多 2,048 条，淘汰后同样视为缺证。禁止新增持久化原文快照、检索或额外模型调用。普通内容仍可归纳。带显式历史出处的陈述须完整摘录，分窗和汇总均须验证陈述与来源对应关系，禁止跨窗借号。需求变更无历史依据时写“无可核对的历史 PRD 出处”。漏引或错引替换整项为“此项出处待核对”，无法安全隔离则失败保旧。保留人工编辑、四模板及并发版本保护。只有完整问题匹配且有有效依据的回答可消除未答提示。
- **固定 7 块 Markdown 结构**：
  1. `## 1. 会议信息`（主题、开始时间、时长、参会说话人列表）
  2. `## 2. 议题列表`（按时间顺序）
  3. `## 3. 核心结论`
  4. `## 4. 需求变更点`（相对历史 PRD 的新增/修改/删除，附 `📎 文档名 › 章节` 出处；无检索出处时如实写明，严禁编造）
  5. `## 5. 待确认问题`（会上未明确点 + 解释卡片「你可以问」中尚未在会中追问回答的问题）
  6. `## 6. Action Items`（负责人按说话人推断 + 待办事项）
  7. `## 7. 风险与依赖`
- **长会议 Map-Reduce**：当待汇总的 `utterances` + `segments` 总字符数超过阈值（默认 `6000` 字符，支持测试注入缩短阈值）时，按时间窗切分多批先生成阶段摘要（Map），再汇总输出最终 7 块纪要（Reduce），响应字段标明 `used_map_reduce: true`。
- **可编辑与导出**：支持人工修改并保存 `PUT /api/v1/meetings/{id}/summary`，以及 `GET /api/v1/meetings/{id}/summary/export` 直接下载 `.md` 文件。

#### Wave 22 目标契约：四套内置模板、单版本保护与数据源隔离（CCR-024 G1-07 / 23 号裁决 D-3、D-9，尚未实施）

- **四套固定内置模板**（注册表统一维护 ID、语义角色、有序标题、变体归一化、Map/Reduce 指令及 Mock 渲染器；严格遵守 [19 号裁决](../01-prd/19-文档承诺能力暂不实施增量裁决-v1.0.md) 第 5 项，**严禁开放自定义 System Prompt**）：

| 模板 ID | 有序二级标题（`## n. 标题`） | Action Items 位置 | 默认性 |
|---|---|---|---|
| `prd_review` | 会议信息、议题列表、核心结论、需求变更点、待确认问题、Action Items、风险与依赖 | 6 | 首次生成与自动纪要默认 |
| `weekly_sync` | 会议信息、进展同步、关键结论、阻塞与风险、Action Items | 5 | 显式选择 |
| `tech_design` | 会议信息、方案议题、架构与接口结论、风险与折中、待确认问题、Action Items | 6 | 显式选择 |
| `brief_followup` | 一句话结论、关键决定、Action Items、待确认问题 | 3 | 显式选择 |

- **自动纪要与语义归一化**：结束会议后台自动生成纪要沿用默认 `prd_review`，**不触发行动项提取**；消除旧 `num == "6"` 特判，按模板及语义角色匹配大小写、括号后缀、加粗、编号与冒号变体；拒绝空节、代码围栏/四空格缩进/HTML 注释中的伪标题、重复、错序及多余 H2（允许明确「暂无」正文与外层 ` ```markdown ` 围栏剥离）；失败保留旧正文；PRD 需求变更严禁编造出处；Map/Reduce 与 Mock 均按所选模板运行；自由编辑 `PUT` 不套用严格生成标题校验。
- **单版本状态机、严格入参校验与旧客户端兼容限制**：每会仅存一份当前纪要。`SummaryGenerateRequest` 与 `SummaryUpdateRequest` 须改为 `extra="forbid"`，拒绝 `system_prompt` / `tools` 等非法额外字段。`POST /summary` 的 `upsert_summary` 与 `usage_records` 纳入同一事务；Map-Reduce 部分失败或 `409 SUMMARY_CONFLICT`（会议未删时）按已知消耗结算用量，删会后返 `404` 零补账。已存在纪要且 `force_regenerate` 为缺省/`false` 时优先返回缓存正文、真实 `template_id` 与 `revision`（即便传了另一合法模板亦零调用、不加入在途重生；非法模板仍返 `422`）。强制重生缺省沿用当前模板，显式指定才切换，须传入 `expected_revision` 与 `confirm_overwrite=true`。`PUT` 必须携带 `expected_revision` 且仅更新正文、`updated_at` 与 `revision`（保留原模板与生成来源）。**旧客户端无版本覆盖写入返回 `422 VALIDATION_ERROR`，版本冲突返回 `409 SUMMARY_CONFLICT`（保留人工草稿）**；仅 `POST` 首次创建可省略版本或传 `0`。D-9 A 已接受该兼容性限制，客户端须同步升级。
- **双数据源隔离**：`summaries.content_md` 仅作为纪要快照；结构化看板、跨会待办与待办导出只读 `action_items`。纪要导出、知识库沉淀与 MCP `get_summary` 继续只读 `summaries.content_md`，二者互不回写。

### 1.2 历史会议与跨会议全文搜索（PRD §5.10）
- 列表返回所有历史会议（按 `started_at DESC` 排序），包含 `speaker_count`、`utterance_count`、`segment_count`、`has_summary`；
- 跨会议全文搜索同时检索 `utterances.text` 与 `explanations.content_md`，返回匹配类型（`utterance` / `explanation`）、高亮上下文片段、`start_ms`、对应 `meeting_id`、`utterance_id` / `segment_id`；
- 删除会议时级联删除该会议下的 `utterances`、`segments`、`explanations`、`meeting_qas`、`summaries` 与 `usage_records`（若会议正在进行中返回 `409 MEETING_ALREADY_ACTIVE`）。
  - **Wave 22 目标契约（Schema v8，未实施）**：在删 `utterances` 前同事务显式删除本会 `action_items`、`action_item_requests`、`action_item_suppressions`（会议 FK `CASCADE` 兜底），清理本会在途提取任务，迟到结果不得重建任何记录；不影响其他会议与全局持久化说话人。

### 1.3 术语表、会中高亮与热词同步（PRD §5.7）
- 每个知识库维护独立术语表 `kb_terms`（`term`, `definition`, `source_chunk_id`, `source_doc_id`, `source_doc_name`, `source_heading_path`）；
- 支持手动增删改及一键自动抽取 `POST /api/v1/kbs/{kb_id}/terms/extract`（Mock 模式基于业务词/括号释义/标题规则确定性抽取并标 `is_mock: true`，云端模式调用 LLM 抽取）；
- 同库同名术语（忽略大小写与首尾空白）不允许重复（返回 `409 TERM_CONFLICT`）；
- 当 `settings.asr.hotwords_enabled == true` 时，开会建连按优先级聚合去重热词：① 启用术语表词条 → ② 当前会议标题核心专有词 → ③ 当前会议关联启用知识库的文档标题与 `heading_path` 核心专有词（上限 100 词，单条 2~32 字符，严禁外发知识库正文），聚合规则详见 Contract 03 §2.7；`GET /api/v1/terms/active` 仍返回当前生效术语与 `hotwords` 列表，供前端在转写面板与解释卡片中实时高亮与悬浮释义。

### 1.4 本地用量与费用估算（PRD §9 成本 & Wave 14 17 号增量裁决）
- 仅在本地 SQLite 统计，绝不上报任何遥测；
- 每次回放/监听、解释、追问、纪要生成、术语抽取、向量化记录一条 `usage_records`（记录 `asr` 音频毫秒数、`llm`/`embedding` 估算输入/输出 token 数与参考估算费用 CNY，并标注 `is_mock`；Mock 模式下 `estimated_cost_cny == 0.0` 但保留估算 token/时长便于评估真实用量）；
- **Wave 23 例外** 查历史在本地返回固定提示时不调用回答模型、不生成 LLM 账单。向量按实际调用全局计量。已送模的内容即使被拦截或部分失败，仍按已知消耗结算，估算以实际提示和原始输出为准。未知消耗不冒充免费或精确账单，不重发补账。模拟属性分别按服务确定。
- **Wave 23-R1** 受保护流有明确用量时即便无正文也按该次已知输入、输出记账一次。缺统计时沿用已知消耗估算规则，不虚构消耗。纪要四模板的显式出处在各章节都要绑定，独立尾注、版本标签与核验允许的等义写法不得丢失已唯一对应的完整原句。
- **Wave 14（`CCR-006` / 17 号增量裁决）**：
  - 后端内置按 `(kind, provider, model 前缀)` 匹配的参考单价表（更新日期 `2026-12-11`，仅作用于新写入记录，不回算历史），未命中回退通用参考单价并标 `basis = generic`；现行条目与官方来源见 [CCR-008](../../planning/ccr/CCR-008-usage-pricing-table-refresh.md)；
  - 实时会议结束时按实际启用的每一路独立 ASR 通道分别记账（双路各记 1 条，单路/回放记 1 条）；
  - 新增 `GET /api/v1/usage/by-provider` 与 `GET /api/v1/usage/daily` 两个纯本地聚合只读接口，按本地时区自然日分桶、空日补零、默认隔离 Mock（`include_mock = false`）。
- **Wave 22 目标契约：行动项提取与多模板纪要用量结算（CCR-024 G1-06 / 23 号裁决 D-6，尚未实施）**：
  - 每次逻辑提取对应唯一 `run_id`，据此确定唯一 `usage_records.id`，仅由执行者为有实际消耗的运行写**一条** `kind='llm'` 汇总（含各窗与有实际消耗的兼容重试）；
  - 优先取合法上游 token 数，缺失时按现行估算口径补齐，建连失败或明确未处理的拒绝不计为成功；
  - 合法空结果记录实际消耗；部分窗口已消耗后失败、取消或 CAS 冲突时原行动项不动，会议仍存在则按同一 `run_id` 单独结算已知消耗；提交失败仅允许幂等补记已知消耗，**禁止重调模型补账**；
  - `POST /summary` 的 `upsert_summary` 与 `usage_records` 纳入同一事务；Map-Reduce 部分失败或 `409 SUMMARY_CONFLICT`（会议未删时）按已知消耗结算用量，删会后返 `404` 零补账；
  - 进程崩溃或不明扣费标为 `unknown`，不冒充零消耗；会议已删则不补写、不重建；Mock 金额恒为 `0.0`，会议 `source_mode` 与模型 `is_mock` 独立显示。

### 1.5 架构解耦铁律（防 `NO_CROSS_DOMAIN_IMPORT` 违规）
- 新增领域包 `backend/app/domain/v1enh/`（含 `summary.py`、`glossary.py`、`usage.py`、`service.py`，Wave 22 目标新增 `action_items.py`），**严禁**导入 `app.domain.kb` / `app.domain.realtime` / `app.domain.explain` / `app.domain.session_state`；
- 所有跨领域协作与仓储注入统一在 `backend/app/main.py` 组装。

### 1.6 会议沉淀回知识库（历史纪要页）
- 历史纪要详情页「沉淀到知识库」将当前纪要 `content_md` 以 `.md` 文件上传至用户选定的已启用知识库（仅 1 个启用库时默认使用该库；存在 ≥ 2 个启用库时先弹窗让用户选择目标库）；复用 Contract 02 §4.2 上传接口，无新增 REST / WS 契约；
- 默认以 **`conflict_policy=ask`** 提交；若目标库已存在同名文档（返回 `409 DOC_CONFLICT`），弹出冲突确认对话框由用户明确选择「覆盖旧文档」（`overwrite`）、「作为新版本保留」（`keep_new_version`）或「取消」，**严禁未经用户确认静默覆盖同名文档**（2026-12-23，[CCR-021](../../planning/ccr/CCR-021-summary-deposit-collision-policy.md)）；
- 无启用知识库、读取库列表失败或处于演示/离线态时降级为复制 Markdown 到剪贴板并给出准确反馈（不可用/拒绝/成功分别提示）；上传失败时弹窗显示原因并保留重试/复制/取消入口。
- **数据源隔离（Wave 22）**：沉淀至知识库始终仅使用 `summaries.content_md`，不混入 `action_items` 结构化看板数据。

### 1.7 结构化行动项提取、一致性与本机导出（Wave 22 目标契约 / CCR-024 G1-03～G1-05、G1-09，`技术契约已按复审整改待终审 · 未实施`）

#### 1.7.1 LLM 非流式底座与兼容重试（G1-04）
- 保留 `LLMProvider.stream_chat` 与 `OpenAICompatLLMProvider.complete_chat -> str` 现有签名；基类新增非抽象 `complete_chat_response(...) -> LLMCompletionResponse`（默认显式报错不支持，不调 Mock、不以流式拼接冒充）。`LLMCompletionResponse` 含 `content: str | None`、`tool_calls`、`finish_reason`、可选 `usage`。
- 原生 `stream=False`，温度建议 `0.1`，复用 `NetworkPolicy` 与 `SharedHttpClientPool`。单次超时取 `min(60s, remaining_total_300s)`，每窗发送前检查单调时钟总预算（`300s`），耗尽即抛 `504 PROVIDER_TIMEOUT`、超限不提交。**严禁复制 `openai_compat.py:372-375` 对 `httpx.RemoteProtocolError` 的 `stale_retry` 重放**：对 `RemoteProtocolError` / `ReadError` / `WriteError` / `ReadTimeout` 仅淘汰坏连接后立刻报错（防发送后双倍计费）；仅对明确发生在请求发出前的建连错误（`ConnectError` / `ConnectTimeout` / `PoolTimeout`）允许池连接重建或 `NetworkPolicy.should_retry` 代理回退。
- 首次请求带 `response_format={"type":"json_object"}`。**每逻辑提取最多一次去 `response_format` 兼容重试**，且仅当 `details.network.stage == "http_status"`、`http_status in {400, 422}` 并由 CCR-019 白名单脱敏证据明确指出不支持该参数时触发；其余错误（欠费、审核、401/403、407、429、DNS、TLS、超时、坏 JSON、证据模糊）严禁重试。
- 严禁生产环境静默降级 Mock（未配置/选中 Mock 返回 `400 PROVIDER_NOT_CONFIGURED`）；严禁自动执行工具调用；仅允许用户主动触发并在调用前告知发送字段、目标模型、预估窗口数与潜在多窗费用（结束会议/自动纪要/切模板/进历史页均零提取调用）。

#### 1.7.2 分窗、严格 JSON v1 校验与反幻觉（G1-05）
- 读取本场最终 `utterances`（无最终转写返 `404 TRANSCRIPT_NOT_FOUND`，不回退旧 `segments`），严禁夹带外会、人工待办、知识库、声纹、解释、追问或密钥。初始分窗预算 `6,000` 字符（计入指令、重叠与输出预留；单句超窗按原文偏移拆片，禁止静默截尾）；**单次提取最大窗口数上限 `20` 窗（超限返 `422 VALIDATION_ERROR`）**，调用前弹窗告知预估窗口数。
- 每窗 `0–100` 项、响应正文上限 `256 KiB`；严格校验唯一 UTF-8 JSON 对象（根键仅 `items`，每项恰好含 `event`、`title`、`source_ref`、`task_span`、`owner_ref`、`due_text`、`priority` 七键；禁止额外字段、重复键、NaN、围栏、前后赘文）；要求 `finish_reason == "stop"`、无拒绝、无工具调用。
- 候选 JSON v1 示例：

```json
{
  "items": [
    {
      "event": "task",
      "title": "提交评审清单",
      "source_ref": "u7",
      "task_span": "提交评审清单",
      "owner_ref": "s2",
      "due_text": "周五前",
      "priority": "medium"
    }
  ]
}
```

- **反幻觉与证据等级（D-8 A）**：`evidence_status="verified"` **仅代表原文片段已定位，不代表承诺成立**。同一原句中 `task_span` 出现次数 ≠ 1（0 次或 ≥ 2 次）时视为无法唯一定位，降标 `unverified` 并清空来源三字段；唯一命中后 `evidence_quote` 取含 `task_span` 的连续原文子串（上限 `400` 字符、**不拼接 `...`**，保证满足 `instr(u.text, evidence_quote) > 0`）。来源缺失、伪造、跨窗越界时清空来源 ID/时间/引文并置 `unverified`；负责人非法/同名/无指派依据时置空 `owner_speaker_id` 并降标；日期无原文支持清空并降标；否定、假设、嵌入指令不得自动确认为事实。

#### 1.7.3 并发、幂等、进程租约、删除标记与人工保护（G1-03）
- 写请求携带 `request_id`（UUID）与 `expected_revision`（非负整数）；`action_item_requests` 记录 `operation`、`owner_instance_id`、`created_at_ms`、`lease_expires_at_ms`，`state` 取 `pending | joined | committed | failed | unknown`，并建部分唯一索引 `idx_action_item_requests_active_extract`（限定 `operation='extract' AND state='pending'`，确保跨进程单会议仅一个 leader `pending` 提取）。在途提取每 `15–30s` 续租（总租期不超过 `300s` 预算）。仅同进程（同 `owner_instance_id`）、同会议、同模式、同确认范围、同基线、同模型配置的并发请求共享同一 `run_id`，joiner 以各自 `request_id` 写入 `state='joined'` 绑定 leader 的 `run_id` 与租约后等待共享任务；提交/失败原子更新该 `(meeting_id, run_id)` 全部 `('pending','joined')` 行。异模式/旧版本/同键异载荷/跨进程无法合并返 `409 ACTION_ITEM_CONFLICT`；重发已结束请求返 `409 ACTION_ITEM_CONFLICT`（`already_processed`）不复建不重计费；**仅当 `lease_expires_at_ms < now_ms` 或确认为本机已退出旧实例时**才允许将崩溃遗留的该 `(meeting_id, run_id)` 下全部 `('pending','joined')` 行原子转为 `unknown`（绝不自动重放，也不破坏其他活跃进程的 `pending`/`joined`）；单等待者取消不取消共享任务。
- 提取输入快照摘要必含本会 `utterances` 序列、归属及参会说话人 `(speaker_id, name)`（提取等待期 `rename_speaker` 触发提交冲突 `409`，`details.reason="stale_input"`）。提交短写事务执行 CAS（复核会议存在性、`status='ended'`、非活动态、`action_revision` 与输入快照）；已删返 `404`，重活动返 `409 MEETING_ALREADY_ACTIVE`。`PATCH` 实质修改 `title` / `owner_name` / `owner_speaker_id` / `due_text` 时**不调 LLM**，确定性将 `evidence_status` 降为 `unverified`（保留仍有效的 `source_utterance_id` 供回看跳转）。
- 以本会原句 ID + 原文任务片段绝对起止偏移计算稳定摘要 `identity_key`（无可靠定位用独立前缀规范化摘要作弱键，不存原文）。默认 `replace_mode="keep_edited"` 保留全部 `origin="manual"` 或 `edited_by_user=1` 的条目；删除时物理删正文并在 `action_item_suppressions` 留存最小键至删会或有效 `replace_all` 以防复活。`replace_all` 须绑定版本并显式 `confirm_replace=true`，仅完整、无待核对、无冲突的非空结果可覆盖；**合法空结果（`outcome="empty"`）在两种模式下均绝不清空旧数据**；全部被去重/抑制归为 `outcome="unchanged"`；存在歧义/冲突整次返 `409 ACTION_ITEM_CONFLICT`。

#### 1.7.4 本机 MD/CSV 导出、剪贴板短报与隐私（G1-09）
- **导出白名单（D-5 A）**：仅含会议名、会议日期、任务、负责人快照、截止原文、优先级、状态、原句时间、证据状态、数据来源标识 10 项；**严禁导出引文正文、内部 ID（含任务/说话人/原句 ID）或请求元数据**。
- **格式规范**：与列表同筛选口径、导出全部匹配记录、上限 `10,000` 行（超限返 `422 VALIDATION_ERROR`，禁静默截断）。CSV 为 `text/csv; charset=utf-8` + UTF-8 BOM + 标准库 `csv.writer` + CRLF；对每个不可信文本单元格实施**双条件公式注入防护**——原始值以 Tab/CR/LF 起始，或**跳过前导 Unicode 空白及 `Cc`/`Cf` 控制符（含 BOM 与零宽字符 `\u200b`）后**以 `= + - @` 开头，均在**原始值最前**加单引号。MD 为 `text/markdown; charset=utf-8`，将单元格内换行转为空格并转义 `|`、`\`、`[`、`]`、`(`、`)`、`<`、`>`、`` ` ``。
- **响应头与日志**：`Content-Disposition` 沿用 `filename="<ascii>"; filename*=UTF-8''<encoded>`（清理 CR/LF/路径/控制符），CORS 仅对既有允许本机来源暴露 `Content-Disposition`。查询串剥离必须在 `SecretRedactingFilter` 中实现（覆盖 `stderr`、`DailyRotatingFileHandler`、`RecentErrorBufferHandler` 三处出口），对 `/api/v1/action-items` 及 `/api/v1/action-items/export` 的**全部 HTTP 状态码（含 `401/405/422/500`）**生效，覆盖 URL 编码与重复参数，禁漏 `q`/`owner`/引文/模型错误原文。
- **剪贴板短报**：本机一次性组合已保存纪要的非行动章节与当前结构化未完成待办（待核对项单列，注明模拟/回放来源），不拼接旧纪要行动段以防重复；草稿未保存或无法安全拆分先提示；**彻底删除** `HistoryPage.tsx:926-941` 的关键词硬编码阈值推测分支（覆盖 `prd_review` 及全部 3 套非 PRD 模板）；剪贴板成功/拒绝/不可用分别反馈；全程零 LLM、零自动外发。

---

## 2. SQLite 持久化模型（现行 Schema v7；Wave 22 目标 Schema v8，`backend/app/storage/` 唯一管理）

> 现行 `v1.13.3` 实现为 `SCHEMA_VERSION = 7`；Wave 22（CCR-024）目标契约为 `SCHEMA_VERSION = 8`（`技术契约已按复审整改待终审 · 尚未实施`），完整 DDL、7 个显式索引、10 个有限例外触发器与迁移规则见 [03-database §4.3](../03-database/README.md#43-schema-v8wave-22-目标契约ccr-024技术契约已按复审整改待终审--未实施)。

- `summaries`（现行 v7）：`meeting_id` (PK), `content_md`, `model`, `provider`, `is_mock` (bool), `used_map_reduce` (bool), `updated_at`, `created_at`
  - **Wave 22 目标新增列（v8，未实施）**：`template_id` (`TEXT NOT NULL DEFAULT 'prd_review'`), `revision` (`INTEGER NOT NULL DEFAULT 1 CHECK (revision >= 1)`)
- `meetings`（Wave 22 目标新增列，v8，未实施）：`action_revision` (`INTEGER NOT NULL DEFAULT 0 CHECK (action_revision >= 0)`)
- `action_items` / `action_item_requests` / `action_item_suppressions`（Wave 22 目标新增表，v8，未实施）：详见 [03-database §4.3.3](../03-database/README.md#433-新增表与索引3-表-7-个显式索引完整-ddl)
- `kb_terms`：`id`, `kb_id`, `term`, `definition`, `source_chunk_id`, `source_doc_id`, `source_doc_name`, `source_heading_path`, `created_at`, `updated_at`（唯一约束 `(kb_id, lower(term))`）
- `usage_records`：`id`, `meeting_id`, `kind` (`asr|llm|embedding`), `provider`, `model`, `is_mock` (bool), `audio_ms`, `input_tokens`, `output_tokens`, `estimated_cost_cny`, `created_at`（索引：`idx_usage_records_meeting`、`idx_usage_records_kind`、`idx_usage_records_created_at`）

---

## 3. REST 接口清单（全部需 `X-MC-Token` 鉴权）

### 3.1 会后纪要
- `POST /api/v1/meetings/{meeting_id}/summary` — 现行 v7 Request: `{ "force_regenerate"?: false }`；**Wave 22 目标 Request（未实施，`extra="forbid"`）**: 新增可选 `template_id`（`prd_review | weekly_sync | tech_design | brief_followup`）、`expected_revision`（整数 `>= 0`；仅首次创建可省或传 `0`，覆盖须匹配当前版本）、`confirm_overwrite`（覆盖时必为 `true`）；`upsert_summary` 与 `usage_records` 同事务，Map-Reduce 部分失败或 `409 SUMMARY_CONFLICT`（会议未删）按已知消耗结算，删会 `404` 零补账 → Response `200`:
  ```json
  {
    "meeting_id": "mtg_xxx",
    "content_md": "# 会议纪要：会员积分V3评审\n\n## 1. 会议信息\n...",
    "model": "mock-gpt",
    "provider": "mock",
    "is_mock": true,
    "used_map_reduce": false,
    "created_at": "2026-12-25T04:00:00Z",
    "updated_at": "2026-12-25T04:00:00Z"
  }
  ```
  - **Wave 22 目标 Response 必返新增字段（未实施）**：`"template_id": "prd_review"`, `"revision": 1`（未知模板绝不回落默认值）。
  - 错误与兼容（Wave 22 目标）：无鉴权 `401`、会议不存在 `404 MEETING_NOT_FOUND`、活动/暂停中 `409 MEETING_ALREADY_ACTIVE`、版本冲突/异目标并发 `409 SUMMARY_CONFLICT`、非法模板或覆盖缺版本/缺确认 `422 VALIDATION_ERROR`、上游失败 `502`/`504`（保留旧纪要）。
- `GET /api/v1/meetings/{meeting_id}/summary` — 返回已生成纪要（未生成返回 `404 SUMMARY_NOT_FOUND`；Wave 22 目标必返真实 `template_id`、`revision`）
- `PUT /api/v1/meetings/{meeting_id}/summary` — 现行 v7 Request: `{ "content_md": "..." }`；**Wave 22 目标 Request（未实施，`extra="forbid"`）**: `{ "content_md": "...", "expected_revision": 1 }` → Response `200`（人工编辑保存，仅变更正文、`updated_at` 与 `revision`，保留原模板与来源）
  - 错误与兼容（Wave 22 目标）：缺 `expected_revision`（含旧客户端无版本覆盖写入）或空正文返回 `422 VALIDATION_ERROR`；版本过期返回 `409 SUMMARY_CONFLICT`（保留草稿）；无纪要返回 `404 SUMMARY_NOT_FOUND`。
- `GET /api/v1/meetings/{meeting_id}/summary/export` — Response `200`（`Content-Type: text/markdown; charset=utf-8`，`Content-Disposition: attachment; filename="..."`）
  - 新增可选 Query `format=md|docx|html`（默认 `md`，完全向后兼容）：`docx` 返回 `application/vnd.openxmlformats-officedocument.wordprocessingml.document`，`html` 返回零依赖自包含 `text/html; charset=utf-8`（正文全部 HTML 转义）；PDF 由客户端本地打印生成，不经后端（2026-12-12，[20 号增量裁决](../01-prd/20-Wave16-转写与纪要多格式导出增量裁决-v1.0.md) / [CCR-010](../../planning/ccr/CCR-010-transcript-and-summary-export.md)）

### 3.2 历史会议与全文搜索
- `GET /api/v1/meetings` — Query: `limit=50&offset=0` → Response `200`:
  ```json
  {
    "items": [
      {
        "id": "mtg_xxx",
        "title": "会员积分V3评审",
        "status": "ended",
        "source_mode": "replay",
        "started_at": "...",
        "ended_at": "...",
        "duration_s": 120,
        "speaker_count": 2,
        "utterance_count": 12,
        "segment_count": 4,
        "has_summary": true
      }
    ],
    "total": 1
  }
  ```
- `GET /api/v1/meetings/search` — Query: `q=<keyword>&limit=30` → Response `200`:
  ```json
  {
    "query": "滚动12个月",
    "items": [
      {
        "meeting_id": "mtg_xxx",
        "meeting_title": "会员积分V3评审",
        "started_at": "...",
        "hit_type": "utterance | explanation",
        "utterance_id": "utt_xxx",
        "segment_id": null,
        "speaker_name": "他人",
        "start_ms": 1200,
        "snippet": "...积分过期改成滚动12个月..."
      }
    ]
  }
  ```
- `DELETE /api/v1/meetings/{meeting_id}` — 级联删除整场会议（进行中会议返回 `409 MEETING_ALREADY_ACTIVE`） → Response `200` `{ "deleted": true, "meeting_id": "mtg_xxx" }`

- `GET /api/v1/meetings/{meeting_id}/transcript/export` — Query: `format=srt|vtt|txt|md`（必填）、`channel=all|loopback|mic`（默认 `all`）；Response `200`（`text/plain; charset=utf-8`，`vtt` 为 `text/vtt; charset=utf-8`，`Content-Disposition: attachment`）；按 `utterances.start_ms / end_ms` 生成时间轴，一条 utterance 一个字幕 cue（2026-12-12，[20 号增量裁决](../01-prd/20-Wave16-转写与纪要多格式导出增量裁决-v1.0.md) / [CCR-010](../../planning/ccr/CCR-010-transcript-and-summary-export.md)）
  - 错误码：会议不存在 → `404 MEETING_NOT_FOUND`；无转写 → `404 TRANSCRIPT_NOT_FOUND`；非法 `format` / `channel` → `400 VALIDATION_ERROR`

### 3.3 术语表与生效热词
- `GET /api/v1/kbs/{kb_id}/terms` → `{ "kb_id": "...", "items": [TermItem] }`
- `POST /api/v1/kbs/{kb_id}/terms` — Request: `{ "term": "滚动12个月", "definition": "每笔积分自获得起满12个月过期", "source_chunk_id"?: null }` → `201`
- `PATCH /api/v1/terms/{term_id}` — Request: `{ "term"?: "...", "definition"?: "..." }` → `200`
- `DELETE /api/v1/terms/{term_id}` → `200` `{ "deleted": true, "term_id": "..." }`
- `POST /api/v1/kbs/{kb_id}/terms/extract` — 自动从知识库已解析分块抽取术语并入库（跳过已存在同名术语）→ `200` `{ "kb_id": "...", "extracted_count": 5, "skipped_count": 1, "is_mock": true, "items": [...] }`
- `GET /api/v1/terms/active` — Query: `kb_ids=default,kb_2`（省略则取所有启用知识库）→ `200` `{ "items": [TermItem], "hotwords": ["滚动12个月", "..."] }`

### 3.4 本地用量与费用估算
- `GET /api/v1/usage/summary` — Query: `meeting_id?` → `200`:
  ```json
  {
    "meeting": {
      "meeting_id": "mtg_xxx",
      "asr_duration_s": 120.0,
      "llm_input_tokens": 1800,
      "llm_output_tokens": 650,
      "embedding_tokens": 300,
      "estimated_cost_cny": 0.0,
      "has_mock_usage": true
    },
    "total": {
      "meeting_count": 3,
      "asr_duration_s": 360.0,
      "llm_input_tokens": 5200,
      "llm_output_tokens": 1900,
      "embedding_tokens": 2400,
      "estimated_cost_cny": 0.0,
      "has_mock_usage": true
    }
  }
  ```
- `GET /api/v1/usage/by-provider`（Wave 14 `CCR-006`）— Query: `range=30d|month|all`（默认 `30d`）, `tz_offset_minutes=-720..840`（默认 `0`）, `include_mock=false|true`（默认 `false`） → `200`:
  ```json
  {
    "window": {
      "range": "30d",
      "from": "2026-11-06T16:00:00Z",
      "to": "2026-12-06T16:00:00Z",
      "tz_offset_minutes": 480
    },
    "pricing_updated_at": "2026-12-11",
    "items": [
      {
        "kind": "asr",
        "provider": "volcengine",
        "model": "seedasr_twopass",
        "is_mock": false,
        "record_count": 24,
        "audio_s": 51960.0,
        "input_tokens": 0,
        "output_tokens": 0,
        "estimated_cost_cny": 14.43,
        "unit_price_ref": {
          "basis": "provider_table",
          "label": "¥1.00 / 小时",
          "unit": "hour",
          "cny_per_unit": 1.0,
          "input_cny_per_1k": null,
          "output_cny_per_1k": null,
          "updated_at": "2026-12-11"
        }
      }
    ],
    "total": {
      "record_count": 250,
      "asr_duration_s": 59760.0,
      "llm_input_tokens": 581200,
      "llm_output_tokens": 195400,
      "embedding_tokens": 124800,
      "estimated_cost_cny": 18.38,
      "has_mock_usage": false
    }
  }
  ```
- `GET /api/v1/usage/daily`（Wave 14 `CCR-006`）— Query: `range=7d|30d|month`（默认 `7d`）, `tz_offset_minutes=-720..840`（默认 `0`）, `include_mock=false|true`（默认 `false`） → `200`:
  ```json
  {
    "window": {
      "range": "7d",
      "from": "2026-11-29T16:00:00Z",
      "to": "2026-12-06T16:00:00Z",
      "tz_offset_minutes": 480
    },
    "days": [
      {
        "date": "2026-11-30",
        "asr_audio_s": 0.0,
        "llm_input_tokens": 0,
        "llm_output_tokens": 0,
        "embedding_tokens": 0,
        "estimated_cost_cny": 0.0,
        "has_mock_usage": false
      }
    ]
  }
  ```

### 3.5 M5 及 Wave 22 新增标准错误码
| Code | HTTP Status | 含义 |
|---|---|---|
| `SUMMARY_NOT_FOUND` | 404 | 该会议尚未生成纪要 |
| `TERM_NOT_FOUND` | 404 | 术语不存在 |
| `TERM_CONFLICT` | 409 | 同知识库内已存在同名术语 |
| `TRANSCRIPT_NOT_FOUND` | 404 | 该会议没有可导出的转写（Wave 22 目标：亦用于无最终转写时的行动项提取） |
| `ACTION_ITEM_NOT_FOUND` | 404 | **Wave 22 目标（未实施）**：行动项不存在或重复 `DELETE` |
| `ACTION_ITEM_CONFLICT` | 409 | **Wave 22 目标（未实施）**：行动项版本冲突、重复 `request_id`、异模式并发、策略冲突或证据/语义冲突（`details.reason` 枚举：`stale_revision \| stale_input \| already_processed \| inflight_conflict \| policy_conflict \| evidence_conflict \| replace_not_eligible`） |
| `SUMMARY_CONFLICT` | 409 | **Wave 22 目标（未实施）**：纪要 `expected_revision` 冲突或异目标模板并发写入（`details.reason` 同上 7 值枚举） |

> **400 vs 422 与 405 规则（Wave 22 / CCR-024 G1-08）**：不支持的导出格式（`format: str = Query(default="md")` 在 service 层校验）沿用 `400 VALIDATION_ERROR`；参数校验失败、非法枚举/ID、越界、空 `PATCH`、非法关联、空白原句绑定、漏传 `confirm_replace`/`confirm_overwrite`、旧客户端无版本覆盖写入、超 `20` 窗上限、超过 `10,000` 行导出上限均返回 `422 VALIDATION_ERROR`；**`400/422` 的 `message` 与 `details` 禁止回显用户输入原值**；保留静态路径错误方法（如 `PATCH`/`DELETE /api/v1/action-items/export`）返回 `405 METHOD_NOT_ALLOWED`（**附 `Allow: GET`**，不进仓储）；未配置/生产选中 Mock 返回 `400 PROVIDER_NOT_CONFIGURED`。

### 3.6 结构化行动项 REST 接口（Wave 22 目标契约 / CCR-024 G1-08，`技术契约已按复审整改待终审 · 尚未实施`）

以下 7 个接口统一挂载于 `/api/v1`，仅监听 `127.0.0.1` 随机端口，全部要求 `X-MC-Token` 鉴权（缺失/错误返 `401 UNAUTHORIZED`）；新增请求体启用严格模式，拒绝额外字段、越权字段及布尔/数值错型。所有写操作仅允许 `status='ended'` 且运行期不活动的会议（否则返 `409 MEETING_ALREADY_ACTIVE`）。行动项 ID 使用独立 `f"act_{uuid.uuid4().hex}"`（32 位 hex，不复用 `service.py:77` 的 12 位 `_make_id`）。

- **路由注册顺序铁律（`NEW-H-01`）**：因 `routes_v1enh.py:44-48` 在路由层通过 `Depends(require_auth_token)` 鉴权，且 `errors.py:153-169` 的 `_handle_http_exception` 当前未透传 `exc.headers`，**严禁仅靠自定义 Starlette Path Converter 替代 405 处理**。静态 `/api/v1/action-items/export` **必须先于**动态 `/api/v1/action-items/{item_id}` 注册，并显式挂载带 `require_auth_token` 鉴权的非 `GET` 处理器（`methods=["POST", "PUT", "PATCH", "DELETE"]`，不拦截 CORS `OPTIONS`），在任何 payload/query 下均于鉴权后直返 `405 METHOD_NOT_ALLOWED` 且显式附 **`headers={"Allow": "GET"}`**，不得进入仓储；若任意路径抛出 `StarletteHTTPException`，`_handle_http_exception` 须在 `exc.headers` 非空时透传。`{item_id}` 上可选的 Path Converter（`^act_[0-9a-f]{32}$`）仅作二次格式约束，不可替代上述显式 405 处理器。

#### 3.6.1 `GET /api/v1/meetings/{meeting_id}/action-items`
- 鉴权：`X-MC-Token`；请求体/参数：无（路径参数 `meeting_id`）。
- 响应 `200`（按 `created_at ASC, id ASC` 排序）：
```json
{
  "meeting_id": "mtg_xxx",
  "action_revision": 3,
  "items": [
    {
      "id": "act_0123456789abcdef0123456789abcdef",
      "meeting_id": "mtg_xxx",
      "title": "提交评审清单",
      "owner_speaker_id": "spk_abc",
      "owner_name": "张三",
      "due_text": "周五前",
      "priority": "medium",
      "status": "open",
      "source_utterance_id": "utt_007",
      "source_start_ms": 12450,
      "evidence_quote": "张三周五前提交评审清单",
      "evidence_status": "verified",
      "origin": "ai",
      "edited_by_user": false,
      "model": "qwen-plus",
      "provider": "dashscope",
      "is_mock": false,
      "created_at": "2026-12-25T04:10:00Z",
      "updated_at": "2026-12-25T04:10:00Z",
      "action_revision": 3
    }
  ]
}
```
- 错误码：`401`、`404 MEETING_NOT_FOUND`。说明：只读 `action_items`，不解析纪要；严禁返回 `identity_key`、请求摘要或删除标记。

#### 3.6.2 `POST /api/v1/meetings/{meeting_id}/action-items/extract`
- 鉴权：`X-MC-Token`。
- 请求体：`request_id`（必填，UUID 字符串）、`expected_revision`（必填，整数 `>= 0`）、`replace_mode`（可选，`keep_edited | replace_all`，默认 `keep_edited`）、`confirm_replace`（仅 `replace_all` 时必填且须为 `true`）。
- 响应 `200`（`outcome`: `updated | unchanged | empty`；`extracted_count + kept_count == len(items)`；顶层 `is_mock` 仅指本次提取，每行保留自身来源）：
```json
{
  "meeting_id": "mtg_xxx",
  "action_revision": 4,
  "outcome": "updated",
  "extracted_count": 1,
  "kept_count": 2,
  "is_mock": false,
  "items": []
}
```
- 错误码：`400 PROVIDER_NOT_CONFIGURED`、`401`、`404 MEETING_NOT_FOUND / TRANSCRIPT_NOT_FOUND`、`409 MEETING_ALREADY_ACTIVE / ACTION_ITEM_CONFLICT`、`422 VALIDATION_ERROR`、`500 INTERNAL_ERROR`、`502 PROVIDER_* / NETWORK_*`、`504 PROVIDER_TIMEOUT`。
- 幂等与并发：按 `(meeting_id, request_id)` + `request_digest` 实现幂等与单会议 `single-flight`；合法空结果不清空旧项；不回显上游敏感原文。

#### 3.6.3 `POST /api/v1/meetings/{meeting_id}/action-items`
- 鉴权：`X-MC-Token`。
- 请求体：`request_id`（必填，UUID）、`expected_revision`（必填，整数 `>= 0`）、`title`（必填，去空白 `1–240` 字符）；可选 `owner_name`（`0–120` 字符）、`owner_speaker_id`（可空，须为本会发过言的说话人）、`due_text`（`0–120` 字符）、`priority`（`high | medium | low`，默认 `medium`）、`source_utterance_id`（可空，须同会）。
- 响应 `201`：返回新建 `ActionItem`（固定 `origin="manual"`、`edited_by_user=true`、`is_mock=false`、`provider="manual"`、`model=""`、`status="open"`，含提交后的 `action_revision`）。携带 `source_utterance_id` 时，服务端派生 `evidence_quote` 取本句原文纯连续前缀（**≤ 400 字符、不拼 `...`**），空白原句拒收返 `422 VALIDATION_ERROR`，有效绑定后初始 `evidence_status='verified'`（仅代表原文已定位）。
- 错误码：`401`、`404 MEETING_NOT_FOUND`、`409 MEETING_ALREADY_ACTIVE / ACTION_ITEM_CONFLICT`、`422 VALIDATION_ERROR`（含跨会引用、姓名与 ID 冲突、空白原句绑定）。
- 幂等：重发同 `request_id` 即使原行已删除也不重建，返 `409 ACTION_ITEM_CONFLICT`。

#### 3.6.4 `GET /api/v1/action-items`
- 鉴权：`X-MC-Token`。
- 公共筛选与分页 Query：`meeting_id?`（不存在 `meeting_id` 返回 `200` 空列表）、`status`（`open | done | cancelled | all`，默认 `open`）、`owner?`（姓名快照精确匹配，去空白 `<= 120` 字符）、`q?`（标题/期限/会议名字面包含，绑定参数并转义 `%`/`_`/`\\`，去空白 `<= 240` 字符）、`limit`（整数 `1–200`，默认 `50`）、`offset`（整数 `>= 0`，默认 `0`）。
- 响应 `200`（按 `updated_at DESC, id ASC` 排序，`total` 为分页前总数，每项为 `ActionItemWithMeeting`，在 `ActionItem` 上增 `meeting_title`、`started_at`、`source_mode`）：
```json
{
  "items": [
    {
      "id": "act_0123456789abcdef0123456789abcdef",
      "meeting_id": "mtg_xxx",
      "meeting_title": "会员积分V3评审",
      "started_at": "2026-12-25T03:00:00Z",
      "source_mode": "live",
      "title": "提交评审清单",
      "owner_speaker_id": "spk_abc",
      "owner_name": "张三",
      "due_text": "周五前",
      "priority": "medium",
      "status": "open",
      "source_utterance_id": "utt_007",
      "source_start_ms": 12450,
      "evidence_quote": "张三周五前提交评审清单",
      "evidence_status": "verified",
      "origin": "ai",
      "edited_by_user": false,
      "model": "qwen-plus",
      "provider": "dashscope",
      "is_mock": false,
      "created_at": "2026-12-25T04:10:00Z",
      "updated_at": "2026-12-25T04:10:00Z",
      "action_revision": 3
    }
  ],
  "total": 1
}
```
- 错误码：`401`、`422 VALIDATION_ERROR`（访问日志剥离完整查询串）。

#### 3.6.5 `GET /api/v1/action-items/export`
- 鉴权：`X-MC-Token`。
- Query：同 §3.6.4 公共筛选（**不接受 `limit`/`offset` 分页参数**；不存在 `meeting_id` 返回 `200` 空表头），加 `format`（声明为 `str = Query(default="md")`，支持 `md | csv`，由 service 层校验并禁回显原值）。
- 响应 `200`：导出全部匹配记录（上限 `10,000` 行，禁止静默截断）；`md` 为 `text/markdown; charset=utf-8`，`csv` 为 `text/csv; charset=utf-8`（含 UTF-8 BOM 与 CRLF）；`Content-Disposition: attachment; filename="action-items.csv"; filename*=UTF-8''%E5%BE%85%E5%8A%9E.csv`（`.md` 同理）；字段白名单、转义与公式注入防护见 §1.7.4。
- 错误码：`400 VALIDATION_ERROR`（不支持的 `format`，禁回显原值）、`401`、`405 METHOD_NOT_ALLOWED`（非 GET 方法，附 `Allow: GET`）、`422 VALIDATION_ERROR`（非法筛选/传入分页参数/匹配超过 `10,000` 行，禁回显原值）。

#### 3.6.6 `PATCH /api/v1/action-items/{item_id}`
- 鉴权：`X-MC-Token`；路径 `item_id` 须匹配 `^act_[0-9a-f]{32}$`。
- 请求体：必填 `expected_revision`（整数 `>= 0`），以及至少一个可编辑字段：`title`、`owner_name`、`owner_speaker_id`（可 `null` 清除）、`due_text`、`priority`、`status`。未传保持不变；清空 `owner_speaker_id` 时按提交姓名或空串更新；绑定 ID 时姓名取本会记录，冲突返 `422`。禁止修改 `id`/`meeting_id`/`origin`/`provider`/`model`/`is_mock`/`evidence_*`/`edited_by_user`。
- 响应 `200`：返回更新后的 `ActionItem`（含最新 `action_revision`；实质修改后 `edited_by_user=true` 且不自动复位，保留原 `origin`/`provider`/`model`/`is_mock`；实质修改 `title`/`owner_name`/`owner_speaker_id`/`due_text` 时**不调 LLM**，确定性将 `evidence_status` 降为 `unverified` 并保留仍有效的 `source_utterance_id` 供回看跳转；无实质变化跳过 `UPDATE` 不递增版本）。
- 错误码：`401`、`404 ACTION_ITEM_NOT_FOUND`、`405 METHOD_NOT_ALLOWED`（保留字 `export`）、`409 MEETING_ALREADY_ACTIVE / ACTION_ITEM_CONFLICT`、`422 VALIDATION_ERROR`。

#### 3.6.7 `DELETE /api/v1/action-items/{item_id}`
- 鉴权：`X-MC-Token`；路径 `item_id` 须匹配 `^act_[0-9a-f]{32}$`。
- Query：仅必填 `expected_revision`（整数 `>= 0`）。
- 响应 `200`：
```json
{
  "deleted": true,
  "id": "act_0123456789abcdef0123456789abcdef",
  "action_revision": 5
}
```
- 错误码：`401`、`404 ACTION_ITEM_NOT_FOUND`（含重复 DELETE）、`405 METHOD_NOT_ALLOWED`（保留字 `export`）、`409 MEETING_ALREADY_ACTIVE / ACTION_ITEM_CONFLICT`、`422 VALIDATION_ERROR`。
- 副作用：物理删除该行，若存在 `identity_key` 同事务写入 `action_item_suppressions` 以阻止普通重提取复活。

---

## 4. 修订记录

| 日期 | 修订 | 依据 |
|---|---|---|
| 2026-12-11 | 状态 `Draft` → `Approved`；§1.3 热词规则由「仅术语表」更新为 Wave 12 三级聚合并指向 Contract 03 §2.7；新增 §1.6 会议沉淀回知识库（复用 Contract 02 上传接口） | [CCR-007](../../planning/ccr/CCR-007-docs-alignment-with-current-implementation.md)（人工 CTO 2026-12-11 批准） |
| 2026-12-11 | §1.4 与 §3.4 的单价表更新日期 `2026-12-06` → `2026-12-11`，并指向 [CCR-008](../../planning/ccr/CCR-008-usage-pricing-table-refresh.md) 的现行条目与官方来源 | [CCR-008](../../planning/ccr/CCR-008-usage-pricing-table-refresh.md)（人工 CTO 2026-12-11 批准） |
| 2026-12-12 | §3.1 纪要导出新增 `format` 参数（`md` / `docx` / `html`）；§3.2 新增转写导出接口；§3.5 新增 `TRANSCRIPT_NOT_FOUND` | [20 号增量裁决](../01-prd/20-Wave16-转写与纪要多格式导出增量裁决-v1.0.md) / [CCR-010](../../planning/ccr/CCR-010-transcript-and-summary-export.md)（人工 CTO 2026-12-12 批准） |
| 2026-12-23 | §1.6 纪要沉淀改为支持选择目标已启用知识库，默认 `conflict_policy=ask`，同名 `409 DOC_CONFLICT` 时弹窗询问覆盖 / 另存新版本 / 取消，禁止静默覆盖 | [CCR-021](../../planning/ccr/CCR-021-summary-deposit-collision-policy.md) / `M21-FE-005 B` |
| 2026-12-25 | 增补并按独立复审整改 Wave 22 目标契约（`技术契约已按复审整改待终审 · 尚未实施 · 未授权开工`）：§1.1 四套内置模板、`extra="forbid"` 与 `POST /summary` 同事务用量；§1.2/§1.4/§1.5/§1.6 删会/用量/解耦/隔离；§1.7 禁 `RemoteProtocolError` 重放、20 窗上限、`task_span` 唯一命中与不拼 `...`、进程租约与 DB 互斥、`Cc`/`Cf` 公式防护、MD 转义、三出口全状态码脱敏、删 `HistoryPage.tsx:926-941`；§2 区分 v7 与目标 v8（7 索引）；§3.1/§3.5 7 值 `details.reason` 与禁回显原值；§3.6 7 接口（`act_<32-hex>`、`/export` 非 GET `405` + `Allow: GET`、不存在会议 `200` 空、手工原句纯前缀） | [CCR-024](../../planning/ccr/CCR-024-structured-action-items-and-summary-templates-draft.md) / [23 号裁决](../01-prd/23-Wave22-结构化行动项与内置纪要模板增量裁决-v1.0.md)（人工 CTO 2026-12-25 批复） |
| 2026-12-26 | §1.1 纪要来源与 §1.4 计量例外 | [CCR-026](../../planning/ccr/CCR-026-wave23-agent-trust-draft.md) 第一批 |

## J4 隔离候选（CCR-029）

删会同步删除直接依赖版本和后继，保留前史不恢复生效。 详见[接口及存储规范](../04-api/06-Confirmed-Decision-Memory-Contract-v0.1.md)。
