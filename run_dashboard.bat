@echo off
chcp 65001 >nul
set PYTHONIOENCODING=utf-8
cd /d "%~dp0"
set PY=python
if exist "venv\Scripts\python.exe" set PY="%~dp0venv\Scripts\python.exe"
cd CoinPilot
start "" /b cmd /c "timeout /t 3 >nul & start http://127.0.0.1:8765/"
%PY% -m uvicorn dashboard.app.main:app --host 127.0.0.1 --port 8765
pause
