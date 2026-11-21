# Work State

> 唯一当前状态入口。严禁靠聊天历史推测项目进度；本文件保持“一页纸”精简，历史版本归档至 `planning/history/`。

- **PROJECT**: `Meeting Copilot（会议需求评审助手 V1.0）`
- **MODE**: `FULL`
- **STATE_VERSION**: `5.0`
- **UPDATED_AT**: `2026-11-20`
- **CURRENT_PHASE**: `W4_NEXT_WAVE_PLANNING`
- **CURRENT_STATUS**: `WAVE_3_PLANNED_AWAITING_PLAN_APPROVAL_AND_START_GATE`
- **VERIFIED_BASELINE**: `develop HEAD 9902ff3（Wave 1 + Wave 2 PR #1~#9 全部合入），GitHub Actions 全量 CI Run 44734372182 6/6 SUCCESS；OD-001 已彻底关闭（pyaudiowpatch 0.2.12.9-cp313 与 soxr 1.1.0-cp312-abi3 在 Python 3.13.14 均实测通过）`
- **NEXT_PHASE**: `人工 CTO 审阅并批准合入 Wave 3 规划 PR（含 Contract 03 与 3 份 Issue 规格）；另行确认是否批准启动 Wave 3 开发`
- **CURRENT_AUTHORIZATION**: `已批准合并 PR #9、核验 OD-001 M3 音频依赖并规划 Wave 3（纯文档）；尚未授权合并 Wave 3 规划 PR、启动 Wave 3 编码或发布 main`

---

## 1. 当前结论与进行中事项

- **Wave 1（M1 骨架）**：`3/3 DONE`；**Wave 2（M2 知识库）**：`3/3 DONE`。
- **Wave 3（M3 实时链路）**：规划与前后端通信契约 [03-Realtime-Audio-ASR-Contract-v0.1.md](docs/04-api/03-Realtime-Audio-ASR-Contract-v0.1.md) 已完成（详见 [WAVE_3_PLAN.md](planning/WAVE_3_PLAN.md)），拆出 3 个零文件冲突任务：`M3-BE-001`、`M3-FE-001`、`M3-QA-001`。**零业务代码改动**。
- 目录计数：`DONE 6 / READY 3（待批启动） / IN_PROGRESS 0 / BLOCKED 0 / BACKLOG 3`。

## 2. 当前阻断（Blockers）与待人工裁决

- **阻断**：无（0 Blocking）。`OD-001` 已全部关闭。
- **契约增量说明**：为支持腾讯云实时语音识别 WS v2（`wss://asr.cloud.tencent.com/asr/v2/{appid}`），Contract 03 在 `settings.asr` 中向后兼容增补非敏感可选字段 `app_id`（默认空串）。

## 3. 已验证里程碑与证据索引

- `2026-11-20`：**W0 立项校验通过** — [W0_BOOTSTRAP_VALIDATION.md](planning/W0_BOOTSTRAP_VALIDATION.md)
- `2026-11-20`：**Wave 1（M1 骨架）收尾通过** — [WAVE_1_CLOSEOUT_REVIEW.md](planning/progress/2026-11-20/m1-skeleton/WAVE_1_CLOSEOUT_REVIEW.md) + [CI Run 44710861357](https://github.com/nieshengkang/meeting-copilot/actions/runs/44710861357)
- `2026-11-20`：**Wave 2（M2 知识库）收尾通过** — [WAVE_2_CLOSEOUT_REVIEW.md](planning/progress/2026-11-20/m2-knowledge-base/WAVE_2_CLOSEOUT_REVIEW.md) + [CI Run 44734372182](https://github.com/nieshengkang/meeting-copilot/actions/runs/44734372182)
- `2026-11-20`：**Wave 3（M3 实时链路）规划与契约 03 定稿** — [WAVE_3_PLAN.md](planning/WAVE_3_PLAN.md) + [Contract 03](docs/04-api/03-Realtime-Audio-ASR-Contract-v0.1.md)

## 4. 遗留风险与红线提醒

- 规划 PR 批准 ≠ 自动启动 Wave 3 编码；
- 监听默认不保存原始音频；Mock / Replay 模拟模式须全程明示 `is_mock: true`，不冒充真实 Windows WASAPI 声卡或真实腾讯云 ASR；
- `develop` 用于研发集成，`main` 未授权发布。
