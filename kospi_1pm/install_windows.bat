@echo off
setlocal
cd /d "%~dp0"
echo ==================================================
echo   KOSPI 1PM Signal - install
echo ==================================================
echo.

rem ---- find a real Python (py launcher first; "python" may be the Microsoft Store stub)
set "PY="
py -3 -c "import sys" >nul 2>nul && set "PY=py -3"
if not defined PY python -c "import sys" >nul 2>nul && set "PY=python"
if not defined PY goto nopython

echo [1/5] Python:
%PY% -c "import sys;print('   ', sys.executable, sys.version.split()[0])"
%PY% -c "import sys;sys.exit(0 if sys.version_info>=(3,9) else 1)"
if errorlevel 1 goto oldpython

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

echo.
echo Done. Opening the window now...
start "" "%PYW%" "%~dp0kospi_1pm_signal.py"
echo If no window appears in 30 seconds, run  run_debug_windows.bat  and send the error text.
echo.
pause
exit /b 0

:nopython
echo ERROR: Python not found.
echo   1) Install Python from https://www.python.org/downloads/
echo   2) On the first screen CHECK "Add python.exe to PATH"
echo   3) Run this file again.
echo   (Do NOT use the Microsoft Store version.)
pause
exit /b 1

:oldpython
echo ERROR: Python 3.9 or newer is required. Install the latest from https://www.python.org/downloads/
pause
exit /b 1

:piperror
echo.
echo ERROR: package install/check failed. Check the internet connection and the messages above.
pause
exit /b 1

:nopyw
echo ERROR: pythonw.exe not found next to python.exe (%PYW%).
echo   Install Python from https://www.python.org/downloads/ (not the Microsoft Store version).
pause
exit /b 1
