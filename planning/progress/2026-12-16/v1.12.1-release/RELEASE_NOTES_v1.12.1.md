# Meeting Copilot `v1.12.1` Release Notes

- **Version**: `v1.12.1`
- **Release Date**: `2026-12-16`
- **Release Branch**: `chore/v1.12.1-release`（基于 `develop` `b035f60`）
- **Release PRs**: 待创建（→ `main`；→ `develop`）
- **Installer Artifact**: `Meeting-Copilot-Setup-1.12.1-x64.exe`
- **Installer Size**: `262.05 MB`（274,780,533 bytes）
- **Installer SHA256**: `21B97FCE9AF276A4C88643BEA1A02701022020CAF40836A4578F0FEA5CB62066`

---

## 1. 本版核心亮点（Wave 19 补丁批次）

1. **服务商上游错误详情白名单透传与状态码限定建议（`M19-BE-001`，CCR-019，PR #113）**
   - `details.network` 扩展 `http_status` / `upstream_code` / `upstream_message`（仅 JSON 白名单字段：`error.code` / `error.type` / `code` / `error_code` 与 `error.message` / `message` / `error_message` / `detail`）；
   - 提取值按原文脱敏 → 折叠空白 → 再脱敏 → 截断（80 / 240 字符），运行期密钥的折叠形态一并加入脱敏列表；未注入运行期密钥提供者 / 提供者抛错 / 存在 `< 4` 字符密钥时 **fail-closed 完全不透传**；错误体解析上限 `8 KB`（按字节）；
   - `advice` 动态文案仅对 HTTP `400 / 401 / 403 / 429` 生效（欠费 / 免费额度 / 内容审核 / 400 / 429 五条），其余状态码保持 `ADVICE_BY_CODE` 静态建议；
   - **`message` 不变**（上游详情只在 `details.network`，不进 UI、不落库 `error_message`、不被下游 `%s` 日志写入诊断包）；错误码映射不变；日志只记已脱敏的 `upstream_code` 与 `upstream_detail` 状态（不记 `upstream_message`）。
   - Contract 01 §3.5 / §5 已修订。
2. **超长表头与超宽表分块（`M19-BE-002`，21 号增量裁决，PR #114）**
   - 表头 + 分隔行 > `3,000` 字符时：首个数据子块携带完整表头，其余子块复写**列名摘要表头**（预算 1,500 字符、被截断列名约 ≥ 12 字符），**不产生纯表头分块**；
   - 列数 > 99 且整行切分必然超限时：先按列分组（每组 ≤ 99 列、**每组重复首列作为行标识**、列数不一致的行按空单元格补齐），再整行切分；
   - 无法分组但分隔行超长时：分隔行归一化为最短 `| --- |`；
   - 保证每个分块 ≤ `MAX_SINGLE_TABLE_ROW_CHARS`（6000）且数据行不丢；表头未超限且整行切分不超限时**行为逐字节不变**（14 个评测 fixture + 90 组合成表对比 0 差异）。
   - Contract 02 §2.2 / §5 与 `AGENTS.md` §6（21 号索引）已修订。
3. **继承自 `develop`、尚未进 `main` 的修复（#111 / #112 已随本版带入）**
   - #111：Wave 18 真机诊断包抽查记录（`M17-QA-003` AC-5 达成）；
   - #112：`ExplainService` 总时长上限加固（`asyncio.wait_for` 返回后复核已用时长，超限按超时走兜底模型）。
   - 台账：`WORK_STATE.md` 68.0 → 69.0、`ISSUE_CATALOG.csv` 新增 M19-BE-001 / M19-BE-002（DONE 82 / BACKLOG 1 / SUPERSEDED 1）。

零新增后端依赖；`SCHEMA_VERSION = 7` 不变；零 Schema / 零 API 枚举 / 零新事件类型。

---

## 2. 安装包下载与校验

> 从 [GitHub Release v1.12.1](https://github.com/nieshengkang/meeting-copilot/releases/tag/v1.12.1) 下载后，建议在 Windows PowerShell 核对 SHA256 与 `SHA256SUMS.txt`：

```powershell
Get-FileHash .\Meeting-Copilot-Setup-1.12.1-x64.exe -Algorithm SHA256
```

| 文件 | 大小 | SHA256 |
| --- | --- | --- |
| `Meeting-Copilot-Setup-1.12.1-x64.exe` | `262.05 MB` | `21B97FCE9AF276A4C88643BEA1A02701022020CAF40836A4578F0FEA5CB62066` |
| `SHA256SUMS.txt` | — | 同 Release 页面附带校验文本 |
| `latest.yml` / `Meeting-Copilot-Setup-1.12.1-x64.exe.blockmap` | — | 更新资产（供 `OD-041` 落地后使用；本次客户端不读取） |

---

## 3. 版本号对齐说明

- `backend/app/__init__.py` `APP_VERSION`、`backend/pyproject.toml`：`1.12.0` → `1.12.1`
- `frontend/package.json` / `package-lock.json` / `public/splash.html` / `src/App.tsx` 兜底版本 / `electron/backendManager.ts` 兜底 / `utils/figmaDemoSeed.ts`（DEV）/ `tests/wave15LoadingAndFirstLaunch.test.tsx` 版本断言

---

## 4. 全量门禁与构建实测基线

| 检查项 | 命令 | 结果 |
| --- | --- | --- |
| 架构门禁 | `python tools/check-architecture.py` | **5/5 PASSED**，0 违规 |
| 治理与评测单测 | `python -m unittest discover -s tools -p "test_*.py"` | **47 OK** |
| 后端 | `pytest backend/tests -q` | **419 passed** |
| e2e | `pytest e2e -q -rs` | **34 passed，0 skip** |
| 前端 | `npm --prefix frontend run typecheck` / `test` / `build` | **PASS · 57 files / 298 passed · PASS** |
| 检索评测（Mock） | `python tools/eval/retrieval_eval.py --embedding mock` | recall@1/@3/@5 = 0.761 / 0.935 / 0.967，MRR 0.899，citation_coverage 1.000 |
| PyInstaller 冻结后端真冒烟 | `scripts\build-win-installer.ps1` `[3/8]` | **12/12 PASS** |
| 更新资产一致性核验 | `scripts\acceptance\verify-update-assets.ps1` `[8/8]` | **PASS 11 / FAIL 0 / SKIP 3** |
| Windows NSIS 打包 | `powershell -ExecutionPolicy Bypass -File scripts\build-win-installer.ps1` | **PASS**（`Meeting-Copilot-Setup-1.12.1-x64.exe`，`262.05 MB`，未签名） |

---

## 5. 测试范围与真假边界说明（Anti-Fake Honest Statement）

- **REAL**：冻结 PyInstaller 后端 12 项冒烟、NSIS 打包与更新资产核验、PR 与 `develop` 全量 CI 门禁。
- **MOCK / SYNTHETIC**：LLM / Embedding / ASR 为 Mock 或回放；前端 Vitest 运行于 jsdom + Mock IPC/API。
- **NOT_EXECUTED**：真实服务商 4xx 错误体联调、真实超长表头 / 超宽表文档端到端导入与前端预览高亮、真实更新下载 / 安装（`OD-041`）、代码签名与验签（`OD-042`）、`M17-QA-003` 真机验收。

---

## 6. 已知限制与跟进

- **未签名**：安装时 Windows SmartScreen 可能拦截；`OD-042` 证书落地后重新打包。
- **未配置更新源**：`OD-041` 未落地前不注入 `MC_UPDATE_URL`，客户端不发起更新请求。
- **会议页无上游错误详情展示**：WS `error` 事件只带 `code` + `message`（CCR-019 §6 遗留，如需另开前端 Issue）。
- **上游错误详情仅在 `details.network`**：设置页 / 连通性测试的 `advice` 文案会变化；前端不展示 `upstream_code` / `upstream_message`。
- 其余见 [CCR-019 验收报告](../../2026-12-14/ccr-019-upstream-error-detail/ACCEPTANCE_REPORT.md) 与 [21 号裁决验收报告](../../2026-12-14/kb-oversized-table-header/ACCEPTANCE_REPORT.md)。
