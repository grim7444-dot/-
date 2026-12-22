# 설치: Python 확인(없으면 공식 배포본 설치) -> 부품 설치 -> 앱 키 입력 -> 평일 예약 -> 연결 점검
param([switch]$CheckOnly)
$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"
$PyVersion = "3.13.17"
$App = Join-Path $PSScriptRoot "spy_test.py"

function Find-Python {
    # python.org 배포본은 설치 위치를 레지스트리에 남긴다. 새 버전부터 본다.
    $keys = Get-ItemProperty "HKCU:\Software\Python\PythonCore\*\InstallPath", "HKLM:\Software\Python\PythonCore\*\InstallPath" -ErrorAction SilentlyContinue
    $found = foreach ($k in $keys) {
        $exe = $k.ExecutablePath
        $version = ($k.PSParentPath -split "\\")[-1] -replace "-.*$", ""
        if ($exe -and (Test-Path $exe) -and (Test-Path (Join-Path (Split-Path $exe) "pythonw.exe")) -and ($version -as [version])) {
            [pscustomobject]@{ Exe = $exe; Version = [version]$version }
        }
    }
    foreach ($p in $found | Sort-Object Version -Descending) {
        & $p.Exe -c "import sys, importlib.util as u; sys.exit(0 if sys.version_info >= (3, 9) and u.find_spec('_tkinter') and u.find_spec('pip') else 1)"
        if ($LASTEXITCODE -eq 0) { return $p.Exe }
    }
}

function Install-Python {
    $file = Join-Path $env:TEMP "python-$PyVersion-amd64.exe"
    [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
    Invoke-WebRequest "https://www.python.org/ftp/python/$PyVersion/python-$PyVersion-amd64.exe" -OutFile $file -UseBasicParsing
    try {
        $sig = Get-AuthenticodeSignature $file
        if ($sig.Status -ne "Valid" -or $sig.SignerCertificate.Subject -notmatch "CN=Python Software Foundation") {
            throw "받은 Python 설치 파일이 공식 서명과 맞지 않아 설치하지 않았습니다."
        }
        # 이 Windows 사용자에게만 설치하고, 다른 프로그램에 영향이 없게 PATH는 바꾸지 않는다.
        $p = Start-Process $file -Wait -PassThru -ArgumentList "/quiet InstallAllUsers=0 InstallLauncherAllUsers=0 Include_launcher=0 PrependPath=0 Include_test=0 Shortcuts=0"
        if ($p.ExitCode -notin 0, 3010) { throw "Python 설치에 실패했습니다. (코드 $($p.ExitCode))" }
    } finally {
        Remove-Item $file -ErrorAction SilentlyContinue
    }
}

function Register-Weekday($pythonw) {
    # 배터리 사용 중에도 실행하고, 절전 중이면 깨운다. 로그인해 있을 때만 실행된다.
    $action = New-ScheduledTaskAction -Execute $pythonw -Argument "`"$App`"" -WorkingDirectory $PSScriptRoot
    $trigger = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Monday, Tuesday, Wednesday, Thursday, Friday -At 11:50
    $settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -WakeToRun -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Hours 4)
    Register-ScheduledTask -TaskName "SPY_1PM_Test" -Action $action -Trigger $trigger -Settings $settings -Force | Out-Null
}

try {
    if (-not (Test-Path $App)) { throw "압축을 먼저 풀어 주세요. 압축 파일 안에서 바로 실행하면 설치되지 않습니다." }
    $py = Find-Python
    if ($CheckOnly) {
        if (-not $py) { throw "먼저 install_windows.bat 을 실행하세요." }
        & $py $App --check
        exit $LASTEXITCODE
    }

    Write-Host "[1/5] Python 확인"
    if (-not $py) {
        Write-Host "      없어서 python.org 에서 받아 설치합니다. 몇 분 걸릴 수 있습니다."
        Install-Python
        $py = Find-Python
        if (-not $py) { throw "Python을 설치했지만 찾지 못했습니다." }
    }
    Write-Host "      $py"

    Write-Host "[2/5] 필요한 부품 설치"
    & $py -m pip install --user --disable-pip-version-check -q -r (Join-Path $PSScriptRoot "requirements.txt")
    if ($LASTEXITCODE -ne 0) { throw "부품 설치에 실패했습니다. 인터넷 연결을 확인하세요." }

    Write-Host "[3/5] 열린 창에 키 두 개를 넣어 주세요"
    & $py $App --keys
    if ($LASTEXITCODE -ne 0) { throw "키가 저장되지 않았습니다. 키를 준비한 뒤 다시 실행하세요." }

    Write-Host "[4/5] 평일 11:50 자동 실행 등록"
    Register-Weekday (Join-Path (Split-Path $py) "pythonw.exe")

    Write-Host "[5/5] 60초 동안 연결 점검"
    & $py $App --check
    Write-Host ""
    Write-Host "설치가 끝났습니다. 위의 '결과' 줄을 Claude에게 알려 주세요."
    exit 0
} catch {
    Write-Host ""
    Write-Host "중단됨: $($_.Exception.Message)" -ForegroundColor Red
    exit 1
}
