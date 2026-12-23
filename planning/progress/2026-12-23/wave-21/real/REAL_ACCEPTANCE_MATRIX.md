# M21-QA-002 — Windows 真机与发布缺口验收矩阵（2026-12-23）

- **任务卡**：[M21-QA-002](../../../../issues/wave-21/M21-QA-002.md)
- **分支**：`feat/wave-21-ready-cards`
- **环境探测（本机实测，未触碰生产密钥与用户数据）**：
  - OS：Windows（PowerShell 5.1）
  - Node / npm：`v22.23.2` / `10.9.8`
  - Python：`3.13.14`
  - `C:\Users\Lenovo\AppData\Local\Programs`：未安装 `Meeting Copilot` 桌面版
  - 仓库内 `frontend/release/win-unpacked`：构建时间 `2026-12-10`（旧版 `v1.9.0` 产物，不含 Wave 20 `--mcp` 与 Wave 21 变更）
  - `OD-041`（自动更新源 `MC_UPDATE_URL`）：**OPEN（未决）**
  - `OD-042`（代码签名证书 `CSC_LINK`）：**OPEN（未决）**

> **Anti-Fake 声明**：本表严格区分「已验证」「源码态临时库冒烟」与「`NOT_EXECUTED`」。模拟响应、回放与源码态冒烟均**不得**替代真实 Windows 声卡、真实云端 Key 与 `v1.12.2+` 安装包验收。

## 1. 验收矩阵

| 项 | AC | 范围 / 场景 | 状态 | 已有证据或阻断原因 | 补测方式 |
|---|---|---|---|---|---|
| 1 | AC-1 | 安装版（`v1.12.2+`）四入口授权、双路音频采集（Loopback + 麦）、暂停恢复、晚开麦 | **`NOT_EXECUTED`** | 本机无 `v1.12.2+` 安装包，且自动化环境无法替代真人说话与真实 WASAPI 硬件 | 使用安装版 + 真实耳麦/会议音频逐入口录屏计时 |
| 2 | AC-1 | 弱网中断恢复、停录末句接收、连续两场会议隔离、真双窗口并发 | **`NOT_EXECUTED`** | 需双窗口人工操作与真实豆包 ASR 连接 | 在隔离测试配置下开两场会议 + 主/悬浮双窗并发记录 |
| 3 | AC-1 | 托盘结束会议、退出清理、进程与设备句柄释放（PID 核查） | **`NOT_EXECUTED`** | 需安装版真机进程核查 | 任务管理器 / `Get-Process` 记录退出前后 PID 与音频设备占用 |
| 4 | AC-2 | 真实 LLM `qwen-plus`：标记服从度、TTFT P50/P90 | **`PASS（沿用 M17-QA-003 AC-2）`** | 2026-12-23 `dashscope.aliyuncs.com` 5/5、`100%` 标记服从、`P50=2.51s` / `P90=5.45s`（冷连接口径获人工 CTO 接受）；详见 [REAL_CLOUD_EVAL_SUMMARY.md](../../v1.10.0-real-acceptance/REAL_CLOUD_EVAL_SUMMARY.md) | 若需端到端 `segment.created → explain.delta` 真机计时，随安装版一并复测 |
| 5 | AC-2 | 真实 Embedding `text-embedding-v4`：58 问检索基线与 `θ_v` 标定 | **`PASS（沿用 M17-QA-003 AC-3 / CCR-020）`** | `recall@5=0.989`、`MRR=0.935`、`引用覆盖率=1.000`；`VECTOR_THRESHOLD` 已校准至 `0.60`（PR `#124`） | 换用其他 Embedding 模型时必须重跑 `retrieval_eval.py` |
| 6 | AC-3 | 导出物（SRT/VTT/TXT/MD/DOCX/HTML）与桌面 PDF 目检 | **`PASS（沿用 M17-QA-003 AC-1）`** | 2026-12-23 人工 CTO 目测通过（样本校验 6/6；未归档 PDF 截图） | 建议补存 1 张桌面 PDF 截图完善证据链 |
| 7 | AC-3 | 腾讯 ASR 时间语义标定 | **`DEFERRED / NOT_EXECUTED`** | 主力使用豆包 ASR，人工 CTO 2026-12-23 裁决暂缓 | 如后续切换主力至腾讯 ASR，按 `M17-QA-003` AC-4 补测 |
| 8 | AC-3 | **源码态** `python -m app.mcp_server` 只读临时库握手（`initialize` + `tools/list`） | **`PASS（源码态临时库冒烟）`** | 2026-12-23 本机 `MC_DATA_DIR=%TEMP%\mc-qa002-mcp` 实测 `exit 0`，返回 8 个只读工具且协议版本 `2025-06-18`（**不代表**安装版 `--mcp` 已验） | 见下项 |
| 9 | AC-3 | **安装版** `meeting-copilot-mcp.cmd` / `entry_packaged --mcp` + 真实客户端（Claude Desktop / Cursor）握手 | **`NOT_EXECUTED`** | 本机无 `v1.12.2+` 安装包 | 安装新版 `.exe` 后仅挂载临时测试库执行握手并留存脱敏输出 |
| 10 | AC-3 | 诊断包脱敏抽查 | **`PASS（沿用 2026-12-14 抽查）`** | 见 [REAL_MACHINE_DIAGNOSTICS_CHECK.md](../../../2026-12-14/wave-18-real-acceptance/REAL_MACHINE_DIAGNOSTICS_CHECK.md)（本轮不重复计入） | — |
| 11 | AC-3 | 自动更新（`OD-041`）与代码签名（`OD-042`） | **`NOT_EXECUTED`（外部未决）** | 公开静态更新源与代码签名证书均未就绪 | 外部依赖裁决并配置 `MC_UPDATE_URL` / `CSC_LINK` 后再验 |
