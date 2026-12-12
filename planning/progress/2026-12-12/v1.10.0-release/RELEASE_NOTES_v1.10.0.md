# Meeting Copilot `v1.10.0` Release Notes

- **Version**: `v1.10.0`
- **Release Date**: `2026-12-12`
- **Release Branch**: `chore/v1.10.0-release`（基于 `develop` `457e19a`，完整合入 Wave 16 PR `#99`）
- **Release PRs**: `#100`（→ `main`）· `#101`（→ `develop`）
- **Installer Artifact**: `Meeting-Copilot-Setup-1.10.0-x64.exe`
- **Installer Size**: `261.64 MB`
- **Installer SHA256**: `7BAD3D40067377BF39CC04F55EAB5D1E6845553C79628CD8A689DAC4202E58DD`

---

## 1. 本版核心亮点（Wave 16）

1. **真·流式解释与超时口径修正（`M16-BE-001`）**
   - 解释生成由「收齐全量再切 2 段」改为边收 token 边按区块增量推送（标记化输出 + `IncrementalSectionSplitter`）；`explain.done` 仍为权威终稿，保留 JSON / Markdown 兜底解析。
   - 超时由「15 秒总墙钟」改为契约原文的「连续 15 秒无 token」空闲超时 + 60 秒总时长兜底。
   - 反幻觉加固：标记扣留大小写不敏感；无命中时不推送 `relation` 模型原文增量，终稿无条件等于权威无命中文案。
2. **转写与纪要多格式导出（`M16-BE-002` / `M16-FE-001`，[20 号增量裁决](../../docs/01-prd/20-Wave16-转写与纪要多格式导出增量裁决-v1.0.md)）**
   - 转写 `SRT / VTT / TXT / MD`、纪要 `MD / DOCX / HTML`、PDF 客户端本地打印；历史纪要页导出菜单；导出渲染移出事件循环。
3. **检索评测基线（`M16-QA-001`）**
   - `tools/eval`：14 份合成 PRD + 46 条 golden set + recall@k / MRR / 引用覆盖率；CI 非阻断 job。
4. **静音门控可行性 Spike（`M16-BE-003`）**
   - 结论「有条件推进」：需先做时间映射；典型节省评审会约 22%。零生产代码改动。

零 SQLite Schema 迁移（`SCHEMA_VERSION = 6`）、零新增第三方依赖。

---

## 2. 安装包下载与校验

> 从 [GitHub Release v1.10.0](https://github.com/nieshengkang/meeting-copilot/releases/tag/v1.10.0) 下载后，建议在 Windows PowerShell 核对 SHA256 与 `SHA256SUMS.txt`：

```powershell
Get-FileHash .\Meeting-Copilot-Setup-1.10.0-x64.exe -Algorithm SHA256
```

| 文件 | 大小 | SHA256 |
| --- | --- | --- |
| `Meeting-Copilot-Setup-1.10.0-x64.exe` | `261.64 MB` | `7BAD3D40067377BF39CC04F55EAB5D1E6845553C79628CD8A689DAC4202E58DD` |
| `SHA256SUMS.txt` | — | 同 Release 页面附带校验文本 |

---

## 3. 版本号对齐说明

- `backend/app/__init__.py` `APP_VERSION`、`backend/pyproject.toml`：`1.9.0` → `1.10.0`
- `frontend/package.json` / `package-lock.json` / `public/splash.html` / `src/App.tsx` 兜底版本 / `electron/backendManager.ts` 兜底 / `utils/figmaDemoSeed.ts`（DEV）/ `tests/wave15LoadingAndFirstLaunch.test.tsx` 版本断言

---

## 4. 全量门禁与构建实测基线

| 检查项 | 命令 | 结果 |
| --- | --- | --- |
| 架构门禁 | `python tools/check-architecture.py` | **5/5 PASSED**，0 违规 |
| 治理与评测单测 | `python -m unittest discover -s tools -p "test_*.py"` | **38 OK** |
| 后端 | `pytest backend/tests -q` | **293 passed** |
| e2e | `pytest e2e -q -rs` | **30 passed，0 skip** |
| 前端 | `npm --prefix frontend run typecheck` / `test` / `build` | **PASS · 48 files / 219 passed · PASS** |
| PyInstaller 冻结后端真冒烟 | `scripts\build-win-installer.ps1` `[2/4]` | **11/11 PASS**（`server.ready in 3.41s`、`version=1.10.0`、`wasapi`、`sherpa_onnx`、`.docx/.pdf/.xlsx`、火山 `Seed-ASR` & 百炼 `Qwen3-Realtime`、`/usage/by-provider & /usage/daily`） |
| 冻结产物导出链路补充核验 | 一次性脚本（未入库） | **PASS**（转写 `srt/vtt/txt/md`、纪要 `md/docx/html`、无 Token `401`） |
| Windows NSIS 打包 | `powershell -ExecutionPolicy Bypass -File scripts\build-win-installer.ps1 -SkipBackendBuild` | **PASS**（`Meeting-Copilot-Setup-1.10.0-x64.exe`，`261.64 MB`） |

构建过程修复：`scripts/smoke_frozen_backend.py` 的单价表日期断言原硬编码 `2026-12-06`，A5（CCR-008）更新到 `2026-12-11` 后失效（冻结冒烟自 2026-12-11 起必然失败），已改为读取 `PRICING_UPDATED_AT`。

---

## 5. 测试范围与真假边界说明（Anti-Fake Honest Statement）

- **REAL**：冻结 PyInstaller 后端 11 项冒烟与导出补充核验、NSIS 打包与 SHA256；PR 与 `develop` 全量 CI 门禁。
- **MOCK / SYNTHETIC**：LLM / Embedding / ASR 为 Mock 或回放；前端 Vitest 运行于 jsdom + Mock IPC/API。
- **NOT_EXECUTED**：真实云端 LLM / Embedding / ASR Key、真实 Windows 声卡、Electron 桌面真机（导出 PDF）、导出物人工目检、真实 Embedding 评测基线。

---

## 6. 已知限制与跟进

- 流式失败态与重试复位：`M16-FE-002`（BACKLOG，需 `attempt` / `explain.reset` 契约；失败样式与 regenerate 保留上一版为纯前端改动，可先行）。
- 其余 Medium / Low 见 [Wave 16 验收报告](../wave-16-acceptance/ACCEPTANCE_REPORT.md) §8。
