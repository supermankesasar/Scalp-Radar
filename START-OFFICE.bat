@echo off
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0tools\START-OFFICE-RESEARCH.ps1"
pause
