@echo off
rem Re-open inside "cmd /k" so the window stays open if something fails.
if /i not "%~1"=="__keep" (
  start "SPY test install" cmd /k call "%~f0" __keep
  exit /b
)
setlocal
cd /d "%~dp0"
echo ==== SPY 1PM test - install ====

set "PY="
for %%V in (3.15 3.14 3.13 3.12 3.11 3.10) do (
  if not defined PY py -%%V -c "import tkinter" >nul 2>nul && set "PY=py -%%V"
)
if not defined PY python -c "import tkinter,sys;sys.exit(sys.version_info<(3,9))" >nul 2>nul && set "PY=python"
if not defined PY goto nopython

echo [1/4] Installing package...
%PY% -m pip install -r requirements.txt
if errorlevel 1 goto failed

echo [2/4] Enter your Kiwoom keys in the window that opens...
%PY% spy_test.py --keys
if errorlevel 1 goto nokeys

echo [3/4] Adding weekday 11:50 schedule...
%PY% -c "import sys,os;open('pyw_path.txt','w').write(os.path.join(os.path.dirname(sys.executable),'pythonw.exe'))"
set /p PYW=<pyw_path.txt
del pyw_path.txt >nul 2>nul
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0register_task.ps1" -Pyw "%PYW%"
if errorlevel 1 goto failed

echo [4/4] Testing the connection for 60 seconds...
%PY% spy_test.py --check
echo.
echo Install finished. You can close this window.
exit /b 0

:nopython
echo ERROR: Python not found.
echo   1) Install Python from https://www.python.org/downloads/
echo   2) On the first screen CHECK "Add python.exe to PATH"
echo   3) Run this file again.
exit /b 1

:nokeys
echo Keys were not saved. Run this file again when you have them.
exit /b 1

:failed
echo ERROR: install failed. Send a photo of this window.
exit /b 1
