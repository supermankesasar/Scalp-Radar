@echo off
setlocal
rem Scanner directory is set by the parent Office launcher.
rem One launcher for daytime and overnight: scanner, research and market archive.
set "SCANNER_OVERNIGHT=1"
set "SCANNER_BACKGROUND=1"
set "SCANNER_WEBSOCKET=1"
set "SCANNER_R10=1"
set "SCANNER_R11=1"
set "SCANNER_R111=1"
set "SCANNER_R112=1"
if not defined SCANNER_R12 set "SCANNER_R12=1"
if not defined SCANNER_R12_SPOT set "SCANNER_R12_SPOT=1"
if not defined SCANNER_LIVE_FILTER set "SCANNER_LIVE_FILTER=R08_MULTI_CORE"
set "HOST=127.0.0.1"
set "PORT=8765"
if not defined SCANNER_OPEN_BROWSER set "SCANNER_OPEN_BROWSER=1"
rem if not defined SCANNER_DB, local_runner.py selects persistent database
rem Avoid starting a second collector against the same database if port is occupied.
powershell -NoProfile -Command "if (Get-NetTCPConnection -LocalPort 8765 -State Listen -ErrorAction SilentlyContinue) { exit 1 } else { exit 0 }"
if errorlevel 1 (
  echo Port 8765 is already in use or the port check failed.
  echo Close the existing Scalp Radar terminal before starting again.
  pause
  exit /b 1
)
echo Scalp Radar R11.1 - R08 dashboard, R10 and R11 comparator retained
echo Database: persistent local path (or SCANNER_DB override)
echo Live filter: %SCANNER_LIVE_FILTER%
echo CPU calculation workers: auto ^(override SCANNER_CPU_WORKERS^)
echo Browser: http://127.0.0.1:8765
echo Collection: http://127.0.0.1:8765/api/overnight
echo Research: http://127.0.0.1:8765/api/research
echo WebSocket: http://127.0.0.1:8765/api/websocket
echo Research 1M: http://127.0.0.1:8765/api/research/1m
echo R10: http://127.0.0.1:8765/api/research/r10
echo R11 preview: http://127.0.0.1:8765/api/radar/r11
echo R11.1 radar: http://127.0.0.1:8765/api/radar/r111
echo R11.1 report: http://127.0.0.1:8765/api/research/r111
echo R11.2 live preview: http://127.0.0.1:8765/api/radar/r112
echo R11.2 Impulse Exhaustion: http://127.0.0.1:8765/api/research/r112
echo REST budget: http://127.0.0.1:8765/api/rest-budget
echo Runtime: http://127.0.0.1:8765/api/runtime
echo Keep this terminal and PC running. Browser may be closed.
if not defined SCALPRADAR_OFFICE_PYTHON (
  echo Office Python path not set. Start START-OFFICE.bat.
  exit /b 1
)
set PY="%SCALPRADAR_OFFICE_PYTHON%"
%PY% -c "import websockets; assert websockets.__version__ == '15.0.1'" >nul 2>&1
if errorlevel 1 (
  echo Installing required WebSocket library...
  %PY% -m pip install -r requirements.txt
  if errorlevel 1 (
    echo WebSocket dependency installation failed. Check internet or Python installation.
    pause
    exit /b 1
  )
)
%PY% -u local_runner.py
set "RESULT=%errorlevel%"
if "%RESULT%"=="86" exit /b 86
echo Server stopped. Review the messages above.
pause
exit /b %RESULT%
