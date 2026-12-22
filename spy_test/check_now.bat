@echo off
cd /d "%~dp0"
set "PY="
for %%V in (3.15 3.14 3.13 3.12 3.11 3.10) do (
  if not defined PY py -%%V -c "import websocket" >nul 2>nul && set "PY=py -%%V"
)
if not defined PY set "PY=python"
%PY% spy_test.py --check
pause
