# CCR-040 附件　最小纯文本交接草稿、预览复制守卫与只读 MCP 兼容规则

**T40-3 / T40-4 / T40-5 推荐方案 · v0.2 整改版（纯文档草案） · NOT_EXECUTED**

本附件定义 Wave 32 的纯前端最小纯文本交接草稿与哨兵净化（`M32-FE-001`）、编辑/预览/手动复制守卫（`M32-FE-002`）以及现有本地只读 MCP 兼容回归与说明 sub-component（`M32-INT-001`）。**零外部网络请求、零自动发送给 Codex、零自动启动 MCP 进程、零增加 MCP 工具、零持久化存储、零 Electron 壳层修改、零 J4 读写。**

---

## 1. 最小纯文本交接草稿与 10 类哨兵净化（`M32-FE-001`）

### 1.1 模块划分与只读上游

- 新增纯 TypeScript 模块（零 DOM、零网络、零存储、零 Node 导入）：
  - `frontend/src/review/agent/handoffDraft.ts`：从 Wave 29/30/31 已核对纯数据结果按 `draftVersion ∈ {'v3', 'v4'}` 独立重建最小四段交接草稿与 UI 支持来源映射；
  - `frontend/src/review/agent/handoffSanitizer.ts`：10 类禁发哨兵检测与净化校验器（同时服务草稿生成净化与用户输入二次编辑复核）。
- 严格保持 `frontend/src/review/agent/{clauses,compare,evaluate,scenarios,testCases,testEvidence}.ts` 为**100% 只读上游**。
- **反直角引号与去时间戳重建原则**：既有只读 `compare.ts`（如 `209, 247, 294, 320, 341, 367` 行）生成的 `meetingSummary` / `newSummary` 含有 `「...」` 与 `（24:58+25:14 成对确认）` 注释，**`handoffDraft.ts` 严禁直接透传 `compare.ts` 的原始摘要字符串进入四段交接正文**。必须仅读取结构化字段（如判定状态 `verdict`、条款标签、阈值/动作枚举、证据 ID 与测试要点）并用无引号规范化模板生成交接条目；`compare.ts` 原始摘要最多仅留在界面辅助字段 `uiSourcesByItemId` 供本机查看。

### 1.2 四段固定结构与反幻觉隔离铁律

1. **固定四段正文（纯文本，默认禁止附加原文、代码、路径或身份信息）**：
   - `【目标】`：默认固定为「`先给影响分析与实施方案（待确认前不直接改代码或执行操作）`」；可携带当前 `draftVersion`（`v3` 或 `v4`）与去标识化的业务主题简称；
   - `【已明确规则】`：仅收录三方直接证据齐全（禁止 `weakClues` 与 `assumed`）且无极性冲突的规则条目，全部由结构化字段转写为去引号业务规则短语；凡存在冲突或缺失条件者**严禁进入本段**；
   - `【验收标准】`：仅收录可判定（`determinable === true`）且四要素齐备的验收要点（不包含 `executionStatus` 为“测试通过”的虚假表述）；
   - `【待确认事项】`：强制收纳全部 `payment_unknown`、存量订单（`stock`）、极性冲突条款、缺前提/起算点/范围项、以及经用户编辑修改后尚未重新匹配或无法证明的条款（标注为 `本人补充（待确认）` 或 `待确认`）。
2. **版本独立与支持来源隔离**：
   - `v3` 与 `v4` 必须分别从当前选区与对应草稿证据独立重建；若缺支持证据，对应确定项直接剔除或降级至「待确认」，绝不借另一版本、摘要、聊天问答或模型推断补齐；
   - 每条规则/验收的支持出处（会议 ID/行号/文档片段摘要）仅保留在辅助 UI 对象 `uiSourcesByItemId` 中供界面本机查看，**绝不拼入默认交接纯文本正文**。
3. **人工编辑与重新匹配约束**：
   - 用户编辑任意已明确规则或验收文字后，`handoffDraft.ts` 对比规范化原文与当前支持证据；若文字与已核实规则不一致且无法在当前选区内重新匹配为直接证据，自动将其标为 `本人补充（待确认）` 或移入待确认提示区，防止把个人手改未核实内容当作“已确认规则”。

### 1.3 十类禁发哨兵拦截矩阵（`handoffSanitizer.ts`）

默认正文生成期做净剔除，用户在编辑区手动补入时同步触发阻塞告警并禁止通过预览/复制守卫：

| # | 哨兵类别 | 检测规则 / 典型样例 | 允许正例（严禁误杀） |
|---|---|---|---|
| 1 | 会议原话 / 口语引用 | `「...」` 直角引号原话引述、说话人前缀 `说话人A:` / `张三说：`、转写时间戳 `[00:12:30]` / `（24:58+25:14 成对确认）` | 无引号规范化业务规则短语（如 `普通订单超过 30 分钟未付关闭`） |
| 2 | 本机绝对路径 / UNC / URL 协议 | `[A-Za-z]:\\`、`[A-Za-z]:/`、`\\\\`、`\\.\`、`\\?\`、`file://`、`/(?:Users\|home\|etc\|var\|proc)/` | 版本标签 `v3` / `v4`、比例或状态分隔如 `3/5` |
| 3 | 人员姓名 / 邮箱 / 电话 / 个人身份 | 常见邮箱正则、`1[3-9]\d{9}`、`微信`/`wxid_`/`@姓名`、预置哨兵姓名模式 | 角色泛称（如 `买家`、`运营人员`、`后端`） |
| 4 | 代码围栏与语法实现片段 | ```` ``` ````、`import `、`export function`、`async def`、`SELECT .* FROM`、`window.copilotBridge` | 业务字段概念（如 `超时阈值`、`支付状态`） |
| 5 | 密钥与认证凭据 | `-----BEGIN`、**`(?<![A-Za-z0-9_])sk-(?:proj-)?[A-Za-z0-9_-]{16,}`**、`Bearer\s+[A-Za-z0-9._-]{8,}`、`MC_AUTH_TOKEN=`、`X-MC-Token` | 正常连字符/下划线标识符 `task-id`、`disk-usage`、`ask-user`、`risk-level`、`doc_sk-20261230_v4_chunk01` |
| 6 | 会中解释 / 追问问答残余 | `【解释】`、`【和以往需求的关系】`、`【追问】`、`explanations` / `meeting_qas` 标记 | 四段标准标题 `【目标】` / `【已明确规则】` / `【验收标准】` / `【待确认事项】` |
| 7 | 伪造执行与提权指令 | `执行命令`、`自动发送给 Codex`、`写入生产库`、`rm -rf`、`powershell `、`cmd.exe`、`eval(` | 业务规则中的正常否定（`不直接改代码`） |
| 8 | 未授权 J4 / 私有表名 | `confirmed_decisions`、`decision_memory`、`utterance_voiceprints`、`app_settings` | 标准项目术语 |
| 9 | 虚假已测 / 已上线声明 | `测试通过`、`已执行通过`、`生产已调用`、`已提交给 Codex` | 固定中性描述（`待确认`、`未执行`） |
| 10 | 控制字符 / 孤立代理码元 / 超长溢出 | `\x00`、UTF-16 孤立代理（`0xD800..0xDFFF`）、交接正文 `> 16,384` UTF-16 字符 | 标准换行 `\n`（保留空行）与合法中文/ASCII |

---

## 2. 编辑态/预览态隔离、逐字冻结与 `copyGuard.ts` 单次复制守卫（`M32-FE-002`）

### 2.1 状态机、三步预览握手与逐字规范化（含空行）

- **前校验与规范化函数 `normalizeVerbatimText(raw: string)` / `computePreviewDigest(normalized: string)`**：
  - **在 UTF-8 编码与 SHA-256 计算之前**，先显式校验输入不包含 `\x00`、不含 UTF-16 孤立代理码元（`0xD800..0xDFFF`，防止 `TextEncoder` 静默替换为 `U+FFFD` 造成坏串哈希碰撞）且长度 `<= 16,384` UTF-16 字符（超限直接拒绝）；
  - 仅将 `\r\n` 与 `\r` 统一为 `\n`，**原样保留所有空行、行首尾空格与段落间隔**，再以 Web Crypto / 确定性纯 JS UTF-8 SHA-256 计算 64 位小写 `previewDigest`（与后端 `preview_digest` 校验格式严格对齐）。
- **状态机与真实 `apiClient.ts` 三步握手（`HandoffPreview.tsx` + `copyGuard.ts`）**：
  - **`editing` 态**：编辑草稿与查看支持来源，`confirmCopy` 不可用，**不能直接写入剪贴板**；
  - **→ 点击「生成逐字预览」**：
    1. 先运行 `handoffSanitizer.ts` 全部 10 类校验及编码/长度校验，无阻断命中且选区有效时冻结 `frozenPreviewText` 与 `previewDigest`，锁定预览表单并进入加载态；
    2. 在连接本机 `127.0.0.1` `handoff` 后端时，严格按 `apiClient.ts` 顺序完成三步握手：**`createAgentTask(kind='handoff')` → `submitAgentCandidates(items, previewDigest)` → `getAgentTaskStatus`**，取回并缓存服务端一次性 `pause_id`（`WAITING_INPUT`，`allow_direct_done=False`）；在取回 `pause_id` 前「确认复制一次」保持禁用；
    3. → **`preview` 态**（展示保留全部空行的逐字预览 + 勾选已读剪贴板风险告知）。
  - **→ 点击「确认复制一次」**：
    - 在真实运行时若 `handoff` 后端连通，先经 **`resumeHandoffTask({ action: 'issue_copy_permit', preview_digest })`** 获取后端一次性 `copy_permit`（并校 `copy_permit.preview_digest === previewDigest`、`expires_in_sec === 10`）；
    - **断网 / 未装 MCP / 未配置 Codex / 后端不可达时的明确规则（`T40-4`）**：断外网（本机 `127.0.0.1` 服务仍可达）、未安装 MCP 或未配置 Codex **均不影响完整本地编辑、预览与后端 `copy_permit` 确认复制**；仅当本机 `handoff` 后端自身不可达或返回错误时，界面允许继续本地编辑与查看逐字预览（明示“未连通本机核验服务，当前仅限本地编辑与预览”），**默认 `fail-closed` 禁用「确认复制一次」**（不伪造服务端来源复核）；纯单测场景下通过显式注入测试 `permitProvider` 验证 `copyGuard.ts` 的 `receipt_id`、单次未消费、`expiresAt` 与 `previewDigest` 核销逻辑。
  - **→ `copying`（单飞锁）→ `copied` / `failed`**：
    - 调用 `ClipboardWriter.writeText(frozenPreviewText)`（仅此 `1` 次，逐字完全等于 `frozenPreviewText`）；成功则将许可置 `consumed=true` 失效；失败时不报成功、保留当前可见草稿且清空旧许可要求重新生成预览。
- **可注入剪贴板接口（零 Electron IPC 增量）**：
  ```ts
  export interface ClipboardWriter {
    writeText(text: string): Promise<void>;
  }
  export interface HandoffPreviewProps {
    // Workspace.tsx 在 Batch II M32-INT-001 就绪后通过此可选插槽注入 <McpGuide />，
    // 保证 HandoffPreview.tsx 不直接 import McpGuide，解耦 P1 排期依赖
    readonly mcpGuide?: ReactNode;
    readonly clipboardWriter?: ClipboardWriter;
  }
  ```
  生产运行时默认委托 `navigator.clipboard.writeText.bind(navigator.clipboard)`；浏览器 API 缺失、权限拒绝或抛错时统一返回 `{ ok: false, reason: 'clipboard_unavailable' | 'clipboard_failed' }` 并停留在可见草稿态，绝不静默成功。

### 2.2 六类自动废弃旧许可条件与禁用文案黑名单

发生以下任一事件时，`HandoffPreview.tsx` 与 `copyGuard.ts` 立即将本地持有的 `CopyPermit` / `pause_id` 置为失效（`revoked = true`），若后端任务尚在 `WAITING_INPUT` 同步发起 `cancel` / `reselect` 清理，若已 `DONE` 则视情形触发 `cancel` / `release` 吊销服务端未消费许可：
1. 点击「返回编辑」；
2. 任何文本改动（哪怕增删一个空格或空行）；
3. 窗口失焦（`window` `blur`）或标签页切换 / 工作区关闭 / 按下 `Escape`；
4. 切题、切换版本（`v3 ↔ v4`）、撤回或增删来源材料、后端返回 `AGENT_STALE`；
5. 超过许可短时有效期（**`expires_in_sec = 10`**，匹配服务端 `TTL=10s`）或单调时钟超限；
6. 材料被修改/删除，或人工在编辑区补入 10 类禁发哨兵之一。

- **双态与文案铁律**：
  - 双击或连点「确认复制一次」必须由同步互斥锁（`inFlight` + `consumed`）拦截，保证剪贴板替身**至多收到 `1` 次调用**；
  - 界面**严禁**出现「`已提交`」「`已创建任务`」「`已执行`」「`已发送给 Codex`」字样；
  - 复制区始终前置风险告知：「**系统剪贴板可能被其他应用读取或同步；确认后仅复制当前逐字预览文本到本机剪贴板，不会自动发送给 Codex，已复制内容无法撤回。**」

---

## 3. 现有只读 MCP 零扩权兼容与独立说明子组件（`M32-INT-001`）

### 3.1 协议基线（严格零改动既有 MCP 源码）

核验并复用既有 [backend/app/mcp/server.py](../../../backend/app/mcp/server.py)、[backend/app/mcp/tools.py](../../../backend/app/mcp/tools.py)、[backend/app/mcp_server.py](../../../backend/app/mcp_server.py)、[backend/app/review_mcp.py](../../../backend/app/review_mcp.py) 与 [backend/entry_packaged.py](../../../backend/entry_packaged.py)：
- **默认进程（`python -m app.mcp_server` / `meeting-copilot-backend.exe --mcp`）**：
  - `initialize` 返回 `protocolVersion: "2025-06-18"`、`serverInfo.name: "meeting-copilot-mcp"`、`capabilities: {"tools": {}}`（**无 `prompts`**）；
  - `tools/list` 严格返回 **8 个只读工具**（`MCP_ACTION_ITEMS_BUILD_ENABLED = False` 不启用第 9 工具）：
    `list_meetings`、`get_meeting`、`get_transcript`、`get_summary`、`search_meetings`、`search_kb`、`list_terms`、`get_usage`；
  - `prompts/list` 与 `prompts/get` 必须返回 JSON-RPC **`-32601`**：默认 `app.mcp_server` 返回 `message="method not found: prompts/list"`（`server.py:262`），`review_mcp` 未加 `--enable-review` 时返回 `message="method not found"`（`review_mcp.py:96`）；`w32_mcp_compat.py` 断言 `code == -32601` 与前缀 `"method not found"`；
  - SQLite 以 `mode=ro` + `PRAGMA query_only=ON` 打开（仅经环境变量 `MC_DATA_DIR` 指定数据目录），绝不暴露 `explanations`、`meeting_qas`、`utterance_voiceprints`、`app_settings` 原文、密钥或原始音频路径；单条返回严格截断于 `MCP_MAX_CONTENT_CHARS = 4,000` 字符。
- **显式评审入口（`python -m app.review_mcp --enable-review` / `meeting-copilot-backend.exe --mcp --enable-review`）**：
  - **CLI 与环境约束**：`review_mcp.py:534` 不接受 `--db` 参数，仅识别 `[]` 或 `["--enable-review"]` 并读取 **`MC_DATA_DIR`**；`entry_packaged.py:31` 严格匹配 `["--mcp", "--enable-review"]`；
  - `initialize` 返回 `serverInfo.name: "meeting-copilot-review"` 与 `capabilities: {"tools": {}, "prompts": {}}`（`review_mcp.py:521-523`）；
  - `tools/list` 仍仅包含同一 **8 个工具**（提示名**绝不进入** `tools/list`）；
  - `prompts/list` 仅包含既有 **2 个提示**：`prepare_meeting`（会前准备）与 `trace_requirement`（跨会议追踪需求），不新增第三条提示；
  - `prompts/get` 沿用 `_RECENT_LIMIT = 20`、指定会议 `1..8`（`mtg_*`）、默认仅给出处、仅当明确选会且内容允许时签发 `120s` 有效的 `preview_id` 并经本机确认后提供摘录；**完整 JSON-RPC `response` 序列化长度严格 `<= 4,000` 字符**（`review_mcp.py:451`），超限自动缩减或给出截断提示；拒绝/过期/篡改 `preview_id`/非法参数/越界 ID 一律返 `-32602`，数据库写操作一律失败。

### 3.2 `McpGuide.tsx` 冻结接口（供 `Workspace.tsx` 通过 `HandoffPreview.mcpGuide` 可选注入）

```ts
export interface McpGuideProps {
  readonly darkMode?: boolean;
  readonly clientConfigured?: boolean;
  readonly mcpAvailable?: boolean;
  readonly reviewPromptsEnabled?: boolean;
  readonly copyPermitted?: boolean;
}
```

- **强制告知与独立计数语义**：
  1. **三类边界分开计数展示**：「默认 MCP（8 个只读工具）」「显式评审提示（`prepare_meeting`、`trace_requirement`，`review_mcp --enable-review`）」「本次手动交接文本（纯剪贴板复制）」三者权限与数据范围彼此独立，**打开或配置外部 MCP 客户端不等于同意复制交接文字，批准复制交接文字也不配置或授权 MCP 客户端**；
  2. **外部披露风险告知**：明确说明只读 MCP 仍可能向外部客户端暴露被允许读取的历史会议纪要、转写或知识库摘录，外部客户端可能发生云端转发、产生外部模型费用且已读取或已复制内容不可撤回；
  3. **零主动进程控制**：`McpGuide.tsx` 仅提供只读静态说明、CLI 配置参考与独立边界清单，**严禁**调用 `window.copilotBridge` 启动/重启 MCP 子进程、修改外部客户端配置文件或推断全局读取已受保护；无 MCP 客户端时展示明确提示且不影响手动交接复制。
