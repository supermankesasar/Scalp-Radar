@echo off
setlocal
cd /d "%~dp0..\.."
echo ALL active Binance crypto USDT perpetuals + eligible gold; maximum 15 minutes after setup.
echo Stop START-AUTO and all other collectors first. No production DB or orders.
pause
if not exist ".venv-hybrid\Scripts\python.exe" (
  py -3.12 -m venv .venv-hybrid
  if errorlevel 1 goto fail
)
".venv-hybrid\Scripts\python.exe" -m pip install -r research\python_wasp\requirements.txt
if errorlevel 1 goto fail
".venv-hybrid\Scripts\python.exe" -m unittest research.python_wasp.test_candidate research.python_wasp.test_trial research.python_wasp.test_v2 research.python_wasp.test_v3 research.python_wasp.test_archive_v3 -v
if errorlevel 1 goto fail
".venv-hybrid\Scripts\python.exe" -m research.python_wasp.trial_v3 --minutes 15
if errorlevel 1 goto fail
echo Upload cycles.jsonl and summary.json from latest hybrid-trials\v3-* directory.
pause
exit /b 0
:fail
echo Failed. Copy console errors.
pause
exit /b 1
