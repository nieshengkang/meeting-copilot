# CCR-025｜MCP 只读行动项查询 —— 技术契约已按复审整改待终审（2026-12-25）

**状态 技术契约已按复审整改待终审（2026-12-25，承接 GOV-001 交接完成独立复审整改） · 涉及产品裁决 YES（OD-045 CLOSED / M-1～M-4 全部选 A） · 尚未实施 · 未授权开工**

> 文件名追踪说明：按仓库既有惯例（同 `CCR-013` / `CCR-014`），保留 `-draft.md` 历史文件名，以维持已封板 [24 号裁决](../../docs/01-prd/24-Wave22-MCP只读行动项查询增量裁决-v1.0.md) 及历史复审快照中的全部链接有效。

- 主控 AI 提出。关联 [Wave 22](../WAVE_22_PLAN.md) 的 M22-GOV-002、M22-BE-004、M22-QA-002 和 S10-B。核心回归 S10-A 不依赖扩展交付。
- [23 号裁决 D-4 B](../../docs/01-prd/23-Wave22-结构化行动项与内置纪要模板增量裁决-v1.0.md) 确认另案审议。[24 号裁决](../../docs/01-prd/24-Wave22-MCP只读行动项查询增量裁决-v1.0.md) 已批准 **M-1～M-4 全部选 A**，详见 §6；2026-12-25 人工 CTO 并在 M22-GOV-001 完成共享契约交接后批复 **G2-01～G2-05** 及 **G2-DOC** 整改（冻结 `MCP_ACTION_ITEMS_BUILD_ENABLED: bool = False` 代码常量、禁环境变量覆盖、`allow_abbrev=False`、单只读快照、共享 4,000 字符紧凑序列化器、非对象 `params` 容错、异常零回显截断与 URI 安全编码），详见 §7。**未授权代码实施、合并、生产启用或发布。**
- 现行八工具依据为 [22 号裁决](../../docs/01-prd/22-Wave20-本地只读MCP-Server增量裁决-v1.0.md)、[CCR-013 §3](CCR-013-local-mcp-server-draft.md)、[Contract 01 §3.8](../../docs/04-api/01-Local-Core-Contract-v0.1.md) 和 [CCR-023](CCR-023-manual-explain-default-and-mcp-panel.md)。数据源依赖 [CCR-024 §2–4](CCR-024-structured-action-items-and-summary-templates-draft.md)，本提案不授权修改其 DDL 或 REST。

## 1. 问题和现状

用户想查当前待办，纪要中的行动段可能早已过时。旧八工具均没有读取结构化行动项的权限。不得给 `get_summary` 补字段、把看板拼回正文或从 Markdown 推断任务。

| 仓库核对点 | 后续约束 |
|---|---|
| `backend/app/mcp/server.py:42–136,159–201,245–277`，`mcp/tools.py:36–62,489–507`，`mcp/__init__.py`（后两者相对 `backend/app/`） | 静态定义、公开名称、发现、调用、处理器各有入口。保留默认八工具常量，按实例构造唯一有效列表，禁止修改全局对象或仅隐藏发现结果。 |
| `backend/entry_packaged.py:30–35`、`scripts/acceptance/meeting-copilot-mcp.cmd` | 冻结入口剥离 `--mcp`，启动器转发实参。验证源码和安装包两条路径。默认启动参数保持不变。 |
| `frontend/electron/mcpProbe.ts:459–496,698–756`、`frontend/src/components/settings/McpSettingsPanel.tsx:937–955` | 自检单独启动并展示真实握手结果，沿用八工具。不新增桌面开关、IPC 或常驻进程。已配置扩展的外部进程单独验收。 |

## 2. 准入和数据权限（G2-01、G2-02）

1. **三重准入、唯一构建门控常量与显式参数（`REV-B-03`、`F-1`）**。M-1 A 规定默认八工具，须为可信客户端显式选择。仅在**① 代码级门控常量启用 + ② 有效 Schema v8 + ③ 显式完整参数 `--enable-action-items`** 三者同时满足时，该独立进程才可启用第九工具。在 `backend/app/mcp/tools.py` 冻结唯一代码级门控常量 **`MCP_ACTION_ITEMS_BUILD_ENABLED: bool = False`**（默认关闭、**严禁提供任何环境变量覆盖**；单测经构造参数注入验证；未来正式生产启用须人工 CTO 单独批准修改该常量；跨进程/安装包 9 工具验收须另行授权在隔离分支构建 `True` 测试/发布包，严禁把 `True` 直接合入 `develop`）。`build_parser()` 强制设置 **`allow_abbrev=False`**，只识别完整启动参数，拒绝参数缩写或从工具请求注入选项。未识别该参数的旧版本可拒绝启动，恢复旧配置后仍为八工具。默认进程不读新业务表，也不因桌面开关、另一个客户端或库升级自动获得权限。**不新增桌面开关、常驻 MCP 进程、REST、WS、Schema 或第三方依赖。** 参数是选择机制，不能提供客户端身份认证，不能抵御有本机文件权限的恶意宿主。
2. 沿用外部客户端拉起、UTF-8 stdio 和 `--db` 或 `MC_DATA_DIR/meeting_copilot.db`。不监听端口、不需 REST Token。**安全 URI 编码（`REV-M-02`）**：`open_readonly` 对数据库路径中的 `?`、`#`、`%` 做安全 URI 百分号编码后再拼接 `file:<encoded>?mode=ro`。每次新建只读连接，校验 `mode=ro` 与 `PRAGMA query_only=ON`。不初始化、不迁移、不写缓存、不加载设置或密钥。库文件缺失时允许启动失败，不创建库。无法确保只读则拒绝访问。
3. 显式选择时启动检查 v8，读取 `schema_migrations` 最大版本和必要表结构元数据。要求版本恰为 8，`meetings`、`action_items` 为真实表，所用列、类型和关联符合获批结构。按 CCR-024 §2.1 检查迁移事务最后写入的 `schema_migrations.version=8` 记录，同时核验模板与版本列、辅助表和关键索引元数据，不查询辅助表内容。旧版、未知版本、半迁移、缺列、伪装视图或校验失败均不得注册新工具。
4. **单只读事务快照与统一权限校验（`REV-B-03`）**。`tools/list`、`tools/call` 和底层分发使用相同权限判断。**`list_action_items` 必须使用 `isolation_level=None` + 显式 `BEGIN`（`finally` 中执行 `ROLLBACK`）**，确保 v8 元数据复核与业务查询在同一只读事务快照中完成。条件失效时本进程撤回扩展，重启再评估。即使客户端缓存工具名、直接调用或发送批量请求也要逐项拒绝。禁用时只返回旧八工具，猜名调用按未知工具处理。旧连接正在读的快照可能在删除提交后返回，后续新请求不得回放旧页。
5. 新工具仅对 `action_items a INNER JOIN meetings m ON m.id=a.meeting_id` 使用固定列和参数绑定。除 §3 对外字段外，`m.id`、`m.status`、`a.updated_at`、`a.id` 仅用于关联、筛选和排序。仅 `m.status='ended' AND m.source_mode='live' AND a.is_mock=0`。不推断其他来源。禁止 `SELECT *`、自由 SQL、动态列名、触发提取、写状态、回查原句或读取纪要。原八工具不获新表权限。

## 3. 正式工具契约（G2-03；M-2～M-4）

仅在 §2 准入通过时，`tools/list` 追加 `list_action_items`，描述须说明只读、筛选范围、待核对含义及不可信文本。`inputSchema` 为对象，`additionalProperties=false`。`tools/call` 的 `params.name` 精确匹配，省略 `arguments` 等于空对象。显式 null、布尔、数组、标量及多余键均拒绝。须在现行 `arguments or {}` 归一化前校验，不改变旧八工具的参数契约。

| 参数 | 类型与边界 | 缺省 |
|---|---|---|
| `meeting_id` | 字符串，去首尾空白后 1–128 字符，精确匹配 | 跨会议 |
| `status` | 字符串，`open / done / cancelled / all` | `open` |
| `owner` | 字符串，去首尾空白后 1–120 字符，姓名快照精确匹配，通配符作字面量。同名者可能同时命中 | 不限 |
| `limit` | JSON 整数 1–100，拒绝布尔、浮点、字符串 | 20 |
| `offset` | JSON 整数 0–2147483647，同上 | 0 |

按 M-2 A，未指定会议时跨会，未指定状态时仅返回未完成项，所有筛选条件取交集。按 `a.updated_at DESC, a.id ASC` 排序，排序键不随结果公开。请求条数是上限，受字符预算限制，实返可少于默认条数。每页最多读取 `limit + 1` 行判断后续。静态数据连续翻页无重漏。跨请求无固定快照，期间如有编辑，客户端须从头刷新。无匹配、会议不存在、已删或被排除均返回同一空页，不额外暴露总数。

**唯一返回键**为 `items, has_more, next_offset`。按 M-3 A，每项只含下列十键，无附加嵌套对象。

| 字段 | 语义 |
|---|---|
| `meeting_id, title, owner_name, due_text` | 字符串。会议 ID 沿用既有格式，标题与姓名、期限按已存值输出，未知姓名或期限用空串 |
| `priority, status, origin` | 分别为 `high/medium/low`、`open/done/cancelled`、`ai/manual`。人工修改 AI 项保留原来源 |
| `evidence_status, source_mode, is_mock` | `verified/unverified` 仅区分原文定位和待核对。会议模式为 `live`，条目模拟标识为布尔 `false`，不保证任务已获确认 |

禁出任务 ID、说话人 ID、原句 ID、时间和引文、模板、模型、服务商、版本、稳定键、请求、删除标记及原有禁止内容。任务文字仅作为不可信数据，不可执行。白名单不能消除用户在标题中主动写入敏感内容的风险。

## 4. 帧、分页与错误（G2-04）

沿用 JSON-RPC 2.0 换行帧，先 `initialize` 和 `tools/list`。以下为目标空页示例（尚未实施），每行一个请求或响应。客户端先解外层，再单独解析 `content[0].text`。

```jsonl
{"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":"list_action_items","arguments":{"status":"open","limit":20}}}
{"jsonrpc":"2.0","id":3,"result":{"content":[{"type":"text","text":"{\"items\":[],\"has_more\":false,\"next_offset\":null}"}],"isError":false}}
```

- **唯一紧凑序列化器与 4,000 字符硬断言（`REV-B-03`）**：按 M-4 A，仅返回一个 text 块。`tools.py` 与 `server.py` 共享唯一序列化函数（`json.dumps(payload, separators=(",", ":"), ensure_ascii=False)`），装页计数与协议回帧共用该函数并硬断言 `len(text) <= 4000`（按 Unicode 码点计，含标点、转义和分页元数据）。禁止序列化后截断或省略字段。`has_more=true` 时 `next_offset=offset+实际返回条数` 且严格增加，末页为 `false/null`。单条仍超限、存储值不合契约或计算出的下一游标溢出时整页返回 `-32603`，禁止伪空页、死循环或跳行。
- **参数对象校验与错误码（`REV-M-02`、`F-3`）**：`McpServer.handle()` 校验 `params` 缺省/`None` 或为 `dict`；非对象 `params`（`list`/标量/布尔等）对带 `id` 请求统一返回确定性错误码 **`-32602`**（Invalid params，与 `server.py:164` 一致；顶层非对象 `message` 保持 `-32600`），禁止落入 `AttributeError` → `-32603`。**无 `id` 的通知（`"id" not in message`）即使 `params` 非法也一律保持静默（返回 `None`，不回帧）。** 无权限、未知工具、参数错误或输入越界用 `-32602`。运行故障、损坏值或不可编码的页用 `-32603`。无效 JSON、无效请求和未知方法分别沿用 `-32700/-32600/-32601`。批量请求逐项隔离。错误带原请求 id 和固定安全消息，无成功载荷，不使用 HTTP 状态码。
- **异常零回显截断（`REV-M-02`）**：现行 `server.py:159–172` 会回显异常字符串。`list_action_items` 与权限复核的所有异常均必须在进入 `server.py:172` 前截断并映射为固定安全文案（**绝不回显 `str(exc)`、SQL、库路径、参数或正文**）。stdout 仅协议帧，stderr、异常、诊断及验收证据不得收录敏感内容。原八工具的请求与结果结构不变。

## 5. 影响、验收和回退（G2-05）

- 仅涉及 `backend/app/mcp/{__init__,server,tools}.py` 及后端测试。无新 REST、WS、Schema、依赖、网络、异步任务、费用或前端改动。客户端自行传给云端可能另行计费。安装器和 MCP 自检沿用现状。如启动器需修改，单独申请范围。
- M22-GOV-002 已承接 M22-GOV-001 共享契约交接并完成 G2-DOC 保护基线同步（进入 `REVIEW`）。M22-BE-004 必须等待 M22-GOV-002 与 M22-BE-002 交付，取得 v8 和八工具夹具并单独获准开工。M22-QA-002 依赖 M22-BE-004 和 M22-QA-001，须重跑 S10-A 并按两层独立验 S10-B（**Tier 1 默认 `False` 构建**：`e2e/` 验证真实子进程与启动器传入 `--enable-action-items` 仍 fail-closed 仅 8 工具、CLI 拒缩写，并经 Python 进程内构造参数注入验 `S10-B #1–#4`；**Tier 2 隔离 `True` 构建**：仅在人工 CTO 单独授权隔离分支改常量为 `True` 的测试/发布构建后执行 `S10-B #5` 真实子进程、冻结 `.exe`、安装版 `meeting-copilot-mcp.cmd` 与外部客户端 9 工具握手及撤参重启回退 8 工具，严禁将 `True` 直接合入 `develop`；未获 Tier 2 授权前该项诚实记为 `NOT_EXECUTED`）。**两组均为 `NOT_EXECUTED`。**
- 关闭时移除显式参数，停止有关外部进程并重启、刷新客户端列表，验证八工具和缓存调用拒绝。不能撤回客户端已有副本。回退扩展不改数据，先停扩展再降级 v8 业务。保留 CCR-024 §5 的一致副本和旧写保护。

## 6. 人工 CTO 裁决记录

**2026-12-25 · 人工 CTO · [OD-045](../OPEN_DECISIONS.md) CLOSED · M-1～M-4 全部选 A · 暂不授权开工。** 依据 [24 号裁决](../../docs/01-prd/24-Wave22-MCP只读行动项查询增量裁决-v1.0.md) §2。B 方案均未采纳，不作为运行时选项。

| 编号 | 选择 | 已确定的产品规则 | 未采纳的 B 方案 | 复验 |
|---|---|---|---|---|
| M-1 | A | 默认八工具，仅显式选择的独立进程在满足准入条件时增加只读查询。启动参数不验证身份 | 暂不提供新工具 | S10-A、S10-B 第 1、5 项 |
| M-2 | A | 可按会议查或省略会议跨会查。仅已结束的 live 会议非模拟项，默认查未完成（`open`），可按状态及负责人筛选 | 强制每次指定一场会议 | S10-B 第 2 项 |
| M-3 | A | 仅返回 §3 十字段，保留负责人快照、截止原文及姓名筛选 | 去除负责人和期限，禁用姓名筛选 | S10-B 第 2～4 项 |
| M-4 | A | 默认 20 条，最多请求 100 条，每页内层 JSON ≤ 4,000 字符。整条缩页，按实返数推进 | 默认 10 条、最多 20 条 | S10-B 第 3、4 项 |

**技术契约已按复审整改待终审（待下一轮独立对抗式复审后报 CTO 终审，详见 §7）；开工、合并、启用和发布均未获授权。** 依据 GOV-001 → GOV-002 串行交接及 G2-DOC 授权，已同步 [Contract 01 §3.8.1、§5](../../docs/04-api/01-Local-Core-Contract-v0.1.md)、[配置指南 §7](../../docs/09-deployment/02-本地只读MCP-Server配置指南-v1.0.md)、[测试矩阵 §9](../../docs/07-testing/README.md#9-wave-22-验收标准基线ccr-024--ccr-025全部-not_executed) 与 [工程规范 §5、§7](../../docs/08-engineering/README.md)。现行实现仍为 `v1.13.3 / Schema v7 / 八工具`。

## 7. 技术契约批准与复审整改记录（2026-12-25，G2-01～G2-05 & G2-DOC）

**当前状态：`技术契约已按复审整改待终审`（承接 GOV-001 交接并按人工 CTO 批复完成独立复审整改；未授权业务开发、合并、生产启用或发布）。**

| 审批项 | 批准与复审整改内容 | 落文位置 |
|---|---|---|
| G2-01 | 第 9 工具 `list_action_items`、`MCP_ACTION_ITEMS_BUILD_ENABLED: bool = False`（禁环境变量覆盖，单测构造注入，生产启用须 CTO 单独批准改常量）、`build_parser(allow_abbrev=False)`、`--enable-action-items` 三重准入、实例级隔离与统一权限检查（`REV-B-03`） | 本文 §1–2、[Contract 01 §3.8.1](../../docs/04-api/01-Local-Core-Contract-v0.1.md) |
| G2-02 | `open_readonly` 路径 `?/#/%` 安全 URI 百分号编码、`mode=ro` + `PRAGMA query_only=ON`、`isolation_level=None` + `BEGIN`/`ROLLBACK` 单只读快照事务（复核与查询同快照）、零端口/零网络/零密钥/不建库不升级、已结束 `live` 非模拟行范围（`REV-B-03`、`REV-M-02`） | 本文 §2、[Contract 01 §3.8.1](../../docs/04-api/01-Local-Core-Contract-v0.1.md) |
| G2-03 | 跨会议筛选（默认 `status=open`、负责人姓名精确匹配）与严格 10 字段返回白名单 | 本文 §3、[Contract 01 §3.8.1](../../docs/04-api/01-Local-Core-Contract-v0.1.md) |
| G2-04 | 唯一紧凑序列化器（`separators=(",",":")`、`ensure_ascii=False`）装页与回帧共用并硬断言 `len(text) <= 4000`、`McpServer.handle()` 校验 `params` 缺省/`None` 或为 `dict`（非对象对带 `id` 请求返 `-32602`、无 `id` 通知静默 `None`）、进入 `server.py:172` 前零回显截断映射固定安全文案（`REV-B-03`、`REV-M-02`、`F-3`） | 本文 §4、[Contract 01 §3.8.1](../../docs/04-api/01-Local-Core-Contract-v0.1.md) |
| G2-05 | S10-A 必重跑 + S10-B 两层独立验收（Tier 1 默认 `False` 构建 / Tier 2 隔离 `True` 构建）、外部信任边界告知、移除参数重启回退（`F-1`） | 本文 §5、[配置指南 §7](../../docs/09-deployment/02-本地只读MCP-Server配置指南-v1.0.md)、[测试矩阵 §9](../../docs/07-testing/README.md#9-wave-22-验收标准基线ccr-024--ccr-025全部-not_executed) |
| G2-DOC | 限定保护基线同步与 3 张 MCP 扩展 Issue 卡建卡（`REV-B-01`）：`Contract 01 §3.8.1/§5`、`02-本地只读MCP-Server配置指南-v1.0.md §7`、`07-testing/README.md §9`（S10-B）、`08-engineering/README.md §5/§7` 及 `planning/issues/wave-22/M22-{GOV-002,BE-004,QA-002}.md` | 见 [GOV_001_002_REWORK_SUMMARY.md](../progress/2026-12-25/wave-22/GOV_001_002_REWORK_SUMMARY.md) |

**六种状态边界**：文档完成（复审整改待终审） / 技术契约批准（待下一轮独立对抗式复审后报 CTO 终审） / 代码实施（未开工） / 测试通过（全部 `NOT_EXECUTED`） / 生产启用（未授权，常量默认 `False`） / 正式发布（未授权）。
