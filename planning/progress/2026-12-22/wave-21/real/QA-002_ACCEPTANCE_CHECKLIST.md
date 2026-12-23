# M21-QA-002 Windows 真机与发布缺口验收 — 待执行清单

- 任务卡：planning/issues/wave-21/M21-QA-002.md（P1 · QA / 人工验收）
- 日期：2026-12-22
- **状态：NOT_EXECUTED（无获授权真机/真实模型条件，未做任何真机实测）**

| AC | 验收项 | 状态 | 需要条件 |
|---|---|---:|---|
| AC-1 | 安装版四入口授权、双路、暂停恢复、晚开麦、网络中断、末句、连续两场、托盘退出与重启 | NOT_EXECUTED | Windows 安装版 + 真实 WASAPI 设备 |
| AC-2 | 真实 LLM segment.created→首个 explain.delta P50/P90、失败率与格式服从度（PRD G1 P90≤5s）；真实 Embedding 与 QA-001 共用模型报告 | NOT_EXECUTED | 获授权真实 LLM/Embedding Key |
| AC-3 | 对照 M17-QA-003，人工检查导出/PDF、腾讯时间基准、安装包 --mcp 与真实客户端握手（临时库）；OD-041/042 未决不填通过 | NOT_EXECUTED | 安装包 + 真实客户端 |
| AC-4 | 缺失真实条件列 NOT_EXECUTED，列明阻断与补测方式 | 已按本条登记 | — |

> 本文件仅为验收准备清单，不构成任何 PASS 结论。真机执行后再补脱敏截图、计时、PID/资源回收记录。
