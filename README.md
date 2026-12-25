# Meeting Copilot — 会议需求评审助手（Windows 桌面端）

面向腾讯会议需求评审场景的本地「业务翻译官」：实时采集双路会议音频，将业务发言翻译成大白话，结合本地历史 PRD 标注出处并提示可提问题。

- **当前版本**：`v1.14.0`（2026-12-25 发版准备，合入 Wave 22 PR `#144` / `#145` / `#146` / `#147`：Schema v8 会后行动项与 4 套内置纪要模板、本机待办导出、MCP 可选扩展底座默认 `False` 8 工具、NSIS 安装器 MCP 占用保护）；安装包 `Meeting-Copilot-Setup-1.14.0-x64.exe`（262.32 MB，SHA256 `FB46172D…B9821D9`）
- **当前状态**：见 [WORK_STATE.md](WORK_STATE.md)（唯一状态入口）

## 技术栈

- **桌面前端**：Electron 34（Windows x64）+ React 18 + TypeScript + Vite 6 + Zustand + TailwindCSS + Radix UI
- **本地后端**：Python 3.11+（兼容本机 3.13）+ FastAPI + asyncio + SQLite（Schema v6）+ LanceDB + `rank_bm25` + `jieba` + `sherpa-onnx`（Pyannote 分割 + CAM++ 声纹）
- **实时 ASR**：火山引擎豆包 Seed-ASR（主力推荐）/ 阿里云百炼 / 腾讯云；**LLM 与 Embedding**：OpenAI 兼容端点
- **安全模型**：后端仅监听 `127.0.0.1` 随机端口 + 启动随机 Token 鉴权；API Key 由 Electron 原生 `safeStorage`（Windows DPAPI）加密存储，Python 不落明文；默认不保存原始音频

## 快速开始（源码态）

```powershell
# 1. 后端虚拟环境（Python 3.11+）
python -m venv backend\.venv
backend\.venv\Scripts\pip install -e .\backend[dev]

# 2. 前端依赖（Node 22）
npm --prefix frontend ci

# 3. 启动桌面端（默认 production：真实音频 + 真实 ASR/LLM/Embedding）
.\start-desktop.bat
# 开发调试模式（允许 Mock Provider）
.\start-desktop.bat --dev
```

首次进入：启动加载窗 → 首次欢迎页 → 「系统设置 → 模型与服务商」配置密钥并测试连接 → 「知识库」导入 PRD → 会议页开始记录。

## 构建与发布

```powershell
# 本地一键重建 Windows 安装包（声纹模型校验 → PyInstaller 冻结 → 冻结真冒烟 11 项 → 前端构建 → NSIS 打包 → SHA256）
powershell -ExecutionPolicy Bypass -File scripts\build-win-installer.ps1
```

发布流程与版本号同步清单见 [08-engineering §9](docs/08-engineering/README.md)；安装、升级、回滚与冒烟清单见 [部署 Runbook](docs/09-deployment/01-上线部署Runbook-v1.0.md)。

## 门禁命令

```powershell
python tools\check-architecture.py                                   # 架构静态门禁（5 条红线）
python -m unittest discover -s tools -p "test_*.py"                  # 门禁自测
pytest backend/tests                                                 # 后端单元 / 契约 / 集成
npm --prefix frontend run typecheck; npm --prefix frontend test; npm --prefix frontend run build
pytest e2e -v -rs                                                    # 跨进程契约冒烟
```

测试矩阵与 Mock / Real 边界见 [07-testing](docs/07-testing/README.md)。

## 目录结构

```text
backend/      Python FastAPI 本地服务（app/{core,api,domain,providers,storage}、tests、models/diarization）
frontend/     Electron 主进程（electron/）+ React 渲染层（src/{pages,components,stores,services,hooks}）+ tests
e2e/          跨进程契约冒烟（真实启动 Python 子进程）
tools/        架构静态门禁与自测
docs/         00-ssot / 01-prd / 02-architecture / 03-database / 04-api / 07-testing / 08-engineering / 09-deployment
planning/     Wave 计划、Issue 台账、CCR、OPEN_DECISIONS、progress 证据、history
scripts/      安装包构建、冻结冒烟、声纹模型下载与真机校验、验收脚本、Worktree 管理
```

## 项目真相源入口

| 优先级 | 文档 |
|---|---|
| 1 | [SSOT 业务基线 v1.0](docs/00-ssot/01-SSOT-Meeting-Copilot-v1.0.md) |
| 2 | [原始 PRD](docs/01-prd/01-PRD-Meeting-Copilot-v1.0.md) 与 [10~18 号增量裁决](docs/01-prd/README.md)（索引见 [AGENTS.md §6](AGENTS.md)） |
| 3 | [技术基线 v1.0](docs/02-architecture/01-技术基线-v1.0.md) · [UI 设计规范 v1.2](docs/02-architecture/03-企业级UI设计规范-v1.2.md) |
| 4 | [数据库 Schema v6](docs/03-database/README.md) |
| 5 | API 契约：[01 本地核心](docs/04-api/01-Local-Core-Contract-v0.1.md) · [02 知识库](docs/04-api/02-Knowledge-Base-Contract-v0.1.md) · [03 实时音频与 ASR](docs/04-api/03-Realtime-Audio-ASR-Contract-v0.1.md) · [04 解释 / 追问 / 悬浮窗](docs/04-api/04-Semantic-Explain-Ask-Overlay-Contract-v0.1.md) · [05 纪要 / 历史 / 术语 / 用量](docs/04-api/05-Summary-History-Glossary-Usage-Contract-v0.1.md) |
| 6 | [测试矩阵与验收标准](docs/07-testing/README.md) |
| 7 | [工程规范与门禁](docs/08-engineering/README.md) · [部署 Runbook](docs/09-deployment/01-上线部署Runbook-v1.0.md) |

协作与流程：[AI 红线 AGENTS.md](AGENTS.md) · [执行协议](WORK_EXECUTION_PROTOCOL.md) · [所有权](.ai/OWNERSHIP.md) · [人类 CTO 手册](HUMAN-CTO-GUIDE.md) · [CCR 台账](planning/ccr/)
