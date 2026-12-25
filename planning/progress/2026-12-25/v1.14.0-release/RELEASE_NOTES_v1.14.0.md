# Meeting Copilot `v1.14.0` 发布说明（Wave 22）

- **发布日期**：`2026-12-25`（发版准备中，待人工 CTO 终审合入 `main` 与 `develop`）
- **安装包**：`Meeting-Copilot-Setup-1.14.0-x64.exe`（Windows x64 NSIS，**`275,064,043` 字节 / `262.32 MB`**）
- **SHA-256**：`FB46172DA7F5F991B926E40A1CB62B5F480621F102E4AAD83C748C327B9821D9`
- **SHA-512（Base64）**：`VB6ZnAcwTgPfJt20dngFu1rO5eV4UQdi5vCDwlj5mmfN3l8bbCbRneayjmhc9ry5WrNzk4V3bVaTh4PQRTqndA==`
- **BlockMap**：`Meeting-Copilot-Setup-1.14.0-x64.exe.blockmap`（`287,535` 字节，v2 / 13,140 块）
- **校验清单**：`SHA256SUMS.txt`（随 `frontend/release/` 产出）
- **签名与自动更新状态**：`AuthenticodeSignature: NotSigned`（`OD-042` 待外部证书）；`app-update.yml url: ""`（`OD-041` 待公开静态更新源，客户端 fail-closed 禁用自动更新请求）；本次仅本地构建，未上传 GitHub Release。

---

## 1. 本次更新内容（合入 PR `#144` / `#145` / `#146` / `#147`）

1. **Wave 22 核心主线（[PR #144](https://github.com/nieshengkang/meeting-copilot/pull/144) → `develop@c7cafb9`）**：
   - **Schema v8 结构化行动项**：新增独立 `action_items` / `action_item_requests` / `action_item_suppressions` 表与完整性触发器；支持主动提取、人工新增/编辑/标记完成/删除与人工修改保护。
   - **4 套内置纪要模板与版本保护**：支持切换内置纪要模板重生成与修订版本冲突保护，兼容既有纪要导出。
   - **本机待办导出**：支持将行动项本机导出为 Markdown / CSV（含防公式注入转义）。
   - **历史会议页交互**：彻底移除旧占位实现，接入完整待办 CRUD、模板切换与本机导出。
2. **本地只读 MCP 可选扩展底座（[PR #145](https://github.com/nieshengkang/meeting-copilot/pull/145) → `develop@738ff94`）**：
   - 落地 `CCR-025` / 24 号裁决 `list_action_items` 契约实现与 Tier 1 回归门禁。
   - **默认代码级门控保持 `MCP_ACTION_ITEMS_BUILD_ENABLED: bool = False`**，无环境变量覆盖；默认安装包与运行态严格暴露既有 **8 个只读工具**（传 `--enable-action-items` 仍 fail-closed 返回 `-32602`）。
   - 授权隔离 Tier 2（`S10-B #5`）已在独立实验环境验证 9→8 回退与 `claude.exe 2.1.268` 握手并归档报告（实验分支未推未合）。
3. **Windows 安装器 MCP 进程占用保护（[PR #146](https://github.com/nieshengkang/meeting-copilot/pull/146) → `develop@79f001b`）**：
   - 新增可跟踪 `frontend/resources/installer-mcp.nsh`（`nsis.include`），在最终目录确定后、任何终止/卸旧/复制前检测 `resources\backend\meeting-copilot-backend.exe` 占用（含 `UAC_IsInnerInstance` 与静默双装 `setInstallModePerAllUsers` 处理）。
   - Round-3 独立复核 `APPROVE_FOR_HANDOFF`（`0B/0H/0M`），非提权 `/currentuser /S` 实测拦截 `EXIT 2` 且不破坏原文件。
4. **Wave 22 台账与验收报告收口（[PR #147](https://github.com/nieshengkang/meeting-copilot/pull/147) → `develop@12491c5`）**：
   - 归档 `TIER2_ACCEPTANCE_REPORT.md` 并同步 `WORK_STATE.md`、`ISSUE_CATALOG.csv`、`BLOCKED_QUEUE.md`、`M22-QA-002.md`、`M22-OPS-001.md`。

---

## 2. 验证结果

- **架构门禁**（`python tools/check-architecture.py`）：**`PASS 5/5`**（0 skipped，0 violations）
- **合并前 `develop` 全量 CI**：
  - PR `#144`（run `51775884066`）：**`8/8 PASS`**（后端 774 / E2E 41 / FE 72 文件 432 用例）
  - PR `#145`（run `51784327776`）：**`7 PASS`**（后端 780 / E2E 43；`frontend` 无改动跳过）
  - PR `#146`（run `51784338028`）：**`5 PASS`**（`frontend`、`governance-check`、`architecture-gate`、`changes`、`inventory`；backend 3 项跳过）
  - PR `#147`（run `51786935933`）：**`4 PASS`**（纯文档改动，其余 4 项跳过）
- **版本升号回归**：`frontend/`、`backend/` 零 `1.13.3` 残留；`npm run typecheck` **PASS**；`wave15LoadingAndFirstLaunch.test.tsx` + `wave21StopThenSummary.test.tsx` **`25/25 PASS`**；`test_wave22_mcp_action_items.py` **`6/6 PASS`**。
- **冻结后端冒烟**（`scripts/smoke_frozen_backend.py`）：**`12/12 PASS`**（`server.ready in 3.77s`，`version=1.14.0`，`backend=wasapi`，`diarization_backend=sherpa_onnx`，`.docx/.pdf/.xlsx`、多格式导出与 `401`、火山豆包 & 百炼、用量统计全通过）。
- **包内 MCP 启动器与 fail-closed 核验**：`win-unpacked\resources\meeting-copilot-mcp.cmd` 存在；向包内 `meeting-copilot-backend.exe --mcp` 传入 `--enable-action-items` 后仍严格返回 **8 工具**，调用 `list_action_items` 返回 **`-32602`**。
- **更新资产一致性校验**（`verify-update-assets.ps1`）：**`PASS 12 / FAIL 0 / WARN 0 / SKIP 2`**（安装包、`blockmap`、`latest.yml`、`SHA256SUMS.txt` 一致）。

---

## 3. 升级与降级提醒

- **Schema v8 自动升级**：首次启动 `v1.14.0` 会自动将本地 SQLite 数据库迁移至 Schema v8（新增行动项相关表）。建议升级前备份 `%APPDATA%\Meeting Copilot\data\meeting_copilot.db`。
- **降级风险**：从 `v1.14.0`（Schema v8）直接回退至 `v1.13.3`（Schema v7）可能触发版本不兼容拦截；如需回退，请恢复升级前备份的 v7 数据库。
- **未签名提示**：安装包当前未签名（`OD-042`），首次运行 Windows SmartScreen 可能弹出提示，请核对上方 SHA-256 后运行。

---

## 4. `NOT_EXECUTED` 与合入 `main` 前待拍板项

- **`M22-OPS-001`（仍标 `REVIEW`）**：干净 Windows VM 覆盖/卸载往返与交互式 GUI/UAC S7 实测尚未执行。
- **真机外设与实云**：新打包 `v1.14.0` `.exe` 的真实云端 LLM / Embedding / ASR Key、真实 WASAPI 双路声卡与桌面 GUI 手工验收尚未执行。
- **外部登录态 LLM `tools/call`**：`claude.exe` 未登录，仅完成非破坏性隔离握手（9→8）；完整 `True` NSIS GUI 未构建（正式包保持 `False`）。
- **分发与签名**：未配置自动更新源（`OD-041`）、未采购代码签名证书（`OD-042`）、未上传 GitHub Release。
