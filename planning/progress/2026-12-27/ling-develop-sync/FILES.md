# 小聆分支与 develop 文件核对表

以 d30e9fb 至 3b8d964 的路径为全集。对比结果取合并后的 Git 索引，与小聆在合并之前独有的资产和设计资料分开统计。

| 比对结果 | 文件数 |
|---|---:|
| 上游有改动 | 504 |
| 合并结果与上游 Git 对象一致 | 458 |
| 小聆保留独立实现或样式 | 46 |

下方列出全部有差异的上游路径。目录内已有的测试文件与 develop 完全相同，额外保留四个小聆测试文件。

## 窗口、引导、帮助及共享控件（12）

侧栏折叠、系统主题、计时、命令面板、引导状态和帮助跳转

- `frontend/public/splash.html`
- `frontend/src/App.tsx`
- `frontend/src/components/BottomStatusBar.tsx`
- `frontend/src/components/CommandPalette.tsx`
- `frontend/src/components/FirstLaunchWelcome.tsx`
- `frontend/src/components/Sidebar.tsx`
- `frontend/src/components/TopStatusBar.tsx`
- `frontend/src/components/VoiceWave.tsx`
- `frontend/src/components/help/HelpCenterModal.tsx`
- `frontend/src/components/help/ProductTourModal.tsx`
- `frontend/src/components/ui/Button.tsx`
- `frontend/src/index.css`

## 会前与会中（7）

双路反馈、会议切换、快捷键、停止核验、回答出处和浮窗

- `frontend/src/components/meeting/CitationList.tsx`
- `frontend/src/components/meeting/ExplainCardStream.tsx`
- `frontend/src/components/meeting/FloatingOverlayView.tsx`
- `frontend/src/components/meeting/PrivacyConsentModal.tsx`
- `frontend/src/components/meeting/RightContextPanel.tsx`
- `frontend/src/components/meeting/TranscriptPanel.tsx`
- `frontend/src/pages/MeetingPage.tsx`

## 历史、行动项与会后评审（6）

分页定位、纪要、列表与详情、引用、评审授权和候选隔离

- `frontend/src/components/history/CrossMeetingActionItemsView.tsx`
- `frontend/src/components/history/MeetingActionItemsPanel.tsx`
- `frontend/src/components/history/SummaryReader.tsx`
- `frontend/src/pages/HistoryPage.tsx`
- `frontend/src/review/ReviewResults.tsx`
- `frontend/src/review/ReviewWorkspace.tsx`

## 知识库（7）

切库、启停、导入与重建、原文预览、术语外发范围及确认

- `frontend/src/components/kb/DocumentManagerTab.tsx`
- `frontend/src/components/kb/DocumentPreviewDrawer.tsx`
- `frontend/src/components/kb/GlossaryTab.tsx`
- `frontend/src/components/kb/KnowledgeBaseSidebarPanel.tsx`
- `frontend/src/components/kb/SearchTestTab.tsx`
- `frontend/src/components/kb/UploadConflictModal.tsx`
- `frontend/src/pages/KnowledgeBasePage.tsx`

## 设置（11）

模型服务、凭据、网络、音频、全局快捷键、诊断和本地只读服务

- `frontend/src/components/settings/AppearanceSettingsPanel.tsx`
- `frontend/src/components/settings/AudioSettingsPanel.tsx`
- `frontend/src/components/settings/DiagnosticsSettingsPanel.tsx`
- `frontend/src/components/settings/ExplainSettingsPanel.tsx`
- `frontend/src/components/settings/GlobalShortcutsCard.tsx`
- `frontend/src/components/settings/McpSettingsPanel.tsx`
- `frontend/src/components/settings/NetworkSettingsPanel.tsx`
- `frontend/src/components/settings/SettingsSectionLayout.tsx`
- `frontend/src/components/settings/SettingsTransferModals.tsx`
- `frontend/src/components/settings/settings.css`
- `frontend/src/pages/SettingsPage.tsx`

## 用量（3）

费用、单日和跨日趋势、模拟记录隔离及键盘焦点

- `frontend/src/components/usage/DailyUsageTrendCard.tsx`
- `frontend/src/components/usage/ProviderCostBreakdownCard.tsx`
- `frontend/src/pages/UsageOverviewPage.tsx`
