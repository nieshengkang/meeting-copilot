@echo off
setlocal
chcp 65001 >nul

set "REPO_ROOT=%~dp0"
if "%REPO_ROOT:~-1%"=="\" set "REPO_ROOT=%REPO_ROOT:~0,-1%"

set "MC_PYTHON_BIN=%REPO_ROOT%\backend\.venv\Scripts\python.exe"
set "MC_BACKEND_CWD=%REPO_ROOT%\backend"
set "NO_PROXY=127.0.0.1,localhost"
set "HTTP_PROXY="
set "HTTPS_PROXY="
set "ALL_PROXY="
set "http_proxy="
set "https_proxy="
set "all_proxy="

if /I "%~1"=="--dev" (
  set "MC_RUNTIME_PROFILE=development"
) else if /I "%~1"=="-dev" (
  set "MC_RUNTIME_PROFILE=development"
) else if not defined MC_RUNTIME_PROFILE (
  set "MC_RUNTIME_PROFILE=production"
)

if not exist "%MC_PYTHON_BIN%" (
  echo [ERROR] Python virtualenv not found: %MC_PYTHON_BIN%
  echo Please run: python -m venv backend\.venv ^&^& backend\.venv\Scripts\pip install -r backend\requirements.txt
  pause
  exit /b 1
)

if not exist "%REPO_ROOT%\frontend\node_modules\electron\dist\electron.exe" (
  echo [ERROR] Electron binary not found in frontend\node_modules.
  echo Please run: cd frontend ^&^& npm ci --registry=https://registry.npmjs.org
  pause
  exit /b 1
)

if not exist "%REPO_ROOT%\frontend\dist-electron\main.js" (
  echo [INFO] Building frontend and Electron main process...
  pushd "%REPO_ROOT%\frontend"
  call npm run build
  if errorlevel 1 (
    popd
    pause
    exit /b 1
  )
  popd
)

echo [INFO] Starting Meeting Copilot (Runtime Profile: %MC_RUNTIME_PROFILE%)...
pushd "%REPO_ROOT%\frontend"
start "Meeting Copilot" "%REPO_ROOT%\frontend\node_modules\electron\dist\electron.exe" .
popd
endlocal
