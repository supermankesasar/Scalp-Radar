@echo off
cd /d "%~dp0"
call "%~dp0tools\EXPORT-LITE.bat" --daily --complete --detail %*
exit /b %errorlevel%
