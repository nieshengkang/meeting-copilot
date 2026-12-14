# Meeting Copilot `v1.11.0` Release Notes

- **Version**: `v1.11.0`
- **Release Date**: `2026-12-14`
- **Release Branch**: `chore/v1.11.0-release`（基于 `develop` `bcb517c`，完整合入 Wave 17 PR `#103` 与 CCR-017 PR `#104`）
- **Release PRs**: `#105`（→ `main`）· `#106`（→ `develop`）
- **Installer Artifact**: `Meeting-Copilot-Setup-1.11.0-x64.exe`
- **Installer Size**: `261.66 MB`
- **Installer SHA256**: `A4323804BCD862139436C51F81BA4FE28F4787A8D669904AA384C5157B7287F0`

---

## 1. 本版核心亮点（Wave 17 + CCR-017）

1. **流式解释失败态与重试复位（`M17-FE-001` / `M17-BE-001` / `M17-FE-002`）**
   - 首次解释失败清空半截正文并显示失败态（主窗口与悬浮窗）；`regenerate` 失败保留上一版（前端内存 + 后端已落库，刷新 / 重启后仍在）；
   - `explain.delta` / `explain.done` / `error` 新增可选 `attempt`（CCR-015），前端按 attempt 复位，主备切换不再重复。
2. **无命中「有效命中」判定与词法门槛伸缩（`M17-BE-002` / `M17-BE-005`）**
   - 有效命中 = 向量 ≥ 0.28 **或**（实词命中 ≥ `max(2, ceil(0.25 × 实词数))` 且 BM25 ≥ 候选最高分的 0.35 倍）（CCR-016 / CCR-017）；
   - 评测（Mock，58 条）：转写风格 `no_hit` 词法泄漏 5/6 → 0/6，可回答类 recall@1/@3/@5 = 0.761 / 0.935 / 0.967、MRR 0.899 前后不变。
3. **腾讯 ASR 重连 / 恢复后的时间锚点（`M17-BE-003`）**
   - `send_frame` 不再丢弃 `timeline_ms`；每个发送突发建立 base，重连 / `pause → resume` / 缓冲补发后时间不回退、不漂移。
4. **版本感知检索（`M17-BE-004`，`OD-038`）**
   - 显式版本查询优先，否则同族最高版本微弱优先；期望版本排第 1 `0.875 → 0.925`，recall@1 `0.688 → 0.738`。
5. **冻结冒烟第 12 项：导出链路（`M17-QA-001`）**
   - 转写 `srt/vtt/txt/md` + 纪要 `md/docx/html` + 无 Token `401`，并断言耗时 < 15s。

零 SQLite Schema 迁移（`SCHEMA_VERSION = 6`）、零新增第三方依赖。

---

## 2. 安装包下载与校验

> 从 [GitHub Release v1.11.0](https://github.com/nieshengkang/meeting-copilot/releases/tag/v1.11.0) 下载后，建议在 Windows PowerShell 核对 SHA256 与 `SHA256SUMS.txt`：

```powershell
Get-FileHash .\Meeting-Copilot-Setup-1.11.0-x64.exe -Algorithm SHA256
```

| 文件 | 大小 | SHA256 |
| --- | --- | --- |
| `Meeting-Copilot-Setup-1.11.0-x64.exe` | `261.66 MB` | `A4323804BCD862139436C51F81BA4FE28F4787A8D669904AA384C5157B7287F0` |
| `SHA256SUMS.txt` | — | 同 Release 页面附带校验文本 |

---

## 3. 版本号对齐说明

- `backend/app/__init__.py` `APP_VERSION`、`backend/pyproject.toml`：`1.10.0` → `1.11.0`
- `frontend/package.json` / `package-lock.json` / `public/splash.html` / `src/App.tsx` 兜底版本 / `electron/backendManager.ts` 兜底 / `utils/figmaDemoSeed.ts`（DEV）/ `tests/wave15LoadingAndFirstLaunch.test.tsx` 版本断言

---

## 4. 全量门禁与构建实测基线

| 检查项 | 命令 | 结果 |
| --- | --- | --- |
| 架构门禁 | `python tools/check-architecture.py` | **5/5 PASSED**，0 违规 |
| 治理与评测单测 | `python -m unittest discover -s tools -p "test_*.py"` | **47 OK** |
| 后端 | `pytest backend/tests -q` | **324 passed** |
| e2e | `pytest e2e -q -rs` | **31 passed，0 skip** |
| 前端 | `npm --prefix frontend run typecheck` / `test` / `build` | **PASS · 51 files / 245 passed · PASS** |
| PyInstaller 冻结后端真冒烟 | `scripts\build-win-installer.ps1` `[2/4]` | **12/12 PASS**（`server.ready in 3.29s`、`version=1.11.0`、`wasapi`、`sherpa_onnx`、`.docx/.pdf/.xlsx`、转写 / 纪要导出与 `401`（`0.83s`）、火山 `Seed-ASR` & 百炼 `Qwen3-Realtime`、`/usage/by-provider & /usage/daily`） |
| Windows NSIS 打包 | `powershell -ExecutionPolicy Bypass -File scripts\build-win-installer.ps1` | **PASS**（`Meeting-Copilot-Setup-1.11.0-x64.exe`，`261.66 MB`） |

---

## 5. 测试范围与真假边界说明（Anti-Fake Honest Statement）

- **REAL**：冻结 PyInstaller 后端 12 项冒烟、NSIS 打包与 SHA256；PR 与 `develop` 全量 CI 门禁。
- **MOCK / SYNTHETIC**：LLM / Embedding / ASR 为 Mock 或回放；前端 Vitest 运行于 jsdom + Mock IPC/API。
- **NOT_EXECUTED**：真实云端 LLM / Embedding / 腾讯 ASR Key、真实 Windows 声卡、Electron 桌面真机（`M17-QA-003`，BACKLOG）。

---

## 6. 已知限制与跟进

- `M17-BE-002` 的 AC-1（`no_hit` 泄漏率 0）在 Mock 下未达成：剩余泄漏全部来自向量分支，是否消失取决于真实 Embedding 下的 `θ_v` 标定（`M17-QA-003`）。
- 长转写段里只提一个标识符 / 罕见词（错误码、版本号）时，词法门槛升高后只能依赖向量分支；评测暂无此类样本。
- 腾讯跨突发迟到结果按最新锚点映射（偏差 = 突发间隔）；真实腾讯链路 `NOT_EXECUTED`。
- 其余见 [Wave 17 验收报告](../wave-17-acceptance/ACCEPTANCE_REPORT.md) §6 与 [CCR-017 报告](../ccr-017-lexical-hit-ratio/REPORT.md) §5。
