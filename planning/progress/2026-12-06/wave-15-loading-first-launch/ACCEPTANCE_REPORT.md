# Wave 15 验收报告（启动加载体验 × 首次加载页面 × 全局 Loading 与骨架屏体系）

- **日期**：2026-12-06
- **专题分支**：`feat/wave-15-loading-and-first-launch-ui`（基于 `develop` `77b3f62` / `v1.7.1`）
- **视觉母本与上位裁决**：
  - Figma 页面：[🎨 Wave 15 启动加载与首次引导 (N ~ P)](https://www.figma.com/design/84iYANWc1KyiFAMAo1ToSP?node-id=75-131)
    - [Screen N · 桌面启动加载页（520×340 浅/暗 × 4 真实态）](https://www.figma.com/design/84iYANWc1KyiFAMAo1ToSP?node-id=75-132)
    - [Screen O · 首次加载沉浸式欢迎引导页与空态准备清单](https://www.figma.com/design/84iYANWc1KyiFAMAo1ToSP?node-id=77-139)
    - [Screen P · 全局统一 Loading 与骨架屏体系](https://www.figma.com/design/84iYANWc1KyiFAMAo1ToSP?node-id=79-153)
    - [Components · Wave 15 复用组件集](https://www.figma.com/design/84iYANWc1KyiFAMAo1ToSP?node-id=74-131)
  - [18-Wave15-启动加载与首次进入体验升级增量裁决-v1.0.md](../../../../docs/01-prd/18-Wave15-启动加载与首次进入体验升级增量裁决-v1.0.md)（`OD-024 ~ OD-029` 全部已批准闭环）
  - [WAVE_15_PLAN.md](../../../WAVE_15_PLAN.md)

---

## 1. 交付范围与实现摘要

| Issue | 角色 | 核心交付 |
|---|---|---|
| `M15-UX-001` | Design/主控 | 在既有 Figma 文件新建 `🎨 Wave 15 启动加载与首次引导 (N ~ P)` 页面与 `🧩 Components` 5 组复用组件（`BrandEmblem` / `BootStageRow` / `LoadingTierBadge` / `SkeletonPrimitive` / `FirstLaunchChecklistItem`），产出 Screen N / O / P 全部纯矢量高保真设计稿并经人工 CTO 视觉确认通过。 |
| `M15-FE-001` | Frontend/壳层 | 1:1 重构 `frontend/public/splash.html`（`520×340` 卡片置于 `560×380` 透明窗、严格保持 `default-src 'none'; style-src 'unsafe-inline';` 零脚本/零外链 CSP、纯内联 `icon-brand-wave` 矢量单核呼吸动效 + `prefers-reduced-motion`、高对比度浅/暗双主题、真实 4 阶段步进与 N4 错误恢复面板）；受控升级 `frontend/electron/{types.ts,windowPrefs.ts,windowChrome.ts,splashPreload.ts,main.ts}`，实现 `desktopPrefs.windowTheme` 持久化防暗启亮闪、超过 `4s` 诚实冷启预热耗时提示（`已用 Xs`）、启动失败暂停交接并在窗内提供「重新启动引擎 / 打开日志目录 / 仍进入界面」闭环（仅接收 `splashWindow.webContents` 来源）。 |
| `M15-FE-002` | Frontend | 在 `frontend/src/index.css` 新增 `.mc-skeleton` 浅/暗微光骨架动画（`prefers-reduced-motion: reduce` 静态降级）；新建 `frontend/src/hooks/useDeferredLoading.ts` 落地 Screen P Tier 1 `< 300ms`（240ms）温切换静默防闪烁；新建 `frontend/src/components/ui/Skeleton.tsx` 沉淀 12 个无障碍 `aria-busy="true"` 骨架原语（含 `UsageKpiSkeletonRow` 4 张 KPI 骨架卡与 P1 三栏标注 + 底部同步态）；在 `App.tsx` 落地 Screen P1 Frame-0 首屏骨架消除空工作台闪烁（失败态自动释放绝不卡死）；补全会议页（`MeetingPage` P2 动态服务商 WASAPI/ASR 握手条 + 「启动中…（禁用防连点）」 + `ExplainCardStream` 流式思考态与建议追问胶囊骨架）、知识库（`DocumentManagerTab` P3 大表/文档解析蓝框阶段进度卡与 Tier 3 耗时秒数 + `DocumentPreviewDrawer` / `GlossaryTab`）、历史纪要（`HistoryPage` 列表、纸张详情与后台 Map-Reduce 生成预览）、用量洞察（`UsageOverviewPage` KPI 骨架 + `DailyUsageTrendCard` 明确标注「骨架占位 · 非真实数值」 + `ProviderCostBreakdownCard`）与设置页（`SettingsPage` 保存中 / 测试连通中 `aria-busy` 忙态按钮）的全部 1:1 对齐。 |
| `M15-FE-003` | Frontend | 新建 `frontend/src/components/FirstLaunchWelcome.tsx`（1:1 还原 Screen O1 Light / O2 Dark 全工作区沉浸式首次欢迎页、同步火山豆包 Seed-ASR 主力推荐、支持真实模型/知识库/WASAPI 探测状态与生产模式隐藏演示入口、100% 保留既有 `onboarding-*` 测试契约）；在 `Sidebar.tsx` 与 `App.tsx` 补齐 Screen O1 左侧栏「欢迎 / 待配」徽标、底部 `帮助中心 & 导览 (F1)` 快捷入口与顶栏「首次启动引导 · Meeting Copilot v1.7.1」文案；实现 `OD-026` 不连弹保护（首次完成/跳过后标记 `tourSeenVersion` 不再紧接着弹出 6 页 `ProductTourModal`，保留版本升级自动导览），并在 `HelpCenterModal`（`F1`）与 `CommandPalette`（`Ctrl+K`）提供「查看首次欢迎引导页」手动重看入口；在 `MeetingPage.tsx` 与 `ExplainCardStream.tsx` 落地 Screen O3 可收起「开会前准备清单」（遵守 `11 号裁决` §1.3 绝不拦截空库开会，严格过滤 `is_mock: true` 音频设备，并在非生产态提供 `试听模拟会议（DEV）` 入口）；更新 `OnboardingModal.tsx` 主按钮为豆包/百炼文案。 |
| `M15-QA-001` | QA | 新增 `frontend/tests/wave15LoadingAndFirstLaunch.test.tsx`（13 项专项用例，覆盖用户主题恢复、真实 4 阶段与慢启动/失败步进、`SplashHandoffCoordinator` 错误恢复/重试/强制进入、`SplashStateBuffer.resetForRetry`、`splash.html` 零脚本零外链 CSP、全应用 10 种 `aria-busy` 骨架屏、`App` Frame-0 首屏骨架与失败释放、Tier 1 `useDeferredLoading` 240ms 防闪烁、`MeetingPage` P2 豆包 ASR 握手条 + `ExplainCardStream` 流式思考/胶囊骨架 + `DocumentManagerTab` P3 大表解析阶段条 + `UsageOverviewPage` P5 KPI 骨架、`FirstLaunchWelcome` O1 侧栏徽标/顶栏文案与豆包/生产护栏、不连弹 6 页导览及版本升级保留、`F1` 手动重看 Screen O 不污染状态、O3 准备清单 Anti-Fake 过滤与 DEV 试听入口）；通过全仓 8 项自动化门禁校验。 |

---

## 2. 边界与零越界核验

- **零后端 / 零 CCR / 零 Schema 迁移**：`backend/**`、`docs/00-ssot/**`、`docs/04-api/**` 修改数为 `0`，保持 `SCHEMA_VERSION = 6`；
- **Electron 安全边界零越界**：未触碰 `secretStore.ts`、`backendManager.ts`、`settingsTransfer.ts`、`systemProxy.ts`；`splash.html` 继续严守 `default-src 'none'; style-src 'unsafe-inline';` 零脚本/零外链 CSP；`splashPreload.ts` 零相对运行时导入（`sandbox: true` 安全）；
- **未跟踪目录零污染**：未提交工作区外部目录 `design-system/`；
- **架构门禁零违规**：`NO_RENDERER_NODE_IMPORT`（70 文件）等 5/5 规则全部 0 违规。

---

## 3. 质量门禁与真实运行结果

| 检查项 | 精确命令 | 真实结果 |
|---|---|---|
| 静态架构门禁 | `python tools/check-architecture.py` | **PASSED**：5/5 规则（`NO_RENDERER_NODE_IMPORT` 70 文件），0 skipped，0 违规 |
| 门禁正反例单测 | `python -m unittest discover -s tools -p "test_*.py" -v` | **PASSED**：10/10 OK（`2.010s`） |
| 前端类型检查 | `npm --prefix frontend run typecheck` | **PASSED**：`tsconfig.json` + `tsconfig.electron.json` 0 error |
| 前端全量单测 | `npm --prefix frontend test` | **PASSED**：**44 files / 204 passed, 0 skipped**（含新增 `wave15LoadingAndFirstLaunch.test.tsx` 13 项，`49.54s`） |
| 前端生产构建 | `npm --prefix frontend run build` | **PASSED**：Vite `1777 modules`（`8.51s`）+ Electron `tsc` 0 error |
| 后端单元测试与 API 契约 | `backend\.venv\Scripts\python.exe -m pytest backend\tests -q` | **PASSED**：**274 passed, 0 skipped**（`50.22s`） |
| 跨进程 E2E 冒烟 | `backend\.venv\Scripts\python.exe -m pytest e2e -q` | **PASSED**：**27 passed, 0 skipped**（`91.83s`） |
| PyInstaller 冻结后端真冒烟 | `backend\.venv\Scripts\python.exe scripts\smoke_frozen_backend.py backend\dist\meeting-copilot-backend\meeting-copilot-backend.exe` | **PASSED**：**11/11 PASS**（`server.ready in 3.92s`） |

---

## 4. Anti-Fake 边界声明（Automated vs Desktop Real Runtime）

- **已真实执行的验证**：
  - 全部 204 项前端/Electron 壳层单测、274 项后端单测、27 项真实跨进程 E2E 冒烟、11 项冻结后端冒烟、Vite/Electron 完整编译产物构建与静态架构门禁；
  - `splash.html` 零脚本零外链 CSP 与 `splashPreload.ts` 沙盒无相对导入守卫校验。
- **未在自动化测试中执行的部分（如实标注为“未执行”）**：
  - **Windows 桌面 Electron 实机窗口视觉与冷启动动画巡检**：尚未以真实双击 `start-desktop.bat` / 打包 NSIS 安装包方式在 Windows 桌面目视体验全新 `520×340` 启动窗（浅/暗主题记忆、慢启动 4s 切态、首次欢迎页与骨架过渡）。建议人工 CTO 在批准合并 `develop` 前先通过 `start-desktop.bat` 实机抽查体验。

---

## 5. 回滚方案

- 本波为纯前端与 Electron 窗口壳层改动，零数据库迁移、零后端契约变更、零密钥存储格式变更；
- 若实机验收发现需回退，直接放弃分支或 `git revert` 对应提交即可无损退回 `v1.7.1` 基线。
