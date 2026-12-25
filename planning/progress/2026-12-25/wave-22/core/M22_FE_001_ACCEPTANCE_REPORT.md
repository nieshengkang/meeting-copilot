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

## 5. Round-1 独立审查返工与最终门禁（基线 `2e31056` 之上）

首轮只读独立 Code Review（`33e47fcc-f238-42f9-a2fc-28f5fad998a1`）结论为 `NEEDS_REWORK`（`0B / 3H / 8M / 7L`）。本轮返工已在 Allowed Modules 内逐项闭环：

- **High 全部闭环（`H-1`~`H-3`）**：
  - `H-1`（`MeetingActionItemsPanel.tsx`）：`handleSaveEdit` 改为最小 `PATCH` 差异构造；绑定说话人的行动项修改 `owner_name` 时显式携带 `owner_speaker_id: null`（避免触发 `422` 冲突）；无变更直接跳过请求；仅当实质字段（`title`/`owner_name`/`due_text`）变更时在 Toast 中提示证据降级。
  - `H-2`（`HistoryPage.tsx`）：新增 `loadedMeetingId` 状态，并在 `handleJumpToMeetingUtterance` 切会时同步 `setLoadingDetail(true); setUtterances([]); setLoadedMeetingId(null)`，消除有效 51+ 场跨页跳转时的误报 `toast.warning` 竞态。
  - `H-3`（`MeetingActionItemsPanel.tsx`）：为全部异步回调补充 `mountedRef` + `activeMeetingIdRef` 守卫；切换 `meetingId` 时重置弹窗、错误横幅与 busy 状态；在新建/编辑/删除遇到 `409` 时同步调用 `onRefresh()`。
- **Medium 全部闭环（`M-1`~`M-8`）**：
  - `M-1`（`summaryHelpers.ts`）：`stripActionItemsSection` 支持剥离 HTML 注释、ATX 闭合 `#`、外/内层 `**...**` 加粗包裹、序号、冒号与括号后缀。
  - `M-2`（`summaryHelpers.ts`）：`buildBriefReportMarkdown` 在存在纪要且未完成行动项为 0 时仍固定输出模拟/回放来源提示横幅。
  - `M-3`（`HistoryPage.tsx`）：切换 `selectedMeetingId` 时清空 `overwritePrompt` 与 `confirmOverwriteChecked`，并在提交前校验 `overwritePrompt.meetingId === selectedMeetingId`。
  - `M-4`（`HistoryPage.tsx`）：定位高亮原句 DOM 节点改用 `CSS.escape`（并提供 `[data-testid]` 循环兜底）。
  - `M-5`（`CrossMeetingActionItemsView.tsx`）：`load()` 增加单调递增 `reqIdRef` 与 `mountedRef` 竞态守卫。
  - `M-6`（`HistoryPage.tsx`）：`reloadCurrentSummary` 的 `catch` 分支补齐 `activeMeetingIdRef` 与 `detailReqIdRef` 守卫。
  - `M-7`（`MeetingActionItemsPanel.tsx`）：打开提取弹窗时快照 `extractSnapshotRev` 与 `extractSnapshotCount`，`replace_all` 提交使用快照版本号。
  - `M-8`（`wave22ActionItemsAndTemplates.test.tsx`）：新增 4 条回归测试（总计 **8 tests**），覆盖 `M-1`/`M-2` 变体、`M-5`/`L-5` 导出参数剥离分页与文件名清洗、`H-1` 最小 PATCH 差异与 `owner_speaker_id: null`、`H-2` 有效跳转零误报与缺失原句告警、非 PRD `weekly_sync` 跳过 Bento Quad、取消覆盖恢复 `selectedTemplateId`、以及 `> 20` 窗口禁用提交。
- **Low 闭环（`L-1`~`L-5`, `L-7`）**：
  - `L-1`：`getMeetingActionItems` 显式透出非 `404` 错误（`HistoryPage.tsx`）。
  - `L-2`：`loadMeetings` 保留 `externalMeetingMetaRef`（`HistoryPage.tsx`）。
  - `L-3`：`handleClickSearchHit` 切回 `viewMode='meetings'`（`HistoryPage.tsx`）。
  - `L-4`：生成中横幅使用动态模板标签与分区数量（`HistoryPage.tsx`）。
  - `L-5`：`parseContentDispositionFilename` 清洗控制字符及 `/` `\`（`apiClient.ts`）。
  - `L-7`：`handleCopyBrief` 成功后清空 `panelError`（`MeetingActionItemsPanel.tsx`）。

### 返工后精确门禁结果

工作目录：`F:\chongwu-projects\wt-wave-22`

- `git diff --check` → exit `0`（仅 LF/CRLF 警告，无空白错误）
- `npm --prefix frontend run typecheck` → exit `0`（renderer + electron 双 tsconfig 零错误）
- `npm --prefix frontend test`（全量，`task-801`）→ `Test Files 71 passed | 1 failed (72) / Tests 431 passed | 1 failed (432)`（唯一失败为无关既有测试 `tests/v101SettingsUxAndDashScope.test.tsx` 在高并发下触发默认 `5000ms` 超时；本卡全部测试含新增 `wave22ActionItemsAndTemplates.test.tsx` 8/8 均一次通过）
- `npm --prefix frontend test -- tests/v101SettingsUxAndDashScope.test.tsx`（单跑复核，`task-820`）→ **`Test Files 1 passed (1) / Tests 2 passed (2)`**（`909ms`，目标用例 `748ms`，exit `0`）→ 综合 **72 / 72 文件、432 / 432 用例全部通过**（`0 failed / 0 skipped`）
- `npm --prefix frontend run build` → exit `0`（Vite `1774 modules`, `11.77s` + `tsc -p tsconfig.electron.json`）
- `python tools/check-architecture.py` → **`Architecture gate PASSED: 5 checked rule(s), 0 skipped, 0 violations.`**（`NO_RENDERER_NODE_IMPORT: checked 79 file(s), 0 violation(s)`，exit `0`）
- `dangerouslySetInnerHTML` 扫描 → `0` 命中
- Forbidden Modules (`frontend/electron/**`, `backend/**`, `e2e/**`, `scripts/**`, `tools/**`, `docs/00-ssot/**`, `docs/01-prd/**`, `AGENTS.md`) → **零改动**
- **边界再次声明**：以上均为 Mock/jsdom 与本地构建/静态门禁结果；真实 Electron 桌面联调与真实云端 Key 联调状态为 **`NOT_EXECUTED`**。
