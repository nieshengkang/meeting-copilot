# Work State

> 唯一当前状态入口。严禁靠聊天历史推测项目进度；本文件保持“一页纸”精简，历史版本归档至 `planning/history/`。

- **PROJECT**: `Meeting Copilot（会议需求评审助手 V1.0）`
- **MODE**: `FULL`
- **STATE_VERSION**: `3.0`
- **UPDATED_AT**: `2026-11-20`
- **CURRENT_PHASE**: `W4_NEXT_WAVE_PLANNING`
- **CURRENT_STATUS**: `WAVE_2_PLANNED_AWAITING_PLAN_APPROVAL_AND_START_GATE`
- **VERIFIED_BASELINE**: `develop HEAD e6451b8（Wave 1 PR #1~#4 全部合入），GitHub Actions 全量 CI Run 44710861357 6/6 SUCCESS；OD-001 M2 依赖（lancedb/pyarrow/numpy/lxml/mammoth/python-docx/rank-bm25/jieba）在 Python 3.13.14 干跑全过`
- **NEXT_PHASE**: `人工 CTO 审阅并批准合入 Wave 2 规划 PR（含 Contract 02 与 3 份 Issue 规格）；另行确认是否批准启动 Wave 2 开发`
- **CURRENT_AUTHORIZATION**: `已批准合并 PR #4、核验 OD-001 并规划 Wave 2（纯文档）；尚未授权合并 Wave 2 规划 PR、启动 Wave 2 编码或发布 main`

---

## 1. 当前结论与进行中事项

- **Wave 1（M1 骨架）**：`3/3 DONE`，已封板。
- **Wave 2（M2 知识库）**：规划与前后端契约 [02-Knowledge-Base-Contract-v0.1.md](docs/04-api/02-Knowledge-Base-Contract-v0.1.md) 已完成（详见 [WAVE_2_PLAN.md](planning/WAVE_2_PLAN.md)），拆出 3 个零文件冲突任务：`M2-BE-001`、`M2-FE-001`、`M2-QA-001`。**零业务代码改动**。
- 目录计数：`DONE 3 / READY 3（待批启动） / IN_PROGRESS 0 / BLOCKED 0 / BACKLOG 5`。

## 2. 当前阻断（Blockers）与待人工裁决

- **阻断**：无（0 Blocking）。
- **观察项**：`OD-001` 的 M2 依赖已全部清除；仅剩 M3 音频依赖（`pyaudiowpatch`/`soxr`）留待 Wave 3 规划前核验。

## 3. 已验证里程碑与证据索引

- `2026-11-20`：**W0 立项校验通过** — [W0_BOOTSTRAP_VALIDATION.md](planning/W0_BOOTSTRAP_VALIDATION.md)
- `2026-11-20`：**Wave 1（M1 骨架）收尾通过** — [WAVE_1_CLOSEOUT_REVIEW.md](planning/progress/2026-11-20/m1-skeleton/WAVE_1_CLOSEOUT_REVIEW.md) + [CI Run 44710861357](https://github.com/nieshengkang/meeting-copilot/actions/runs/44710861357)
- `2026-11-20`：**Wave 2（M2 知识库）规划与契约 02 定稿** — [WAVE_2_PLAN.md](planning/WAVE_2_PLAN.md) + [Contract 02](docs/04-api/02-Knowledge-Base-Contract-v0.1.md)

## 4. 遗留风险与红线提醒

- 规划 PR 批准 ≠ 自动启动 Wave 2 编码；
- Mock Embedding 须全程明示 `is_mock: true`，不冒充真实云端向量模型；
- `develop` 用于研发集成，`main` 未授权发布。
