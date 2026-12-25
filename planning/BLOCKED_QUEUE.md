# Blocked Queue（阻断队列）

| 任务 / 专题 | 阻断原因 | 负责解阻方（AI / 人工 CTO / 外部） | 关联 CCR 或 Decision | 登记日期 |
|---|---|---|---|---|
| M22-BE-003、M22-FE-001、M22-QA-001 | 核心主线已获 CTO 授权在隔离专题分支 `feat/wave-22-action-items-templates`（`..\wt-wave-22`）串行推进（方案 A 不新增桌面运行期开关）；`M22-BE-001` 已 `DONE`，当前依序等待 `M22-BE-002`（`READY`）及各自上游核心交付，不等待 MCP 扩展或 OPS | 各前置 Owner | [OD-044 CLOSED](OPEN_DECISIONS.md)、[CCR-024](ccr/CCR-024-structured-action-items-and-summary-templates-draft.md) | 2026-12-25 |
| M22-BE-004、M22-QA-002 | **暂不启动（另案放行）**。M22-GOV-002 二轮复审 `READY_FOR_CTO_FINAL_REVIEW` 仍保持 `REVIEW`；待人工 CTO 另行终审与单独开工授权、且 `M22-BE-002` 交付 v8 夹具后方可启动。`MCP_ACTION_ITEMS_BUILD_ENABLED` 默认 `False`；S10-A 与 S10-B 均 `NOT_EXECUTED` | 人工 CTO、Backend、QA | [OD-045 CLOSED](OPEN_DECISIONS.md)、[24 号裁决](../docs/01-prd/24-Wave22-MCP只读行动项查询增量裁决-v1.0.md)、[CCR-025](ccr/CCR-025-mcp-readonly-action-items-draft.md) | 2026-12-25 |
| M22-OPS-001 | **暂不启动（另案放行）**。未授权开工；获准后先验证 NSIS 钩子、目录与旧卸载器，再单验 S7，证据不足顺延 | 人工 CTO、Frontend 打包负责人 | OD-044 D-10、[计划 §2.2](WAVE_22_PLAN.md) | 2026-12-25 |
