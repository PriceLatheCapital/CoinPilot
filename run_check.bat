@echo off
chcp 65001 >nul
set PYTHONIOENCODING=utf-8
cd /d "%~dp0"
set PY=python
if exist "venv\Scripts\python.exe" set PY="%~dp0venv\Scripts\python.exe"
cd CoinPilot
%PY% -m live_engine.run --check
pause
