# Work State

> 唯一当前状态入口。严禁靠聊天历史推测项目进度；本文件保持“一页纸”精简，历史版本归档至 `planning/history/`。

- **PROJECT**: `Meeting Copilot（会议需求评审助手 V1.0）`
- **MODE**: `FULL`
- **STATE_VERSION**: `8.0`
- **UPDATED_AT**: `2026-11-21`
- **CURRENT_PHASE**: `W3_INTEGRATION_REVIEW_COMPLETED`
- **CURRENT_STATUS**: `WAVE_4_MVP_DONE_AWAITING_CLOSEOUT_PR_AND_WAVE_5_DIRECTION`
- **VERIFIED_BASELINE**: `develop HEAD 2ab582c（PR #18/#16/#17 已按序合入），GitHub Actions 全量 CI Run 44888877363 6/6 SUCCESS；Windows 本机全量复测（架构门禁 10/10 + 0 违规、后端 159/159、M1~M4 跨进程冒烟 18/18、前端 72/72 + build、PRD 场景 B 端到端 RAG 解释与追问联调）全部通过 —— MVP 里程碑达成`
- **NEXT_PHASE**: `合入 Wave 4 纯文档收尾 PR 后，按 CTO 指示在本机打开 Electron 体验完整 MVP，或进入 W4 规划 Wave 5（M5 V1.0 收官：会后纪要导出/历史会议全文搜索/术语表与费用统计）`
- **CURRENT_AUTHORIZATION**: `已批准合并 PR #18/#16/#17 至 develop 并执行 Wave 4 收尾集成审查；尚未授权合并收尾文档 PR、规划/启动 Wave 5 或发布 main`

---

## 1. 当前结论与进行中事项

- **Wave 1~4（M1 骨架 + M2 知识库 + M3 实时转写 + M4 MVP 核心）**：**`12/12 DONE`**（详细验收证据见 [WAVE_4_CLOSEOUT_REVIEW.md](planning/progress/2026-11-21/m4-mvp-explain-ask-overlay/WAVE_4_CLOSEOUT_REVIEW.md)）。
- 目录计数：`DONE 12 / IN_PROGRESS 0 / BLOCKED 0 / BACKLOG 1（M5 V1.0 增强）`。
- 前一版状态已归档至 [WORK_STATE_v7.0_BEFORE_WAVE4_CLOSEOUT.md](planning/history/WORK_STATE_v7.0_BEFORE_WAVE4_CLOSEOUT.md)。

## 2. 当前阻断（Blockers）与待人工裁决

- **阻断**：无（0 Blocking）。

## 3. 已验证里程碑与证据索引

- `2026-11-20`：**W0 立项校验通过** — [W0_BOOTSTRAP_VALIDATION.md](planning/W0_BOOTSTRAP_VALIDATION.md)
- `2026-11-20`：**Wave 1（M1 骨架）收尾通过** — [WAVE_1_CLOSEOUT_REVIEW.md](planning/progress/2026-11-20/m1-skeleton/WAVE_1_CLOSEOUT_REVIEW.md) + [CI Run 44710861357](https://github.com/nieshengkang/meeting-copilot/actions/runs/44710861357)
- `2026-11-20`：**Wave 2（M2 知识库）收尾通过** — [WAVE_2_CLOSEOUT_REVIEW.md](planning/progress/2026-11-20/m2-knowledge-base/WAVE_2_CLOSEOUT_REVIEW.md) + [CI Run 44734372182](https://github.com/nieshengkang/meeting-copilot/actions/runs/44734372182)
- `2026-11-21`：**Wave 3（M3 实时链路）收尾通过** — [WAVE_3_CLOSEOUT_REVIEW.md](planning/progress/2026-11-21/m3-realtime-audio-asr/WAVE_3_CLOSEOUT_REVIEW.md) + [CI Run 44865933248](https://github.com/nieshengkang/meeting-copilot/actions/runs/44865933248)
- `2026-11-21`：**Wave 4（M4 MVP 核心）收尾通过** — [WAVE_4_CLOSEOUT_REVIEW.md](planning/progress/2026-11-21/m4-mvp-explain-ask-overlay/WAVE_4_CLOSEOUT_REVIEW.md) + [CI Run 44888877363](https://github.com/nieshengkang/meeting-copilot/actions/runs/44888877363)

## 4. 遗留风险与红线提醒

- 默认 LLM / Embedding 为确定性 Mock（`is_mock=true`）；真实付费云端 API Key 与桌面 Electron GUI / 悬浮窗点按体验待人工实测；
- `develop` 用于研发集成，`main` 仍未授权发布。
