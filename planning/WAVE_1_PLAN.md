# Wave 1 研发计划（对应里程碑 M1：桌面与本地服务骨架）

- **状态**：`EXECUTION_READY`（等待人工 CTO 批准启动开发）
- **目标**：交付一个**可启动、安全鉴权、设置可持久化、密钥加密不落明文、可跑通连通性测试（含模拟模式标注）与 WebSocket 心跳状态通道、且 CI 自动化门禁全绿**的空壳应用。

---

## 1. 本波做什么 / 明确不做什么

### 本波承诺范围（In Scope）
1. **后端本地服务骨架（`M1-BE-001`）**：
   - FastAPI 服务仅监听 `127.0.0.1`（拒绝 `0.0.0.0`），支持随机端口与 `stdout` 就绪握手信号；
   - `X-MC-Token` REST 鉴权与 `/ws/events` Token 校验（失败 `401` / `4401`）；
   - SQLite 存储非敏感设置（`GET/PUT /api/v1/settings`）；
   - 运行期内存密钥接收接口（`PUT /api/v1/runtime/secrets`，不落盘、日志脱敏）；
   - 连通性测试接口（`POST /api/v1/connectivity/test`）+ ASR/LLM/Embedding Provider 抽象（内置 Mock 实现 + OpenAI 兼容真实 HTTP 测试能力）；
   - WebSocket `/ws/events` 基础状态推送、心跳 `ping/pong` 与 `control` 状态机回执。
2. **前端桌面壳与设置页（`M1-FE-001`）**：
   - Electron 主进程 + TypeScript + Preload（`window.copilotBridge`）+ React/Vite/Tailwind/Zustand 渲染层；
   - 主进程启动与守护 Python 子进程（随机端口 + 高熵 Token + 健康检查 + 退出清理）；
   - Electron `safeStorage`（Windows DPAPI）加密保存/读取 API Key，并在后端就绪与设置保存时同步到 Python 内存；
   - 主窗口导航框架（会议页占位壳 / 知识库占位 / 历史占位 / **完整可用的设置页**，含服务商配置、多模型档案、测试连接按钮及清晰的「模拟模式」徽标）；
   - WebSocket 客户端自动连接与状态栏实时连接/后端状态指示。
3. **架构门禁与端到端冒烟（`M1-QA-001`）**：
   - `tools/check-architecture.py` 及其反例自测（验证 `0.0.0.0` 拦截、`domain` 跨引用拦截、`api` 直连 SQLite 拦截、`frontend/src` 直接 import `electron/fs` 拦截）；
   - 跨进程真实 HTTP + WebSocket 契约冒烟测试（`e2e/test_m1_contract_smoke.py`，拉起真实 Python 后端进程验证握手、401 拒绝、设置读写、密钥不落盘与日志脱敏、Mock 连通性测试、WS 状态/心跳）；
   - 将真实 Python pytest、前端 typecheck/test/build、架构门禁与契约冒烟接入 `.github/workflows/ci.yml`。

### 本波明确不做（Out of Scope）
- 不做 `.docx`/`.md` 知识库解析与 LanceDB 向量检索（归 Wave 2 / M2）；
- 不做 Windows 声卡 WASAPI Loopback 采集与腾讯云真实 ASR 音频推流（归 Wave 3 / M3）；
- 不做语义分段、RAG 解释、追问与悬浮窗（归 Wave 4 / M4）；
- 不做会后纪要与 PyInstaller 最终安装包打包（归 M5/发布阶段）。

---

## 2. 并行协作与文件所有权防冲突

三个任务严格分目录，**零文件写冲突**，全部满足 `READY` 条件：

| Issue | 角色 | 允许目录 | 禁止目录 | 依赖关系 |
|---|---|---|---|---|
| [M1-BE-001](issues/wave-1/M1-BE-001.md) | Backend | `backend/**` | `frontend/**`, `tools/**`, `e2e/**` | 依赖 Contract 01（已就绪） |
| [M1-FE-001](issues/wave-1/M1-FE-001.md) | Frontend | `frontend/**` | `backend/**`, `tools/**`, `e2e/**` | 依赖 Contract 01（已就绪，可并行） |
| [M1-QA-001](issues/wave-1/M1-QA-001.md) | QA | `tools/**`, `e2e/**`, `.github/workflows/ci.yml` | `backend/app/**`, `frontend/src/**` | 架构脚本可立即启动；CI 联调与跨进程冒烟在 `M1-BE-001` 合入 `develop` 后验证收口 |

## 3. 验收与合入策略

- 每个任务在独立 Worktree + 独立分支上实现，向 `develop` 提 PR；
- 独立 AI Reviewer 对每个 PR 做只读审查，全部通过并经人工 CTO 批准后合入 `develop`；
- 三个 PR 合入后进入 `W3 INTEGRATION_REVIEW`，并在你本机真启动一次 Electron + Python，确认窗口拉起、设置保存、重启保留密钥与 WS 绿灯，证据归档到 `planning/progress/2026-11-20/m1-skeleton/`。
