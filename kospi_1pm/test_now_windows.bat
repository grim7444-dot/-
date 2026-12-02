@echo off
setlocal
cd /d "%~dp0"
set "PY="
py -3 -c "import sys" >nul 2>nul && set "PY=py -3"
if not defined PY python -c "import sys" >nul 2>nul && set "PY=python"
if not defined PY (
  echo ERROR: Python not found. Run install_windows.bat first.
  pause
  exit /b 1
)
%PY% "%~dp0kospi_1pm_signal.py" --now
pause
