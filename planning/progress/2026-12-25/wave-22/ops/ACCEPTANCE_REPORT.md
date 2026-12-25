# M22-OPS-001 验收与脱敏证据报告（Windows 安装器进程占用保护，S7）

- **日期**：2026-12-25
- **岗位**：Frontend / Electron 打包负责人（`M22-OPS-001`，P1，选项 A）
- **工作区 / 分支 / 基准**：`F:\chongwu-projects\wt-wave-22-ops` / `feat/wave-22-ops-installer-mcp-guard` / `c7cafb9`（`origin/develop`）
- **安装包产物**（`task-1165`，`scripts/build-win-installer.ps1`）：
  - `Meeting-Copilot-Setup-1.13.3-x64.exe`：`275,053,634 bytes`（`262.31 MB`）
  - `SHA256`：`38217416CB6E2373E47E3F5913E1DF518F5CF4340D97036D0757673CC783F355`
  - `SHA512`：`dzZKfhOjUmO9Wfe6zqncblf5vrqC5EKPuNblSd9vad/RTuNQc4BLald9iauWWOdODADQrQtV139+qJcdFpm5CQ==`
  - `verify-update-assets.ps1`：**`PASS 11 / FAIL 0 / WARN 0 / SKIP 3`**
  - 签名状态：未签名（`OD-042` 待采购证书）；更新源：未配置（`OD-041`）

## 1. 实现摘要（严格仅 2 个 Allowed Modules）

- **`frontend/resources/installer-mcp.nsh`（新增）**：
  - 定义 `!macro customCheckAppRunning`（同时覆盖安装 `CHECK_APP_RUNNING` 与卸载 `un.checkAppRunning`）。
  - 在 `instFilesPre` 最终确定 `$INSTDIR` 后、任何 `uninstallOldVersion` / 文件复制 / 卸载删除前运行；调用 `InitPluginsDir` 并在 `$PLUGINSDIR\mc-check-running.ps1` 写出可读检测脚本（避免 `NSIS_MAX_STRLEN` 风险与命令拼接）。
  - 全部路径通过 `Kernel32::SetEnvironmentVariableW` UTF-16 环境变量传递（零命令拼接，安全支持空格、中文、单引号 `'`、`$`、`%`）。
  - 安装期同时预检 `$INSTDIR` 与 `HKCU` / `HKLM` 注册表旧 `InstallLocation`（阻止误入已发布的旧卸载器默认强杀分支）；卸载期仅预检 `$INSTDIR`。
  - 使用 `[IO.Path]::GetFullPath()` 完整映像路径精确比对（消除 `StartsWith('$INSTDIR')` 相邻同前缀目录误伤）+ `resources\backend\meeting-copilot-backend.exe` 独占文件锁探测。
  - **Fail-closed**：`Win32_Process` 枚举失败、同名进程 `ExecutablePath` 不可读、或权限不足均返 `exit 3`；交互模式弹中文 `MB_RETRYCANCEL`（`LogicLib` `${If} ${Cmd}` 无脆弱相对跳转，无「跳过继续」按钮，取消零改动）；静默模式 `/S` 设置非零 `SetErrorLevel`（`1`/`2`/`3`）并 `Quit`。
- **`frontend/electron-builder.yml`**：仅在 `nsis:` 下新增 `include: installer-mcp.nsh` 一行（未改动更新源、签名策略或 `node_modules` vendor 模板）。

## 2. S7 实测证据矩阵（严格区分 `REAL` / `NOT_EXECUTED`）

### 2.1 真实编译 `.exe` 静默拦截实测（宿主机真实 `v1.13.2` 在途进程保护）— **PASS（`REAL`）**

- **环境事实**：宿主机 `HKLM\Software\eceb7ea8-0c18-5efe-afb2-c687038ff820\InstallLocation` 指向真实已安装的 `v1.13.2`（`F:\meeting-copilot\Meeting Copilot`），且 **`meeting-copilot-backend.exe`（`PID 48288`）正在运行**。
- **测试命令**：`Meeting-Copilot-Setup-1.13.3-x64.exe /currentuser /S /D=C:\Users\Lenovo\AppData\Local\Temp\mc-s7-live-cu\MC'测试 1`（含空格、中文、单引号 `'`）
- **实测结果**：
  - `COMPLETED_IN = 5442ms`
  - **`INSTALLER_EXIT_CODE = 2`**（在进入 `uninstallOldVersion` 或复制任何文件前精准拦截）
  - **`POST_PID = 48288 ALIVE = True`**（未强杀宿主机现有后台）
  - **`DUMMY_FILES_COUNT = 0`**、`HKCU_CREATED = False`、`REAL_INSTALL_EXISTS = True`（零破坏、零文件改动）
- **附加记录（无 `/currentuser` 时）**：未加 `/currentuser` 直接 `/S` 触发 `app-builder-lib` 默认 `UAC.dll`（`HKLM` 既有安装导致外层提权等待交互确认），在无桌面点击的后台 Shell 中挂起（`nsw261D.tmp` 仅解压出 `StdUtils.dll` / `System.dll` / `UAC.dll`，尚未进入 `customCheckAppRunning`）；终止后 `PID 48288` 与原安装完好。

### 2.2 从 `installer-mcp.nsh` 抽取的真实 `.ps1` 脚本 × 真实冻结 `meeting-copilot-backend.exe --mcp` 矩阵（`task-1188`）— **PASS（7/7，`REAL`）**

测试目录含空格、中文与单引号：`C:\Users\Lenovo\AppData\Local\Temp\mc-s7-matrix\MC'测试 1` 与相邻同前缀 `MC'测试 12`（真实 `--mcp` `PID 5540` 运行于 `MC'测试 12`）。

| 用例 | 输入条件 | 期望退出码 | 实测退出码 |
|---|---|---|---|
| Case A | `INSTDIR = MC'测试 1`（`...12` 的前缀）且 `...12` `--mcp` 运行中 | `0`（零误伤） | **`0`** |
| Case B | `INSTDIR = MC'测试 12` 且 `...12` `--mcp` 运行中 | `2` | **`2`** |
| Case C | `INSTDIR = MC'测试 1`、`OLD_DIR_HKCU = MC'测试 12` 且 `...12` `--mcp` 运行中 | `2`（防旧卸载器） | **`2`** |
| Case D | `INSTDIR = MC'测试 1`、`OLD_DIR_HKLM = F:\meeting-copilot\Meeting Copilot`（真实 `PID 48288`） | `2` | **`2`** |
| Case E | 优雅关闭 `PID 5540` 后检测 `MC'测试 12` | `0` | **`0`** |
| Case F | 无匹配进程但独占锁住 `meeting-copilot-backend.exe` | `2` | **`2`** |
| Case G | 释放文件锁后检测 `MC'测试 12` | `0` | **`0`** |

### 2.3 诚实标注 `NOT_EXECUTED`（依 `M22-OPS-001` AC-3）

| 场景 | 状态 | 原因 |
|---|---|---|
| 干净虚拟机/无既有 `HKLM` 安装环境下的完整静默覆盖安装与卸载往返（退出码 `0`） | **`NOT_EXECUTED`** | 本机已存在真实 `HKLM` `v1.13.2` 安装与在途 `PID 48288`，严禁执行破坏性覆盖或卸载 |
| 交互式安装/卸载中文 `MB_RETRYCANCEL` 弹窗人工点击「重试 → 成功 / 取消 → 零改动」 | **`NOT_EXECUTED`** | 需人工在桌面 GUI 环境点击验证 |
| 真实 UAC 提权弹窗及 `UAC_IsInnerInstance` 内外层窗口竞态实测 | **`NOT_EXECUTED`** | 后台非交互 Shell 无法完成 UAC 人工点击 |
| 已发布 `v1.13.2`/`v1.13.3` 旧卸载器自身 `/S --updated` 分支实测 | **`NOT_EXECUTED`** | 旧卸载器二进制不可改写；新安装器已证明在前置 `customCheckAppRunning` 阻断进入 |

## 3. Forbidden Modules 核验与回滚方案

- **修改文件**：`frontend/resources/installer-mcp.nsh`（新增）、`frontend/electron-builder.yml`（新增 1 行）、`planning/progress/2026-12-25/wave-22/ops/ACCEPTANCE_REPORT.md`（本报告）。
- **Forbidden Modules 核验**：`backend/**`、`frontend/src/**`、`frontend/electron/**`、`node_modules/**`、更新源、签名策略、`docs/**`、`AGENTS.md` **零改动**。
- **回滚方案**：移除 `electron-builder.yml` 中的 `include: installer-mcp.nsh` 并删除 `frontend/resources/installer-mcp.nsh`，重新执行 `build-win-installer.ps1` 并复核更新资产即可。
- **放行建议**：默认静默防误杀与核心路径矩阵已获 `REAL` 证据通过，**在补齐干净 VM 覆盖/卸载往返与交互式 GUI/UAC 点击复验前，建议维持「条件完成 / 暂不直接合入 `main` 发布」**，是否合入 `develop` 供测试机实测请人工 CTO 裁定。
