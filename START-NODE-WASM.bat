@echo off
setlocal
cd /d "%~dp0"
set "SCANNER_NODE_FOLLOW_LEGACY=1"
set "SCANNER_COMPUTE_ENGINE=wasm"
echo Node + WASM native research runtime. Python tidak diperlukan.
call START-NODE-SHADOW.bat
exit /b %errorlevel%
