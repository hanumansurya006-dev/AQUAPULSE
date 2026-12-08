@echo off
REM Start AquaPulse-BLR and open the dashboard in the default browser.
setlocal
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
  echo [AquaPulse] .venv not found. Create it first:
  echo   py -3 -m venv .venv
  echo   .venv\Scripts\python.exe -m pip install -r requirements.txt
  pause
  exit /b 1
)

echo [AquaPulse] Starting on http://127.0.0.1:8000 -- press Ctrl+C to stop.
start "" /min powershell -NoProfile -WindowStyle Hidden -Command "for($i=0;$i -lt 60;$i++){try{Invoke-WebRequest -UseBasicParsing http://127.0.0.1:8000/api/health -TimeoutSec 1 | Out-Null; Start-Process 'http://127.0.0.1:8000/'; break}catch{Start-Sleep -Milliseconds 500}}"

".venv\Scripts\python.exe" -m uvicorn app.main:app --host 127.0.0.1 --port 8000
