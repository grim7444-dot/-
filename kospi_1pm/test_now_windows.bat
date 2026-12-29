@echo off
rem Re-open this script inside "cmd /k" so the window never closes on an error.
if /i not "%~1"=="__keep" (
  start "KOSPI signal" cmd /k call "%~f0" __keep
  exit /b
)
setlocal
cd /d "%~dp0"
set "PY="
for %%V in (3.15 3.14 3.13 3.12 3.11 3.10) do (
  if not defined PY py -%%V -c "import sys" >nul 2>nul && set "PY=py -%%V"
)
if not defined PY py -3 -c "import sys" >nul 2>nul && set "PY=py -3"
if not defined PY python -c "import sys" >nul 2>nul && set "PY=python"
if not defined PY (
  echo ERROR: Python not found. Run install_windows.bat first.
  pause
  exit /b 1
)
%PY% "%~dp0kospi_1pm_signal.py" --now
echo.
echo You can close this window now.
