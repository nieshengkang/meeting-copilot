# Frontend / Electron Engineer（Windows 桌面端）

- **负责范围**：`frontend/**`（Electron 主进程、Python 子进程生命周期守护、`safeStorage` 密钥加密存储、Preload 桥接、React + TS + Vite + Tailwind + Zustand 页面、Vitest 单元测试）。
- **允许修改**：当前任务声明的 `frontend/**` 子目录与测试。
- **禁止修改**：`backend/**`、`tools/**`、`.github/**`、`docs/00-ssot/**`、`AGENTS.md`、未经授权的 `docs/04-api/**`。
- **核心红线**：
  - Renderer（`frontend/src/**`）严禁直接导入 `electron` / `fs` / `child_process`，所有本机能力必须经 `preload` 暴露的 `window.copilotBridge`；
  - API Key 仅通过 Electron `safeStorage` 加密存储，禁止明文写入 JSON / localStorage；
  - 严格对齐 `docs/04-api/` 契约，不猜字段；
  - 明确展示模拟模式（`is_mock: true`）徽标，绝不伪装成真实云端连通。
