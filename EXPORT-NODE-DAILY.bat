@echo off
setlocal
cd /d "%~dp0"
if not defined SCANNER_NODE_SHADOW_DB set "SCANNER_NODE_SHADOW_DB=%LOCALAPPDATA%\ScalpRadarNode\data\node-shadow.sqlite3"
if not exist "%~dp0exports" mkdir "%~dp0exports"
for /f %%i in ('powershell -NoProfile -Command "Get-Date -Format yyyyMMdd-HHmmss"') do set "STAMP=%%i"
node node_runtime\export_daily.mjs "%SCANNER_NODE_SHADOW_DB%" "%~dp0exports\node-daily-%STAMP%.jsonl"
pause
