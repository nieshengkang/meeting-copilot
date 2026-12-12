# M16-FE-001 任务报告 — 历史纪要导出菜单与本地 PDF 打印

- **Issue**：[M16-FE-001](../../issues/wave-16/M16-FE-001.md)（Wave 16 / CCR-010 / 20 号增量裁决）
- **执行者**：Frontend Worker（`fe001`）
- **日期**：2026-12-12
- **工作区**：`F:\chongwu\wt-wave-16`（分支 `feat/wave-16-streaming-export-eval`，基于 `26c6307`）；主工作区 `F:\chongwu\meeting-copilot` 未触碰
- **状态**：`DONE（自动化门禁全绿；桌面真机 PDF 验收 NOT_EXECUTED）`
- **纪律**：未 `git commit` / `push` / 建分支 / 建 worktree；未新增依赖；未改 `planning/` 台账（仅写本报告）；未触碰 `frontend/electron/{secretStore,backendManager,settingsTransfer,systemProxy}.ts`

---

## 1. 改动文件（全部在 Issue 的 Allowed Modules 内）

| 文件 | 改动 |
|---|---|
| `frontend/src/types/contract.ts` | 新增错误码 `TRANSCRIPT_NOT_FOUND`（Contract 05 §3.5）；新增 `SummaryExportFormat` / `TranscriptExportFormat` / `TranscriptExportChannel` / `ExportFileResult` |
| `frontend/src/services/apiClient.ts` | 抽出私有 `downloadExportFile()`（统一鉴权头、`Content-Disposition` UTF-8 文件名解析、扩展名兜底、错误映射）；`exportMeetingSummaryMarkdown()` 改为复用该 helper（行为保持不变）；新增 `exportMeetingSummary(id, format='md')`、`exportMeetingSummaryHtml(id)`、`exportMeetingTranscript(id, format, channel='all')` |
| `frontend/src/types/bridge.ts` · `frontend/electron/types.ts` | 新增 `ExportSummaryPdfRequest` / `ExportSummaryPdfResult`、`CopilotBridgeApi.exportSummaryPdf?`、`IPC_CHANNELS.EXPORT_SUMMARY_PDF = 'copilot:export-summary-pdf'` |
| `frontend/electron/preload.ts` | 内联 IPC 通道表新增该通道；`copilotBridge.exportSummaryPdf(req)` → `ipcRenderer.invoke`（保持零相对运行时 import，`preloadSandbox` 测试通过） |
| `frontend/electron/main.ts` | 新增 `sanitizePdfFilename()`、`MAX_SUMMARY_PDF_HTML_BYTES`（8 MB）与 `EXPORT_SUMMARY_PDF` handler：Save 对话框 → 写临时 HTML（`mode 0o600`）→ 隐藏加固 `BrowserWindow`（`sandbox` / `contextIsolation` / `nodeIntegration:false` / `javascript:false` / 禁 `window.open` / 禁导航）→ `webContents.printToPDF(A4)` → 写 PDF → **`finally` 中销毁窗口并删除临时文件**；`registerIpcHandlers` 由 `function` 改为 `export function`（仅为测试可调用，不影响运行时） |
| `frontend/src/pages/HistoryPage.tsx` | Hero 操作区新增「更多导出格式」下拉菜单（Radix `DropdownMenu`，沿用既有 pill 样式）：纪要 `MD / DOCX / HTML / PDF`、转写 `SRT / VTT / TXT / MD`；新增 `handleExportSummaryAs` / `handleExportSummaryPdf` / `handleExportTranscript`、转写导出 busy 态、`formatExportError()`（剥离 Electron IPC 包装）、通用 `triggerBrowserDownload()`；既有 `data-testid="history-export-summary-btn"` 与默认 `.md` 导出行为 100% 保留 |
| `frontend/tests/wave16ExportMenu.test.tsx`（新增，5 用例） | 菜单渲染 8 项、默认按钮行为、docx/html/srt/vtt/txt/md 下载与文件名、PDF 经 `copilotBridge` 成功 / 取消 / IPC 失败 / 桥不可用、`TRANSCRIPT_NOT_FOUND` 可读错误、无纪要时纪要项禁用而转写项可用 |
| `frontend/tests/wave16ExportApi.test.ts`（新增，4 用例） | 纪要 / 转写导出的 URL、`format` / `channel` 查询、`X-MC-Token`、UTF-8 文件名、扩展名兜底、404 / 400 / 网络错误映射、`exportMeetingSummaryMarkdown` 向后兼容 |
| `frontend/tests/wave16ExportPdfIpc.test.ts`（新增，6 用例，node 环境） | mock `electron` + spy `fs.promises`：主进程 handler 成功路径（对话框、临时文件、加固窗口参数、`printToPDF`、写 PDF、销毁、`rm`）、取消、打印失败仍清理、临时写入失败仍清理、空 / 超限 HTML 在弹框前拒绝、建议文件名净化与 `.pdf` 扩展名强制 |
| `frontend/tests/wave16ExportPdfPreload.test.ts`（新增，1 用例，node 环境） | mock `electron`：preload 暴露 `exportSummaryPdf` 并 invoke 正确通道 |

能力选择：按规则加载 `ui-ux-pro-max` 技能并执行 1 次聚焦检索（`dropdown menu keyboard accessibility`）；落实为原生 `<button>` 触发器 + `aria-label`、Radix 菜单项（`role=menuitem`、键盘可达）、装饰性图标 `aria-hidden="true"`、复用既有设计系统与 Radix 组件，未引入新视觉语言。

## 2. 测试命令与真实结果（workdir `F:\chongwu\wt-wave-16`）

| 命令 | 结果 |
|---|---|
| `npm --prefix frontend run typecheck` | **PASS**（exit 0；`tsc -p tsconfig.json` 与 `tsc -p tsconfig.electron.json` 均无错误） |
| `npm --prefix frontend test`（第 1 次） | 48 files / 219 tests：**218 passed，1 failed** —— 失败项为与本任务无关的 `tests/v101SettingsUxAndDashScope.test.tsx`（并行负载下耗时 5.7s 的偶发超时） |
| `npx vitest run tests/v101SettingsUxAndDashScope.test.tsx`（workdir `frontend`） | **PASS**（2/2，1.4s）→ 判定为偶发 |
| `npm --prefix frontend test`（第 2 次） | **PASS**：48 files / **219 passed，0 failed**（70.22s） |
| `npm --prefix frontend run build` | **PASS**（exit 0；Vite 1763 modules，12.59s；Electron 主进程 tsc 构建通过） |
| `python tools/check-architecture.py`（额外，AC-4 证据） | **PASS**：5/5 规则 0 违规（`NO_RENDERER_NODE_IMPORT` 检查 68 文件，0 违规） |

`frontend/node_modules` 按指示以目录联接（`mklink /J`）指向主工作区，未执行 `npm ci`。

**Mock / Real 边界**：全部测试为 Mock（jsdom + mock `apiClient` / `electron` / `fs.promises`）；**未**连接真实后端、**未**执行真实 `printToPDF`、**未**写入真实文件系统。真实链路待 §3 第 1、2 项。

## 3. Acceptance Criteria 对照

| AC | 状态 | 证据 |
|---|---|---|
| AC-1 导出菜单覆盖 8 个格式，文件名与会议标题一致且中文不乱码 | 自动化已覆盖（Mock） | `wave16ExportMenu`（8 项 + 下载文件名断言）、`wave16ExportApi`（`filename*=UTF-8''` 解析、扩展名兜底）；真实后端文件名待与 BE-002 联调 |
| AC-2 PDF 本地打印，临时文件 `finally` 删除，失败可读提示 | 自动化已覆盖（Mock） | `wave16ExportPdfIpc`（成功 / 打印失败 / 写临时失败均 `rm`）、`wave16ExportMenu`（IPC 包装剥离、桥不可用提示） |
| AC-3 既有 `data-testid` 与默认导出行为保留，既有测试全绿 | PASS | `m5HistoryPage` 等既有测试在两次全量中均通过；默认按钮仍调用 `exportMeetingSummaryMarkdown('mtg_1')` |
| AC-4 渲染层无 `electron` / `fs` / `child_process` 直接导入 | PASS | 架构门禁 `NO_RENDERER_NODE_IMPORT` 0 违规 |

## 4. 遗留与风险

1. **桌面真机导出 PDF 未执行（`NOT_EXECUTED`）**：Issue DoD 最后一项「桌面真机导出一次 PDF 并归档截图」需在真实桌面 + BE-002 接口联通后由人工验收。
2. **与 BE-002 的真实联调未做**：前端严格按 Contract 05 §3.1 / §3.2（`format` / `channel` 查询、错误码、`Content-Disposition`）实现，测试中 mock 接口；BE-002 合入后需跑一次真实导出核对文件名与 MIME。
3. **`registerIpcHandlers` 改为 `export function`**：仅为让主进程 IPC 可被 mock 测试调用，不改变运行时行为；若 Reviewer 认为超出「仅新增受控 `printToPDF` IPC」的范围，可改为静态源码断言并去掉 `export`。
4. **转写 `channel` 过滤未在 UI 暴露**（固定 `all`）；契约支持的 `loopback` / `mic` 留待后续裁决。
5. **PDF 打印参数未经真机核验**：A4、0.4 英寸边距（Electron ≥ 21 的 `margins` 单位为英寸）、打印背景、8 MB HTML 上限与超长纪要分页效果。
6. **Windows 保留设备名未特判**（如 `CON.pdf`）：建议文件名已做分隔符 / 保留字符 / 控制字符净化，最终路径仍由用户在 Save 对话框确认。
7. **偶发测试**：`tests/v101SettingsUxAndDashScope.test.tsx` 在并行负载下出现 1 次超时失败（与本任务无关，单独运行与第二次全量均通过），建议 QA 跟踪其稳定性。
8. **设计取舍**：未生成纪要时导出菜单仍显示，纪要项禁用并提示「纪要（尚未生成）」，转写项可用。
9. 未新增第三方依赖；未改动 SSOT / PRD / 契约文档；未 `commit` / `push`。

## 5. 回滚方式

- 移除 `HistoryPage` 的 `exportMenu` 与 3 个 handler、`apiClient` 的 3 个新方法与类型、`preload` / `types` 的 `exportSummaryPdf` 与通道、`main.ts` 的 handler 与两个 helper，并删除 4 个测试文件即可；后端接口可独立保留。
