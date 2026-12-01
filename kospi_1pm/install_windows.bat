@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo [1/3] Python 확인
where python >nul 2>nul
if errorlevel 1 (
  echo Python이 없습니다. https://www.python.org/downloads/ 에서 설치하세요. 설치 화면에서 "Add python.exe to PATH" 를 꼭 체크하세요.
  pause
  exit /b 1
)
echo [2/3] 필요한 패키지 설치
python -m pip install --upgrade -r requirements.txt
for /f "delims=" %%i in ('python -c "import sys,os;print(os.path.join(os.path.dirname(sys.executable),'pythonw.exe'))"') do set PYW=%%i
echo [3/3] 작업 스케줄러 등록 (월~금 12:58 신호창, 15:14 청산알림)
schtasks /Create /F /SC WEEKLY /D MON,TUE,WED,THU,FRI /ST 12:58 /TN "KOSPI_1PM_Signal" /TR "\"%PYW%\" \"%~dp0kospi_1pm_signal.py\""
schtasks /Create /F /SC WEEKLY /D MON,TUE,WED,THU,FRI /ST 15:14 /TN "KOSPI_1515_Exit" /TR "\"%PYW%\" \"%~dp0kospi_1pm_signal.py\" --exit"
echo.
echo 설치 완료. 지금 화면이 잘 뜨는지 테스트합니다...
start "" "%PYW%" "%~dp0kospi_1pm_signal.py" --now
pause
