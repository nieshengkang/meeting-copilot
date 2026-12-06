# Work State

> 唯一当前状态入口。严禁靠聊天历史推测项目进度；本文件保持“一页纸”精简，历史版本归档至 `planning/history/`。

- **PROJECT**: `Meeting Copilot（会议需求评审助手 V1.7.0 生产稳定版）`
- **MODE**: `FULL`
- **STATE_VERSION**: `44.0`
- **UPDATED_AT**: `2026-12-06`
- **CURRENT_PHASE**: `W2_WAVE_IN_PROGRESS（Wave 14 用量洞察 · feat/wave-14-usage-insights）`
- **CURRENT_STATUS**: `WAVE_14_IN_PROGRESS（17 号增量裁决 & CCR-006 & Contract 05 已落档 · 推进 M14-BE-001~QA-001）`
- **VERIFIED_BASELINE**: `v1.7.0（Wave 13 PR #86 前端视觉焕新 & Figma Screen A~K 1:1 还原）已由 chore/v1.7.0-release 同步发布 main 与 develop；5 Arch 0 violations · 10 tool tests · 269 BE · 26 E2E 0 skip · 42 files / 187 FE · PyInstaller 冻结 10/10 真冒烟 · Windows NSIS 258.37 MB 安装包已构建并发布 GitHub Release`
- **NEXT_PHASE**: `完成 M14-BE-001 / BE-002 / FE-001 / QA-001 全量门禁与验收报告 → 停在 feat/wave-14-usage-insights 等待人工 CTO 独立审批合并 develop`
- **CURRENT_AUTHORIZATION**: `2026-12-06 人工 CTO 批准 Figma Screen L/M、OD-018~023（含 OD-019 参考单价）、落档 17 号增量裁决与 Contract 05、审批 CCR-006 并启动 Wave 14 开发；未授权合并 develop 或发布 main`

---

## 1. 当前结论与交付状态

- **`v1.1.5` 正式版（`main` + GitHub Release 含 `Meeting-Copilot-Setup-1.1.5-x64.exe`）**：在 `v1.1.4` 基线上合入 **PR `#50`（系统设置一键导出 / 导入）**，**零后端 API Contract / SQLite Schema 变更**：
  - **双模式导出（加密含密钥 / 脱敏不含密钥）**：主进程原生 `scrypt` + `AES-256-GCM` 口令加密封装（`AAD` 绑定全量 `settings` 摘要防 `base_url` 篡改窃密），永不明文落盘、不向渲染层暴露明文 API Key；自动剔除本机 WASAPI 硬件音频设备 ID。
  - **原子化导入与失败回滚**：一次性不透明 `importToken` + 拒符号链接/限 `2 MiB` 安全读取；主进程读取新电脑权威音频设备 ID 合并，同步密钥与写入 `PUT /api/v1/settings` 任一步失败自动回滚目标机原 `secrets.enc` 与后端内存；设置页顶栏提供直观「导入 / 导出」入口与确认预览弹窗。
- **Wave 8 P0（已合入 `develop` & `main`，PR `#57` / `2b679d4`，随 `v1.2.0` 发布）**：废除 360° 悬浮圆盘改为顶栏固定主控 + 结束二次确认不断录 + 后台自动生纪要、跨页录音返回胶囊与会议页保活、Electron 系统托盘最小化与录音退出强拦截、悬浮窗默认防共享隐身与翻卡/标疑/内联出处/快问抽屉/折叠胶囊、`Alt+Shift+*` 全局快捷键与冲突检测；证据归档于 [Wave 8 验收报告](planning/progress/2026-11-24/wave-8-p0-ux-redesign/E2E-REPORT.md)。
- **Wave 9 生产化真实链路（已合入 `develop` & `main`，PR `#63` / `#64`，随 `v1.3.0` 发布）**：引入显式 `MC_RUNTIME_PROFILE=production|development` 与 `MC_REAL_AUDIO_CAPTURE` 开关并清理悬空 `real_asr_streaming`；生产模式彻底禁止静默降级至 Mock（Audio/ASR/LLM/Embedding），启动前完成 WASAPI 设备探测与真实 ASR 握手校验，失败明确报错且 0 脏记录落库；修复 Windows WASAPI 双路并发初始化 `_portaudiowpatch` `0xc0000005` 崩溃与空读忙等；生产 UI 隐藏 Mock 入口、拆分细粒度模拟态徽标并新增会议页实时链路状态条与前置条件拦截；证据归档于 [Wave 9 验收台账](planning/progress/2026-11-25/production-realtime/READINESS_AND_ACCEPTANCE_REPORT.md)。
- **Wave 10 本地多人声纹分离（PR `#72`，随 `v1.4.0` 发布）**：百炼字级时间戳、45s 内存时间轴、Pyannote 句内 `A→B→A` 切分、CAM++ 192 维在线聚类、跨会议持久声纹、短句防漂移、Schema v6、单句改归属与声纹清理、90 字剧本化语义段与多人 Prompt；证据归档于 [Wave 10 验收报告](planning/progress/2026-11-26/wave-10-speaker-diarization/ACCEPTANCE_REPORT.md)。
- **v1.4.0 网络策略版本（PR `#67`，随 `v1.4.0` 发布）**：LLM/Embedding/DashScope ASR 统一 NetworkPolicy，新增直连优先 auto、Windows 系统代理、自定义代理、本机代理凭据安全、网络诊断与 DNS/代理/TLS/超时/鉴权错误区分；导出保留模型配置但不含任何网络字段，导入保留目标电脑 audio ID/network/代理密码；证据归档于 [v1.4.0 验收报告](planning/progress/2026-11-25/network-policy/ACCEPTANCE_REPORT.md)。
- **台账与工作区收口（2026-11-26 ~ 2026-11-27，docs-only）**：补齐 Wave 8 / Wave 9 / Wave 10 共 13 个 Issue 文档，`ISSUE_CATALOG` 由 28 行补齐至 36 行；一并归档两份历史 PRD 检索验收证据目录（`2026-11-23/prd-retrieval-acceptance/`、`2026-11-24/asset-permission-prd/`），`*.lnk` 加入 `.gitignore`，修正 Wave 7 索引状态并清理失效临时 worktree；无业务代码改动。详见 [LEDGER-CLOSEOUT-REPORT.md](planning/progress/2026-11-26/ledger-closeout/REPORT.md)。
- **Wave 11 知识库多格式文档导入与超大表格分块升级（PR `#78` / `3d30a00`，已随 `v1.5.0` 发布 `main`）**：基于 [CCR-004](planning/ccr/CCR-004-multi-format-kb-upload-and-table-chunking.md) 与 [15 号增量裁决](docs/01-prd/15-Wave11-多格式文档导入与大表分块增量裁决-v1.0.md)，交付 `M11-BE-001` / `M11-BE-002` / `M11-FE-001` / `M11-QA-001`（`.docx/.md/.pdf/.xlsx/.xls/.csv/.txt` 7 种格式、超万行保护、`>1,200` 字表格整行切分+表头复写、前端类型徽标与人话引导、PyInstaller 冻结 `.pdf`/`.xlsx` 真冒烟）；证据归档于 [Wave 11 验收报告](planning/progress/2026-11-29/wave-11-multi-format-kb/ACCEPTANCE_REPORT.md)。
- **Wave 12 大模型实时 ASR 引擎升级与动态热词闭环（PR `#82` / `7fa2cea` + 火山新版 `X-Api-Key` 热修 PR `#83` / `2a9fa71`，已随 `v1.6.0` 发布 `main`）**：基于 [CCR-005](planning/ccr/CCR-005-volcengine-seed-asr-and-dynamic-hotwords.md) 与 [16 号增量裁决](docs/01-prd/16-Wave12-大模型实时ASR替换与动态热词增量裁决-v1.0.md)，交付 `M12-BE-001` / `M12-BE-002` / `M12-FE-001` / `M12-QA-001`（火山引擎豆包 `Seed-ASR` WebSocket v3 二遍精修、新版 `X-Api-Key` 单密钥与旧版双字段双兼容、真实 401/403 报错透传与字级时间戳、三级动态热词自动聚合且严禁外发知识库正文、百炼 `qwen3-asr-flash-realtime` 与词表缓存透传、腾讯内联热词与代理、前端推荐卡片与状态条、提交前 WS fail-closed 加固、跨进程 E2E 与 PyInstaller 冻结 10/10 真冒烟）；证据归档于 [Wave 12 验收报告](planning/progress/2026-12-03/wave-12-volcengine-asr-hotwords/ACCEPTANCE_REPORT.md)。
- **Wave 13 前端视觉焕新（PR `#86` / `f131694`，已随 `v1.7.0` 发布 `main`）**：1:1 对齐 Figma A~K 全部 11 块概念稿与 `OD-015~017`（纯前端零后端/零 CCR、不恢复 360° 圆盘、33 个本地 SVG 资源、用量页严守 Anti-Fake 无虚构图表、DEV-only `figmaDemoSeed.ts` 生产态 fail-closed 关闭），完成 `M13-FE-001 ~ 003` 与 `M13-QA-001`；全量门禁与 `develop` 6/6 CI 通过（`5/5` 架构 `0` 违规、`10/10` tools、`typecheck`、`42 files / 187 FE`、`build`、`295 BE+E2E 0 skip`、PyInstaller 冻结 `10/10` 真冒烟），证据归档于 [Wave 13 验收报告](planning/progress/2026-12-05/wave-13-ui-visual-refresh/ACCEPTANCE_REPORT.md)。
- 总目录计数：**`DONE 48 / REVIEW 0 / READY 0 / IN_PROGRESS 0 / BLOCKED 0 / BACKLOG 0`**。

## 2. 已验证里程碑与证据索引

- `2026-11-20`：**W0 立项校验 & Wave 1~2（M1 骨架 / M2 知识库）** — [W0](planning/W0_BOOTSTRAP_VALIDATION.md) · [Wave 1](planning/progress/2026-11-20/m1-skeleton/WAVE_1_CLOSEOUT_REVIEW.md) · [Wave 2](planning/progress/2026-11-20/m2-knowledge-base/WAVE_2_CLOSEOUT_REVIEW.md)
- `2026-11-21`：**Wave 3~5（M3 实时 / M4 MVP / M5 V1.0）** — [Wave 3](planning/progress/2026-11-21/m3-realtime-audio-asr/WAVE_3_CLOSEOUT_REVIEW.md) · [Wave 4](planning/progress/2026-11-21/m4-mvp-explain-ask-overlay/WAVE_4_CLOSEOUT_REVIEW.md) · [Wave 5](planning/progress/2026-11-21/m5-v1-enhancements/WAVE_5_CLOSEOUT_REVIEW.md)
- `2026-11-23`：**`v1.0.0` / `v1.1.0` / `v1.1.1` 正式发布** — [v1.0.0](planning/progress/2026-11-23/v1.0.0-release/RELEASE_NOTES_v1.0.0.md) · [v1.1.0](planning/progress/2026-11-23/v1.1.0-release/RELEASE_NOTES_v1.1.0.md) · [v1.1.1](planning/progress/2026-11-23/v1.1.1-release/RELEASE_NOTES_v1.1.1.md)
- `2026-11-24`：**`v1.1.2` ~ `v1.1.6` 桌面安装包迭代正式发布** — [v1.1.2](planning/progress/2026-11-24/v1.1.2-release/RELEASE_NOTES_v1.1.2.md) · [v1.1.3](planning/progress/2026-11-24/v1.1.3-release/RELEASE_NOTES_v1.1.3.md) · [v1.1.4](planning/progress/2026-11-24/v1.1.4-release/RELEASE_NOTES_v1.1.4.md) · [v1.1.5](planning/progress/2026-11-24/v1.1.5-release/RELEASE_NOTES_v1.1.5.md) · [v1.1.6](planning/progress/2026-11-24/v1.1.6-release/RELEASE_NOTES_v1.1.6.md)
- `2026-11-24`：**Wave 7（会议知识库作用域 / 流式跟随 / 版本化导览，PR `#53` 已合入）** — [WAVE_7_PLAN](planning/WAVE_7_PLAN.md) · [11 号增量裁决](docs/01-prd/11-Wave7-增量裁决-v1.0.md) · [CCR-001](planning/ccr/CCR-001-meeting-kb-scope-api.md) · [Wave 7 验收报告](planning/progress/2026-11-24/wave-7-kb-scope-scroll-onboarding/E2E-REPORT.md)

## 3. 运维与启动速查

- `2026-11-26`：**`v1.2.0` / `v1.2.1` / `v1.3.0` / `v1.4.0` 版本线** — [v1.2.0](planning/progress/2026-11-25/v1.2.0-release/RELEASE_NOTES_v1.2.0.md) · [v1.2.1](planning/progress/2026-11-25/v1.2.1-release/RELEASE_NOTES_v1.2.1.md) · [v1.3.0](planning/progress/2026-11-25/v1.3.0-release/RELEASE_NOTES_v1.3.0.md) · [v1.4.0](planning/progress/2026-11-25/v1.4.0-release/RELEASE_NOTES_v1.4.0.md) · [14 号网络裁决](docs/01-prd/14-Wave10-跨电脑网络策略增量裁决-v1.0.md) · [14 号声纹裁决](docs/01-prd/14-Wave10-远端多人声纹分离与剧本化解释增量裁决-v1.0.md) · [网络 CCR-003](planning/ccr/CCR-003-local-network-policy-and-proxy.md) · [声纹 CCR-003](planning/ccr/CCR-003-remote-speaker-diarization-and-scripted-prompt.md)
- `2026-11-26`：**Wave 8/9/10 台账与工作区收口（docs-only）** — [LEDGER-CLOSEOUT-REPORT](planning/progress/2026-11-26/ledger-closeout/REPORT.md)
- `2026-11-29`：**`v1.5.0` 正式发布（Wave 11 知识库多格式文档导入与大表分块升级）** — [v1.5.0 发布说明](planning/progress/2026-11-29/v1.5.0-release/RELEASE_NOTES_v1.5.0.md) · [WAVE_11_PLAN](planning/WAVE_11_PLAN.md) · [15 号增量裁决](docs/01-prd/15-Wave11-多格式文档导入与大表分块增量裁决-v1.0.md) · [CCR-004](planning/ccr/CCR-004-multi-format-kb-upload-and-table-chunking.md) · [Wave 11 验收报告](planning/progress/2026-11-29/wave-11-multi-format-kb/ACCEPTANCE_REPORT.md) · [CI Run 46216071694](https://github.com/nieshengkang/meeting-copilot/actions/runs/46216071694)
- `2026-12-04`：**`v1.6.0` 正式发布（Wave 12 大模型实时 ASR 升级与三级动态热词闭环）** — [v1.6.0 发布说明](planning/progress/2026-12-04/v1.6.0-release/RELEASE_NOTES_v1.6.0.md) · [WAVE_12_PLAN](planning/WAVE_12_PLAN.md) · [16 号增量裁决](docs/01-prd/16-Wave12-大模型实时ASR替换与动态热词增量裁决-v1.0.md) · [CCR-005](planning/ccr/CCR-005-volcengine-seed-asr-and-dynamic-hotwords.md) · [Wave 12 验收报告](planning/progress/2026-12-03/wave-12-volcengine-asr-hotwords/ACCEPTANCE_REPORT.md)
- `2026-12-05`：**`v1.7.0` 正式发布（Wave 13 前端视觉焕新与 Figma Screen A~K 1:1 还原）** — [v1.7.0 发布说明](planning/progress/2026-12-05/v1.7.0-release/RELEASE_NOTES_v1.7.0.md) · [WAVE_13_PLAN](planning/WAVE_13_PLAN.md) · [Wave 13 验收报告](planning/progress/2026-12-05/wave-13-ui-visual-refresh/ACCEPTANCE_REPORT.md) · [CI Run 47528383319](https://github.com/nieshengkang/meeting-copilot/actions/runs/47528383319)
- **终端用户安装**：`v1.7.0` 已发布至 [GitHub Release](https://github.com/nieshengkang/meeting-copilot/releases/tag/v1.7.0)，安装包 `Meeting-Copilot-Setup-1.7.0-x64.exe`（258.37 MB，SHA256 `623E3A389A19CD0683BF8E2BE1DCD1E242195899B27783568FFB93448DEC38DE`），同时提供 `SHA256SUMS.txt`。
- **桌面启动 & 打包复现**：源码态生产模式双击 `start-desktop.bat`（开发调试模式运行 `start-desktop.bat --dev`）；Windows 本地一键重建安装包执行 `powershell -ExecutionPolicy Bypass -File scripts\build-win-installer.ps1`。
- **分支策略**：`v1.7.0` 已由 `chore/v1.7.0-release` 通过 PR 同步 `main` 与 `develop`；后续新需求继续在 `develop` 通过 PR / CI / Reviewer / CTO 审批流推进。
