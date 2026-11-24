# Meeting Copilot（会议需求评审助手）v1.1.3 发布说明

- **发布版本**：`v1.1.3`（宽屏全宽工作区布局 & `65vw` 文档预览抽屉体验优化版）
- **发布日期**：2026-11-24
- **发布分支**：`main`（由 `develop` 经人工 CTO 批准合入发布）
- **基线演进**：在 `v1.1.2`（Windows x64 独立安装包基线）之上合入 **PR `#44`**，统一四大工作区铺满宽屏并加宽 PRD 文档预览抽屉，同时基于 `v1.1.3` 精确标签重新打包并上传独立安装包；**零后端 / API Contract / SQLite Schema 变更**。

---

## 1. v1.1.3 核心优化内容

### 🖥️ 四大核心页面全宽铺满布局（PR `#44`）
- **知识库**（[KnowledgeBasePage.tsx](../../../../frontend/src/pages/KnowledgeBasePage.tsx)）与 **历史纪要**（[HistoryPage.tsx](../../../../frontend/src/pages/HistoryPage.tsx)）：移除右侧正文区的居中窄容器限制（`mx-auto max-w-5xl` / `max-w-4xl`），让文档列表、会议纪要、人话解释、转写原文与追问记录左右铺满，与顶部工作区标题栏严格对齐。
- **系统设置**（[SettingsPage.tsx](../../../../frontend/src/pages/SettingsPage.tsx)）：对齐知识库与历史纪要的双栏布局规范——左侧 `256px` 贴边分类导航栏，右侧顶部固定操作栏 + 全宽可滚动设置工作区，彻底消除大屏两侧留白。
- **用量统计**（[UsageOverviewPage.tsx](../../../../frontend/src/pages/UsageOverviewPage.tsx)）：升级为贴边顶部操作栏 + 全宽可滚动看板布局，4 张 KPI 指标卡与 2 张明细卡片自然铺满画布。

### 📖 PRD 文档预览抽屉加宽至 65%（PR `#44`）
- **知识库文档预览抽屉**（[DocumentPreviewDrawer.tsx](../../../../frontend/src/components/kb/DocumentPreviewDrawer.tsx)）与 **实时会议全屏引用预览抽屉**（[MeetingPage.tsx](../../../../frontend/src/pages/MeetingPage.tsx)）：统一由 `max-w-2xl` / `max-w-xl` 加宽为 `w-[95vw] max-w-none sm:w-[65vw]`，宽表格 PRD 原文（如版本记录表、多列业务规则表）展示更加舒展清晰。

---

## 2. 安装与校验说明

1. 从本页 Release Assets 下载 `Meeting-Copilot-Setup-1.1.3-x64.exe` 与 `SHA256SUMS.txt`（已安装 `v1.1.2` 可直接覆盖升级，默认保留 `%APPDATA%\Meeting Copilot\` 中的全部本地知识库与历史会话数据）。
2. 建议在 PowerShell 中核对校验和：
   ```powershell
   Get-FileHash .\Meeting-Copilot-Setup-1.1.3-x64.exe -Algorithm SHA256
   ```
3. **关于未签名提示（Windows SmartScreen）**：本版本默认未附加付费 Authenticode 证书，首次运行若弹出“Windows 已保护你的电脑”，点击 **“更多信息” → “仍要运行”** 即可。

---

## 3. 发布前验证记录

| 验证维度 | 结果 | 实证 |
| :--- | :--- | :--- |
| **前端类型检查与单元测试** | **PASS（123 / 123）** | `npm run typecheck` 0 错；`vitest run` `27/27` 文件、`123/123` 用例通过（含新增 [layoutAndPreviewWidth.test.tsx](../../../../frontend/tests/layoutAndPreviewWidth.test.tsx) 5 条全宽与 `65vw` 断言） |
| **编译产物 CSS 校验** | **PASS** | `vite build` 产物 CSS 实核包含 `.w-[95vw]`、`sm:w-[65vw]` 与 `.max-w-none` |
| **架构静态门禁** | **PASS（0 违规）** | `python tools/check-architecture.py` 5/5 规则全部通过 |
| **冻结后端真冒烟** | **PASS** | `scripts/build-win-installer.ps1` 构建 `v1.1.3` 安装包全流程内嵌 `smoke_frozen_backend.py` 真冒烟通过 |
| **CI & 独立代码审查** | **PASS · APPROVE** | PR `#44` GitHub Actions 全绿，独立 Senior Code Reviewer 审验无双滚动条、无 `twMerge` 冲突，给出 `APPROVE` |
