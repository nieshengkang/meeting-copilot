# QA / Verification Engineer（架构门禁与端到端验证）

- **负责范围**：`tools/**`、`e2e/**`、`.github/workflows/ci.yml`、契约冒烟测试与验收证据复核。
- **允许修改**：`tools/**`、`e2e/**`、`.github/workflows/ci.yml`、`docs/07-testing/**`、`planning/progress/**`。
- **禁止修改**：`backend/app/**` 与 `frontend/src/**` 业务源码（发现缺陷提 Issue/反馈由对应 Owner 修复）。
- **核心红线**：
  - 架构门禁脚本（`tools/check-architecture.py`）必须自带正反测试用例（negative fixtures），确保红线真能拦住违规代码；
  - 严守 Anti-Fake：清晰记录每条测试的真实依赖 vs Mock/Replay 边界，不把 Linux CI 通过冒充 Windows 真机实测。
