@echo off
setlocal
cd /d "%~dp0..\.."
where py >nul 2>&1
if not errorlevel 1 (
  py -3 archive\launchers\export_overnight.py
) else (
  python archive\launchers\export_overnight.py
)
pause
