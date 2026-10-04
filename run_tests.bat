@echo off
chcp 65001 >nul
cd /d "%~dp0"
set PY=python
if exist "venv\Scripts\python.exe" set PY="%~dp0venv\Scripts\python.exe"
cd CoinPilot
%PY% -m pytest -q live_engine/tests
pause
