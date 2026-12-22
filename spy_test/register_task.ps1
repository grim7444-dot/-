# Weekdays 11:50, only while the user is logged on. Works on battery and wakes a sleeping PC.
param([Parameter(Mandatory=$true)][string]$Pyw)
$ErrorActionPreference = "Stop"
$script = Join-Path $PSScriptRoot "spy_test.py"
$action = New-ScheduledTaskAction -Execute $Pyw -Argument "`"$script`"" -WorkingDirectory $PSScriptRoot
$trigger = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Monday,Tuesday,Wednesday,Thursday,Friday -At 11:50
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -WakeToRun -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Hours 4)
Register-ScheduledTask -TaskName "SPY_1PM_Test" -Action $action -Trigger $trigger -Settings $settings -Force | Out-Null
