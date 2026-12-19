@echo off
setlocal
cd /d "%~dp0..\.."
echo Binance primary, MEXC comparison, 15-minute diagnostic after discovery.
echo Stop START-AUTO and all other collectors first. No production DB or orders.
pause
if not exist ".venv-hybrid\Scripts\python.exe" (
  py -3.12 -m venv .venv-hybrid
  if errorlevel 1 goto fail
)
".venv-hybrid\Scripts\python.exe" -m pip install -r research\python_wasp\requirements.txt
if errorlevel 1 goto fail
".venv-hybrid\Scripts\python.exe" -m unittest research.python_wasp.test_candidate research.python_wasp.test_trial research.python_wasp.test_v2 -v
if errorlevel 1 goto fail
".venv-hybrid\Scripts\python.exe" -m research.python_wasp.trial_v2 --minutes 15
if errorlevel 1 goto fail
echo Upload cycles.jsonl and summary.json from latest hybrid-trials\v2-* directory.
pause
exit /b 0
:fail
echo Failed. Copy console errors.
pause
exit /b 1
