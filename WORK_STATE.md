# Work State

> 唯一当前状态入口。严禁靠聊天历史推测项目进度；本文件保持“一页纸”精简，历史版本归档至 `planning/history/`。

- **PROJECT**: `Meeting Copilot（会议需求评审助手 V1.0）`
- **MODE**: `FULL`
- **STATE_VERSION**: `11.0`
- **UPDATED_AT**: `2026-11-23`
- **CURRENT_PHASE**: `V1_0_0_RELEASED`
- **CURRENT_STATUS**: `V1_0_0_PUBLISHED_TO_MAIN_AND_TAGGED`
- **VERIFIED_BASELINE**: `develop HEAD 8bcc7f4（PR #1~#26 全部合入）→ 经人工 CTO 批准发布至 main 并打 v1.0.0 标签；GitHub Actions CI Run 45122732245 全绿；自动化全量（175 BE + 86 FE + 21 E2E 0 skip + 10 Arch 0 violations）+ Windows 11 桌面真机实测（阿里云百炼 Paraformer ASR / 通义千问 Plus LLM / text-embedding-v4 三路真实云端连通 + DPAPI safeStorage 加密）全部通过`
- **NEXT_PHASE**: `V1.0.0 正式运行与用户反馈收集；后续按需启动 M6（重型本地声纹聚类离线包 / 打包安装包）规划`
- **CURRENT_AUTHORIZATION**: `已获人工 CTO 正式批准更新状态、合入 main 并打 v1.0.0 标签`

---

## 1. 当前结论与交付状态

- **V1.0 里程碑（Wave 1~5，M1~M5）**：**`15/15 DONE`**。
- **真机实测加固（PR `#25` & PR `#26`）**：
  - `PR #25`（`471b80c`）：修复 Electron `sandbox: true` 下 `preload.ts` 相对模块加载问题，并新增 Windows 一键启动脚本 `start-desktop.bat`。
  - `PR #26`（`8bcc7f4`）：升级 `httpx[socks]` 兼容 Clash/SOCKS5 代理、适配阿里云 `text-embedding-v4` 单批 10 条上限、新增 **阿里云百炼实时语音识别（Paraformer）**，并完成设置页吸顶与测试前自动保存交互优化。
- **真实云端联调签收（2026-11-23）**：人工 CTO 在 Windows 11 桌面真机完成阿里云百炼 **Paraformer 实时 ASR + 通义千问 Plus LLM + `text-embedding-v4` Embedding** 三路真实密钥连通测试，全部绿灯通过（`is_mock: false`）。
- 目录计数：`DONE 15 / READY 0 / IN_PROGRESS 0 / BLOCKED 0 / BACKLOG 0`。

## 2. 边界声明与后续 Backlog（M6 / V1.x）

- **已真机验证**：Windows 11 `Realtek(R) Audio` WASAPI 声卡枚举、Electron DPAPI `safeStorage` 加密存储、阿里云百炼 Paraformer ASR / 通义千问 LLM / Embedding 三路真实云端连通。
- **未执行项（透明保留）**：腾讯云实时 ASR 真实付费密钥联调（已通过签名算法与 Stub 单测，未配置真实腾讯云付费账号）；Electron 安装包打包签名（`electron-builder` NSIS 安装器归入后续打包阶段）。
- **延后范围**：重型本地声纹聚类模型（CAM++/3D-Speaker）按立项裁决归入 M6 离线包，V1.0 保留说话人手动改名与持久化。

## 3. 已验证里程碑与证据索引

- `2026-11-20`：**W0 立项校验通过** — [W0_BOOTSTRAP_VALIDATION.md](planning/W0_BOOTSTRAP_VALIDATION.md)
- `2026-11-20`：**Wave 1（M1 骨架）收尾通过** — [WAVE_1_CLOSEOUT_REVIEW.md](planning/progress/2026-11-20/m1-skeleton/WAVE_1_CLOSEOUT_REVIEW.md) + [CI Run 44710861357](https://github.com/nieshengkang/meeting-copilot/actions/runs/44710861357)
- `2026-11-20`：**Wave 2（M2 知识库）收尾通过** — [WAVE_2_CLOSEOUT_REVIEW.md](planning/progress/2026-11-20/m2-knowledge-base/WAVE_2_CLOSEOUT_REVIEW.md) + [CI Run 44734372182](https://github.com/nieshengkang/meeting-copilot/actions/runs/44734372182)
- `2026-11-21`：**Wave 3（M3 实时链路）收尾通过** — [WAVE_3_CLOSEOUT_REVIEW.md](planning/progress/2026-11-21/m3-realtime-audio-asr/WAVE_3_CLOSEOUT_REVIEW.md) + [CI Run 44865933248](https://github.com/nieshengkang/meeting-copilot/actions/runs/44865933248)
- `2026-11-21`：**Wave 4（M4 MVP 核心）收尾通过** — [WAVE_4_CLOSEOUT_REVIEW.md](planning/progress/2026-11-21/m4-mvp-explain-ask-overlay/WAVE_4_CLOSEOUT_REVIEW.md) + [CI Run 44888877363](https://github.com/nieshengkang/meeting-copilot/actions/runs/44888877363)
- `2026-11-21`：**Wave 5（M5 V1.0 增强收官）收尾通过** — [WAVE_5_CLOSEOUT_REVIEW.md](planning/progress/2026-11-21/m5-v1-enhancements/WAVE_5_CLOSEOUT_REVIEW.md) + [CI Run 44907865552](https://github.com/nieshengkang/meeting-copilot/actions/runs/44907865552)
- `2026-11-23`：**V1.0.0 正式发布签收（含真机真云端实测）** — [RELEASE_NOTES_v1.0.0.md](planning/progress/2026-11-23/v1.0.0-release/RELEASE_NOTES_v1.0.0.md) + [CI Run 45122732245](https://github.com/nieshengkang/meeting-copilot/actions/runs/45122732245)

## 4. 运维与启动速查

- **Windows 一键启动**：双击仓库根目录 `start-desktop.bat`（自动挂载 `backend/.venv` 与本地回环代理绕过）。
- **分支策略**：`main` 为正式发布基线（`v1.0.0`），后续新需求继续在 `develop` 集成并通过 PR/CI/审批合入。
