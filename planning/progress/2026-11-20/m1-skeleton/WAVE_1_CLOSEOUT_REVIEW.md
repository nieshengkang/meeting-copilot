# Wave 1（M1 骨架）收尾集成审查报告

- **审查日期**：2026-11-20
- **审查对象**：`develop` HEAD `a3e6b3a`（已合入 PR `#1` / `#2` / `#3`）
- **审查结论**：**Wave 1 全部 3 项任务达成 DoD，全量 CI 与 Windows 本机跨进程联调通过；允许收口，不自动启动 Wave 2、不发布 `main`**

---

## 1. 已合入 PR 与提交核对

| Issue | PR | Merge Commit | 角色与范围 | 审查与修复闭环 |
|---|---|---|---|---|
| `M1-QA-001` | `#1` | `dd89bc8` | QA（`tools/`, `e2e/`, `ci.yml`） | 0 Blocking / 0 High；顺带修复 `paths-filter` `pull-requests: read` 权限 |
| `M1-BE-001` | `#2` | `f28a201` | Backend（`backend/**`） | 初审拦截 1B（缺失本地 CORS）+ 2H（`exc_info` 堆栈脱敏、Ollama 免 Key/环回免代理），commit `97c1d7b` 全部修复并复审通过 |
| `M1-FE-001` | `#3` | `a3e6b3a` | Frontend（`frontend/**`） | 初审拦截 1B（子进程管道未排空防死锁）+ 3H（`dirty` 防覆盖、启动失败清理孤儿进程、环回代理绕过），commit `cb5b124` 全部修复并复审通过 |

---

## 2. 自动化验证证据（精确命令与结果）

### 2.1 GitHub Actions `develop` Push 全量验收 CI（Linux）
- **Run**：https://github.com/nieshengkang/meeting-copilot/actions/runs/44710861357（HEAD `a3e6b3a`）
- **结果**：**6/6 全部 SUCCESS**（`changes` 按设计在 push 事件跳过以触发全量）：
  - `inventory`: **success** (5s)
  - `architecture-gate`: **success** (7s)
  - `governance-check`: **success** (4s)
  - `backend`: **success** (16s)
  - `frontend`: **success** (38s)
  - `contract-smoke`: **success** (17s)

### 2.2 本机 Windows 11 全量复测（`Python 3.13.14` / `Node v22.23.2`）
1. **架构门禁正反例测试**：`python -m unittest discover -s tools -p "test_*.py" -v`
   - **PASS**：`Ran 8 tests in 1.171s — OK`
2. **静态架构红线全仓扫描**：`python tools/check-architecture.py`
   - **PASS**：5 项规则全部执行，**0 skipped，0 violations**（`NO_WILDCARD_BIND` 27 文件、`NO_CROSS_DOMAIN_IMPORT` 2 文件、`NO_API_DIRECT_SQLITE` 7 文件、`NO_PROVIDER_IMPORT_API` 6 文件、`NO_RENDERER_NODE_IMPORT` 15 文件）
3. **后端单测与集成测试**：`.\backend\.venv\Scripts\pytest.exe backend/tests -v`
   - **PASS**：**`59 passed, 1 warning in 8.48s`**（0 failed, 0 skipped）
4. **跨进程契约冒烟测试**：`.\backend\.venv\Scripts\pytest.exe e2e/test_m1_contract_smoke.py -v`
   - **PASS**：**`5 passed in 6.24s`**（真实拉起 `python -m app.main` 随机端口，覆盖 `server.ready` 握手、`401`/`4401` 拒绝、SQLite 重启持久化、全盘零明文密钥扫描、Mock LLM `is_mock=true`、WS `status`/`ping-pong`/`control`）
5. **前端类型检查、单测与构建**：`npm ci` + `npm run typecheck` + `npm test` + `npm run build`
   - **PASS**：TS 零错误、Vitest **`27/27 passed`**（6 文件）、Vite 渲染层 + Electron 主进程编译成功
6. **编译后 Electron `BackendManager` ↔ 真实 Python 后端跨运行时联调**：
   - 使用编译产物 `frontend/dist-electron/backendManager.js` 真实拉起 `backend/.venv/Scripts/python.exe -u -m app.main`；
   - 实测输出：`baseUrl=http://127.0.0.1:49221`、`tokenLen=64`、`OPTIONS /api/v1/settings (Origin: null)` → `200`（`Access-Control-Allow-Origin: null` + `X-MC-Token` 放行）、`GET /api/v1/settings` → `200`、`POST /api/v1/connectivity/test (target=llm)` → `200 ok=true is_mock=true`、`mgr.stop()` 优雅清理无残留进程。

---

## 3. Anti-Fake 诚实边界与未验收项

| 类别 | 当前状态 | 说明 |
|---|---|---|
| 单元测试 / 契约冒烟 / 架构门禁 / 进程联调 | **已实测通过** | Linux CI + Windows 本机双重验证通过 |
| 模拟模式连通性（`provider=mock`） | **已实测通过** | 强制返回 `is_mock=true` 并显示「模拟模式」徽标 |
| 桌面 Electron GUI 窗口点按体验 & 真 DPAPI 加密持久化 | **待人工本机目视体验** | 本机已备好 `frontend/dist` 与 `backend/.venv`，可在命令行运行一次启动窗口点按验证 |
| 真实云端 LLM / 腾讯云 ASR API Key 联调 | **NOT_EXECUTED** | 需人工在设置页填入个人真实 Key 后实测 |
| Windows 声卡 WASAPI Loopback 采集 / 知识库 LanceDB | **NOT_IN_SCOPE（归 Wave 2 / 3）** | M1 骨架明确不包含 |

## 4. 遗留风险与后续关注项

1. **OD-001（Python 3.13 二进制依赖观察）**：规划 Wave 2（M2 知识库）前，需先验证 `lancedb`、`mammoth`、`jieba`、`rank_bm25` 在本机 Python `3.13.14` 下的 wheel 可用性。
2. **工作区环境状态**：主工作区 `f:\chongwu\meeting-copilot` 位于 `develop`，3 个 Wave 1 临时 Worktree（`wt-m1-be-001` / `wt-m1-fe-001` / `wt-m1-qa-001`）已全部清理删除。
