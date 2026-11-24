# Work State

> 唯一当前状态入口。严禁靠聊天历史推测项目进度；本文件保持“一页纸”精简，历史版本归档至 `planning/history/`。

- **PROJECT**: `Meeting Copilot（会议需求评审助手 V1.1）`
- **MODE**: `FULL`
- **STATE_VERSION**: `18.0`
- **UPDATED_AT**: `2026-11-24`
- **CURRENT_PHASE**: `V1_1_4_RELEASED`
- **CURRENT_STATUS**: `V1_1_4_PUBLISHED_TO_MAIN_AND_TAGGED`
- **VERIFIED_BASELINE**: `develop & main 已同步发布 v1.1.4（在 v1.1.3 基线上合入 PR #47 无原生菜单栏一体化标题栏与商业级启动开屏动画）；全量自动化（188 BE + 133 FE + 21 E2E 0 skip + 5 Arch 0 violations）+ 冻结后端真冒烟 + 独立 Senior Code Reviewer 二轮复审 APPROVE，已获人工 CTO 批准发布 main 并上传 v1.1.4 Windows NSIS 安装包至 GitHub Release`
- **NEXT_PHASE**: `v1.1.4 正式运行与桌面安装包分发；后续可按需接入 Windows Authenticode 代码签名证书、推进检索 Top1 排序优化、Q6 确定性冲突检测加固或 M7 离线声纹聚类增强`
- **CURRENT_AUTHORIZATION**: `已获人工 CTO 正式批准将 PR #47 合入 develop 并同步发布 v1.1.4 安装包到 main 与 GitHub Release`

---

## 1. 当前结论与交付状态

- **`v1.1.4` 正式版（`main` + GitHub Release 含 `Meeting-Copilot-Setup-1.1.4-x64.exe`）**：在 `v1.1.3` 基线上合入 **PR `#47`（无菜单栏一体化标题栏 & 启动开屏动画）**，**零后端 / API Contract / SQLite Schema 变更**：
  - **一体化桌面窗体**：移除默认 OS 标题栏与 `File Edit View Window Help` 菜单栏（`Menu.setApplicationMenu(null)`、`titleBarStyle: 'hidden'`），通过 Windows 11 原生透明 `titleBarOverlay`（高度 `51px`，保留 Snap Layouts 贴靠分屏与深浅主题动态变色）无痕融合进现有 `52px` 顶部栏；顶栏/品牌区支持拖拽，文档抽屉与全屏模式自动下移避让。
  - **商业级启动开屏动画**：新增沙箱零脚本圆角悬浮开屏（`public/splash.html` + `electron/splashPreload.ts` + `SplashStateBuffer` / `SplashHandoffCoordinator`），含声波律动 + AI 星芒 + 单调递增阶段进度条 + `1050ms` 防闪烁最短展示与 `5500ms` 超时兜底 + 淡出缩放平滑切入主工作区。
- 总目录计数：**`DONE 18 / READY 0 / IN_PROGRESS 0 / BLOCKED 0 / BACKLOG 0`**。

## 2. 已验证里程碑与证据索引

- `2026-11-20`：**W0 立项校验 & Wave 1~2（M1 骨架 / M2 知识库）** — [W0](planning/W0_BOOTSTRAP_VALIDATION.md) · [Wave 1](planning/progress/2026-11-20/m1-skeleton/WAVE_1_CLOSEOUT_REVIEW.md) · [Wave 2](planning/progress/2026-11-20/m2-knowledge-base/WAVE_2_CLOSEOUT_REVIEW.md)
- `2026-11-21`：**Wave 3~5（M3 实时 / M4 MVP / M5 V1.0）** — [Wave 3](planning/progress/2026-11-21/m3-realtime-audio-asr/WAVE_3_CLOSEOUT_REVIEW.md) · [Wave 4](planning/progress/2026-11-21/m4-mvp-explain-ask-overlay/WAVE_4_CLOSEOUT_REVIEW.md) · [Wave 5](planning/progress/2026-11-21/m5-v1-enhancements/WAVE_5_CLOSEOUT_REVIEW.md)
- `2026-11-23`：**`v1.0.0` / `v1.1.0` / `v1.1.1` 正式发布** — [v1.0.0](planning/progress/2026-11-23/v1.0.0-release/RELEASE_NOTES_v1.0.0.md) · [v1.1.0](planning/progress/2026-11-23/v1.1.0-release/RELEASE_NOTES_v1.1.0.md) · [v1.1.1](planning/progress/2026-11-23/v1.1.1-release/RELEASE_NOTES_v1.1.1.md)
- `2026-11-24`：**`v1.1.2` / `v1.1.3` / `v1.1.4` 桌面安装包迭代正式发布** — [v1.1.2](planning/progress/2026-11-24/v1.1.2-release/RELEASE_NOTES_v1.1.2.md) · [v1.1.3](planning/progress/2026-11-24/v1.1.3-release/RELEASE_NOTES_v1.1.3.md) · [v1.1.4](planning/progress/2026-11-24/v1.1.4-release/RELEASE_NOTES_v1.1.4.md)

## 3. 运维与启动速查

- **终端用户安装**：从 GitHub Release `v1.1.4` 下载 `Meeting-Copilot-Setup-1.1.4-x64.exe` 并核对同页 `SHA256SUMS.txt` 后直接安装。
- **开发态启动 & 打包复现**：开发态双击 `start-desktop.bat`；Windows 本地一键重建安装包执行 `powershell -ExecutionPolicy Bypass -File scripts\build-win-installer.ps1`。
- **分支策略**：`main` 与 `develop` 已对齐于 `v1.1.4`；后续新需求继续在 `develop` 通过 PR / CI / Reviewer / CTO 审批流推进。
