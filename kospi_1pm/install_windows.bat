@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo [1/4] Python 확인
where python >nul 2>nul
if errorlevel 1 (
  echo Python이 없습니다. https://www.python.org/downloads/ 에서 설치하세요. 설치 화면에서 "Add python.exe to PATH" 를 꼭 체크하세요.
  pause
  exit /b 1
)
echo [2/4] 필요한 패키지 설치
python -m pip install --upgrade -r requirements.txt
for /f "delims=" %%i in ('python -c "import sys,os;print(os.path.join(os.path.dirname(sys.executable),'pythonw.exe'))"') do set PYW=%%i
echo [3/4] 이전 방식(작업 스케줄러) 정리
schtasks /Delete /F /TN "KOSPI_1PM_Signal" >nul 2>nul
schtasks /Delete /F /TN "KOSPI_1515_Exit" >nul 2>nul
echo [4/4] 컴퓨터 시작 시 자동 실행 등록
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0make_startup_shortcut.ps1" -Pyw "%PYW%"
echo.
echo 설치 완료. 지금 창을 띄웁니다. 앞으로는 PC를 켜고 로그인하면 자동으로 열립니다.
start "" "%PYW%" "%~dp0kospi_1pm_signal.py"
pause
