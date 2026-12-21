@echo off
cd /d "%~dp0"
set "BOOT=%~dp0main\tools\bootstrap.ps1"
if not exist "%BOOT%" set "BOOT=%~dp0tools\bootstrap.ps1"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%BOOT%" -Mode Export
if errorlevel 1 echo Failed. Review message above.
pause
