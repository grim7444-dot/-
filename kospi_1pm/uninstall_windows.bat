@echo off
chcp 65001 >nul
schtasks /Delete /F /TN "KOSPI_1PM_Signal"
schtasks /Delete /F /TN "KOSPI_1515_Exit"
echo 자동 실행이 해제되었습니다.
pause
