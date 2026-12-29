@echo off
rem Re-open this script inside "cmd /k" so the window never closes on an error.
if /i not "%~1"=="__keep" (
  start "KOSPI signal" cmd /k call "%~f0" __keep
  exit /b
)
setlocal
cd /d "%~dp0"
echo Running with a visible console. Any error will be printed below.
echo (If a window says "already running", close the old window with its [Quit] button first.)
echo.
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
%PY% -c "import sys;print('Python:', sys.executable, sys.version.split()[0])"
%PY% "%~dp0kospi_1pm_signal.py"
echo.
echo ---- program ended (exit code %errorlevel%) ----
if exist "%~dp0error_log.txt" (
  echo ---- error_log.txt ----
  type "%~dp0error_log.txt"
)
echo.
echo You can close this window now.
