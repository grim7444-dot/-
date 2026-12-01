@echo off
cd /d "%~dp0"
start "" pythonw "%~dp0kospi_1pm_signal.py" --now
