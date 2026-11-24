# Work State

> 唯一当前状态入口。严禁靠聊天历史推测项目进度；本文件保持“一页纸”精简，历史版本归档至 `planning/history/`。

- **PROJECT**: `Meeting Copilot（会议需求评审助手 V1.1）`
- **MODE**: `FULL`
- **STATE_VERSION**: `21.0`
- **UPDATED_AT**: `2026-11-24`
- **CURRENT_PHASE**: `WAVE_7_CLOSED_ON_DEVELOP`
- **CURRENT_STATUS**: `WAVE_7_MERGED_TO_DEVELOP_AWAITING_NEXT_WAVE_OR_RELEASE_AUTHORIZATION`
- **VERIFIED_BASELINE**: `develop 已合入 PR #53（3cea004，Wave 7：会议知识库作用域 / RAG 流式跟随 / 版本化产品导览）；全量自动化（192 BE + 157 FE + 23 E2E 0 skip + 5 Arch 0 violations + 7/7 CI 绿灯）+ 人工 CTO 桌面端实测通过；main 仍位于 v1.1.5，等待人工 CTO 独立授权发布 v1.1.6 或启动下一波研发`
- **NEXT_PHASE**: `等待人工 CTO 决定：打包发布 v1.1.6 到 main，或规划下一波研发`
- **CURRENT_AUTHORIZATION**: `2026-11-24 已获人工 CTO 批准合入 PR #53 到 develop 并完成 Wave 7 台账收口；尚未授权发布 main 或构建新版本安装包`

---

## 1. 当前结论与交付状态

- **`v1.1.5` 正式版（`main` + GitHub Release 含 `Meeting-Copilot-Setup-1.1.5-x64.exe`）**：在 `v1.1.4` 基线上合入 **PR `#50`（系统设置一键导出 / 导入）**，**零后端 API Contract / SQLite Schema 变更**：
  - **双模式导出（加密含密钥 / 脱敏不含密钥）**：主进程原生 `scrypt` + `AES-256-GCM` 口令加密封装（`AAD` 绑定全量 `settings` 摘要防 `base_url` 篡改窃密），永不明文落盘、不向渲染层暴露明文 API Key；自动剔除本机 WASAPI 硬件音频设备 ID。
  - **原子化导入与失败回滚**：一次性不透明 `importToken` + 拒符号链接/限 `2 MiB` 安全读取；主进程读取新电脑权威音频设备 ID 合并，同步密钥与写入 `PUT /api/v1/settings` 任一步失败自动回滚目标机原 `secrets.enc` 与后端内存；设置页顶栏提供直观「导入 / 导出」入口与确认预览弹窗。
- **Wave 7（已合入 `develop`，PR `#53` / `3cea004`）**：完成会议知识库会中作用域更新（`PUT /api/v1/meetings/{meeting_id}/kb-scope` + 默认恢复与防抖回滚）、RAG 分区块流式跟随滚动、版本化 6 页产品导览与帮助中心；证据归档于 [E2E-REPORT.md](planning/progress/2026-11-24/wave-7-kb-scope-scroll-onboarding/E2E-REPORT.md)。
- 总目录计数：**`DONE 23 / READY 0 / IN_PROGRESS 0 / BLOCKED 0 / BACKLOG 0`**。

## 2. 已验证里程碑与证据索引

- `2026-11-20`：**W0 立项校验 & Wave 1~2（M1 骨架 / M2 知识库）** — [W0](planning/W0_BOOTSTRAP_VALIDATION.md) · [Wave 1](planning/progress/2026-11-20/m1-skeleton/WAVE_1_CLOSEOUT_REVIEW.md) · [Wave 2](planning/progress/2026-11-20/m2-knowledge-base/WAVE_2_CLOSEOUT_REVIEW.md)
- `2026-11-21`：**Wave 3~5（M3 实时 / M4 MVP / M5 V1.0）** — [Wave 3](planning/progress/2026-11-21/m3-realtime-audio-asr/WAVE_3_CLOSEOUT_REVIEW.md) · [Wave 4](planning/progress/2026-11-21/m4-mvp-explain-ask-overlay/WAVE_4_CLOSEOUT_REVIEW.md) · [Wave 5](planning/progress/2026-11-21/m5-v1-enhancements/WAVE_5_CLOSEOUT_REVIEW.md)
- `2026-11-23`：**`v1.0.0` / `v1.1.0` / `v1.1.1` 正式发布** — [v1.0.0](planning/progress/2026-11-23/v1.0.0-release/RELEASE_NOTES_v1.0.0.md) · [v1.1.0](planning/progress/2026-11-23/v1.1.0-release/RELEASE_NOTES_v1.1.0.md) · [v1.1.1](planning/progress/2026-11-23/v1.1.1-release/RELEASE_NOTES_v1.1.1.md)
- `2026-11-24`：**`v1.1.2` ~ `v1.1.5` 桌面安装包迭代正式发布** — [v1.1.2](planning/progress/2026-11-24/v1.1.2-release/RELEASE_NOTES_v1.1.2.md) · [v1.1.3](planning/progress/2026-11-24/v1.1.3-release/RELEASE_NOTES_v1.1.3.md) · [v1.1.4](planning/progress/2026-11-24/v1.1.4-release/RELEASE_NOTES_v1.1.4.md) · [v1.1.5](planning/progress/2026-11-24/v1.1.5-release/RELEASE_NOTES_v1.1.5.md)
- `2026-11-24`：**Wave 7 规划（未启动）** — [WAVE_7_PLAN](planning/WAVE_7_PLAN.md) · [11 号增量裁决](docs/01-prd/11-Wave7-增量裁决-v1.0.md) · [CCR-001](planning/ccr/CCR-001-meeting-kb-scope-api.md)

## 3. 运维与启动速查

- **终端用户安装**：从 GitHub Release `v1.1.5` 下载 `Meeting-Copilot-Setup-1.1.5-x64.exe` 并核对同页 `SHA256SUMS.txt` 后直接安装。
- **开发态启动 & 打包复现**：开发态双击 `start-desktop.bat`；Windows 本地一键重建安装包执行 `powershell -ExecutionPolicy Bypass -File scripts\build-win-installer.ps1`。
- **分支策略**：`main` 与 `develop` 已对齐于 `v1.1.5`；后续新需求继续在 `develop` 通过 PR / CI / Reviewer / CTO 审批流推进。
