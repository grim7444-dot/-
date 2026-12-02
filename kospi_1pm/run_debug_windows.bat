@echo off
setlocal
cd /d "%~dp0"
echo Running with a visible console. Any error will be printed below.
echo (If a window says "already running", close the old window with its [Quit] button first.)
echo.
set "PY="
py -3 -c "import sys" >nul 2>nul && set "PY=py -3"
if not defined PY python -c "import sys" >nul 2>nul && set "PY=python"
if not defined PY (
  echo ERROR: Python not found. Run install_windows.bat first.
  pause
  exit /b 1
)
%PY% -c "import sys;print('Python:', sys.executable, sys.version.split()[0])"
%PY% "%~dp0kospi_1pm_signal.py"
echo.
echo ---- program ended (exit code %errorlevel%) ----
if exist "%~dp0error_log.txt" (
  echo ---- error_log.txt ----
  type "%~dp0error_log.txt"
)
pause
