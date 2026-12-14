# M18-FE-003 自动更新（electron-updater / generic provider）— 任务报告（未 commit / push）

- **Worktree / 分支**：`F:\chongwu\wt-wave-18` / `feat/wave-18-observability-recluster-update`（基线 `develop` `9e96ea9`；**未 commit / push**）
- **日期**：2026-12-14
- **依赖**：`OD-041`（更新源托管，实现按可配置地址先行）；发布资产与签名由 `M18-OPS-001` 负责（w18-ops 已在 `scripts/build-win-installer.ps1` 侧落地 `--config.publish.url` 注入与 `--publish never`）。
- **能力选择**：Electron + React 编码；技能目录与 MCP 中无匹配项，按 DIY 执行。

## 1. 改动清单

| 文件 | 改动 |
|---|---|
| `frontend/package.json` | `dependencies` 新增 `electron-updater: ^6.8.11`（`npm install electron-updater --save`） |
| `frontend/package-lock.json` | 新增 8 个包条目：`electron-updater@6.8.11`、其嵌套 `fs-extra@10.1.0` / `jsonfile@6.2.1` / `semver@7.7.4` / `universalify@2.0.1`，以及 `lodash.escaperegexp@4.1.2` / `lodash.isequal@4.5.0` / `tiny-typed-emitter@2.1.0`；另有 8 行 `"dev": true` 移除（`builder-util-runtime` / `js-yaml` / `lazy-val` 等原先仅被 electron-builder 开发依赖引用，现在同时是生产依赖）。**既有依赖版本未发生升级**（diff 中无版本号变更行） |
| `frontend/electron-builder.yml` | 新增 `publish: { provider: generic, url: "" }`（空 URL = 未配置，fail-closed）；移除 `files` 中的 `"!node_modules/**/*"`（否则生产依赖 `electron-updater` 不会进 asar）；注释写明构建期注入方式；`win.artifactName` 保持不变 |
| `frontend/electron/updater.ts`（新增） | `normalizeUpdateFeedUrl` / `parseAppUpdateYmlUrl` / `resolveUpdateFeedUrl` / `formatUpdateError` / `AppUpdater`（状态机、定时调度、下载进度、安装确认、会议中推迟、错误映射）；只依赖注入的 `autoUpdater` 结构化接口 |
| `frontend/electron/types.ts` | 新增 IPC 通道 `GET_UPDATE_STATE` / `CHECK_FOR_UPDATES` / `INSTALL_UPDATE_NOW` / `DEFER_UPDATE_INSTALL` / `UPDATE_STATE_CHANGED`；`CopilotBridgeApi` 新增 `getUpdateState?` / `checkForUpdates?` / `installUpdateNow?` / `deferUpdateInstall?` / `onUpdateStateChange?`；转出 `UpdatePhase` / `UpdateStateSnapshot` / `InstallDecision` |
| `frontend/electron/preload.ts` | 内联同名通道并暴露上述 5 个方法 |
| `frontend/electron/main.ts` | `initAppUpdater()`（惰性 `require('electron-updater')`，注入 feed 解析 / 版本 / 会议状态 / 原生安装确认对话框 / `logMain`）；`bootstrap` 末尾启动；IPC 处理；`UPDATE_MEETING_TRAY_STATE` 后调用 `notifyMeetingStateChanged()`；`before-quit` 停止定时器；状态变化广播到渲染层 |
| `frontend/src/pages/SettingsPage.tsx` | 「系统诊断与安全」新增卡片「客户端更新」：`check-update-btn`、`update-status-text`、`update-download-progress`、`install-update-now-btn`、`install-update-later-btn`、`update-install-deferred` / `update-install-on-quit`；订阅主进程状态推送 |
| `frontend/tests/wave18Updater.test.ts`（新增） | 14 项：feed 解析、**未配置**、**检查**、**下载 / 安装**、**错误** 四条路径（mock `electron-updater`） |
| `frontend/tests/wave18UpdateUi.test.tsx`（新增） | 6 项：未配置、已是最新、状态推送（发现新版本 → 下载中 xx% → 下载完成）、检查失败、会议中推迟、非桌面端禁用 |

未触碰 `frontend/electron/{secretStore,settingsTransfer,systemProxy}.ts`、`backend/**`、其他 Worker 的文件。

## 2. 行为要点

- **更新源解析**：`process.env.MC_UPDATE_URL` → 打包内 `resources/app-update.yml` 的 `url` → 未配置。只接受 `https`（以及本机回环的明文 `http`，便于本地联调），去掉末尾 `/`。
- **未配置**：`AppUpdater.start()` 立即返回 `phase: 'disabled'`，不注册定时器、不调用 `setFeedURL` / `checkForUpdates` / `on` / `logger`；设置页「检查更新」同样零请求。
- **调度**：启动后 30 秒静默检查一次，之后每 4 小时一次；`autoDownload = true`（后台下载），`autoInstallOnAppQuit = false`、`autoRunAppAfterInstall = true`。
- **SHA512**：`latest.yml` 的 SHA512 校验由 `electron-updater` 内部执行，`update-downloaded` 之后才进入 `downloaded` 状态；校验失败会走 `error` 事件并映射为「安装包 SHA512 校验未通过，已丢弃本次更新」。
- **安装确认**：下载完成弹原生对话框「立即重启安装」/「重启后安装」。前者 `quitAndInstall(false, true)`；后者置 `autoInstallOnAppQuit = true`（下次正常退出时安装）。无任何静默安装路径。
- **会议保护**：`meetingTrayState` 为 `listening` / `paused` 时不弹安装提示（`installDeferred = true`），`installNow()` 直接返回 `false`；会议结束后由 `notifyMeetingStateChanged()` 补弹一次。
- **状态文案**（设置页直接展示）：未配置更新源，自动更新已关闭 / 尚未检查更新 / 正在检查更新… / 发现新版本 vX，正在后台下载 / 已是最新（vX）/ 下载中 xx% / 下载完成：vX / 检查失败：<可读原因>。
- **无 Token**：generic provider 不配置任何 `requestHeaders` / Token；electron-updater 日志经 `logMain` 进入脱敏文件日志。
- **无签名**：沿用 `electron-updater` 默认（无 `publisherName` 时跳过签名校验），启动时记录日志；签名就绪后验签自动生效。

## 3. Acceptance Criteria 对照

| AC | 结论 | 证据 |
|---|---|---|
| AC-1 未配置 `MC_UPDATE_URL` 时不产生任何更新请求 | 满足 | `wave18Updater.test.ts` → `AppUpdater — unconfigured feed`：`never touches electron-updater and never issues a request`（`setFeedURL` / `on` / `checkForUpdates` / 定时器均未触发）；`wave18UpdateUi.test.tsx` → `shows the unconfigured state …` |
| AC-2 配置更新源后可解析 `latest.yml`、比较版本、下载并校验 SHA512；状态在设置页可见 | 满足（真实下载 / 校验为 NOT_EXECUTED） | `AppUpdater — check path`（generic feed、30s + 4h、已是最新 / 发现新版本）、`download & install path`（下载进度、下载完成）；`wave18UpdateUi.test.tsx` → `follows main-process state pushes …` |
| AC-3 下载完成后提供「立即重启安装」与「稍后」；取消 / 失败有可读提示且不影响正在进行的会议 | 满足 | `installs immediately only after the user confirms`、`installs on the next restart …`、`defers the install prompt while a meeting is in progress …`、`error path`（含 SHA512 失败）；UI `shows 检查失败 …`、`does not offer an immediate restart while a meeting is in progress` |
| AC-4 渲染层不直接导入 `electron`；主进程单测覆盖检查 / 下载 / 错误 / 未配置四条路径 | 满足 | `python tools/check-architecture.py` → `NO_RENDERER_NODE_IMPORT` 0 违规；`wave18Updater.test.ts` 14 项 |

## 4. 真实命令与结果（2026-12-14，workdir `F:\chongwu\wt-wave-18\frontend`）

| 命令 | 结果 |
|---|---|
| `npm install electron-updater --save` | `added 594 packages`（本 worktree 本地 node_modules；见 §6.1） |
| `npx vitest run tests/wave18Updater.test.ts tests/wave18UpdateUi.test.tsx tests/preloadSandbox.test.ts tests/wave18OpenLogsIpc.test.ts tests/wave16ExportPdfIpc.test.ts` | **5 files / 33 passed**（exit 0） |
| `npm --prefix frontend run typecheck` | **PASS**（exit 0） |
| `npm --prefix frontend test` | **57 files / 297 passed**（exit 0） |
| `npm --prefix frontend run build` | **PASS**（exit 0；`dist-electron/updater.js` 已产出，`updater.js` 仅 `require('node:fs' / 'node:path')`，`main.js` 内 `require('electron-updater')` 为惰性加载） |
| `python tools/check-architecture.py` | **Architecture gate PASSED**（5 rules，0 violations） |
| 只读校验脚本（`app-builder-lib` 的 `validateConfiguration` + `getNodeModuleFileMatcher`，临时脚本位于 `%TEMP%`） | `CONFIG_VALID publish={"provider":"generic","url":""} files=["dist/**/*","dist-electron/**/*","package.json"]`；node 模块匹配器：改动后 `patterns=[]`（默认收集全部生产依赖，`electron-updater` 等 INCLUDED），改动前 `patterns=["**/*","!node_modules/**/*"]`（全部 EXCLUDED） |

## 5. Mock / Real 边界

- **Mock**：`electron-updater`（`vi.mock` 提供 fake `autoUpdater`：`on` / `setFeedURL` / `checkForUpdates` / `quitAndInstall` / 事件触发）；`electron`（`dialog.showMessageBox` / `ipcMain` / `BrowserWindow`）在主进程测试中为 mock；设置页用 mock 桥接。
- **Real**：`updater.ts` 状态机在真实定时器（fake timers 推进）与真实 `resolveUpdateFeedUrl`（真实 `app-update.yml` 文本解析）上验证；`electron-builder.yml` 经 electron-builder 26.18.0 自身 schema 校验通过。
- **NOT_EXECUTED**：真实更新源上的 `latest.yml` 解析 / 版本比较 / 下载 / SHA512 校验 / 安装（依赖 `OD-041` 更新源与 `M18-OPS-001` 发布资产）；真实 NSIS 打包（本 worktree 无 `backend/dist/meeting-copilot-backend`，`extraResources` 源缺失）；签名验签（`OD-042`）；真实 Electron 进程内的安装对话框。

## 6. 环境偏差、遗留与风险

1. **node_modules（主控已裁决保持现状）**：`npm install electron-updater --save` 时 npm 把本 worktree 的 `frontend/node_modules` 目录联接替换为本地真实目录（`npm reify: Removing non-directory …`），并按本 worktree 的 `package-lock.json` 新装 594 个包（约 481 MB）。主仓库 `F:\chongwu\meeting-copilot\frontend\node_modules` 未被改动。本机验证（typecheck / test / build / electron-builder）均使用 **worktree 本地 node_modules**；**主仓库开发环境需执行 `npm install` 才会带上 `electron-updater`**（遗留项）。
2. **构建期注入依赖 `M18-OPS-001`**：`electron-builder.yml` 默认 `url: ""`（禁用）；需由 `scripts/build-win-installer.ps1` 通过 `--config.publish.url="$env:MC_UPDATE_URL"` 注入。未注入时产物 `app-update.yml` 的 `url` 为空，客户端保持禁用。
3. **打包体积**：`files` 去掉 `!node_modules/**/*` 后，`electron-updater` 及其传递依赖会进入 asar（实测匹配器已确认）；体积增量待 `M18-OPS-001` 真实打包核对。
4. **`autoInstallOnAppQuit`** 默认 `false`；仅在用户选择「重启后安装」后置 `true`。强杀进程 / 退出码非 0 时不安装（`electron-updater` 默认）。
5. **会议中**：设置页的「立即重启安装」按钮在 `installDeferred` 时禁用，主进程 `installNow()` 同样拦截（双保险）。
6. **检查状态兜底**：`checkForUpdates()` 若在无任何事件的情况下 resolve，状态回到 `idle`（「检查完成，未获取到更新信息」），避免卡在 `checking` 阻塞后续 4 小时调度。
7. **`frontend/src/types/bridge.ts`** 不在 Allowed Modules 内，渲染层更新相关桥接方法用 `SettingsPage.tsx` 局部类型扩展声明；建议后续统一同步。
8. **明文 http 更新源**仅允许本机回环；远程地址必须是 `https`（风险：更新源被篡改，依赖 HTTPS + SHA512；签名就绪后启用验签）。
9. 依赖版本：`electron-updater@6.8.11`（peer `electron` 兼容当前 `^34.2.0`），与 `electron-builder@26.18.0` 同主版本线。
