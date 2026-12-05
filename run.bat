@echo off
setlocal
cd /d "%~dp0"

where python >nul 2>nul
if errorlevel 1 (
  echo Python was not found on PATH. Install Python 3.10 or newer and enable Add Python to PATH.
  pause
  exit /b 1
)

python --version
if errorlevel 1 (
  echo Python could not start. Repair the Python installation and try again.
  pause
  exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
  echo Creating the local virtual environment...
  python -m venv .venv
  if errorlevel 1 goto :failed
)

echo Installing or checking required packages...
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 goto :failed

if not exist ".env" (
  copy ".env.example" ".env" >nul
  echo Created .env from the example. Add GEMINI_API_KEY there to enable Gemini features.
)

echo Starting the local server...
start "SALEH BAHAJ AI MASTER SYSTEM" cmd /k ""%CD%\.venv\Scripts\python.exe" -m app"

for /l %%i in (1,1,30) do (
  ".venv\Scripts\python.exe" -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:5000/api/status',timeout=1).read()" >nul 2>nul
  if not errorlevel 1 goto :ready
  timeout /t 1 /nobreak >nul
)

echo The server did not become ready. Check the SALEH BAHAJ AI MASTER SYSTEM server window.
pause
exit /b 1

:ready
start "" "http://127.0.0.1:5000"
echo The app is running at http://127.0.0.1:5000
echo Keep the server window open while using the platform. Close it or press Ctrl+C to stop.
exit /b 0

:failed
echo Setup failed. Check the error above and your Python installation or internet connection.
pause
exit /b 1
