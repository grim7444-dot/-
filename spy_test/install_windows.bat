@echo off
cd /d "%~dp0"
if not exist "%~dp0install.ps1" (
  echo Please extract the ZIP file first, then run this file again.
  pause
  exit /b 1
)
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0install.ps1"
set "RC=%errorlevel%"
if not defined SPY_TEST_NO_PAUSE pause
exit /b %RC%
