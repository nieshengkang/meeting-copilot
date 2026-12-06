# Wave 15 研发计划（启动加载体验 × 首次加载页面 × 全局 Loading 与骨架屏体系）

- **状态**：`DONE`（2026-12-06 `M15-UX-001 ~ QA-001` 及 Figma Screen N/O/P 1:1 视觉复核全部完成，已通过 PR `#93` 经人工 CTO 批准合入 `develop`）
- **基线版本**：`v1.7.1`（`main = develop = 77b3f62`，52 个历史 Issue 全绿收口，`OD-001 ~ OD-029` 全部关闭）
- **上位依据**：[18-Wave15-启动加载与首次进入体验升级增量裁决-v1.0.md](../docs/01-prd/18-Wave15-启动加载与首次进入体验升级增量裁决-v1.0.md) · `/ui-ux-pro-max` 桌面端 UX 准则
- **视觉母本（Figma · 待 CTO 评审）**：
  - 页面总览：[🎨 Wave 15 启动加载与首次引导 (N ~ P)](https://www.figma.com/design/84iYANWc1KyiFAMAo1ToSP?node-id=75-131)
  - [Screen N · 桌面启动加载页（Splash 520×340 浅/暗 × 4 真实态）](https://www.figma.com/design/84iYANWc1KyiFAMAo1ToSP?node-id=75-132)
  - [Screen O · 首次加载沉浸式欢迎引导页与工作台空态准备清单](https://www.figma.com/design/84iYANWc1KyiFAMAo1ToSP?node-id=77-139)
  - [Screen P · 全局统一 Loading 与骨架屏体系（4 级等待策略 × 5 大场景）](https://www.figma.com/design/84iYANWc1KyiFAMAo1ToSP?node-id=79-153)
  - 复用组件（`🧩 Components`）：[Wave 15 Loading & First-Launch Components](https://www.figma.com/design/84iYANWc1KyiFAMAo1ToSP?node-id=74-131)（`BrandEmblem` `74:135` · `BootStageRow` `74:168` · `LoadingTierBadge` `74:183` · `SkeletonPrimitive` `74:197` · `FirstLaunchChecklistItem` `74:200`）
- **契约与后端影响**：**零后端改动、零 API/WS CCR、零 SQLite Schema 迁移**（保持 `SCHEMA_VERSION = 6`）

---

## 1. 本波做什么 / 明确不做什么

### In Scope
1. **Figma 视觉定稿先行（`M15-UX-001`）**：
   - 在既有 Figma 文件新建 `🎨 Wave 15 启动加载与首次引导 (N ~ P)` 页面并补充 `🧩 Components` 复用组件；
   - 输出 **Screen N**（桌面启动加载窗 Splash 浅/暗 × 4 真实态）、**Screen O**（首次加载沉浸式欢迎页 + 工作台首次准备清单，浅/暗双主题）、**Screen P**（全局统一 Loading 与骨架屏体系，覆盖 5 大高频业务场景）。
2. **桌面启动加载窗重构（`M15-FE-001`）**：
   - 按 Screen N 1:1 重构 `frontend/public/splash.html`（严守 `default-src 'none'; style-src 'unsafe-inline';` 零脚本/零外链 CSP，纯内联 SVG + CSS，暗色文案对比度 `≥ 4.5:1`，单核克制动效 + `prefers-reduced-motion`）；
   - 受控调整 `frontend/electron/{main.ts,splashPreload.ts,windowChrome.ts,types.ts}`：尺寸优化（`520×340`）、读取用户上次选定主题防闪屏、展示 4 真实启动阶段步进、超 `4s` 慢启动诚实预热提示、启动失败直接提供「重试启动 / 打开日志目录 / 仍进入界面」。
3. **全局统一骨架屏与分层 Loading 体系（`M15-FE-002`）**：
   - 按 Screen P 建立 `frontend/src/components/ui/Skeleton.tsx` 与分层加载原语（`<300ms` 无闪烁 / `300ms~2s` 等比例骨架屏防 CLS / `>2s` 阶段条与 AI 流式思考态，`aria-busy` 无障碍完备）；
   - 消除主窗口首次连接本地核心时的空白闪动；替换知识库、历史纪要、用量洞察、实时会议与系统设置中的裸露 `Loader2` 加载态。
4. **首次加载页面与初次进入引导升级（`M15-FE-003`）**：
   - 按 Screen O 落地全工作区级沉浸式首次欢迎页（集成豆包/百炼主力配置直达、首批 PRD 导入与一键跳过），消除旧版「空工作台闪动 + 双弹窗连炸」；
   - 保留版本升级自动弹出 6 页 `ProductTourModal` 与帮助中心随时重看，新增会议页空态温和准备清单（绝不拦截空知识库开会），100% 保留既有 `data-testid` 契约。
5. **全量门禁回归与验收归档（`M15-QA-001`）**：
   - 补齐 `windowChromeAndSplash.test.tsx`、首次引导状态机、Skeleton 无障碍与主题切换测试；
   - 执行全量门禁（架构 5/5、`tools`、FE `typecheck/test/build`、BE + E2E 0 skip、PyInstaller 冻结冒烟）与视觉对照验收，归档至 `planning/progress/<date>/wave-15-loading-first-launch/ACCEPTANCE_REPORT.md`。

### Out of Scope（严禁越界）
- 不修改任何 `backend/**` 文件，不新增 REST/WS 字段，不升 `SCHEMA_VERSION`；
- 不触碰 `frontend/electron/{secretStore,backendManager,settingsTransfer,systemProxy}.ts` 安全红线；
- 不引入 Lottie / GSAP 等重型动画运行时依赖；
- 不做强制不可跳过的线性新手教程，不恢复 360° 悬浮圆盘，不误提交 `design-system/`。

---

## 2. 任务队列（两阶段门禁）

| Issue | 阶段 / 角色 | 优先级 | 状态 | Allowed Modules | 依赖 | 核心交付物 |
|---|---|---|---|---|---|---|
| `M15-UX-001` | 阶段一 · Design/主控 | P0 | `DONE` | Figma `84iYANWc1KyiFAMAo1ToSP`（新页 + Components）、`planning/` 与增量裁决文档 | `OD-024 ~ 029` | Screen N (`75:132`) / O (`77:139`) / P (`79:153`) 高保真 UI 稿 + 5 组复用组件 (`74:131`) 已获 CTO 视觉确认通过 |
| `M15-FE-001` | 阶段二 · Frontend/壳层 | P0 | `DONE` | `frontend/public/splash.html`、`frontend/electron/{main.ts,splashPreload.ts,windowChrome.ts,windowPrefs.ts,types.ts}` | Screen N 获批 + CTO 批准开工 | 已合入 `develop`（PR `#93`）：1:1 启动加载窗（`520×340` 浅/暗用户主题记忆、4 真实节点、>4s 慢启安抚、失败重试/看日志、零脚本 CSP） |
| `M15-FE-002` | 阶段二 · Frontend | P0 | `DONE` | `frontend/src/components/ui/{Skeleton.tsx,index.ts}`、`frontend/src/index.css`、`frontend/src/App.tsx`、各页 Loading 槽位 | Screen P 获批 + `M15-FE-001` | 已合入 `develop`（PR `#93`）：12 个 `aria-busy` 骨架原语、26/46/28 主壳层首屏防闪过渡、全应用 5 场景 1:1 视觉对齐与裸转圈替换 |
| `M15-FE-003` | 阶段二 · Frontend | P0 | `DONE` | `frontend/src/App.tsx`、`frontend/src/components/{FirstLaunchWelcome,OnboardingModal,Sidebar,BottomStatusBar}.tsx`、`frontend/src/pages/MeetingPage.tsx`、`frontend/src/stores/themeStore.ts` | Screen O 获批 + `M15-FE-002` | 已合入 `develop`（PR `#93`）：Screen O1/O2 侧栏/顶栏/底栏与沉浸式首次欢迎页 1:1 还原 + 消除双弹窗连弹 + O3 层次化准备清单 + 豆包文案同步 |
| `M15-QA-001` | 阶段二 · QA | P0 | `DONE` | `frontend/tests/wave15LoadingAndFirstLaunch.test.tsx`、`planning/progress/2026-12-06/wave-15-loading-first-launch/**` | `M15-FE-001 ~ 003` | 已合入 `develop`（PR `#93`）：新增 13 项专项测试 + 全仓门禁与 1440×900 视觉对照全绿 + [验收报告](progress/2026-12-06/wave-15-loading-first-launch/ACCEPTANCE_REPORT.md) |

**专题开发分支（阶段二获批后创建）**：`feat/wave-15-loading-and-first-launch-ui`

---

## 3. 质量门禁（Definition of Done）
1. **阶段一（设计门禁）**：Figma Screen N / O / P 与新组件完整复用既有浅/暗变量与样式、逐帧截图检查零重叠/零裁切/对比度达标，经人工 CTO 视觉评审批准；
2. **阶段二（研发门禁）**：`python tools/check-architecture.py`（5/5 0 违规）、`tools` 单测、FE `typecheck / test / build`、`pytest backend/tests`、`pytest e2e`（0 skip）与 PyInstaller 冻结冒烟全绿；
3. **隐私与安全核查**：`splash.html` 维持 `script-src 'none'` 且无外链资源；`secretStore` / `backendManager` 零修改；验收报告如实区分自动化与真机桌面实测边界。
