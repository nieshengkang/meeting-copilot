; Wave 22 / M22-OPS-001 (S7): Precise process-occupancy guard for Meeting Copilot NSIS installer & uninstaller.
;
; Included via `nsis.include: installer-mcp.nsh` in `frontend/electron-builder.yml`.
; Defines `!macro customCheckAppRunning` which replaces app-builder-lib's default `_CHECK_APP_RUNNING`
; (which uses unsafe `'StartsWith($INSTDIR)'` single-quote string interpolation and `Stop-Process -Force`).
;
; Guarantees:
; 1. Runs AFTER `instFilesPre` finalizes `$INSTDIR` and BEFORE `uninstallOldVersion` / file copy / removal.
; 2. Checks BOTH target `$INSTDIR` AND (during install) registry old `InstallLocation` (HKCU & HKLM) so
;    already-shipped old uninstallers are never entered while a backend/`--mcp` process is running.
; 3. Passes all paths strictly via Windows UTF-16 environment variables (`SetEnvironmentVariableW`) — zero
;    command-line interpolation, safe for spaces, Chinese characters, single quotes (`'`), `$`, and `%`.
; 4. Uses `[IO.Path]::GetFullPath()` exact image-path equality (no adjacent-prefix false positives) plus
;    an exclusive file-lock probe on `resources\backend\meeting-copilot-backend.exe`.
; 5. Fail-closed: if process enumeration fails or any same-name process has an unreadable `ExecutablePath`,
;    interactive mode shows Chinese Retry/Cancel (no Skip, Cancel quits with zero edits) and silent mode
;    exits non-zero without force-killing anything.

!macro customCheckAppRunning
  InitPluginsDir

  ; Ensure $PowerShellPath points to 64-bit / system WindowsPowerShell.
  ${if} $PowerShellPath == ""
    StrCpy $PowerShellPath "$SYSDIR\WindowsPowerShell\v1.0\powershell.exe"
  ${endIf}

  ; Write the human-readable probe script into $PLUGINSDIR (auto-cleaned on exit; zero NSIS_MAX_STRLEN risk).
  ClearErrors
  FileOpen $R9 "$PLUGINSDIR\mc-check-running.ps1" w
  ${if} ${Errors}
    ${if} ${Silent}
      SetErrorLevel 3
      Quit
    ${else}
      MessageBox MB_ICONSTOP|MB_OK "无法创建进程检测临时脚本，安装/卸载已安全中止（未修改任何文件）。"
      Quit
    ${endIf}
  ${endIf}
  FileWrite $R9 "$$ErrorActionPreference = 'Stop'$\r$\n"
  FileWrite $R9 "$$ProgressPreference = 'SilentlyContinue'$\r$\n"
  FileWrite $R9 "try {$\r$\n"
  FileWrite $R9 "  $$appExeName = [string]$$env:MC_CHECK_APP_EXE$\r$\n"
  FileWrite $R9 "  if ([string]::IsNullOrWhiteSpace($$appExeName)) { exit 3 }$\r$\n"
  FileWrite $R9 "  $$rawDirs = @($$env:MC_CHECK_INSTDIR, $$env:MC_CHECK_OLD_DIR_HKCU, $$env:MC_CHECK_OLD_DIR_HKLM)$\r$\n"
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

  ; Populate UTF-16 environment variables cleanly (never interpolated into command line).
  System::Call 'Kernel32::SetEnvironmentVariableW(w "MC_CHECK_APP_EXE", w "${APP_EXECUTABLE_FILENAME}")'
  System::Call 'Kernel32::SetEnvironmentVariableW(w "MC_CHECK_INSTDIR", w "$INSTDIR")'

  ; During install, also pre-check any existing registered InstallLocation to prevent old-uninstaller hazard.
  !ifndef BUILD_UNINSTALLER
    ReadRegStr $R7 HKCU "${INSTALL_REGISTRY_KEY}" InstallLocation
    System::Call 'Kernel32::SetEnvironmentVariableW(w "MC_CHECK_OLD_DIR_HKCU", w "$R7")'
    ReadRegStr $R8 HKLM "${INSTALL_REGISTRY_KEY}" InstallLocation
    System::Call 'Kernel32::SetEnvironmentVariableW(w "MC_CHECK_OLD_DIR_HKLM", w "$R8")'
  !else
    System::Call 'Kernel32::SetEnvironmentVariableW(w "MC_CHECK_OLD_DIR_HKCU", i 0)'
    System::Call 'Kernel32::SetEnvironmentVariableW(w "MC_CHECK_OLD_DIR_HKLM", i 0)'
  !endif

  ${Do}
    nsExec::Exec `"$PowerShellPath" -NoProfile -NonInteractive -ExecutionPolicy Bypass -File "$PLUGINSDIR\mc-check-running.ps1"`
    Pop $R0

    ${if} $R0 == "0"
      ${ExitDo}
    ${endIf}

    ${if} ${Silent}
      DetailPrint "Process occupancy check blocked install/uninstall (code=$R0)."
      System::Call 'Kernel32::SetEnvironmentVariableW(w "MC_CHECK_APP_EXE", i 0)'
      System::Call 'Kernel32::SetEnvironmentVariableW(w "MC_CHECK_INSTDIR", i 0)'
      System::Call 'Kernel32::SetEnvironmentVariableW(w "MC_CHECK_OLD_DIR_HKCU", i 0)'
      System::Call 'Kernel32::SetEnvironmentVariableW(w "MC_CHECK_OLD_DIR_HKLM", i 0)'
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
    ; Clear env vars on Cancel and abort cleanly.
    System::Call 'Kernel32::SetEnvironmentVariableW(w "MC_CHECK_APP_EXE", i 0)'
    System::Call 'Kernel32::SetEnvironmentVariableW(w "MC_CHECK_INSTDIR", i 0)'
    System::Call 'Kernel32::SetEnvironmentVariableW(w "MC_CHECK_OLD_DIR_HKCU", i 0)'
    System::Call 'Kernel32::SetEnvironmentVariableW(w "MC_CHECK_OLD_DIR_HKLM", i 0)'
    Quit
  ${Loop}

  ; Clear env vars after successful check.
  System::Call 'Kernel32::SetEnvironmentVariableW(w "MC_CHECK_APP_EXE", i 0)'
  System::Call 'Kernel32::SetEnvironmentVariableW(w "MC_CHECK_INSTDIR", i 0)'
  System::Call 'Kernel32::SetEnvironmentVariableW(w "MC_CHECK_OLD_DIR_HKCU", i 0)'
  System::Call 'Kernel32::SetEnvironmentVariableW(w "MC_CHECK_OLD_DIR_HKLM", i 0)'
!macroend
