# M18-FE-001 主进程日志按天滚动与「导出诊断包」入口 — 任务报告（未 commit / push）

- **Worktree / 分支**：`F:\chongwu\wt-wave-18` / `feat/wave-18-observability-recluster-update`（基线 `develop` `9e96ea9`；**未 commit / push**）
- **日期**：2026-12-14
- **依赖**：CCR-014 已批准；后端 `M18-BE-001` 并行实现 `GET /api/v1/diagnostics/export`（已与 w18-be001 对齐响应约定：200 `application/zip` + `Content-Disposition: attachment; filename="meeting-copilot-diagnostics-YYYY-MM-DD.zip"`；401 / 500 走标准 `{error:{code,message,details}}`）
- **能力选择**：本任务为 Electron + React 编码；技能目录（banner/brand/design/office/slides/ui-styling/ui-ux-pro-max 等）与 MCP 中无匹配项，按 DIY 执行。

## 1. 改动清单

| 文件 | 改动 |
|---|---|
| `frontend/electron/backendManager.ts` | 导出并加强 `sanitizeLogSnippet`（Token 字面量、`api_key/secret/password/token/authorization` 键值、`Bearer/Basic`、URL 用户名密码）；新增 `ElectronFileLogger`（按天 `electron-YYYY-MM-DD.log`、保留 7 天、总量 ≤ 50 MB、写入前脱敏、失败自动关闭）、`resolveLogsDir` / `formatLocalDate` / `buildElectronLogFileName`；`BackendManager` 新增 `fileLogger` 选项、`getLogDirectory()`、生命周期与子进程 stdout/stderr 镜像写入文件日志（内存环形日志保留） |
| `frontend/electron/main.ts` | 新增 `logMain()`（控制台 + 脱敏文件日志）、`getLogsDirectory()`、导出 `openLogsDirectory(logsDir?)`；`bootstrap` 创建 `ElectronFileLogger` 并注入 `BackendManager`；启动窗 `open-logs` 与新 IPC `OPEN_LOGS_DIRECTORY` 均打开真实 `MC_DATA_DIR/logs`（原来是数据目录）；`console.error` 关键路径改走 `logMain` |
| `frontend/electron/types.ts` | 新增 `OpenLogsDirectoryResult`、`CopilotBridgeApi.openLogsDirectory?`、IPC 通道 `OPEN_LOGS_DIRECTORY` |
| `frontend/electron/preload.ts` | 内联同名通道并暴露 `openLogsDirectory`（沙箱 preload 零相对运行时导入，由 `preloadSandbox.test.ts` 校验） |
| `frontend/src/services/apiClient.ts` | 新增 `exportDiagnosticsBundle()`：经 `downloadExportFile` 带 `X-MC-Token` 请求 `GET /api/v1/diagnostics/export`，返回 `{ blob, filename, contentType }`；文件名优先 `Content-Disposition`，缺失时兜底 `meeting-copilot-diagnostics-YYYY-MM-DD.zip`（本机日期） |
| `frontend/src/pages/SettingsPage.tsx` | 「系统诊断与安全」新增卡片「运行日志与诊断包」：`open-logs-dir-btn`（打开日志目录）、`export-diagnostics-btn`（导出诊断包）、`export-diagnostics-status`（成功 / 失败可读提示）；blob 经 `a[download]` 触发下载（Electron 弹出保存对话框）；新增局部桥接类型与错误文案函数 |
| `frontend/tests/wave18FileLogger.test.ts`（新增） | 9 项：文件日志写入 / 脱敏 / 按天滚动 / 7 天保留 / 50 MB 上限 / 禁用与失败软化 / `BackendManager` 文件日志 + 环形日志 |
| `frontend/tests/wave18OpenLogsIpc.test.ts`（新增） | 5 项：`openLogsDirectory` 打开真实日志目录、OS 拒绝 / 抛错 / 未初始化、IPC 注册 |
| `frontend/tests/wave18DiagnosticsUi.test.tsx`（新增） | 6 项：带 Token 下载并提示文件名 + 客户端版本、兜底文件名、401 / 404 / 500 / 网络失败、打开日志目录、引擎未就绪时禁用 |

未触碰 `frontend/electron/{secretStore,settingsTransfer,systemProxy}.ts`、`backend/**`、其他 Worker 的文件。

## 2. 行为要点

- **落盘**：`<MC_DATA_DIR>/logs/electron-YYYY-MM-DD.log`（本机日期），追加写；每次换日与每小时清理一次：删除早于「今天 − 6 天」的 `electron-*.log`，再按最旧优先删到总量 ≤ 50 MB；活跃文件达到上限后丢弃新行（`dropped` 计数），保证总量不超限。`backend-*.log` 等其它文件不受影响。
- **脱敏**：每行先替换运行期 Token 与显式传入的密钥字面量，再过 `sanitizeLogSnippet`，最后截断到 2048 字符；换行被压平为单行。
- **环形日志**：保留（80 行上限），文件日志为附加能力；`MC_LOG_FILE_ENABLED=false` 时 Electron 侧同样不落盘（与后端同名开关）。
- **失败软化**：日志目录只读 / 写满时自动关闭文件日志，仅保留内存环形日志，主进程不受影响。
- **打开日志目录**：启动窗与设置页统一走 `openLogsDirectory()`（`mkdir -p` 后 `shell.openPath`），返回 `{opened, path, error?}`。
- **导出诊断包**：成功提示「诊断包已开始下载：<文件名>（客户端 v<版本>），请在保存对话框中确认保存位置」；401 → 鉴权提示，404 → 「当前本地引擎版本尚未提供诊断包导出接口」，网络错误 → 「未能连接本地引擎」，其余 → 后端 message。

## 3. Acceptance Criteria 对照

| AC | 结论 | 证据 |
|---|---|---|
| AC-1 主进程日志按天落盘且不含 Token / 密钥；环形日志保留 | 满足 | `wave18FileLogger.test.ts`：`writes sanitized lines …`、`rolls to a new file …`、`keeps 7 days …`、`enforces the total size cap …`、`mirrors sanitized backend stdout/stderr … and keeps the ring buffer`（断言文件内容不含 Token / `sk-…` / Basic 凭据 / 代理密码） |
| AC-2 「打开日志目录」打开 `logs/` | 满足 | `wave18OpenLogsIpc.test.ts`：`creates and opens the real logs directory (not the data directory)`（断言 `shell.openPath` 入参为 `…\logs`） |
| AC-3 「导出诊断包」下载 zip 并提示文件名（含日期与版本）；401 / 失败有可读错误 | 满足 | `wave18DiagnosticsUi.test.tsx`：`downloads the diagnostics zip with the auth token and shows filename + client version`、`shows a readable error on 401 …`、`… on 404 / 500 / network failure` |
| AC-4 渲染层不直接导入 `electron` / `fs` / `child_process`；既有 `data-testid` 不变，前端全量测试通过 | 满足 | `python tools/check-architecture.py` → `NO_RENDERER_NODE_IMPORT` 0 违规；全量 57 files / 297 passed |

## 4. 真实命令与结果（2026-12-14，workdir `F:\chongwu\wt-wave-18\frontend`，本 worktree 本地 node_modules）

| 命令 | 结果 |
|---|---|
| `npx vitest run tests/wave18FileLogger.test.ts tests/wave18OpenLogsIpc.test.ts tests/wave18DiagnosticsUi.test.tsx tests/preloadSandbox.test.ts tests/backendManager.test.ts tests/wave16ExportPdfIpc.test.ts` | **6 files / 40 passed**（exit 0） |
| `npm --prefix frontend run typecheck` | **PASS**（exit 0） |
| `npm --prefix frontend test` | **57 files / 297 passed**（exit 0，含三个 Issue 全部新增测试） |
| `npm --prefix frontend run build` | **PASS**（exit 0） |
| `python tools/check-architecture.py` | **Architecture gate PASSED**（5 rules，0 violations） |

## 5. Mock / Real 边界

- **Real**：文件日志写入、滚动、保留与上限在真实临时目录 + 真实 `node:fs` 上验证；`BackendManager` 用真实 `ElectronFileLogger` 验证。
- **Mock**：`electron` 模块（`shell.openPath` / `ipcMain` / `dialog`）为 mock；诊断包导出用 mock `fetch`（zip 字节 + 响应头），401 / 404 / 500 / 网络错误均为构造响应。
- **NOT_EXECUTED**：真实 Electron 进程内打开资源管理器、真实保存对话框；与 `M18-BE-001` 真实后端接口的端到端联调（后端已在本 worktree 实现，前端未起真实后端验证）。

## 6. 遗留与风险

1. `frontend/src/types/bridge.ts` 不在本 Issue 的 Allowed Modules 内，渲染层对 `openLogsDirectory`（及 FE-003 的更新方法）用 `SettingsPage.tsx` 内的局部类型扩展声明；建议后续统一同步到 `bridge.ts`。
2. 诊断包以 `a[download]` blob 方式下载：Electron 默认弹保存对话框，但前端拿不到最终保存路径，成功文案为「已开始下载 + 文件名 + 客户端版本」。若后续需要「已保存到 …」需新增主进程保存 IPC。
3. 50 MB 上限仅作用于 `electron-*.log`；后端日志由 `M18-BE-001` 自行限额。两者同目录，诊断包体积由后端打包逻辑决定。
4. 主进程日志会镜像后端子进程 stdout/stderr（与内存环形日志一致），与后端自身日志存在重复内容；后端日志量大时 Electron 日志也会增长（受 50 MB 上限保护）。
5. 日志目录不可写时静默关闭文件日志（控制台 warn 一次），不自动重试；下次启动会重新尝试。
6. 启动窗 `open-logs` 动作与 IPC 共用 `openLogsDirectory()`，单测覆盖的是该函数与 IPC 注册，启动窗动作本身未做端到端验证。
7. 后端 `MC_LOG_FILE_ENABLED=false` 时诊断包不含 `logs/`（w18-be001 裁决），设置页文案已按「关闭文件日志时不带日志」表述。
