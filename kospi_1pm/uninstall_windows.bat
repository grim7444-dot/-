@echo off
chcp 65001 >nul
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0make_startup_shortcut.ps1" -Remove
schtasks /Delete /F /TN "KOSPI_1PM_Signal" >nul 2>nul
schtasks /Delete /F /TN "KOSPI_1515_Exit" >nul 2>nul
echo 자동 실행이 해제되었습니다. (열려 있는 창은 [종료] 버튼으로 닫으세요)
pause
