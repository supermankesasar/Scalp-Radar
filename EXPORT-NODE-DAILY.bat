@echo off
setlocal
cd /d "%~dp0"
node node_runtime\export_daily.mjs
set "RESULT=%errorlevel%"
pause
exit /b %RESULT%
