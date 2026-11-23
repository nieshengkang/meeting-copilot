# Work State

> 唯一当前状态入口。严禁靠聊天历史推测项目进度；本文件保持“一页纸”精简，历史版本归档至 `planning/history/`。

- **PROJECT**: `Meeting Copilot（会议需求评审助手 V1.1）`
- **MODE**: `FULL`
- **STATE_VERSION**: `14.0`
- **UPDATED_AT**: `2026-11-23`
- **CURRENT_PHASE**: `V1_1_0_RELEASED`
- **CURRENT_STATUS**: `V1_1_0_PUBLISHED_TO_MAIN_AND_TAGGED`
- **VERIFIED_BASELINE**: `develop & main 已同步发布 v1.1.0（Wave 1~6 PR #1~#34 全部合入，18/18 Issue DONE）；全量自动化（175 BE + 116 FE + 21 E2E 0 skip + 10 Arch 0 violations）+ Windows 11 桌面实机（阿里云百炼三路真实云端 + V1.1 企业级 UI/UX 全站视觉）全部经人工 CTO 签收通过`
- **NEXT_PHASE**: `v1.1.0 正式运行；后续可按需规划 Windows 安装包打包签名（electron-builder）或 M7 离线声纹聚类增强`
- **CURRENT_AUTHORIZATION**: `已获人工 CTO 正式批准合入 PR #34、发布 main 并打 v1.1.0 标签`

---

## 1. 当前结论与交付状态

- **`v1.1.0` 正式版（`main`）**：已发布、打 `v1.1.0` 标签并创建 GitHub Release，累计 **`18/18 DONE`**（M1~M5 核心功能 `15/15` + Wave 6 企业级 UI/UX 全面重构 `3/3`）。
- **Wave 6（V1.1 企业级 UI/UX 重构）核心交付**：
  - **Phase 1（`M6-UI-001`，PR `#30`）**：飞书/钉钉柔和企业办公风 Design Tokens（默认浅色 + 暗黑/跟随系统三态切换）、`shadcn/ui`（Radix UI + `sonner` + `cmdk` + `react-resizable-panels`）组件库、可折叠主侧栏、`52px` 上下文顶栏（`Ctrl+K`）与 `24px` 底部引擎诊断状态栏。
  - **Phase 2（`M6-UI-002`，PR `#32`）**：三块核心模块（`实时转写` / `人话解释` / `追问对话 / PRD 原文`）独立全屏查看（保持滚动位置、逐层 `Esc`、右侧 `Sheet` 原文抽屉、内置追问）、5 键 360° 可拖拽边缘吸附防裁切悬浮圆盘、可拖拽三栏、精简悬浮窗、主从式设置中心（阿里云百炼单 Key 一站式聚合 + 高级混搭模式 + 并发安全自动保存）与独立用量统计页。
  - **Phase 3（`M6-UI-003`，PR `#33`）**：知识库贴边 Master-Detail 企业表格 + 全页拖拽上传 + Radix `Sheet` 原文抽屉 + 术语词典防竞态守卫；历史页左栏内嵌搜索/日期分组 + 右栏 Markdown 阅读态优先纪要 + 切页非锁死并发守卫；全站双主题一致性收官。
- 总目录计数：**`DONE 18 / READY 0 / IN_PROGRESS 0 / BLOCKED 0 / BACKLOG 0`**。

## 2. 已验证里程碑与证据索引

- `2026-11-20`：**W0 立项校验 & Wave 1~2（M1 骨架 / M2 知识库）** — [W0](planning/W0_BOOTSTRAP_VALIDATION.md) · [Wave 1](planning/progress/2026-11-20/m1-skeleton/WAVE_1_CLOSEOUT_REVIEW.md) · [Wave 2](planning/progress/2026-11-20/m2-knowledge-base/WAVE_2_CLOSEOUT_REVIEW.md)
- `2026-11-21`：**Wave 3~5（M3 实时 / M4 MVP / M5 V1.0）** — [Wave 3](planning/progress/2026-11-21/m3-realtime-audio-asr/WAVE_3_CLOSEOUT_REVIEW.md) · [Wave 4](planning/progress/2026-11-21/m4-mvp-explain-ask-overlay/WAVE_4_CLOSEOUT_REVIEW.md) · [Wave 5](planning/progress/2026-11-21/m5-v1-enhancements/WAVE_5_CLOSEOUT_REVIEW.md)
- `2026-11-23`：**`v1.0.0` 正式发布** — [RELEASE_NOTES_v1.0.0.md](planning/progress/2026-11-23/v1.0.0-release/RELEASE_NOTES_v1.0.0.md)
- `2026-11-23`：**Wave 6 收尾 & `v1.1.0` 正式发布（`main` + Tag + GitHub Release）** — [WAVE_6_CLOSEOUT_REVIEW.md](planning/progress/2026-11-23/m6-enterprise-ui-v1.1/WAVE_6_CLOSEOUT_REVIEW.md) · [RELEASE_NOTES_v1.1.0.md](planning/progress/2026-11-23/v1.1.0-release/RELEASE_NOTES_v1.1.0.md)

## 3. 运维与启动速查

- **Windows 一键启动**：双击仓库根目录 `start-desktop.bat`（自动挂载 `backend/.venv` 与本地回环代理绕过）。
- **分支策略**：`main` 与 `develop` 已对齐于 `v1.1.0`；后续新需求继续在 `develop` 通过 PR / CI / Reviewer / CTO 审批流推进。
