@echo off
rem Compatibility alias. Use START.bat for all normal operation.
call "%~dp0..\..\START.bat"
exit /b %errorlevel%
