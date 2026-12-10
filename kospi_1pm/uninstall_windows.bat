@echo off
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0make_startup_shortcut.ps1" -Remove
schtasks /Delete /F /TN "KOSPI_1PM_Signal" >nul 2>nul
schtasks /Delete /F /TN "KOSPI_1515_Exit" >nul 2>nul
schtasks /Delete /F /TN "KOSPI_Signal_KeepAlive" >nul 2>nul
echo Auto-start removed. Close the open window with its [Quit] button.
pause
