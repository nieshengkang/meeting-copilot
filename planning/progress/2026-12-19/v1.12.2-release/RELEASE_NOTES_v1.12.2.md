# Meeting Copilot `v1.12.2` Release Notes

- **Version**: `v1.12.2`
- **Release Date**: `2026-12-19`
- **Release Branch**: `chore/v1.12.2-release`（基于 `develop` `067db2f`，完整合入 Wave 20 PR `#119`）
- **Release PRs**: 待创建（→ `main`；→ `develop`）
- **Installer Artifact**: `Meeting-Copilot-Setup-1.12.2-x64.exe`
- **Installer Size**: `262.07 MB`（274,800,354 bytes）
- **Installer SHA256**: `1A6B288DE470C5B43613B049B0756EBDF9BD7F1E526C132C56966F36F3C89B64`

---

## 1. 本版核心亮点（Wave 20 · 本地只读 MCP Server）

1. **本地只读 MCP Server（`M20-BE-001`，CCR-013 / 22 号裁决，PR #119）**
   - `python -m app.mcp_server`：**stdio JSON-RPC 2.0** 帧（`initialize` / `tools/list` / `tools/call`），由外部 MCP 客户端（Claude Desktop / Cursor / DeepSeek Harness）自行拉起；**不随桌面端启动、不监听端口、不需要 `MC_AUTH_TOKEN`**；
   - 以 `mode=ro` + `PRAGMA query_only=ON` **只读**打开 `MC_DATA_DIR/meeting_copilot.db`；不写数据、不读密钥、**无网络**；
   - **8 个只读工具**：`list_meetings`、`get_meeting`、`get_transcript`、`get_summary`、`search_meetings`、`search_kb`、`list_terms`、`get_usage`；
   - `search_kb` 仅**本地 BM25**（`jieba` + `rank_bm25`，`is_mock: true`），不做向量检索；
   - **不暴露**：`explanations` / `meeting_qas` / `utterance_voiceprints` / `app_settings` 原文 / 密钥 / 原始音频路径；
   - 返回上限：`get_transcript` 200 句/页、单条 `content` ≤ 4,000 字符；**零新增依赖**（自实现 JSON-RPC 帧，不引 `mcp` SDK）。
2. **启动器与配置指南（`M20-BE-002`）**
   - 安装包随 `meeting-copilot-mcp.cmd`（extraResources，`resources\meeting-copilot-mcp.cmd`）；冻结后端支持 `--mcp`（`entry_packaged.py`）；
   - `docs/09-deployment/02-本地只读MCP-Server配置指南-v1.0.md`：Claude Desktop / Cursor / **DeepSeek Harness**（`@deepseek-ai/dsh-mcp-client`）配置示例 + 8 工具表 + 边界；
   - Contract 01 新增 §3.8（本地只读 MCP 进程 stdio）+ §5；`AGENTS.md` §6 新增 22 号裁决索引。
3. **全量门禁与验收归档（`M20-QA-001`）**
   - 只读断言 / 不暴露哨兵 / WAL 并发冒烟 / 子进程 stdio 冒烟；**三轮独立 Reviewer 复审「建议合并」**；后端 446 passed（含 MCP 27 用例）、架构 5/5、e2e 34、前端 57 files / 298 passed；
   - 台账：`WORK_STATE.md` 70.0、`ISSUE_CATALOG.csv` M20-BE-001 / M20-BE-002 / M20-QA-001 → DONE（**DONE 85 / BACKLOG 1 / SUPERSEDED 1**）。

零新增后端依赖；`SCHEMA_VERSION = 7` 不变；零 Schema / 零 REST / WS 变更；零前端改动。

---

## 2. 安装包下载与校验

> 从 [GitHub Release v1.12.2](https://github.com/nieshengkang/meeting-copilot/releases/tag/v1.12.2) 下载后，建议在 Windows PowerShell 核对 SHA256 与 `SHA256SUMS.txt`：

```powershell
Get-FileHash .\Meeting-Copilot-Setup-1.12.2-x64.exe -Algorithm SHA256
```

| 文件 | 大小 | SHA256 |
| --- | --- | --- |
| `Meeting-Copilot-Setup-1.12.2-x64.exe` | `262.07 MB` | `1A6B288DE470C5B43613B049B0756EBDF9BD7F1E526C132C56966F36F3C89B64` |
| `SHA256SUMS.txt` | — | 同 Release 页面附带校验文本 |
| `latest.yml` / `Meeting-Copilot-Setup-1.12.2-x64.exe.blockmap` | — | 更新资产（供 `OD-041` 落地后使用；本次客户端不读取） |

---

## 3. 版本号对齐说明

- `backend/app/__init__.py` `APP_VERSION`、`backend/pyproject.toml`：`1.12.1` → `1.12.2`
- `frontend/package.json` / `package-lock.json` / `public/splash.html` / `src/App.tsx` 兜底版本 / `electron/backendManager.ts` 兜底 / `utils/figmaDemoSeed.ts`（DEV）/ `tests/wave15LoadingAndFirstLaunch.test.tsx` 版本断言

---

## 4. 全量门禁与构建实测基线

| 检查项 | 命令 | 结果 |
| --- | --- | --- |
| 架构门禁 | `python tools/check-architecture.py` | **5/5 PASSED**，0 违规 |
| 治理与评测单测 | `python -m unittest discover -s tools -p "test_*.py"` | **47 OK** |
| 后端 | `pytest backend/tests -q` | **446 passed** |
| e2e | `pytest e2e -q -rs` | **34 passed，0 skip** |
| 前端 | `npm --prefix frontend run typecheck` / `test` / `build` | **PASS · 57 files / 298 passed · PASS** |
| PyInstaller 冻结后端真冒烟 | `scripts\build-win-installer.ps1` `[3/8]` | **12/12 PASS** |
| 更新资产一致性核验 | `scripts\acceptance\verify-update-assets.ps1` `[8/8]` | **PASS 11 / FAIL 0 / SKIP 3** |
| 包内 MCP 启动器 | `win-unpacked\resources\meeting-copilot-mcp.cmd` 存在性断言 | **PASS** |
| Windows NSIS 打包 | `powershell -ExecutionPolicy Bypass -File scripts\build-win-installer.ps1` | **PASS**（`Meeting-Copilot-Setup-1.12.2-x64.exe`，`262.07 MB`，未签名） |

---

## 5. 测试范围与真假边界说明（Anti-Fake Honest Statement）

- **REAL**：冻结 PyInstaller 后端 12 项冒烟、NSIS 打包与更新资产核验、`python -m app.mcp_server` 子进程 stdio 冒烟、PR 与 `develop` 全量 CI 门禁。
- **MOCK / SYNTHETIC**：LLM / Embedding / ASR 为 Mock 或回放；前端 Vitest 运行于 jsdom + Mock IPC/API。
- **NOT_EXECUTED**：真实 Claude Desktop / Cursor / DeepSeek Harness 客户端联调、真实安装包内 `meeting-copilot-backend.exe --mcp` 冻结路径验证、真实更新下载 / 安装（`OD-041`）、代码签名与验签（`OD-042`）、`M17-QA-003` 真机验收。

---

## 6. 已知限制与跟进

- **未签名**：安装时 Windows SmartScreen 可能拦截；`OD-042` 证书落地后重新打包。
- **未配置更新源**：`OD-041` 未落地前不注入 `MC_UPDATE_URL`，客户端不发起更新请求。
- **MCP 不暴露**：解释卡片 / 追问记录 / 声纹向量 / `app_settings` 原文 / 密钥 / 原始音频路径（22 号裁决 §2 第 5 条）。
- 详见 [Wave 20 验收报告](../wave-20-local-mcp/ACCEPTANCE_REPORT.md) 与 [22 号裁决](../../../docs/01-prd/22-Wave20-本地只读MCP-Server增量裁决-v1.0.md)。
