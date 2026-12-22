@echo off
setlocal
set "ROOT=D:\ScalpRadar"
set "PY=%ROOT%\main\runtime\venv\Scripts\python.exe"
set "PYTHONPATH="
set "PYTHONUTF8=1"
set "PYTHONDONTWRITEBYTECODE=1"
set "OPENBLAS_NUM_THREADS=1"
if not exist "%PY%" (
  echo OFFICE runtime missing. No changes made.
  exit /b 1
)
if not exist "%ROOT%\trial\backfill\" (
  echo Missing local historical input under trial\backfill.
  exit /b 1
)
pushd "%~dp0" || exit /b 1
"%PY%" -B -u -m research.joint_evidence --trial "%ROOT%\trial" --recheck-r8
set "RESULT=%ERRORLEVEL%"
popd
if not "%RESULT%"=="0" (
  echo INCOMPLETE. Check the error above. No scanner action was requested.
  pause
  exit /b %RESULT%
)
explorer.exe "%ROOT%\trial\joint"
endlocal
