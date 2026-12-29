@echo off
rem Kiwoom bot setup: 32-bit Python + PyQt5 for Kiwoom OpenAPI+, and finds the 64-bit Python used for signals.
if /i not "%~1"=="__keep" (
  start "Kiwoom bot setup" cmd /k call "%~f0" __keep
  exit /b
)
setlocal
cd /d "%~dp0"
echo ==================================================
echo   Mini KOSPI bot (Kiwoom OpenAPI+) - setup
echo ==================================================
echo.

rem ---- 32-bit Python (Kiwoom OpenAPI+ only works with 32-bit)
set "PY32="
for %%V in (3.13 3.12 3.11 3.10 3.9) do (
  if not defined PY32 py -%%V-32 -c "import sys" >nul 2>nul && set "PY32=py -%%V-32"
)
if not defined PY32 goto no32
echo [1/4] 32-bit Python:
%PY32% -c "import sys,struct;print('   ', sys.executable, sys.version.split()[0], struct.calcsize('P')*8, 'bit')"

echo [2/4] Installing PyQt5 for 32-bit Python...
%PY32% -m pip install --upgrade "PyQt5<5.16"
if errorlevel 1 goto piperror

rem ---- 64-bit Python with yfinance (the one install_windows.bat set up)
set "PY64="
for %%V in (3.15 3.14 3.13 3.12 3.11 3.10) do (
  if not defined PY64 py -%%V -c "import sys,yfinance;sys.exit(0 if sys.maxsize>2**32 else 1)" >nul 2>nul && set "PY64=py -%%V"
)
if not defined PY64 goto no64
%PY64% -c "import sys;open('py64_path.txt','w').write(sys.executable)"
echo [3/4] Signal Python (64-bit):
type py64_path.txt
echo.
%PY32% -c "import json,os;p='bot_settings.json';import kiwoom_bot as B;c=B.load_settings();c['signal_python']=open('py64_path.txt').read().strip();B.save_settings(c);print('    saved to',p)"
del py64_path.txt >nul 2>nul

echo [4/4] Checking Kiwoom OpenAPI+ ...
%PY32% -c "from PyQt5.QtWidgets import QApplication;from PyQt5.QAxContainer import QAxWidget;a=QApplication([]);w=QAxWidget('KHOPENAPI.KHOpenAPICtrl.1');import sys;sys.exit(0 if not w.isNull() else 1)"
if errorlevel 1 goto noocx
echo     OK
echo.
echo Done. Open bot_settings.json to check settings (mode "paper" = record only).
echo Start the bot with start_bot_windows.bat
goto end

:no32
echo [X] 32-bit Python not found.
echo     Install "Windows installer (32-bit)" of Python 3.11 from https://www.python.org/downloads/windows/
echo     (you can keep your current 64-bit Python), then run this again.
goto end
:no64
echo [X] 64-bit Python with yfinance not found. Run install_windows.bat first.
goto end
:noocx
echo [X] Kiwoom OpenAPI+ module not found.
echo     1) Apply for OpenAPI on the Kiwoom website and install "OpenAPI+ module".
echo     2) Run this again.
goto end
:piperror
echo [X] pip install failed. Send a screenshot of this window.
:end
echo.
pause
