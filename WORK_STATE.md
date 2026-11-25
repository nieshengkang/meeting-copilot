# Work State

> 唯一当前状态入口。严禁靠聊天历史推测项目进度；本文件保持“一页纸”精简，历史版本归档至 `planning/history/`。

- **PROJECT**: `Meeting Copilot（会议需求评审助手 V1.3）`
- **MODE**: `FULL`
- **STATE_VERSION**: `26.0`
- **UPDATED_AT**: `2026-11-25`
- **CURRENT_PHASE**: `V1_3_0_RELEASED`
- **CURRENT_STATUS**: `V1_3_0_RELEASED_ON_MAIN_AND_GITHUB_RELEASE`
- **VERIFIED_BASELINE**: `develop & main 已同步发布 v1.3.0（在 v1.2.1 基线上合入 PR #63 与 PR #64 完成 Wave 9 生产化真实链路改造：显式 MC_RUNTIME_PROFILE=production|development 运行模式、禁止生产环境 Audio/ASR/LLM/Embedding 静默降级 Mock、修复 Windows WASAPI 双路采集并发初始化导致 _portaudiowpatch 0xc0000005 崩溃及空读忙等、DashScope 实时 ASR 引擎收敛与历史脏配置纠偏、会议页实时链路监控条与启动前置检查）；全量自动化（167 FE + 200 BE + 23 E2E 0 skip + 5 Arch 0 violations + CI 全绿）+ 5 秒真实 WASAPI 双路采集 + 真实桌面端云端 Key 实测 + 冻结后端真冒烟通过，已发布 v1.3.0 Windows NSIS 安装包至 GitHub Release`
- **NEXT_PHASE**: `等待人工 CTO 决定下一阶段迭代（交互优化 P1：焦点双栏、设置页瘦身、回采响度展示优化与纪要时间戳联动）`
- **CURRENT_AUTHORIZATION**: `2026-11-25 已获人工 CTO 授权发布 v1.3.0 正式版（升版本 + 冻结后端真冒烟 + Windows NSIS 安装包构建 + 合并 develop/main + GitHub Release）`

---

## 1. 当前结论与交付状态

- **`v1.1.5` 正式版（`main` + GitHub Release 含 `Meeting-Copilot-Setup-1.1.5-x64.exe`）**：在 `v1.1.4` 基线上合入 **PR `#50`（系统设置一键导出 / 导入）**，**零后端 API Contract / SQLite Schema 变更**：
  - **双模式导出（加密含密钥 / 脱敏不含密钥）**：主进程原生 `scrypt` + `AES-256-GCM` 口令加密封装（`AAD` 绑定全量 `settings` 摘要防 `base_url` 篡改窃密），永不明文落盘、不向渲染层暴露明文 API Key；自动剔除本机 WASAPI 硬件音频设备 ID。
  - **原子化导入与失败回滚**：一次性不透明 `importToken` + 拒符号链接/限 `2 MiB` 安全读取；主进程读取新电脑权威音频设备 ID 合并，同步密钥与写入 `PUT /api/v1/settings` 任一步失败自动回滚目标机原 `secrets.enc` 与后端内存；设置页顶栏提供直观「导入 / 导出」入口与确认预览弹窗。
- **Wave 8 P0（已合入 `develop` & `main`，PR `#57` / `2b679d4`，随 `v1.2.0` 发布）**：废除 360° 悬浮圆盘改为顶栏固定主控 + 结束二次确认不断录 + 后台自动生纪要、跨页录音返回胶囊与会议页保活、Electron 系统托盘最小化与录音退出强拦截、悬浮窗默认防共享隐身与翻卡/标疑/内联出处/快问抽屉/折叠胶囊、`Alt+Shift+*` 全局快捷键与冲突检测；证据归档于 [Wave 8 验收报告](planning/progress/2026-11-24/wave-8-p0-ux-redesign/E2E-REPORT.md)。
- **Wave 9 生产化真实链路（已合入 `develop` & `main`，PR `#63` / `#64`，随 `v1.3.0` 发布）**：引入显式 `MC_RUNTIME_PROFILE=production|development` 与 `MC_REAL_AUDIO_CAPTURE` 开关并清理悬空 `real_asr_streaming`；生产模式彻底禁止静默降级至 Mock（Audio/ASR/LLM/Embedding），启动前完成 WASAPI 设备探测与真实 ASR 握手校验，失败明确报错且 0 脏记录落库；修复 Windows WASAPI 双路并发初始化 `_portaudiowpatch` `0xc0000005` 崩溃与空读忙等；生产 UI 隐藏 Mock 入口、拆分细粒度模拟态徽标并新增会议页实时链路状态条与前置条件拦截；证据归档于 [Wave 9 验收台账](planning/progress/2026-11-25/production-realtime/READINESS_AND_ACCEPTANCE_REPORT.md)。
- 总目录计数：**`DONE 28 / READY 0 / IN_PROGRESS 0 / BLOCKED 0 / BACKLOG 0`**。

## 2. 已验证里程碑与证据索引

- `2026-11-20`：**W0 立项校验 & Wave 1~2（M1 骨架 / M2 知识库）** — [W0](planning/W0_BOOTSTRAP_VALIDATION.md) · [Wave 1](planning/progress/2026-11-20/m1-skeleton/WAVE_1_CLOSEOUT_REVIEW.md) · [Wave 2](planning/progress/2026-11-20/m2-knowledge-base/WAVE_2_CLOSEOUT_REVIEW.md)
- `2026-11-21`：**Wave 3~5（M3 实时 / M4 MVP / M5 V1.0）** — [Wave 3](planning/progress/2026-11-21/m3-realtime-audio-asr/WAVE_3_CLOSEOUT_REVIEW.md) · [Wave 4](planning/progress/2026-11-21/m4-mvp-explain-ask-overlay/WAVE_4_CLOSEOUT_REVIEW.md) · [Wave 5](planning/progress/2026-11-21/m5-v1-enhancements/WAVE_5_CLOSEOUT_REVIEW.md)
- `2026-11-23`：**`v1.0.0` / `v1.1.0` / `v1.1.1` 正式发布** — [v1.0.0](planning/progress/2026-11-23/v1.0.0-release/RELEASE_NOTES_v1.0.0.md) · [v1.1.0](planning/progress/2026-11-23/v1.1.0-release/RELEASE_NOTES_v1.1.0.md) · [v1.1.1](planning/progress/2026-11-23/v1.1.1-release/RELEASE_NOTES_v1.1.1.md)
- `2026-11-24`：**`v1.1.2` ~ `v1.1.6` 桌面安装包迭代正式发布** — [v1.1.2](planning/progress/2026-11-24/v1.1.2-release/RELEASE_NOTES_v1.1.2.md) · [v1.1.3](planning/progress/2026-11-24/v1.1.3-release/RELEASE_NOTES_v1.1.3.md) · [v1.1.4](planning/progress/2026-11-24/v1.1.4-release/RELEASE_NOTES_v1.1.4.md) · [v1.1.5](planning/progress/2026-11-24/v1.1.5-release/RELEASE_NOTES_v1.1.5.md) · [v1.1.6](planning/progress/2026-11-24/v1.1.6-release/RELEASE_NOTES_v1.1.6.md)
- `2026-11-24`：**Wave 7 规划（未启动）** — [WAVE_7_PLAN](planning/WAVE_7_PLAN.md) · [11 号增量裁决](docs/01-prd/11-Wave7-增量裁决-v1.0.md) · [CCR-001](planning/ccr/CCR-001-meeting-kb-scope-api.md)

## 3. 运维与启动速查

- `2026-11-25`：**`v1.2.0` / `v1.2.1` / `v1.3.0` 正式发布** — [v1.2.0](planning/progress/2026-11-25/v1.2.0-release/RELEASE_NOTES_v1.2.0.md) · [v1.2.1](planning/progress/2026-11-25/v1.2.1-release/RELEASE_NOTES_v1.2.1.md) · [v1.3.0](planning/progress/2026-11-25/v1.3.0-release/RELEASE_NOTES_v1.3.0.md) · [13 号增量裁决](docs/01-prd/13-Wave9-生产化真实链路增量裁决-v1.0.md) · [CCR-002](planning/ccr/CCR-002-production-realtime-no-mock-fallback.md)
- **终端用户安装**：从 GitHub Release `v1.3.0` 下载 `Meeting-Copilot-Setup-1.3.0-x64.exe` 并核对同页 `SHA256SUMS.txt` 后直接安装。
- **桌面启动 & 打包复现**：源码态生产模式双击 `start-desktop.bat`（开发调试模式运行 `start-desktop.bat --dev`）；Windows 本地一键重建安装包执行 `powershell -ExecutionPolicy Bypass -File scripts\build-win-installer.ps1`。
- **分支策略**：`main` 与 `develop` 已对齐于 `v1.3.0`；后续新需求继续在 `develop` 通过 PR / CI / Reviewer / CTO 审批流推进。
