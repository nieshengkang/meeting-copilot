# 文件所有权与审核归属 — Meeting Copilot

> 目标：支持 Backend / Frontend / QA 多角色并行而不互踩文件。共享文件与保护基线必须遵守唯一编辑者规则。

- **仓库代码与契约审核人**：`@nieshengkang`（见 `.github/CODEOWNERS`）

| 文件 / 目录范围 | 唯一编辑者与修改约束 |
|---|---|
| `WORK_STATE.md`、`planning/` 任务台账 | 主控 AI（Work / Orchestrator）；执行 Worker 只提交任务报告或进度证据，由主控统一更新台账 |
| `docs/00-ssot/**`、`docs/01-prd/**`、`AGENTS.md`、`docs/04-api/**` | 保护基线；任何变更必须走 CCR 与人工 CTO 批准 |
| `backend/**` | `Backend` 岗位（Python FastAPI / SQLite / LanceDB / Providers） |
| `frontend/**`（含 `frontend/electron/**` 与 `frontend/src/**`） | `Frontend` 岗位（Electron + React + TypeScript + Vite） |
| `tools/**`、`e2e/**`、`.github/workflows/**` | `QA` 岗位（架构静态门禁、契约冒烟、E2E 与 CI 流水线） |

## 共享文件交接规则
- 当 `M1-QA-001` 需要在 CI 中启用 `backend` / `frontend` 检查命令时，必须以 `M1-BE-001` / `M1-FE-001` 实际落地的 `pyproject.toml` 与 `package.json` 脚本为准；
- 任何跨前后端的 REST / WebSocket 字段变动，禁止私自在代码中加字段，必须先提 CCR 更新 `docs/04-api/01-Local-Core-Contract-v0.1.md`。
