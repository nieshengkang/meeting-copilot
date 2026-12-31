# Wave 32 未执行验证矩阵（M32-OPS-001 / UNEXECUTED_MATRIX）

- **汇总日期**：2026-12-31
- **工作树 / 分支**：`F:/chongwu-projects/meeting-copilot-w32-b4`（`feat/wave32-batch4`）
- **核心结论**：当前全部通过项均属于源码级隔离测试、合成夹具回放、JSDOM 组件渲染、`ASGI`/`127.0.0.1` 本地回环与隔离 stdio MCP 回归（`synthetic_only: true`、`not_b3_holdout: true`、`real_user_data_linkage: "NONE"`、`release_ready: false`）。以下高风险或真机环境项目**均未执行（`NOT_EXECUTED`）**，不得外推为可发布或真机通过。

| 类别 | 项目 | 状态 | 未执行原因与约束来源 | 后续放行前置条件 |
|---|---|---|---|---|
| 离线冻结构建 | `FROZEN-W32` PyInstaller `cp311` 7 变体构建与启动探测（`ordinary` / `missing_dep` / `w28`..`w32`） | `NOT_EXECUTED` | `APPROVALS.csv` 中 `FROZEN-W32` 处于待审/未授权隔离构建绝对路径状态；`M32-OPS-001` 禁止擅自运行 PyInstaller | 须人工 CTO 在 `DEV-IV` 显式授权仓外隔离目录绝对路径并批准 `FROZEN-W32` 后单独实测 |
| 离线冻结构建 | `FROZEN-W32` PyInstaller `cp313` 7 变体构建与启动探测 | `NOT_EXECUTED` | 同上（本次仅对 `backend/meeting_copilot_backend.spec` 执行无副作用静态 AST 校验，`pyinstaller_invoked: false`） | 同上 |
| 音频硬件采集 | 真实 Windows WASAPI Loopback（他人）与真实麦克风（我）40ms PCM 采集及热插拔 | `NOT_EXECUTED` | Wave 32 范围未涉及真实声卡采集链路，且工作区隔离运行不允许假借模拟音频替身冒充真机 | 须在真实 Windows 会议音频设备环境下按真实音频验收矩阵单独测试 |
| 云端模型与实时 ASR | 真实云端 LLM / Embedding / 豆包·百炼实时 ASR API Key 调用与计费链路 | `NOT_EXECUTED` | `M32-OPS-001` 严禁触发真实云端计费或使用真实凭据；`handoff` 图本身亦零 LLM/Embedding/ASR 外呼 | 须在真实联调验收窗口使用受控测试 Key 另行验证 |
| 外部 MCP 客户端联调 | 已登录/真实配置的外部 Codex CLI、Claude Desktop、Cursor 连接 `meeting-copilot-mcp` 与 `meeting-copilot-review` | `NOT_EXECUTED` | 本次仅运行隔离 Python stdio 客户端（`e2e/w32_mcp_compat.py` 与 `scripts/acceptance/w32_agent_smoke.py`），未连接真实外部客户端与外部大模型 | 须按部署文档另行开展外部客户端真实兼容测试 |
| 桌面 GUI 交互审批 | `app.review_mcp` 真实 Win32 `MessageBoxW` 人工点击弹窗与实际 Electron 主进程/剪贴板跨应用同步 | `NOT_EXECUTED` | 前端 51 项 UI 矩阵运行于 `jsdom_component_render` + 注入 `ClipboardWriter` 替身；`review_mcp` 在无头自动化中采用受控确认桩验证协议边界 | 须真实 Windows Electron 客户端 + 人工桌面上机实测 |
| 真实留出评测与真实数据 | `CCR-030 B3` 真实留出评审材料评测、真实会议 SQLite 数据库及 `%APPDATA%\Meeting Copilot` 目录联动 | `NOT_EXECUTED` | 红线严格禁止接触真实用户数据与留出集（本次 `%APPDATA%\Meeting Copilot` 全程未改动） | 须独立审批 `REAL` 验收与留出评测集后专人执行 |
| 真实对比实验 | `S14` 真机云端对比实验 | `NOT_EXECUTED` | 明确超出 Wave 32 范围，须独立立项审批 | 另案审批与执行 |
| 安装器与冷启动 | Electron NSIS/安装包 UAC 提权、签名打包与真机冷启动（`S7`） | `NOT_EXECUTED` | 本次仅执行了 `npm --prefix frontend run build`（Vite + Electron TypeScript 编译打包校验，未执行安装包封装与签名安装） | 另案打包签名并真机安装验证 |
| 集成发布动作 | `G1`/`G2` 保护基线正式落盘、默认编译开关开启（`MC_W32_HANDOFF_BUILD` / `W32_HANDOFF_BUILD`）、`MERGE` 合入 `develop` / `main` 与 `RELEASE` 发布 | `NOT_EXECUTED` | Stage 5 收口与 `RELEASE` 均不在 `M32-OPS-001` 授权范围；全部默认开关保持 `false` | 须 `M32-QA-001`、`M32-OPS-001` 证据齐备且 CI 全绿后，由人工 CTO 逐项签批 `MERGE` / `RELEASE` |
