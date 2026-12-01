# Creates (or removes) a Startup-folder shortcut that opens the KOSPI signal window at logon.
param([string]$Pyw = "", [switch]$Remove)
$lnk = Join-Path ([Environment]::GetFolderPath('Startup')) 'KOSPI_1PM_Signal.lnk'
if ($Remove) {
    if (Test-Path $lnk) { Remove-Item $lnk -Force }
    exit 0
}
$script = Join-Path $PSScriptRoot 'kospi_1pm_signal.py'
$ws = New-Object -ComObject WScript.Shell
$s = $ws.CreateShortcut($lnk)
$s.TargetPath = $Pyw
$s.Arguments = '"' + $script + '"'
$s.WorkingDirectory = $PSScriptRoot
$s.Description = 'KOSPI200 mini futures 1pm signal'
$s.Save()
Write-Output "Startup shortcut: $lnk"
