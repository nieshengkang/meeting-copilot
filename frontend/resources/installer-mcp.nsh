; Wave 22 / M22-OPS-001 (S7): Precise process-occupancy guard for Meeting Copilot NSIS installer & uninstaller.
;
; Included via `nsis.include: installer-mcp.nsh` in `frontend/electron-builder.yml`
; (included in both installer and uninstaller scripts before `allowOnlyOneInstallerInstance.nsh`).
;
; Hook coverage across ALL execution modes:
; 1. Non-elevated / outer install & uninstall: `!macro customCheckAppRunning` replaces app-builder-lib's
;    default `_CHECK_APP_RUNNING` (runs at `installSection.nsh:36` and `uninstaller.nsh:19,150`).
; 2. Elevated silent inner install/upgrade (`UAC_IsInnerInstance` + `Silent`, where `installSection.nsh:35`
;    skips `CHECK_APP_RUNNING`): `!macro customInit` runs after `initMultiUser` sets `$installMode`,
;    `$INSTDIR`, and `SetRegView 64` (before `Section "install"` / `uninstallOldVersion`).
; 3. Elevated interactive inner install/upgrade (`UAC_IsInnerInstance` + non-`Silent`):
;    `!macro customPageAfterChangeDir` inserts a hidden `PageEx custom` whose PRE callback mirrors
;    `instFilesPre`'s `\${APP_FILENAME}` append and runs the exact same occupancy check before
;    `MUI_PAGE_INSTFILES` / `uninstallOldVersion`.
;
; Guarantees:
; - Scope matches `installSection.nsh:52-58`: per-machine (`$installMode == "all"`) checks `$INSTDIR`,
;   `HKLM`, and `HKCU` old install locations (falling back to `UninstallString` parent directory when
;   `InstallLocation` is empty); per-user (`CurrentUser`) checks `$INSTDIR` and `HKCU` only.
; - Passes all paths strictly via UTF-16 environment variables (`SetEnvironmentVariableW` with register
;   arguments `w R6..R8` to avoid quote parsing bugs) — zero command-line string interpolation, safe for
;   spaces, Chinese characters, single quotes (`'`), double quotes (`"`), `$`, and `%`.
; - Uses `[IO.Path]::GetFullPath()` exact image-path equality (no adjacent-prefix false positives) plus
;   `FileAccess::ReadWrite` / `FileShare::None` lock probe on `meeting-copilot-backend.exe` (verified
;   on Windows to fail with `IOException` on running executables and exclusive file locks).
; - Checks NSIS sticky `${Errors}` flag after `FileClose` (no fail-open on empty/truncated `.ps1`).
; - Fail-closed: unreadable `ExecutablePath`, enumeration errors, `UnauthorizedAccessException`, or
;   write errors exit `3`; silent `/S` sets non-zero `SetErrorLevel` (`1`/`2`/`3`) and `Quit` (never
;   force-kills, never skips); interactive mode shows Chinese `MB_RETRYCANCEL` (zero skip, cancel quits).

!macro _MC_CLEAR_CHECK_ENV
  System::Call 'Kernel32::SetEnvironmentVariableW(w "MC_CHECK_APP_EXE", i 0)'
  System::Call 'Kernel32::SetEnvironmentVariableW(w "MC_CHECK_INSTDIR", i 0)'
  System::Call 'Kernel32::SetEnvironmentVariableW(w "MC_CHECK_OLD_DIR_HKCU", i 0)'
  System::Call 'Kernel32::SetEnvironmentVariableW(w "MC_CHECK_OLD_DIR_HKLM", i 0)'
  System::Call 'Kernel32::SetEnvironmentVariableW(w "MC_CHECK_OLD_UNINST_HKCU", i 0)'
  System::Call 'Kernel32::SetEnvironmentVariableW(w "MC_CHECK_OLD_UNINST_HKLM", i 0)'
!macroend

!macro _MC_ABORT_SCRIPT_WRITE
  ${if} ${Silent}
    SetErrorLevel 3
    Quit
  ${else}
    MessageBox MB_ICONSTOP|MB_OK "无法创建或写入进程检测临时脚本，安装/卸载已安全中止（未修改任何文件）。"
    Quit
  ${endIf}
!macroend

!macro _MC_RUN_OCCUPANCY_CHECK _TARGET_DIR
  InitPluginsDir

  ; Under 32-bit NSIS on 64-bit Windows, `$SYSDIR` is WOW64-redirected to 32-bit PowerShell;
  ; `Get-CimInstance Win32_Process` still runs out-of-process (matches `allowOnlyOneInstallerInstance.nsh`).
  ; Use local register `$R5` (NOT `$PowerShellPath`) so `customInit` works before `CHECK_APP_RUNNING`.
  StrCpy $R5 "$SYSDIR\WindowsPowerShell\v1.0\powershell.exe"

  ; Capture target directory into $R6 before opening temp script.
  StrCpy $R6 "${_TARGET_DIR}"

  ; Write the pure-ASCII probe script into $PLUGINSDIR (auto-cleaned on exit; zero NSIS_MAX_STRLEN risk).
  ClearErrors
  FileOpen $R9 "$PLUGINSDIR\mc-check-running.ps1" w
  ${if} ${Errors}
    !insertmacro _MC_ABORT_SCRIPT_WRITE
  ${endIf}
  FileWrite $R9 "$$ErrorActionPreference = 'Stop'$\r$\n"
  FileWrite $R9 "$$ProgressPreference = 'SilentlyContinue'$\r$\n"
  FileWrite $R9 "try {$\r$\n"
  FileWrite $R9 "  $$appExeName = [string]$$env:MC_CHECK_APP_EXE$\r$\n"
  FileWrite $R9 "  if ([string]::IsNullOrWhiteSpace($$appExeName)) { exit 3 }$\r$\n"
  FileWrite $R9 "  function Resolve-UninstDir([string]$$raw) {$\r$\n"
  FileWrite $R9 "    if ([string]::IsNullOrWhiteSpace($$raw)) { return '' }$\r$\n"
  FileWrite $R9 "    $$s = $$raw.Trim()$\r$\n"
  FileWrite $R9 "    $$q = [string][char]34$\r$\n"
  FileWrite $R9 "    if ($$s.StartsWith($$q)) { $$end = $$s.IndexOf($$q, 1); if ($$end -gt 1) { $$s = $$s.Substring(1, $$end - 1) } }$\r$\n"
  FileWrite $R9 "    else { $$sp = $$s.IndexOf(' '); if ($$sp -gt 0) { $$s = $$s.Substring(0, $$sp) } }$\r$\n"
  FileWrite $R9 "    if ([string]::IsNullOrWhiteSpace($$s)) { return '' }$\r$\n"
  FileWrite $R9 "    return [IO.Path]::GetDirectoryName($$s)$\r$\n"
  FileWrite $R9 "  }$\r$\n"
  FileWrite $R9 "  $$dCu = [string]$$env:MC_CHECK_OLD_DIR_HKCU$\r$\n"
  FileWrite $R9 "  if ([string]::IsNullOrWhiteSpace($$dCu)) { $$dCu = Resolve-UninstDir ([string]$$env:MC_CHECK_OLD_UNINST_HKCU) }$\r$\n"
  FileWrite $R9 "  $$dLm = [string]$$env:MC_CHECK_OLD_DIR_HKLM$\r$\n"
  FileWrite $R9 "  if ([string]::IsNullOrWhiteSpace($$dLm)) { $$dLm = Resolve-UninstDir ([string]$$env:MC_CHECK_OLD_UNINST_HKLM) }$\r$\n"
  FileWrite $R9 "  $$rawDirs = @([string]$$env:MC_CHECK_INSTDIR, $$dCu, $$dLm)$\r$\n"
  FileWrite $R9 "  $$tApps = New-Object 'System.Collections.Generic.HashSet[string]' ([StringComparer]::OrdinalIgnoreCase)$\r$\n"
  FileWrite $R9 "  $$tBacks = New-Object 'System.Collections.Generic.HashSet[string]' ([StringComparer]::OrdinalIgnoreCase)$\r$\n"
  FileWrite $R9 "  foreach ($$d in $$rawDirs) {$\r$\n"
  FileWrite $R9 "    if ([string]::IsNullOrWhiteSpace($$d)) { continue }$\r$\n"
  FileWrite $R9 "    $$norm = [IO.Path]::GetFullPath($$d.Trim()).TrimEnd('\')$\r$\n"
  FileWrite $R9 "    if ([string]::IsNullOrWhiteSpace($$norm)) { continue }$\r$\n"
  FileWrite $R9 "    [void]$$tApps.Add([IO.Path]::GetFullPath((Join-Path $$norm $$appExeName)))$\r$\n"
  FileWrite $R9 "    [void]$$tBacks.Add([IO.Path]::GetFullPath((Join-Path $$norm 'resources\backend\meeting-copilot-backend.exe')))$\r$\n"
  FileWrite $R9 "  }$\r$\n"
  FileWrite $R9 "  if ($$tApps.Count -eq 0) { exit 3 }$\r$\n"
  FileWrite $R9 "  $$procs = Get-CimInstance -ClassName Win32_Process -ErrorAction Stop$\r$\n"
  FileWrite $R9 "  foreach ($$p in $$procs) {$\r$\n"
  FileWrite $R9 "    $$pname = [string]$$p.Name$\r$\n"
  FileWrite $R9 "    $$isBack = $$pname.Equals('meeting-copilot-backend.exe', [StringComparison]::OrdinalIgnoreCase)$\r$\n"
  FileWrite $R9 "    $$isApp = $$pname.Equals($$appExeName, [StringComparison]::OrdinalIgnoreCase)$\r$\n"
  FileWrite $R9 "    if (-not $$isBack -and -not $$isApp) { continue }$\r$\n"
  FileWrite $R9 "    $$ep = [string]$$p.ExecutablePath$\r$\n"
  FileWrite $R9 "    if ([string]::IsNullOrWhiteSpace($$ep)) { exit 3 }$\r$\n"
  FileWrite $R9 "    $$normEp = [IO.Path]::GetFullPath($$ep)$\r$\n"
  FileWrite $R9 "    if ($$tBacks.Contains($$normEp)) { exit 2 }$\r$\n"
  FileWrite $R9 "    if ($$tApps.Contains($$normEp)) { exit 1 }$\r$\n"
  FileWrite $R9 "  }$\r$\n"
  FileWrite $R9 "  foreach ($$bp in $$tBacks) {$\r$\n"
  FileWrite $R9 "    if (Test-Path -LiteralPath $$bp -PathType Leaf) {$\r$\n"
  FileWrite $R9 "      try {$\r$\n"
  FileWrite $R9 "        $$fs = [IO.File]::Open($$bp, [IO.FileMode]::Open, [IO.FileAccess]::ReadWrite, [IO.FileShare]::None)$\r$\n"
  FileWrite $R9 "        $$fs.Dispose()$\r$\n"
  FileWrite $R9 "      } catch [UnauthorizedAccessException] { exit 3 }$\r$\n"
  FileWrite $R9 "        catch [IO.IOException] { exit 2 }$\r$\n"
  FileWrite $R9 "    }$\r$\n"
  FileWrite $R9 "  }$\r$\n"
  FileWrite $R9 "  exit 0$\r$\n"
  FileWrite $R9 "} catch { exit 3 }$\r$\n"
  FileClose $R9
  ; Catch any sticky FileWrite/FileClose error (disk full, AV lock, truncation) -> fail closed (exit 3).
  ${if} ${Errors}
    !insertmacro _MC_ABORT_SCRIPT_WRITE
  ${endIf}

  ; Populate UTF-16 environment variables using raw registers (zero quote-parsing risk).
  System::Call 'Kernel32::SetEnvironmentVariableW(w "MC_CHECK_APP_EXE", w "${APP_EXECUTABLE_FILENAME}")'
  System::Call 'Kernel32::SetEnvironmentVariableW(w "MC_CHECK_INSTDIR", w R6)'

  ; Match `installSection.nsh:52-58`: check HKCU old install always during install; check HKLM only
  ; when `$installMode == "all"` (so non-admin `/currentuser` installs are not blocked by unrelated
  ; per-machine `Program Files` ACLs). Include `UninstallString` parent fallback when `InstallLocation` is empty.
  !ifndef BUILD_UNINSTALLER
    ReadRegStr $R7 HKCU "${INSTALL_REGISTRY_KEY}" InstallLocation
    ReadRegStr $R8 HKCU "${UNINSTALL_REGISTRY_KEY}" UninstallString
    !ifdef UNINSTALL_REGISTRY_KEY_2
      ${if} $R8 == ""
        ReadRegStr $R8 HKCU "${UNINSTALL_REGISTRY_KEY_2}" UninstallString
      ${endIf}
    !endif
    System::Call 'Kernel32::SetEnvironmentVariableW(w "MC_CHECK_OLD_DIR_HKCU", w R7)'
    System::Call 'Kernel32::SetEnvironmentVariableW(w "MC_CHECK_OLD_UNINST_HKCU", w R8)'

    ${if} $installMode == "all"
      ReadRegStr $R7 HKLM "${INSTALL_REGISTRY_KEY}" InstallLocation
      ReadRegStr $R8 HKLM "${UNINSTALL_REGISTRY_KEY}" UninstallString
      !ifdef UNINSTALL_REGISTRY_KEY_2
        ${if} $R8 == ""
          ReadRegStr $R8 HKLM "${UNINSTALL_REGISTRY_KEY_2}" UninstallString
        ${endIf}
      !endif
      System::Call 'Kernel32::SetEnvironmentVariableW(w "MC_CHECK_OLD_DIR_HKLM", w R7)'
      System::Call 'Kernel32::SetEnvironmentVariableW(w "MC_CHECK_OLD_UNINST_HKLM", w R8)'
    ${else}
      System::Call 'Kernel32::SetEnvironmentVariableW(w "MC_CHECK_OLD_DIR_HKLM", i 0)'
      System::Call 'Kernel32::SetEnvironmentVariableW(w "MC_CHECK_OLD_UNINST_HKLM", i 0)'
    ${endIf}
  !else
    System::Call 'Kernel32::SetEnvironmentVariableW(w "MC_CHECK_OLD_DIR_HKCU", i 0)'
    System::Call 'Kernel32::SetEnvironmentVariableW(w "MC_CHECK_OLD_DIR_HKLM", i 0)'
    System::Call 'Kernel32::SetEnvironmentVariableW(w "MC_CHECK_OLD_UNINST_HKCU", i 0)'
    System::Call 'Kernel32::SetEnvironmentVariableW(w "MC_CHECK_OLD_UNINST_HKLM", i 0)'
  !endif

  ${Do}
    nsExec::Exec `"$R5" -NoProfile -NonInteractive -ExecutionPolicy Bypass -File "$PLUGINSDIR\mc-check-running.ps1"`
    Pop $R0

    ${if} $R0 == "0"
      ${ExitDo}
    ${endIf}

    ${if} ${Silent}
      DetailPrint "Process occupancy check blocked install/uninstall (code=$R0)."
      !insertmacro _MC_CLEAR_CHECK_ENV
      ${if} $R0 == "1"
        SetErrorLevel 1
      ${elseif} $R0 == "2"
        SetErrorLevel 2
      ${else}
        SetErrorLevel 3
      ${endIf}
      Quit
    ${endIf}

    ${if} $R0 == "2"
      StrCpy $R1 "检测到目标目录下的 Meeting Copilot 后台或本地只读 MCP 服务（meeting-copilot-backend.exe）正在运行或被占用。$\r$\n$\r$\n请先在外部客户端（如 Claude Desktop / Cursor）中关闭相关 MCP 会话或退出后台服务，然后点击「重试」重新检测；点击「取消」将安全退出且不修改任何文件。"
    ${elseif} $R0 == "1"
      StrCpy $R1 "检测到 Meeting Copilot 主程序正在运行。$\r$\n$\r$\n请先完全退出 Meeting Copilot（包括系统托盘），然后点击「重试」重新检测；点击「取消」将安全退出且不修改任何文件。"
    ${else}
      StrCpy $R1 "无法完整检测目标目录的进程占用状态（可能是权限不足或安全策略限制）。$\r$\n$\r$\n为避免误伤正在运行的会话，安装/卸载已暂停。请以合适权限关闭相关程序后点击「重试」，或点击「取消」安全退出且不修改任何文件。"
    ${endIf}
    ${If} ${Cmd} `MessageBox MB_RETRYCANCEL|MB_ICONEXCLAMATION "$R1" IDRETRY`
      ${Continue}
    ${EndIf}
    !insertmacro _MC_CLEAR_CHECK_ENV
    Quit
  ${Loop}

  !insertmacro _MC_CLEAR_CHECK_ENV
!macroend

!macro customCheckAppRunning
  !insertmacro _MC_RUN_OCCUPANCY_CHECK "$INSTDIR"
!macroend

!ifndef BUILD_UNINSTALLER
  ; B-1 fix: `installSection.nsh:35` skips `CHECK_APP_RUNNING` when `UAC_IsInnerInstance` is true.
  ; Run the exact same guard in `customInit` for silent elevated inner instances (after `initMultiUser`).
  !macro customInit
    ${if} ${UAC_IsInnerInstance}
    ${andIf} ${Silent}
      ; M-3 fix: In dual-install (HKLM + HKCU) silent upgrades, `initMultiUser` leaves
      ; `$installMode = "CurrentUser"` and `$INSTDIR = HKCU` until `installer.nsi:117` runs.
      ; Calling `setInstallModePerAllUsers` (safe & idempotent; preserves `/D=`) ensures HKLM
      ; is always checked before `Section "install"` / `uninstallOldVersion`.
      !insertmacro setInstallModePerAllUsers
      !insertmacro _MC_RUN_OCCUPANCY_CHECK "$INSTDIR"
    ${endIf}
  !macroend

  ; B-1 fix: Run the exact same guard for interactive elevated inner instances right after
  ; `MUI_PAGE_DIRECTORY`, mirroring `instFilesPre`'s `\${APP_FILENAME}` append before `MUI_PAGE_INSTFILES`.
  !macro customPageAfterChangeDir
    PageEx custom
      PageCallbacks mc_CheckElevatedInnerPre
    PageExEnd
    Function mc_CheckElevatedInnerPre
      ${if} ${UAC_IsInnerInstance}
        StrCpy $R6 "$INSTDIR"
        !ifdef allowToChangeInstallationDirectory
          ${StrContains} $0 "${APP_FILENAME}" $R6
          ${if} $0 == ""
            StrCpy $R6 "$R6\${APP_FILENAME}"
          ${endIf}
        !endif
        !insertmacro _MC_RUN_OCCUPANCY_CHECK "$R6"
      ${endIf}
      Abort
    FunctionEnd
  !macroend
!endif
