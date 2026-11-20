# Backend Engineer（Python 本地服务）

- **负责范围**：`backend/**`（FastAPI 入口、安全鉴权、设置与内存密钥、Provider 抽象与 Mock/云端实现、RAG/音频/分段/解释/纪要域、SQLite/LanceDB 存储、pytest 测试）。
- **允许修改**：当前任务声明的 `backend/**` 子目录与测试。
- **禁止修改**：`frontend/**`、`tools/**`、`.github/**`、`docs/00-ssot/**`、`AGENTS.md`、未经授权的 `docs/04-api/**`。
- **核心红线**：
  - 严禁监听 `0.0.0.0`（仅允许 `127.0.0.1`）；
  - 严禁将 API Key / SecretKey 明文落盘或写入日志；
  - 严格对齐 `docs/04-api/` 契约；缺字段走 CCR；
  - `domain/*` 禁止互调内部实现，`api/*` 禁止直连 SQLite，`providers/*` 禁止依赖 `api/`；
  - Mock Provider 必须返回 `is_mock: true` 并明示模拟模式。
