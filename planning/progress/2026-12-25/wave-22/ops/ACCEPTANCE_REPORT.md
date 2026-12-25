# M22-OPS-001 验收与脱敏证据报告（Windows 安装器进程占用保护，S7）

- **日期**：2026-12-25
- **岗位**：Frontend / Electron 打包负责人（`M22-OPS-001`，P1，选项 A）
- **工作区 / 分支 / 基准**：`F:\chongwu-projects\wt-wave-22-ops` / `feat/wave-22-ops-installer-mcp-guard` / `c7cafb9`（`origin/develop`）
- **安装包产物（Round-2 返工重编，`task-1315`，`build-win-installer.ps1 -SkipBackendBuild -SkipBackendSmoke`）**：
  - `Meeting-Copilot-Setup-1.13.3-x64.exe`：`275,055,295 bytes`（`262.31 MB`）
  - `SHA256`：`038C528B2B47C516A4189AD13AE239F384BB9C6637D41EEBD47ECC9FAD54F1DA`
  - `SHA512`：`5vQiPSfx5fOLhlyvBCgw5Wo1VQPi8fBgjHIwhvZ+L3QTMmuj117/3Mq6vfgGunaU/6PVV9v7syCyqAYF6+3VXA==`
  - `makensis`：零错误、零警告；`verify-update-assets.ps1`：**`PASS 11 / FAIL 0 / WARN 0 / SKIP 3`**
  - 签名状态：未签名（`OD-042` 待采购证书）；更新源：未配置（`OD-041`）
  - *（注：首轮 `task-1165` 全量构建含后端 PyInstaller 冻结与冒烟，产物 SHA256 `38217416...3F355`；Round-1 返工 `task-1293` 产物 SHA256 `8509A1FD...CAEB2`；本轮未修改任何后端代码，故重编跳过后端阶段。）*

## 1. 实现摘要（严格仅 2 个 Allowed Modules）

- **`frontend/resources/installer-mcp.nsh`（新增 + Round-1 返工）**：
  - **三钩子全路径覆盖（`B-1` 修复）**：
    1. `!macro customCheckAppRunning`：覆盖非提权/外层安装与卸载（`installSection.nsh:36`、`uninstaller.nsh:19,150`）。
    2. `!macro customInit`（`!ifndef BUILD_UNINSTALLER`）：覆盖 `UAC_IsInnerInstance` + `Silent` 提权内层安装/升级（`installSection.nsh:35` 会跳过 `CHECK_APP_RUNNING`，本钩子在 `initMultiUser` 之后、`Section "install"` / `uninstallOldVersion` 之前执行）。
    3. `!macro customPageAfterChangeDir`（`!ifndef BUILD_UNINSTALLER`）：覆盖 `UAC_IsInnerInstance` + 交互式提权内层安装/升级，镜像 `instFilesPre` 的 `\${APP_FILENAME}` 追加逻辑，在 `MUI_PAGE_INSTFILES` / `uninstallOldVersion` 之前执行。
  - **作用域对齐 `installSection.nsh:52-58`（`M-1` 修复）**：安装期始终预检目标 `$INSTDIR` 与 `HKCU` 旧安装路径；仅在 `$installMode == "all"` 时预检 `HKLM` 旧安装路径（避免非管理员 `/currentuser` 安装被无关 `Program Files` 只读 ACL 误拦）。
  - **`UninstallString` 父目录回退（`L-1`）**：`InstallLocation` 为空时从 `UninstallString`（含 `UNINSTALL_REGISTRY_KEY_2` 回退）经 PowerShell `Resolve-UninstDir`（使用 `[char]34` 避免双引号转义）解析父目录。
  - **局部寄存器 `$R5` 定位 PowerShell**：不依赖 `CHECK_APP_RUNNING` 才声明的全局 `$PowerShellPath`，确保 `customInit` 零 `warning 6000`；注释修正 WOW64 32-bit PowerShell 说明（`L-3`）。
  - **UTF-16 环境变量寄存器传参（`L-4`）**：`SetEnvironmentVariableW` 改用 `w R6..R8`（零双引号解析风险、安全支持空格/中文/单引号 `'`/双引号 `"`/`$`/`%`）。
  - **写脚本失败 fail-closed（`M-2` 修复）**：`FileClose $R9` 后补齐粘性 `${Errors}` 校验，异常立即静默 `SetErrorLevel 3` + `Quit` / 交互 `MB_ICONSTOP` + `Quit`。
  - **精确比对与独占锁**：`[IO.Path]::GetFullPath()` 精确相等（消除相邻同前缀目录误伤）+ `FileAccess::ReadWrite` / `FileShare::None` 独占锁探测（已于 Windows 实测对运行中 `.exe` 抛 `IOException`、对空闲 `.exe` 正常打开；`Read`+`None` 对运行中 `.exe` 无法拦截）。
  - **Fail-closed**：`Win32_Process` 枚举失败、同名进程 `ExecutablePath` 不可读、权限不足均返 `exit 3`；交互模式中文 `MB_RETRYCANCEL`（无「跳过继续」），静默 `/S` 非零 `SetErrorLevel`（`1`/`2`/`3`）并 `Quit`。
- **`frontend/electron-builder.yml`**：仅在 `nsis:` 下新增 `include: installer-mcp.nsh` 一行。

## 2. S7 实测证据矩阵（`task-1298`，严格区分 `REAL` / `NOT_EXECUTED`）

### 2.1 真实编译 `.exe` `/currentuser /S` 拦截目标目录在途 `--mcp` 实测 — **PASS（`REAL`）**

- **环境**：向 `C:\Users\Lenovo\AppData\Local\Temp\mc-s7-live-cu-v2\MC'测试 1\resources\backend`（含空格、中文、单引号 `'`）拷贝真实冻结后端并启动真实 `--mcp`（`PID 27800`）；宿主机 `HKLM` `v1.13.2` 后台 `PID 48288` 同时存活。
- **测试命令**：`Meeting-Copilot-Setup-1.13.3-x64.exe /currentuser /S /D=C:\Users\Lenovo\AppData\Local\Temp\mc-s7-live-cu-v2\MC'测试 1`
- **实测结果**：
  - `TEST1_COMPLETED_MS = 4151`
  - **`TEST1_INSTALLER_EXIT_CODE = 2`**（精准拦截）
  - **`TEST1_MCP_ALIVE_AFTER = True`**（未强杀目标 `--mcp`）
  - **`TEST1_APP_EXE_CREATED = False`**、`TEST1_HKCU_CREATED = False`、`TEST1_HOST_48288_ALIVE = True`（零破坏、零文件改动）
- *（历史参考：首轮 `v1` 因未区分 `$installMode`，`/currentuser` 在无目标进程时也拦截了宿主机 `HKLM` `PID 48288` 返 `exit 2`；`v2` 修复 `M-1` 后已改为精准按作用域校验。）*

### 2.2 从 `installer-mcp.nsh` 抽取的真实 `.ps1` 脚本 × 真实冻结 `meeting-copilot-backend.exe --mcp` 矩阵 — **PASS（8/8，`REAL`）**

测试目录含空格、中文与单引号：`MC'测试 1` 与相邻同前缀 `MC'测试 12`（真实 `--mcp` `PID 51956` 运行于 `MC'测试 12`）。

| 用例 | 输入条件 | 期望退出码 | 实测退出码 |
|---|---|---|---|
| Case A | `INSTDIR = MC'测试 1`（`...12` 的前缀）且 `...12` `--mcp` 运行中 | `0`（零误伤） | **`0`** |
| Case B | `INSTDIR = MC'测试 12` 且 `...12` `--mcp` 运行中 | `2` | **`2`** |
| Case C | `INSTDIR = MC'测试 1`、`OLD_DIR_HKCU = MC'测试 12` 且 `...12` `--mcp` 运行中 | `2`（防旧卸载器） | **`2`** |
| Case D | `INSTDIR = MC'测试 1`、`OLD_DIR_HKLM = F:\meeting-copilot\Meeting Copilot`（真实 `PID 48288`） | `2` | **`2`** |
| Case H | `OLD_DIR_HKCU = ""`、`OLD_UNINST_HKCU = "<dir12>\Uninstall Meeting Copilot.exe" /currentuser`（`L-1` 回退） | `2` | **`2`** |
| Case E | 优雅关闭 `PID 51956` 后检测 `MC'测试 12` | `0` | **`0`** |
| Case F | 无匹配进程但独占锁住 `meeting-copilot-backend.exe` | `2` | **`2`** |
| Case G | 释放文件锁后检测 `MC'测试 12` | `0` | **`0`** |

### 2.3 诚实标注 `NOT_EXECUTED`（依 `M22-OPS-001` AC-3）

| 场景 | 状态 | 原因 |
|---|---|---|
| 干净虚拟机/无既有 `HKLM` 安装环境下的完整静默覆盖安装与卸载往返（退出码 `0`） | **`NOT_EXECUTED`** | 本机已存在真实 `HKLM` `v1.13.2` 安装与在途 `PID 48288`，严禁执行破坏性覆盖或卸载 |
| 交互式安装/卸载中文 `MB_RETRYCANCEL` 弹窗人工点击「重试 → 成功 / 取消 → 零改动」 | **`NOT_EXECUTED`** | 需人工在桌面 GUI 环境点击验证 |
| 真实 UAC 提权弹窗及 `UAC_IsInnerInstance`（`customInit` / `customPageAfterChangeDir`）真机点击实测 | **`NOT_EXECUTED`** | 代码路径已补齐（`B-1`），但后台非交互 Shell 无法完成 UAC 人工点击 |
| 已发布 `v1.13.2`/`v1.13.3` 旧卸载器自身 `/S --updated` 分支实测 | **`NOT_EXECUTED`** | 旧卸载器二进制不可改写；新安装器已补齐三钩子前置阻断进入 |

## 3. Round-1 独立审查返工摘要（`aaf1d45` 之上）

首轮只读独立审查（`4486d5cd-7786-4b23-9cb9-fed3e4f9ef74`）结论为 `NEEDS_REWORK`（`1B / 0H / 2M / 4L`）。已闭环：
- **`B-1`**：新增 `customInit`（静默提权内层）与 `customPageAfterChangeDir`（交互提权内层，镜像 `instFilesPre` 的 `\${APP_FILENAME}` 追加）调用同一 `_MC_RUN_OCCUPANCY_CHECK` 宏；修复编译期 `warning 6000`（改用局部寄存器 `$R5`）。
- **`M-1`**：`HKLM` 旧目录预检限定于 `$installMode == "all"`；并在 Windows 实测确认 `FileAccess::Read`+`None` 对运行中 `.exe` 无法拦截，保留 `ReadWrite`+`None`（且因限定 `all` 模式而不会误伤 `/currentuser`）。
- **`M-2`**：`FileClose $R9` 后补齐粘性 `${Errors}` 检查并 fail-closed `exit 3`。
- **`L-1` / `L-3` / `L-4`**：新增 `UninstallString` 父目录回退（Case H 实测 `exit 2`），修正 WOW64 注释，改用 `w R6..R8` 寄存器语法；`L-2`（被复制出的裸卸载器未带 `_?=`）保留为 app-builder-lib 上游固有顺序说明。

## 4. Forbidden Modules 核验与回滚方案

- **修改文件**：`frontend/resources/installer-mcp.nsh`、`frontend/electron-builder.yml`、`planning/progress/2026-12-25/wave-22/ops/ACCEPTANCE_REPORT.md`。
- **Forbidden Modules 核验**：`backend/**`、`frontend/src/**`、`frontend/electron/**`、`node_modules/**`、更新源、签名策略、`docs/**`、`AGENTS.md` **零改动**。
- **回滚方案**：移除 `electron-builder.yml` 中的 `include: installer-mcp.nsh` 并删除 `frontend/resources/installer-mcp.nsh`，重新执行 `build-win-installer.ps1` 并复核更新资产即可。
- **`M-3`（Round-2 审查发现，静默双安装 `HKLM + HKCU` 提权）**：在 `customInit` 内调用 `_MC_RUN_OCCUPANCY_CHECK` 前补入幂等的 `!insertmacro setInstallModePerAllUsers`（已核实 `multiUser.nsh:93-97` 会保留 `/D=`），确保 `HKLM` 必被检测。v3 重编（`task-1315`）及真实 `/currentuser /S` 拦截冒烟（`task-1320`，目标 `--mcp` `PID 18476`、`V3_COMPLETED_MS=4027`、`V3_INSTALLER_EXIT_CODE=2`、`V3_MCP_ALIVE_AFTER=True`、`V3_APP_EXE_CREATED=False`、`V3_HKCU_CREATED=False`、`V3_HOST_48288_ALIVE=True`）已全部通过。
- **放行建议**：待 Round-3 审查通过后，**在补齐干净 VM 覆盖/卸载往返与真实 UAC/GUI 弹窗点击实测前，建议保持 `REVIEW` / 条件完成（不直接合入 `main` 发布）**。
