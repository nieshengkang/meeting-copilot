# Work State

> 唯一当前状态入口。严禁靠聊天历史推测项目进度；本文件保持“一页纸”精简，历史版本归档至 `planning/history/`。

- **PROJECT**: `Meeting Copilot（会议需求评审助手 V1.0）`
- **MODE**: `FULL`
- **STATE_VERSION**: `7.0`
- **UPDATED_AT**: `2026-11-21`
- **CURRENT_PHASE**: `W4_NEXT_WAVE_PLANNING`
- **CURRENT_STATUS**: `WAVE_4_MVP_PLANNED_AWAITING_PLAN_APPROVAL_AND_START_GATE`
- **VERIFIED_BASELINE**: `develop HEAD bd856fd（Wave 1 + Wave 2 + Wave 3 PR #1~#14 全部合入），GitHub Actions 全量 CI Run 44865933248 6/6 SUCCESS；本机 Realtek WASAPI 声卡硬件枚举、M1+M2+M3 14/14 跨进程冒烟与 139/139 后端 + 61/61 前端测试全通`
- **NEXT_PHASE**: `人工 CTO 审阅并批准合入 Wave 4（M4 MVP）规划 PR（含 Contract 04 与 3 份 Issue 规格）；另行确认是否批准启动 Wave 4 开发`
- **CURRENT_AUTHORIZATION**: `已批准合并 PR #14 并规划 Wave 4（M4 MVP 纯文档）；尚未授权合并 Wave 4 规划 PR、启动 Wave 4 编码或发布 main`

---

## 1. 当前结论与进行中事项

- **Wave 1（M1 骨架）**：`3/3 DONE`；**Wave 2（M2 知识库）**：`3/3 DONE`；**Wave 3（M3 实时链路）**：`3/3 DONE`。
- **Wave 4（M4 人话解释、追问与悬浮窗 —— MVP 核心里程碑）**：规划与前后端通信契约 [04-Semantic-Explain-Ask-Overlay-Contract-v0.1.md](docs/04-api/04-Semantic-Explain-Ask-Overlay-Contract-v0.1.md) 已完成（详见 [WAVE_4_PLAN.md](planning/WAVE_4_PLAN.md)），拆出 3 个零文件冲突任务：`M4-BE-001`、`M4-FE-001`、`M4-QA-001`。**零业务代码改动**。
- 目录计数：`DONE 9 / READY 3（待批启动） / IN_PROGRESS 0 / BLOCKED 0 / BACKLOG 1（M5）`。

## 2. 当前阻断（Blockers）与待人工裁决

- **阻断**：无（0 Blocking）。

## 3. 已验证里程碑与证据索引

- `2026-11-20`：**W0 立项校验通过** — [W0_BOOTSTRAP_VALIDATION.md](planning/W0_BOOTSTRAP_VALIDATION.md)
- `2026-11-20`：**Wave 1（M1 骨架）收尾通过** — [WAVE_1_CLOSEOUT_REVIEW.md](planning/progress/2026-11-20/m1-skeleton/WAVE_1_CLOSEOUT_REVIEW.md) + [CI Run 44710861357](https://github.com/nieshengkang/meeting-copilot/actions/runs/44710861357)
- `2026-11-20`：**Wave 2（M2 知识库）收尾通过** — [WAVE_2_CLOSEOUT_REVIEW.md](planning/progress/2026-11-20/m2-knowledge-base/WAVE_2_CLOSEOUT_REVIEW.md) + [CI Run 44734372182](https://github.com/nieshengkang/meeting-copilot/actions/runs/44734372182)
- `2026-11-21`：**Wave 3（M3 实时链路）收尾通过** — [WAVE_3_CLOSEOUT_REVIEW.md](planning/progress/2026-11-21/m3-realtime-audio-asr/WAVE_3_CLOSEOUT_REVIEW.md) + [CI Run 44865933248](https://github.com/nieshengkang/meeting-copilot/actions/runs/44865933248)
- `2026-11-21`：**Wave 4（M4 MVP 核心）规划与契约 04 定稿** — [WAVE_4_PLAN.md](planning/WAVE_4_PLAN.md) + [Contract 04](docs/04-api/04-Semantic-Explain-Ask-Overlay-Contract-v0.1.md)

## 4. 遗留风险与红线提醒

- 规划 PR 批准 ≠ 自动启动 Wave 4 编码；
- 严守反幻觉铁律：知识库无命中时必须输出「知识库中未找到相关内容」，严禁编造 PRD 出处；
- `develop` 用于研发集成，`main` 未授权发布。
