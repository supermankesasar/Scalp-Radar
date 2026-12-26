@echo off
setlocal
cd /d "%~dp0"
py -3 swing_backfill.py %*
exit /b %errorlevel%
