@echo off
setlocal
cd /d "%~dp0"
echo Close all Scalp Radar scanners and auto launchers first.
powershell -NoProfile -Command "if (Get-NetTCPConnection -LocalPort 8799,8765 -State Listen -ErrorAction SilentlyContinue) { exit 1 } else { exit 0 }"
if errorlevel 1 (
 echo Scanner port still in use. Stop the scanner first.
 pause
 exit /b 1
)
node node_runtime\migrate_database.mjs
set "RESULT=%errorlevel%"
pause
exit /b %RESULT%
