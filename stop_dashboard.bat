@echo off
rem Stops whatever listens on the dashboard port (8765).
for /f "tokens=5" %%p in ('netstat -ano ^| findstr /r /c:":8765 .*LISTENING"') do (
  echo stopping PID %%p
  taskkill /PID %%p /F
)
