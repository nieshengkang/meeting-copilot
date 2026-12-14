# M18-OPS-001 报告：发布资产（`latest.yml` / `.blockmap`）与代码签名接入

> **未 commit / push**（按指示仅在工作区改动；分支 `feat/wave-18-observability-recluster-update`，基线 `develop` `9e96ea9`）

- **Owner Role**：QA / Ops（`w18-ops`）
- **Issue**：[M18-OPS-001](../../issues/wave-18/M18-OPS-001.md) · **日期**：2026-12-14
- **执行环境**：Windows PowerShell 5.1.26100.9818（Desktop）· Node v22.23.2 · electron-builder / app-builder-lib 26.18.0

---

## 0. 能力选择（按目录优先规则）

- 已检查本会话技能目录（`banner-design` / `brand` / `design` / `design-system` / `diagnose-windows-sandbox-acl` / `dsh-doc` / `ego-browser` / `office*` / `slides` / `ui-styling` / `ui-ux-pro-max`）与可用 MCP / 主机工具：**无匹配「构建脚本 + 运维文档」任务的技能或 MCP**。
- 因此按 DIY 执行：PowerShell 脚本 + 文档编辑 + `git` / 文件系统工具。未加载任何技能。

---

## 1. 改动清单（全部落在 Allowed Modules 内）

| 文件 | 类型 | 内容 |
|---|---|---|
| `scripts/build-win-installer.ps1` | 修改 | 步骤由 `[0/4]~[4/4]` 改为 `[1/8]~[8/8]`；新增 `[4/8]` 冻结后端 exe 签名（打包前，signtool）、`[6/8]` 安装包签名校验 + 兜底显式签名 + blockmap 重建、`[7/8]` 更新资产确认/补齐、`[8/8]` 一致性核验（不一致即构建失败）；electron-builder 调用固定 `--publish never`，`MC_UPDATE_URL` 非空时注入 `--config.publish.provider=generic --config.publish.url=…`；新增参数 `-StrictUpdateAssets` / `-VerifyBlockChecksums`；结尾输出 SHA256 / SHA512 / 资产路径 / 签名状态 / 更新源（URL 脱敏） |
| `scripts/acceptance/verify-update-assets.ps1` | 新增 | **只读**核验 `latest.yml` / `<installer>.blockmap` / 安装包三者一致（14 项），输出 `RESULT: PASS / FAIL`，退出码 `0/1/2`；可选 `-VerifyBlockChecksums`（node + `@noble/hashes` 逐块 blake2b-18） |
| `scripts/acceptance/ensure-update-assets.ps1` | 新增 | NSIS 后确认 blockmap；`latest.yml` 缺失或与当前安装包不一致时按真实产物生成（electron-builder 产物优先保留）；`-Strict` 时缺失/不一致即失败；打印三项资产路径与 SHA-512 |
| `scripts/acceptance/update-assets-common.ps1` | 新增 | 共享函数（Base64 SHA-512、latest.yml YAML 子集解析、blockmap gzip+JSON 读取、安装包解析、原生程序调用封装），被上述两个脚本与构建脚本点源 |
| `scripts/acceptance/README.md` | 修改 | 新增「更新资产与代码签名（M18-OPS-001）」小节与用法 |
| `docs/09-deployment/01-上线部署Runbook-v1.0.md` | 修改 | §1 交付物补 `latest.yml` / `.blockmap`；§6 冒烟清单第 6 项 `[2/4]`→`[3/8]`，新增第 11（更新资产一致性）、第 12（代码签名）项；**新增 §8「更新源发布（自动更新资产）」**（前置、产物、步骤、发布后校验、回滚、风险）与 **§9「代码签名」**（现状、环境变量、签名范围与顺序、校验、兜底路径、证书轮换、风险）；原 §8/§9 顺延为 §10/§11，§11 增 4 行更新/签名排障 |
| `docs/09-deployment/README.md` | 修改 | 目录摘要同步（12 项冒烟、新增两节） |
| `docs/08-engineering/README.md` | 修改 | §9 发布流程第 2/3 步重写（8 步构建、更新源原子发布、签名）；**新增 §10「更新资产与签名门禁（脚本）」**（三脚本职责、退出码、UTF-8 BOM 与 5.1/7 兼容说明） |
| `planning/progress/2026-12-14/wave-18-update/*` | 新增 | 证据归档（见 §6） |

未触碰 Forbidden（`backend/app/**`、`frontend/src/**`、`frontend/electron/**`、`frontend/package.json`、`docs/00-ssot/**`、`docs/01-prd/**`）。`git status` 中其余改动属并行 Worker。

---

## 2. Acceptance Criteria 逐条结论

| AC | 结论 | 依据 |
|---|---|---|
| **AC-1** 构建产物包含 `latest.yml` 与 `.blockmap`，内容与安装包 SHA512 一致 | **脚本级 PASS；真实完整构建 `NOT_EXECUTED`（按指示未跑 6 分钟构建）；既有 `v1.11.0` 产物核验 `FAIL`（唯一失败项：缺 `latest.yml`）** | 构建脚本 `[7/8]` 确认/补齐资产、`[8/8]` 调用核验脚本且非 0 即失败；临时副本自测：ensure 生成 → verify `RESULT: PASS`（13 PASS / 0 FAIL / 1 SKIP，含逐块 blake2b 13,099 块全匹配）；真实产物核验见 §3.2 |
| **AC-2** Runbook 写明发布到更新源的步骤、校验与回滚 | **PASS** | Runbook §8（前置 / 产物表 / 5 步流程 / 发布后校验 / 4 条回滚 / 风险与约束），并在 §6 第 11 项、§11 排障表、08-engineering §9-§10 同步 |
| **AC-3** 配置证书时安装包签名为 `Valid`（无证书时标 `NOT_EXECUTED`） | **`NOT_EXECUTED`**（`OD-042` 证书未采购；本机亦无 `signtool.exe`：PATH / Windows Kits / electron-builder `winCodeSign` 缓存均未命中） | 实现已完成（`[4/8]` 后端 exe 签名、`[6/8]` 安装包校验与兜底、fail-closed）；未配置证书时脚本打印「未签名（OD-042 待采购证书）」，该分支未在真实构建中执行 |

**DoD**：AC-1 脚本级满足、AC-2 满足、AC-3 按规则标 `NOT_EXECUTED`；证据已归档至 `planning/progress/2026-12-14/wave-18-update/`。

---

## 3. 测试与真实命令输出

### 3.1 PowerShell 语法检查（Required Tests）

命令（Windows PowerShell 5.1）：

```powershell
$null = [System.Management.Automation.Language.Parser]::ParseFile($f, [ref]$tokens, [ref]$errors)
```

结果（完整输出见 `M18-OPS-001_ps-syntax-check.txt`）：

```text
FILE: scripts\build-win-installer.ps1            UTF8_BOM=True  ParseErrors=0  Tokens=2266
FILE: scripts\acceptance\update-assets-common.ps1 UTF8_BOM=True  ParseErrors=0  Tokens=1112
FILE: scripts\acceptance\ensure-update-assets.ps1 UTF8_BOM=True  ParseErrors=0  Tokens=814
FILE: scripts\acceptance\verify-update-assets.ps1 UTF8_BOM=True  ParseErrors=0  Tokens=2518
TOTAL_PARSE_ERRORS: 0
```

### 3.2 核验脚本对现有 `v1.11.0` 产物实跑（只读，源目录未改动）

```powershell
powershell.exe -NoProfile -NonInteractive -ExecutionPolicy Bypass `
  -File F:\chongwu\wt-wave-18\scripts\acceptance\verify-update-assets.ps1 `
  -ReleaseDir F:\chongwu\wt-release-1.11.0\frontend\release
```

真实输出（节选，完整见 `M18-OPS-001_verify-update-assets_v1.11.0.txt`）：

```text
Installer   : F:\chongwu\wt-release-1.11.0\frontend\release\Meeting-Copilot-Setup-1.11.0-x64.exe
Size        : 274371131 bytes
SHA512(b64) : 2WU0tebuNDwbtASkoa8WxGujRennjxMFOp54JzcPEiQI4ezGuXa37OcIw/iRKHj+yJGCfsXEYDF9czunRh5tHg==
SHA256(hex) : A4323804BCD862139436C51F81BA4FE28F4787A8D669904AA384C5157B7287F0
[PASS] 01 安装包存在且非空
[PASS] 02 blockmap 存在（286717 bytes）
[FAIL] 03 latest.yml 存在        缺失：…\frontend\release\latest.yml
[SKIP] 04~10（latest.yml 缺失）
[PASS] 11 blockmap 结构可解析    version=2，files=1，blocks=13099，name=file
[PASS] 12 blockmap 覆盖长度与安装包字节数一致   offset=0 + sum(sizes)=274371131 = 274371131 bytes
[SKIP] 13 逐块 blake2b-18 校验   未指定 -VerifyBlockChecksums
[PASS] 14 SHA256SUMS.txt 与安装包一致
RESULT: FAIL（PASS 5 / FAIL 1 / WARN 0 / SKIP 8，共 14 项）   EXITCODE: 1
```

加 `-VerifyBlockChecksums`（完整见 `M18-OPS-001_verify-update-assets_v1.11.0_deep.txt`）：

```text
[PASS] 13 逐块 blake2b-18 校验   13099 块全部匹配（覆盖 274371131 bytes）
RESULT: FAIL（PASS 6 / FAIL 1 / WARN 0 / SKIP 7，共 14 项）   EXITCODE: 1
```

**根因定位（源码级）**：`frontend/electron-builder.yml` 无 `publish` 段、`frontend/package.json` 无 `repository` 字段 → `app-builder-lib/out/publish/PublishManager.js:211-229`（`getPublishConfigsForUpdateInfo`）返回空 → `updateInfoBuilder.js:72-77` 直接 `return []` → electron-builder 不写 `latest.yml`（blockmap 由 `NsisTarget` 独立产出，故存在）。

### 3.3 脚本自测（临时副本，非真实构建；源目录只读未改动）

在 `%TEMP%\mc-update-assets-selftest` 放置 `exe` + `.blockmap` + `SHA256SUMS.txt` 副本后执行（完整输出见 `M18-OPS-001_selftest_temp-copy.txt`）：

| 步骤 | 命令 | 期望 | 实际退出码 |
|---|---|---|---|
| A | `ensure-update-assets.ps1 -ReleaseDir <tmp>`（latest.yml 缺失） | 生成 | `0`（`action: 生成（electron-builder 未产出 latest.yml）`） |
| B | `verify-update-assets.ps1 -ReleaseDir <tmp> -VerifyBlockChecksums` | PASS | `0`（`RESULT: PASS（PASS 13 / FAIL 0 / WARN 0 / SKIP 1）`） |
| C | 篡改临时副本 `latest.yml` 的 `sha512` 首字符 → `verify-update-assets.ps1` | FAIL | `1`（`[FAIL] 07` + `[FAIL] 08`） |
| D | `ensure-update-assets.ps1 -ReleaseDir <tmp>` | 替换过期文件 | `0`（`action: 替换（…sha512 与当前安装包不一致（同一版本重构建的旧产物））`） |
| E | `verify-update-assets.ps1 -ReleaseDir <tmp>` | PASS | `0`（`RESULT: PASS（PASS 12 / FAIL 0 / WARN 0 / SKIP 2）`） |
| F | `ensure-update-assets.ps1 -ReleaseDir <tmp>`（已一致） | 保留 | `0`（`action: 保留（electron-builder 产出，指向当前安装包）`） |
| G | 删除临时 `latest.yml` 后 `ensure-update-assets.ps1 -Strict` | 失败 | `1` |

临时目录已删除。首轮 B 步曾因并行 Worker 的 `npm install` 导致 `frontend/node_modules/@noble/hashes` 瞬时缺失而失败，重跑后通过（已记入证据文件备注）。

---

## 4. 遗留与风险

1. **完整构建未执行**（按指示）：`scripts/build-win-installer.ps1` 的 `[4/8]`~`[8/8]` 未经真实构建验证，仅有语法检查 + 子脚本自测；发布前必须实跑一次完整构建。
2. **签名链路 `NOT_EXECUTED`**：`OD-042` 未采购，且本机无 `signtool.exe`。证书就绪后需验证：正常路径（electron-builder 签安装包）与兜底路径（显式签名 + blockmap 重建）。
3. **`v1.11.0` 已发布产物缺 `latest.yml`**：若未来把它作为更新源首个版本，需用 `ensure-update-assets.ps1` 补齐并重新核验；当前 `OD-041` 未就绪，暂不补齐。
4. **脚本编码**：三个新脚本与构建脚本为 **UTF-8 with BOM**（仓库其余 `.ps1` 为无 BOM ASCII）。编辑器若去掉 BOM，Windows PowerShell 5.1 会按 ANSI 解析导致中文乱码与解析失败（首次落盘即复现：54 处 ParseError）。已在 08-engineering §10 与 `scripts/acceptance/README.md` 标注。
5. **PS 5.1 数组子表达式陷阱**：本机 `@(List[object])` 抛「参数类型不匹配」，已改用 `ArrayList` / `Object[]`；后续改动需保持。
6. **兜底签名路径依赖内部模块路径** `frontend/node_modules/app-builder-lib/out/targets/blockmap/blockmap.js`（26.18.0）；electron-builder 升级后若路径变化，该路径会 fail-closed 中止构建（仅在 electron-builder 未签安装包时触发）。
7. **`signtool /p` 口令出现在进程命令行**（本机管理员可见）：构建机需专用、限制登录；证书与口令禁止入库与入日志。
8. **`ensure` 默认会替换与当前安装包不一致的 `latest.yml`**（含同一版本重构建的旧文件）；需要 fail-fast 时用 `-Strict` / `-StrictUpdateAssets`。
9. **历史发布说明仍写 `[2/4]`**（`planning/progress/**` 下的 v1.5.0~v1.11.0 release notes）：属历史记录，本次保持原样；如需统一请主控决定。

---

## 5. BLOCKER / 待裁决

| # | 事项 | 状态 | 说明 |
|---|---|---|---|
| B-1 | `OD-041` 更新源托管 | OPEN（外部依赖） | 端到端「发现更新 → 下载 → 校验 → 重启安装」标 `NOT_EXECUTED`；实现侧已按可配置地址先行 |
| B-2 | `OD-042` 代码签名证书 | OPEN（外部依赖） | AC-3 标 `NOT_EXECUTED`；本机缺 `signtool.exe`，证书就绪后需在构建机补验 |
| B-3 | `frontend/electron-builder.yml` 归属 M18-FE-003 | 已协调 | 已与 `w18-fe` 对齐：其 yml 增加 `publish: { provider: generic, url: "" }`（空 URL 合法，`url == null` 才抛错）；构建脚本按 `MC_UPDATE_URL` 注入 `--config.publish.url` 并固定 `--publish never`。若 FE 侧未落地，本任务的 `ensure` 兜底生成 `latest.yml`；若落地，electron-builder 产物优先。**无需本任务改动 FE 文件** |
| B-4 | 构建脚本固定 `--publish never` | 需知悉 | 与 Issue「发布脚本需原子上传」一致：更新源发布为独立人工步骤（Runbook §8），构建机不上传。如需由 electron-builder 直接上传，需主控裁决后调整 |

无规则缺失或规则冲突导致的阻断项。

---

## 6. 证据归档（`planning/progress/2026-12-14/wave-18-update/`）

| 文件 | 内容 |
|---|---|
| `M18-OPS-001_ps-syntax-check.txt` | 4 个脚本的 `Parser::ParseFile` 结果（0 错误，含 BOM 标记） |
| `M18-OPS-001_verify-update-assets_v1.11.0.txt` | 对真实 `v1.11.0` 产物目录的核验实跑输出（`RESULT: FAIL`，exit 1） |
| `M18-OPS-001_verify-update-assets_v1.11.0_deep.txt` | 同上 + `-VerifyBlockChecksums`（13,099 块全匹配） |
| `M18-OPS-001_selftest_temp-copy.txt` | 临时副本 A~G 七步自测真实输出（含篡改 FAIL 与 `-Strict` 失败） |
| `M18-OPS-001_REPORT.md` | 本报告 |
