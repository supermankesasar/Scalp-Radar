@echo off
setlocal
cd /d "%~dp0..\.."
where node >nul 2>&1
if errorlevel 1 (
  echo Node.js LTS belum terinstall atau tidak ada di PATH.
  pause
  exit /b 1
)
node -e "if(Number(process.versions.node.split('.')[0])<22)process.exit(1)"
if errorlevel 1 (
  echo Node.js minimal versi 22 diperlukan.
  pause
  exit /b 1
)
echo Preview Native Node - tidak mengganti aplikasi produksi atau database.
echo Buka http://127.0.0.1:8799 di browser.
node node_runtime\server.mjs
pause
