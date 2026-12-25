# M22-FE-001 验收与脱敏证据报告（历史待办、四套内置纪要模板交互、本机导出与短报）

- **日期**：2026-12-25
- **岗位**：Frontend（M22-FE-001，Wave 22 核心主线第 4 卡，P0）
- **工作区 / 分支**：`F:\chongwu-projects\wt-wave-22` / `feat/wave-22-action-items-templates`
- **前置基线**：`M22-BE-002`（`7d0f3d9`）、`M22-BE-003`（`f69eeb4`）
- **依赖环境**：Node `v22.23.2` / npm `10.9.8`（`npm --prefix frontend ci` 独立安装于 `wt-wave-22\frontend\node_modules`）

## 1. 边界声明（Mock/jsdom vs 真实桌面/实云）

| 层级 | 覆盖内容 | 是否执行 |
|---|---|---|
| Vitest + jsdom 组件/单测 | `apiClient` 7 个行动项方法 + `X-MC-Token` + `Content-Disposition` MD/CSV 解析、4 模板与 CAS 覆盖确认、脏草稿保护、`409 SUMMARY_CONFLICT`、关键词推测删除、第 5 Tab「行动项」前置告知弹窗与证据徽标、跨会待办 51+ 场跨页跳转高亮、短报防重复与未保存草稿拦截 | 已执行（Mock fetch / jsdom） |
| TypeScript 编译与生产构建 | `tsc -p tsconfig.json --noEmit`、`tsc -p tsconfig.electron.json --noEmit`、`vite build` + Electron TS 构建 | 已执行 |
| 真实 Electron 桌面联调 / 真实云端 API | 待 `M22-QA-001` 与独立授权执行 | **NOT_EXECUTED** |

## 2. 验收标准逐条结果

### AC-1（S6、S12：服务端真实 `template_id`/`revision`、覆盖确认、脏草稿与删除关键词推测）— PASS
- `frontend/src/types/contract.ts`：新增 `'METHOD_NOT_ALLOWED' | 'ACTION_ITEM_NOT_FOUND' | 'ACTION_ITEM_CONFLICT' | 'SUMMARY_CONFLICT'`、`ConflictReason`、`SummaryTemplateId` 及完整行动项请求/响应类型；`MeetingSummaryDocument` 新增 `template_id`、`revision`；`UpdateMeetingSummaryRequest` 必填 `expected_revision`。
- `frontend/src/pages/HistoryPage.tsx`：
  - **彻底删除原 `926-941` 行**关键词硬编码阈值推测分支（`200ms`/`300ms`/`10%`/`500 条`/`8ms`）。
  - Bento Quad 仅在 `prd_review` 下且无推测猜测时展示；其余 3 套模板直接走 `MarkdownChunkRenderer`。
  - 展示服务端真实 `template_id` 徽标与 `v{revision}`，提供 4 套固定模板下拉选择；切换/重生已有纪要弹出覆盖确认弹窗（显示目标模板、当前版本、脏草稿警告与确认勾选框）。
  - `PUT` 携 `expected_revision`；`409 SUMMARY_CONFLICT` 保留草稿、弹冲突横幅与「重新加载最新版本」按钮，绝不误报成功。

### AC-2（S3、S12：第 5 Tab「行动项」、前置告知、证据徽标与 51+ 场跨页跳转）— PASS
- 新增 `frontend/src/components/history/MeetingActionItemsPanel.tsx` 与 `summaryHelpers.ts`：
  - 主动提取前弹窗明确告知：**发送字段**、**目标模型**、**预估窗口数（单次上限 `20` 窗，超限禁用提交）**、**潜在多窗费用**，并提供 `keep_edited`（默认）与 `replace_all`（显示影响数量与二次确认勾选）模式。
  - 证据徽标严格表述为 **`原文已定位`** / **`待核对`**（禁止「承诺已确认」）。
  - 支持手工新建（可选关联原句）、快捷完成切换、编辑（提示修改后降为「待核对」）、删除确认与 `409 ACTION_ITEM_CONFLICT` 处理。
- 新增 `frontend/src/components/history/CrossMeetingActionItemsView.tsx`：左侧边栏提供「历史会议 / 跨会待办」切换；支持 `status`/`owner`/`q` 筛选、分页、`MD`/`CSV` 本机导出；跨会跳转支持 **51+ 场会议**（不依赖第 1 页列表，直接注入元数据加载目标会议转写并 `scrollIntoView` 高亮 `source_utterance_id`，缺失/已删弹出提示）。

### AC-3（S5、S8、S10-A：`apiClient` 契约、MD/CSV 下载、短报去重与三态剪贴板反馈）— PASS
- `frontend/src/services/apiClient.ts`：补齐全部 7 个行动项接口与 `exportActionItems`（全量携带 `X-MC-Token`，复用 `downloadExportFile` 解析 `Content-Disposition` `filename*` 中文名与安全备用名）；`generateMeetingSummary` / `updateMeetingSummary` 同步 `template_id`、`expected_revision`、`confirm_overwrite`。
- `buildBriefReportMarkdown`：拒绝未保存草稿或无安全二级标题结构的纪要；Across 4 套模板剥离原 Action Items 二级标题，仅追加当前结构化未完成项（分列 `原文已定位` / `待核对`，标注模拟/回放来源），不拼接旧行动段；剪贴板成功 / 拒绝 / 不可用分别提示。
- 未改动 `frontend/electron/**`（桌面 MCP 自检仍保持默认 8 工具不变）。

## 3. 精确命令与退出码 / 通过失败跳过数

工作目录：`F:\chongwu-projects\wt-wave-22`

- `git diff --check` → 无输出（exit `0`）
- `npm --prefix frontend run typecheck` → exit `0`（renderer + electron 双 tsconfig 零错误）
- `npm --prefix frontend test` → **`Test Files 72 passed (72) / Tests 428 passed (428)`**（`0 failed / 0 skipped`，`Duration 103.86s`，exit `0`）
- `npm --prefix frontend run build` → exit `0`（Vite 生产构建 + `tsc -p tsconfig.electron.json`）
- `python tools/check-architecture.py` → **`Architecture gate PASSED: 5 checked rule(s), 0 skipped, 0 violations.`**（`NO_RENDERER_NODE_IMPORT: checked 79 file(s), 0 violation(s)`，exit `0`）
- `dangerouslySetInnerHTML` 扫描 → `0` 命中。

## 4. 修改文件清单与边界检查

| 文件 | 变更性质 |
|---|---|
| `frontend/src/types/contract.ts` | 新增行动项类型、模板 ID、冲突原因、`MeetingSummaryDocument(template_id, revision)` |
| `frontend/src/services/apiClient.ts` | 补齐行动项 7 接口与 MD/CSV 导出下载；更新纪要 `POST`/`PUT` 载荷 |
| `frontend/src/components/history/summaryHelpers.ts` | **新增**：4 模板元信息、窗口估算、UUID、`buildBriefReportMarkdown`、冲突文案、下载工具 |
| `frontend/src/components/history/MeetingActionItemsPanel.tsx` | **新增**：第 5 Tab「行动项」、前置告知弹窗、CRUD、导出与短报 |
| `frontend/src/components/history/CrossMeetingActionItemsView.tsx` | **新增**：跨会议待办汇总与 51+ 场跨页跳转 |
| `frontend/src/pages/HistoryPage.tsx` | 删除 `926-941` 推测分支；接线 4 模板、覆盖确认、CAS 冲突、第 5 Tab、跨会待办、原句高亮 |
| `frontend/tests/wave22ActionItemsAndTemplates.test.tsx` | **新增**（4 tests） |
| `frontend/tests/m5Contract05Api.test.ts` | 适配版本化 `POST`/`PUT` 纪要契约 |
| `frontend/tests/m5HistoryPage.test.tsx` | 适配 `template_id`/`revision`/`expected_revision` |
| `frontend/tests/m6Phase3KbAndHistory.test.tsx` | 适配 `template_id`/`revision`/`expected_revision` |

- **Forbidden Modules 检查**：`frontend/electron/**`、`backend/**`、`e2e/**`、`scripts/**`、`tools/**`、`docs/00-ssot/**`、`docs/01-prd/**`、`AGENTS.md` 均**零改动**。
