# CCR-023 人话解释默认暂停（手动增量触发）与桌面端 MCP 接入面板（2026-12-24）

- **提出方**：用户需求（2026-12-24 确认 6 项裁决）
- **状态**：`IMPLEMENTING`（待全量门禁通过与人工复核）
- **关联 Contract**：
  - [04-Semantic-Explain-Ask-Overlay-Contract-v0.1.md](../../docs/04-api/04-Semantic-Explain-Ask-Overlay-Contract-v0.1.md) §1.1 / §6
  - [03-企业级UI设计规范-v1.2.md](../../docs/02-architecture/03-企业级UI设计规范-v1.2.md) §5
  - [02-本地只读MCP-Server配置指南-v1.0.md](../../docs/09-deployment/02-本地只读MCP-Server配置指南-v1.0.md)
- **关联裁决**：[22-Wave20-本地只读MCP-Server增量裁决-v1.0.md](../../docs/01-prd/22-Wave20-本地只读MCP-Server增量裁决-v1.0.md)（严格维持 stdio、`mode=ro`、无端口、不随桌面端常驻启动约束）

> 注：`CCR-022` 已被 `CCR-022-citation-binding-without-forced-ref1.md` 占用，本次按顺序编号为 **`CCR-023`**。

## 1. 背景与已确认裁决

1. **人话解释默认暂停、仅手动触发**：
   - `settings.explain.auto_explain` 默认值为 `false`（新增布尔字段，向后兼容旧配置）。
   - 关闭时，`SemanticSegmenter` 仍累积转写文本，但不自动成段、不调度停顿定时器、不自动流式生成 `explain.delta`、不消耗 LLM 用量；会议/回放结束也不自动冲刷生成解释。
   - **不得影响实时转写/ASR 采集与录音工具条 `[⏸暂停 / ▶继续]` 语义**。
2. **手动 `explain_now` 增量范围**：
   - 不传 `utterance_id` / `text` 时，解释「自上次解释以来的全部新增转写」（多人自动按 `[说话人]：文本` 剧本格式拼接），清空未解释队列，不重复解释已解释过的内容。
   - 期间无新转写时，REST `POST /api/v1/meetings/{meeting_id}/explain-now` 返回 `400 NO_UTTERANCE_TO_EXPLAIN`（`message="暂无新内容可解释"`）；WS `control(action="explain_now")` 推送通用 `error` 事件（`code="NO_UTTERANCE_TO_EXPLAIN"`、`message="暂无新内容可解释"`），前端展示友好轻提示。
   - 暂停期间不写入 `segments` 表也不进入 `q.pending`，不误触发 `>3 pending auto-merge` 徽标。
3. **UI 恢复开关**：
   - 在设置页「解释与分段」分类提供「自动生成人话解释」开关（默认关闭），接入现有 `PUT /api/v1/settings` 持久化。
4. **桌面端 MCP 接入与连接自检面板**：
   - 设置页新增第 7 分类「MCP / 智能体接入」（`McpSettingsPanel`）。
   - 连接成功判定口径为「本机自检通过」：点击「测试连接」时由 Electron 主进程（经 `preload.ts` 暴露 `getMcpConfigInfo` / `testMcpConnection` IPC）拉起一次独立 stdio 子进程，完成 `initialize` → `tools/list` 握手后立即关闭并清理子进程（零残留进程）。
   - 选择 Electron 主进程而非后端接口的原因：MCP 是独立 stdio 进程、无端口、不随桌面端启动；主进程与 Claude Desktop / Cursor 等外部智能体启动方式 100% 一致，且可直接读取 `app.isPackaged` 与 `process.resourcesPath`。
   - 只读工具列表严格从 `tools/list` 真实响应渲染，不硬编码；配置片段动态解析本机路径（打包版 `resources\meeting-copilot-mcp.cmd`，开发态 `python -m app.mcp_server`）。
   - 「安装包 MCP 占用提示优化」本次不并入。

## 2. 影响范围

- **后端**：
  - `backend/app/storage/settings_repo.py`、`backend/app/api/schemas.py`（新增 `explain.auto_explain: bool = False`）
  - `backend/app/domain/explain/segmenter.py`、`backend/app/domain/explain/service.py`
  - Schema 版本：**不变**（零迁移，零新增依赖）；`sections` 四段、`explain.delta`、`attempt`、引用校验与空知识库防幻觉逻辑全部不变。
- **Electron 主进程 / Preload**：
  - 新增 `frontend/electron/mcpProbe.ts`
  - 更新 `frontend/electron/types.ts`、`preload.ts`、`main.ts`、`windowPrefs.ts`
- **前端**：
  - `frontend/src/types/contract.ts`、`types/bridge.ts`、`stores/meetingStore.ts`、`App.tsx`、`pages/MeetingPage.tsx`
  - `frontend/src/components/meeting/ExplainCardStream.tsx`、`FloatingOverlayView.tsx`
  - 新增 `frontend/src/components/settings/McpSettingsPanel.tsx`
  - 更新 `frontend/src/pages/SettingsPage.tsx`、`index.css`
- **文档**：
  - 更新 `docs/04-api/04-Semantic-Explain-Ask-Overlay-Contract-v0.1.md` §1.1 & §6
  - 更新 `docs/02-architecture/03-企业级UI设计规范-v1.2.md` §5
  - 修正 `docs/09-deployment/02-本地只读MCP-Server配置指南-v1.0.md` 打包版路径为 `resources\meeting-copilot-mcp.cmd`

## 3. 回滚方案

- 将 `settings.explain.auto_explain` 默认值改回 `true` 并回退本 CCR 对应提交；无数据库 Schema 变更与数据迁移。
