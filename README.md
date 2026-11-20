# Meeting Copilot — 会议需求评审助手（Windows 桌面端）

面向腾讯会议需求评审场景的本地「业务翻译官」：实时采集双路会议音频，将业务发言翻译成大白话，结合本地历史 PRD 标注出处并提示可提问题。

## 技术栈
- **桌面前端**：Electron（Windows x64）+ React + TypeScript + Vite + Zustand + TailwindCSS
- **本地后端**：Python 3.11+（兼容本机 3.13）+ FastAPI + asyncio + SQLite + LanceDB + BM25
- **安全模型**：后端仅监听 `127.0.0.1` 随机端口 + 启动随机 Token 鉴权；API Key 由 Electron 原生 `safeStorage`（Windows DPAPI）加密存储，Python 不落明文

## 项目真相源入口
- 当前状态：[WORK_STATE.md](WORK_STATE.md)
- AI 必读红线：[AGENTS.md](AGENTS.md)
- 业务基线 SSOT：[docs/00-ssot/01-SSOT-Meeting-Copilot-v1.0.md](docs/00-ssot/01-SSOT-Meeting-Copilot-v1.0.md)
- 原始 PRD 与裁决：[docs/01-prd/01-PRD-Meeting-Copilot-v1.0.md](docs/01-prd/01-PRD-Meeting-Copilot-v1.0.md)、[docs/01-prd/10-立项前置裁决补充-v1.0.md](docs/01-prd/10-立项前置裁决补充-v1.0.md)
- 技术基线：[docs/02-architecture/01-技术基线-v1.0.md](docs/02-architecture/01-技术基线-v1.0.md)
- 首批通信契约：[docs/04-api/01-Local-Core-Contract-v0.1.md](docs/04-api/01-Local-Core-Contract-v0.1.md)
- 人类 CTO 手册：[HUMAN-CTO-GUIDE.md](HUMAN-CTO-GUIDE.md)
