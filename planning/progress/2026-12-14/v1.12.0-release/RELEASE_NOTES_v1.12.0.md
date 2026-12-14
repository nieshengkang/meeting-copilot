# Meeting Copilot `v1.12.0` Release Notes

- **Version**: `v1.12.0`
- **Release Date**: `2026-12-14`
- **Release Branch**: `chore/v1.12.0-release`（基于 `develop` `5a48b5c`，完整合入 Wave 18 PR `#108`）
- **Release PRs**: `#109`（→ `main`）· `#110`（→ `develop`）
- **Installer Artifact**: `Meeting-Copilot-Setup-1.12.0-x64.exe`
- **Installer Size**: `262.04 MB`
- **Installer SHA256**: `90B669417FD97196B91F8D7102395B04D1B45C30D7E75236ECA9E68CED6EB78B`

---

## 1. 本版核心亮点（Wave 18）

1. **可观测性（`M18-BE-001` / `M18-FE-001`，CCR-014）**
   - 后端与 Electron 主进程日志按天滚动（`MC_DATA_DIR/logs/`，保留 7 天 / 总量 50 MB，写入前脱敏；`MC_LOG_FILE_ENABLED` 可关闭）；
   - 设置页「导出诊断包」：一键导出脱敏 zip（`diagnostics.json` + `settings.json` + 两份日志）；不含音频、转写正文、知识库正文、密钥、声纹；关闭文件日志时包内不含 `logs/`；
   - 启动窗「打开日志目录」现在打开真实日志目录。
2. **会议结束全局声纹重聚类（`M18-BE-002` / `M18-BE-003` / `M18-FE-002`，CCR-018，Schema v7）**
   - 逐句保存 192 维声纹向量（不保存任何音频）；会议暂停 / 结束后可一键「重新聚类」，查看建议 diff 并接受 / 放弃；
   - 仅移除未改名的空说话人，用户改过名的说话人始终保留；声纹清理与删除会议级联覆盖新表。
3. **自动更新与发布资产（`M18-FE-003` / `M18-OPS-001`）**
   - 引入 `electron-updater`（generic provider）：更新源由构建期 `MC_UPDATE_URL` 注入；**本次发布未配置更新源，客户端不发起任何更新请求**；不内置任何 Token；
   - 构建产出并核验 `latest.yml` / `.blockmap`（与安装包 SHA512 / size 一致），为后续更新源发布做好准备；签名步骤 fail-closed（本次未签名，`OD-042`）。

零新增后端依赖；`SCHEMA_VERSION = 7`（新增 `utterance_voiceprints` 表）；前端新增 `electron-updater@6.8.11`。

---

## 2. 安装包下载与校验

> 从 [GitHub Release v1.12.0](https://github.com/nieshengkang/meeting-copilot/releases/tag/v1.12.0) 下载后，建议在 Windows PowerShell 核对 SHA256 与 `SHA256SUMS.txt`：

```powershell
Get-FileHash .\Meeting-Copilot-Setup-1.12.0-x64.exe -Algorithm SHA256
```

| 文件 | 大小 | SHA256 |
| --- | --- | --- |
| `Meeting-Copilot-Setup-1.12.0-x64.exe` | `262.04 MB` | `90B669417FD97196B91F8D7102395B04D1B45C30D7E75236ECA9E68CED6EB78B` |
| `SHA256SUMS.txt` | — | 同 Release 页面附带校验文本 |
| `latest.yml` / `Meeting-Copilot-Setup-1.12.0-x64.exe.blockmap` | — | 更新资产（供 `OD-041` 落地后使用；本次客户端不读取） |

---

## 3. 版本号对齐说明

- `backend/app/__init__.py` `APP_VERSION`、`backend/pyproject.toml`：`1.11.0` → `1.12.0`
- `frontend/package.json` / `package-lock.json` / `public/splash.html` / `src/App.tsx` 兜底版本 / `electron/backendManager.ts` 兜底 / `utils/figmaDemoSeed.ts`（DEV）/ `tests/wave15LoadingAndFirstLaunch.test.tsx` 版本断言

---

## 4. 全量门禁与构建实测基线

| 检查项 | 命令 | 结果 |
| --- | --- | --- |
| 架构门禁 | `python tools/check-architecture.py` | **5/5 PASSED**，0 违规 |
| 治理与评测单测 | `python -m unittest discover -s tools -p "test_*.py"` | **47 OK** |
| 后端 | `pytest backend/tests -q` | **389 passed** |
| e2e | `pytest e2e -q -rs` | **34 passed，0 skip** |
| 前端 | `npm --prefix frontend run typecheck` / `test` / `build` | **PASS · 57 files / 298 passed · PASS** |
| PyInstaller 冻结后端真冒烟 | `scripts\build-win-installer.ps1` `[3/8]` | **12/12 PASS**（`server.ready in 3.05s`、`version=1.12.0`、`wasapi`、`sherpa_onnx`、`.docx/.pdf/.xlsx`、转写 / 纪要导出与 `401`（`0.79s`）、火山 `Seed-ASR` & 百炼 `Qwen3-Realtime`、`/usage/by-provider & /usage/daily`） |
| 更新资产一致性核验 | `scripts\acceptance\verify-update-assets.ps1` `[8/8]` | **PASS 11 / FAIL 0 / SKIP 3**（`latest.yml` sha512 / size 与安装包一致，blockmap 13,124 块覆盖完整） |
| Windows NSIS 打包 | `powershell -ExecutionPolicy Bypass -File scripts\build-win-installer.ps1` | **PASS**（`Meeting-Copilot-Setup-1.12.0-x64.exe`，`262.04 MB`，未签名） |

---

## 5. 测试范围与真假边界说明（Anti-Fake Honest Statement）

- **REAL**：冻结 PyInstaller 后端 12 项冒烟、NSIS 打包与更新资产核验、PR 与 `develop` 全量 CI 门禁。
- **MOCK / SYNTHETIC**：LLM / Embedding / ASR 为 Mock 或回放；声纹向量为合成 192 维；前端 Vitest 运行于 jsdom + Mock IPC/API。
- **NOT_EXECUTED**：真实更新下载 / 安装（`OD-041`）、代码签名与验签（`OD-042`）、真实 CAM++ 声纹模型阈值校准、真实 Windows 声卡与 Electron 桌面真机（`M17-QA-003`）。

---

## 6. 已知限制与跟进

- **自动更新未启用**：本次未注入 `MC_UPDATE_URL`；在 `OD-041` 落地并完成一次端到端验证前，发布不得注入。
- **未签名**：安装时 Windows SmartScreen 可能拦截；`OD-042` 证书落地后重新打包。
- **文件日志默认开启**：主进程日志在真实桌面上尚未验证；已登记到 `M17-QA-003`（真机验证 + 人工抽查一份真实 `electron-*.log`）。可用 `MC_LOG_FILE_ENABLED=false` 关闭。
- 其余见 [Wave 18 验收报告](../wave-18-acceptance/ACCEPTANCE_REPORT.md) §4 / §7。
