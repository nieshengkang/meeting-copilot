# Wave 13 研发计划（前端视觉焕新：飞书 × Granola 极简办公风与暗黑磨砂 HUD 对齐）

- **状态**：`READY_FOR_REVIEW`（2026-12-05 已在 `feat/wave-13-ui-visual-refresh` 完成 `M13-FE-001 ~ 003` 与 `M13-QA-001` 全部实现与全量门禁自测，等待人工 CTO 桌面视觉抽查并独立审批合并 `develop`）
- **基线版本**：`v1.6.0`（`develop` `c47fea9` / `main` 已同步发布 `v1.6.0`，44 个历史 Issue 全绿收口）
- **视觉母本**：Figma [Meeting Copilot — UI 概念稿 (Wave 13)](https://www.figma.com/design/84iYANWc1KyiFAMAo1ToSP)（A ~ K 共 11 块全量展板 + 45 个浅/暗语义变量 + 7 组复用组件），并严格遵守 [12-Wave8-交互重设计P0增量裁决-v1.0.md](../docs/01-prd/12-Wave8-交互重设计P0增量裁决-v1.0.md) 与 [02-企业级UI设计规范-v1.1.md](../docs/02-architecture/02-企业级UI设计规范-v1.1.md)
- **已批准裁决**：`OD-015`（纯前端零后端/零 CCR）、`OD-016`（以 Wave 8 顶栏主控 + Figma A~K 为唯一视觉依据，绝不恢复 360° 圆盘）、`OD-017`（单一专题分支 `feat/wave-13-ui-visual-refresh` 分阶段提交，100% 保留既有 `data-testid` 契约）
- **核心目标**：在不修改后端 API Contract、不改动 SQLite Schema、不触碰 Electron 主进程安全边界的前提下，将 `Meeting Copilot` 全部高频页面、悬浮窗三态与安全弹窗系统性升级至「飞书 × Granola 极简浅色办公风 + 暗黑磨砂 HUD」水准，提升会中余光扫读效率与桌面产品质感。

---

## 1. 本波做什么 / 明确不做什么

### In Scope
1. **设计令牌、排版动效与全局壳层升级（`M13-FE-001`）**：
   - 补齐 `--bg-callout`、说话人低饱和语义色板（浅/暗双主题）、卡片入场与流式微动效（严格遵守 `prefers-reduced-motion`）；
   - 升级字体栈（`Inter, "PingFang SC", "Microsoft YaHei UI", system-ui, sans-serif`）与正文行高舒适度；
   - 修复 `BottomStatusBar.tsx` 遗漏 `volcengine` 友好中文映射（消除底栏裸露 `volcengine (seedasr_twopass)`），补齐热词计数状态摘要；
   - 精修 `Sidebar.tsx`、`TopStatusBar.tsx` 与 `CommandPalette.tsx` 视觉层级。
2. **实时会议主工作台与防共享隐身悬浮窗焕新（`M13-FE-002`）**：
   - `MeetingPage.tsx` 桌面默认三栏比例由 `30% / 40% / 30%` 升级为非对称主次比例 **`26% / 46% / 28%`**（保持用户可自由拖拽与小屏兼容）；
   - `ExplainCardStream.tsx` 彻底去套娃与去 Emoji：将 4 个区块的嵌套灰底盒改为 Granola 留白排版 + `16px` Lucide 线性图标 + **`14px / 24px`** 正文 +「和以往需求的关系」单一 `3px` 品牌蓝左竖线浅蓝 Callout + 圆润出处胶囊；
   - `TranscriptPanel.tsx` 升级说话人低饱和色点/柔和标签体系与「定稿黑字 vs 二遍精修未定稿灰字」视觉对比；
   - `RightContextPanel.tsx` 优化追问气泡、原文高亮块与吸底输入框焦点环；
   - `FloatingOverlayView.tsx` 升级浅/暗双主题毛玻璃 HUD（`backdrop-blur-md` + 多层轻阴影）、折叠胶囊微声波 + 绿盾徽标、标准单卡余光扫读排版与快问抽屉上滑抓手条。
3. **知识库、历史纪要、设置、用量与高频弹窗视觉统一（`M13-FE-003`）**：
   - `KnowledgeBasePage`（及 `DocumentManagerTab` / `DocumentPreviewDrawer` / `GlossaryTab` / `SearchTestTab`）：强化 7 格式徽标层次、大表切块「表头复写」提示视觉与检索得分卡；
   - `HistoryPage`：将纪要阅读区打磨为 Granola 居中留白文档纸张质感与清晰区块层级；
   - `SettingsPage`（及 `NetworkSettingsPanel` / `GlobalShortcutsCard`）：火山豆包主力推荐卡柔和蓝框高亮、动态热词浅蓝卡片、网络诊断绿条与快捷键冲突红框（不重写 3,161 行状态模型）；
   - `UsageOverviewPage`：按既有真实后端字段精修 KPI 卡片、占比进度条与透明披露（严守 Anti-Fake 红线，不虚构 7 日假图表）；
   - 统一 `ProductTourModal`、`OnboardingModal`、`PrivacyConsentModal`、`SettingsTransferModals` 的头部徽标、圆角、留白与单主 CTA 层次。
4. **全量质量门禁回归与视觉验收归档（`M13-QA-001`）**：
   - 新增/更新 `BottomStatusBar`、`ExplainCardStream`、`FloatingOverlayView` 等前端单测；
   - 运行全量门禁：`check-architecture.py`、`tools` 单测、`frontend typecheck / test / build`、`pytest backend/tests` 与 `pytest e2e`（0 skip）；
   - 验收证据归档至 `planning/progress/2026-12-05/wave-13-ui-visual-refresh/ACCEPTANCE_REPORT.md`。

### Out of Scope（严禁越界）
- 不修改任何后端文件（`backend/**` 零改动），不改 REST / WebSocket 契约与 SQLite Schema；
- 不新增虚构的「7 日用量趋势图」或「按服务商拆分假账单」（留待后续 CCR 扩后端接口）；
- 不恢复已被 Wave 8 正式废除的 360° 悬浮圆盘；
- 不修改 `docs/00-ssot/**`、`docs/04-api/**`、`frontend/electron/**`；
- 不对 `SettingsPage.tsx` 做高风险状态层大拆解重写。

---

## 2. 任务拆分与模块所有权

| Issue | 角色 | 优先级 | 允许修改目录 / 文件 | 依赖 | 核心交付物 |
|---|---|---|---|---|---|
| `M13-FE-001` | Frontend | P0 | `frontend/src/index.css`, `frontend/tailwind.config.js`, `frontend/src/components/{Sidebar,TopStatusBar,BottomStatusBar,CommandPalette}.tsx`, `frontend/src/components/ui/**` | CTO 批准 | 语义令牌/动效/字体升级、修复底栏 `volcengine` 英文裸露、全局壳层与命令面板视觉焕新 |
| `M13-FE-002` | Frontend | P0 | `frontend/src/pages/MeetingPage.tsx`, `frontend/src/components/meeting/**` | `M13-FE-001` | `26/46/28` 非对称主控工作台、去套娃/去 Emoji 14px 人话解释卡、转写精修层次与磨砂三态悬浮窗 HUD |
| `M13-FE-003` | Frontend | P0 | `frontend/src/pages/{KnowledgeBasePage,HistoryPage,SettingsPage,UsageOverviewPage}.tsx`, `frontend/src/components/{kb,settings,help,OnboardingModal}.tsx` | `M13-FE-001` | 知识库/历史纪要/设置/用量页与全套高频弹窗视觉统一 |
| `M13-QA-001` | QA | P0 | `frontend/tests/**`, `planning/progress/2026-12-05/wave-13-ui-visual-refresh/**` | `M13-FE-001~003` | 新增单测覆盖 + 架构/类型/Vitest/构建/E2E 全量门禁复核与验收报告归档 |

---

## 3. 质量门禁（Definition of Done）
1. 架构静态门禁：`python tools/check-architecture.py`（5/5 规则，0 违规）与 `python -m unittest discover -s tools -p "test_*.py" -v` 全绿；
2. 前端检查：`npm --prefix frontend run typecheck && npm --prefix frontend test && npm --prefix frontend run build` 全绿；
3. 后端与跨进程契约回归：`backend\.venv\Scripts\python.exe -m pytest backend\tests -q` 与 `backend\.venv\Scripts\python.exe -m pytest e2e -q` 全绿（0 skip）；
4. 验收报告完整归档，并清晰说明自动化校验与桌面真机视觉复查边界；完成后停在 `feat/wave-13-ui-visual-refresh` 等待人工 CTO 独立审批合并 `develop`。
