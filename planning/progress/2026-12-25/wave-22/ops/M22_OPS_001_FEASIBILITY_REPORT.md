# M22-OPS-001 可行性门槛评估报告（`WAVE_22_PLAN.md §2.2`）

- **日期**：2026-12-25
- **岗位**：Frontend / Electron 打包负责人（`M22-OPS-001`，P1，独立评估与放行）
- **核查基线**：`electron-builder.yml`（`v1.13.3`）、`app-builder-lib@26.18.0` 只读 NSIS 模板（`wt-wave-22\frontend\node_modules\app-builder-lib\templates\nsis\`）
- **状态**：**可行性评估已完成（仅静态只读核查）；S7 安装包实测仍为 `NOT_EXECUTED`**

## 1. 四项门槛逐条核查结果（附精确源码行号）

| 门槛 | 源码证据（只读） | 结论与风险 |
|---|---|---|
| **1. 最终 `$INSTDIR` 确定时机** | `assistedInstaller.nsh:22-46`：在 `MUI_PAGE_DIRECTORY` 后经 `instFilesPre` 补全 `${APP_FILENAME}` 子目录，随后才进入 `MUI_PAGE_INSTFILES`。`installSection.nsh:33-38,52-66,81-83`：`!insertmacro CHECK_APP_RUNNING`（非 `UAC_IsInnerInstance` 时）在 `uninstallOldVersion`、`installApplicationFiles` 与 `customInstall` 之前执行。 | **可行**。`!macro customCheckAppRunning` 在最终目录确定后、任何卸旧/终止/复制前运行；`customInit` 太早、`customInstall` 太晚，均不可用。 |
| **2. `customCheckAppRunning` 覆盖与卸载路径** | `allowOnlyOneInstallerInstance.nsh:32-43`：定义 `customCheckAppRunning` 会完整替换默认 `_CHECK_APP_RUNNING`（`64-150` 行含 `StartsWith('$INSTDIR')` 与 `Stop-Process -Force` / `taskkill`）。`uninstaller.nsh:18-35,145-165`：静默卸载在 `un.onInit` 先调 `un.checkAppRunning`（早于 `customUnInit`），交互卸载在 `Section "un.Uninstall"` 开头调用（早于 `customUnInstall`）。 | **可行但须重写主程序退出逻辑**。替换 `customCheckAppRunning` 后必须同时保留主程序 `Meeting Copilot.exe` 安全退出检查，且覆盖安装与卸载两端均走同一宏。 |
| **3. 已交付旧卸载器 `/S --updated` 风险** | `installUtil.nsh:155-239`：读取注册表旧 `UninstallString` / `InstallLocation`，复制至 `$PLUGINSDIR\old-uninstaller.exe` 并执行 `ExecWait '"$uninstallerFileNameTemp" /S /KEEP_APP_DATA $0 _?=$installationDir'`。已发布的 `v1.13.3` 旧卸载器内含 `StartsWith('$INSTDIR')` + `Stop-Process -Force` 默认分支（**无法从新安装器内改写旧卸载器二进制**）。 | **不可消除的历史风险（须前置预检缓解）**。新安装器 `customCheckAppRunning` 必须**同时预检新目标 `$INSTDIR` 与注册表读出的旧 `$installationDir`**（含末尾分隔符精确匹配防相邻同前缀目录误伤）；若任一目录检测到 `resources\backend\meeting-copilot-backend.exe`（含 `--mcp`）占用或无法读取进程列表，立即阻断升级并提示中文重试/取消（静默模式非零退出），**绝不放行进入旧卸载器默认强杀分支**。 |
| **4. 完整映像路径精确比对、特殊字符与权限不足** | 默认模板（`allowOnlyOneInstallerInstance.nsh:66,94`）使用单引号拼接 `'$INSTDIR'` 到 PowerShell `-C`，遇单引号路径会语法破裂，且 `StartsWith('$INSTDIR')` 无尾部 `\` 会误伤相邻目录（如 `C:\App` 匹配 `C:\App2`）。 | **可控**。须通过环境变量传参（零命令拼接）+ `[IO.Path]::GetFullPath()` 规范化完整映像路径精确相等比对 `resources\backend\meeting-copilot-backend.exe`（并结合文件独占打开尝试复核）；遇权限不足/无法枚举/非提权不可见其他用户进程时，交互模式提供中文「重试 / 取消」（取消零改动，重试重新枚举），静默模式直接非零退出（**无「跳过继续」**）。 |

## 2. 仍存在的不可静态证明边界（AC-3）

1. **UAC 双实例（outer/inner）**：`installSection.nsh:35` 在 `UAC_IsInnerInstance` 时跳过 `CHECK_APP_RUNNING`；若安装器提权后切换至内层实例，须在 Windows 真机实测确认外层检出与内层执行顺序之间无窗口竞态。
2. **旧版 `v1.13.3` 覆盖升级**：静态分析仅能证明「前置阻断可避免进入旧卸载器默认分支」，**无法替代真实旧版 `.exe` 覆盖安装 + 外部 `--mcp` 进程存活 + 静默卸载的 S7 实测**。
3. **当前 `frontend/electron-builder.yml`**：尚未添加 `nsis.include: installer-mcp.nsh`，也尚未创建 `frontend/resources/installer-mcp.nsh`。

## 3. 建议决策选项（供人工 CTO 裁定）

- **选项 A（继续实施 `M22-OPS-001` 并执行 S7 实测）**：在隔离分支新增 `frontend/resources/installer-mcp.nsh` 与 `electron-builder.yml` 单行 `nsis.include`，打包 Windows x64 安装器并按 `WAVE_22_PLAN.md` S7 实测旧版覆盖、同版覆盖、空格/中文/单引号路径、相邻同前缀目录、外部 `--mcp` 存活、普通/静默卸载（仍不改更新源/签名）。
- **选项 B（依 D-10 / AC-3 正式顺延 `M22-OPS-001`）**：保持现行 `v1.13.3` 安装器行为不变，将该项记录为已知运维限制并顺延至后续独立安装包波次。

> 说明：本报告为只读模板静态核查结论，**不等同 S7 安装包实测通过**；未改动 `electron-builder.yml` 或任何 vendor 模板。
