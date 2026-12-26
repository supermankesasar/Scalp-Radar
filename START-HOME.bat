@echo off
cd /d "%~dp0"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0trial\tools\start-home.ps1"
if errorlevel 1 echo HOME start failed. Review above.
pause
