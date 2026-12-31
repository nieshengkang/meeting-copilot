# AGENTS.md — Meeting Copilot（会议需求评审助手；规则基线 SSOT v1.0，现行产品版本以 `WORK_STATE.md` 为准）

所有 AI Agent / Worker 开始任何任务前必须先读取本文件。

## 1. 资料权威优先级

```text
SSOT（docs/00-ssot/01-SSOT-Meeting-Copilot-v1.0.md）
  > PRD 与已批准的人工裁决补充（docs/01-prd/）
    > 技术基线（docs/02-architecture/01-技术基线-v1.0.md）
      > 数据库 Schema（docs/03-database/）
        > API / WebSocket 契约（docs/04-api/）
          > 测试矩阵与验收标准（docs/07-testing/）
            > 工程协作规范（docs/08-engineering/）
```

## 2. 通用红线（严禁违反）

- 不得自行修改已封板的产品规则或扩大 V1 范围；
- 发现规则缺失或冲突时，列为 `BLOCKER` 或提交 `CCR` 等待人工裁决，不得临场猜测；
- 不得擅自扩大当前任务/Issue Scope，不得顺手重构无关模块；
- 不得修改当前任务 `Forbidden Modules` 或未经授权的保护基线文件；
- 不得直接 `push` 到 `main` 或 `develop`；
- 不得在测试未通过时声称完成，不得把 Mock/Replay Provider 通过冒充真实 Windows 声卡或真实云端 Key 联调通过；
- 新增高风险或未完成验收的能力，默认开关必须保持 `fail-closed`（默认关闭）。

## 3. 技术基线与架构红线

- **后端**：Python（目标 `3.11+`，兼容当前开发机 `3.13`）+ FastAPI + asyncio + SQLite + LanceDB + `rank_bm25` + `jieba`；
- **前端**：Electron（Windows x64）+ React + TypeScript + Vite + Zustand + TailwindCSS；
- **本地安全红线**：
  - Python 服务禁止监听 `0.0.0.0`，只允许 `127.0.0.1` 随机端口；
  - 除 `/api/v1/health` 外，所有 REST 与 WS 必须校验 `MC_AUTH_TOKEN`；
  - 密钥使用 Electron 原生 `safeStorage`（Windows DPAPI）加密存储，严禁明文落盘或写入日志；Python 仅内存持有运行期同步的密钥；
- **模块边界约束**（由 `tools/check-architecture.py` 强制校验）：
  - `backend/app/domain/*` 之间禁止直接互相导入内部实现；
  - `backend/app/api/*` 禁止直接操作底层 SQLite 连接；
  - `backend/app/providers/*` 禁止反向依赖 `api/`；
  - `frontend/src/*` 禁止直接导入 `electron` / `fs` / `child_process` 等 Node 原生模块，必须经 `preload` 暴露的 `window.copilotBridge` 访问；
- **检查命令（M1 起已生效）**：
  - 架构门禁：`python tools/check-architecture.py`
  - 后端测试：`pytest backend/tests`
  - 前端检查：`npm --prefix frontend run typecheck && npm --prefix frontend test && npm --prefix frontend run build`

## 4. 产品硬规则（来自 SSOT v1.0）

- **V1 明确不做**：不接腾讯会议官方 API / 机器人入会、不支持 macOS/Linux、不做云端同步/多人协作、不做外语实时翻译、不录像；
- **里程碑顺序**：M1 骨架 → M2 知识库 → M3 实时转写 → M4 人话解释/追问/悬浮窗（MVP）→ M5 纪要/历史/术语表（v1.0）；
- **双路音频**：Loopback = 他人，麦克风 = 我；`16kHz / 16bit / 单声道 PCM`，`40ms` 帧；两路独立 ASR 会话；默认不保存原始音频；
- **反幻觉铁律**：解释的「和以往需求的关系」只能依据知识库检索片段并附可点击出处；无命中必须输出「知识库中未找到相关内容」，严禁编造；
- **背压保护**：解释最多同时 `2` 路流式；积压超 `3` 段合并解释并标注「合并解释」。

## 5. Definition of Done（完成定义）

- Acceptance Criteria 逐条满足；
- 单元、契约/集成测试与架构检查全部通过（给出精确命令与结果，明确标注 Mock vs Real 边界）；
- 无未披露的 Contract / Schema / 开关变更；
- PR 描述完整（范围、影响面、测试证据、回滚方案、遗留风险）；
- 关键验收证据归档至 `planning/progress/<YYYY-MM-DD>/<topic>/`。

## 6. 已批准的增量裁决索引

- [10-立项前置裁决补充-v1.0.md](docs/01-prd/10-立项前置裁决补充-v1.0.md)（2026-11-20）：确认 Full 模式建仓、M1→M4 MVP / M5 纪要顺序、Electron 原生 `safeStorage` 替换 `keytar`、Anti-Fake 模拟验证边界。
- [11-Wave7-增量裁决-v1.0.md](docs/01-prd/11-Wave7-增量裁决-v1.0.md)（2026-11-24）：确认 Wave 7 会议知识库作用域、RAG 流式跟随与版本化产品导览；明确不做无知识库开会拦截、回放强制选库与默认库停用保护。
- [12-Wave8-交互重设计P0增量裁决-v1.0.md](docs/01-prd/12-Wave8-交互重设计P0增量裁决-v1.0.md)（2026-11-24）：确认 Wave 8 P0 交互重设计——废除 360° 悬浮圆盘改为顶栏固定控制组+结束二次确认+后台自动生纪要、跨页录音胶囊与会议页保活、Electron 系统托盘防丢录、悬浮窗防共享隐身与交互闭环、`Alt+Shift+*` 全局快捷键。
- [13-Wave9-生产化真实链路增量裁决-v1.0.md](docs/01-prd/13-Wave9-生产化真实链路增量裁决-v1.0.md)（2026-11-25）：确认生产构建与默认桌面启动启用 `MC_RUNTIME_PROFILE=production` 及真实音频采集、严禁生产环境静默降级到 Mock（Audio/ASR/LLM/Embedding）、严格校验 WASAPI 设备与百炼实时 ASR 模型（`paraformer-realtime-v2` / `fun-asr-realtime`；该模型范围已被 16 号裁决扩展），V1 保持不接腾讯会议官方 API。
- [14-Wave10-跨电脑网络策略增量裁决-v1.0.md](docs/01-prd/14-Wave10-跨电脑网络策略增量裁决-v1.0.md)（2026-11-25）：确认网络配置本机化、导出保留模型 `base_url`/API Key 但不含代理、默认 `auto` 直连优先、LLM/Embedding/DashScope ASR 共用 NetworkPolicy、代理密码仅 `safeStorage` + Python 内存、错误区分 DNS/代理/TLS/超时/鉴权。
- [14-Wave10-远端多人声纹分离与剧本化解释增量裁决-v1.0.md](docs/01-prd/14-Wave10-远端多人声纹分离与剧本化解释增量裁决-v1.0.md)（2026-11-26）：确认百炼字级时间戳、本地 CAM++ 声纹在线聚类与跨会议持久化、45s 内存时间轴、Schema v6、单句改归属/声纹清理 API、90 字说话人切换阈值与多人剧本化解释/纪要 Prompt。
- [15-Wave11-多格式文档导入与大表分块增量裁决-v1.0.md](docs/01-prd/15-Wave11-多格式文档导入与大表分块增量裁决-v1.0.md)（2026-11-29）：确认知识库支持 `.docx/.md/.pdf/.xlsx/.xls/.csv/.txt` 共 7 种格式、旧版 `.doc` 提示另存转换、仅支持电子文字版 PDF（不做 OCR）、Excel 多 Sheet 章节映射与 `10,000` 非空行保护、`> 1,200` 字表格整行切分+表头自动复写、保持 `50 MB` 上限且零 Schema 迁移。
- [16-Wave12-大模型实时ASR替换与动态热词增量裁决-v1.0.md](docs/01-prd/16-Wave12-大模型实时ASR替换与动态热词增量裁决-v1.0.md)（2026-12-03）：确认引入火山引擎豆包大模型流式 ASR（默认双向流式二遍精修）为主力推荐、修复百炼/腾讯热词漏传并开放 `qwen3-asr-flash-realtime`、开会自动聚合术语表与关联知识库标题/章节热词（上限 100 词，禁发正文）、继续由云端逐字时间戳驱动本地 `sherpa-onnx CAM++` 跨会议声纹分离且零 Schema 迁移。
- [17-Wave14-用量洞察服务商费用拆分与按日趋势增量裁决-v1.0.md](docs/01-prd/17-Wave14-用量洞察服务商费用拆分与按日趋势增量裁决-v1.0.md)（2026-12-06）：确认纳入本地服务商/模型费用拆分（`/api/v1/usage/by-provider`）与按日用量趋势（`/api/v1/usage/daily`）、内置服务商参考单价表（仅作用于新记录，附来源与更新日期）、实时会议双路独立 ASR 分路记账、本地时区自然日空日补零、生产默认隔离 Mock、维持删除会议级联清除用量，且零 Schema 迁移（保持 `SCHEMA_VERSION = 6`）。
- [18-Wave15-启动加载与首次进入体验升级增量裁决-v1.0.md](docs/01-prd/18-Wave15-启动加载与首次进入体验升级增量裁决-v1.0.md)（2026-12-06）：确认 Wave 15 三合一范围（启动加载窗重构 + 首次加载沉浸式欢迎页与空态准备清单 + 全应用统一骨架屏与 Loading 体系）、启动窗浅/暗双主题对齐用户偏好、首次安装不再连弹双弹窗（版本升级导览与帮助中心重看保留）、零后端/零 CCR/零 Schema 迁移且严守真实阶段与 `splash.html` 零脚本 CSP、授权窗口壳层 4 文件受控调整；Figma 出图先行，编码需另行批准（已随 `v1.8.0` 发布落地）。
- [19-文档承诺能力暂不实施增量裁决-v1.0.md](docs/01-prd/19-文档承诺能力暂不实施增量裁决-v1.0.md)（2026-12-11）：确认 9 项「文档已写明、代码未实现」的能力 V1 暂不实施——PRD §9 日志按天滚动与诊断包导出、§10 五项数据指标、§5.6 Rerank 与文件夹导入、§5.12 自定义 System Prompt 与「是否保留音频 / 一键清空业务数据」、§5.5 输出区块按块裁剪与余额不足全局横幅；SSOT §4.5「导出诊断包必须脱敏」约束保留；重新进入范围须新裁决。
- [20-Wave16-转写与纪要多格式导出增量裁决-v1.0.md](docs/01-prd/20-Wave16-转写与纪要多格式导出增量裁决-v1.0.md)（2026-12-12）：确认转写导出 `SRT/VTT/TXT/MD`、纪要导出 `DOCX/HTML`（PDF 由客户端本地打印）纳入 V1，解释与追问记录不导出；全部本机生成、不外发、零新增依赖、零 Schema 迁移（保持 `SCHEMA_VERSION = 6`）；19 号裁决其余暂缓项不变。
- [21-Wave19-超长表头分块增量裁决-v1.0.md](docs/01-prd/21-Wave19-超长表头分块增量裁决-v1.0.md)（2026-12-15）：确认「表头 + 分隔行 > `3,000` 字符」时首个数据子块携带完整表头、其余子块复写列名摘要表头（预算 `1,500` 字符、被截断列名至少保留约 12 字符），不产生纯表头分块；仅表头表整表封顶；列数使整行切分必然超限（默认 > 99 列）时先按列分组（每组 ≤ 99 列、每组重复首列作为行标识、列数不一致的行按空单元格补齐）；无法分组但分隔行超长时归一化为最短 `| --- |`；极端内部参数下最后兜底按字符硬裁；保证每个分块 ≤ `MAX_SINGLE_TABLE_ROW_CHARS` 且数据行不丢；表头未超限且整行切分不超限时行为不变；零 Schema、零 API / WS 字段、零依赖变更，19 号裁决暂缓项不变。
- [22-Wave20-本地只读MCP-Server增量裁决-v1.0.md](docs/01-prd/22-Wave20-本地只读MCP-Server增量裁决-v1.0.md)（2026-12-19）：确认「本地只读 MCP Server」纳入 V1.x——stdio 独立进程 `python -m app.mcp_server`（不随桌面端启动、不监听端口、不需要 `MC_AUTH_TOKEN`），`mode=ro` 只读打开 `MC_DATA_DIR/meeting_copilot.db`（`PRAGMA query_only=ON`），8 个只读工具（`list_meetings` / `get_meeting` / `get_transcript` / `get_summary` / `search_meetings` / `search_kb` / `list_terms` / `get_usage`），`search_kb` 仅本地 BM25（`is_mock: true`）；禁止暴露 `explanations` / `meeting_qas` / `utterance_voiceprints` / `app_settings` 原文 / 密钥 / 原始音频路径；返回上限 `get_transcript` 200 句/页、单条 content ≤ 4,000 字符；安装包附 `meeting-copilot-mcp.cmd`；零新增依赖、零 Schema、零 REST / WS 变更。
- [23-Wave22-结构化行动项与内置纪要模板增量裁决-v1.0.md](docs/01-prd/23-Wave22-结构化行动项与内置纪要模板增量裁决-v1.0.md)（2026-12-25）登记 CCR-024 十项产品取舍，D-4 选 B，其余选 A。规划会后独立待办、主动提取、四套内置模板、本机待办导出与版本保护。D-4 的 MCP 只读查询另案见 24 号。未授权开工。
- [24-Wave22-MCP只读行动项查询增量裁决-v1.0.md](docs/01-prd/24-Wave22-MCP只读行动项查询增量裁决-v1.0.md)（2026-12-25）登记 OD-045 CLOSED，人工 CTO 确认 M-1～M-4 全部选 A。MCP 默认八工具，获准版本使用有效 v8 且可信客户端显式选择时，允许该进程增加只读 `list_action_items`。仅查已结束的 live 会议非模拟项，支持跨会、状态和负责人筛选，限十字段，默认 20 条、最多请求 100 条，每页 JSON 文本 ≤ 4,000 字符。现行八工具不扩权。CCR-025 技术契约待审，未授权开工或启用。
- [25-Wave23-会中回答与纪要引用增量裁决-v1.0.md](docs/01-prd/25-Wave23-会中回答与纪要引用增量裁决-v1.0.md)（2026-12-26）登记 OD-046 CLOSED，人工 CTO 确认 D1～D5 全部选 A。默认查历史，问本会逐次预览确认，历史断言缺号不补、逐条核完再显示，接着问仅显式带上一问，纪要替换问题陈述、无法隔离则保旧稿。两项扩展独立且默认关闭。CCR-026 技术契约另审，未授权开工。

- [26-J4-已确认决定本机存储增量裁决-v1.0.md](docs/01-prd/26-J4-已确认决定本机存储增量裁决-v1.0.md) 2026-12-26 · OD-048 CLOSED。K1～K8 全选 A，批准 CCR-029 v0.2、三份附件、G-DOC 和隔离实现范围。以 develop 5840a1b 为开工基线。未授权真实库操作、S14 或发行。

- [27-会后评审质量与内测保护增量裁决-v1.0.md](docs/01-prd/27-会后评审质量与内测保护增量裁决-v1.0.md) 2026-12-27 · OD-049、050 关闭。批准 CCR-030 全 A 和 B1～B3 隔离实施。真实留出资料和人员权限另审，未授权 S14、合并或发布。

- [28-Wave28-32小聆Agent方案增量裁决-v1.0.md](docs/01-prd/28-Wave28-32小聆Agent方案增量裁决-v1.0.md)（2026-12-28）OD-057～062 已关闭。Wave28 的 CCR-035 全 A、G1～G3、文件范围与 II～IV 批隔离开发获批。仅本次首批成果及授权资料获准合入 develop，后续合并、真实资料、启用与发布另审。Wave29～32 仅方案已选。
- [29-Wave29-三方核查与反例推演增量裁决-v1.0.md](docs/01-prd/29-Wave29-三方核查与反例推演增量裁决-v1.0.md)（2026-12-29）OD-058 已关闭，OD-063 已签审 Stage 1（`BASE`/`T36-1`/`T36-4,5 规则定义`/`T36-6`/`DEV-I`）及 Stage 2（`G1`/`G2`/`T36-2`/`T36-3`/`DEV-II`）；Batch I 已合入 `develop@59968c1`。默认关闭、零 Schema 迁移、零新增送模、零持久化、零 MCP 扩权；`DEV-III`/`DEV-IV`/真实留出/S14/发布仍未授权。
- [30-Wave30-跨会决策与业务复习增量裁决-v1.0.md](docs/01-prd/30-Wave30-跨会决策与业务复习增量裁决-v1.0.md)（2026-12-30）OD-059 已关闭，OD-064 Stage 5 `W30` 已批准（`15ec411`），OD-065 已签审 Stage 1（`BASE`/`T38-1,4,5,6`/`DEV-I`，PR #181 合入 `develop@f0c9d3b`）及 Stage 2（`G1`/`G2`/`T38-2`/`T38-3`/`APP-W30`/`DEV-II`）。默认关闭、零 Schema 迁移、零新增送模、零持久化画像、零 J4 读写、零 MCP 扩权；`DEV-III`/`DEV-IV`/冻结构建目录许可/真实留出/S14/`T5`/发布仍未授权。
- [31-Wave31-研发影响与测试设计增量裁决-v1.0.md](docs/01-prd/31-Wave31-研发影响与测试设计增量裁决-v1.0.md)（2026-12-30）OD-060 已关闭，OD-066（CCR-039 全 A 及 Batch I–IV / `G1`–`G3` / `DESK-W31` / `APP-W31` / `FROZEN-W31` / `develop` 合入）获人工 CTO 一次性 A 类授权（已随 PR #186～#191 收口落库 `origin/develop@3ffdbc3`）。默认关闭、零 Schema 迁移、零新增送模、零执行脚本、零目录扫描、零代码进后端、零 MCP 扩权、零 J4 读写；真实代码、真实留出、S14、`T5`、证书/更新源、默认开关开启、合并 `main` 与发布仍暂停未授权。
- [32-Wave32-只读MCP协作与Codex交接增量裁决-v1.0.md](docs/01-prd/32-Wave32-只读MCP协作与Codex交接增量裁决-v1.0.md)（2026-12-30）OD-061 已关闭，OD-067 规划 PR #192（`2269ae1`）与 Batch I PR #193（`d1d81d1`）已合入 `develop`，人工 CTO 已批准 Stage 2（`G1`、`G2`、`T40-2`、`T40-4`、`APP-W32`、`DEV-II`；无 `G3`）。默认关闭（`MC_W32_HANDOFF_BUILD=false` / `__W32_HANDOFF_BUILD__=false`）、零 Schema 迁移、零新增送模、零自动发送 Codex、零自动启动 MCP、零 Electron 壳层修改、零 MCP 扩权、零 J4 读写；`Stage 3`/`Stage 4`、真实资料、外部客户端登录态实测、`S14`、默认开关开启、合并 `main` 与发布仍暂停未授权。

> SSOT §5 的增量裁决索引仅登记到 10 号，11~32 号以本节为准。契约与保护基线文档的修订记录见 `planning/ccr/`（`CCR-007` 为 2026-12-11 文档与实现对齐）。现行 UI 设计规范为 `docs/02-architecture/03-企业级UI设计规范-v1.2.md`（v1.1 已转为历史稿）。
