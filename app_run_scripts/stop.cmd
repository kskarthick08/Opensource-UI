@echo off
powershell.exe -NoProfile -File "%~dp0stop.ps1"
exit /b %ERRORLEVEL%
