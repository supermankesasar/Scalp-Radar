@echo off
setlocal
cd /d "%~dp0"
echo Stop START-AUTO, Python Scalp Radar and Node preview before continuing.
echo This trial uses public Binance and MEXC REST only, BTC/ETH 1m, for 60 minutes.
echo No production database writes or orders. Wasp is optional and not built by this launcher.
pause
if not exist ".venv-hybrid\Scripts\python.exe" (
  py -3.12 -m venv .venv-hybrid
  if errorlevel 1 (
    echo Python 3.12 required. Install it from python.org with Windows py launcher.
    pause
    exit /b 1
  )
)
".venv-hybrid\Scripts\python.exe" -m pip install -r research\python_wasp\requirements.txt
if errorlevel 1 goto fail
".venv-hybrid\Scripts\python.exe" -m unittest research.python_wasp.test_candidate research.python_wasp.test_trial -v
if errorlevel 1 goto fail
".venv-hybrid\Scripts\python.exe" -m research.python_wasp.trial
if errorlevel 1 goto fail
echo Upload trial.jsonl and summary.json from the latest hybrid-trials directory.
pause
exit /b 0
:fail
echo Trial failed. Copy the console error.
pause
exit /b 1
