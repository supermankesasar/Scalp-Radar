@echo off
setlocal
cd /d "%~dp0"
where node >nul 2>&1
if errorlevel 1 (
  echo Node.js LTS minimal 22 diperlukan.
  pause
  exit /b 1
)
node -e "if(Number(process.versions.node.split('.')[0])<22)process.exit(1)"
if errorlevel 1 (
  echo Node.js minimal 22 diperlukan.
  pause
  exit /b 1
)
rem Avoid the default legacy scanner port when known occupied. This is not a global process lock.
powershell -NoProfile -Command "if (Get-NetTCPConnection -LocalPort 8765 -State Listen -ErrorAction SilentlyContinue) { exit 1 } else { exit 0 }"
if errorlevel 1 (
  echo Tutup Python Scalp Radar dan START-AUTO terlebih dahulu.
  pause
  exit /b 1
)
echo Pastikan tidak ada scanner Python atau collector lain yang memakai IP/API budget sama.
echo Node shadow: public market, Binance R08 formula only, MEXC price preview.
echo Tidak menulis database produksi, tidak menjalankan order, bukan sinyal produksi.
echo Buka http://127.0.0.1:8799
set "SCANNER_NODE_SHADOW=1"
set "SCANNER_NODE_OPEN_BROWSER=1"
set "SCANNER_NODE_PORT=8799"
echo Menunggu SERVER READY sebelum browser dibuka...
node node_runtime\server.mjs
set "RESULT=%errorlevel%"
echo Node berhenti, exit code: %RESULT%
pause
exit /b %RESULT%
