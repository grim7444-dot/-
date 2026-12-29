@echo off
rem Start the Mini KOSPI bot (Kiwoom OpenAPI+, 32-bit Python). Keeps the window open on errors.
if /i not "%~1"=="__keep" (
  start "Mini KOSPI bot" cmd /k call "%~f0" __keep
  exit /b
)
cd /d "%~dp0"
set "PY32="
for %%V in (3.13 3.12 3.11 3.10 3.9) do (
  if not defined PY32 py -%%V-32 -c "import PyQt5" >nul 2>nul && set "PY32=py -%%V-32"
)
if not defined PY32 (
  echo 32-bit Python with PyQt5 not found. Run install_bot_windows.bat first.
  pause
  exit /b
)
%PY32% kiwoom_bot.py
echo.
echo Bot stopped. Check bot_log.txt
pause
