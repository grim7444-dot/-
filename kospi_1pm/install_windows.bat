@echo off
rem Re-open this script inside "cmd /k" so the window never closes on an error.
if /i not "%~1"=="__keep" (
  start "KOSPI signal" cmd /k call "%~f0" __keep
  exit /b
)
setlocal
cd /d "%~dp0"
echo ==================================================
echo   KOSPI 1PM Signal - install
echo ==================================================
echo.

rem ---- find a real Python (py launcher first; "python" may be the Microsoft Store stub)
set "PY="
for %%V in (3.15 3.14 3.13 3.12 3.11 3.10) do (
  if not defined PY py -%%V -c "import sys" >nul 2>nul && set "PY=py -%%V"
)
if not defined PY py -3 -c "import sys" >nul 2>nul && set "PY=py -3"
if not defined PY python -c "import sys" >nul 2>nul && set "PY=python"
if not defined PY goto nopython

echo [1/5] Python:
%PY% -c "import sys;print('   ', sys.executable, sys.version.split()[0])"
%PY% -c "import sys;sys.exit(0 if sys.version_info>=(3,9) else 1)"
if errorlevel 1 goto oldpython
%PY% -c "import sys;sys.exit(1 if sys.version_info>=(3,16) else 0)"
if errorlevel 1 echo    NOTE: very new Python. If package install fails, also install Python 3.15 and run this again.

echo [2/5] Installing packages (1-3 min)...
%PY% -m pip install --upgrade -r requirements.txt
if errorlevel 1 goto piperror

echo [3/5] Checking...
%PY% -c "import tkinter, yfinance, zoneinfo; zoneinfo.ZoneInfo('Asia/Seoul'); print('    OK')"
if errorlevel 1 goto piperror

%PY% -c "import sys,os;open('pyw_path.txt','w').write(os.path.join(os.path.dirname(sys.executable),'pythonw.exe'))"
set /p PYW=<pyw_path.txt
del pyw_path.txt >nul 2>nul
if not exist "%PYW%" goto nopyw

echo [4/5] Removing old scheduled tasks (if any)...
schtasks /Delete /F /TN "KOSPI_1PM_Signal" >nul 2>nul
schtasks /Delete /F /TN "KOSPI_1515_Exit" >nul 2>nul

echo [5/5] Adding to Startup (opens when you log in)...
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0make_startup_shortcut.ps1" -Pyw "%PYW%"
if errorlevel 1 echo    WARNING: could not create Startup shortcut. The window will still open now.

echo [+] Keep-alive: reopen the window every 10 minutes if it was closed...
schtasks /Create /F /SC MINUTE /MO 10 /TN "KOSPI_Signal_KeepAlive" /TR "\"%PYW%\" \"%~dp0kospi_1pm_signal.py\" --ensure" >nul
if errorlevel 1 echo    WARNING: could not create keep-alive task. The window still opens at login.

echo.
echo Done. Opening the window now...
start "" "%PYW%" "%~dp0kospi_1pm_signal.py"
echo If no window appears in 30 seconds, run  run_debug_windows.bat  and send the error text.
echo.
echo.
echo You can close this window now.
exit /b 0

:nopython
echo ERROR: Python not found.
echo   1) Install Python from https://www.python.org/downloads/
echo   2) On the first screen CHECK "Add python.exe to PATH"
echo   3) Run this file again.
echo   (Do NOT use the Microsoft Store version.)
echo.
echo You can close this window now.
exit /b 1

:oldpython
echo ERROR: Python 3.9 or newer is required. Install the latest from https://www.python.org/downloads/
echo.
echo You can close this window now.
exit /b 1

:piperror
echo.
echo ERROR: package install/check failed. Check the internet connection and the messages above.
echo.
echo You can close this window now.
exit /b 1

:nopyw
echo ERROR: pythonw.exe not found next to python.exe (%PYW%).
echo   Install Python from https://www.python.org/downloads/ (not the Microsoft Store version).
echo.
echo You can close this window now.
exit /b 1
