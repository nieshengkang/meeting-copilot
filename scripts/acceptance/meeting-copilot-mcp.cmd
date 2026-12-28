@echo off
rem Meeting Copilot — local read-only MCP server launcher (CCR-013 / 22 号裁决).
rem
rem Speaks JSON-RPC 2.0 over stdio (stdin/stdout) to an external MCP client such as
rem Claude Desktop or Cursor.  It is NOT started by the desktop app, does not listen on
rem any port and needs no MC_AUTH_TOKEN.  It opens the SQLite database read-only.
rem
rem Usage:
rem   meeting-copilot-mcp.cmd                  (default DB: %MC_DATA_DIR%\meeting_copilot.db)
rem   meeting-copilot-mcp.cmd --enable-review  (packaged only, default DB, per-preview approval)
rem   meeting-copilot-mcp.cmd --db "C:\path\meeting_copilot.db"
rem
rem If MC_DATA_DIR is not set, the script falls back to the packaged user-data path
rem   %APPDATA%\Meeting Copilot\data
rem (where the desktop app keeps its data directory).
setlocal DisableDelayedExpansion

rem 1) Work out the data dir: explicit MC_DATA_DIR wins; else %APPDATA%\Meeting Copilot\data.
if not defined MC_DATA_DIR (
  if defined APPDATA (
    set "MC_DATA_DIR=%APPDATA%\Meeting Copilot\data"
  )
)
if not defined MC_DATA_DIR (
  echo [meeting-copilot-mcp] MC_DATA_DIR is not set ^(set it to the Meeting Copilot data directory^). 1>&2
  exit /b 1
)
set "MC_DATA_DIR=%MC_DATA_DIR%"
set "MCP_DB=%MC_DATA_DIR%\meeting_copilot.db"

rem 2) Locate the backend entry.  Prefer the bundled frozen sidecar if one is next to us
rem    (installed layout: the launcher sits in resources\ → resources\backend\..., or in the
rem    app root → resources\backend\...), else the source layout (python -m app.mcp_server
rem    with MC_PYTHON_BIN or python on PATH).
if exist "%~dp0backend\meeting-copilot-backend.exe" (
  set "MCP_EXE=%~dp0backend\meeting-copilot-backend.exe"
  goto :run_exe
)
if exist "%~dp0resources\backend\meeting-copilot-backend.exe" (
  set "MCP_EXE=%~dp0resources\backend\meeting-copilot-backend.exe"
  goto :run_exe
)
if exist "%~dp0backend\dist\meeting-copilot-backend\meeting-copilot-backend.exe" (
  set "MCP_EXE=%~dp0backend\dist\meeting-copilot-backend\meeting-copilot-backend.exe"
  goto :run_exe
)
goto :run_python

:run_exe
rem Frozen sidecar: run as a module via its own entry, read-only MCP mode.
rem (The frozen exe is the same Python app; `--mcp` selects the MCP entry.)
if "%~1"=="--enable-review" goto :review
"%MCP_EXE%" --mcp --db "%MCP_DB%" %*
exit /b %ERRORLEVEL%

:review
if not "%~2"=="" exit /b 2
"%MCP_EXE%" --mcp --enable-review
exit /b %ERRORLEVEL%

:run_python
if defined MC_PYTHON_BIN (
  set "MCP_PY=%MC_PYTHON_BIN%"
) else (
  set "MCP_PY=python"
)
rem Source layout: backend\app\mcp\__main__.py → `python -m app.mcp_server`.
if exist "%~dp0backend\app\mcp\__main__.py" (
  pushd "%~dp0backend" >nul
  "%MCP_PY%" -m app.mcp_server --db "%MCP_DB%" %*
  set "MCP_EXIT=%ERRORLEVEL%"
  popd >nul
  exit /b %MCP_EXIT%
)
if exist "%~dp0..\..\backend\app\mcp\__main__.py" (
  pushd "%~dp0..\..\backend" >nul
  "%MCP_PY%" -m app.mcp_server --db "%MCP_DB%" %*
  set "MCP_EXIT=%ERRORLEVEL%"
  popd >nul
  exit /b %MCP_EXIT%
)
if exist "%~dp0..\backend\app\mcp\__main__.py" (
  pushd "%~dp0..\backend" >nul
  "%MCP_PY%" -m app.mcp_server --db "%MCP_DB%" %*
  set "MCP_EXIT=%ERRORLEVEL%"
  popd >nul
  exit /b %MCP_EXIT%
)
echo [meeting-copilot-mcp] Could not find app.mcp_server ^(looked for backend\\app\\mcp\\__main__.py^). 1>&2
exit /b 1
