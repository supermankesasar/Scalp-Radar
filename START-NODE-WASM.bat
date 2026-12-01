@echo off
setlocal
cd /d "%~dp0"
if not defined LOCALAPPDATA (
 echo LOCALAPPDATA tidak tersedia.
 pause
 exit /b 1
)
if not defined SCANNER_NODE_SHADOW_DB (
 if not exist "%LOCALAPPDATA%\ScalpRadarNode\data" mkdir "%LOCALAPPDATA%\ScalpRadarNode\data"
 set "SCANNER_NODE_SHADOW_DB=%LOCALAPPDATA%\ScalpRadarNode\data\node-shadow.sqlite3"
)
set "SCANNER_COMPUTE_ENGINE=wasm"
echo Node + WASM native research runtime. Python tidak diperlukan.
call START-NODE-SHADOW.bat
exit /b %errorlevel%
