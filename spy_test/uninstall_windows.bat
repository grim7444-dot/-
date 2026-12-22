@echo off
schtasks /Delete /F /TN "SPY_1PM_Test"
if exist "%LOCALAPPDATA%\spy_test\keys.dat" del "%LOCALAPPDATA%\spy_test\keys.dat"
if exist "%LOCALAPPDATA%\spy_test\phone_topic.txt" del "%LOCALAPPDATA%\spy_test\phone_topic.txt"
echo Schedule and saved keys removed. The results folder is kept.
pause
