@echo off
setlocal EnableExtensions DisableDelayedExpansion
python -X utf8 -u "%~dp0canvas_panel.py" %*
set "rc=%errorlevel%"
if not "%rc%"=="0" pause
exit /b %rc%
